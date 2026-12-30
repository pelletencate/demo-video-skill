"""Room profiles: where a room, and the mic in it, colours the user's voice. Measured once, reused per demo.

    bash python room.py list
    bash python room.py devices                         # audio inputs, to pick --mic and --phone
    bash python room.py measure <room> --mic <name> [--phone <name>] [--volume 85]
    bash python room.py learn <room> <workdir>           # refine from the takes teleprompter.py recorded
    bash python room.py apply <room> <workdir>           # re-process every take with the profile's bands
    bash python room.py confirm <room> <Hz> [<Hz> ...]   # resonances the user found by ear (a tone generator)
    bash python room.py show <room>

A profile holds three kinds of evidence, and the bands chosen from them (see choose_bands):
- sweep, mic:   a sine sweep from the laptop's speakers, recorded by the mic the narration is recorded with.
- sweep, mouth: the same sweep recorded by a phone held where the user's mouth is. Sound paths are reciprocal,
                so this is the room between the user's mouth and the laptop, without the laptop mic's own colour.
- voice:        peaks in the user's own takes that stay put while their pitch moves, which a voice harmonic can't.
- ear:          frequencies the user heard ring, with a tone generator through the speakers.
`measure` needs macOS (afplay, avfoundation); `learn` and `apply` run anywhere.
Profiles live in ${XDG_CONFIG_HOME:-~/.config}/demo-video/rooms/<room>.json, outside any repository.
"""
import argparse
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
from datetime import date
from pathlib import Path

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).parent))  # python -I leaves the script's own directory out
from voice_chain import process  # noqa: E402

ROOMS = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "demo-video" / "rooms"
RATE = 48000
LO, HI = 150, 1000          # where a room's resonances can be cut without touching what makes a voice a voice
SWEEP_SECONDS, SWEEP_VOLUME = 8.0, 85
# Above this a room's response is a dense scatter of narrow peaks, not resonances; only the voice is evidence there.
MODAL_LIMIT = 520


# -- profiles -------------------------------------------------------------------------------

def path_of(room):
    return ROOMS / f"{re.sub(r'[^a-z0-9]+', '-', room.lower()).strip('-')}.json"


def load(room):
    path = path_of(room)
    if path.exists():
        return json.loads(path.read_text())
    return {"name": room, "sweep": {}, "voice": None, "ear": [], "bands": []}


def save(profile):
    ROOMS.mkdir(parents=True, exist_ok=True)
    profile["updated"] = date.today().isoformat()
    profile["bands"] = choose_bands(profile)
    path_of(profile["name"]).write_text(json.dumps(profile, indent=1))


def bands_of(room):
    """The bands to process takes with, or none when there is no such room."""
    return load(room)["bands"] if room else []


# -- analysis -------------------------------------------------------------------------------

def envelope_residual(freqs, db):
    """Level above the 1/3-octave average around each frequency."""
    return np.array([db[i] - db[(freqs >= f * 2 ** (-1 / 6)) & (freqs <= f * 2 ** (1 / 6))].mean()
                     for i, f in enumerate(freqs)])


def find_peaks(freqs, residual, threshold):
    """Local maxima (over +-2 Hz) above `threshold` dB, with interpolated frequency and -3 dB Q."""
    step = max(1, int(round(2 / (freqs[1] - freqs[0]))))
    found = []
    for k in range(step, len(freqs) - step):
        b = residual[k]
        if b > threshold and b == residual[k - step:k + step + 1].max():
            a, c = residual[k - 1], residual[k + 1]
            offset = 0.5 * (a - c) / (a - 2 * b + c) if a - 2 * b + c else 0
            lo, hi = k, k
            while lo > 0 and residual[lo] > b - 3:
                lo -= 1
            while hi < len(residual) - 1 and residual[hi] > b - 3:
                hi += 1
            f = freqs[k] + offset * (freqs[1] - freqs[0])
            found.append({"frequency": round(float(f), 1), "boost": round(float(b), 1),
                          "q": round(float(f / max(freqs[hi] - freqs[lo], freqs[1] - freqs[0])), 1)})
    return found


