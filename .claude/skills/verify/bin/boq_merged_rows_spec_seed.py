"""Seed the BoQ "Merged rows spec walk" for the spec #1773 walk of counts, suggestions, freeze and refusals.

    devenv.sh script <task> .claude/skills/verify/bin/boq_merged_rows_spec_seed.py

Its one sheet is the shared merged-items fixture (services/boq_parser/tests/fixtures/merged_items.py), parsed and
committed, with a formula on its Amount column and BCS on. Merged rows 8 and 10 are retyped to a Line Item and a
Preamble (as the category seed does), so only the merged-row rule keeps them out of every count. Every other Line Item
and Preamble gets a category. Merged row 8 also holds a dormant category, as an old BoQ's merged row would, so the
freeze can be seen to stamp none on it. Row 17's committed rate and amount are 0: the one unpriced top row, the
positive control of the priced count, the unpriced filter and the Needs rate flag. Merged row 8 keeps a qty of 1 and a
rate and amount of 100,000, as a figure a person typed over the parser's copy (which the merged-rows job keeps), so a
Summary that counted merged rows would show it.

"Merged rows spec walk revision": a revised upload of it from its own workbook (written to the site's private files):
the fixture with C:F no longer merged down rows 7-8 and newly merged down rows 12-13, so its merged rows are 10, 11,
13 and 16, not its original's 8, 10, 11 and 16.

Idempotent: a second run finds each BoQ by name, re-applies the retypes and the figures on rows 8 and 17, and frees the
editor lock. The BoQs sit on the oldest project that is not a test project. Prints `BOQ`, `REVISION_BOQ` and
`PROJECT`.
"""

import json
from unittest.mock import patch

import frappe
import openpyxl

from nirmaan_stack.api.boq.wizard import commit_pipeline, pricing_lock
from nirmaan_stack.api.boq.wizard.bcs import confirm_bcs_columns, set_bcs_enabled
from nirmaan_stack.api.boq.wizard.parse_run import _fetch_boq_file_to_tempfile, _run_parse_worker
from nirmaan_stack.api.boq.wizard.pricing import save_amount_formula
from nirmaan_stack.api.boq.wizard.test_pricing import _categorise_fixture_eligible_rows
from nirmaan_stack.services.boq_parser.tests.fixtures import merged_items as fx

NAME = "Merged rows spec walk"
RETYPED = {8: ("Line Item", "line_item"), 10: ("Preamble", "preamble")}
UNPRICED_ROW = 17
KEPT_ON_ROW_8 = {"qty": 1, "combined_rate": 100000, "total_amount": 100000}
REVISION = "Merged rows spec walk revision"
REVISION_FILE = "merged_rows_spec_walk_revision.xlsx"


def build_revision(path: str) -> None:
    """The fixture with another layout: C:F no longer merged down rows 7-8, and newly merged down rows 12-13."""
    wb = openpyxl.load_workbook(fx.FIXTURE_PATH)
    ws = wb[fx.SHEET_NAME]
    for col in "CDEF":
        ws.unmerge_cells(f"{col}7:{col}8")
        ws.merge_cells(f"{col}12:{col}13")
    wb.save(path)
    wb.close()


def parse_and_commit(boq) -> None:
    boq.insert(ignore_permissions=True)
    frappe.db.commit()
    _run_parse_worker(boq.name)
    draft = frappe.get_all("BoQ Sheet Draft", filters={"parent": boq.name}, pluck="name")[0]
    # Raw, as the other merged-rows seeds do: BoQ Sheet Draft has no doc_events.
    frappe.db.set_value("BoQ Sheet Draft", draft, "wizard_status", "Finalized")
    frappe.db.commit()
    with patch.object(commit_pipeline, "_fetch_boq_file_to_tempfile", side_effect=_fetch_boq_file_to_tempfile):
        result = commit_pipeline.commit_boq(boq.name, [fx.SHEET_NAME])
    assert result["failed"] == [], result["failed"]
    frappe.db.commit()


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
    parse_and_commit(boq)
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
set_bcs_enabled(boq_name=boq_name, sheet_name=fx.SHEET_NAME, committed_version=cv, enabled=1)
confirm_bcs_columns(boq_name=boq_name, sheet_name=fx.SHEET_NAME, committed_version=cv,
                    qty_cols=json.dumps(["D"]), amount_cols=json.dumps(["F"]))

# Set on every run, raw: BOQ Nodes' validate (the tree check reads node_type) and on_update (the edit audit) are
# skipped on purpose. The retype mimics a reviewer's classification of a merged row, which the review edit endpoints
# now refuse, and no one edited these values, so no audit row is owed. Nothing derives from these fields on a
# committed node (its controllers only capture), so no recompute follows.
node = {"boq": boq_name, "is_current": 1}
for excel_row, (node_type, row_class) in RETYPED.items():
    frappe.db.set_value("BOQ Nodes", {**node, "source_row_number": excel_row},
                        {"node_type": node_type, "row_class": row_class})
frappe.db.set_value("BOQ Nodes", {**node, "source_row_number": UNPRICED_ROW}, {"combined_rate": 0, "total_amount": 0})
# A figure kept on a merged row: the merged-rows job keeps a value a person typed over the parser's copy. If the
# Summary counted merged rows, row 8 would add its 100,000.
frappe.db.set_value("BOQ Nodes", {**node, "source_row_number": 8}, KEPT_ON_ROW_8)

row_keys = {"boq": boq_name, "sheet_name": fx.SHEET_NAME, "committed_version": cv, "is_current": 1}
if not frappe.db.exists("BoQ Row Category", {**row_keys, "excel_row": 8}):
    frappe.get_doc({
        "doctype": "BoQ Row Category", **row_keys, "excel_row": 8, "discipline": "Electrical",
        "rule_category_id": "db_switchgear", "ai_category_id": "db_switchgear", "final_category_id": "db_switchgear",
        "routing": "Auto-accepted", "routing_reason": "seeded", "description": "merged row",
        "prompt_version": "v1.3", "model": "seed",
    }).insert(ignore_permissions=True)
frappe.db.commit()

# The formula and BCS saves take the single-editor lock as this script's user; free it so the walk's user can price.
pricing_lock.release(boq_name, fx.SHEET_NAME, cv, frappe.session.user)
frappe.db.commit()

project = frappe.db.get_value("BOQs", boq_name, "project")

# A revised upload of this BoQ from a workbook with its own layout, written to the site's private files.
revision = frappe.db.get_value("BOQs", {"boq_name": REVISION}, "name")
if not revision:
    path = frappe.get_site_path("private", "files", REVISION_FILE)
    build_revision(path)
    rev = frappe.new_doc("BOQs")
    rev.update({"project": project, "boq_name": REVISION, "tax_treatment": "Pre-tax", "source_file_url": path,
                "origin": "revision", "source_boq": boq_name})
    rev.append("sheet_drafts", {
        "sheet_name": fx.SHEET_NAME, "sheet_order": 1, "source_sheet_name": fx.SHEET_NAME,
        "wizard_status": "Config Done", "sheet_config": json.dumps(fx.SHEET_CONFIG),
    })
    parse_and_commit(rev)
    revision = rev.name

print("BOQ", boq_name)
print("REVISION_BOQ", revision)
print("PROJECT", frappe.db.get_value("Projects", project, "project_name"))
