#!/usr/bin/env python3
"""Merged rows in the two carry dialogs (#1783), as an Estimates Executive.

    devenv.sh script <task> .claude/skills/verify/bin/boq_merged_rows_carry_seed.py   # once: COPY_BOQ, REVISION_BOQ
    python3 .claude/skills/verify/bin/walk_boq_merged_rows_carry.py --task <task> --user <email> --password <pw> \
        --project "<project_name>"

Copy-forward: sidebar "Projects" -> the project -> its BoQ tab -> "Edit BoQ" on "Merged rows copy-forward walk" ->
"Tendering" -> the Version picker -> Version 1 -> "Copy rates forward". Each merged row (8, 10, 11, 16) is listed as
Skipped with the merged-row reason, and the Remarks and Colours layers note 1 merged-row skip each.

Revision carry: "Edit BoQ" on "Merged rows carry walk revision" -> "Tendering" -> "Carry rates from original". The
sheet counts 4 skipped; its "not carried" list names each merged row with the merged-row label, and the layers note
their merged-row skips.

Then each dialog is applied with its Remarks and Cell colours layers ticked ("Copy N changes forward", "Carry"), and the DB read (`boq_merged_rows_carry_db.py`, saved
as db-copy-forward.txt and db-revision.txt) shows the rates on top rows 6, 7, 9 and 15, the remark and colour on row 7,
and no record on a merged row. The carry seed clears both destinations on each run. Exits 1 on any miss.
"""

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

from drive import save, session, sidebar

MERGED = {8: 7, 10: 9, 11: 9, 16: 15}  # each merged row -> the top row its reason must name
DEVENV = Path(__file__).resolve().parents[4] / "scripts" / "devenv" / "devenv.sh"
# What each carry lands, read off the seed: rates on every priced item row but the merged ones, layers on row 7.
LANDED = {"BoQ Cell Pricing": [6, 7, 9, 15], "BoQ Cell Remark": [7], "BoQ Cell Color": [7]}
LAYER_NOTE = "skipped — merged rows take nothing; their item is on its top row"

ap = argparse.ArgumentParser()
ap.add_argument("--task", required=True)
ap.add_argument("--user", required=True)
ap.add_argument("--password", required=True)
ap.add_argument("--project", required=True)
a = ap.parse_args()

misses: list[str] = []


def check(ok: bool, what: str) -> None:
    print(("seen   " if ok else "FAILED ") + what)
    if not ok:
        misses.append(what)


def landed(boq: str, out: Path, name: str) -> None:
    """Read the carried records back and check they sit on top rows only."""
    text = subprocess.run([str(DEVENV), "script", a.task, str(Path(__file__).with_name("boq_merged_rows_carry_db.py")),
                           boq], capture_output=True, text=True, check=True).stdout
    (out / name).write_text(text)
    lines = {ln.split(" ", 1)[0]: json.loads(ln.split(" ", 1)[1]) for ln in text.splitlines()
             if ln.startswith(("MERGED ", "RECORDS "))}
    merged = {int(k): v for k, v in lines["MERGED"].items()}
    check(merged == MERGED, f"{name}: the destination's merged rows are {MERGED} (got {merged})")
    for doctype, rows in LANDED.items():
        got = lines["RECORDS"][doctype]
        check(got == rows, f"{name}: {doctype} landed on rows {rows} and on no merged row (got {got})")


def tick_layers(dialog) -> None:
    """The remark and colour layers are unticked by default; tick both so the apply carries them."""
    for name in ("Carry remarks", "Carry cell colours"):
        box = dialog.get_by_role("checkbox", name=name)
        if box.get_attribute("aria-checked") != "true" and not box.is_checked():
            box.click()


def boq_of(page) -> str:
    return re.search(r"/hub/(BOQ-[\d-]+)/", page.url).group(1)


def open_pricing(page, title: str) -> None:
    sidebar(page, "Projects")
    page.get_by_role("textbox", name="Search by Project Name...").fill(a.project)
    page.get_by_role("link", name=a.project, exact=True).first.click()
    page.get_by_role("button", name=re.compile(r"^BoQ")).first.click()
    boq_row = page.get_by_role("row").filter(has_text=title)
    boq_row.first.wait_for(timeout=30_000)
    boq_row.first.get_by_role("button", name="Edit BoQ").click()
    page.get_by_text("HVAC BOQ").first.wait_for(timeout=30_000)
    page.get_by_role("button", name="Tendering").first.click()
    page.get_by_text("complete with vibration isolators").first.wait_for(timeout=60_000)
    page.wait_for_timeout(1500)


