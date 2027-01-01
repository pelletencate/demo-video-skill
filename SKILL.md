---
name: demo-video
description: Produce a narrated, subtitled screen-recorded demo video of a web app feature — scripted browser interactions recorded with agent-browser, a voiceover generated locally with Ming 3.0 (optionally in a clone of the user's voice) or read by the user (voice and face) off a browser teleprompter, and subtitles burned in with ffmpeg. Use whenever the user wants a demo video, walkthrough, screencast, feature tour, explainer or recorded demo of something in their app, wants to "show" a feature to a team, customers or stakeholders as a video, or asks for a voiceover or subtitles on a recording — even if they don't say "skill" or name any of these tools.
---

# Demo video

Turns a feature into a short video: real interactions in a real browser, a voiceover that explains what is on screen, and subtitles. Everything runs locally: agent-browser records, Ming 3.0 speaks (or the user does, on a teleprompter), faster-whisper finds each word, ffmpeg and Pillow assemble.

The one idea that makes it work: **the narration is the clock, and the scenario names its steps, not words.** The scenario marks each step of a scene as a *beat* (`s.beat("open_filters", "click the Filters button")`) and records without waiting for anyone: actions run back to back, and assembly freezes the frame wherever the narration needs more time. Which word of the narration a beat waits for is decided afterwards, once there is a narration, and kept in `cues.json`. So the browser can be recorded while the voiceover is still being written, and the voice can change without recording the browser again. Never time narration to a recording; a recording's pace drifts, a WAV's doesn't.

## Tools

This skill's scripts sit in `scripts/` under its base directory, the one shown as "Base directory for this skill" when it loaded; the example scenario sits in `references/` there. Each shell command starts afresh, so a variable exported in one is gone in the next: start every command that needs them with `export SCRIPTS=<base directory>/scripts DEMO=<demo directory>;` (below), as here for the preflight:

```bash
export SCRIPTS=<base directory>/scripts; bash $SCRIPTS/preflight.sh
```

It checks for `agent-browser` and a Chrome for it, `ffmpeg`/`ffprobe` with libx264, and the Python environment, audio.cpp and the speech models: either preinstalled (`DEMO_VIDEO_VENV` is set), or `uv` (which runs the scripts on Python 3.12 whatever the system Python is) plus access to GitHub and Hugging Face. **If it exits non-zero, stop**: tell the user what is missing and how to install it, and don't start on the script, the data or the recording. Don't substitute another TTS engine, recorder or a silent video without asking — the result would not be what they asked for. Its warnings (such as no system font) don't block; mention them.

`$SCRIPTS/python` runs the Python scripts below on the environment the skill's `uv.lock` pins; scenarios read `$SCRIPTS` too. Keep all working files in one demo directory (`DEMO`, an absolute path) in the scratchpad, outside the repository. If you can write only inside the repository, or the video is to be attached to a pull request from there, use a folder in it that git ignores instead: `tmp/demo-video/<name>` when `git check-ignore -q tmp/demo-video` succeeds, otherwise another folder it confirms is ignored, so nothing in it can be committed. Don't edit `.gitignore` for this without asking.

## Workflow

### 1. Understand the feature and pick the story

Read what describes the feature: its user-facing copy (labels, tooltips, help pages) and, when you have the source, the diff and the plan or PR description. Without the source, explore the running app. The tooltips usually define the columns and options better than anything else — the narration should agree with them word for word on what a number means.

Pick a protagonist (a fictional business that would really use the feature) and a question the feature answers for them. A demo that walks one concrete scenario from question to answer beats a tour of every control.

Ask the user only what changes the video: audience (customers or the team) and target length. **Always ask who narrates, as its own question**: a generated voice, a clone of their own voice, or the user themselves on the teleprompter (step 6), with their face in a bubble or voice only. Defaults: customers, ~3 minutes, `US_Emma`. A clone is never the default: use one only when the user asks for it or picks it. Reading it themselves needs them at their computer, so it isn't the default either, and a subagent or a run without check-ins uses `US_Emma`. Skip the questions they have already answered or made moot — someone who asked for the whole thing end to end without check-ins, or who is clearly not around to answer, gets the defaults and no outline review.

### 2. Make demo data that tells the story

Empty or random data makes a feature look broken. Build data whose numbers make each point on screen obvious: edge cases visible on the first screen, totals that change visibly when an option flips.

- **Isolate it.** Never record on the user's real or everyday development data. When you can run the app, give it its own data store and port; for a hosted app, use a test account, workspace or staging site the user names. Look for the project's own conventions first (agent instructions, setup guides, existing sample data). If the project has a way to load sample data, add a reusable demo data set to it rather than a one-off script — the next demo then costs nothing. Ask before committing it. When there is no other way in, enter the data through the app's own screens.
- **Date everything relative to today**, so the demo never goes stale.
- **History needs time travel.** Many apps refuse to create records in the past, or stamp them with the current time. Where the app's test tools can fake the clock, create each record at the moment it would really have been created, and watch for values that were cached or computed before the clock moved. Where they can't, use an import or pick a story that needs no history.
- **Make it repeatable.** Keep a snapshot of the clean starting state, or a script that restores it, so a retake after a fix starts from the same data.
- Then open the page and check every number you plan to mention.

### 3. Outline the scenes

Write `DEMO/scenes.json`: `[{"id": "01_intro", "intent": "…"}, …]`. One scene per idea, 10–15 scenes, ids sorted in playing order. The `intent` is one line: what is shown and the one claim the scene makes. There is no script yet; it is written scene by scene in step 6, with the user.

- **Open with the feature, and what it answers.** The first scene names the feature and the question only it answers; check the app's sibling features (other reports, other settings pages) before settling on it.
- **Write for the stated audience.** A customer demo shows what they can do; an internal demo for colleagues also covers how it decides things, how to turn it on, its limits, and what to tell a customer who asks.
- **Name what is on screen, when it is on screen.** A scene should not need a filter value, menu option or record before the viewer can see it: put the menu-opening beat before the one that picks from it.

**Review the outline with the user when the session is interactive** — they are at the keyboard and answering. Show one line per scene plus any claims you are unsure of, and revise until they are happy; this is the cheapest moment to change the story. Skip the review when running as a subagent, or when the user asked for the whole thing without check-ins; then say in the final report that the outline is in `DEMO/scenes.json`.

### 4. Dry-run every interaction

Before recording, drive each step once with `agent-browser` and take a screenshot. This finds what will break on camera: wrong routes, elements covered by overlays, menus that submit on close, a layout that shifts when a badge appears. Snapshot refs (`@e12`) change on every page load, so use stable CSS selectors (ids, `data-testid`s, `name=`) in the scenario. Prefer them over `demo.click_role`: the helpers glide the pointer to a selector's element before acting, but agent-browser gives no position for a role, so a role click makes the pointer jump.

Hide dev-only overlays (profilers, debug bars) and clear one-time flashes such as "Logged in as…" by loading the page twice before the take starts (`demo.prime(url)`).

### 5. Write the scenario and record

A scenario is a short Python script in `DEMO` using `SCRIPTS/recorder.py`. Start from `references/example_scenario.py`.

**Name the steps.** Before the actions that do one thing the narration should point at, call `s.beat("open_filters", "click the Filters button")`. The name is a key in `cues.json`; the description is read by the person narrating and by you, on the teleprompter's storyboard, so write what the viewer will see happen, in plain words, in one line. A click and the result it shows, that one sentence will cover, are one beat. Beats come in the order of the story. A scene with no beats just plays through. The recorder writes each beat to `storyboard.json` with a screenshot and where the pointer ended up, as the take runs.

**Move only through the helpers.** Raw `agent-browser` pointer commands teleport the pointer and a mouse wheel jumps the page, which reads as a cut on camera. `demo.move`, `demo.hover` and `demo.click` glide the pointer there and return once it has arrived; `demo.scroll` animates the scroll and returns once the page is still. So every motion is on the recording in full, before the next hold freezes a frame.

**Let the viewer read every menu.** A list that opens and closes within a second shows nothing. Use the helpers, which dwell on the open list and rest the pointer on the option before choosing it:

- `demo.pick(open_trigger, option_selector)` for custom HTML menus.
- Pass `scene=s, beat="choose_status", describe="choose Status in the Group by menu"` to either helper to land the pointer on the option as the narrator gets to that beat; the menu opens about two seconds before. The narrator needs two seconds of words before that beat in the same scene, with no slow action in between: assembly prints `warning: … runs …s late` when there aren't, and the fix is in the words ("The third choice in that menu splits it…" rather than "Or split it…") or in moving the slow action to the previous scene.
- `demo.pick_native(select_selector, label)` for a native `<select>`. A headless recording never draws a native select's popup, so this draws a stand-in list from the select's real options, points at the choice, then selects it.

**One viewport per take.** A take whose viewport changes mid-recording comes out distorted. Record a phone segment as its own take (`demo.viewport(390, 844)`); assembly fits it onto a canvas. A short closing take after it returns to desktop.

**Record each take in the background, never in the foreground.** The take and the voiceover are one parallel job: the moment the scenario is written, start the take with `run_in_background: true` and go straight on to step 6 without waiting for it. A foreground take blocks the user for as long as it runs (a failing one can sit on its timeout), and the voiceover is the slow, human half of the job.

```bash
export SCRIPTS=… DEMO=…; python3 -I $DEMO/scenario.py desktop     # run_in_background: true; same for phone, outro, …
```

Recording is untimed and needs no narration: `s.beat()` doesn't sleep but logs a hold point, so the take runs only as long as its actions do (a 2-minute video records in under a minute) and a broken selector fails within seconds. That makes a separate dry run unnecessary; iterate on takes directly. Each take writes `<take>.mp4` and `<take>.holds.json`; assembly freezes the frame at each hold point until the narration reaches the word placed on that beat. You are notified when a take exits; the storyboard fills in scene by scene meanwhile, and the teleprompter shows it. If a step fails, fix the scenario and re-run the whole take (again in the background, while the user carries on); the holds must come from a clean run. A beat that was renamed or removed loses its placed word, and its scene needs its cues checked again (step 6).

**Order after the scenario is written:** (1) start the takes in the background; (2) in the same turn, ask the questions step 6 needs (who narrates, the room); (3) open the teleprompter as soon as they are answered. Never hold the voiceover back until a take has finished, and never ask a question the user already answered.

Every action must leave the page settled before the next beat, since that last frame is what gets frozen: keep the `time.sleep` after a reload or a menu that submits, or a held frame shows a half-loaded page. Anything that runs on its own clock (a toast that fades, a spinner, a countdown) only advances while the scenario is acting, so a hold freezes it mid-way. To keep one off camera, settle until it has finished before the next beat, as `prime` does for login notices. To show one, such as a "Saved" toast appearing and fading, put a `time.sleep` after the action that covers the whole effect, so it plays out before the next hold. For a page that animates continuously while idle, record that take timed with `DEMO_TIMED=1`, which sleeps until each beat's word while recording (so it needs the narration and its placed words first) and writes `<take>.timeline.json` instead.

`s.at("word")` still cues an action to a word of an existing script, for a demo whose script is already written; prefer beats.

### 6. The voiceover, scene by scene

**Who narrates is always its own question, asked once, in interactive sessions:** a generated voice, a clone of the user's voice, or the user reading it (voice and face). Either way each scene goes through the same loop: a script is proposed from the scene's intent and beats, the user shapes it, it is spoken, and the agent checks that the words fit the beats before the words they wait for are fixed in `cues.json`. A subagent, or a user who asked for no check-ins, gets `US_Emma` and the agent's own script.

**Writing a proposal.** Read `references/script-style.md` first: it has before/after pairs from a script the narrator rewrote scene by scene. Base the text on the scene's `intent` and its beats (`bash python tp.py $DEMO beats <scene>` prints them with the storyboard's timings), say what the viewer is looking at in the order they see it, and let each beat's sentence come right where the action happens. Name a control by its type and its on-screen label ("the Filters button"). Follow the project's vocabulary rules (glossaries, reserved words) in the narration as in code. Length: a person speaks about 150 words a minute and each beat's actions take a second or two, so a scene's text is usually 40–80 words; the page shows an estimate.

