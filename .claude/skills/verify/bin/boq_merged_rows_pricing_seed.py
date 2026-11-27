"""Seed the BoQ "Merged rows pricing walk" for the pricing editor on the env DB (#1775).

    devenv.sh script <task> .claude/skills/verify/bin/boq_merged_rows_pricing_seed.py

Its one sheet is the merged-items fixture, parsed and committed, with a formula on its Amount column and a category
on every row the category gate counts, so the top rows' rates can be typed and only the merged-row lock stops a rate.
BCS is turned on with Total Quantity (D) and Amount (F) confirmed, so the cost boxes show (#1781), and merged row 8
holds one remark stored as a plain record, the way a remark saved before #1781 sits (the screen can no longer save one
there), so the review list has an entry on a merged row.
Idempotent: a second run finds the BoQ by name and prints it again. The BoQ sits on the oldest project that is not a
test project, so a test teardown never removes it. Prints `BOQ <name>` and `PROJECT <project_name>`.
"""

import json
from unittest.mock import patch

import frappe

from nirmaan_stack.api.boq.wizard import commit_pipeline, pricing_lock
from nirmaan_stack.api.boq.wizard.bcs import confirm_bcs_columns, set_bcs_enabled
from nirmaan_stack.api.boq.wizard.parse_run import _fetch_boq_file_to_tempfile, _run_parse_worker
from nirmaan_stack.api.boq.wizard.pricing import save_amount_formula
from nirmaan_stack.api.boq.wizard.test_pricing import _categorise_fixture_eligible_rows
from nirmaan_stack.services.boq_parser.tests.fixtures import merged_items as fx

NAME = "Merged rows pricing walk"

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
        "sheet_name": fx.SHEET_NAME, "sheet_order": 1,
        "wizard_status": "Config Done", "sheet_config": json.dumps(fx.SHEET_CONFIG),
    })
    boq.insert(ignore_permissions=True)
    frappe.db.commit()
    _run_parse_worker(boq.name)
    draft = frappe.get_all("BoQ Sheet Draft", filters={"parent": boq.name}, pluck="name")[0]
    frappe.db.set_value("BoQ Sheet Draft", draft, "wizard_status", "Finalized")
    frappe.db.commit()
    with patch.object(commit_pipeline, "_fetch_boq_file_to_tempfile", side_effect=_fetch_boq_file_to_tempfile):
        commit_pipeline.commit_boq(boq.name, [fx.SHEET_NAME])
    cv = frappe.db.get_value(
        "BoQ Sheet", {"boq": boq.name, "sheet_name": fx.SHEET_NAME, "is_current": 1}, "commit_version"
    )
    save_amount_formula(
        boq_name=boq.name, sheet_name=fx.SHEET_NAME, committed_version=cv,
        target_value_field="amount_total", target_value_key=None, target_rate_subkey=None,
        formula=json.dumps({"op": "*", "operands": [
            {"ref": {"value_field": "qty_total", "value_key": None, "rate_subkey": None}},
            {"ref": {"value_field": "rate_combined", "value_key": None, "rate_subkey": None}},
        ]}),
    )
    _categorise_fixture_eligible_rows(boq.name, fx.SHEET_NAME, cv)
    frappe.db.commit()
    boq_name = boq.name

cv = frappe.db.get_value("BoQ Sheet", {"boq": boq_name, "sheet_name": fx.SHEET_NAME, "is_current": 1}, "commit_version")
# #1781: BCS cost boxes on (idempotent), and the pre-#1781 remark on merged row 8.
set_bcs_enabled(boq_name=boq_name, sheet_name=fx.SHEET_NAME, committed_version=cv, enabled=1)
confirm_bcs_columns(boq_name=boq_name, sheet_name=fx.SHEET_NAME, committed_version=cv,
                    qty_cols=json.dumps(["D"]), amount_cols=json.dumps(["F"]))
OLD_NOTE = "Old note from before the merge rule"
if not frappe.db.exists("BoQ Cell Remark", {"boq": boq_name, "excel_row": 8, "is_current": 1}):
    note = frappe.new_doc("BoQ Cell Remark")
    note.update({"boq": boq_name, "sheet_name": fx.SHEET_NAME, "excel_row": 8, "committed_version": cv,
                 "remark": OLD_NOTE, "remark_version": 1, "is_current": 1, "remarked_at": frappe.utils.now()})
    note.insert(ignore_permissions=True)
frappe.db.commit()

# The formula save above takes the single-editor lock as this script's user; free it so the walk's user can price.
pricing_lock.release(boq_name, fx.SHEET_NAME, cv, frappe.session.user)
frappe.db.commit()

project = frappe.db.get_value("BOQs", boq_name, "project")
print("BOQ", boq_name)
print("PROJECT", frappe.db.get_value("Projects", project, "project_name"))
