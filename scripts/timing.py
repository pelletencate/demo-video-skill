"""Where each cue falls in the narration, and how an untimed take is stretched to fit it.

Shared by recorder.py (on the system Python, so standard library only), assemble.py and teleprompter.py.
A take's holds.json names each cue by its word, so a re-rendered or re-recorded narration moves every hold with it.
A scenario names its cues in one of two ways. A *beat* (s.beat("open_filters", "click the Filters button")) is a step
of the scene with no word attached; cues.json maps it to a word of the narration once there is a narration, and
place_beats writes that map. A *cue word* (s.at("Filters")) is tied to the written script. When a scene's text is
edited, follow_edit moves its cue words to the matching words of the new text, in the takes' holds.json and in
cues.json.
"""
import difflib
import json
import re
import subprocess
import wave
from pathlib import Path

FPS = 30
MAX_SPEEDUP = 1.5   # the recorded action before a late cue may play up to this much faster
MAX_PAUSE = 0.7     # seconds of silence a late cue may add at one sentence or clause break
TOLERANCE = 0.1     # lateness below this is left alone
LATE_WARNING = 0.3  # lateness left over above this is reported
# A scene that ends late leaves a quiet stretch, not a cue spoken too early: worth reporting only when it drags.
QUIET_WARNING = 1.0
BREAKS = set(".?!:,;")
PUNCTUATION = ".,?!:;…\"'“”‘’()"


def cue_time(words, word, nth=0, scene="?"):
    """Seconds into the scene at which the narrator starts the nth word beginning with `word`."""
    hits = [w for w in words if w["w"].strip().lower().startswith(word.lower())]
    if len(hits) <= nth:
        raise ValueError(f"{scene}: no occurrence {nth} of {word!r} in the narration")
    return hits[nth]["s"]


def load_cues(workdir):
    """cues.json: {scene: {"<word>#<nth>": {"word", "nth"[, "offset"]}}}, from each cue as the scenario names it to
    where it is now; an "offset" there replaces the scenario's."""
    path = Path(workdir) / "cues.json"
    if path.exists():
        return json.loads(path.read_text())
    return {}


def bare(token):
    return token.strip(PUNCTUATION).lower()


def find_cue(tokens, word, nth):
    """Index in `tokens` of the nth one starting with `word`, as cue_time counts them; None when there is none."""
    hits = [i for i, token in enumerate(tokens) if bare(token).startswith(word.lower())]
    if len(hits) <= nth:
        return None
    return hits[nth]


def moved_cue(old_text, new_text, word, nth):
    """{"word", "nth"} naming the word of `new_text` that takes the place of the nth `word` of `old_text`: the same
    word where it survived the edit. Otherwise a word of the passage that replaced it, counted from where the text
    they share resumes: the start of its sentence when the old cue word started one, else the next word longer than
    three letters, since "the" or "it" makes a fragile cue."""
    old, new = old_text.split(), new_text.split()
    index = find_cue(old, word, nth)
    if index is None or not new:
        return None
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, [bare(t) for t in old], [bare(t) for t in new],
                                                       autojunk=False).get_opcodes():
        if i1 <= index < i2:
            break
    if tag == "equal":
        target = j1 + index - i1
    else:
        target = max(j1, j2 - (i2 - index))
        starts = [j for j in range(j1, j2) if j == 0 or new[j - 1][-1] in ".?!"]
        if index == 0 or old[index - 1][-1] in ".?!":
            target = max([j for j in starts if j <= target], default=target)
        else:
            target = next((j for j in range(target, j2) if len(bare(new[j])) > 3), target)
    target = min(target, len(new) - 1)
    landed = new[target].strip(PUNCTUATION)
    return {"word": landed, "nth": sum(bare(t).startswith(landed.lower()) for t in new[:target])}


def follow_edit(workdir, scene, old_text, new_text):
    """Moves every cue of `scene` in the recorded takes' holds.json to its place in the edited text, and records each
    move in cues.json for the next recording. Returns [{"from", "to"}] for the cues whose word or count changed."""
    workdir = Path(workdir)
    cues, moves = load_cues(workdir), []
    for path in sorted(workdir.glob("*.holds.json")):
        take = json.loads(path.read_text())
        for hold in take["holds"]:
            cue = hold.get("cue")
            if hold["scene"] != scene or not cue:
                continue
            asked = cue.get("asked") or {"word": cue["word"], "nth": cue.get("nth", 0)}
            moved = moved_cue(old_text, new_text, cue["word"], cue.get("nth", 0))
            if moved is None or (moved["word"].lower(), moved["nth"]) == (cue["word"].lower(), cue.get("nth", 0)):
                continue
            moves.append({"from": cue["word"], "to": moved["word"]})
            hold["cue"] = {**cue, **moved, "asked": asked}
            cues.setdefault(scene, {})[f"{asked['word']}#{asked['nth']}"] = moved
        path.write_text(json.dumps(take, indent=1))
    if moves:
        (workdir / "cues.json").write_text(json.dumps(cues, indent=1, ensure_ascii=False))
    return moves