**Checking a script against the beats.** For each beat, in order, find the word of the narration where the viewer should start looking at what the beat does: the label or name it speaks ("Filters" in "the Filters button"), or the verb when the action is the point. The words must come in the same order as the beats, and the gap to the next beat's word should be at least about 0.6 × the earlier beat's `seconds` (assembly speeds a late action up to 1.5× and pauses the narration up to 0.7 s at a sentence or comma break; anything beyond that is reported late). If the words don't name a beat, or two beats are crammed into one phrase, say what to change ("say what the second click does before 'then'") instead of settling.

#### 6a. A generated voice

Put the user-approved proposals into `scenes.json` as `text` and render them, with `run_in_background`:

```bash
export SCRIPTS=… DEMO=…; bash $SCRIPTS/python $SCRIPTS/narrate.py $DEMO
```

It writes `tts/<id>.wav` and `tts/<id>.words.json` with per-word timestamps and prints each scene's length. The first run downloads audio.cpp and the models, about 2.3 GB. Re-render single scenes with `--only <id> ...`. Voices (`--voice`): `US_Emma` (the default), `US_James`, `UK_George`, `UK_Charlotte`, or a saved one (below). Write numbers, dates and abbreviations out ("twenty-five percent").

A minute of speech takes one to two minutes on an M1 Pro's CPU, and longer on a small machine; the last line says how fast and on what. On Linux it uses a GPU that has a Vulkan driver, and the CPU when there is none or Ming fails on it. A small integrated GPU can be slower than the CPU: compare one scene with `--backend cpu` and `--backend vulkan`.

