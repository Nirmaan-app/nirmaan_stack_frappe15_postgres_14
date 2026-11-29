#!/usr/bin/env python3
"""Spec #1773 (merged rows): the user stories the feature walks above it do not reach, as an Estimates Executive.

    devenv.sh script <task> .claude/skills/verify/bin/boq_merged_rows_seed.py       # "Merged rows walk" (parsed)
    devenv.sh script <task> .claude/skills/verify/bin/boq_merged_rows_spec_seed.py  # BOQ and REVISION_BOQ
    python3 .claude/skills/verify/bin/walk_boq_merged_rows_spec.py --task <task> --user <email> --password <pw> \
        --review-boq <Merged rows walk> --spec-boq <BOQ> --revision-boq <REVISION_BOQ> \
        --project "<project_name>"

Each check is tagged with the spec's user story it proves (`S1` .. `S34`). Expected values are read off the fixture
workbook (services/boq_parser/tests/fixtures/merged_items.py), never from a run of the code.

Review screen ("Merged rows walk" -> Review): S1 the merged rows show no qty, and the parse stored no qty, rate or
amount on them; S2 the top rows keep their unit and qty; S3 each merged row keeps its own description; S6 the
Description-only merge (rows 12-13), the merge across Rate and Amount (row 14) and the title merges (rows 1-3) mark
nothing and keep the values the reader gave them before #1774; S7 the per-area qty column's merge marks row 16.

Pricing editor ("Merged rows spec walk" -> Tendering; merged rows 8 and 10 retyped to a Line Item and a Preamble, row
17 the one unpriced top row): S5 rows 8 and 10 stay locked whatever their type; S9 cut, the menu and fill-down onto a
merged row's rate are skipped; S14 no category banner, and the gate counts no blank row; S15 the priced count, the
unpriced filter, the Needs rate flag and the Summary's grand total leave the merged rows out (row 17 is in each);
S16 a merged row has no tick box to send it to Suggest rates, the whole-sheet run counts 8 rows, and the DB's
suggestion and matching populations hold no merged row; S13 each per-row save called as this user on merged row 8
is refused with a message naming row 7, and nothing is stored; S18 Freeze Classification stamps no category on a
merged row (row 8 holds a dormant one) and banks no snapshot row for one, then Unfreeze restores editing.

Revision ("Merged rows spec walk revision" -> Tendering): S34 the revision, uploaded from its own workbook (C:F
unmerged on rows 7-8, merged down rows 12-13), marks rows 10, 11, 13 and 16 by its own parse, not its original's 8,
10, 11 and 16, and the pricing editor locks exactly those. S15's Summary check discriminates: merged row 8 keeps a
qty of 1 and an amount of 100,000 (a typed-over copy the merged-rows job keeps), which a Summary that counted it
would add.

DB reads (`boq_merged_rows_spec_db.py`) are saved beside the screenshots. Exits 1 on any miss.
"""

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

from drive import save, session, sidebar

MERGED = {8: 7, 10: 9, 11: 9, 16: 15}
# The spec seed's revision workbook: C:F unmerged on rows 7-8 and merged down rows 12-13.
REVISION_MERGED = {10: 9, 11: 9, 13: 12, 16: 15}
# The fixture's rows: Excel row -> (unit, qty, rate, amount). Row 14's amount is the one value not in the workbook:
# F14 is empty under the merge across E14:F14, and the reader copies E14's 2000 into it, as it did before #1774. S6
# ("change nothing ... behave as today") expects exactly that reading.
WORKBOOK = {6: ("sqm", 120, 850, 102000), 7: ("nos", 1, 100000, 100000), 9: ("nos", 3, 25000, 75000),
            12: ("nos", 10, 1500, 15000), 13: ("nos", 4, 1200, 4800), 14: ("nos", 8, 2000, 2000),
            15: ("nos", 6, 900, 5400), 17: ("nos", 5, 400, 2000)}
OWN_TEXT = {8: "complete with vibration isolators and canvas connection", 10: "with three-way valve",
            11: "and condensate drain tray", 16: "motorised, with actuator"}
