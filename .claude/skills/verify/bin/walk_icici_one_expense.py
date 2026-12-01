#!/usr/bin/env python3
"""Walk: an Accountant Lead Creates an expense from ICICI Bank Statement lines that share one Tran. Id, in Bulk Import.
Two different lines of that Tran. Id each take their own expense; one bank line staged again by a second import takes
none. Each step is asserted on screen and by a DB read; it exits 1 when one is not seen (it walks on past a miss, and
lists every miss at the end).

    python3 .claude/skills/verify/bin/walk_icici_one_expense.py --task <task> --lead <email> --password <pw>

The user needs the password on the env DB (`devenv.sh run <task> set-password <email> <pw>`). It seeds three made-up
open lines (`icici_one_expense_seed.py`; the Tran. Id carries a stamp, so every run is new): `first` and `twin` in one
import with a remark each, and `copy` in a second import with `first`'s remark. The created expenses stay.

As the Accountant Lead, sidebar Bulk Import Transactions -> Not Matched – Outflow -> search the Tran. Id (three lines):
 1. The twin line: Choose -> Create a new expense -> Non project expense, a type, a description -> Confirm → Paid.
    It leaves the tab. DB: the line Settled to one Non Project Expense the import created.
 2. A line with the other remark, the same way: also recorded. DB: a second expense; the two lines' match rows
    carry different line identities.
 3. The last line, the other staged copy of that bank line: Confirm → Paid asks "Create anyway?" (its money is
    already recorded); Create anyway -> "This transfer was not recorded. Already imported in batch <the first
    copy's import> as Non Project Expenses <the first copy's expense>." DB: the line still open with no match, and
    still one expense with that payment reference.
"""

import argparse
import datetime
import json
import re
import subprocess

from cashbook_walk import search
from drive import save, session, sidebar

BIN = ".claude/skills/verify/bin"
NOT_MATCHED_TAB = re.compile(r"^Not Matched – Outflow")

ap = argparse.ArgumentParser()
ap.add_argument("--task", required=True)
ap.add_argument("--lead", required=True)
ap.add_argument("--password", required=True)
a = ap.parse_args()

STAMP = datetime.datetime.now(datetime.timezone.utc).strftime("%m%d%H%M%S")
MISSES: list[str] = []


def devenv(*args: str) -> str:
    return subprocess.run(["scripts/devenv/devenv.sh", *args], capture_output=True, text=True, check=True).stdout


def check(ok: bool, what: str) -> bool:
    print(f"{'seen' if ok else 'NOT SEEN'}: {what}")
    if not ok:
        MISSES.append(what)
    return ok


seeded = dict(re.findall(r"^(\w+): (.*)$", devenv("script", a.task, f"{BIN}/icici_one_expense_seed.py", STAMP), re.M))
TRAN, TYPE = seeded["tran_id"], seeded["type"]
COPIES = {seeded["first"], seeded["copy"]}


def db() -> dict:
    out = devenv("script", a.task, f"{BIN}/icici_one_expense_db.py", TRAN)
    return json.loads(next(line for line in out.splitlines() if line.startswith("JSON:"))[5:])["lines"]


def open_lines(page, remark: str):
    """Not Matched – Outflow, searched by the Tran. Id: the open lines with this remark."""
    page.get_by_role("button", name=NOT_MATCHED_TAB).click()
    search(page, TRAN)
    return page.get_by_role("row").filter(has_text=remark)


def choose(page, dialog, label: str, option: str):
    dialog.get_by_text(label, exact=True).locator("xpath=following-sibling::*[1]").click()
    page.get_by_role("option", name=option, exact=True).first.click()
    page.wait_for_timeout(500)


def confirm_a_create(page, out, remark: str, name: str):
    """Choose -> Create a new expense -> a Non project expense of `TYPE` -> Confirm → Paid, on the first open line
    with `remark`. Returns the decision dialog."""
    open_lines(page, remark).first.get_by_role("button", name="Choose").click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_role("button", name=re.compile("^Create a new expense")).click()
    choose(page, dialog, "Kind", "Non project expense")
    choose(page, dialog, "Expense type", TYPE)
    dialog.get_by_placeholder("What was this for?").fill(f"Walk {STAMP}: {name}")
    save(page, out, f"{name}-1-create-form")
    dialog.get_by_role("button", name="Confirm → Paid").click()
    return dialog