def storyboard(workdir):
    """{scene: {"beats": [{"name", "description", "seconds", "image", "pointer", "actions", "take"}, ...]}}, written by
    recorder.py as a take runs; the beats of a scene are in the order they happen."""
    path = Path(workdir) / "storyboard.json"
    if path.exists():
        return json.loads(path.read_text())
    return {}


def beat_names(workdir, scene):
    return [beat["name"] for beat in storyboard(workdir).get(scene, {}).get("beats", [])]


def estimate_seconds(text):
    """A guess at how long a person takes to say `text`: 150 words a minute, and a breath at each sentence end."""
    return len(text.split()) / 2.5 + 0.35 * len(re.findall(r"[.?!]", text))


def beat_times(workdir, scene, mapping):
    """{beat: seconds into the narration of `scene`} for `mapping`, {beat: {"word", "nth"[, "offset"]}}.

    Every beat of the scene needs a word, and the words must come in the order the beats happen. Raises ValueError,
    saying what is wrong, otherwise.
    """
    workdir = Path(workdir)
    words = json.loads((workdir / "tts" / f"{scene}.words.json").read_text())
    order = beat_names(workdir, scene)
    times = []
    for name in order:
        cue = mapping.get(name)
        if cue is None:
            raise ValueError(f"no word is placed on the beat {name!r}")
        times.append(cue_time(words, cue["word"], cue.get("nth", 0), scene) + cue.get("offset", 0.0))
    for name, before, after in zip(order[1:], times, times[1:]):
        if after < before:
            raise ValueError(f"the beat {name!r} is placed before the beat that happens ahead of it")
    return {name: round(time, 2) for name, time in zip(order, times)}


def place_beats(workdir, scene, mapping):
    """Writes the words of `scene`'s narration that its beats wait for (see beat_times); nothing if it raises."""
    times = beat_times(workdir, scene, mapping)
    cues = load_cues(workdir)
    cues.setdefault(scene, {}).update({name: {key: value for key, value in mapping[name].items()
                                              if key in ("word", "nth", "offset")} for name in times})
    (Path(workdir) / "cues.json").write_text(json.dumps(cues, indent=1, ensure_ascii=False))
    return times


def forget_beats(workdir, scene):
    """Drops the words placed on `scene`'s beats, for a scene whose narration is about to be replaced."""
    cues = load_cues(workdir)
    for name in beat_names(workdir, scene):
        cues.get(scene, {}).pop(name, None)
    (Path(workdir) / "cues.json").write_text(json.dumps(cues, indent=1, ensure_ascii=False))


def narration_length(wav):
    with wave.open(str(wav)) as audio:
        return audio.getnframes() / audio.getframerate()


def load_narration(workdir):
    """{scene: {"words": [...], "length": seconds}} for every scene whose narration is rendered or recorded."""
    tts, cues = Path(workdir) / "tts", load_cues(workdir)
    return {wav.stem: {"words": json.loads(wav.with_suffix(".words.json").read_text()), "length": narration_length(wav),
                       "cues": cues.get(wav.stem, {})}
            for wav in sorted(tts.glob("*.wav")) if wav.with_suffix(".words.json").exists()}


def hold_seconds(hold, narration):
    """Seconds into its scene's narration at which a logged hold point ends."""
    scene = narration[hold["scene"]]
    if "beat" in hold:
        cue = scene["cues"].get(hold["beat"])
        if cue is None:
            raise ValueError(f"{hold['scene']}: no word of the narration is placed on the beat {hold['beat']!r}")
        return (cue_time(scene["words"], cue["word"], cue.get("nth", 0), hold["scene"]) + cue.get("offset", 0.0)
                + hold.get("offset", 0.0))
    if "cue" in hold:
        cue = hold["cue"]
        return cue_time(scene["words"], cue["word"], cue.get("nth", 0), hold["scene"]) + cue.get("offset", 0.0)
    if "end" in hold:
        return scene["length"] + hold["end"]
    if "length" in hold:  # a bare s.until(seconds) keeps its place relative to the narration's length
        return hold["until"] * scene["length"] / hold["length"]
    return hold["until"]  # written before holds named their cues


def hold_label(hold):
    if "beat" in hold:
        return hold["beat"]
    if "cue" in hold:
        return hold["cue"]["word"]
    if "end" in hold:
        return "the end of the scene"
    return f"{hold['until']:.1f}s"


def flashes(src, cache=True):
    """Frame ranges [first, end) where the recorder's magenta sync flash fills the screen.

    Cached next to the video, since decoding a take takes a few seconds and the teleprompter checks after every take.
    """
    src = Path(src)
    cached = src.with_suffix(".flashes.json")
    if cache and cached.exists():
        stored = json.loads(cached.read_text())
        if stored["mtime"] == src.stat().st_mtime:
            return [tuple(run) for run in stored["runs"]]
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(src), "-vf", f"fps={FPS},scale=8:5",
                          "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
    size = 8 * 5 * 3
    magenta = [sum(r > 200 and g < 80 and b > 200 for r, g, b in zip(*[iter(raw[i:i + size])] * 3)) > 30
               for i in range(0, len(raw), size)]
    runs, first = [], None
    for frame, on in enumerate(magenta + [False]):
        if on and first is None:
            first = frame
        elif not on and first is not None:
            runs.append((first, frame))
            first = None
    if cache:
        cached.write_text(json.dumps({"mtime": src.stat().st_mtime, "runs": runs}))
    return runs