with session(a.task, a.user, a.password) as (page, out):
    page.set_viewport_size({"width": 1600, "height": 1000})

    # ── Copy-forward ──
    open_pricing(page, "Merged rows copy-forward walk")
    save(page, out, "01-copy-forward-pricing")
    page.get_by_role("combobox").filter(has_text="Version").first.click()
    page.get_by_role("option", name=re.compile(r"^Version 1 ")).click()
    page.get_by_role("button", name="Copy rates forward").click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_text("Row").first.wait_for(timeout=30_000)
    page.wait_for_timeout(1000)
    save(page, out, "02-copy-forward-dialog")
    rows = dialog.get_by_role("row").all()
    reasons = {}
    for r in rows:
        cells = [c.inner_text().strip() for c in r.get_by_role("cell").all()]
        if len(cells) >= 5 and cells[1].isdigit():
            reasons[int(cells[1])] = (cells[2], cells[4])
    for row, top in MERGED.items():
        desc, status = reasons.get(row, ("", ""))
        want = f"Merged into row {top} in the current version -- not copied."
        check(want in desc and status.lower().startswith("skipped"),
              f"copy-forward row {row}: Skipped with the merged-row reason (got {status!r} / {desc!r})")
    for row in (6, 7, 9, 15):
        check(row in reasons and not reasons[row][1].lower().startswith("skipped"),
              f"copy-forward row {row}: offered to copy (got {reasons.get(row)})")
    note = dialog.get_by_text(re.compile("1 " + re.escape(LAYER_NOTE)))
    check(note.count() >= 2, f"copy-forward layers note 1 merged-row skip on Remarks and Colours ({note.count()} seen)")
    if note.count():
        note.first.scroll_into_view_if_needed()
    for row in MERGED:
        check(dialog.get_by_role("checkbox", name=f"Copy row {row}").count() == 0,
              f"copy-forward row {row}: has no Copy box")
    tick_layers(dialog)
    save(page, out, "03-copy-forward-layers")
    dialog.get_by_role("button", name=re.compile(r"^Copy .* forward$")).click()
    dialog.wait_for(state="hidden", timeout=60_000)
    page.wait_for_timeout(1500)
    save(page, out, "03b-copy-forward-applied")
    landed(boq_of(page), out, "db-copy-forward.txt")

    # ── Revision carry ──
    open_pricing(page, "Merged rows carry walk revision")
    page.get_by_role("button", name="Carry rates from original").click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_text(re.compile(r"\d+ to copy")).first.wait_for(timeout=30_000)
    check(dialog.get_by_text(re.compile(r"· 4 skipped")).count() >= 1, "revision carry: the sheet counts 4 skipped")
    dialog.get_by_text(re.compile(r"^\d+ not carried$")).first.click()
    page.wait_for_timeout(500)
    save(page, out, "04-revision-carry-dialog")
    labels = {}
    for li in dialog.get_by_role("listitem").filter(has_text="Merged into row").all():
        words = li.inner_text().split()
        labels[int(words[0])] = " ".join(words[-4:])
    want = {row: f"Merged into row {top}" for row, top in MERGED.items()}
    check(labels == want, f"revision carry: the not-carried list labels each merged row with its top row (got {labels})")
    note = dialog.get_by_text(re.compile("1 " + re.escape(LAYER_NOTE)))
    check(note.count() >= 2, f"revision carry layers note 1 merged-row skip on Remarks and Colours ({note.count()} seen)")
    if note.count():
        note.first.scroll_into_view_if_needed()
    tick_layers(dialog)
    save(page, out, "05-revision-carry-layers")
    dialog.get_by_role("button", name="Carry", exact=True).click()
    dialog.wait_for(state="hidden", timeout=60_000)
    page.wait_for_timeout(1500)
    save(page, out, "06-revision-carry-applied")
    landed(boq_of(page), out, "db-revision.txt")

print("misses:", len(misses))
sys.exit(1 if misses else 0)
