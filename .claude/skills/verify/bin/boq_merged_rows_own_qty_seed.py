"""Seed the BoQ "Merged rows own qty walk" on the env DB (#1773 review, owner decision Q2).

    devenv.sh script <task> .claude/skills/verify/bin/boq_merged_rows_own_qty_seed.py

Its one sheet "LIGHTING" (made-up items) has one price for a group of fittings: Rate (E) and Amount (F) merged down
rows 6-8, while each of rows 6, 7 and 8 has its own Unit and Qty (4, 3 and 2). Rows 7 and 8 are merged rows of row 6
that hold their own Qty, which the review screen and the pricing editor show, read-only. Row 9 is an ordinary item.
The workbook is written to the site's private files; the BoQ is parsed and committed, with a category on every row
the category gate counts. Idempotent: a second run finds the BoQ by name. It sits on the same project as the other
merged-rows seeds (the oldest project that is not a test project). Prints `BOQ <name>` and `PROJECT <project_name>`.
"""

import json
from unittest.mock import patch

import frappe
import openpyxl

from nirmaan_stack.api.boq.wizard import commit_pipeline
from nirmaan_stack.api.boq.wizard.parse_run import _fetch_boq_file_to_tempfile, _run_parse_worker
from nirmaan_stack.api.boq.wizard.test_pricing import _categorise_fixture_eligible_rows

NAME = "Merged rows own qty walk"
SHEET = "LIGHTING"
CONFIG = {
    "area_dimensions": [],
    "column_role_map": {
        "A": {"role": "sl_no", "area": None},
        "B": {"role": "description", "area": None},
        "C": {"role": "unit", "area": None},
        "D": {"role": "qty_total", "area": None},
        "E": {"role": "rate_combined", "area": None},
        "F": {"role": "amount_total", "area": None},
    },
    "header_row": 4,
    "header_row_count": 1,
    "skip_top_rows_after_header": [],
    "top_header_rows_override": None,
}


def build(path: str) -> None:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = SHEET
    ws.append(["SAMPLE OFFICE - LIGHTING WORKS"])
    ws.append(["BILL OF QUANTITIES"])
    ws.append([])
    ws.append(["Sl No", "Description", "Unit", "Qty", "Rate", "Amount"])
    ws.append(["A", "LIGHT FITTINGS"])
    ws.append([1, "Recessed LED panel 600x600, 36 W", "nos", 4, 2500, 22500])
    ws.append([2, "Recessed LED panel 300x1200, 36 W", "nos", 3])
    ws.append([3, "Recessed LED panel 300x300, 18 W", "nos", 2])
    ws.append([4, "Emergency exit sign, LED", "nos", 5, 1800, 9000])
    ws.merge_cells("E6:E8")
    ws.merge_cells("F6:F8")
    wb.save(path)
    wb.close()


boq_name = frappe.db.get_value("BOQs", {"boq_name": NAME}, "name")
if not boq_name:
    path = frappe.get_site_path("private", "files", "merged_rows_own_qty_walk.xlsx")
    build(path)
    project = frappe.get_all(
        "Projects", filters={"project_name": ["not like", "TEST%"]}, order_by="creation asc", limit=1, pluck="name"
    )[0]
    boq = frappe.new_doc("BOQs")
    boq.project = project
    boq.boq_name = NAME
    boq.tax_treatment = "Pre-tax"
    boq.source_file_url = path
    boq.append("sheet_drafts", {
        "sheet_name": SHEET, "sheet_order": 1, "wizard_status": "Config Done", "sheet_config": json.dumps(CONFIG),
    })
    boq.insert(ignore_permissions=True)
    frappe.db.commit()
    _run_parse_worker(boq.name)
    draft = frappe.get_all("BoQ Sheet Draft", filters={"parent": boq.name}, pluck="name")[0]
    frappe.db.set_value("BoQ Sheet Draft", draft, "wizard_status", "Finalized")
    frappe.db.commit()
    with patch.object(commit_pipeline, "_fetch_boq_file_to_tempfile", side_effect=_fetch_boq_file_to_tempfile):
        result = commit_pipeline.commit_boq(boq.name, [SHEET])
    assert result["failed"] == [], result
    cv = frappe.db.get_value("BoQ Sheet", {"boq": boq.name, "sheet_name": SHEET, "is_current": 1}, "commit_version")
    _categorise_fixture_eligible_rows(boq.name, SHEET, cv)
    frappe.db.commit()
    boq_name = boq.name

nodes = frappe.get_all("BOQ Nodes", filters={"boq": boq_name, "is_current": 1, "source_row_number": [">", 4]},
                       fields=["source_row_number", "merged_into_row", "qty", "combined_rate"],
                       order_by="source_row_number asc")
print("NODES", json.dumps([[n.source_row_number, n.merged_into_row, n.qty, n.combined_rate] for n in nodes]))
project = frappe.db.get_value("BOQs", boq_name, "project")
print("BOQ", boq_name)
print("PROJECT", frappe.db.get_value("Projects", project, "project_name"))
