"""Seed the BoQ "Merged rows pricing walk" for the pricing editor on the env DB (#1775).

    devenv.sh script <task> .claude/skills/verify/bin/boq_merged_rows_pricing_seed.py

Its one sheet is the merged-items fixture, parsed and committed, with a formula on its Amount column and a category
on every row the category gate counts, so the top rows' rates can be typed and only the merged-row lock stops a rate.
Idempotent: a second run finds the BoQ by name and prints it again. The BoQ sits on the oldest project that is not a
test project, so a test teardown never removes it. Prints `BOQ <name>` and `PROJECT <project_name>`.
"""

import json
from unittest.mock import patch

import frappe

from nirmaan_stack.api.boq.wizard import commit_pipeline, pricing_lock
from nirmaan_stack.api.boq.wizard.parse_run import _fetch_boq_file_to_tempfile, _run_parse_worker
from nirmaan_stack.api.boq.wizard.pricing import save_amount_formula
from nirmaan_stack.services.boq_category import persist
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
    blanks = persist.blank_category_eligible_rows(boq.name, fx.SHEET_NAME, cv, population="eligible")
    if blanks:
        persist.write_row_categories(boq.name, fx.SHEET_NAME, cv, "Electrical", [
            {"excel_row": b["excel_row"], "rule_category_id": "", "ai_category_id": "",
             "final_category_id": "db_switchgear", "routing": "Auto-accepted"}
            for b in blanks
        ])
    frappe.db.commit()
    boq_name = boq.name

# The formula save above takes the single-editor lock as this script's user; free it so the walk's user can price.
cv = frappe.db.get_value("BoQ Sheet", {"boq": boq_name, "sheet_name": fx.SHEET_NAME, "is_current": 1}, "commit_version")
pricing_lock.release(boq_name, fx.SHEET_NAME, cv, frappe.session.user)
frappe.db.commit()

project = frappe.db.get_value("BOQs", boq_name, "project")
print("BOQ", boq_name)
print("PROJECT", frappe.db.get_value("Projects", project, "project_name"))
