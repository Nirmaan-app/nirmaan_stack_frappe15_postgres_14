#!/usr/bin/env python3
"""Merged rows on the BoQ review screen (#1774), as an Estimates Executive.

    devenv.sh script <task> .claude/skills/verify/bin/boq_merged_rows_seed.py      # once: prints BOQ and PROJECT
    python3 .claude/skills/verify/bin/walk_boq_merged_rows.py --task <task> --user <email> --password <pw> \
        --boq <BOQ name> --project "<project_name>"

Sidebar "Projects" -> search the project -> its BoQ tab -> "Edit BoQ" on "Merged rows walk" -> Review. On the review
screen each merged row of the fixture (8 -> 7, 10 -> 9, 11 -> 9, 16 -> 15) must show "Merged into row N" and a blank
quantity, and its top row its real quantity. The env DB's BoQ Review Rows must hold the same merged_into_row, read
beside the screenshots (db.txt). Exits 1 on any miss.
"""

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

from drive import save, session, sidebar

# Excel row of each merged row -> its top row, and each top row's quantity (the fixture's, merged_items.py).
MERGED = {8: 7, 10: 9, 11: 9, 16: 15}
TOP_QTY = {7: "1", 9: "3", 15: "6"}
DEVENV = Path(__file__).resolve().parents[4] / "scripts" / "devenv" / "devenv.sh"

ap = argparse.ArgumentParser()
ap.add_argument("--task", required=True)
ap.add_argument("--user", required=True)
ap.add_argument("--password", required=True)
ap.add_argument("--boq", required=True)
ap.add_argument("--project", required=True)
a = ap.parse_args()

misses: list[str] = []


def check(ok: bool, what: str) -> None:
    print(("seen   " if ok else "FAILED ") + what)
    if not ok:
        misses.append(what)


with session(a.task, a.user, a.password) as (page, out):
    sidebar(page, "Projects")
    page.get_by_role("textbox", name="Search by Project Name...").fill(a.project)
    page.get_by_role("link", name=a.project, exact=True).first.click()
    page.get_by_role("button", name=re.compile(r"^BoQ")).first.click()
    boq_row = page.get_by_role("row").filter(has_text="Merged rows walk")
    boq_row.first.wait_for(timeout=30_000)
    save(page, out, "02-project-boq-tab")

    boq_row.first.get_by_role("button", name="Edit BoQ").click()
    page.get_by_text("HVAC BOQ").first.wait_for(timeout=30_000)
    save(page, out, "03-hub")

    page.get_by_role("button", name=re.compile(r"^Review", re.I)).first.click()
    page.get_by_text("Merged into row 7").first.wait_for(timeout=30_000)
    save(page, out, "04-review")

    # Column positions from the header row: Excel Row, D (Total Quantity) and G (the Block A quantity).
    header = page.get_by_role("row").filter(has_text="Total Quantity").first
    headers = [c.inner_text().strip() for c in header.get_by_role("columnheader").all()]

    def col(label: str) -> int:
        return next(i for i, h in enumerate(headers) if label in h)

    row_ix, qty_cols = col("Excel Row"), {"Total Quantity": col("Total Quantity"), "Block A": col("Quantity · Block A")}

    def cells_of(excel_row: int) -> list[str]:
        for row in page.get_by_role("row").all():
            cells = row.get_by_role("cell").all()
            if len(cells) == len(headers) and cells[row_ix].inner_text().strip() == str(excel_row):
                return [c.inner_text().strip() for c in cells]
        return []

    for row_no, top in MERGED.items():
        cells = cells_of(row_no)
        check(bool(cells), f"row {row_no} is on screen")
        check(any(c.startswith(f"Merged into row {top}") for c in cells), f"row {row_no} shows 'Merged into row {top}'")
        for name, ix in qty_cols.items():
            got = cells[ix] if cells else None
            check(got == "", f"row {row_no} {name} quantity is blank (got {got!r})")
    for top, qty in TOP_QTY.items():
        cells = cells_of(top)
        check(bool(cells), f"top row {top} is on screen")
        check(not any("Merged into row" in c for c in cells), f"top row {top} has no merged pill")
        for name, ix in qty_cols.items():
            got = cells[ix] if cells else None
            check(got == qty, f"top row {top} keeps its {name} quantity {qty} (got {got!r})")

    page.get_by_text("Merged into row 9").first.hover()
    save(page, out, "05-review-hover")
    page.set_viewport_size({"width": 390, "height": 844})
    page.wait_for_timeout(800)
    save(page, out, "06-review-390")

    db = subprocess.run(
        [str(DEVENV), "script", a.task, str(Path(__file__).with_name("boq_merged_rows_db.py")), a.boq],
        capture_output=True, text=True, check=True,
    ).stdout
    (out / "db.txt").write_text(db)
    line = next(ln for ln in db.splitlines() if ln.startswith("ROWS "))
    stored = {r[0]: r[1] for r in json.loads(line[5:])}
    check({r: t for r, t in stored.items() if t} == MERGED, f"DB merged_into_row is {MERGED} (got {stored})")

    print(f"evidence: {out}")

if misses:
    print(f"{len(misses)} miss(es)")
    sys.exit(1)
print("all seen")
