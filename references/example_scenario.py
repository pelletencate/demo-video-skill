"""Finding work on a shared board, in a fictional task-planning app. A walkthrough for its users.

    python3 -I scenario.py desktop|phone|outro

Each scene is a list of beats: a step the narration will point at, named for cues.json and described in a line for
the person narrating ("click the Filters button"). No narration is needed to record this; the words the beats wait
for are decided later, with the user (SKILL.md, step 6).

Everything app-specific is in the selectors and APP_URL. Any page agent-browser can open works the same way.
"""
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, os.environ["SCRIPTS"])
from recorder import Demo  # noqa: E402

APP_URL = os.environ.get("APP_URL", "http://localhost:8080")
demo = Demo(workdir=Path(__file__).parent)


def card(name):
    return f"[data-testid='card-{name}']"


def desktop():
    demo.viewport(1440, 900)
    demo.prime(APP_URL)
    with demo.take("desktop") as take:
        with take.scene("01_intro") as s:
            s.beat("title", "point at the board's title")
            demo.hover("h1")
            s.beat("progress", "sweep over the progress bar")
            demo.move(330, 190, duration=800)
            demo.move(700, 190, duration=900)
        with take.scene("02_card") as s:
            s.beat("open_card", "click the Paint the fence card")
            demo.click(card("fence"))
            s.beat("due_date", "point at the card's due date")
            demo.hover(f"{card('fence')} .due")
        with take.scene("03_search") as s:
            s.beat("search", "type garden in the search box")
            demo.type("input[name=search]", "garden")
            s.beat("clear_search", "clear the search box")
            demo.type("input[name=search]", "", settle=1)
        with take.scene("04_filter") as s:
            # A custom HTML menu: opens, dwells so the viewer can read it, then picks.
            demo.pick("#assignee > button", "#assignee [data-value='robin']", settle=1, scene=s,
                      beat="choose_assignee", describe="open the Assignee menu and choose Robin")
        with take.scene("05_sort") as s:
            # A native <select>, whose popup a headless recording never draws.
            demo.pick_native("#sort", "Due date", settle=1, scene=s,
                             beat="choose_sort", describe="open the Sort menu and choose Due date")
        with take.scene("06_archive") as s:
            s.beat("scroll_to_archive", "scroll down to the finished tasks")
            demo.scroll(600)
            s.beat("finished", "point at the last finished task")
            demo.hover(card("shed"))
            demo.hover(".optional-tip", check=False)  # not on every plan, so don't fail the take without it


def phone():
    demo.viewport(390, 844)
    demo.prime(APP_URL)
    with demo.take("phone") as take:
        with take.scene("07_phone") as s:
            s.beat("open_on_phone", "tap the Paint the fence card")
            demo.click(card("fence"))


def outro():
    demo.viewport(1440, 900)
    demo.prime(APP_URL)
    with demo.take("outro") as take:
        with take.scene("08_outro") as s:
            s.beat("last_look", "point at the board's title for a last look")
            demo.hover("h1")
            time.sleep(1)


{"desktop": desktop, "phone": phone, "outro": outro}[sys.argv[1]]()