def settled_to(lines: dict, line: str) -> list:
    return lines[line]["settled"]


with session(a.task, a.lead, a.password) as (page, out):
    (out / "seeded.json").write_text(json.dumps(seeded, indent=2))
    sidebar(page, "Bulk Import Transactions")
    page.get_by_role("heading", name="Bulk Import Transactions").wait_for()
    rows = open_lines(page, f"WalkInsuranceRenewal{STAMP}")
    rows.first.wait_for(timeout=30_000)
    check(rows.count() == 3, f"the search finds the three open lines of Tran. Id {TRAN}")
    check(open_lines(page, seeded["first_remark"]).count() == 2, "two of them are copies of one bank line (one remark)")
    save(page, out, "01-three-open-lines")

    dialog = confirm_a_create(page, out, seeded["twin_remark"], "02-twin")
    dialog.wait_for(state="hidden", timeout=60_000)
    check(open_lines(page, seeded["twin_remark"]).count() == 0, "the twin line left Not Matched – Outflow after its Create")
    save(page, out, "02-twin-2-created")
    lines = db()
    twin = settled_to(lines, seeded["twin"])
    check(len(twin) == 1 and twin[0]["created_by_import"] == 1 and twin[0]["target_doctype"] == "Non Project Expenses",
          "DB: the twin line is Settled to one Non Project Expense its Create made")

    dialog = confirm_a_create(page, out, seeded["first_remark"], "03-first-copy")
    dialog.wait_for(state="hidden", timeout=60_000)
    left = open_lines(page, seeded["first_remark"])
    check(left.count() == 1, "one copy of the other line was recorded too: a second line of the Tran. Id took its own expense")
    save(page, out, "03-first-copy-2-created")
    lines = db()
    created = [line for line in COPIES if settled_to(lines, line)]
    check(len(created) == 1, "DB: exactly one of the two copies is Settled")
    holder = created[0] if created else seeded["first"]
    other = next(iter(COPIES - {holder}))
    held = settled_to(lines, holder)[0] if created else {}
    check(bool(twin) and held.get("target_name") not in (None, twin[0]["target_name"]),
          "DB: the two different lines hold two different expenses")
    check(bool(twin) and bool(held.get("line_identity")) and held.get("line_identity") != twin[0].get("line_identity"),
          "DB: their match rows carry different line identities")

    dialog = confirm_a_create(page, out, seeded["first_remark"], "04-other-copy")
    alert = page.get_by_role("alertdialog", name="Create anyway?")
    alert.wait_for(timeout=30_000)
    check(lines[holder]["batch"] in alert.inner_text() and holder in alert.inner_text(),
          "the other copy's Create asks first: its money is already recorded, naming the first copy's line and import")
    save(page, out, "04-other-copy-2-create-anyway")
    alert.get_by_role("button", name="Create anyway").click()
    refusal = f"Already imported in batch {lines[holder]['batch']} as Non Project Expenses {held.get('target_name')}."
    dialog.get_by_text("This transfer was not recorded.").wait_for(timeout=60_000)
    text = dialog.inner_text()
    check(refusal in text, f"the screen refuses it: {refusal!r}")
    check(bool(twin) and twin[0]["target_name"] not in text, "the refusal does not name the twin line's expense")
    save(page, out, "04-other-copy-3-refused")
    dialog.get_by_role("button", name="Close").click()

    lines = db()
    (out / "db.json").write_text(json.dumps(lines, indent=2))
    check(lines[other]["row_status"] == "Mismatched" and not settled_to(lines, other),
          "DB: the other copy is still open, with no match")
    check(lines[holder]["expenses"] == [held.get("target_name")],
          "DB: the bank line's payment reference is on one expense only")
    print(f"evidence: {out}")

print(f"misses: {len(MISSES)}")
for miss in MISSES:
    print(f"  NOT SEEN: {miss}")
raise SystemExit(1 if MISSES else 0)