def sweep_signal():
    t = np.arange(int(RATE * SWEEP_SECONDS)) / RATE
    rate = SWEEP_SECONDS / np.log(20000 / 20)
    sweep = np.sin(2 * np.pi * 20 * rate * (np.exp(t / rate) - 1))
    fade = int(0.05 * RATE)
    sweep[:fade] *= np.hanning(2 * fade)[:fade]
    sweep[-fade:] *= np.hanning(2 * fade)[fade:]
    inverse = sweep[::-1] * np.exp(-t / rate)  # time-reversed, -6 dB/octave: deconvolves an exponential sweep
    return np.concatenate([np.zeros(RATE), 0.9 * sweep, np.zeros(3 * RATE)]), inverse


def analyse_sweep(recording, inverse):
    """Resonances, reflections and decay from one recording of the sweep."""
    n = 1 << int(np.ceil(np.log2(len(recording) + len(inverse))))
    ir = np.fft.irfft(np.fft.rfft(recording, n) * np.fft.rfft(inverse, n), n)
    peak = int(np.argmax(abs(ir)))
    h = ir[peak - 48:peak + RATE] / abs(ir[peak])
    tail = int(0.1 * RATE)
    windowed = h.copy()
    windowed[-tail:] *= np.hanning(2 * tail)[tail:]
    size = 1 << 20
    freqs = np.fft.rfftfreq(size, 1 / RATE)
    db = 20 * np.log10(abs(np.fft.rfft(windowed, size)) + 1e-12)
    band = (freqs >= LO * 0.8) & (freqs <= HI * 1.25)
    residual = envelope_residual(freqs[band], db[band])
    keep = (freqs[band] >= LO) & (freqs[band] <= HI)
    resonances = find_peaks(freqs[band][keep], residual[keep], 2.5)

    level = np.convolve(abs(h), np.ones(5) / 5, "same")
    level_db = 20 * np.log10(level + 1e-9)
    reflections = sorted(({"ms": round((i - 48) / RATE * 1000, 2), "level": round(float(level_db[i]), 1)}
                          for i in range(48 + int(0.0005 * RATE), 48 + int(0.025 * RATE))  # nearer is the laptop's body
                          if level_db[i] == level_db[i - 12:i + 13].max() and level_db[i] > -24),
                         key=lambda r: -r["level"])[:8]

    spectrum = np.fft.rfft(h, 1 << 17)
    fine = np.fft.rfftfreq(1 << 17, 1 / RATE)

    def decay(centre):
        sigma = centre / 1.41 / 2.355  # an octave-wide Gaussian band: smooth, so it doesn't ring itself
        x = np.fft.irfft(spectrum * np.exp(-0.5 * ((fine - centre) / sigma) ** 2), 1 << 17)[:RATE]
        energy = np.cumsum((x ** 2)[::-1])[::-1]
        energy = 10 * np.log10(energy / energy.max() + 1e-15)
        return round(3 * (int(np.argmax(energy < -25)) - int(np.argmax(energy < -5))) / RATE * 1000)

    return {"resonances": resonances, "reflections": reflections,
            "decay_ms": {str(f): decay(f) for f in (125, 250, 500, 1000, 2000, 4000)}}


def pitch(frame):
    frame = frame - frame.mean()
    ac = np.correlate(frame, frame, "full")[len(frame) - 1:]
    lo, hi = RATE // 400, RATE // 60  # from deep voices to children's
    lag = lo + int(np.argmax(ac[lo:hi]))
    return RATE / lag if ac[lag] > 0.4 * ac[0] else None


