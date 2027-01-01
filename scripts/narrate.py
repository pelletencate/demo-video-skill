"""Speaks each scene's narration with Ming 3.0, and finds when each word is said.

    bash python narrate.py <workdir> [--voice US_Emma] [--only 03_range 07_first] [--seed 1] [--language en]
                           [--model small.en] [--backend cpu|vulkan] [--speed 1.0]

Reads <workdir>/scenes.json: [{"id": "01_intro", "text": "..."}, ...]
Writes <workdir>/tts/<id>.wav (48 kHz) and <workdir>/tts/<id>.words.json ([{"w", "s", "e"}], seconds).

--voice is a built-in voice (US_Emma, US_James, UK_George, UK_Charlotte) or one saved with voices.py.

Ming runs in audio.cpp: on Linux on a GPU that Vulkan can use, else on the CPU. When the GPU fails, the CPU takes
over. --backend picks one, and then a failure is an error.

Ming reads a scene in one go, so that its sentences belong together. A scene too long for that is read in passages of
whole sentences. Each is cut to its speech, which drops the noises Ming leaves at the end. A saved voice comes out
hurried, so it is told to take a breath between sentences (BREATH) and is slowed (CLONE_TEMPO); built-in voices pause by
themselves, and lose words when told to breathe. --speed scales the pace.

Ming doesn't say when it speaks each word, so faster-whisper listens to every passage (align.py). That also catches
Ming's slips: now and then it skips, garbles or adds a few words, and then the passage is spoken again with another
seed, up to TRIES times. What still differs from the script is printed.
"""
import argparse
import json
import os
import platform
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).parent))  # python -I leaves the script's own directory out
import align  # noqa: E402
import fetch_model  # noqa: E402
import voices  # noqa: E402
from voice_chain import level  # noqa: E402

TRIES = 4
LONGEST = 260      # characters in a passage: Ming's context holds about 40 s, of which a voice's sample takes up to 19
CHUNK = 1000       # characters after which audio.cpp would split the text itself; passages stay far below it
BREATH = " [Breathing] "  # the tag that has Ming take a breath
CLONE_TEMPO = 0.88  # of a saved voice: what sounded natural to its speaker
SENTENCE_END = re.compile(r"""(?:(?<=[.!?…])|(?<=[.!?…]["'”’)]))"""
                          r"(?<!\b(?:Dr|Mr|Ms|vs|St|No)\.)(?<!\bMrs\.)(?<!\b(?:e\.g|i\.e|etc)\.)\s+")
PAUSES = {",": 0.09, ".": 0.28}  # seconds between passages, on top of the 0.1-0.15 s in which speech fades in and out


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

    def speak(self, texts, folder, seed):
        """Speaks each of `texts` into a file of its own, loading the model once. Returns the files."""
        folder.mkdir()
        lines = folder / "lines.txt"
        lines.write_text("\n".join(texts) + "\n")
        files = [folder / f"line_{number}.wav" for number in range(1, len(texts) + 1)]
        while True:
            started = time.monotonic()
            result = subprocess.run(
                [self.program, "--family", "ming3_tts", "--model", self.model, "--backend", self.backends[0],
                 "--threads", str(threads()), "--batch-text-file", lines, "--out-dir", folder, *self.voice,
                 "--request-option", f"language={self.language}", "--request-option", f"seed={seed}",
                 "--request-option", f"text_chunk_size={CHUNK}"],
                capture_output=True, text=True, errors="replace")
            if result.returncode == 0 and all(file.exists() for file in files):
                self.spent += time.monotonic() - started
                self.spoken += sum(sf.info(file).duration for file in files)
                return files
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


def passages(text):
    """The text in the pieces Ming reads in one go: as many whole sentences as fit in LONGEST, of about equal length.
    Only a sentence that is longer itself is split, at its commas."""
    parts = []
    for sentence in SENTENCE_END.split(" ".join(text.split())):
        parts += [sentence] if len(sentence) <= LONGEST else re.split(r"(?<=[,;:])\s+|(?<=\s[–—])\s+", sentence)
    parts = [part for part in parts if re.search(r"\w", part)]
    left = sum(len(part) + 1 for part in parts)
    pieces = []
    while parts:
        share = left / -(-left // LONGEST)
        piece = parts.pop(0)
        while parts and len(piece) + 1 + len(parts[0]) <= LONGEST and len(piece) + len(parts[0]) / 2 < share:
            piece += " " + parts.pop(0)
        pieces.append(piece)
        left -= len(piece) + 1
    return pieces


def say(ming, whisper, texts, between, language, seed, folder):
    """[(wav, heard, slips)] for each text: the best of up to TRIES readings. `between` goes between sentences."""
    folder.mkdir()
    best, seen, todo = [None] * len(texts), [[] for _ in texts], list(range(len(texts)))
    for attempt in range(TRIES):
        again = []
        for index, wav in zip(todo, ming.speak([between.join(SENTENCE_END.split(texts[i])) for i in todo],
                                              folder / str(attempt), seed + attempt)):
            heard = align.hear(whisper, wav, language=language)
            slips = align.differences(heard, texts[index])
            if best[index] is None or align.misses(heard, texts[index]) < align.misses(best[index][1], texts[index]):
                best[index] = wav, heard, slips
            # Whisper writes numbers as digits. What it hears the same way twice is how it writes it (a name), not a
            # slip.
            if heard and (all(is_number(spoken) for _, spoken in slips) or slips in seen[index]):
                continue
            seen[index].append(slips)
            again.append(index)
        todo = again
        if not todo:
            break
    return best


def stretch(audio, rate, tempo, folder):
    """`audio` at `tempo` times its speed, at the same pitch."""
    if abs(tempo - 1) < 0.01:
        return audio
    sf.write(folder / "in.wav", audio, rate)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", folder / "in.wav", "-af", f"atempo={tempo:.4f}",
                    "-ar", str(rate), folder / "out.wav"], check=True)
    return sf.read(folder / "out.wav")[0]