RETYPED = {8: "Line Item", 10: "Preamble"}
UNPRICED = 17
# The rate tools' rows: every Line Item but the merged ones (6, 7, 9, 12-15, 17).
RATE_TOOL_ROWS = [6, 7, 9, 12, 13, 14, 15, 17]
# The Summary's grand total: the item rows' amounts from the workbook, row 17 zeroed by the seed.
GRAND_TOTAL = sum(v[3] for r, v in WORKBOOK.items() if r != UNPRICED)
MERGED_SKIP_MSG = "Wrote 0 cells; skipped 1 on merged rows."
DEVENV = Path(__file__).resolve().parents[4] / "scripts" / "devenv" / "devenv.sh"
SHEET = "HVAC BOQ"

ap = argparse.ArgumentParser()
for flag in ("--task", "--user", "--password", "--review-boq", "--spec-boq", "--revision-boq", "--project"):
    ap.add_argument(flag, required=True)
a = ap.parse_args()

misses: list[str] = []


def check(ok: bool, what: str) -> None:
    print(("seen   " if ok else "FAILED ") + what)
    if not ok:
        misses.append(what)


def db_read(boq: str, out: Path, name: str) -> dict:
    text = subprocess.run([str(DEVENV), "script", a.task, str(Path(__file__).with_name("boq_merged_rows_spec_db.py")),
                           boq], capture_output=True, text=True, check=True).stdout
    (out / name).write_text(text)
    return {ln.split(" ", 1)[0]: json.loads(ln.split(" ", 1)[1]) for ln in text.splitlines()
            if re.match(r"^[A-Z]+ [\[{0-9]", ln)}


def open_hub(page, title: str) -> None:
    sidebar(page, "Projects")
    page.get_by_role("textbox", name="Search by Project Name...").fill(a.project)
    page.get_by_role("link", name=a.project, exact=True).first.click()
    page.get_by_role("button", name=re.compile(r"^BoQ")).first.click()
    # The title must end the name: "Merged rows spec walk" is also the start of "Merged rows spec walk revision".
    row = page.get_by_role("row").filter(has_text=re.compile(re.escape(title) + r"(?! revision)"))
    row.first.wait_for(timeout=30_000)
    row.first.get_by_role("button", name="Edit BoQ").click()
    page.get_by_text(SHEET).first.wait_for(timeout=30_000)


def open_pricing(page, title: str) -> None:
    open_hub(page, title)
    page.get_by_role("button", name="Tendering").first.click()
    page.get_by_text("Air handling unit 5000 CFM").first.wait_for(timeout=60_000)
    page.wait_for_timeout(1500)


class Grid:
    """The table on screen, its columns found by header text, its rows by Excel row number."""

    def __init__(self, page, header_text: str):
        self.page = page
        header = page.get_by_role("row").filter(has_text=header_text).first
        self.headers = [c.inner_text().strip() for c in header.get_by_role("columnheader").all()]
        self.row_ix = self.col("Excel")

    def col(self, label: str) -> int:
        return next(i for i, h in enumerate(self.headers) if label in h)

    def row(self, excel_row: int):
        for row in self.page.get_by_role("row").all():
            cells = row.get_by_role("cell").all()
            number = re.search(r"\d+", cells[self.row_ix].inner_text()) if len(cells) == len(self.headers) else None
            if number and number.group() == str(excel_row):
                return row, cells
        return None, []

    def rows_on_screen(self) -> set[int]:
        seen = set()
        for row in self.page.get_by_role("row").all():
            cells = row.get_by_role("cell").all()
            if len(cells) == len(self.headers):
                number = re.search(r"\d+", cells[self.row_ix].inner_text())
                if number:
                    seen.add(int(number.group()))
        return seen


def num(text: str) -> float | None:
    text = text.replace(",", "").strip()
    return float(text) if re.fullmatch(r"-?\d+(\.\d+)?", text) else None


def said(page, text: str) -> bool:
    try:
        page.get_by_text(text).first.wait_for(timeout=5_000)
        return True
    except Exception:
        return False


def clear_msg(page) -> None:
    bar = page.get_by_text(re.compile(r"^(Wrote|Cut) \d+ cell"))
    if bar.count():
        bar.first.locator("xpath=..").get_by_role("button").first.click()
        bar.first.wait_for(state="hidden", timeout=5_000)


