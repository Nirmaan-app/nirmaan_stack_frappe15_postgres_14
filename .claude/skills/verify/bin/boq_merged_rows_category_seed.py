"""Seed the BoQ "Merged rows category walk" for the pricing editor's Category column on the env DB (#1780).

    devenv.sh script <task> .claude/skills/verify/bin/boq_merged_rows_category_seed.py

Its one sheet is the merged-items fixture, parsed and committed, with a formula on its Amount column. The parser types
the fixture's merged rows as notes, which no category surface counts, so merged rows 8 and 10 are retyped to a Line
Item and a Preamble (the shape a merge over rows that each carry their own number parses to). Every other Line Item and
Preamble gets a category, so the category gate opens with the merged rows left blank. Idempotent: a second run finds
the BoQ by name and prints it again. The BoQ sits on the oldest project that is not a test project. Prints `BOQ <name>`
and `PROJECT <project_name>`.
"""

import json
from unittest.mock import patch

import frappe

from nirmaan_stack.api.boq.wizard import commit_pipeline, pricing_lock
from nirmaan_stack.api.boq.wizard.parse_run import _fetch_boq_file_to_tempfile, _run_parse_worker
from nirmaan_stack.api.boq.wizard.pricing import save_amount_formula
from nirmaan_stack.api.boq.wizard.test_pricing import _categorise_fixture_eligible_rows
from nirmaan_stack.services.boq_parser.tests.fixtures import merged_items as fx

NAME = "Merged rows category walk"
RETYPED = {8: ("Line Item", "line_item"), 10: ("Preamble", "preamble")}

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
    # Categorises the gate's blank rows, which no longer include a merged row (#1780).
    _categorise_fixture_eligible_rows(boq.name, fx.SHEET_NAME, cv)
    frappe.db.commit()
    boq_name = boq.name

# Retype the two merged rows on every run (a set_value: no hook reads node_type or row_class).
for excel_row, (node_type, row_class) in RETYPED.items():
    frappe.db.set_value(
        "BOQ Nodes", {"boq": boq_name, "is_current": 1, "source_row_number": excel_row},
        {"node_type": node_type, "row_class": row_class},
    )
frappe.db.commit()

# The formula save above takes the single-editor lock as this script's user; free it so the walk's user can price.
cv = frappe.db.get_value("BoQ Sheet", {"boq": boq_name, "sheet_name": fx.SHEET_NAME, "is_current": 1}, "commit_version")
pricing_lock.release(boq_name, fx.SHEET_NAME, cv, frappe.session.user)
frappe.db.commit()

project = frappe.db.get_value("BOQs", boq_name, "project")
print("BOQ", boq_name)
print("PROJECT", frappe.db.get_value("Projects", project, "project_name"))