def join(readings, texts, tempo, folder):
    """(audio, rate, words) of a scene made of its passages."""
    parts, words, at = [], [], align.LEAD_IN
    for index, ((wav, heard, _), text) in enumerate(zip(readings, texts)):
        audio, rate = sf.read(wav)
        start, end = align.bounds(audio, rate, heard)
        cut = audio[int(start * rate):int(end * rate)].copy()
        fade = np.linspace(0, 1, min(int(0.012 * rate), len(cut)))
        cut[:len(fade)] *= fade
        cut[-len(fade):] *= fade[::-1]
        said = stretch(cut, rate, tempo, folder)
        scale = len(said) / len(cut)
        if index == 0:
            parts.append(np.zeros(int(at * rate)))
        for word in align.spell(heard, text, punctuate=True):
            words.append({**word, **{key: round(at + min(max(word[key] - start, 0), end - start) * scale, 3)
                                     for key in ("s", "e")}})
        last = index == len(texts) - 1
        rest = align.TAIL if last else PAUSES["," if text[-1] in ",;:–—" else "."]
        parts += [said, np.zeros(int(rest * rate))]
        at += len(said) / rate + int(rest * rate) / rate
    return np.concatenate(parts), rate, words


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("workdir", type=Path)
    parser.add_argument("--voice", default="US_Emma")
    parser.add_argument("--only", nargs="*", help="scene ids to re-render")
    parser.add_argument("--seed", type=int, default=1, help="another seed reads the same text differently")
    parser.add_argument("--language", default="en")
    parser.add_argument("--model", default="small.en", help="faster-whisper model; small for other languages")
    parser.add_argument("--backend", choices=("cpu", "vulkan"))
    parser.add_argument("--speed", type=float, default=1.0, help="0.95 speaks a little slower")
    args = parser.parse_args()

    voice = voice_options(args.voice)
    if voice is None:
        parser.error(f"no voice called {args.voice!r}; there are {', '.join([*voices.BUILT_IN, *voices.saved()])}")
    out = args.workdir / "tts"
    out.mkdir(parents=True, exist_ok=True)
    ming, whisper = Ming(voice, args.language, args.backend), align.load_model(args.model)
    between, tempo = (" ", args.speed) if args.voice in voices.BUILT_IN else (BREATH, args.speed * CLONE_TEMPO)
    total = 0.0
    scenes = [(scene["id"], passages(scene["text"])) for scene in json.loads((args.workdir / "scenes.json").read_text())
              if not args.only or scene["id"] in args.only]
    if silent := [name for name, texts in scenes if not texts]:
        parser.error(f"no text to speak in {', '.join(silent)}")
    with tempfile.TemporaryDirectory() as folder:
        folder = Path(folder)
        readings = say(ming, whisper, [text for _, texts in scenes for text in texts], between, args.language, args.seed,
                       folder / ".all")
        for name, texts in scenes:
            mine, readings = readings[:len(texts)], readings[len(texts):]
            if not all(heard for _, heard, _ in mine):
                sys.exit(f"{name}: Ming said nothing in {TRIES} tries. Try another --seed.")
            audio, rate, words = join(mine, texts, tempo, folder)
            sf.write(folder / "scene.wav", audio, rate)
            length = len(audio) / rate
            level(folder / "scene.wav", out / f"{name}.wav", 0, length)
            (out / f"{name}.words.json").write_text(json.dumps(words))
            total += length
            print(f"{name:<20} {length:6.2f}s  {sum(len(text.split()) for text in texts)} words", flush=True)
            for written, spoken in (slip for _, _, slips in mine for slip in slips):
                print(f"  check: the script says {written!r}, heard {spoken!r}", flush=True)
    print(f"{'speech total':<20} {total:6.1f}s")
    if ming.spent:
        print(f"Ming spoke at {ming.spoken / ming.spent:.1f}x realtime on {ming.backends[0]}")