def call(page, method: str, args: dict) -> dict:
    """POST a whitelisted method as the logged-in user, with the page's CSRF token. Returns {status, message}."""
    return page.evaluate(
        """async ([method, args]) => {
            const body = new URLSearchParams();
            for (const [k, v] of Object.entries(args)) body.append(k, String(v));
            const r = await fetch(`/api/method/${method}`, {method: "POST", body, credentials: "include",
                headers: {"X-Frappe-CSRF-Token": window.csrf_token || (window.frappe && window.frappe.csrf_token) || "",
                          "Accept": "application/json"}});
            const j = await r.json().catch(() => ({}));
            let msg = j.exception || "";
            if (j._server_messages) {
                try { msg += " " + JSON.parse(j._server_messages).map(m => JSON.parse(m).message).join(" "); }
                catch (e) { msg += " " + j._server_messages; }
            }
            return {status: r.status, message: msg};
        }""",
        [method, args],
    )


with session(a.task, a.user, a.password) as (page, out):
    # ── Review screen: S1, S2, S3, S6, S7 ──
    open_hub(page, "Merged rows walk")
    page.get_by_role("button", name=re.compile(r"^Review", re.I)).first.click()
    page.get_by_text("Merged into row 7").first.wait_for(timeout=30_000)
    page.wait_for_timeout(800)
    save(page, out, "01-review")
    grid = Grid(page, "Total Quantity")
    desc_ix, unit_ix = grid.col("Description"), grid.col("Unit")
    qty_ix, area_ix = grid.col("Total Quantity"), grid.col("Quantity · Block A")
    for row_no, top in MERGED.items():
        cells = grid.row(row_no)[1]
        text = cells[desc_ix].inner_text() if cells else ""
        check(OWN_TEXT[row_no] in text, f"S3 review: merged row {row_no} keeps its own description {OWN_TEXT[row_no]!r}")
        got = [cells[qty_ix].inner_text().strip(), cells[area_ix].inner_text().strip()] if cells else None
        check(got == ["", ""], f"S1/S7 review: merged row {row_no} shows no qty, total or Block A (got {got})")
    for row_no, (unit, qty, _rate, _amount) in WORKBOOK.items():
        cells = grid.row(row_no)[1]
        got = [cells[unit_ix].inner_text().strip(), num(cells[qty_ix].inner_text())] if cells else None
        tag = "S2" if row_no in MERGED.values() else "S6" if row_no in (12, 13, 14) else "S2/S6"
        check(got == [unit, qty], f"{tag} review: row {row_no} keeps its unit and qty {[unit, qty]} (got {got})")
        check(bool(cells) and not any("Merged into row" in c.inner_text() for c in cells),
              f"{tag} review: row {row_no} carries no merged pill")
    check(not grid.rows_on_screen() & {1, 2, 3}, "S6 review: the title rows 1-3 are not data rows")
    db = db_read(a.review_boq, out, "db-review.txt")
    review = {r[0]: r for r in db["REVIEW"]}
    for row_no, top in MERGED.items():
        r = review.get(row_no)
        check(bool(r) and r[1] == top and r[4:8] == [0.0, 0.0, 0.0, None],
              f"S1/S7 review DB: row {row_no} is merged into {top} with no qty, rate, amount or Block A qty (got {r})")
        check(bool(r) and r[2] == OWN_TEXT[row_no], f"S3 review DB: row {row_no} keeps its own description")
    for row_no, (unit, qty, rate, amount) in WORKBOOK.items():
        r = review.get(row_no)
        want = [0, unit, qty, rate, amount, qty]
        got = [r[1], r[3], r[4], r[5], r[6], r[7]] if r else None
        check(got == want, f"S2/S6 review DB: row {row_no} is unmarked with {want[1:]} (got {got})")
    check(not set(review) & {1, 2, 3, 4}, "S6 review DB: no review row for the title or header rows")
    marked = {r[0]: r[1] for r in db["REVIEW"] if r[1]}
    check(marked == MERGED, f"S6 review DB: only the C:F and per-area merges mark rows; the title, Description-only "
                            f"and across merges mark none (got {marked})")

    # ── Pricing editor on the spec BoQ ──
    page.set_viewport_size({"width": 1920, "height": 1080})
    open_pricing(page, "Merged rows spec walk")
    save(page, out, "02-pricing")
    grid = Grid(page, "Rate (Combined)")
    rate_ix, amount_ix = grid.col("Rate (Combined)"), grid.col("Amou")

    # S5 / S10: rows 8 and 10 (a Line Item and a Preamble) keep the lock and no rate box, Price any row or not.
    page.get_by_role("button", name="Price any row").click()
    page.get_by_role("button", name="Pricing any row").wait_for(timeout=10_000)
    page.wait_for_timeout(600)
    for row_no, typ in RETYPED.items():
        tr, cells = grid.row(row_no)
        check(tr is not None and tr.get_by_role("img", name=re.compile("^Merged with row")).count() == 1,
              f"S5 pricing: merged row {row_no} typed {typ} shows the lock")
        check(bool(cells) and cells[rate_ix].get_by_role("textbox").count() == 0,
              f"S5/S10 pricing: merged row {row_no} typed {typ} has no rate box with Price any row on")
    save(page, out, "03-retyped-locked-price-any-row")
    page.get_by_role("button", name="Pricing any row").click()
    page.get_by_role("button", name="Price any row").wait_for(timeout=10_000)

    # S15: the priced count leaves out merged Line Item 8 and counts unpriced row 17.
    check(page.get_by_text("7 of 8 priceable lines priced").count() == 1,
          "S15 pricing: the count reads '7 of 8 priceable lines priced' (merged Line Item 8 is not a line)")
    # S14: no banner asks for a category.
    check(page.get_by_text(re.compile(r"still needs? a category")).count() == 0,
          "S14 pricing: no banner says rows still need a category")

    # S15: the unpriced filter shows row 17 and no merged row.
    page.get_by_role("button", name="Show unpriced").click()
    page.get_by_role("button", name="Unpriced only").wait_for(timeout=10_000)
    page.wait_for_timeout(800)
    shown = grid.rows_on_screen()
    save(page, out, "04-unpriced-only")
    check(UNPRICED in shown, f"S15 unpriced filter: row {UNPRICED} is listed (got {sorted(shown)})")
    check(not shown & set(MERGED), f"S15 unpriced filter: no merged row is listed (got {sorted(shown)})")
    page.get_by_role("button", name="Unpriced only").click()
    page.get_by_role("button", name="Show unpriced").wait_for(timeout=10_000)

    # S15: the review list flags row 17 Needs rate, and has no entry for a merged row.
    page.get_by_role("button", name=re.compile(r"^Review \(\d+\)")).first.click()
    page.get_by_text(re.compile(r"Review list")).first.wait_for(timeout=10_000)
    page.wait_for_timeout(600)
    save(page, out, "05-review-list")
    entries = page.get_by_role("listitem")
    check(entries.filter(has_text=re.compile(rf"^Row {UNPRICED}(?!\d)")).filter(has_text="Needs rate").count() >= 1,
          f"S15 review list: row {UNPRICED} is flagged Needs rate")
    for row_no in MERGED:
        check(entries.filter(has_text=re.compile(rf"^Row {row_no}(?!\d)")).count() == 0,
              f"S15 review list: merged row {row_no} has no entry")
    page.get_by_role("button", name="Close").first.click()

    # S15: the Summary's grand total is the workbook's item amounts (row 17 at 0); a merged row adds nothing.
    page.get_by_role("button", name="Summary").first.click()
    page.get_by_text("Grand total").first.wait_for(timeout=10_000)
    page.wait_for_timeout(600)
    save(page, out, "06-summary")
    total_row = page.get_by_role("row").filter(has_text="Grand total").first
    got = num(total_row.inner_text().replace("Grand total", ""))
    check(got == GRAND_TOTAL, f"S15 Summary: the grand total is {GRAND_TOTAL:,} (got {got})")
    page.get_by_role("button", name="Summary").first.click()

    # S16: no tick box on a merged row; the whole-sheet run counts the 8 rate-tool rows.
    for row_no, want in ((7, 1), (8, 0), (10, 0)):
        cells = grid.row(row_no)[1]
        got = cells[grid.row_ix].get_by_role("checkbox").count() if cells else None
        check(got == want, f"S16 pricing: row {row_no} has {want} tick box(es) to pick it for Suggest rates (got {got})")
    page.get_by_role("button", name="Suggest rates").first.click()
    dialog = page.get_by_role("alertdialog")
    dialog.wait_for(timeout=10_000)
    title = dialog.inner_text()
    save(page, out, "07-suggest-dialog")
    check(f"({len(RATE_TOOL_ROWS)} rows)" in title,
          f"S16 Suggest rates: the whole-sheet run counts {len(RATE_TOOL_ROWS)} rows (got {title.splitlines()[0]!r})")
    dialog.get_by_role("button", name="Cancel").click()
    dialog.wait_for(state="hidden", timeout=10_000)

    # S9: cut, the menu and fill-down onto merged row 8's rate are skipped.
    menu_cut = page.get_by_role("menuitem", name=re.compile(r"^Cut"))
    for row_no, enabled in ((7, True), (8, False)):
        grid.row(row_no)[1][rate_ix].click(button="right", position={"x": 3, "y": 3})
        menu_cut.wait_for(timeout=5_000)
        got = menu_cut.get_attribute("aria-disabled") != "true"
        check(got == enabled, f"S9 rate: the menu's Cut is {'enabled' if enabled else 'disabled'} on row {row_no}")
        if row_no == 8:
            save(page, out, "08-menu-on-merged-rate")
        page.keyboard.press("Escape")
        menu_cut.wait_for(state="hidden", timeout=5_000)
    clear_msg(page)
    grid.row(8)[1][rate_ix].click(position={"x": 3, "y": 3})
    page.keyboard.press("Control+x")
    check(said(page, "Cut 0 cells; skipped 1 (not writable)."), "S9 rate: Ctrl+X on row 8's rate cuts nothing")
    clear_msg(page)
    grid.row(7)[1][rate_ix].get_by_role("textbox").click()
    page.keyboard.press("Escape")
    page.keyboard.press("Shift+ArrowDown")
    page.keyboard.press("Control+d")
    check(said(page, MERGED_SKIP_MSG), f"S9 rate: filling row 7's rate down onto row 8 says {MERGED_SKIP_MSG!r}")
    save(page, out, "09-rate-fill-refused")
    clear_msg(page)

    # S13: every per-row save on merged row 8, as this user, is refused and names row 7.
    db = db_read(a.spec_boq, out, "db-spec-before.txt")
    cv = db["CV"]
    common = {"boq_name": a.spec_boq, "sheet_name": SHEET, "excel_row": 8, "committed_version": cv}
    W = "nirmaan_stack.api.boq.wizard"
    saves = {
        "rate": (f"{W}.pricing.save_cell_price", {**common, "col_letter": "E", "rate": 1234}),
        "rate, Price any row": (f"{W}.pricing.save_cell_price",
                                {**common, "col_letter": "E", "rate": 1234, "allow_non_priceable": 1}),
        "BCS cost": (f"{W}.bcs.save_row_bcs_rates", {**common, "combined_rate": 500}),
        "remark": (f"{W}.pricing.save_row_remark", {**common, "remark": "Walk check"}),
        "colour": (f"{W}.pricing.save_cell_color", {**common, "col_letter": "E", "color": "yellow"}),
        "Looks OK": (f"{W}.pricing.save_cell_dismissal", {**common, "flag_kind": "needs_rate", "dismissed": 1}),
        "document or formula": (f"{W}.pricing.save_cell_reconciliation_choice",
                                {**common, "col_letter": "F", "choice": "take_formula"}),
        "category": (f"{W}.classify.set_row_category",
                     {"boq": a.spec_boq, "sheet_name": SHEET, "excel_row": 8, "human_category_id": "earthing"}),
    }
    refusals = {}
    for what, (method, args) in saves.items():
        res = call(page, method, args)
        refusals[what] = res
        check(res["status"] >= 400 and "row 7" in res["message"],
              f"S13 {what} save on merged row 8 is refused naming row 7 (got {res['status']}: {res['message'][:160]!r})")
    (out / "refusals.json").write_text(json.dumps(refusals, indent=1))
    after = db_read(a.spec_boq, out, "db-spec-after-refusals.txt")
    on_merged = {d: [r for r in rows if r in MERGED] for d, rows in after["RECORDS"].items()}
    check(all(not v for v in on_merged.values()), f"S13 DB: no record is stored on a merged row (got {on_merged})")
    cat8 = [c for c in after["CATEGORIES"] if c[0] == 8]
    check(cat8 == [[8, "db_switchgear", ""]], f"S13 DB: row 8's dormant category is unchanged (got {cat8})")

    # S14 / S16 DB: the gate, the suggestion population and the matching cards hold no merged row.
    check(after["GATE"] == 0, f"S14 DB: the category gate counts 0 blank rows (got {after['GATE']})")
    check(after["POPULATION"] == RATE_TOOL_ROWS, f"S16 DB: the suggestion population is {RATE_TOOL_ROWS} (got {after['POPULATION']})")
    check(after["MATCH"] == RATE_TOOL_ROWS, f"S16 DB: rate matching cards {RATE_TOOL_ROWS} (got {after['MATCH']})")

    # S18: Freeze Classification stamps no category on a merged row and banks no snapshot row for one; then Unfreeze.
    page.reload()
    page.get_by_text("Air handling unit 5000 CFM").first.wait_for(timeout=60_000)
    page.wait_for_timeout(1500)
    page.get_by_role("button", name="Freeze Classification").click()
    dialog = page.get_by_role("alertdialog")
    dialog.wait_for(timeout=10_000)
    text = dialog.inner_text()
    save(page, out, "10-freeze-confirm")
    check("don't have a category" not in text and "don’t have a category" not in text,
          f"S18 freeze: the confirm counts no uncategorised row (got {text!r})")
    dialog.get_by_role("button", name="Freeze").click()
    page.get_by_role("button", name="Unfreeze Classification").wait_for(timeout=20_000)
    save(page, out, "11-frozen")
    frozen = db_read(a.spec_boq, out, "db-spec-frozen.txt")
    check(frozen["SUMMARY"].get("frozen") is True, "S18 DB: the sheet is frozen")
    snap = frozen["SNAPSHOT"]
    check(bool(snap) and not set(snap) & set(MERGED),
          f"S18 DB: the freeze snapshot holds rows and no merged row (got {snap})")
    stamps = {c[0]: c[2] for c in frozen["CATEGORIES"]}
    check(stamps.get(8) == "", f"S18 DB: merged row 8's dormant category is not stamped (got {stamps.get(8)!r})")
    check(stamps.get(7) == "db_switchgear", f"S18 DB: top row 7's category is stamped (got {stamps.get(7)!r})")
    page.get_by_role("button", name="Unfreeze Classification").click()
    dialog = page.get_by_role("alertdialog")
    dialog.wait_for(timeout=10_000)
    dialog.get_by_role("button", name="Unfreeze").click()
    page.get_by_role("button", name="Freeze Classification").wait_for(timeout=20_000)
    save(page, out, "12-unfrozen")

    # ── Revision: S34 ──
    marks = {r[0]: r[1] for r in frozen["NODES"] if r[1]}
    check(marks == MERGED, f"S34 original DB: the spec BoQ's own nodes are marked {MERGED} (got {marks})")
    open_pricing(page, "Merged rows spec walk revision")
    save(page, out, "13-revision-pricing")
    grid = Grid(page, "Rate (Combined)")
    for row_no in range(5, 18):
        tr = grid.row(row_no)[0]
        locks = tr.get_by_role("img", name=re.compile("^Merged with row")).count() if tr is not None else None
        want = 1 if row_no in REVISION_MERGED else 0
        check(locks == want, f"S34 revision pricing: row {row_no} shows {want} lock(s) (got {locks})")
    rev = db_read(a.revision_boq, out, "db-revision.txt")
    marks = {r[0]: r[1] for r in rev["NODES"] if r[1]}
    check(marks == REVISION_MERGED, f"S34 revision DB: its committed nodes are marked {REVISION_MERGED} (got {marks})")
    marks = {r[0]: r[1] for r in rev["REVIEW"] if r[1]}
    check(marks == REVISION_MERGED, f"S34 revision DB: its own parse marked {REVISION_MERGED} (got {marks})")

    print(f"evidence: {out}")

if misses:
    print(f"{len(misses)} miss(es)")
    sys.exit(1)
print("all seen")