**You can't hear it, so read its `check:` lines.** Ming now and then drops or adds words. `narrate.py` listens to what Ming said and has it spoken again when it differs from the script; what still differs is printed as `check: the script says …, heard …`. A name or number that was only spelled differently is fine. For missing or extra words, render that scene with another `--seed`, or reword the passage.

**Pace and pauses.** Ming reads each scene in one go. A cloned voice is also told to breathe between sentences and is slowed by 12%, because clones come out hurried; `narrate.py` does this by itself. Full stops in `text` decide where it pauses, so punctuate for the ear. When the user finds it rushed or slow, use `--speed 0.95` or `--speed 1.05` instead of editing the audio.

**A clone of the user's voice.** Only clone the user, or someone who the user says agreed to it. `voices.py list` shows the saved voices; ask which to use, or make one from 15 to 19 seconds of natural speech in a quiet room:

```bash
export SCRIPTS=… DEMO=…; bash $SCRIPTS/python $SCRIPTS/voices.py add "<name>" <recording>              # any audio or video file
export SCRIPTS=… DEMO=…; bash $SCRIPTS/python $SCRIPTS/voices.py add "<name>" --take $DEMO <scene>     # or a teleprompter take
```

The energy of the sample is the energy of the clone. Someone who sounds flat reading aloud should talk freely instead; then cut out every "uh", stumble and breath at a cut, but keep the natural pauses. `voices.py` ends the sample exactly where the speech ends, because Ming goes on from there: a breath becomes a noise, and silence makes it skip phrases.

