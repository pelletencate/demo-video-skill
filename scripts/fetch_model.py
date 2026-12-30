"""Fetches what the voiceover needs, pinned, so narrate.py can run offline afterwards.

    HF_HOME=<dir> bash scripts/python scripts/fetch_model.py [--backend cpu|vulkan]

- audio.cpp, the program that runs Ming: a release build for this machine, checked against its SHA-256 and unpacked
  in $HF_HOME/audio.cpp (~/.cache/huggingface/audio.cpp by default)
- Ming 3.0 (1.7 GB), which speaks
- faster-whisper's small.en (0.5 GB), which finds each word in what it said. faster-whisper asks for the
  repository's main branch, so main is pointed at the pinned revision too.

narrate.py fetches what is missing by itself; run this to do it beforehand, as when building an image.
"""
import argparse
import ctypes.util
import hashlib
import os
import platform
import shutil
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path

from huggingface_hub import constants, hf_hub_download, snapshot_download

MING = ("audio-cpp/Ming-3.0-TTS-0.5B-GGUF", "2eb8d37c7f10672e69c8aa33091baa04c461b66c", "ming-3.0-tts-0.5b-q8_0.gguf")
WHISPER = ("Systran/faster-whisper-small.en", "d1d751a5f8271d482d14ca55d9e2deeebbae577f")
RELEASE = "v0.9.9"
# (system, machine, backend) -> the release's file and its SHA-256. Vulkan covers NVIDIA, AMD and Intel GPUs. The
# "portable" builds don't assume the instruction set of the machine they were built on.
BUILDS = {
    ("Darwin", "arm64", "cpu"): ("audio-v0.9.9-bin-macos-arm64-metal.tar.gz",
                                 "bf02f66333e74a22cf30423e9780e4a00f6de9c61ca3236073895c3ef4098e25"),
    ("Darwin", "x86_64", "cpu"): ("audio-v0.9.9-bin-macos-x64-cpu.tar.gz",
                                  "41bcd24b96cfc76e8e7fbe3622cbae846008826d15da76f737f89adffda185fc"),
    ("Linux", "x86_64", "cpu"): ("audio-v0.9.9-bin-ubuntu-x64-cpu-portable.tar.gz",
                                 "a5bd44b4b24f59fd2ad04f9ae9910c53ed6212cfda90ccdf045bad4fc2ad388f"),
    ("Linux", "x86_64", "vulkan"): ("audio-v0.9.9-bin-ubuntu-x64-vulkan-portable.tar.gz",
                                    "6c01ed5f6a6a6add1d15978ed91f4e229f0f10bbaa7f4a7eb1dd98f7ad8a4564"),
    ("Linux", "aarch64", "cpu"): ("audio-v0.9.9-b583f2ff-bin-ubuntu-arm64-cpu-portable.tar.gz",
                                  "2cef85296b8cc5152357400adb50a09d502b7c413675816f798ee06f0da084de"),
}


class Unavailable(Exception):
    """audio.cpp can't be had for a backend on this machine; the message says why."""


def backends():
    """What to try on this machine, best first. A Mac's GPU isn't listed: Ming took over twice as long on an M1 Pro's
    GPU as on its CPU."""
    gpu = platform.system() == "Linux" and ctypes.util.find_library("vulkan") and any(Path("/dev/dri").glob("renderD*"))
    return [backend for backend in (["vulkan"] if gpu else []) + ["cpu"]
            if (platform.system(), platform.machine(), backend) in BUILDS]


def audio_cpp(backend):
    """The audiocpp_cli that runs Ming on `backend`, downloaded first when it isn't there."""
    try:
        name, digest = BUILDS[platform.system(), platform.machine(), backend]
    except KeyError:
        raise Unavailable(f"audio.cpp has no {backend} build for {platform.system()} on {platform.machine()}") from None
    folder = Path(constants.HF_HOME) / "audio.cpp" / name.removesuffix(".tar.gz")
    program = folder / "audiocpp_cli"
    if program.exists():
        return program
    if constants.HF_HUB_OFFLINE:
        raise Unavailable(f"{program} is missing and downloads are off: run fetch_model.py --backend {backend}")
    folder.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder.parent) as temporary:
        archive, unpacked = Path(temporary) / name, Path(temporary) / "unpacked"
        url = f"https://github.com/0xShug0/audio.cpp/releases/download/{RELEASE}/{name}"
        try:
            with urllib.request.urlopen(url) as reply, archive.open("wb") as file:
                shutil.copyfileobj(reply, file)
        except OSError as error:
            raise Unavailable(f"{url} could not be downloaded ({error})") from error
        with archive.open("rb") as file:
            if hashlib.file_digest(file, "sha256").hexdigest() != digest:
                sys.exit(f"{url} is not the file this skill pins (its SHA-256 differs). Nothing was installed.")
        with tarfile.open(archive) as tar:
            tar.extractall(unpacked, filter="data")
        os.replace(unpacked, folder)
    return program


def ming():
    """Ming's GGUF file, downloaded first when it isn't cached."""
    repo, revision, name = MING
    return Path(hf_hub_download(repo, name, revision=revision))


def whisper():
    repo, revision = WHISPER
    snapshot = Path(snapshot_download(repo, revision=revision))
    ref = snapshot.parent.parent / "refs" / "main"
    ref.parent.mkdir(exist_ok=True)
    ref.write_text(revision)
    return snapshot


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--backend", nargs="*", choices=("cpu", "vulkan"), help="default: what this machine can use")
    for backend in parser.parse_args().backend or backends():
        print(audio_cpp(backend))
    print(ming())
    print(whisper())
