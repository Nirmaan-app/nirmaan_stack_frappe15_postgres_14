"""Seed one BoQ committed the old way, before #1774, with values on its merged rows, on the env DB (#1778).

    devenv.sh script <task> .claude/skills/verify/bin/boq_merged_rescan_seed.py ["<BoQ name>"]

The shared fixture workbook is parsed with the merged-row rule switched off, as every BoQ committed before #1774
was, then committed: merged rows 8, 10, 11 and 16 are unmarked and carry the qty, rate and amount copied from their
top. Row 8 then gets a rate, a BCS cost, a category, a remark, a colour, a dismissed flag and an amount choice, and
row 16 a colour; top row 7 gets a rate and a remark (they must survive). Idempotent: a second run finds the BoQ by
name and prints it again. Prints `BOQ <name>` and `PROJECT <project_name>`.
"""

import json
import sys
from unittest.mock import patch

import frappe

from nirmaan_stack.api.boq.wizard import bcs, commit_pipeline, pricing
from nirmaan_stack.api.boq.wizard.parse_run import _fetch_boq_file_to_tempfile, _run_parse_worker
from nirmaan_stack.services.boq_category import persist
from nirmaan_stack.services.boq_parser import reader
from nirmaan_stack.services.boq_parser.tests.fixtures import merged_items as fx

# A re-scan is one-way, so a walk that runs it needs a fresh BoQ: pass a new name to seed another.
NAME = sys.argv[1] if len(sys.argv) > 1 else "Merged rows re-scan walk"
S = fx.SHEET_NAME


def node(boq, row):
    return frappe.db.get_value("BOQ Nodes", {"boq": boq, "source_row_number": row, "is_current": 1}, "name")


boq_name = frappe.db.get_value("BOQs", {"boq_name": NAME}, "name")
if not boq_name:
    project = frappe.get_all(
        "Projects", filters={"project_name": ["not like", "TEST%"]}, order_by="creation asc", limit=1, pluck="name"
    )[0]
    boq = frappe.new_doc("BOQs")
    boq.project = project
    boq.boq_name = NAME
    boq.tax_treatment = "Pre-tax"
    boq.source_file_url = str(fx.FIXTURE_PATH)
    boq.append("sheet_drafts", {
        "sheet_name": S, "sheet_order": 1,
        "wizard_status": "Config Done", "sheet_config": json.dumps(fx.SHEET_CONFIG),
    })
    boq.insert(ignore_permissions=True)
    frappe.db.commit()
    with patch.object(reader, "MERGED_ROW_BLANK_ENABLED", False):
        _run_parse_worker(boq.name)
    draft = frappe.get_all("BoQ Sheet Draft", filters={"parent": boq.name}, pluck="name")[0]
    frappe.db.set_value("BoQ Sheet Draft", draft, "wizard_status", "Finalized")
    frappe.db.commit()
    with patch.object(commit_pipeline, "_fetch_boq_file_to_tempfile", side_effect=_fetch_boq_file_to_tempfile):
        commit_pipeline.commit_boq(boq.name, [S])
    b = boq.name
    cv = frappe.db.get_value("BoQ Sheet", {"boq": b, "sheet_name": S, "is_current": 1}, "commit_version")
    for row, rate in ((8, 95000.0), (7, 98000.0)):
        pricing._write_cell_price_record(node(b, row), b, S, row, "E", cv, rate, None, "combined", "seeded")
    bcs.set_bcs_enabled(boq_name=b, sheet_name=S, committed_version=cv, enabled=1)
    bcs.save_row_bcs_rates(boq_name=b, sheet_name=S, excel_row=8, committed_version=cv, supply_rate=500)
    persist.write_row_categories(b, S, cv, "HVAC", [{"excel_row": 8, "final_category_id": "AHU"}])
    for row in (8, 7):
        pricing.save_row_remark(boq_name=b, sheet_name=S, excel_row=row, committed_version=cv,
                                remark=f"remark on row {row}")
    for row in (8, 16):
        pricing.save_cell_color(boq_name=b, sheet_name=S, excel_row=row, col_letter="E",
                                committed_version=cv, color="yellow")
    pricing.save_cell_dismissal(boq_name=b, sheet_name=S, excel_row=8, committed_version=cv,
                                flag_kind="needs_rate", dismissed=1)
    pricing.save_cell_reconciliation_choice(boq_name=b, sheet_name=S, excel_row=8, col_letter="F",
                                            committed_version=cv, choice="keep_document")
    # The values were stored as Administrator; free the pricing lock so the walking user can write.
    frappe.db.delete("BoQ Sheet Pricing Lock", {"boq": b})
    frappe.db.commit()
    boq_name = b

project = frappe.db.get_value("BOQs", boq_name, "project")
print("BOQ", boq_name)
print("PROJECT", frappe.db.get_value("Projects", project, "project_name"))
