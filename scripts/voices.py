"""Saved voices: a few seconds of someone speaking, which narrate.py --voice <name> speaks in.

    bash python voices.py list
    bash python voices.py add <name> <recording> [--text "what is said in it"]     any audio or video file
    bash python voices.py add <name> --take <workdir> <scene>                      a take teleprompter.py recorded

Clone only the voice of someone who agreed to it. Ming copies what it hears, so record 15 to 19 seconds of natural
speech in a quiet room. A longer recording is cut at the end of a sentence. Ming also needs to know exactly what is
said in the sample: `add` transcribes it and prints it. When a word is wrong, add the voice again with --text.
Voices live in ${XDG_CONFIG_HOME:-~/.config}/demo-video/voices/<name>/, outside any repository.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))  # python -I leaves the script's own directory out
import numpy as np  # noqa: E402
import soundfile as sf  # noqa: E402
from align import TAIL, align, bounds, load_model, syllables, trim  # noqa: E402
from timing import narration_length  # noqa: E402
from voice_chain import level, process  # noqa: E402

VOICES = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "demo-video" / "voices"
BUILT_IN = ("US_Emma", "US_James", "UK_George", "UK_Charlotte")
# Seconds. The sample shares Ming's limited context with the speech it generates: 35 s didn't fit. Of one speaker, 17 and
# 18 s gave no dropped words in 6 readings, and 11 s gave some in 2 of 3.
SHORTEST, LONGEST = 4.0, 19.0


def folder_of(name):
    return VOICES / re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def sample_of(name):
    """(wav, what is said in it) of a saved voice, or None when there is no such voice."""
    folder = folder_of(name)
    if not (folder / "voice.json").exists():
        return None
    return folder / "sample.wav", json.loads((folder / "voice.json").read_text())["text"]


def pace_of(name):
    """Syllables per second in a saved voice's sample, without its pauses; None when it isn't known."""
    path = folder_of(name) / "voice.json"
    return json.loads(path.read_text()).get("pace") if name not in BUILT_IN and path.exists() else None


def pace(words):
    """Syllables per second of what is said in `words`, leaving out pauses."""
    spoken = [word for word in words if syllables(word["w"])]
    pauses = sum(gap for one, two in zip(spoken, spoken[1:]) if (gap := two["s"] - one["e"]) > 0.15)
    return round(sum(syllables(word["w"]) for word in spoken) / (spoken[-1]["e"] - spoken[0]["s"] - pauses), 2)


def saved():
    return [json.loads(path.read_text())["name"] for path in sorted(VOICES.glob("*/voice.json"))]


def excerpt(words, start, end):
    """(end, text) of what fits in LONGEST seconds from `start`: up to the last sentence that ends in it, or else up
    to the last word that does."""
    if end - start <= LONGEST:
        return end, "".join(word["w"] for word in words).strip()
    fitting = [i for i, word in enumerate(words) if word["e"] - start <= LONGEST - TAIL]
    sentences = [i for i in fitting if words[i]["w"].strip() in {".", "?", "!"} and words[i]["e"] - start >= SHORTEST]
    last = (sentences or fitting)[-1]
    following = words[last + 1]["s"]
    return min(words[last]["e"] + TAIL, following), "".join(word["w"] for word in words[:last + 1]).strip()


def add(name, source, text, clean, model, language):
    """Saves the voice in `source`; `clean` when it is a recording voice_chain has not been over yet."""
    with tempfile.TemporaryDirectory() as folder:
        wav, sample = Path(folder) / "source.wav", Path(folder) / "sample.wav"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(source), "-vn", "-ac", "1", "-ar", "48000",
                        "-c:a", "pcm_s16le", str(wav)], check=True)
        words = align(load_model(model), wav, text, language, punctuate=bool(text))
        speech = trim(words, narration_length(wav))
        if speech is None:
            sys.exit(f"No speech in {source}.")
        start, end, _ = speech
        end, said = excerpt(words, start, end)
        if end - start < SHORTEST:
            sys.exit(f"Only {end - start:.1f}s of speech in {source}; a voice needs at least {SHORTEST:.0f}s.")
        inside = [word for word in words if word["s"] < end and syllables(word["w"])]
        if clean:
            process(wav, sample, (), start, end - start)
        else:
            level(wav, sample, start, end - start)
        # Ming goes on from how the sample ends: after a breath it starts with noise, and after even 0.05 s of silence
        # it leaves some short phrases unsaid. So the sample ends as its last sound fades.
        audio, rate = sf.read(sample)
        heard = [(word["w"], word["s"] - start, word["e"] - start) for word in inside]
        audio = audio[:int(bounds(audio, rate, heard, quietest=28, after=0.01)[1] * rate)]
        audio[-int(0.005 * rate):] *= np.linspace(1, 0, int(0.005 * rate))
        sf.write(sample, audio, rate, subtype="PCM_16")
        target = folder_of(name)
        target.mkdir(parents=True, exist_ok=True)
        (target / "sample.wav").write_bytes(sample.read_bytes())
        voice = {"name": name, "text": said, "pace": pace(inside)}
        (target / "voice.json").write_text(json.dumps(voice, ensure_ascii=False, indent=1))
    print(f"{name}: {end - start:.1f}s in {target}\nsays: {said}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list")
    adding = commands.add_parser("add")
    adding.add_argument("name")
    adding.add_argument("recording", type=Path, nargs="?")
    adding.add_argument("--take", nargs=2, metavar=("WORKDIR", "SCENE"))
    adding.add_argument("--text", default="")
    adding.add_argument("--model", default="small.en")
    adding.add_argument("--language", default="en")
    args = parser.parse_args()
    if args.command == "list":
        print("built in:", ", ".join(BUILT_IN))
        print("saved:   ", ", ".join(saved()) or "none")
    elif bool(args.recording) == bool(args.take):
        parser.error("give either a recording or --take <workdir> <scene>")
    elif args.name in BUILT_IN or not folder_of(args.name).name or folder_of(args.name) == VOICES:
        parser.error(f"{args.name!r} can't be the name of a saved voice")
    elif args.take:
        workdir, scene = Path(args.take[0]), args.take[1]
        if not (workdir / "voice" / f"{scene}.json").exists():
            parser.error(f"{scene} has no take in {workdir}: record it with teleprompter.py first")
        said = json.loads((workdir / "voice" / f"{scene}.json").read_text())["text"]
        add(args.name, workdir / "tts" / f"{scene}.wav", args.text or said, False, args.model, args.language)
    else:
        add(args.name, args.recording, args.text, True, args.model, args.language)
