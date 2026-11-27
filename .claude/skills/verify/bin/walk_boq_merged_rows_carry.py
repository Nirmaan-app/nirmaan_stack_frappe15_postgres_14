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
their merged-row skips. Nothing is applied: the walk screenshots the plan only. Exits 1 on any miss.
"""

import argparse
import re
import sys

from drive import save, session, sidebar

MERGED = {8: 7, 10: 9, 11: 9, 16: 15}  # each merged row -> the top row its reason must name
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
    save(page, out, "03-copy-forward-layers")
    page.keyboard.press("Escape")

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
    save(page, out, "05-revision-carry-layers")
    page.keyboard.press("Escape")

print("misses:", len(misses))
sys.exit(1 if misses else 0)
