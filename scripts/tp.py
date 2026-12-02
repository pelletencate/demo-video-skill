"""The agent's side of the teleprompter: hear what the person says and records, and answer.

    python3 -I tp.py <workdir> watch                      follow events.jsonl (run it under Monitor)
    python3 -I tp.py <workdir> beats <scene>              what the agent needs to write or check a scene
    python3 -I tp.py <workdir> proposal <scene> [--message "..."]   text of the scene on stdin
    python3 -I tp.py <workdir> message <scene>            a reply to the person on stdin, no new text
    python3 -I tp.py <workdir> verdict <scene>            JSON on stdin: {"ok": true, "map": {...}, "summary": "..."}
                                                          or {"ok": false, "problems": ["..."]}
    python3 -I tp.py <workdir> confirm <scene>            only once the person has said the cues are right
    python3 -I tp.py <workdir> place <scene>              JSON map on stdin; no teleprompter (a narration by Kokoro)

Events, one JSON object per line of events.jsonl:
  ready                          the teleprompter is up
  scene {scene}                  the person opened a scene: draft the next one while they work on this one
  instruction {scene, text, current}   the person talked to the agent, `current` being the scene's text now
  take {scene, text, words, beats}     a take: `text` is what was said, `words` is "word@seconds ...", `beats` are
                                       [{name, description, seconds}]: the steps the take has to fit
  confirmed {scene}              the cues are placed in cues.json
A map is {beat: {"word": "Filters", "nth": 0, "offset": 0.0}}: the word the step waits for.
"""
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import timing  # noqa: E402


def post(workdir, path, body=None):
    port = json.loads((workdir / "teleprompter.json").read_text())["port"]
    request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=json.dumps(body or {}).encode(),
                                     headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request) as reply:
            return json.load(reply)
    except urllib.error.HTTPError as error:
        sys.exit(f"rejected: {json.load(error)['error']}")


def beats(workdir, scene):
    entry = next((s for s in json.loads((workdir / "scenes.json").read_text()) if s["id"] == scene))
    print(f"scene {scene}: {entry.get('intent', '')}")
    print(f"text: {entry.get('text', '') or '(none yet)'}")
    for number, beat in enumerate(timing.storyboard(workdir).get(scene, {}).get("beats", []), 1):
        print(f"{number}. {beat['name']}: {beat['description']} (the actions take {beat['seconds']} s)")
    words = workdir / "tts" / f"{scene}.words.json"
    if words.exists():
        print("words: " + " ".join(f"{w['w'].strip()}@{w['s']:.1f}" for w in json.loads(words.read_text())
                                   if w["w"].strip(".,?!:;… ")))


def main():
    workdir, command, *rest = Path(sys.argv[1]).resolve(), *sys.argv[2:]
    if command == "watch":
        os.execvp("tail", ["tail", "-n", "0", "-F", str(workdir / "events.jsonl")])
    scene = rest[0] if rest else None
    if command == "beats":
        beats(workdir, scene)
    elif command == "proposal":
        message = rest[rest.index("--message") + 1] if "--message" in rest else ""
        post(workdir, "/api/agent", {"type": "proposal", "scene": scene, "text": sys.stdin.read().strip(),
                                     "message": message})
    elif command == "message":
        post(workdir, "/api/agent", {"type": "message", "scene": scene, "text": sys.stdin.read().strip()})
    elif command == "verdict":
        post(workdir, "/api/agent", {"type": "verdict", "scene": scene, **json.loads(sys.stdin.read())})
    elif command == "confirm":
        post(workdir, f"/api/confirm/{scene}")
    elif command == "place":
        try:
            print(json.dumps(timing.place_beats(workdir, scene, json.loads(sys.stdin.read()))))
        except ValueError as error:
            sys.exit(f"rejected: {error}")
    else:
        sys.exit(__doc__)
    print("ok")


if __name__ == "__main__":
    main()
