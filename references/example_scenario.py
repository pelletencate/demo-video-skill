"""Sales by month report in a fictional storefront admin, internal walkthrough for the support team.

    python3 -I scenario.py desktop|phone|outro

Each scene is a list of beats: a step the narration will point at, named for cues.json and described in a line for
the person narrating ("click the Filters button"). No narration is needed to record this; the words the beats wait
for are decided later, with the user (SKILL.md, step 6).
"""
import os
import sys
import time
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, os.environ["SCRIPTS"])
from recorder import Demo  # noqa: E402

BASE = "http://localhost:3000/admin"
REPORT = f"{BASE}/reports/sales_by_month"
LAST_MONTH = (date.today().replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
REPORT_LAST_MONTH = f"{REPORT}?month={LAST_MONTH}"
demo = Demo(workdir=Path(__file__).parent)


def row(order_id):
    return f"#sales_row_{order_id}"


def desktop():
    demo.viewport(1440, 900)
    demo.prime(f"{BASE}/reports")
    with demo.take("desktop") as take:
        with take.scene("01_intro") as s:
            s.beat("scroll_to_card", "scroll down to the new report's card")
            demo.scroll(500)
            s.beat("open_report", "click the Sales by month card")
            demo.click("a[href*='sales_by_month']")
            time.sleep(2)
        with take.scene("02_rollout") as s:
            s.beat("title", "point at the report's title")
            demo.hover("h1")
            s.beat("plan_badge", "point at the plan badge on the right")
            demo.move(700, 140, duration=900)
        with take.scene("03_overview") as s:
            s.beat("first_row", "point at the first row's total")
            demo.hover("tbody tr:first-child td:nth-child(4)")
            s.beat("summary_strip", "sweep over the summary strip")
            demo.move(330, 590, duration=800)
            s.beat("average", "stop on the average")
            demo.move(560, 630, duration=600)
        with take.scene("04_range") as s:
            demo.pick("#month_picker > button", f"#month_picker [data-month='{LAST_MONTH}']", scene=s,
                      beat="choose_last_month", describe="open the month picker and choose last month")
        with take.scene("05_columns") as s:
            demo.hover(row(21))
            demo.scroll(250)
            s.beat("open_order", "click the arrow to expand the order")
            demo.click(f"{row(21)} button.expand")
            s.beat("gross_tooltip", "hover the gross column's info icon")
            demo.hover(f"{row(21)}_item_75 td.gross .tooltip-trigger")
            s.beat("net_header", "scroll up and point at the Net header")
            demo.scroll(-2000)
            demo.hover("thead th:last-child .tooltip-trigger")
        with take.scene("06_refunds") as s:
            demo.hover(f"{row(21)}_item_75 td:nth-child(3)")
            s.beat("untick_refunds", "untick Include refunds")
            demo.click("#include_refunds")
            time.sleep(2.5)
            demo.hover("h1")
            s.beat("tick_refunds", "tick Include refunds again")
            demo.click("#include_refunds")
            time.sleep(2)
        with take.scene("07_bundles") as s:
            s.beat("search_bundle", "type Starter kit in the search box")
            demo.type("input[name=keyword]", "Starter kit")
            s.beat("allocation_default", "point at the allocation menu")
            demo.hover("#allocation")
            s.beat("open_bundle", "expand the Starter kit order")
            demo.click(f"{row(43)} button.expand")
            s.beat("bundle_label", "point at the bundle's label row")
            demo.hover(f"{row(43)} + tr td")
        with take.scene("08_first") as s:
            demo.pick_native("#allocation", "On the first shipment", scene=s, beat="choose_first_shipment",
                             describe="open the allocation menu and choose On the first shipment")
            demo.click(f"{row(43)} button.expand")
        with take.scene("09_split") as s:
            demo.pick_native("#allocation", "Split across shipments", scene=s, beat="choose_split",
                             describe="open the allocation menu and choose Split across shipments")
            demo.click(f"{row(43)} button.expand")
        with take.scene("10_subscriptions") as s:
            s.beat("subscription_search", "open the report filtered to Subscription")
            demo.open(f"{REPORT_LAST_MONTH}&allocation=last&keyword=Subscription")
            s.beat("expand_subscription", "expand a subscription order")
            demo.click(f"{row(51)} button.expand")
            s.beat("subscription_records", "point at the subscription's records")
            demo.hover(f"{row(51)} + tr td")
            s.beat("clear_search", "clear the search box")
            demo.type("input[name=keyword]", "", settle=2.5)
        with take.scene("11_store") as s:
            demo.pick("#store_filter > button", "#store_filter label:has(input[value='8'])", settle=0,
                      scene=s, beat="choose_store", describe="open the Store filter and choose Downtown")
            demo.click("#store_filter > button")
            time.sleep(3)
        with take.scene("11b_staff") as s:
            demo.pick("#staff_filter > button", "#staff_filter label:has(input[value='3'])", settle=0,
                      scene=s, beat="choose_staff", describe="open the Staff filter and choose Priya")
            demo.click("#staff_filter > button")
            time.sleep(3)
            s.beat("both_filters", "point back at the Store filter button")
            demo.hover("#store_filter > button")
        with take.scene("12_export") as s:
            s.beat("export", "click the Export button")
            demo.click("#export_button")
            time.sleep(3)
            demo.hover("a[href*='download']", check=False)
        with take.scene("13_limits") as s:
            s.beat("shipping_note", "point at the excluded shipping fees note")
            demo.hover("#excluded_shipping_fees")
            s.beat("tax_note", "move on to the tax note")
            demo.move(900, 330, duration=1200)


def phone():
    demo.viewport(390, 844)
    demo.prime(REPORT_LAST_MONTH)
    with demo.take("phone") as take:
        with take.scene("14_phone") as s:
            s.beat("open_picker", "tap the month picker")
            demo.click("#month_picker > button")
            demo.pick_native("select[aria-label='Date range presets']", "Last quarter", settle=1, scene=s,
                             beat="choose_quarter", describe="open the presets dropdown and choose Last quarter")


def outro():
    demo.viewport(1440, 900)
    demo.prime(f"{REPORT_LAST_MONTH}&allocation=split")
    with demo.take("outro") as take:
        with take.scene("15_outro") as s:
            s.beat("last_look", "expand the Starter kit order for a last look")
            demo.click(f"{row(43)} button.expand")
            time.sleep(1.5)


{"desktop": desktop, "phone": phone, "outro": outro}[sys.argv[1]]()
