"""A teleprompter in the browser, for recording the narration in your own voice, and your face with it.

    bash python teleprompter.py <workdir> [--room <room>] [--port 8765] [--no-face] [--model small.en] [--language en]
                                [--no-open]

Serves teleprompter.html and opens it in the default browser, which asks for the camera and microphone itself; the
page goes full-screen on the first take, or with F. Each take is one scene of <workdir>/scenes.json. After every
take this transcribes it, trims it to the speech, runs it through voice_chain.py (noise reduction, the room
profile's band compressors with --room, compression and loudness; see room.py), and checks its timing against the
browser takes already recorded (timing.check), so a cue spoken too early shows up while a retake is cheap.
Writes, per scene:

  voice/<id>.webm         the take as recorded
  voice/<id>.json         the text it was read from, and where the speech starts and ends in the take
  tts/<id>.wav            the speech, trimmed and processed, in place of Kokoro's (kept in tts-kokoro/)
  tts/<id>.words.json     per-word timestamps (align.py)
  face/<id>.mp4           the camera, from the first word to the end of the take

The scene's text is what was said: the transcript of the take replaces the proposal it was read from.

Working with an agent. A scene of scenes.json is {"id", "intent", "text"}; its steps (beats) and what each does on
screen come from storyboard.json, which recorder.py writes as the browser take runs. The page shows both. The
person can hold a key to talk to the agent ("shorter", "say it like this: ..."), and every take is sent to it to
check that the words fit the steps. The server tells the agent by appending a line to <workdir>/events.jsonl (watch it
with tp.py), and the agent answers over HTTP with tp.py: a proposal for the scene's text, a message, or a verdict on
a take. Once the person confirms, the words the steps wait for are written to cues.json. Without an agent
everything above still works for a scene that has no beats: a script, the cue words in the scenario, a take.

Exits when Done is pressed on the page.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))  # python -I leaves the script's own directory out
from align import PUNCTUATION, align, load_model, transcribe  # noqa: E402
from room import bands_of  # noqa: E402
from timing import (beat_times, check, estimate_seconds, follow_edit, forget_beats,  # noqa: E402
                    narration_length, place_beats, storyboard)
from voice_chain import process  # noqa: E402

LEAD_IN = 0.15  # seconds kept before the first word
TAIL = 0.35     # seconds kept after the last word
PAGE = Path(__file__).with_name("teleprompter.html")


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, args)], check=True)


def write_json(path, data):
    """Replaces `path` in one step, since the page reads it while the agent's answers are being written."""
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=1, ensure_ascii=False))
    os.replace(temporary, path)


class Rejected(Exception):
    """A request the agent or the page has to fix; its message says how."""


