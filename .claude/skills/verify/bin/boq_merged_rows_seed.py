"""Seed one BoQ whose only sheet is the merged-items fixture, parsed, on the env DB (#1774).

    devenv.sh script <task> .claude/skills/verify/bin/boq_merged_rows_seed.py

Idempotent: a second run finds the BoQ by name and prints it again. The BoQ sits on the oldest project that is not
a test project, so a test teardown never removes it. Prints `BOQ <name>` and `PROJECT <project_name>`.
"""

import json

import frappe

from nirmaan_stack.api.boq.wizard.parse_run import _run_parse_worker
from nirmaan_stack.services.boq_parser.tests.fixtures import merged_items as fx

NAME = "Merged rows walk"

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
    frappe.db.commit()
    boq_name = boq.name

project = frappe.db.get_value("BOQs", boq_name, "project")
print("BOQ", boq_name)
print("PROJECT", frappe.db.get_value("Projects", project, "project_name"))