def analyse_voice(takes):
    """Peaks in the user's speech, and how well each survives a change of pitch.

    Voiced frames are split into thirds by pitch. A voice harmonic moves with the pitch and averages out of at least
    one third; a resonance of the room or mic stays at the same frequency in all three ("steady").
    """
    size, hop, centre = 16384, 2048, int(0.04 * RATE)
    window = np.hanning(size)
    spectra, pitches, seconds = [], [], 0.0
    for audio in takes:
        level = np.sqrt(np.mean(audio ** 2))
        for start in range(0, len(audio) - size, hop):
            segment = audio[start:start + size]
            middle = segment[size // 2 - centre // 2:size // 2 + centre // 2]
            if np.sqrt(np.mean(middle ** 2)) < 1.5 * level:
                continue
            p = pitch(middle)
            if p:
                spectra.append(np.abs(np.fft.rfft(segment * window)) ** 2)
                pitches.append(p)
        seconds += len(audio) / RATE
    if len(spectra) < 30:
        raise SystemExit(f"only {len(spectra)} voiced frames: record more before learning from the voice")
    spectra, pitches = np.array(spectra), np.array(pitches)
    freqs = np.fft.rfftfreq(size, 1 / RATE)
    band = (freqs >= LO * 0.8) & (freqs <= HI * 1.25)
    keep = (freqs[band] >= LO) & (freqs[band] <= HI)

    def residual(rows):
        return envelope_residual(freqs[band], 10 * np.log10(rows.mean(axis=0)[band] + 1e-12))[keep]

    edges = np.percentile(pitches, [0, 33.3, 66.7, 100])
    thirds = [residual(spectra[(pitches >= a) & (pitches <= b)]) for a, b in zip(edges[:-1], edges[1:])]
    overall = residual(spectra)
    peaks = find_peaks(freqs[band][keep], overall, 2.5)
    for peak in peaks:
        i = int(np.argmin(abs(freqs[band][keep] - peak["frequency"])))
        peak["thirds"] = [round(float(t[max(0, i - 1):i + 2].max()), 1) for t in thirds]
        peak["steady"] = min(peak["thirds"]) >= 1.5
    return {"peaks": peaks, "voiced_frames": len(spectra), "seconds": round(seconds, 1),
            "pitch_hz": [round(float(v)) for v in np.percentile(pitches, [10, 50, 90])]}


def choose_bands(profile):
    """One band compressor per resonance with enough evidence behind it.

    Evidence within max(5 Hz, 1.5%) is the same resonance. Sweep peaks count below MODAL_LIMIT only. Points: a steady peak in the voice 1, plus 1 when the
    takes hold 150 voiced frames or more (fewer leave each pitch third noisy), plus 1 when it stays 4 dB up in every
    third; a peak at the mouth 1, or 2 from +5 dB up; a peak at the mic 1; a frequency the user confirmed by ear 2. Two points make a band; the ten with the
    most evidence are kept. The cut a band may make follows the largest boost seen, up to 8 dB. Neighbours closer
    than 15 Hz get narrow bands, so they stay apart.
    """
    evidence = []
    for source, points in (("mouth", None), ("mic", 1.0)):
        for peak in (profile["sweep"].get(source) or {}).get("resonances", []):
            if peak["frequency"] > MODAL_LIMIT:
                continue
            score = points if points is not None else (2.0 if peak["boost"] >= 5 else 1.0)
            evidence.append({**peak, "source": source, "score": score})
    voice = profile.get("voice") or {}
    for peak in voice.get("peaks", []):
        if peak["steady"]:
            score = 1.0 + (voice["voiced_frames"] >= 150) + (min(peak["thirds"]) >= 4)
            evidence.append({**peak, "source": "voice", "score": score})
    for frequency in profile.get("ear", []):  # how much it rings comes from the other evidence, if any
        evidence.append({"frequency": frequency, "boost": 4.0, "q": 14.0, "source": "ear", "score": 2.0})
    clusters = []
    for item in sorted(evidence, key=lambda e: e["frequency"]):
        if clusters and item["frequency"] - clusters[-1][-1]["frequency"] <= max(5, 0.015 * item["frequency"]):
            clusters[-1].append(item)
        else:
            clusters.append([item])
    bands = []
    for cluster in clusters:
        best = {}
        for item in cluster:  # each source counts once per resonance
            if item["score"] > best.get(item["source"], {"score": -1})["score"]:
                best[item["source"]] = item
        score = sum(item["score"] for item in best.values())
        if score < 2:
            continue
        measured = [item["boost"] for source, item in best.items() if source != "ear"]
        boost = max(measured or [best["ear"]["boost"]])
        bands.append({"frequency": round(float(np.mean([i["frequency"] for i in best.values()])), 1),
                      "q": float(np.clip(np.median([i["q"] for i in best.values()]), 8, 30)),
                      "ratio": 4 if boost >= 4 else 2.5, "range": int(np.clip(round(boost + 1), 3, 8)),
                      "boost": boost, "score": score, "evidence": sorted(best)})
    bands = sorted(bands, key=lambda b: (-b["score"], -b["boost"]))[:10]
    bands.sort(key=lambda b: b["frequency"])
    for a, b in zip(bands, bands[1:]):
        if b["frequency"] - a["frequency"] < 15:
            a["q"] = b["q"] = max(a["q"], b["q"], 25.0)
    return bands


# -- measuring ------------------------------------------------------------------------------

def devices():
    listing = subprocess.run(["ffmpeg", "-hide_banner", "-f", "avfoundation", "-list_devices", "true", "-i", ""],
                             capture_output=True, text=True).stderr
    audio = listing[listing.index("audio devices"):]
    return {int(i): name.strip() for i, name in re.findall(r"\[(\d+)\] ([^\n]+?)(?:\s+\[uid:[^\]]*\])?$", audio, re.M)}


def device_index(name):
    matches = [i for i, device in devices().items() if name.lower() in device.lower()]
    if len(matches) != 1:
        raise SystemExit(f"{len(matches)} audio inputs match {name!r}: {devices()}")
    return matches[0]


def record(index, path, seconds=None):
    return subprocess.Popen(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "avfoundation",
                             "-i", f":{index}", *(["-t", str(seconds)] if seconds else []), "-ac", "1",
                             "-ar", str(RATE), "-c:a", "pcm_s16le", str(path)], stdin=subprocess.DEVNULL)


