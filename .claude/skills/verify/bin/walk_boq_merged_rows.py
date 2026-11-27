#!/usr/bin/env python3
"""Merged rows on the BoQ review screen (#1774) and in the pricing editor (#1775, #1780), as an Estimates Executive.

    devenv.sh script <task> .claude/skills/verify/bin/boq_merged_rows_seed.py          # once: prints BOQ and PROJECT
    devenv.sh script <task> .claude/skills/verify/bin/boq_merged_rows_pricing_seed.py  # once: prints BOQ (committed)
    devenv.sh script <task> .claude/skills/verify/bin/boq_merged_rows_category_seed.py # once: prints BOQ (categorised)
    python3 .claude/skills/verify/bin/walk_boq_merged_rows.py --task <task> --user <email> --password <pw> \
        --boq <review BOQ name> --pricing-boq <pricing BOQ name> --category-boq <category BOQ name> \
        --project "<project_name>"

Review screen: sidebar "Projects" -> search the project -> its BoQ tab -> "Edit BoQ" on "Merged rows walk" -> Review.
Each merged row of the fixture (8 -> 7, 10 -> 9, 11 -> 9, 16 -> 15) must show "Merged into row N" and a blank
quantity, and its top row its real quantity. The env DB's BoQ Review Rows must hold the same merged_into_row.

Pricing editor: the same project's BoQ tab -> "Edit BoQ" on "Merged rows pricing walk" -> "Tendering". Each merged
row must show the lock (with the hover text "Merged with row N in the client's file. Price it on row N."), the grey
tint, the "Merged into row N" pill, blank Qty, Rate and Amount and no rate box; every other row shows none of these.
With "Price any row" on, a merged row still has no rate box while the Preamble gets one. A paste of a top row's rate
onto a merged row's rate is refused: the cell stays blank and the DB holds no price on any merged row.

Category column (#1780): "Edit BoQ" on "Merged rows category walk" -> "Tendering". Its merged rows 8 and 10 are a Line
Item and a Preamble with no category; every other item row has one. No banner says rows still need a category; the
Category cell of rows 8 and 10 is not amber, and a click on it opens no category picker, while a click on row 7's
opens one. The DB's category gate and freeze summary count 0 blank rows, and no merged row holds a category.

DB reads are saved beside the screenshots (db.txt, db-pricing.txt, db-category.txt). Exits 1 on any miss.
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
CATEGORY_BOQ_TITLE = "Merged rows category walk"
# The category seed retypes these merged rows to item types (the parser makes every merged row of the fixture a note).
CATEGORY_MERGED_ITEMS = {8: "Line Item", 10: "Preamble"}
DEVENV = Path(__file__).resolve().parents[4] / "scripts" / "devenv" / "devenv.sh"

ap = argparse.ArgumentParser()
ap.add_argument("--task", required=True)
ap.add_argument("--user", required=True)
ap.add_argument("--password", required=True)
ap.add_argument("--boq", required=True)
ap.add_argument("--pricing-boq", required=True)
ap.add_argument("--category-boq", required=True)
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
            # The Excel-row cell's first number (a lock or tick box beside it carries no text).
            number = re.search(r"\d+", cells[row_ix].inner_text()) if len(cells) == len(self.headers) else None
            if number and number.group() == str(excel_row):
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
    # Every data row of the fixture: the section (5), the items (6, 7, 9, 12-15, 17) and the merged rows.
    item_rows = {6, 7, 9, 12, 13, 14, 15, 17}

    def lock_text(top: int) -> str:
        return f"Merged with row {top} in the client's file. Price it on row {top}."

    def rate_cell(row_no: int):
        """The rate cell of one Excel row, or None (recorded as a miss) when the row is not on screen."""
        cells = grid.row(row_no, p_row_ix)[1]
        check(bool(cells), f"pricing: row {row_no} is on screen")
        return cells[rate_ix] if cells else None

    for row_no in range(5, 18):
        tr, cells = grid.row(row_no, p_row_ix)
        check(bool(cells), f"pricing: row {row_no} is on screen")
        if not cells:
            continue
        top = MERGED.get(row_no)
        locks = tr.get_by_role("img", name=re.compile("^Merged with row")).count()
        tinted = "bg-muted/60" in (tr.get_attribute("class") or "")
        pills = [c.inner_text().strip() for c in cells if c.inner_text().strip().startswith("Merged into row")]
        rate_box = cells[rate_ix].get_by_role("textbox").count()
        if top:
            check(locks == 1, f"pricing: row {row_no} shows the lock")
            check(cells[p_row_ix].get_attribute("title") == lock_text(top),
                  f"pricing: row {row_no} hover text is {lock_text(top)!r}")
            check(tinted, f"pricing: row {row_no} has the grey tint")
            check(any(p.startswith(f"Merged into row {top}") for p in pills),
                  f"pricing: row {row_no} shows the pill 'Merged into row {top}'")
            for name, ix in figure_cols.items():
                got = cells[ix].inner_text().strip()
                check(got == "", f"pricing: row {row_no} {name} is blank (got {got!r})")
            check(rate_box == 0, f"pricing: row {row_no} has no rate box")
        else:
            check(locks == 0 and not tinted and not pills, f"pricing: row {row_no} has no lock, tint or pill")
            if row_no in item_rows:
                check(rate_box == 1, f"pricing: item row {row_no} has a rate box")

    page.get_by_role("img", name=re.compile("Merged with row 9")).first.hover()
    save(page, out, "08-pricing-hover")

    # "Price any row" on: the Preamble (row 5) gets a rate box, the merged rows still have none.
    page.get_by_role("button", name="Price any row").click()
    page.get_by_role("button", name="Pricing any row").wait_for(timeout=10_000)
    page.wait_for_timeout(600)
    cell = rate_cell(5)
    check(bool(cell) and cell.get_by_role("textbox").count() == 1,
          "pricing: with Price any row on, the Preamble row 5 has a rate box")
    for row_no in MERGED:
        cell = rate_cell(row_no)
        check(bool(cell) and cell.get_by_role("textbox").count() == 0,
              f"pricing: with Price any row on, row {row_no} still has no rate box")
    save(page, out, "09-price-any-row")

    # A paste of row 7's rate (the workbook's 100000) onto row 8's rate is refused.
    source, target = rate_cell(7), rate_cell(8)
    if source and target:
        box = source.get_by_role("textbox")
        check(box.input_value() == "100000", f"pricing: row 7's rate to copy is 100000 (got {box.input_value()!r})")
        box.click()
        page.keyboard.press("Control+c")
        target.click()
        page.keyboard.press("Control+v")
        page.wait_for_timeout(2500)
        save(page, out, "10-paste-refused")
        check(page.get_by_text("Wrote 0 cells; skipped 1 not priceable.").count() > 0,
              "pricing: the paste onto row 8 says 'Wrote 0 cells; skipped 1 not priceable.'")
        target = rate_cell(8)
        got = target.inner_text().strip() if target else None
        check(got == "", f"pricing: after the paste, row 8's rate is still blank (got {got!r})")

    db = db_read("boq_merged_rows_pricing_db.py", a.pricing_boq)
    (out / "db-pricing.txt").write_text(db)
    nodes = {r[0]: r[1] for r in json_line(db, "NODES")}
    check({r: t for r, t in nodes.items() if t} == MERGED, f"pricing DB merged_into_row is {MERGED} (got {nodes})")
    priced_merged = [p for p in json_line(db, "PRICES") if p[0] in MERGED]
    check(priced_merged == [], f"pricing DB holds no rate on a merged row (got {priced_merged})")

    page.set_viewport_size({"width": 768, "height": 1024})
    page.wait_for_timeout(800)
    page.get_by_role("img", name=re.compile("Merged with row 7")).first.scroll_into_view_if_needed()
    save(page, out, "11-pricing-768")
    page.set_viewport_size({"width": 390, "height": 844})
    page.wait_for_timeout(800)
    save(page, out, "12-pricing-390")

    # ── Category column (#1780) ──
    page.set_viewport_size({"width": 1920, "height": 1080})
    open_boq(page, CATEGORY_BOQ_TITLE)
    page.get_by_role("button", name="Tendering").first.click()
    page.get_by_text("complete with vibration isolators").first.wait_for(timeout=60_000)
    page.wait_for_timeout(1500)
    save(page, out, "13-category")
    check(page.get_by_text(re.compile(r"still needs? a category")).count() == 0,
          "category: no banner says rows still need a category")

    grid = Grid(page, "Rate (Combined)")
    c_row_ix = grid.col("Excel")
    picker = page.locator("[data-radix-popper-content-wrapper]")

    def category_cell(row_no: int):
        tr = grid.row(row_no, c_row_ix)[0]
        check(tr is not None, f"category: row {row_no} is on screen")
        return tr.locator('td[data-colkey="category"]') if tr is not None else None

    def opens_picker(cell) -> bool:
        cell.click()
        page.wait_for_timeout(600)
        opened = picker.count() > 0
        if opened:
            page.keyboard.press("Escape")
            page.wait_for_timeout(300)
        return opened

    for row_no in CATEGORY_MERGED_ITEMS:
        cell = category_cell(row_no)
        if cell is None:
            continue
        cls = cell.get_attribute("class") or ""
        check("bg-amber" not in cls, f"category: merged row {row_no}'s Category cell is not amber")
        check("cursor-pointer" not in cls, f"category: merged row {row_no}'s Category cell shows no pointer")
        check(not opens_picker(cell), f"category: a click on merged row {row_no}'s Category cell opens no picker")
    cell = category_cell(7)
    if cell is not None:
        check(opens_picker(cell), "category: a click on top row 7's Category cell opens the picker")
    save(page, out, "14-category-after-clicks")

    db = db_read("boq_merged_rows_category_db.py", a.category_boq)
    (out / "db-category.txt").write_text(db)
    gate = int(next(ln for ln in db.splitlines() if ln.startswith("GATE "))[5:])
    summary = json_line(db, "SUMMARY")
    check(gate == 0, f"category DB gate counts 0 blank rows (got {gate})")
    check(summary == {"uncategorised_preambles": 0, "uncategorised_line_items": 0},
          f"category DB freeze summary counts 0 blank rows (got {summary})")
    merged_db = json_line(db, "MERGED")
    check({r[0]: r[1] for r in merged_db} == MERGED, f"category DB merged_into_row is {MERGED} (got {merged_db})")
    check({r[0]: r[2] for r in merged_db if r[0] in CATEGORY_MERGED_ITEMS} == CATEGORY_MERGED_ITEMS,
          f"category DB rows 8 and 10 are {CATEGORY_MERGED_ITEMS} (got {merged_db})")
    check(all(r[3] == "" for r in merged_db), f"category DB: no merged row holds a category (got {merged_db})")

    page.set_viewport_size({"width": 390, "height": 844})
    page.wait_for_timeout(800)
    page.locator('td[data-colkey="category"]').nth(3).scroll_into_view_if_needed()
    save(page, out, "15-category-390")

    print(f"evidence: {out}")

if misses:
    print(f"{len(misses)} miss(es)")
    sys.exit(1)
print("all seen")
