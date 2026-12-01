#!/usr/bin/env python3
"""PR #1803 (the BoQ pricing helper) merged with develop's spec #1773 (merged rows) and ADR-0055 (Software Developer).

    devenv.sh script <task> .claude/skills/verify/bin/boq_merged_rows_pricing_seed.py   # once: prints BOQ (merged rows)
    devenv.sh script <task> .claude/skills/verify/bin/software_developer_seed.py        # once: a made-up developer
    devenv.sh script <task> .claude/skills/verify/bin/pr1803_merge_seed.py              # once: BCS on, prints ELECTRICAL
    python3 .claude/skills/verify/bin/walk_pr1803_merge.py --task <task> --password <pw> \
        --estimates <email> --admin <email> --developer <email> \
        --elec-project "<project_name>" --elec-boq-title "<BoQ title>" --elec-sheet "<sheet name>" \
        --merged-project "<project_name>" --merged-boq <merged BOQ name>

One session per role: an Estimates Executive, an Admin, and a Software Developer (sidebar only).

Sidebar (PR SRS-2 x ADR-0055): Admin and the Software Developer see "AI Suggest Records" directly under "Rate Master";
the Estimates user sees neither. As Admin, the item opens the AI Suggest Records page.

Electrical sheet with BCS on (PR BCS-5 / TB-1), as Estimates and as Admin: Projects -> the project -> its BoQ tab ->
"Edit BoQ" on the BoQ -> the BoQ main page shows the "BoQ summary" block; "Tendering" on the sheet -> the action row has
"Sheet summary", "BoQ summary" and "Calculator", and the grid has the BCS cost columns. "BoQ summary" and "Calculator" each
open their window.

Merged rows (#1773 x PR), as Estimates and as Admin: the seeded BoQ's sheet -> "Tendering". Each merged row (8 -> 7,
10 -> 9, 11 -> 9, 16 -> 15) has no rate box and no BCS cost box, and its BCS cost cells carry the lock text "Merged with
row N in the client's file. Make changes on row N."; its Category cell opens no picker. Top row 7 has a rate box and a
BCS cost box. The dormant BCS cost 777 the seed stored on row 8 is not shown. The DB read (db-merged.txt) shows the
records on merged rows are exactly the seed's: nothing added by the walk.

Evidence: screenshots per step per role; db-*.txt beside them. Exits 1 on any miss.
"""

import argparse
import json
import re
import subprocess
from urllib.parse import quote
from pathlib import Path

from drive import save, session, sidebar

MERGED = {8: 7, 10: 9, 11: 9, 16: 15}
DORMANT_BCS = "777"
DEVENV = Path(__file__).resolve().parents[4] / "scripts" / "devenv" / "devenv.sh"

ap = argparse.ArgumentParser()
ap.add_argument("--task", required=True)
ap.add_argument("--password", required=True)
ap.add_argument("--estimates", required=True)
ap.add_argument("--admin", required=True)
ap.add_argument("--developer", required=True)
ap.add_argument("--elec-project", required=True)
ap.add_argument("--elec-boq-title", required=True)
ap.add_argument("--elec-sheet", required=True)
ap.add_argument("--merged-project", required=True)
ap.add_argument("--merged-boq", required=True)
a = ap.parse_args()

misses: list[str] = []


def check(ok: bool, what: str) -> None:
    print(("seen   " if ok else "FAILED ") + what)
    if not ok:
        misses.append(what)


def db_read(*args: str) -> str:
    return subprocess.run([str(DEVENV), "script", a.task, str(Path(__file__).with_name("pr1803_merge_db.py")), *args],
                          capture_output=True, text=True, check=True).stdout


def sidebar_labels(page) -> list[str]:
    return [t.strip() for t in page.locator('[data-sidebar="menu-button"]').all_inner_texts() if t.strip()]


def open_projects(page) -> None:
    """Sidebar Projects: a top-level item for Estimates, under Admin Options for Admin."""
    menu = page.locator('[data-sidebar="menu-button"]')
    if menu.get_by_text("Projects", exact=True).count():
        sidebar(page, "Projects")
        return
    menu.get_by_text("Admin Options", exact=True).click()
    page.locator('[data-sidebar="menu-sub"]').get_by_text("Projects", exact=True).first.click()
    page.wait_for_load_state("networkidle")