def plan(take, src, log, narration, strict=True):
    """Turns an untimed take's hold points into segments of recorded frames, each followed by a frozen frame.

    Logged times are mapped onto the video through the two sync flashes, which are cut out. Where the narration
    reaches a cue before the recording does, the recorded action since the last cue plays faster, then the
    narration pauses at a sentence or clause break before the cue; only what is left over is reported late.

    Returns a dict:
      segments: [[first_frame, end_frame, hold_frames, speed], ...]
      timeline: {scene: start seconds in the stretched take}
      pauses:   {scene: [[seconds into the original narration, seconds of silence], ...]}
      notes:    [{"scene", "cue", "kind": "fixed"|"late"|"missing"|"unplaced", "seconds"}, ...]
    With strict off, a cue word missing from the narration ("missing"), or a beat with no word placed on it yet
    ("unplaced"), becomes a note instead of an error.
    """
    runs = flashes(src)
    if len(runs) < 2:
        raise SystemExit(f"{take}: expected a sync flash at each end of the recording, found {len(runs)}")
    (open_at, opened), (close_at, _) = runs[0], runs[-1]
    logged_open, logged_close = log["sync"]
    rate = (close_at - open_at) / (logged_close - logged_open)

    def frame_of(seconds):
        return round(open_at + (seconds - logged_open) * rate)

    cursor, out = opened + 2, 0  # next recorded frame not yet placed, and frames placed so far
    segments, timeline, pauses, notes, last_cue = [], {}, {}, [], {}

    def place(end, hold=0, speed=1.0):
        nonlocal cursor, out
        segments.append([cursor, end, hold, speed])
        out += round((end - cursor) / speed) + hold
        cursor = end

    for hold in log["holds"]:
        scene = hold["scene"]
        if "start" in hold:
            start = max(frame_of(hold["start"]), cursor)
            if start > cursor:
                place(start)
            timeline[scene], pauses[scene], last_cue[scene] = out / FPS, [], -1.0
            continue
        try:
            seconds = hold_seconds(hold, narration)
        except ValueError:
            if strict:
                raise
            kind = "unplaced" if "beat" in hold else "missing"
            notes.append({"scene": scene, "cue": hold_label(hold), "kind": kind, "seconds": 0.0})
            continue

        def needed():
            """Frames to freeze before the frame at this hold point; negative when the narration is ahead."""
            paused = sum(length for at, length in pauses[scene] if at <= seconds)
            return round((timeline[scene] + seconds + paused) * FPS) - (out + frame - cursor)

        frame = max(frame_of(hold["at"]) - 1, cursor)
        late = -needed()
        if late > TOLERANCE * FPS:
            span = frame - cursor
            saved = min(late, int(span * (1 - 1 / MAX_SPEEDUP)))
            if saved > 0:
                place(frame, speed=span / (span - saved))
            breaks = [w["s"] for w in narration[scene]["words"] if "end" not in hold and w["w"].strip()
                      and set(w["w"].strip()) <= BREAKS and last_cue[scene] < w["s"] <= seconds]
            for at in reversed(breaks):
                if needed() >= 0:
                    break
                pauses[scene].append([at, min(MAX_PAUSE, -needed() / FPS)])
            fixed = late - max(0, -needed())
            if fixed > 0:
                notes.append({"scene": scene, "cue": hold_label(hold), "kind": "fixed", "seconds": fixed / FPS})
        frames = needed()
        if frames < -(QUIET_WARNING if "end" in hold else LATE_WARNING) * FPS:
            notes.append({"scene": scene, "cue": hold_label(hold), "kind": "late", "seconds": -frames / FPS})
        if frames > 0:
            if frame > cursor:
                place(frame, hold=frames)
            elif segments:
                segments[-1][2] += frames
                out += frames
            else:
                place(cursor + 1, hold=frames)
        last_cue[scene] = seconds
    # Seeking rounds to whole frames, so a cut right at the closing flash keeps its first frame; stop two short.
    place(max(cursor + 1, close_at - 2))
    return {"segments": segments, "timeline": timeline, "pauses": pauses, "notes": notes}


def check(workdir):
    """Notes from planning every untimed take in `workdir` against the narration as it is now, for the scenes
    that have one."""
    workdir = Path(workdir)
    narration = load_narration(workdir)
    notes = []
    for holds in sorted(workdir.glob("*.holds.json")):
        take = holds.name.removesuffix(".holds.json")
        log = json.loads(holds.read_text())
        narrated = [hold for hold in log["holds"] if hold["scene"] in narration]
        if narrated:  # the scenes without a narration yet play straight through
            notes += plan(take, workdir / f"{take}.mp4", {**log, "holds": narrated}, narration, strict=False)["notes"]
    return notes