class Studio:
    def __init__(self, workdir, face, model, language, bands):
        self.workdir, self.face, self.model, self.language, self.bands = workdir, face, model, language, bands
        for folder in ("voice", "tts", "tts-kokoro", *(["face"] if face else [])):
            (workdir / folder).mkdir(exist_ok=True)
        self.lock = threading.Lock()         # one transcription at a time
        self.files = threading.RLock()       # scenes.json, session.json, events.jsonl
        self.focus = None

    # -- files ----------------------------------------------------------------------------------

    def scenes(self):
        return json.loads((self.workdir / "scenes.json").read_text())

    def scene(self, scene_id):
        return next((scene for scene in self.scenes() if scene["id"] == scene_id), None)

    def set_text(self, scene_id, text):
        with self.files:
            scenes = self.scenes()
            next(scene for scene in scenes if scene["id"] == scene_id)["text"] = " ".join(text.split())
            write_json(self.workdir / "scenes.json", scenes)

    def meta(self, scene_id):
        path = self.workdir / "voice" / f"{scene_id}.json"
        if path.exists():
            return json.loads(path.read_text())
        return None

    def sessions(self):
        path = self.workdir / "session.json"
        if path.exists():
            return json.loads(path.read_text())
        return {}

    def update_session(self, scene_id, **changes):
        """What the person and the agent have said about a scene: the conversation, the agent's verdict on the last
        take, whether the person confirmed it, and what the agent still owes an answer to."""
        with self.files:
            sessions = self.sessions()
            session = sessions.setdefault(scene_id, {"log": [], "verdict": None, "confirmed": False, "pending": None})
            if "say" in changes:
                role, text = changes.pop("say")
                session["log"] = [*session["log"], {"role": role, "text": text}][-12:]
            session.update(changes)
            write_json(self.workdir / "session.json", sessions)

    def event(self, **fields):
        """Tells the agent something: one line in events.jsonl."""
        with self.files:
            with (self.workdir / "events.jsonl").open("a") as events:
                events.write(json.dumps({"at": round(time.time(), 1), **fields}, ensure_ascii=False) + "\n")

    def steps(self, scene_id):
        return storyboard(self.workdir).get(scene_id, {}).get("beats", [])

    # -- what the page shows --------------------------------------------------------------------

    def pace(self, scene_id, status):
        """When each word of the scene starts, which the page scrolls long text by: the person's own take when there
        is one, else Kokoro's reading; [] when unknown."""
        own = self.workdir / "tts" / f"{scene_id}.words.json"
        kokoro = self.workdir / "tts-kokoro" / f"{scene_id}.words.json"
        path = next((path for path in ([own] if status != "kokoro" else [kokoro, own]) if path.exists()), None)
        if path is None:
            return []
        return [round(word["s"], 2) for word in json.loads(path.read_text()) if word["w"].strip(PUNCTUATION + " ")]

    def notes(self):
        try:
            return check(self.workdir)
        except SystemExit as error:  # a browser take without its sync flashes
            return [{"scene": None, "kind": "error", "cue": str(error), "seconds": 0}]

    def state(self):
        scenes, sessions = [], self.sessions()
        for scene in self.scenes():
            meta = self.meta(scene["id"])
            text = scene.get("text", "")
            if meta is None:
                status = "kokoro"
            elif meta["text"] == text:
                status = "recorded"
            else:
                status = "stale"
            steps = [{key: step[key] for key in ("name", "description", "seconds", "pointer")}
                     | {"image": step["image"] and f"/media/{step['image']}"} for step in self.steps(scene["id"])]
            scenes.append({**scene, "text": text, "status": status, "length": meta and meta["end"] - meta["start"],
                           "pace": self.pace(scene["id"], status), "beats": steps,
                           "estimate": round(estimate_seconds(text)),
                           "session": sessions.get(scene["id"], {"log": [], "verdict": None, "confirmed": False,
                                                                 "pending": None})})
        return {"face": self.face, "scenes": scenes, "notes": self.notes(),
                "takes": any(self.workdir.glob("*.holds.json"))}

    # -- the person edits, talks, records ------------------------------------------------------

    def save_text(self, scene_id, text):
        """Saves the scene's new text and moves its cue words along with it; returns the moves (timing.follow_edit)."""
        old_text = self.scene(scene_id).get("text", "")
        self.set_text(scene_id, text)
        return follow_edit(self.workdir, scene_id, old_text, self.scene(scene_id)["text"])

    def instruct(self, scene_id, body, typed=None):
        """Hands the person's spoken (or typed) instruction for a scene to the agent."""
        if typed is None:
            with self.lock, tempfile.TemporaryDirectory() as folder:
                raw = Path(folder) / "instruction.webm"
                raw.write_bytes(body)
                typed = transcribe(self.model, raw, self.language)
        text = " ".join(typed.split())
        if not text:
            return {"error": "Didn't hear anything. Hold the key while you talk."}
        self.update_session(scene_id, say=("you", text), pending="instruction")
        self.event(type="instruction", scene=scene_id, text=text, current=self.scene(scene_id).get("text", ""))
        return {"text": text}

    def take(self, scene_id, body):
        with self.lock:
            voice, tts = self.workdir / "voice", self.workdir / "tts"
            raw, heard = voice / f"{scene_id}.webm", voice / f"{scene_id}.raw.wav"
            raw.write_bytes(body)
            ffmpeg("-i", raw, "-vn", "-ac", 1, "-ar", 48000, "-c:a", "pcm_s16le", heard)
            words = align(self.model, heard, self.scene(scene_id).get("text", ""), self.language)
            spoken = [word for word in words if word["w"].strip(PUNCTUATION + " ")]
            if not spoken:
                return {"error": "No speech in that take. Is the right microphone selected?"}
            start = max(0.0, spoken[0]["s"] - LEAD_IN)
            end = min(narration_length(heard), spoken[-1]["e"] + TAIL)
            kokoro = self.workdir / "tts-kokoro" / f"{scene_id}.wav"
            if (tts / f"{scene_id}.wav").exists() and self.meta(scene_id) is None and not kokoro.exists():
                for suffix in (".wav", ".words.json"):
                    shutil.copy(tts / f"{scene_id}{suffix}", kokoro.with_suffix(suffix))
            process(heard, tts / f"{scene_id}.wav", self.bands, start, end - start)
            trimmed = [{**word, "s": max(0.0, word["s"] - start), "e": max(0.0, word["e"] - start)}
                       for word in words if word["s"] < end]
            (tts / f"{scene_id}.words.json").write_text(json.dumps(trimmed))
            if self.face:
                ffmpeg("-i", raw, "-ss", f"{start:.3f}", "-an", "-vf", "fps=30,format=yuv420p",
                       "-c:v", "libx264", "-crf", 20, self.workdir / "face" / f"{scene_id}.mp4")
            transcript = " ".join("".join(word["w"] for word in trimmed).split())
            self.set_text(scene_id, transcript)  # what was said is the script
            (voice / f"{scene_id}.json").write_text(json.dumps({"text": transcript, "start": start, "end": end}))
            self.hand_over_take(scene_id, transcript, trimmed)
            return {"length": end - start, "transcript": transcript,
                    "notes": [note for note in self.notes() if note["scene"] in (scene_id, None)]}

    def hand_over_take(self, scene_id, transcript, words):
        """A scene with steps needs the agent's word that the take fits them, and the person's confirmation, before
        the words the steps wait for are known."""
        steps = self.steps(scene_id)
        if not steps:
            return
        forget_beats(self.workdir, scene_id)
        self.update_session(scene_id, verdict=None, confirmed=False, pending="take")
        timed = " ".join(f"{word['w'].strip()}@{word['s']:.1f}" for word in words if word["w"].strip(PUNCTUATION + " "))
        self.event(type="take", scene=scene_id, text=transcript, words=timed,
                   beats=[{key: step[key] for key in ("name", "description", "seconds")} for step in steps])

    # -- the agent answers ---------------------------------------------------------------------

    def agent_says(self, message):
        kind, scene_id = message["type"], message["scene"]
        text = message.get("text", "")
        if kind == "proposal":
            if not text.strip():
                raise Rejected("A proposal needs the text of the scene.")
            self.set_text(scene_id, text)
            self.update_session(scene_id, say=("claude", message.get("message") or "Here is a new version."),
                                pending=None)
        elif kind == "message":
            self.update_session(scene_id, say=("claude", text), pending=None)
        elif kind == "verdict":
            self.verdict(scene_id, message)
        else:
            raise Rejected(f"Unknown message type {kind!r}: use proposal, message or verdict.")

    def verdict(self, scene_id, message):
        problems = message.get("problems", [])
        if message.get("ok"):
            try:
                times = beat_times(self.workdir, scene_id, message.get("map", {}))
            except ValueError as error:
                raise Rejected(str(error)) from error
            self.update_session(scene_id, verdict={"ok": True, "map": message["map"], "times": times,
                                                   "summary": message.get("summary", ""), "problems": problems},
                                pending=None)
        else:
            if not problems:
                raise Rejected("A verdict that is not ok needs its problems.")
            self.update_session(scene_id, verdict={"ok": False, "problems": problems}, pending=None)

    def confirm(self, scene_id):
        verdict = self.sessions().get(scene_id, {}).get("verdict")
        if not verdict or not verdict["ok"]:
            raise Rejected("There is no verdict to confirm: the agent has not said the words fit the steps.")
        place_beats(self.workdir, scene_id, verdict["map"])
        self.update_session(scene_id, confirmed=True)
        self.event(type="confirmed", scene=scene_id)

    def focus_on(self, scene_id):
        if scene_id != self.focus:
            self.focus = scene_id
            self.event(type="scene", scene=scene_id)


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

        # GET /, /api/state, /audio/<id>, /media/storyboard/<scene>/<image>
        def do_GET(self):
            if self.path == "/":
                self.reply(PAGE.read_bytes(), "text/html; charset=utf-8")
            elif self.path == "/api/state":
                self.reply(studio.state())
            elif self.path.startswith("/audio/"):
                scene_id = self.scene_id("/audio/")
                if scene_id:
                    self.reply((studio.workdir / "tts" / f"{scene_id}.wav").read_bytes(), "audio/wav")
            elif self.path.startswith("/media/storyboard/"):
                image = (studio.workdir / self.path.removeprefix("/media/")).resolve()
                if image.is_file() and (studio.workdir / "storyboard").resolve() in image.parents:
                    self.reply(image.read_bytes(), "image/png")
                else:
                    self.not_found()
            else:
                self.not_found()

        # POST /api/text/<id>, /api/take/<id>, /api/instruct/<id>, /api/confirm/<id>, /api/focus/<id>, /api/agent,
        # /api/done
        def do_POST(self):
            try:
                self.route()
            except Rejected as error:
                self.reply({"error": str(error)}, status=HTTPStatus.CONFLICT)

        def route(self):
            if self.path.startswith("/api/text/"):
                scene_id = self.scene_id("/api/text/")
                if scene_id:
                    moves = studio.save_text(scene_id, json.loads(self.body())["text"])
                    self.reply({**studio.state(), "result": {"scene": scene_id, "moves": moves}})
            elif self.path.startswith("/api/take/"):
                scene_id = self.scene_id("/api/take/")
                if scene_id:
                    self.reply(studio.take(scene_id, self.body()))
            elif self.path.startswith("/api/instruct/"):
                scene_id = self.scene_id("/api/instruct/")
                if scene_id:
                    if self.headers["Content-Type"].startswith("application/json"):
                        self.reply(studio.instruct(scene_id, b"", typed=json.loads(self.body())["text"]))
                    else:
                        self.reply(studio.instruct(scene_id, self.body()))
            elif self.path.startswith("/api/confirm/"):
                scene_id = self.scene_id("/api/confirm/")
                if scene_id:
                    studio.confirm(scene_id)
                    self.reply(studio.state())
            elif self.path.startswith("/api/focus/"):
                scene_id = self.scene_id("/api/focus/")
                if scene_id:
                    studio.focus_on(scene_id)
                    self.reply({"ok": True})
            elif self.path == "/api/agent":
                message = json.loads(self.body())
                if studio.scene(message.get("scene")) is None:
                    raise Rejected(f"No scene {message.get('scene')!r} in scenes.json.")
                studio.agent_says(message)
                self.reply({"ok": True})
            elif self.path == "/api/done":
                self.reply({"ok": True})
                done.set()
            else:
                self.not_found()

    return Handler


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("workdir", type=Path)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-face", dest="face", action="store_false", help="record the voice only")
    parser.add_argument("--model", default="small.en", help="faster-whisper model")
    parser.add_argument("--language", default="en")
    parser.add_argument("--room", help="a room profile (room.py list) whose resonances to tame")
    parser.add_argument("--no-open", dest="open", action="store_false", help="print the address instead")
    args = parser.parse_args()

    print("loading the speech model…", flush=True)
    studio = Studio(args.workdir.resolve(), args.face, load_model(args.model), args.language, bands_of(args.room))
    done = threading.Event()
    server = ThreadingHTTPServer(("127.0.0.1", args.port), handler(studio, done))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://localhost:{args.port}/"
    (studio.workdir / "teleprompter.json").write_text(json.dumps({"port": args.port, "pid": os.getpid()}))
    studio.event(type="ready", url=url)
    print(f"teleprompter at {url}", flush=True)
    if args.open:
        webbrowser.open(url)
    done.wait()
    server.shutdown()
    (studio.workdir / "teleprompter.json").unlink(missing_ok=True)
    for scene in studio.state()["scenes"]:
        length = f"{scene['length']:6.2f}s" if scene["length"] else ""
        print(f"{scene['id']:<20} {scene['status']:<9} {length}")


if __name__ == "__main__":
    main()
