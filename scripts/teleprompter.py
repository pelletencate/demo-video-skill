"""A teleprompter in the browser, for recording the narration in your own voice, and your face with it.

    bash python teleprompter.py <workdir> [--port 8765] [--no-face] [--model small.en] [--language en] [--no-open]

Serves teleprompter.html and opens it in the default browser (full-screen when it is Chromium-based), which asks
for the camera and microphone itself. Each take is one scene of <workdir>/scenes.json. After every take this transcribes it,
trims it to the speech, and checks its timing against the browser takes already recorded (timing.check), so a
cue spoken too early shows up while you can still retake it. Writes, per scene:

  voice/<id>.webm         the take as recorded
  voice/<id>.json         the text it was read from, and where the speech starts and ends in the take
  tts/<id>.wav            the speech, trimmed and cleaned up, in place of Kokoro's (kept in tts-kokoro/)
  tts/<id>.words.json     per-word timestamps (align.py)
  face/<id>.mp4           the camera, from the first word to the end of the take

Exits when Done is pressed on the page.
"""
import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
import threading
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))  # python -I leaves the script's own directory out
from align import PUNCTUATION, align, load_model  # noqa: E402
from timing import check, narration_length  # noqa: E402

LEAD_IN = 0.15  # seconds kept before the first word
TAIL = 0.35     # seconds kept after the last word
CLEANUP = "highpass=f=80,afftdn=nf=-25,loudnorm=I=-16:TP=-1.5:LRA=11"
PAGE = Path(__file__).with_name("teleprompter.html")


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, args)], check=True)


class Studio:
    def __init__(self, workdir, face, model, language):
        self.workdir, self.face, self.model, self.language = workdir, face, model, language
        for folder in ("voice", "tts", "tts-kokoro", *(["face"] if face else [])):
            (workdir / folder).mkdir(exist_ok=True)
        self.lock = threading.Lock()

    def scenes(self):
        return json.loads((self.workdir / "scenes.json").read_text())

    def scene(self, scene_id):
        return next((scene for scene in self.scenes() if scene["id"] == scene_id), None)

    def meta(self, scene_id):
        path = self.workdir / "voice" / f"{scene_id}.json"
        if path.exists():
            return json.loads(path.read_text())
        return None

    def notes(self):
        try:
            return check(self.workdir)
        except SystemExit as error:  # a browser take without its sync flashes
            return [{"scene": None, "kind": "error", "cue": str(error), "seconds": 0}]

    def state(self):
        scenes = []
        for scene in self.scenes():
            meta = self.meta(scene["id"])
            if meta is None:
                status = "kokoro"
            elif meta["text"] == scene["text"]:
                status = "recorded"
            else:
                status = "stale"
            scenes.append({**scene, "status": status, "length": meta and meta["end"] - meta["start"]})
        return {"face": self.face, "scenes": scenes, "notes": self.notes(),
                "takes": any(self.workdir.glob("*.holds.json"))}

    def save_text(self, scene_id, text):
        scenes = self.scenes()
        next(scene for scene in scenes if scene["id"] == scene_id)["text"] = " ".join(text.split())
        (self.workdir / "scenes.json").write_text(json.dumps(scenes, indent=1, ensure_ascii=False))

    def take(self, scene_id, body):
        with self.lock:
            voice, tts = self.workdir / "voice", self.workdir / "tts"
            raw, heard = voice / f"{scene_id}.webm", voice / f"{scene_id}.raw.wav"
            raw.write_bytes(body)
            ffmpeg("-i", raw, "-vn", "-ac", 1, "-ar", 48000, "-c:a", "pcm_s16le", heard)
            text = self.scene(scene_id)["text"]
            words = align(self.model, heard, text, self.language)
            spoken = [word for word in words if word["w"].strip(PUNCTUATION + " ")]
            if not spoken:
                return {"error": "No speech in that take. Is the right microphone selected?"}
            start = max(0.0, spoken[0]["s"] - LEAD_IN)
            end = min(narration_length(heard), spoken[-1]["e"] + TAIL)
            kokoro = self.workdir / "tts-kokoro" / f"{scene_id}.wav"
            if (tts / f"{scene_id}.wav").exists() and self.meta(scene_id) is None and not kokoro.exists():
                for suffix in (".wav", ".words.json"):
                    shutil.copy(tts / f"{scene_id}{suffix}", kokoro.with_suffix(suffix))
            ffmpeg("-ss", f"{start:.3f}", "-t", f"{end - start:.3f}", "-i", heard, "-af", CLEANUP,
                   "-ar", 48000, "-ac", 1, "-c:a", "pcm_s16le", tts / f"{scene_id}.wav")
            trimmed = [{**word, "s": max(0.0, word["s"] - start), "e": max(0.0, word["e"] - start)}
                       for word in words if word["s"] < end]
            (tts / f"{scene_id}.words.json").write_text(json.dumps(trimmed))
            if self.face:
                ffmpeg("-i", raw, "-ss", f"{start:.3f}", "-an", "-vf", "fps=30,format=yuv420p",
                       "-c:v", "libx264", "-crf", 20, self.workdir / "face" / f"{scene_id}.mp4")
            (voice / f"{scene_id}.json").write_text(json.dumps({"text": text, "start": start, "end": end}))
            return {"length": end - start, "transcript": "".join(word["w"] for word in trimmed).strip(),
                    "notes": [note for note in self.notes() if note["scene"] in (scene_id, None)]}


