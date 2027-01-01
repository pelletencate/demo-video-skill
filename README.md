# demo-video

A [Claude Code](https://claude.com/claude-code) skill that turns a web app feature into a narrated, subtitled demo video. Claude scripts real interactions in a real browser, writes and voices the narration, and burns in subtitles. Everything runs locally.

- **Browser:** [agent-browser](https://github.com/vercel-labs/agent-browser) drives and records the page.
- **Voice:** [Ming 3.0](https://huggingface.co/inclusionAI/Ming-3.0-tts-0.5B) speaks the narration, in a built-in voice or a clone of yours, through [audio.cpp](https://github.com/0xShug0/audio.cpp). Or you read it yourself off a browser teleprompter, optionally on camera. Either way [faster-whisper](https://github.com/SYSTRAN/faster-whisper) finds each word.
- **Assembly:** ffmpeg and Pillow join the takes, place the narration and burn in the subtitles.

## How it works

The narration is the clock, and the scenario names its steps, not words. Each step of a scene is a *beat* (`s.beat("open_filters", "click the Filters button")`); which word of the narration it waits for is decided afterwards and kept in `cues.json`.

Recording doesn't wait for the narration, and doesn't need one. Actions run back to back, and each beat is logged as a hold point, with a screenshot and the pointer's position for the teleprompter's storyboard. Assembly then freezes the frame at each hold point until the narration reaches the word placed on that beat. A two-minute video records in under a minute, and can record while the script is still being written.

Holds are stored by beat (or cue word), not by second, so the voice can change after the browser is recorded. The script is written scene by scene with the agent: it proposes a text from the scene's intent and beats, you answer by talking (hold a key) or just record your own words, and what you said is the script. The agent then checks that the words fit the beats, you confirm, and the words are placed. A generated voice goes through the same loop, with the agent's script read by the machine.

A magenta flash at each end of a take lines the recording's clock up with the logged cues. The pointer glides between targets and scrolls are animated, so every motion is recorded in full before a frame is frozen.

## Install

Clone it into your skills directory:

```bash
git clone https://github.com/pelletencate/demo-video-skill ~/.claude/skills/demo-video
```

Then ask Claude Code for a demo video of a feature. The skill checks its own requirements first (`scripts/preflight.sh`):

- `agent-browser`
- `ffmpeg` and `ffprobe` with libx264
- A Chrome that agent-browser finds (`agent-browser install` gets one)
- [`uv`](https://docs.astral.sh/uv/), which runs the Python scripts on Python 3.12 from `uv.lock`
- macOS, or Linux on x86_64 or ARM64
- Network access to GitHub and Hugging Face the first time, to download audio.cpp and the models (about 2.3 GB)
- A subtitle font: macOS's system font or DejaVu Sans (`fonts-dejavu-core` on Debian and Ubuntu), or `--font`
- Optional, on Linux: a GPU with a Vulkan driver, for Ming. Without one it runs on the CPU
- For recording your own voice: a camera and microphone, and a browser

## Preinstall it in an image

To make videos in a container or CI runner that has no network, or should not download a few GB per job, install the environment, audio.cpp and the models when the image is built, then point the scripts at them:

```dockerfile
COPY demo-video /opt/demo-video/skill
RUN cd /opt/demo-video/skill \
 && UV_PROJECT_ENVIRONMENT=/opt/demo-video/venv UV_PYTHON_INSTALL_DIR=/opt/demo-video/python \
    UV_PYTHON_PREFERENCE=only-managed UV_COMPILE_BYTECODE=1 uv sync --frozen \
 && HF_HOME=/opt/demo-video/hf /opt/demo-video/venv/bin/python scripts/fetch_model.py
ENV DEMO_VIDEO_VENV=/opt/demo-video/venv DEMO_VIDEO_HF_HOME=/opt/demo-video/hf
```

With `DEMO_VIDEO_VENV` set, `scripts/python` runs that environment with Hugging Face offline, so a missing model fails instead of downloading. `fetch_model.py` picks the audio.cpp builds the building machine can use; for an image that will run on a GPU the builder doesn't have, add `--backend cpu vulkan`. Chrome's sandbox usually can't start in a container; `AGENT_BROWSER_ARGS=--no-sandbox` turns it off. An image whose users add Chrome some way of their own can set `DEMO_VIDEO_CHROME_HINT` to that instruction, and the preflight prints it when Chrome is missing.

## Contents

- `SKILL.md`: the workflow Claude follows, from picking the story to reviewing the result.
- `scripts/preflight.sh`: checks everything above before any work starts.
- `scripts/python`: runs the Python scripts on the locked environment, or a preinstalled one.
- `scripts/narrate.py`: speaks each scene's narration with Ming, checks what was said against the script, and times its words.
- `scripts/voices.py`: saves a voice to clone, from a recording or a teleprompter take.
- `scripts/teleprompter.py` and `teleprompter.html`: record the narration in your own voice, and your face, one scene per take; shows each scene's storyboard and talks to the agent.
- `scripts/tp.py`: the agent's side of the teleprompter: watch events, propose a script, give a verdict, place beats.
- `scripts/align.py`: word timings for narration, with faster-whisper.
- `scripts/voice_chain.py`: turns a take into narration: noise reduction, the room's band compressors, compression, loudness, fades.
- `scripts/room.py`: room profiles: measures a room with a sweep (and a phone at the mouth), learns from the takes, re-processes them.
- `scripts/timing.py`: where each beat or cue falls in the narration, how a take is stretched to fit it, and `cues.json`.
- `scripts/recorder.py`: the scenario API (`Demo`, takes, scenes, beats, menu helpers) and the storyboard.
- `scripts/assemble.py`: freezes frames to the narration, adds subtitles, audio and the face bubble.
- `scripts/fetch_model.py`: fetches pinned versions of audio.cpp, Ming and faster-whisper's model.
- `references/example_scenario.py`: a full example scenario for a fictional app.

## License

MIT
