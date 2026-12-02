#!/usr/bin/env python3
"""The pricing lock's heartbeat beside the holder's own saves (#1652), as an Estimates Executive.

    devenv.sh script <task> .claude/skills/verify/bin/boq_merged_rows_pricing_seed.py  # once: prints BOQ and PROJECT
    python3 .claude/skills/verify/bin/walk_boq_pricing_lock_refresh.py --task <task> --user <email> --password <pw> \
        --boq <BOQ name> --project "<project_name>" [--part failed-heartbeat|overlap|all] [--rounds 10]

Sidebar "Projects" -> search the project -> its BoQ tab -> "Edit BoQ" on "Merged rows pricing walk" -> "Tendering".
The first rate typed on row 7 takes the sheet's lock, as on any first edit.

failed-heartbeat: what the screen shows when the ~30 s heartbeat request fails. The walk answers the next heartbeat
with the 500 the server sent for #1652 (exc_type SerializationFailure), waits past it, and records every toast,
alert and error line on screen. It reports what it saw; it does not judge it.

overlap: each time the screen sends a rate save, the page also sends two heartbeats at that moment (a wrapper on the
page's own XHR, carrying its CSRF token), so the holder's requests overlap the way production's did. Row 7's rate is
retyped `--rounds` times. Every save and every heartbeat must answer 200, no save error may show, the DB must hold the
last rate typed as row 7's current price, the lock must stay with the user, and no SerializationFailure may be
logged. Whether a given round hits the race is up to timing: the two-connection test in test_pricing pins the race
itself; this walk shows the screen and the DB through many overlapping requests.

The DB read is saved beside the screenshots (db.txt). Exits 1 on any miss.
"""

import argparse
import json
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from drive import save, session, sidebar

BOQ_TITLE = "Merged rows pricing walk"
ROW = 7
DEVENV = Path(__file__).resolve().parents[4] / "scripts" / "devenv" / "devenv.sh"
LOCK_URL = "nirmaan_stack.api.boq.wizard.pricing.acquire_pricing_lock"
SAVE_URL = "nirmaan_stack.api.boq.wizard.pricing.save_cell_price"
# The body Frappe answered the failed heartbeat with on 2026-12-02 (its traceback cut to the last line).
FAILED_HEARTBEAT = {
    "exception": "psycopg2.errors.SerializationFailure: could not serialize access due to concurrent update",
    "exc_type": "SerializationFailure",
}
# Every save the page sends also sends two heartbeats at once, with the page's own CSRF token.
OVERLAP_SCRIPT = """
(() => {
  window.__overlap = { saves: [], heartbeats: [] };
  const open = XMLHttpRequest.prototype.open, setHeader = XMLHttpRequest.prototype.setRequestHeader,
        send = XMLHttpRequest.prototype.send;
  XMLHttpRequest.prototype.open = function (method, url) { this.__url = String(url); return open.apply(this, arguments); };
  XMLHttpRequest.prototype.setRequestHeader = function (k, v) {
    if (k.toLowerCase() === "x-frappe-csrf-token") this.__csrf = v;
    return setHeader.apply(this, arguments);
  };
  XMLHttpRequest.prototype.send = function (body) {
    if (this.__url.includes("%(save)s")) {
      const args = JSON.parse(body);
      this.addEventListener("loadend", () => window.__overlap.saves.push({ status: this.status, text: this.responseText.slice(0, 300) }));
      for (let i = 0; i < 2; i++) {
        fetch("/api/method/%(lock)s", {
          method: "POST",
          headers: { "Content-Type": "application/json", "X-Frappe-CSRF-Token": this.__csrf || window.csrf_token || "" },
          body: JSON.stringify({ boq_name: args.boq_name, sheet_name: args.sheet_name, committed_version: args.committed_version }),
        }).then(async r => window.__overlap.heartbeats.push({ status: r.status, text: (await r.text()).slice(0, 300) }));
      }
    }
    return send.apply(this, arguments);
  };
})();
""" % {"save": SAVE_URL, "lock": LOCK_URL}

ap = argparse.ArgumentParser()
ap.add_argument("--task", required=True)
ap.add_argument("--user", required=True)
ap.add_argument("--password", required=True)
ap.add_argument("--boq", required=True)
ap.add_argument("--project", required=True)
ap.add_argument("--part", choices=["failed-heartbeat", "overlap", "all"], default="all")
ap.add_argument("--rounds", type=int, default=10)
a = ap.parse_args()

misses: list[str] = []


def check(ok: bool, what: str) -> None:
    print(("seen   " if ok else "FAILED ") + what)
    if not ok:
        misses.append(what)


def db_read(since: str) -> str:
    return subprocess.run(
        [str(DEVENV), "script", a.task, str(Path(__file__).with_name("boq_pricing_lock_db.py")), a.boq, str(ROW), since],
        capture_output=True, text=True, check=True,
    ).stdout


def json_line(text: str, prefix: str):
    return json.loads(next(ln for ln in text.splitlines() if ln.startswith(prefix + " "))[len(prefix) + 1:])


