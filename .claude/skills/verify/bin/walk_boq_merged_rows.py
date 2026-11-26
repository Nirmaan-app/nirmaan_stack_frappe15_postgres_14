#!/usr/bin/env python3
"""Merged rows on the BoQ review screen (#1774) and in the pricing editor (#1775), as an Estimates Executive.

    devenv.sh script <task> .claude/skills/verify/bin/boq_merged_rows_seed.py          # once: prints BOQ and PROJECT
    devenv.sh script <task> .claude/skills/verify/bin/boq_merged_rows_pricing_seed.py  # once: prints BOQ (committed)
    python3 .claude/skills/verify/bin/walk_boq_merged_rows.py --task <task> --user <email> --password <pw> \
        --boq <review BOQ name> --pricing-boq <pricing BOQ name> --project "<project_name>"

Review screen: sidebar "Projects" -> search the project -> its BoQ tab -> "Edit BoQ" on "Merged rows walk" -> Review.
Each merged row of the fixture (8 -> 7, 10 -> 9, 11 -> 9, 16 -> 15) must show "Merged into row N" and a blank
quantity, and its top row its real quantity. The env DB's BoQ Review Rows must hold the same merged_into_row.

Pricing editor: the same project's BoQ tab -> "Edit BoQ" on "Merged rows pricing walk" -> "Tendering". Each merged
row must show the lock (with the hover text "Merged with row N in the client's file. Price it on row N."), the grey
tint, the "Merged into row N" pill, blank Qty, Rate and Amount and no rate box; every other row shows none of these.
With "Price any row" on, a merged row still has no rate box while the Preamble gets one. A paste of a top row's rate
onto a merged row's rate is refused: the cell stays blank and the DB holds no price on any merged row.

DB reads are saved beside the screenshots (db.txt, db-pricing.txt). Exits 1 on any miss.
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
PRICING_BOQ_TITLE = "Merged rows pricing walk"
DEVENV = Path(__file__).resolve().parents[4] / "scripts" / "devenv" / "devenv.sh"

ap = argparse.ArgumentParser()
ap.add_argument("--task", required=True)
ap.add_argument("--user", required=True)
ap.add_argument("--password", required=True)
ap.add_argument("--boq", required=True)
ap.add_argument("--pricing-boq", required=True)
ap.add_argument("--project", required=True)
a = ap.parse_args()

misses: list[str] = []


def check(ok: bool, what: str) -> None:
    print(("seen   " if ok else "FAILED ") + what)
    if not ok:
        misses.append(what)


def db_read(script: str, boq: str) -> str:
    return subprocess.run(
        [str(DEVENV), "script", a.task, str(Path(__file__).with_name(script)), boq],
        capture_output=True, text=True, check=True,
    ).stdout


def json_line(text: str, prefix: str):
    return json.loads(next(ln for ln in text.splitlines() if ln.startswith(prefix + " "))[len(prefix) + 1:])


def open_boq(page, title: str) -> None:
    sidebar(page, "Projects")
    page.get_by_role("textbox", name="Search by Project Name...").fill(a.project)
    page.get_by_role("link", name=a.project, exact=True).first.click()
    page.get_by_role("button", name=re.compile(r"^BoQ")).first.click()
    boq_row = page.get_by_role("row").filter(has_text=title)
    boq_row.first.wait_for(timeout=30_000)
    boq_row.first.get_by_role("button", name="Edit BoQ").click()
    page.get_by_text("HVAC BOQ").first.wait_for(timeout=30_000)


class Grid:
    """The table on screen, its columns found by header text, its rows by Excel row number."""

    def __init__(self, page, header_text: str):
        self.page = page
        header = page.get_by_role("row").filter(has_text=header_text).first
        self.headers = [c.inner_text().strip() for c in header.get_by_role("columnheader").all()]

    def col(self, label: str) -> int:
        return next(i for i, h in enumerate(self.headers) if label in h)

    def row(self, excel_row: int, row_ix: int):
        for row in self.page.get_by_role("row").all():
            cells = row.get_by_role("cell").all()
            if len(cells) == len(self.headers) and re.sub(r"\D", "", cells[row_ix].inner_text()) == str(excel_row):
                return row, cells
        return None, []


with session(a.task, a.user, a.password) as (page, out):
    # ── Review screen (#1774) ──
    open_boq(page, "Merged rows walk")
    save(page, out, "03-hub")
    page.get_by_role("button", name=re.compile(r"^Review", re.I)).first.click()
    page.get_by_text("Merged into row 7").first.wait_for(timeout=30_000)
    save(page, out, "04-review")

    grid = Grid(page, "Total Quantity")
    row_ix = grid.col("Excel Row")
    qty_cols = {"Total Quantity": grid.col("Total Quantity"), "Block A": grid.col("Quantity · Block A")}

    def cells_of(excel_row: int) -> list[str]:
        return [c.inner_text().strip() for c in grid.row(excel_row, row_ix)[1]]

    for row_no, top in MERGED.items():
        cells = cells_of(row_no)
        check(bool(cells), f"review: row {row_no} is on screen")
        check(any(c.startswith(f"Merged into row {top}") for c in cells), f"review: row {row_no} shows 'Merged into row {top}'")
        for name, ix in qty_cols.items():
            got = cells[ix] if cells else None
            check(got == "", f"review: row {row_no} {name} quantity is blank (got {got!r})")
    for top, qty in TOP_QTY.items():
        cells = cells_of(top)
        check(bool(cells), f"review: top row {top} is on screen")
        check(not any("Merged into row" in c for c in cells), f"review: top row {top} has no merged pill")
        for name, ix in qty_cols.items():
            got = cells[ix] if cells else None
            check(got == qty, f"review: top row {top} keeps its {name} quantity {qty} (got {got!r})")

    page.get_by_text("Merged into row 9").first.hover()
    save(page, out, "05-review-hover")
    page.set_viewport_size({"width": 390, "height": 844})
    page.wait_for_timeout(800)
    save(page, out, "06-review-390")

    db = db_read("boq_merged_rows_db.py", a.boq)
    (out / "db.txt").write_text(db)
    stored = {r[0]: r[1] for r in json_line(db, "ROWS")}
    check({r: t for r, t in stored.items() if t} == MERGED, f"review DB merged_into_row is {MERGED} (got {stored})")

    # ── Pricing editor (#1775) ──
    page.set_viewport_size({"width": 1920, "height": 1080})
    open_boq(page, PRICING_BOQ_TITLE)
    page.get_by_role("button", name="Tendering").first.click()
    page.get_by_text("complete with vibration isolators").first.wait_for(timeout=60_000)
    page.wait_for_timeout(1500)
    save(page, out, "07-pricing")

    grid = Grid(page, "Rate (Combined)")
    p_row_ix = grid.col("Excel")
    figure_cols = {"Qty": grid.col("Total Qua"), "Rate": grid.col("Rate (Combined)"), "Amount": grid.col("Amou")}
    rate_ix = figure_cols["Rate"]
    excel_rows = [7, 8, 9, 10, 11, 15, 16, 17]

    def lock_text(top: int) -> str:
        return f"Merged with row {top} in the client's file. Price it on row {top}."

    for row_no in excel_rows:
        tr, cells = grid.row(row_no, p_row_ix)
        check(bool(cells), f"pricing: row {row_no} is on screen")
        if not cells:
            continue
        top = MERGED.get(row_no)
        locks = tr.get_by_role("img", name=re.compile("^Merged with row")).count()
        tinted = "bg-muted/60" in (tr.get_attribute("class") or "")
        has_pill = any(c.inner_text().strip().startswith("Merged into row") for c in cells)
        rate_box = cells[rate_ix].get_by_role("textbox").count()
        if top:
            check(locks == 1, f"pricing: row {row_no} shows the lock")
            check(cells[p_row_ix].get_attribute("title") == lock_text(top),
                  f"pricing: row {row_no} hover text is {lock_text(top)!r}")
            check(tinted, f"pricing: row {row_no} has the grey tint")
            check(any(c.inner_text().strip().startswith(f"Merged into row {top}") for c in cells),
                  f"pricing: row {row_no} shows the pill 'Merged into row {top}'")
            for name, ix in figure_cols.items():
                got = cells[ix].inner_text().strip()
                check(got == "", f"pricing: row {row_no} {name} is blank (got {got!r})")
            check(rate_box == 0, f"pricing: row {row_no} has no rate box")
        else:
            check(locks == 0 and not tinted and not has_pill, f"pricing: row {row_no} has no lock, tint or pill")
            check(rate_box == 1, f"pricing: row {row_no} has a rate box")

    page.get_by_role("img", name=re.compile("Merged with row 9")).first.hover()
    save(page, out, "08-pricing-hover")

    # "Price any row" on: the Preamble (row 5) gets a rate box, the merged rows still have none.
    page.get_by_role("button", name="Price any row").click()
    page.get_by_role("button", name="Pricing any row").wait_for(timeout=10_000)
    page.wait_for_timeout(600)
    check(grid.row(5, p_row_ix)[1][rate_ix].get_by_role("textbox").count() == 1,
          "pricing: with Price any row on, the Preamble row 5 has a rate box")
    for row_no in MERGED:
        cells = grid.row(row_no, p_row_ix)[1]
        check(bool(cells) and cells[rate_ix].get_by_role("textbox").count() == 0,
              f"pricing: with Price any row on, row {row_no} still has no rate box")
    save(page, out, "09-price-any-row")

    # A paste of row 7's rate onto row 8's rate is refused.
    grid.row(7, p_row_ix)[1][rate_ix].get_by_role("textbox").click()
    page.keyboard.press("Control+c")
    grid.row(8, p_row_ix)[1][rate_ix].click()
    page.keyboard.press("Control+v")
    page.wait_for_timeout(2500)
    save(page, out, "10-paste-refused")
    check(page.get_by_text(re.compile(r"Wrote 0 cells; skipped 1")).count() > 0,
          "pricing: the paste onto row 8 says 'Wrote 0 cells; skipped 1'")
    got = grid.row(8, p_row_ix)[1][rate_ix].inner_text().strip()
    check(got == "", f"pricing: after a paste, row 8's rate is still blank (got {got!r})")

    db = db_read("boq_merged_rows_pricing_db.py", a.pricing_boq)
    (out / "db-pricing.txt").write_text(db)
    nodes = {r[0]: r[1] for r in json_line(db, "NODES")}
    check({r: t for r, t in nodes.items() if t} == MERGED, f"pricing DB merged_into_row is {MERGED} (got {nodes})")
    priced_merged = [p for p in json_line(db, "PRICES") if p[0] in MERGED]
    check(priced_merged == [], f"pricing DB holds no rate on a merged row (got {priced_merged})")

    page.set_viewport_size({"width": 768, "height": 1024})
    page.wait_for_timeout(800)
    page.get_by_role("img", name=re.compile("Merged with row 7")).first.scroll_into_view_if_needed()
    page.screenshot(path=str(out / "11-pricing-768.png"))
    page.set_viewport_size({"width": 390, "height": 844})
    page.wait_for_timeout(800)
    save(page, out, "12-pricing-390")

    print(f"evidence: {out}")

if misses:
    print(f"{len(misses)} miss(es)")
    sys.exit(1)
print("all seen")