Without a recording, let them read one scene on the teleprompter (6c, `--no-face`) and use that take. It prints what is said in the sample. Show that to the user: Ming needs it word for word, so when it is wrong, add the voice again with `--text "…"`. Then render with `--voice "<name>"`. The voice stays in `~/.config/demo-video/voices/` for the next demo. Play them one scene before rendering the rest: only they can tell whether it sounds like them. In the final report, say that the voice is a clone.

Then check each scene against its beats (`tp.py beats <scene>` shows the words with times) and place the words: `echo '{"open_filters": {"word": "Filters"}, …}' | python3 -I $SCRIPTS/tp.py $DEMO place <scene>`. It rejects a map with a missing beat, a word that isn't in the narration, or an order that doesn't match the beats.

#### 6b. The room (own voice)

A laptop mic at arm's length hears the room nearly as loud as the voice: a few resonances boom whenever the speaker's moving pitch lands on them. `room.py` keeps a profile per room (and mic) in `~/.config/demo-video/rooms/`, and the teleprompter tames each resonance in it with a band compressor that only cuts while that band sticks out. List the saved rooms first:

```bash
export SCRIPTS=…; bash $SCRIPTS/python $SCRIPTS/room.py list
```

Ask the user, in one question: use one of those rooms (name them), measure this room now, or skip (noise reduction, compression and loudness still apply; only the resonance bands are missing). To measure, on macOS:

1. `bash $SCRIPTS/python $SCRIPTS/room.py devices` lists the inputs. The recording mic is the one they will choose on the teleprompter (usually the built-in one). A phone shows up here too, through Continuity.
2. Ask them to sit where they will record and hold or prop their phone where their mouth will be, its bottom edge towards the screen, and to keep the room quiet. A phone is optional but makes the profile far better: sound paths are reciprocal, so the phone hears the room between their mouth and the laptop.
3. `bash $SCRIPTS/python $SCRIPTS/room.py measure "<room>" --mic "<mic>" --phone "<phone>"`, with `run_in_background` when there is a phone: it waits until the phone's mic delivers sound (the phone asks to confirm), then plays a loud 8-second sweep at 85% of the system volume (`--volume` to change it; lower it for external speakers) and restores the volume. Warn them it is loud.
4. It prints the resonances, reflections and decay it found. If the user has a tone generator and hears particular frequencies ring, record them: `room.py confirm "<room>" <Hz> <Hz> …`. Their ears count as strong evidence.

#### 6c. Record (own voice)

```bash
export SCRIPTS=… DEMO=…; bash $SCRIPTS/python $SCRIPTS/teleprompter.py $DEMO --room "<room>"     # --no-face for voice only
```

Run it with `run_in_background`: it opens the teleprompter in the user's default browser and exits when the user presses **Done**, which notifies you. Then watch what the user does, with Monitor on `python3 -I $SCRIPTS/tp.py $DEMO watch`, and answer each event with `tp.py` (its docstring lists the events and commands). Answer over `tp.py`, never by editing `scenes.json` while the page runs.

- **`scene`**: the user opened a scene. If it has no text, send a proposal (`echo "…" | tp.py $DEMO proposal <scene> --message "…"`), and draft the next scene's too, so it is ready when they get there.
- **`instruction`**: the user held T and spoke to you. They may ask for a change ("shorter", "less formal"), give an example ("say it like this: …"), or ask a question. Reply with a new `proposal` (the whole scene text) and a one-line `--message`, or a `message` for a question. They can also just record something else.
- **`take`**: the user recorded. `text` is what they said, and it is now the scene's script; `words` has each word's time. Check it against `beats` (above) and send a `verdict`: `{"ok": true, "summary": "…", "map": {"<beat>": {"word": "Filters", "nth": 0}, …}}` when it fits, `{"ok": false, "problems": ["…"]}` when it doesn't, in the user's terms. Fix typos the speech recognizer made in the transcript only through a proposal the user will see. The page shows the verdict; the user confirms with Space (and the next scene opens), asks for a change with T, or records again with R.
- **`confirmed`**: the words are in `cues.json`. Nothing to do. Run `tp.py confirm <scene>` yourself only when the user has told you aloud to ("looks good", "yes"), never on your own.

Tell the user, briefly, before they start:

- the text sits under the camera, so reading it looks like looking into the lens; line their face up in the circle, which is exactly what the bubble shows; pick the same mic as the room profile;
- the strip under the stage shows what happens on screen in this scene, step by step: read it first, then say it in their own words, or hold **T** and tell Claude what they want to say, or how it should sound;
- **Space** records after a 3-second countdown and stops (the first take puts the page full-screen; **F** toggles it), and confirms the cues once Claude has said they fit; **R** records again; **Backspace** discards a take; arrows move between scenes; **P** plays the processed take; **E** edits the text and **⌘/Ctrl+Enter** saves it;
- **-** and **+** change the text size; long text scrolls during a take so the line being read stays near the top, with the line just read above it, and **[** and **]** slow that scrolling down or speed it up (both settings stick in that browser);
- stay quiet during the countdown: it is the noise sample for that take;
- read at a natural pace, and after the last word keep looking at the camera for a moment before stopping: that moment covers the gap until the next scene;
- after each take the page says what it heard, then what Claude makes of it. Small timing gaps are absorbed automatically (the action plays faster, the narration pauses at a break).