def open_pricing(page) -> None:
    sidebar(page, "Projects")
    page.get_by_role("textbox", name="Search by Project Name...").fill(a.project)
    page.get_by_role("link", name=a.project, exact=True).first.click()
    page.get_by_role("button", name=re.compile(r"^BoQ")).first.click()
    boq_row = page.get_by_role("row").filter(has_text=BOQ_TITLE)
    boq_row.first.wait_for(timeout=30_000)
    boq_row.first.get_by_role("button", name="Edit BoQ").click()
    page.get_by_text("HVAC BOQ").first.wait_for(timeout=30_000)
    page.get_by_role("button", name="Tendering").first.click()
    page.get_by_text("complete with vibration isolators").first.wait_for(timeout=60_000)
    page.wait_for_timeout(1500)


def rate_box(page):
    header = page.get_by_role("row").filter(has_text="Rate (Combined)").first
    headers = [c.inner_text().strip() for c in header.get_by_role("columnheader").all()]
    excel_ix = next(i for i, h in enumerate(headers) if "Excel" in h)
    rate_ix = next(i for i, h in enumerate(headers) if "Rate (Combined)" in h)
    for row in page.get_by_role("row").all():
        cells = row.get_by_role("cell").all()
        number = re.search(r"\d+", cells[excel_ix].inner_text()) if len(cells) == len(headers) else None
        if number and number.group() == str(ROW):
            return cells[rate_ix].get_by_role("textbox")
    raise AssertionError(f"row {ROW} is not on screen")


def type_rate(page, rate: str) -> None:
    box = rate_box(page)
    box.fill(rate)
    box.press("Enter")


def errors_on_screen(page) -> list[str]:
    """Every toast, alert and error line on screen."""
    texts = []
    for loc in (page.get_by_role("alert"), page.get_by_role("status"), page.locator("[data-sonner-toast], li[role=status]"),
                page.get_by_text(re.compile(r"serializ|could not|failed|error", re.I))):
        texts += [t.strip() for t in loc.all_inner_texts() if t.strip()]
    return sorted(set(texts))


since = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
with session(a.task, a.user, a.password) as (page, out):
    page.set_viewport_size({"width": 1920, "height": 1080})
    open_pricing(page)
    if a.part in ("overlap", "all"):
        page.evaluate(OVERLAP_SCRIPT)  # the walk reaches the page by clicks, so no page load runs an init script
    save(page, out, "01-pricing")
    type_rate(page, "101")  # the first edit takes the lock
    page.wait_for_timeout(3000)
    save(page, out, "02-first-rate-typed")

    if a.part in ("failed-heartbeat", "all"):
        failed = []

        def fail_heartbeat(route):
            failed.append(route.request.url)
            route.fulfill(status=500, content_type="application/json", body=json.dumps(FAILED_HEARTBEAT))

        page.route(f"**/api/method/{LOCK_URL}", fail_heartbeat)
        page.wait_for_timeout(34_000)  # past the next ~30 s heartbeat
        page.unroute(f"**/api/method/{LOCK_URL}")
        check(bool(failed), "failed-heartbeat: the screen sent a heartbeat and it failed with SerializationFailure")
        shown = errors_on_screen(page)
        print(f"OBSERVED failed heartbeat: {len(failed)} request(s) failed; on screen: {shown or 'nothing'}")
        (out / "failed-heartbeat.txt").write_text(json.dumps({"failed_requests": failed, "on_screen": shown}, indent=1))
        save(page, out, "03-after-failed-heartbeat")

    if a.part in ("overlap", "all"):
        page.evaluate("window.__overlap = { saves: [], heartbeats: [] }")
        last = None
        for n in range(a.rounds):
            last = str(200 + n)
            type_rate(page, last)
            page.wait_for_timeout(1200)
        page.wait_for_timeout(3000)
        save(page, out, "04-after-overlapping-saves")
        seen = page.evaluate("window.__overlap")
        (out / "overlap.json").write_text(json.dumps(seen, indent=1))
        check(len(seen["saves"]) >= a.rounds, f"overlap: {len(seen['saves'])} saves sent (want {a.rounds})")
        check(len(seen["heartbeats"]) >= 2 * a.rounds,
              f"overlap: {len(seen['heartbeats'])} heartbeats sent beside them (want {2 * a.rounds})")
        bad = [r for r in seen["saves"] + seen["heartbeats"] if r["status"] != 200]
        check(not bad, f"overlap: every save and heartbeat answered 200 (failures: {bad[:3]})")
        shown = errors_on_screen(page)
        check(not shown, f"overlap: no error shows on screen (got {shown})")
        db = db_read(since)
        (out / "db.txt").write_text(db)
        locks, prices, errors = json_line(db, "LOCKS"), json_line(db, "PRICES"), json_line(db, "ERRORS")
        check(any(lk["locked_by"] == a.user for lk in locks), f"overlap DB: the lock is held by {a.user} ({locks})")
        check(any(float(p["rate"]) == float(last) for p in prices),
              f"overlap DB: row {ROW}'s current rate is the last typed, {last} ({prices})")
        check(not errors, f"overlap DB: no SerializationFailure logged since {since} ({errors})")

if misses:
    print(f"{len(misses)} miss(es)")
    sys.exit(1)
print("all seen")
