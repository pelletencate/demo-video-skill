"""Speaks each scene's narration with Ming 3.0, and finds when each word is said.

    bash python narrate.py <workdir> [--voice US_Emma] [--only 03_range 07_first] [--seed 1] [--language en]
                           [--model small.en] [--backend cpu|vulkan]

Reads <workdir>/scenes.json: [{"id": "01_intro", "text": "..."}, ...]
Writes <workdir>/tts/<id>.wav (48 kHz) and <workdir>/tts/<id>.words.json ([{"w", "s", "e"}], seconds).

--voice is a built-in voice (US_Emma, US_James, UK_George, UK_Charlotte) or one saved with voices.py.

Ming runs in audio.cpp: on Linux on a GPU that Vulkan can use, else on the CPU. When the GPU fails, the CPU takes
over. --backend picks one, and then a failure is an error.

Ming doesn't say when it speaks each word, so faster-whisper listens to every scene (align.py). That also catches
Ming's slips: now and then it skips, garbles or adds a few words, and then the scene is spoken again with another
seed, up to TRIES times. What still differs from the script is printed. Listening also shows where the speech ends,
so noise after it is cut off.
"""
import argparse
import json
import os
import platform
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import soundfile as sf

sys.path.insert(0, str(Path(__file__).parent))  # python -I leaves the script's own directory out
import align  # noqa: E402
import fetch_model  # noqa: E402
import voices  # noqa: E402
from voice_chain import level  # noqa: E402

TRIES = 4
# Characters Ming is given at a time. With audio.cpp's own 300, it dropped words in most readings of a 47-word scene;
# with 120, in none.
CHUNK = 120


def threads():
    """Cores worth using: a Mac's slow ones hold the fast ones up."""
    if platform.system() == "Darwin":
        count = subprocess.run(["sysctl", "-n", "hw.perflevel0.physicalcpu"], capture_output=True, text=True).stdout
        return int(count.strip() or os.cpu_count())
    return len(os.sched_getaffinity(0))


class Ming:
    def __init__(self, voice, language, backend):
        self.voice, self.language = voice, language
        self.backends = [backend] if backend else fetch_model.backends()
        if not self.backends:
            sys.exit(f"audio.cpp has no build for {platform.system()} on {platform.machine()}.")
        self.model = fetch_model.ming()
        self.program = self.find()
        self.spent = self.spoken = 0.0

    def find(self):
        """The program for the first backend that can be had."""
        while True:
            try:
                return fetch_model.audio_cpp(self.backends[0])
            except fetch_model.Unavailable as error:
                self.give_up(str(error))

    def give_up(self, reason):
        """Moves on to the next backend, or stops when there is none."""
        failed = self.backends.pop(0)
        if not self.backends:
            sys.exit(f"Ming can't run on {failed}: {reason}")
        print(f"warning: Ming can't run on {failed}, using {self.backends[0]}: {reason}", flush=True)

    def speak(self, text, wav, seed):
        while True:
            started = time.monotonic()
            result = subprocess.run(
                [self.program, "--family", "ming3_tts", "--model", self.model, "--backend", self.backends[0],
                 "--threads", str(threads()), "--text", text, "--out", wav, *self.voice,
                 "--request-option", f"language={self.language}", "--request-option", f"seed={seed}",
                 "--request-option", f"text_chunk_size={CHUNK}"],
                capture_output=True, text=True, errors="replace")
            if result.returncode == 0 and Path(wav).exists():
                self.spent += time.monotonic() - started
                self.spoken += sf.info(wav).duration
                return
            self.give_up("\n".join((result.stderr or result.stdout).strip().splitlines()[-5:])
                         or f"it stopped with status {result.returncode}")
            self.program = self.find()


def voice_options(name):
    """audio.cpp's options for a built-in or saved voice; None when there is no such voice."""
    if name in voices.BUILT_IN:
        return ["--task", "tts", "--request-option", "template_name=ip", "--request-option", f"voice_id={name}"]
    if sample := voices.sample_of(name):
        return ["--task", "clon", "--voice-ref", sample[0], "--request-option", f"reference_text={sample[1]}"]
    return None


def is_number(spoken):
    return any(c.isdigit() for c in spoken) and not any(c.isalpha() for c in spoken)


def narrate(ming, whisper, scene, out, language, seed):
    """Writes the scene's speech and word times. Returns its length and how it differs from the script."""
    text, best, seen = scene["text"], None, []
    with tempfile.TemporaryDirectory() as folder:
        for attempt in range(TRIES):
            wav = Path(folder) / f"{attempt}.wav"
            ming.speak(text, wav, seed + attempt)
            heard = align.hear(whisper, wav, language=language)
            slips = align.differences(heard, text)
            if best is None or align.misses(heard, text) < align.misses(best[1], text):
                best = wav, heard, slips
            # Whisper writes numbers as digits. What it hears the same way twice is how it writes it (a name), not a slip.
            if all(is_number(spoken) for _, spoken in slips) or slips in seen:
                break
            seen.append(slips)
        wav, heard, slips = best
        speech = align.trim(align.spell(heard, text, punctuate=True), sf.info(wav).duration)
        if speech is None:
            sys.exit(f"{scene['id']}: Ming said nothing in {TRIES} tries. Try another --seed.")
        start, end, words = speech
        level(wav, out / f"{scene['id']}.wav", start, end - start)
    (out / f"{scene['id']}.words.json").write_text(json.dumps(words))
    return end - start, slips


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("workdir", type=Path)
    parser.add_argument("--voice", default="US_Emma")
    parser.add_argument("--only", nargs="*", help="scene ids to re-render")
    parser.add_argument("--seed", type=int, default=1, help="another seed reads the same text differently")
    parser.add_argument("--language", default="en")
    parser.add_argument("--model", default="small.en", help="faster-whisper model; small for other languages")
    parser.add_argument("--backend", choices=("cpu", "vulkan"))
    args = parser.parse_args()

    voice = voice_options(args.voice)
    if voice is None:
        parser.error(f"no voice called {args.voice!r}; there are {', '.join([*voices.BUILT_IN, *voices.saved()])}")
    out = args.workdir / "tts"
    out.mkdir(parents=True, exist_ok=True)
    ming, whisper = Ming(voice, args.language, args.backend), align.load_model(args.model)
    total = 0.0
    for scene in json.loads((args.workdir / "scenes.json").read_text()):
        if args.only and scene["id"] not in args.only:
            continue
        length, slips = narrate(ming, whisper, scene, out, args.language, args.seed)
        total += length
        print(f"{scene['id']:<20} {length:6.2f}s  {len(scene['text'].split())} words", flush=True)
        for written, spoken in slips:
            print(f"  check: the script says {written!r}, heard {spoken!r}", flush=True)
    print(f"{'speech total':<20} {total:6.1f}s")
    if ming.spent:
        print(f"Ming spoke at {ming.spoken / ming.spent:.1f}x realtime on {ming.backends[0]}")