Every take goes through `voice_chain.py`: noise reduction learned from its own countdown, a high-pass, the room's band compressors, a compressor, loudness to −16 LUFS, a limiter, and a 50 ms fade at each end. The first run asks for camera and microphone access in the browser, and macOS may ask too. It downloads the speech model (about 500 MB) once. Each take writes `tts/<id>.wav` and `.words.json`. The transcript of the take becomes the scene's text, and subtitles come from it. Editing the text by keyboard still works, and cues tied to words (`s.at`) move with it; the steps (beats) keep their placed words until the scene is recorded again.

When it exits, it prints each scene's status. Scenes still on `generated` have no take; ask whether that is intended.

#### 6d. Learn from the takes (own voice)

A whole script of the user's speech is the best evidence of all: it is exactly the path into the video, and a resonance stays put while their pitch moves. With a room profile, refine it and re-process every take with the result:

```bash
export SCRIPTS=… DEMO=…; bash $SCRIPTS/python $SCRIPTS/room.py learn "<room>" $DEMO && bash $SCRIPTS/python $SCRIPTS/room.py apply "<room>" $DEMO
```

`learn` prints the bands and the evidence behind each. The next demo in the same room starts from the refined profile.

### 7. Assemble

Close the browser first (`agent-browser close`): Chrome and ffmpeg's encoder together can outgrow a small machine's or container's memory.

```bash
export SCRIPTS=… DEMO=…; bash $SCRIPTS/python $SCRIPTS/assemble.py $DEMO --takes desktop phone outro --out <name>
```

Produces `DEMO/build/<name>.mp4` with burned-in subtitles, a soft subtitle track and narration, plus `<name>.srt`. Where `DEMO/face/<scene>.mp4` exists, the speaker appears in a round bubble bottom-right while they speak (`--no-face` leaves it out). It prints `absorbed …` for every gap it closed and `warning: … runs …s late` for what it couldn't.

### 8. Review before handing over

You can see the video but you can't hear it. With the user's own voice, ask them to watch it: they can. Check what you can:

```bash
export DEMO=…; ffmpeg -v error -y -i $DEMO/build/<name>.mp4 -vf "fps=1/6,scale=480:-1,tile=4x8" -frames:v 1 $DEMO/build/grid.png   # read it
export DEMO=…; ffmpeg -i $DEMO/build/<name>.mp4 -map 0:a -af volumedetect -f null - 2>&1 | grep volume                              # not silent
```

In the grid, confirm that every scene shows what its narration describes, the subtitles and the face bubble never cover the thing being pointed at, and no frame catches a half-loaded page or an error. Grab single frames at the cue times (`-ss <t>`) for the moments that matter.

Then stop whatever you started for the demo and hand the video over: on the user's own machine, copy it somewhere they can find it and `open` it; elsewhere, give its path, or attach it to the pull request if a tool of yours does that. When you report back, say what you could not verify (audio by ear) and list any shortcuts taken, such as a stand-in menu.

## Pitfalls already paid for

- `agent-browser click` fails with "covered by" while a page still settles. `recorder.ab` retries; a failure that survives the retries is real, so fix the selector.
- Menus that submit when they close, such as checklists that submit on Escape, take a few seconds to reload. Wait for that before the next click, or that click lands on a moved button.
- Long scratchpad paths overflow Unix socket limits; don't point sockets there.
- Whisper invents sentences in noise or silence ("…link in the description below…"). `align.py` filters non-speech out first; if the page's "Heard:" line doesn't match what was said, check the microphone selection.
- A sandboxed shell usually can't reach the camera or microphone. That is why the teleprompter records in the browser, where the browser asks for access itself. `room.py measure` records with ffmpeg, so the terminal needs microphone access.
- Blanket noise reduction (ffmpeg's `afftdn`) took ~11 dB off everything above 4 kHz. The profile-based reduction in `voice_chain.py` takes its noise sample from the quietest parts of the countdown, so the key press that starts a take stays out of it. It is not agent-browser's Chrome: that one records the app, headless.
- Rendering a scene again changes its timing, even with the same text. Cue by beat or word, never by guessed seconds.
- A beat only means something once a word is placed on it (`cues.json`). Assembly reports `unplaced` beats and stops there; a scene whose narration changed after its cues were confirmed needs them checked again (the teleprompter clears them when the scene is recorded again).
- The teleprompter's events and the agent's answers go through `<workdir>/events.jsonl` and `tp.py`. Editing `scenes.json` or `cues.json` by hand while the page runs races with it.