def wait_for_audio(path, timeout=180):
    """Waits until `path` carries sound: a phone's microphone delivers nothing until it is confirmed on the phone."""
    print("waiting for the phone's microphone; confirm it on the phone if it asks…", flush=True)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if path.exists() and path.stat().st_size > 200_000:
            tail = np.frombuffer(path.read_bytes()[-RATE * 2:], np.int16)
            if abs(tail).max() > 30:
                return
        time.sleep(1)
    raise SystemExit("no sound from the phone's microphone")


def volume(level=None):
    if level is None:
        return int(subprocess.run(["osascript", "-e", "output volume of (get volume settings)"],
                                  capture_output=True, text=True, check=True).stdout)
    subprocess.run(["osascript", "-e", f"set volume output volume {level}"], check=True)
    return level


def measure(profile, mic, phone, level):
    signal_, inverse = sweep_signal()
    with tempfile.TemporaryDirectory() as folder:
        folder = Path(folder)
        sf.write(folder / "sweep.wav", signal_, RATE, subtype="PCM_16")
        phone_recording = None
        if phone:
            phone_recording = record(device_index(phone), folder / "mouth.wav")
            wait_for_audio(folder / "mouth.wav")
        before = volume()
        try:
            volume(level)
            mic_recording = record(device_index(mic), folder / "mic.wav", len(signal_) / RATE + 2)
            subprocess.run(["afplay", str(folder / "sweep.wav")], check=True)
            mic_recording.wait()
        finally:
            volume(before)
            if phone_recording:
                phone_recording.send_signal(signal.SIGINT)
                phone_recording.wait()
        profile["mic"] = mic
        profile["sweep"] = {"measured": date.today().isoformat(),
                            "mic": analyse_sweep(sf.read(folder / "mic.wav")[0], inverse),
                            "mouth": phone_recording and analyse_sweep(sf.read(folder / "mouth.wav")[0], inverse)}