def open_hub(page, project: str, boq_title: str, sheet: str) -> None:
    open_projects(page)
    # the list's search matches words, so search the name's first word and pick the project by its full name
    page.get_by_role("textbox", name="Search by Project Name...").fill(project.split()[0])
    page.wait_for_load_state("networkidle")
    page.get_by_role("link", name=project.strip(), exact=True).first.click()
    page.get_by_role("button", name=re.compile(r"^BoQ")).first.click()
    boq_row = page.get_by_role("row").filter(has_text=boq_title)
    boq_row.first.wait_for(timeout=30_000)
    boq_row.first.get_by_role("button", name="Edit BoQ").click()
    page.get_by_text(sheet).first.wait_for(timeout=30_000)
    page.wait_for_load_state("networkidle")


def open_tendering(page, sheet: str, who: str) -> None:
    """The hub's one "Tendering" button opens the BoQ's first committed sheet (the walk's sheets are each BoQ's first)."""
    page.get_by_role("button", name="Tendering", exact=True).click()
    page.get_by_role("button", name="Sheet summary").wait_for(timeout=60_000)
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(1500)
    check(quote(sheet) in page.url, f"{who}: Tendering opened the sheet {sheet!r} ({page.url})")


def headers(page) -> list[str]:
    return [h.strip() for h in page.get_by_role("columnheader").all_inner_texts()]


def grid_row(page, excel_row: int, excel_ix: int):
    """The grid row whose Excel-row cell reads `excel_row` (a lock icon beside it carries no text)."""
    for tr in page.get_by_role("row").all():
        cells = tr.get_by_role("cell").all()
        if len(cells) > excel_ix:
            m = re.search(r"\d+", cells[excel_ix].inner_text())
            if m and m.group() == str(excel_row):
                return tr, cells
    return None, []


def walk_sidebar(page, out, role: str, sees_suggest: bool, step: str) -> None:
    labels = sidebar_labels(page)
    save(page, out, f"{step}-sidebar-{role}")
    if sees_suggest:
        check("Rate Master" in labels and "AI Suggest Records" in labels, f"{role}: sidebar has Rate Master and AI Suggest Records")
        if "Rate Master" in labels and "AI Suggest Records" in labels:
            check(labels.index("AI Suggest Records") == labels.index("Rate Master") + 1,
                  f"{role}: AI Suggest Records sits directly under Rate Master")
    else:
        check("AI Suggest Records" not in labels and "Rate Master" not in labels,
              f"{role}: sidebar has neither Rate Master nor AI Suggest Records (got {[l for l in labels if 'Rate' in l or 'Suggest' in l]})")


def walk_electrical(page, out, role: str, step: str) -> None:
    open_hub(page, a.elec_project, a.elec_boq_title, a.elec_sheet)
    block = page.get_by_role("region", name="BoQ summary")
    try:
        block.wait_for(timeout=30_000)
        ok = True
    except Exception:
        ok = False
    save(page, out, f"{step}a-hub-{role}")
    check(ok, f"{role}: the BoQ main page shows the BoQ summary block")
    open_tendering(page, a.elec_sheet, role)
    save(page, out, f"{step}b-tendering-{role}")
    for name in ("Sheet summary", "BoQ summary", "Calculator"):
        check(page.get_by_role("button", name=name, exact=True).count() == 1, f"{role}: the action row has '{name}'")
    hs = headers(page)
    check(any(h.startswith("BCS Cost") for h in hs) and any("BCS Total Amount" in h for h in hs),
          f"{role}: the grid shows the BCS cost columns (got {[h for h in hs if 'BCS' in h or 'Margin' in h]})")
    for name in ("BoQ summary", "Calculator"):
        page.get_by_role("button", name=name, exact=True).click()
        win = page.get_by_role("dialog", name=name)
        try:
            win.wait_for(timeout=20_000)
            ok = True
        except Exception:
            ok = False
        page.wait_for_timeout(1200)
        save(page, out, f"{step}{'c' if name == 'BoQ summary' else 'd'}-{name.replace(' ', '-').lower()}-window-{role}")
        check(ok, f"{role}: '{name}' opens its window")
        if ok:
            win.get_by_role("button", name=f"Close {name}").click()


