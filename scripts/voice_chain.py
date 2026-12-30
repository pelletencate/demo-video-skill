"""Turns a raw take of the user's voice into narration: noise out, the room's resonances tamed, dynamics evened.

    spectral noise reduction, learned from the take's own countdown (the room with nobody speaking)
    -> highpass 80 Hz
    -> one band compressor (dynamic EQ) per resonance in the room profile: it cuts a band only while that band
       rises above its own running level, which is when a harmonic of a moving pitch lands on a fixed resonance
    -> compressor (3:1, soft knee) at a fixed level
    -> loudness to TARGET_LUFS, then a limiter PLR dB above it, then a safety limiter at -1.5 dBFS
    -> a FADE fade in and out, so a scene doesn't pop in or out

Loudness is measured between stages (ffmpeg's ebur128), so every scene ends at the same loudness.
"""
import re
import subprocess
import tempfile
from pathlib import Path

import noisereduce
import numpy as np
import soundfile as sf

TARGET_LUFS = -16.0
PLR = 11.0          # peak-to-loudness ratio the limiter holds, typical for a voice-over
FADE = 0.05
# Reduce noise by at most ~15 dB: deeper, and the voice's own quiet highs go with it, as with a blanket denoiser.
NOISE_REDUCTION = 0.82


def band_filter(band):
    f, q = band["frequency"], band["q"]
    return (f"adynamicequalizer=dfrequency={f}:dqfactor={q}:tfrequency={f}:tqfactor={q}:mode=cutabove:auto=adaptive:"
            f"ratio={band['ratio']}:range={band['range']}:attack=5:release=80")


def loudness(source, filters, start, length):
    """Integrated loudness in LUFS of `length` seconds of `source` from `start`, through `filters`."""
    output = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-ss", f"{start:.3f}", "-t", f"{length:.3f}",
                             "-i", str(source), "-af",
                             f"{filters},ebur128", "-f", "null", "-"], capture_output=True, text=True, check=True).stderr
    return float(re.findall(r"I:\s+(-?[\d.]+) LUFS", output)[-1])


def quiet_parts(audio, rate):
    """The 50 ms stretches of `audio` within 3 dB of its quietest fifth: the room's steady noise, without the key
    press that starts a take or any other one-off sound."""
    size = int(0.05 * rate)
    frames = [audio[i:i + size] for i in range(0, len(audio) - size, size)]
    if not frames:
        return audio[:0]
    levels = np.array([20 * np.log10(np.sqrt(np.mean(frame ** 2)) + 1e-12) for frame in frames])
    return np.concatenate([f for f, level in zip(frames, levels) if level <= np.percentile(levels, 20) + 3])


def denoise(source, destination, start, length):
    """Writes `source` with its noise reduced. The noise sample is the quiet part of the take before the speech (the
    countdown), or after it when the countdown is too short; without either, the take is copied as it is."""
    audio, rate = sf.read(source)
    noise = quiet_parts(audio[:max(0, int((start - 0.25) * rate))], rate)
    if len(noise) < 0.4 * rate:
        noise = quiet_parts(audio[int((start + length + 0.3) * rate):], rate)
    if len(noise) >= 0.4 * rate:
        audio = noisereduce.reduce_noise(y=audio, sr=rate, y_noise=noise, stationary=True,
                                         prop_decrease=NOISE_REDUCTION, n_fft=2048)
    sf.write(destination, audio, rate, subtype="PCM_16")


def process(source, destination, bands=(), start=0.0, length=None):
    """Writes `destination`: `source`, from `start` for `length` seconds (the whole take by default), through the
    whole chain."""
    length = length or sf.info(source).duration - start
    with tempfile.TemporaryDirectory() as folder:
        clean = Path(folder) / "clean.wav"
        denoise(source, clean, start, length)
        eq = ",".join(["highpass=f=80", *map(band_filter, bands)])
        compressed = f"{eq},volume={-20 - loudness(clean, eq, start, length):.2f}dB," \
                     "acompressor=threshold=-26dB:ratio=3:attack=5:release=120:knee=6"
        limited = f"{compressed},volume={TARGET_LUFS - loudness(clean, compressed, start, length):.2f}dB," \
                  f"alimiter=limit={10 ** ((TARGET_LUFS + PLR) / 20):.4f}:level=false:attack=2:release=60"
        final = f"{limited},volume={TARGET_LUFS - loudness(clean, limited, start, length):.2f}dB," \
                f"alimiter=limit=0.84:level=false,afade=t=in:d={FADE},afade=t=out:st={length - FADE:.3f}:d={FADE}"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{start:.3f}", "-t", f"{length:.3f}", "-i", str(clean),
                        "-af", final, "-ar", "48000", "-ac", "1", "-c:a", "pcm_s16le", str(destination)], check=True)


def level(source, destination, start, length):
    """Writes `destination`: `source`, from `start` for `length` seconds, at the loudness process() gives a take, for
    speech that has no room, noise or uneven dynamics to fix."""
    limiter = "alimiter=limit=0.84:level=false"
    gain = f"volume={TARGET_LUFS - loudness(source, 'anull', start, length):.2f}dB,{limiter}"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{start:.3f}", "-t", f"{length:.3f}", "-i", str(source),
                    "-af", f"{gain},afade=t=in:d={FADE},afade=t=out:st={length - FADE:.3f}:d={FADE}",
                    "-ar", "48000", "-ac", "1", "-c:a", "pcm_s16le", str(destination)], check=True)
