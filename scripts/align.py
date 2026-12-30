"""Per-word timestamps for narration, by listening to it: neither a person nor Ming says when each word starts.

    bash python align.py <workdir> [--only 03_range 07_first] [--model small.en] [--language en]

Transcribes <workdir>/tts/<id>.wav with faster-whisper and writes <workdir>/tts/<id>.words.json. The scene's text
from scenes.json steers the transcription, and wherever the transcript lines up with the script word for word, the
script's spelling wins, so names and product terms match the cues in the scenario. teleprompter.py does
this after every take and narrate.py after every scene; run it by hand only for audio recorded some other way.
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
LEAD_IN = 0.15  # seconds kept before the first word
TAIL = 0.35     # seconds kept after the last word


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


def hear(model, wav, prompt="", language="en"):
    """[(text, start, end)] for each word spoken in `wav`; `prompt` steers the transcription and may be empty."""
    segments, _ = model.transcribe(decode(wav), language=language, initial_prompt=prompt or None,
                                   word_timestamps=True, condition_on_previous_text=False,
                                   vad_filter=True)  # without it, whisper invents speech in noise
    heard = []
    for word in (w for segment in segments for w in segment.words if w.word.strip()):
        if word.word.startswith("-") and heard:  # "forty-eight" comes back as "forty" and "-eight"
            text, start, _ = heard.pop()
            heard.append((text + word.word.strip(), start, word.end))
        else:
            heard.append((word.word.strip(), word.start, word.end))
    return heard


def compare(heard, script):
    """The heard words without punctuation, the script's words, and the matcher that lines the two up."""
    spoken = [text.strip(PUNCTUATION + "\"'“”‘’()") for text, _, _ in heard]
    written = re.findall(r"[\w'’-]+", script or "")
    return spoken, written, SequenceMatcher(None, [normalized(w) for w in spoken], [normalized(w) for w in written],
                                            autojunk=False)


def misses(heard, script):
    """How many words of `script` were not heard, or were heard without being in it, whichever is more."""
    spoken, written, matcher = compare(heard, script)
    return max(len(spoken), len(written)) - sum(block.size for block in matcher.get_matching_blocks())


def differences(heard, script):
    """[(what `script` says, what was heard)] for each passage where they differ; "" for nothing."""
    spoken, written, matcher = compare(heard, script)
    return [(" ".join(written[j1:j2]), " ".join(spoken[i1:i2])) for tag, i1, i2, j1, j2 in matcher.get_opcodes()
            if tag != "equal"]


def spell(heard, script, punctuate=False):
    """[{"w", "s", "e"}] for the heard words, spelled as in `script` where they line up with it; punctuation is its
    own token. With `punctuate`, for a script that was read out as written, those words take its punctuation too."""
    spoken, written, matcher = compare(heard, script)
    marks = [text[len(text.rstrip(PUNCTUATION)):] for text, _, _ in heard]
    printed = re.findall(rf"[\w'’-]+([{re.escape(PUNCTUATION)}]*)", script or "")
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal" or (tag == "replace" and i2 - i1 == j2 - j1):
            spoken[i1:i2] = written[j1:j2]
            if punctuate:
                marks[i1:i2] = printed[j1:j2]
    words = []
    for (_, start, end), word, trailing in zip(heard, spoken, marks):
        words.append({"w": word + ("" if trailing else " "), "s": start, "e": end})
        if trailing:
            words.append({"w": trailing + " ", "s": end, "e": end})
    return words


def align(model, wav, script, language="en"):
    """[{"w", "s", "e"}] for the speech in `wav`. `script` steers the transcription and fixes the spelling of what
    lines up with it; it may be empty."""
    return spell(hear(model, wav, script, language), script)


def trim(words, length):
    """(start, end, words) of the speech in a recording of `length` seconds: from just before the first word to just
    after the last, with the words' times counted from there. None when nobody speaks."""
    spoken = [word for word in words if word["w"].strip(PUNCTUATION + " ")]
    if not spoken:
        return None
    start, end = max(0.0, spoken[0]["s"] - LEAD_IN), min(length, spoken[-1]["e"] + TAIL)
    return start, end, [{**word, "s": max(0.0, word["s"] - start), "e": max(0.0, word["e"] - start)}
                        for word in words if word["s"] < end]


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