def takes(workdir):
    """The speech in every take teleprompter.py recorded, trimmed as it was."""
    for meta_path in sorted((workdir / "voice").glob("*.json")):
        meta = json.loads(meta_path.read_text())
        audio, rate = sf.read(meta_path.with_suffix(".raw.wav"))
        yield meta_path.stem, meta, audio[int(meta["start"] * rate):int(meta["end"] * rate)]


def show(profile):
    print(f"room {profile['name']!r}, mic {profile.get('mic', '?')}, updated {profile.get('updated', 'never')}")
    for source in ("mic", "mouth"):
        result = profile["sweep"].get(source)
        if result:
            print(f"  sweep at the {source}: decay {result['decay_ms']} ms; reflections "
                  + ", ".join(f"{r['ms']} ms ({r['level']} dB)" for r in result["reflections"][:4]))
    voice = profile.get("voice")
    if voice:
        print(f"  voice: {voice['seconds']}s of takes, {voice['voiced_frames']} voiced frames, "
              f"pitch {voice['pitch_hz'][0]}-{voice['pitch_hz'][2]} Hz")
    print(f"  {len(profile['bands'])} band(s):")
    for band in profile["bands"]:
        print(f"    {band['frequency']:7.1f} Hz  +{band['boost']:.1f} dB  Q {band['q']:.0f}  cut up to {band['range']} dB"
              f"  evidence: {', '.join(band['evidence'])}")


def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list")
    commands.add_parser("devices")
    for name in ("show", "measure", "learn", "apply", "confirm"):
        command = commands.add_parser(name)
        command.add_argument("room")
        if name == "measure":
            command.add_argument("--mic", required=True, help="part of the recording mic's name (room.py devices)")
            command.add_argument("--phone", help="part of the name of a phone's mic held where the mouth is")
            command.add_argument("--volume", type=int, default=SWEEP_VOLUME,
                                 help="system output volume for the sweep, 0-100")
        if name in ("learn", "apply"):
            command.add_argument("workdir", type=Path)
        if name == "confirm":
            command.add_argument("frequencies", type=float, nargs="+")
    args = parser.parse_args()

    if args.command == "list":
        for path in sorted(ROOMS.glob("*.json")):
            profile = json.loads(path.read_text())
            print(f"{profile['name']:<24} mic {profile.get('mic', '?'):<28} {len(profile['bands'])} bands, "
                  f"updated {profile.get('updated')}")
    elif args.command == "devices":
        for index, name in devices().items():
            print(f"[{index}] {name}")
    elif args.command == "show":
        show(load(args.room))
    elif args.command == "measure":
        profile = load(args.room)
        measure(profile, args.mic, args.phone, args.volume)
        save(profile)
        show(profile)
    elif args.command == "learn":
        profile = load(args.room)
        profile["voice"] = analyse_voice([audio for _, _, audio in takes(args.workdir)])
        save(profile)
        show(profile)
    elif args.command == "confirm":
        profile = load(args.room)
        profile["ear"] = sorted(set(profile.get("ear", [])) | set(args.frequencies))
        save(profile)
        show(profile)
    elif args.command == "apply":
        bands = bands_of(args.room)
        for scene, meta, _ in takes(args.workdir):
            process(args.workdir / "voice" / f"{scene}.raw.wav", args.workdir / "tts" / f"{scene}.wav", bands,
                    meta["start"], meta["end"] - meta["start"])
            print(f"{scene}: processed with {len(bands)} band(s)")


if __name__ == "__main__":
    main()