def walk_merged(page, out, role: str, step: str) -> None:
    open_hub(page, a.merged_project, "Merged rows pricing walk", "HVAC BOQ")
    open_tendering(page, "HVAC BOQ", role)
    page.set_viewport_size({"width": 1920, "height": 1080})
    page.wait_for_timeout(800)
    save(page, out, f"{step}a-merged-tendering-{role}")
    hs = headers(page)
    excel_ix = next(i for i, h in enumerate(hs) if "Excel" in h)
    rate_ix = next(i for i, h in enumerate(hs) if "Rate (" in h and "BCS" not in h)
    bcs_ix = [i for i, h in enumerate(hs) if h.strip().startswith("BCS Cost")]
    cat_ix = next((i for i, h in enumerate(hs) if "Category" in h), None)
    check(bool(bcs_ix), f"{role}: the merged-rows sheet shows its BCS cost column(s)")
    for row_no, top in MERGED.items():
        tr, cells = grid_row(page, row_no, excel_ix)
        check(bool(cells), f"{role}: merged row {row_no} is on screen")
        if not cells:
            continue
        lock = f"Merged with row {top} in the client's file. Make changes on row {top}."
        check(cells[rate_ix].get_by_role("textbox").count() == 0, f"{role}: merged row {row_no} has no rate box")
        for i in bcs_ix:
            check(cells[i].locator("input").count() == 0, f"{role}: merged row {row_no} has no BCS cost box ({hs[i]})")
            check(cells[i].get_attribute("title") == lock, f"{role}: merged row {row_no} {hs[i]} says {lock!r}")
            if row_no == 8:
                check(DORMANT_BCS not in cells[i].inner_text(), f"{role}: merged row 8 hides its dormant BCS cost {DORMANT_BCS}")
        if cat_ix is not None:
            cells[cat_ix].click()
            page.wait_for_timeout(500)
            picker = page.get_by_role("dialog").count() + page.get_by_role("listbox").count()
            check(picker == 0, f"{role}: a click on merged row {row_no}'s Category cell opens no picker")
            page.keyboard.press("Escape")
    tr, cells = grid_row(page, 7, excel_ix)
    check(bool(cells) and cells[rate_ix].get_by_role("textbox").count() == 1, f"{role}: top row 7 has a rate box")
    check(bool(cells) and any(cells[i].locator("input").count() == 1 for i in bcs_ix), f"{role}: top row 7 has a BCS cost box")
    page.get_by_role("img", name=re.compile("^Merged with row 7")).first.hover()
    save(page, out, f"{step}b-merged-hover-{role}")


with session(a.task, a.admin, a.password) as (page, out):
    walk_sidebar(page, out, "admin", True, "01")
    sidebar(page, "AI Suggest Records")
    page.get_by_text("AI Suggest Records").first.wait_for(timeout=30_000)
    page.wait_for_load_state("networkidle")
    save(page, out, "02-suggest-records-admin")
    check("/suggest-records" in page.url, "admin: AI Suggest Records opens its page")
    walk_electrical(page, out, "admin", "03")
    walk_merged(page, out, "admin", "04")
    admin_out = out

with session(a.task, a.estimates, a.password) as (page, out):
    walk_sidebar(page, out, "estimates", False, "05")
    walk_electrical(page, out, "estimates", "06")
    walk_merged(page, out, "estimates", "07")
    estimates_out = out

with session(a.task, a.developer, a.password) as (page, out):
    walk_sidebar(page, out, "developer", True, "08")
    developer_out = out

db = db_read(a.merged_boq)
(estimates_out / "db-merged.txt").write_text(db)
merged = json.loads(next(ln for ln in db.splitlines() if ln.startswith("MERGED "))[7:])
check({int(k): v for k, v in merged["merged"].items()} == MERGED, f"DB: the merged rows are {MERGED}")
check(merged["stored_on_merged"] == {"BoQ Cell Pricing": [], "BoQ Row BCS Rate": [8], "BoQ Row Category": [8]},
      f"DB: only the seed's dormant records sit on merged rows (got {merged['stored_on_merged']})")
print(f"evidence: {admin_out} {estimates_out} {developer_out}")
if misses:
    print(f"{len(misses)} FAILED")
    raise SystemExit(1)
print("all seen")
