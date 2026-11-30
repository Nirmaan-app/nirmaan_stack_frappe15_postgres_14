"""Seed the BoQ "Merged rows pricing walk" for the pricing editor on the env DB (#1775).

    devenv.sh script <task> .claude/skills/verify/bin/boq_merged_rows_pricing_seed.py

Its one sheet is the merged-items fixture, parsed and committed, with a formula on its Amount column and a category
on every row the category gate counts, so the top rows' rates can be typed and only the merged-row lock stops a rate.
BCS is turned on with Total Quantity (D) and Amount (F) confirmed, so the cost boxes show (#1781), and merged row 8
holds a remark, a yellow colour on its Amount cell (F), a BCS cost of 777 and a category, each stored as a plain record,
the way a value saved before the row was known to be merged sits (the screen can no longer save one there): dormant
values, which the editor must not show and the downloads must leave out (#1773 review). Top row 7 gets a yellow colour
on F too, as the control.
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
DORMANT_COST = 777.0
now = frappe.utils.now()
row_keys = {"boq": boq_name, "sheet_name": fx.SHEET_NAME, "committed_version": cv, "is_current": 1}
dormant = (
    ("BoQ Cell Remark", 8, {"remark": OLD_NOTE, "remark_version": 1, "remarked_at": now}),
    ("BoQ Cell Color", 8, {"col_letter": "F", "color": "yellow", "color_version": 1, "colored_at": now}),
    ("BoQ Cell Color", 7, {"col_letter": "F", "color": "yellow", "color_version": 1, "colored_at": now}),
    ("BoQ Row BCS Rate", 8, {"supply_rate": 0.0, "install_rate": 0.0, "combined_rate": DORMANT_COST,
                             "is_filled": 1, "bcs_version": 1, "bcs_rated_at": now}),
    ("BoQ Row Category", 8, {"discipline": "Electrical", "rule_category_id": "db_switchgear",
                             "ai_category_id": "db_switchgear", "final_category_id": "db_switchgear",
                             "routing": "Auto-accepted", "routing_reason": "seeded", "description": "merged row",
                             "prompt_version": "v1.3", "model": "seed"}),
)
for doctype, excel_row, values in dormant:
    if not frappe.db.exists(doctype, {**row_keys, "excel_row": excel_row}):
        frappe.get_doc({"doctype": doctype, **row_keys, "excel_row": excel_row, **values}).insert(
            ignore_permissions=True)
frappe.db.commit()

# The formula save above takes the single-editor lock as this script's user; free it so the walk's user can price.
pricing_lock.release(boq_name, fx.SHEET_NAME, cv, frappe.session.user)
frappe.db.commit()

project = frappe.db.get_value("BOQs", boq_name, "project")
print("BOQ", boq_name)
print("PROJECT", frappe.db.get_value("Projects", project, "project_name"))
