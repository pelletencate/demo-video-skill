"""Per-word timestamps for narration recorded by a person, in the format narrate.py writes.

    bash python align.py <workdir> [--only 03_range 07_first] [--model small.en] [--language en]

Transcribes <workdir>/tts/<id>.wav with faster-whisper and writes <workdir>/tts/<id>.words.json. The scene's text
from scenes.json steers the transcription, and wherever the transcript lines up with the script word for word, the
script's spelling wins, so names and product terms match the cues in the scenario. teleprompter.py calls align()
after every take; run this by hand only for audio recorded some other way.
"""
import argparse
import json
import re
import subprocess
from difflib import SequenceMatcher
from pathlib import Path

import numpy as np
from faster_whisper import WhisperModel

PUNCTUATION = ".,?!:;…"


def load_model(name="small.en"):
    return WhisperModel(name, device="cpu", compute_type="int8")


def normalized(word):
    return re.sub(r"[^\w]", "", word.lower())


def decode(wav):
    """The samples of `wav` as 16 kHz mono floats, decoded by ffmpeg: faster-whisper's own decoder needs a PyAV that
    matches it exactly."""
    pcm = subprocess.run(["ffmpeg", "-v", "error", "-i", str(wav), "-f", "f32le", "-ac", "1", "-ar", "16000", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(pcm, np.float32)


def transcribe(model, wav, language="en"):
    """What is said in `wav`, as plain text."""
    segments, _ = model.transcribe(decode(wav), language=language, condition_on_previous_text=False, vad_filter=True)
    return " ".join(segment.text.strip() for segment in segments)


def align(model, wav, script, language="en"):
    """[{"w", "s", "e"}] for the speech in `wav`; punctuation is its own token, as Kokoro's is. `script` steers the
    transcription and fixes the spelling of what lines up with it; it may be empty."""
    segments, _ = model.transcribe(decode(wav), language=language, initial_prompt=script or None,
                                   word_timestamps=True, condition_on_previous_text=False,
                                   vad_filter=True)  # without it, whisper invents speech in noise
    heard = []
    for word in (w for segment in segments for w in segment.words if w.word.strip()):
        if word.word.startswith("-") and heard:  # "forty-eight" comes back as "forty" and "-eight"
            text, start, _ = heard.pop()
            heard.append((text + word.word.strip(), start, word.end))
        else:
            heard.append((word.word.strip(), word.start, word.end))
    spoken = [text.strip(PUNCTUATION + "\"'“”‘’()") for text, _, _ in heard]
    written = re.findall(r"[\w'’-]+", script or "")
    for tag, i1, i2, j1, j2 in SequenceMatcher(None, [normalized(w) for w in spoken], [normalized(w) for w in written],
                                               autojunk=False).get_opcodes():
        if tag == "equal" or (tag == "replace" and i2 - i1 == j2 - j1):
            spoken[i1:i2] = written[j1:j2]
    words = []
    for (text, start, end), word in zip(heard, spoken):
        trailing = text[len(text.rstrip(PUNCTUATION)):]
        words.append({"w": word + ("" if trailing else " "), "s": start, "e": end})
        if trailing:
            words.append({"w": trailing + " ", "s": end, "e": end})
    return words


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("workdir", type=Path)
    parser.add_argument("--only", nargs="*", help="scene ids to align")
    parser.add_argument("--model", default="small.en")
    parser.add_argument("--language", default="en")
    args = parser.parse_args()
    model = load_model(args.model)
    for scene in json.loads((args.workdir / "scenes.json").read_text()):
        if args.only and scene["id"] not in args.only:
            continue
        wav = args.workdir / "tts" / f"{scene['id']}.wav"
        words = align(model, wav, scene.get("text", ""), args.language)
        wav.with_suffix(".words.json").write_text(json.dumps(words))
        print(f"{scene['id']:<20} {len([w for w in words if w['w'].strip(PUNCTUATION + ' ')])} words")