def handler(studio, done):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def reply(self, body, content_type="application/json", status=HTTPStatus.OK):
            if content_type == "application/json":
                body = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def scene_id(self, prefix):
            scene_id = self.path.removeprefix(prefix)
            if studio.scene(scene_id) is None:
                self.not_found()
                return None
            return scene_id

        def body(self):
            return self.rfile.read(int(self.headers["Content-Length"]))

        def not_found(self):
            self.reply({"error": "not found"}, status=HTTPStatus.NOT_FOUND)

        # GET /, /api/state, /audio/<id>
        def do_GET(self):
            if self.path == "/":
                self.reply(PAGE.read_bytes(), "text/html; charset=utf-8")
            elif self.path == "/api/state":
                self.reply(studio.state())
            elif self.path.startswith("/audio/"):
                scene_id = self.scene_id("/audio/")
                if scene_id:
                    self.reply((studio.workdir / "tts" / f"{scene_id}.wav").read_bytes(), "audio/wav")
            else:
                self.not_found()

        # POST /api/text/<id>, /api/take/<id>, /api/done
        def do_POST(self):
            if self.path.startswith("/api/text/"):
                scene_id = self.scene_id("/api/text/")
                if scene_id:
                    studio.save_text(scene_id, json.loads(self.body())["text"])
                    self.reply(studio.state())
            elif self.path.startswith("/api/take/"):
                scene_id = self.scene_id("/api/take/")
                if scene_id:
                    self.reply(studio.take(scene_id, self.body()))
            elif self.path == "/api/done":
                self.reply({"ok": True})
                done.set()
            else:
                self.not_found()

    return Handler


# Default browsers that take Chromium's flags, by macOS bundle id (lower case, as LaunchServices stores them).
CHROMIUM_BUNDLES = {"com.google.chrome", "org.chromium.chromium", "com.brave.browser", "com.microsoft.edgemac",
                    "com.vivaldi.vivaldi"}


def default_browser():
    """The bundle id of macOS's default browser, or None when it was never chosen."""
    prefs = Path.home() / "Library/Preferences/com.apple.LaunchServices/com.apple.launchservices.secure.plist"
    if not prefs.exists():
        return None
    handlers = json.loads(subprocess.run(["plutil", "-convert", "json", "-o", "-", str(prefs)],
                                         capture_output=True, text=True, check=True).stdout).get("LSHandlers", [])
    return next((handler.get("LSHandlerRoleAll") for handler in handlers if handler.get("LSHandlerURLScheme") == "http"),
                None)


def open_window(url):
    """Opens `url` in the default browser. A Chromium-based one gets a bare full-screen window in a profile of its
    own, which remembers the camera permission and leaves the user's own profile alone; any other browser, a tab.
    Returns what to tell the user."""
    profile = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "demo-video" / "teleprompter-browser"
    flags = [f"--user-data-dir={profile}", f"--app={url}", "--start-fullscreen", "--no-first-run",
             "--no-default-browser-check"]
    if platform.system() == "Darwin":
        bundle = default_browser()
        # Through `open`, so macOS asks for the camera on the browser's behalf, not the terminal's.
        if bundle and bundle.lower() in CHROMIUM_BUNDLES:
            subprocess.run(["open", "-nb", bundle, "--args", *flags], check=True)
            return f"opened full-screen in {bundle}"
        subprocess.run(["open", url], check=True)
        return "opened in the default browser; make the window full-screen"
    webbrowser.open(url)
    return "opened in the default browser; make the window full-screen"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("workdir", type=Path)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-face", dest="face", action="store_false", help="record the voice only")
    parser.add_argument("--model", default="small.en", help="faster-whisper model")
    parser.add_argument("--language", default="en")
    parser.add_argument("--no-open", dest="open", action="store_false", help="print the address instead")
    args = parser.parse_args()

    print("loading the speech model…", flush=True)
    studio = Studio(args.workdir.resolve(), args.face, load_model(args.model), args.language)
    done = threading.Event()
    server = ThreadingHTTPServer(("127.0.0.1", args.port), handler(studio, done))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://localhost:{args.port}/"
    print(f"teleprompter at {url}" + (f": {open_window(url)}" if args.open else ""), flush=True)
    done.wait()
    server.shutdown()
    for scene in studio.state()["scenes"]:
        length = f"{scene['length']:6.2f}s" if scene["length"] else ""
        print(f"{scene['id']:<20} {scene['status']:<9} {length}")


if __name__ == "__main__":
    main()
