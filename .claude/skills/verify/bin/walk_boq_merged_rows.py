#!/usr/bin/env python3
"""Merged rows on the BoQ review screen (#1774) and in the pricing editor (#1775, #1780, #1781), as an Estimates Executive.

    devenv.sh script <task> .claude/skills/verify/bin/boq_merged_rows_seed.py          # once: prints BOQ and PROJECT
    devenv.sh script <task> .claude/skills/verify/bin/boq_merged_rows_pricing_seed.py  # once: prints BOQ (committed)
    devenv.sh script <task> .claude/skills/verify/bin/boq_merged_rows_category_seed.py # once: prints BOQ (categorised)
    devenv.sh script <task> .claude/skills/verify/bin/boq_merged_rows_own_qty_seed.py  # once: prints BOQ (own qty)
    python3 .claude/skills/verify/bin/walk_boq_merged_rows.py --task <task> --user <email> --password <pw> \
        --boq <review BOQ name> --pricing-boq <pricing BOQ name> --category-boq <category BOQ name> \
        --own-qty-boq <own qty BOQ name> --project "<project_name>"

Review screen: sidebar "Projects" -> search the project -> its BoQ tab -> "Edit BoQ" on "Merged rows walk" -> Review.
Each merged row of the fixture (8 -> 7, 10 -> 9, 11 -> 9, 16 -> 15) must show "Merged into row N" and a blank
quantity, and its top row its real quantity. The env DB's BoQ Review Rows must hold the same merged_into_row.
Each merged row is a Note under its top row with no expand caret, every other row keeps its caret (#1788), and the
Change row type confirm on rows 9 and 7 names their merged rows (none on row 6); each confirm is cancelled.

Pricing editor: the same project's BoQ tab -> "Edit BoQ" on "Merged rows pricing walk" -> "Tendering". Each merged
row must show the lock (with the hover text "Merged with row N in the client's file. Price it on row N."), the grey
tint, the "Merged into row N" pill, blank Qty, Rate and Amount and no rate box; every other row shows none of these.
With "Price any row" on, a merged row still has no rate box while the Preamble gets one. A paste of a top row's rate
onto a merged row's rate is refused ("skipped 1 on merged rows"): the cell stays blank and the DB holds no price on
any merged row.

The other per-row inputs (#1781): a merged row has no BCS Cost box (its hover text "Merged with row N in the client's
file. Make changes on row N."), no remark editor, no colour picker and no document-vs-formula chooser, while the
Preamble and every item row keep a cost box. Row 7 takes a cost and a remark through the screen; pasting each onto
row 8, and filling row 7's cost down onto row 8, writes nothing ("skipped 1 on merged rows").

Dormant values (#1773 review): the seed stores a remark, a yellow Amount colour, a BCS cost and a category on merged
row 8 as plain records. Row 8 shows none of them (blank remark, cost and category cells, no colour border), while
row 7's yellow border shows; the review list has no entry for row 8 and Looks OK on row 7's. The DB still holds
exactly the seeded records on merged rows (nothing deleted, nothing added). The downloads' result-note lines are not
walked: a priced download fetches the client's workbook from S3, and an env's seeded BoQ has only the local fixture
(see the feature file's Gotchas).

Category column (#1780): "Edit BoQ" on "Merged rows category walk" -> "Tendering". Its merged rows 8 and 10 are a Line
Item and a Preamble with no category; every other item row has one. No banner says rows still need a category; the
Category cell of rows 8 and 10 is not amber, and a click on it opens no category picker, while a click on row 7's
opens one. The DB's category gate and freeze summary count 0 blank rows, and no merged row holds a category.

A merged row's own Qty (owner decision Q2): "Edit BoQ" on "Merged rows own qty walk" -> Review, then -> "Tendering".
Rate and Amount are merged down rows 6-8, each row with its own Qty. Merged rows 7 and 8 show their own Qty (3 and 2)
on the review screen and in the pricing editor, read-only (no box), with Rate and Amount blank; top row 6 shows 4.
On the review screen rows 7 and 8 raise no flag (their Check cells are empty, no "rows to check" box; owner, 2026-11-28).

The read-only sheet viewer (#1773 review Q9): a click on the "Merged rows pricing walk" row of the project's BoQ tab
opens it when the project is Won; merged row 8 shows none of its dormant remark, colour, cost or category there. On a
project not yet Won the click opens the hub instead, and the step is reported as not walked.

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
OWN_QTY_BOQ_TITLE = "Merged rows own qty walk"
# The own-qty seed's merged rows -> (top row, their own Qty), and the top row's Qty.
OWN_QTY = {7: (6, "3"), 8: (6, "2")}
OWN_QTY_TOP = (6, "4")
CATEGORY_BOQ_TITLE = "Merged rows category walk"
# The category seed retypes these merged rows to item types (the parser makes every merged row of the fixture a note).
CATEGORY_MERGED_ITEMS = {8: "Line Item", 10: "Preamble"}
# The paste / fill summary for one cell skipped on a merged row (#1781), and the seed's pre-#1781 note on row 8.
MERGED_SKIP_MSG = "Wrote 0 cells; skipped 1 on merged rows."
OLD_NOTE = "Old note from before the merge rule"
# The pricing seed's other dormant records on merged row 8 (#1773 review), and the colour class it must not show.
DORMANT_BCS, DORMANT_COLOR = [[8, 777.0]], [[8, "F", "yellow"]]
YELLOW = "border-l-yellow-400"
DEVENV = Path(__file__).resolve().parents[4] / "scripts" / "devenv" / "devenv.sh"

ap = argparse.ArgumentParser()
ap.add_argument("--task", required=True)
ap.add_argument("--user", required=True)
ap.add_argument("--password", required=True)
ap.add_argument("--boq", required=True)
ap.add_argument("--pricing-boq", required=True)
ap.add_argument("--category-boq", required=True)
ap.add_argument("--own-qty-boq", required=True)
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

    # #1788: a merged row is a Note under its top row, with no expand caret (the cell stays, empty);
    # every other row keeps its caret, and a top row's caret still opens its detail panel.
    cls_ix, parent_ix = grid.col("Row Type"), grid.col("Parent")
    for row_no in range(5, 18):
        tr, cells = grid.row(row_no, row_ix)
        if not cells:
            check(False, f"review: row {row_no} is on screen")
            continue
        carets = cells[0].get_by_role("button", name=re.compile("row detail")).count()
        if row_no in MERGED:
            top = MERGED[row_no]
            check(carets == 0, f"review: merged row {row_no} has no expand caret (got {carets})")
            check(cells[cls_ix].inner_text().strip().startswith("Note"),
                  f"review: merged row {row_no} is a Note (got {cells[cls_ix].inner_text().strip()!r})")
            check(cells[parent_ix].inner_text().strip() == f"↑ {top}",
                  f"review: merged row {row_no}'s parent is row {top} (got {cells[parent_ix].inner_text().strip()!r})")
        else:
            check(carets == 1, f"review: row {row_no} keeps its expand caret (got {carets})")
    grid.row(7, row_ix)[1][0].get_by_role("button", name="Show row detail").click()
    page.get_by_role("button", name="Hide row detail").first.wait_for(timeout=10_000)
    save(page, out, "04b-review-top-row-detail")
    page.get_by_role("button", name="Hide row detail").first.click()

    # #1788 (owner, 2026-11-27): the "Change row type" confirm on a top row names the merged rows
    # that stay under it; a row with no merged children shows no such line. Cancel writes nothing.
    def change_type_confirm(excel_row: int, shot: str | None = None) -> str | None:
        grid.row(excel_row, row_ix)[1][0].get_by_role("button", name="Show row detail").click()
        page.get_by_role("button", name="Change ▾").first.click()
        page.get_by_role("menuitem", name="Note", exact=True).click()
        dialog = page.get_by_role("alertdialog")
        dialog.wait_for(timeout=10_000)
        line = dialog.get_by_test_id("merged-children-stay")
        text = line.inner_text().strip() if line.count() else None
        if shot:
            save(page, out, f"{shot}-desktop")
            page.set_viewport_size({"width": 390, "height": 844})
            save(page, out, f"{shot}-390")
            page.set_viewport_size({"width": 1920, "height": 1080})
        dialog.get_by_role("button", name="Cancel").click()
        dialog.wait_for(state="hidden", timeout=10_000)
        page.get_by_role("button", name="Hide row detail").first.click()
        return text

    want = {9: "Rows 10 and 11 are merged into this row and stay under it.",
            7: "Row 8 is merged into this row and stays under it.", 6: None}
    for row_no, line in want.items():
        got = change_type_confirm(row_no, "04c-change-type-row-9" if row_no == 9 else None)
        check(got == line, f"review: row {row_no}'s Change row type confirm line is {line!r} (got {got!r})")

    page.get_by_text("Merged into row 9").first.hover()
    save(page, out, "05-review-hover")
    page.set_viewport_size({"width": 390, "height": 844})
    page.wait_for_timeout(800)
    save(page, out, "06-review-390")

    db = db_read("boq_merged_rows_db.py", a.boq)
    (out / "db.txt").write_text(db)
    stored = {r[0]: r[1] for r in json_line(db, "ROWS")}
    check({r: t for r, t in stored.items() if t} == MERGED, f"review DB merged_into_row is {MERGED} (got {stored})")
    structure = {r[0]: (r[1], r[2]) for r in json_line(db, "STRUCTURE")}
    for row_no, top in MERGED.items():
        check(structure.get(row_no) == ("note", top),
              f"review DB: row {row_no} is a note under row {top} (got {structure.get(row_no)})")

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
        check(page.get_by_text(MERGED_SKIP_MSG).count() > 0,
              f"pricing: the paste onto row 8 says {MERGED_SKIP_MSG!r}")
        target = rate_cell(8)
        got = target.inner_text().strip() if target else None
        check(got == "", f"pricing: after the paste, row 8's rate is still blank (got {got!r})")

    # ── The other per-row inputs on a merged row (#1781) ──
    bcs_ix, remark_ix, amount_ix = grid.col("BCS Cost"), grid.col("Remarks"), figure_cols["Amount"]
    # The note carries the run's evidence folder name, so a rerun changes it (an unchanged note leaves Save disabled).
    COST, NOTE = "500", f"Walk note on the top row {out.name}"

    def input_lock_text(top: int) -> str:
        return f"Merged with row {top} in the client's file. Make changes on row {top}."

    def cells_of(row_no: int):
        return grid.row(row_no, p_row_ix)[1]

    def gesture_said(text: str) -> bool:
        """Did the gesture just made put `text` in the clipboard message? Call clear_msg() before the gesture."""
        try:
            page.get_by_text(text).first.wait_for(timeout=5_000)
            return True
        except Exception:
            return False

    def clear_msg() -> None:
        """Close the clipboard message, so the next check reads only the next gesture's message."""
        bar = page.get_by_text(re.compile(r"^(Wrote|Cut) \d+ cell"))
        if bar.count():
            bar.first.locator("xpath=..").get_by_role("button").first.click()
            bar.first.wait_for(state="hidden", timeout=5_000)

    for row_no in range(5, 18):
        cells = cells_of(row_no)
        if not cells:
            continue  # recorded as a miss above
        top = MERGED.get(row_no)
        cost_boxes = cells[bcs_ix].get_by_role("textbox").count()
        remark_buttons = cells[remark_ix].get_by_role("button").count()
        if top:
            check(cost_boxes == 0, f"bcs: merged row {row_no} has no BCS Cost box")
            check(cells[bcs_ix].get_attribute("title") == input_lock_text(top),
                  f"bcs: merged row {row_no} cost cell's hover text is {input_lock_text(top)!r}")
            check(remark_buttons == 0, f"remark: merged row {row_no} has no remark editor")
            check(cells[amount_ix].get_by_role("button").count() == 0,
                  f"document-vs-formula: merged row {row_no} has no chooser in its Amount cell")
        elif row_no == 5 or row_no in item_rows:
            check(cost_boxes == 1, f"bcs: row {row_no} (not merged) keeps its BCS Cost box")
            check(remark_buttons == 1, f"remark: row {row_no} (not merged) keeps its remark editor")
    # Dormant values (#1773 review): row 8's seeded remark, cost, colour and category do not show.
    row7, row8 = cells_of(7), cells_of(8)
    cat_ix = grid.col("Category")
    if row8:
        check(row8[remark_ix].inner_text().strip() == "", "dormant: merged row 8 shows no remark")
        check(row8[bcs_ix].inner_text().strip() == "", "dormant: merged row 8's BCS Cost cell is blank")
        check(YELLOW not in (row8[amount_ix].get_attribute("class") or ""),
              "dormant: merged row 8's Amount cell shows no colour")
        check(row8[cat_ix].inner_text().strip() == "", "dormant: merged row 8 shows no category")
    if row7:
        check(YELLOW in (row7[amount_ix].get_attribute("class") or ""), "dormant: top row 7's yellow colour shows")
        check(row7[cat_ix].inner_text().strip() != "", "dormant: top row 7 shows its category")
    save(page, out, "12b-dormant-hidden")
    # The chooser's positive control: row 14 (Rate and Amount merged ACROSS, so not a merged row) has a document
    # figure that differs from the formula's, so its Amount cell carries the chooser.
    row14 = cells_of(14)
    check(bool(row14) and row14[amount_ix].get_by_role("button").count() >= 1,
          "document-vs-formula: row 14 (not merged) shows the chooser in its Amount cell")

    # Colour: hovering a top row's Amount cell shows the picker; a merged row's never does.
    for row_no, want in ((7, 1), (8, 0), (10, 0)):
        cell = cells_of(row_no)[amount_ix]
        cell.hover()
        page.wait_for_timeout(300)
        got = cell.get_by_title("Highlight color").count()
        check(got == want, f"colour: row {row_no} shows {want} colour picker(s) on hover (got {got})")
        if row_no in (7, 8):
            save(page, out, f"13-colour-hover-row-{row_no}")

    # Row 7 takes a cost and a remark through the screen.
    cost_box = cells_of(7)[bcs_ix].get_by_role("textbox")
    cost_box.fill(COST)
    cost_box.press("Enter")
    page.wait_for_timeout(2500)
    cells_of(7)[remark_ix].get_by_role("button").click()
    page.get_by_placeholder("Add a note for this row (optional)").fill(NOTE)
    page.get_by_role("button", name="Save", exact=True).click()
    page.get_by_text(NOTE).first.wait_for(timeout=15_000)
    page.wait_for_timeout(1000)
    save(page, out, "14-top-row-cost-and-remark")

    # Paste row 7's cost onto row 8's cost cell: refused.
    clear_msg()
    cells_of(7)[bcs_ix].get_by_role("textbox").click()
    page.keyboard.press("Control+c")
    cells_of(8)[bcs_ix].click()
    page.keyboard.press("Control+v")
    page.wait_for_timeout(2000)
    check(gesture_said(MERGED_SKIP_MSG), f"bcs: pasting row 7's cost onto row 8 says {MERGED_SKIP_MSG!r}")
    save(page, out, "15-cost-paste-refused")

    # Cut on row 8's cost cell: the menu offers no Cut there (it does on row 7), and Ctrl+X clears nothing.
    clear_msg()
    menu_cut = page.get_by_role("menuitem", name=re.compile(r"^Cut"))
    for row_no, enabled in ((7, True), (8, False)):
        cells_of(row_no)[bcs_ix].click(button="right", position={"x": 3, "y": 3})
        menu_cut.wait_for(timeout=5_000)
        got = menu_cut.get_attribute("aria-disabled") != "true"
        check(got == enabled, f"bcs: the menu's Cut is {'enabled' if enabled else 'disabled'} on row {row_no}'s cost cell")
        if row_no == 8:
            save(page, out, "15b-menu-on-merged-cost")
        page.keyboard.press("Escape")
        menu_cut.wait_for(state="hidden", timeout=5_000)
    cells_of(8)[bcs_ix].click(position={"x": 3, "y": 3})
    page.keyboard.press("Control+x")
    check(gesture_said("Cut 0 cells; skipped 1 (not writable)."),
          "bcs: Ctrl+X on row 8's cost cell says 'Cut 0 cells; skipped 1 (not writable).'")

    # Fill row 7's cost down over rows 7-8 (row 7's box, Escape, Shift+ArrowDown, Ctrl+D): row 8 is skipped.
    clear_msg()
    cells_of(7)[bcs_ix].get_by_role("textbox").click()
    page.keyboard.press("Escape")
    page.keyboard.press("Shift+ArrowDown")
    page.keyboard.press("Control+d")
    page.wait_for_timeout(2000)
    check(gesture_said(MERGED_SKIP_MSG), f"bcs: filling row 7's cost down onto row 8 says {MERGED_SKIP_MSG!r}")
    save(page, out, "16-cost-fill-refused")

    # Paste row 7's remark onto row 8's remark cell: refused. The menu offers no Cut on row 8's remark either.
    clear_msg()
    cells_of(8)[remark_ix].click(button="right", position={"x": 3, "y": 3})
    menu_cut.wait_for(timeout=5_000)
    check(menu_cut.get_attribute("aria-disabled") == "true", "remark: the menu's Cut is disabled on row 8's remark")
    page.keyboard.press("Escape")
    menu_cut.wait_for(state="hidden", timeout=5_000)
    cells_of(7)[remark_ix].click(position={"x": 3, "y": 3})
    page.keyboard.press("Escape")
    page.keyboard.press("Control+c")
    cells_of(8)[remark_ix].click(position={"x": 3, "y": 3})
    page.keyboard.press("Escape")
    page.keyboard.press("Control+v")
    page.wait_for_timeout(2000)
    check(gesture_said(MERGED_SKIP_MSG), f"remark: pasting row 7's remark onto row 8 says {MERGED_SKIP_MSG!r}")
    save(page, out, "17-remark-paste-refused")

    # The review list: no entry for merged row 8 (its remark is dormant, and it gets no flag); row 7's keeps Looks OK.
    page.get_by_role("button", name=re.compile(r"^Review \(\d+\)")).first.click()
    entry7 = page.get_by_role("listitem").filter(has_text="Row 7").filter(has_text=NOTE).first
    entry7.wait_for(timeout=10_000)
    check(page.get_by_role("listitem").filter(has_text=re.compile(r"^Row 8(?!\d)")).count() == 0,
          "review list: merged row 8 has no entry")
    check(entry7.get_by_role("button", name=re.compile("Looks OK")).count() == 1,
          "review list: row 7's entry keeps Looks OK")
    save(page, out, "18-review-list")

    db = db_read("boq_merged_rows_pricing_db.py", a.pricing_boq)
    (out / "db-pricing.txt").write_text(db)
    on_merged = {label: [r for r in json_line(db, label) if r[0] in MERGED]
                 for label in ("BCS", "COLORS", "DISMISSALS", "CHOICES")}
    want = {"BCS": DORMANT_BCS, "COLORS": DORMANT_COLOR, "DISMISSALS": [], "CHOICES": []}
    check(on_merged == want,
          f"DB holds only the seeded dormant cost and colour on a merged row, kept (got {on_merged})")
    remarks = {r[0]: r[1] for r in json_line(db, "REMARKS")}
    check(remarks.get(8) == OLD_NOTE and not any(r in remarks for r in (10, 11, 16)),
          f"DB: merged row 8 keeps its seeded remark (dormant, kept) and no other merged row has one (got {remarks})")
    check(remarks.get(7) == NOTE, f"DB: top row 7's remark is {NOTE!r} (got {remarks.get(7)!r})")
    bcs7 = [r[1] for r in json_line(db, "BCS") if r[0] == 7]
    check(bcs7 == [float(COST)], f"DB: top row 7's BCS cost is {COST} (got {bcs7})")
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
    page.get_by_role("img", name=re.compile("Merged with row 7")).first.scroll_into_view_if_needed()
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
    gate = json_line(db, "GATE")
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
    cell = category_cell(8)
    if cell is not None:
        cell.scroll_into_view_if_needed()
    save(page, out, "15-category-390")

    # ── A merged row's own Qty, read-only (owner decision Q2) ──
    page.set_viewport_size({"width": 1920, "height": 1080})
    sidebar(page, "Projects")
    page.get_by_role("textbox", name="Search by Project Name...").fill(a.project)
    page.get_by_role("link", name=a.project, exact=True).first.click()
    page.get_by_role("button", name=re.compile(r"^BoQ")).first.click()
    own_row = page.get_by_role("row").filter(has_text=OWN_QTY_BOQ_TITLE)
    own_row.first.wait_for(timeout=30_000)
    own_row.first.get_by_role("button", name="Edit BoQ").click()
    page.get_by_text("LIGHTING").first.wait_for(timeout=30_000)
    review_btn = page.get_by_role("button", name=re.compile(r"^Review", re.I))
    if review_btn.count():
        review_btn.first.click()
        page.get_by_text("Merged into row 6").first.wait_for(timeout=30_000)
        page.wait_for_timeout(800)
        save(page, out, "19-own-qty-review-desktop")
        grid = Grid(page, "Total Quantity")
        r_ix, q_ix = grid.col("Excel Row"), grid.col("Total Quantity")
        for row_no, (top, qty) in OWN_QTY.items():
            cells = grid.row(row_no, r_ix)[1]
            got = cells[q_ix].inner_text().strip() if cells else None
            check(got == qty, f"own qty (review): merged row {row_no} shows its own Qty {qty} (got {got!r})")
            check(bool(cells) and cells[q_ix].get_by_role("textbox").count() == 0,
                  f"own qty (review): merged row {row_no}'s Qty is read-only")
            # Owner, 2026-11-28: a merged row gets no review flag, though it holds its own unit and qty.
            got = cells[grid.col("Check")].inner_text().strip() if cells else None
            check(got == "", f"own qty (review): merged row {row_no} has no flag in its Check cell (got {got!r})")
        check(page.get_by_text(re.compile(r"\d+ rows? to check")).count() == 0,
              "own qty (review): no 'rows to check' box (the merged rows raise no flag)")
        page.set_viewport_size({"width": 390, "height": 844})
        page.wait_for_timeout(800)
        save(page, out, "19-own-qty-review-390")
        page.set_viewport_size({"width": 1920, "height": 1080})
        page.go_back()
        page.get_by_text("LIGHTING").first.wait_for(timeout=30_000)
    else:
        check(False, "own qty (review): the hub offers Review on the committed own-qty BoQ")
    page.get_by_role("button", name="Tendering").first.click()
    page.get_by_text("Recessed LED panel 300x1200").first.wait_for(timeout=60_000)
    page.wait_for_timeout(1500)
    save(page, out, "20-own-qty-pricing-desktop")
    grid = Grid(page, "Rate (Combined)")
    o_ix = grid.col("Excel")
    q_ix, r_ix, a_ix = grid.col("Total Qua"), grid.col("Rate (Combined)"), grid.col("Amou")
    for row_no, (top, qty) in [*OWN_QTY.items(), (OWN_QTY_TOP[0], (None, OWN_QTY_TOP[1]))]:
        cells = grid.row(row_no, o_ix)[1]
        check(bool(cells), f"own qty (pricing): row {row_no} is on screen")
        if not cells:
            continue
        got = cells[q_ix].inner_text().strip()
        check(got == qty, f"own qty (pricing): row {row_no} shows Qty {qty} (got {got!r})")
        check(cells[q_ix].get_by_role("textbox").count() == 0, f"own qty (pricing): row {row_no}'s Qty is read-only")
        if top:
            for name, ix in (("Rate", r_ix), ("Amount", a_ix)):
                got = cells[ix].inner_text().strip()
                check(got == "", f"own qty (pricing): merged row {row_no} {name} is blank (got {got!r})")
            check(cells[r_ix].get_by_role("textbox").count() == 0, f"own qty (pricing): merged row {row_no} has no rate box")
    page.set_viewport_size({"width": 390, "height": 844})
    page.wait_for_timeout(800)
    page.get_by_role("img", name=re.compile("Merged with row 6")).first.scroll_into_view_if_needed()
    save(page, out, "20-own-qty-pricing-390")
    page.set_viewport_size({"width": 1920, "height": 1080})
    own_db = db_read("boq_merged_rows_own_qty_seed.py", a.own_qty_boq)
    (out / "db-own-qty.txt").write_text(own_db)
    nodes = {r[0]: (r[1], r[2]) for r in json_line(own_db, "NODES")}
    check(nodes.get(7) == (6, 3.0) and nodes.get(8) == (6, 2.0),
          f"own qty DB: rows 7 and 8 are merged into 6 and keep their own Qty 3 and 2 (got {nodes})")

    # ── The read-only sheet viewer hides a merged row's dormant values (#1773 review Q9) ──
    sidebar(page, "Projects")
    page.get_by_role("textbox", name="Search by Project Name...").fill(a.project)
    page.get_by_role("link", name=a.project, exact=True).first.click()
    page.get_by_role("button", name=re.compile(r"^BoQ")).first.click()
    view_row = page.get_by_role("row").filter(has_text=PRICING_BOQ_TITLE)
    view_row.first.wait_for(timeout=30_000)
    view_row.first.get_by_role("cell").first.click()
    page.wait_for_timeout(3000)
    if "/view/" in page.url:
        page.get_by_text("complete with vibration isolators").first.wait_for(timeout=60_000)
        page.wait_for_timeout(1500)
        save(page, out, "21-viewer-dormant-hidden")
        grid = Grid(page, "Rate (Combined)")
        v_ix = grid.col("Excel")
        row7, row8 = grid.row(7, v_ix)[1], grid.row(8, v_ix)[1]
        amount_ix = grid.col("Amou")
        if row8:
            for label in ("Remarks", "BCS Cost", "Category"):
                if any(label in h for h in grid.headers):
                    got = row8[grid.col(label)].inner_text().strip()
                    check(got == "", f"viewer: merged row 8 shows no {label} (got {got!r})")
            check(YELLOW not in (row8[amount_ix].get_attribute("class") or ""),
                  "viewer: merged row 8's Amount cell shows no colour")
        else:
            check(False, "viewer: row 8 is on screen")
        if row7:
            check(YELLOW in (row7[amount_ix].get_attribute("class") or ""), "viewer: top row 7's yellow colour shows")
    else:
        print(f"NOT WALKED viewer: the row click opened {page.url} (the hub), so the project is not Won")
        save(page, out, "21-viewer-not-reached")

    print(f"evidence: {out}")

if misses:
    print(f"{len(misses)} miss(es)")
    sys.exit(1)
print("all seen")
