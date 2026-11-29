"""Seed the two carry screens of #1783 on the env DB: copy-forward and the revision carry, onto merged rows.

    devenv.sh script <task> .claude/skills/verify/bin/boq_merged_rows_carry_seed.py

"Merged rows copy-forward walk": the merged-items fixture committed twice. Version 1 holds a rate on every item row,
merged rows included, and a remark and a colour on rows 7 and 8, as a version committed before the merged-row lock
would; version 2 (current) marks the merged rows and has a formula, so copy-forward can run.

"Merged rows carry walk original" + "Merged rows carry walk revision": the original holds the same records with its
merged-row marks cleared (an original committed before #1774); the revision is parsed from the same workbook and
committed, so its own parse marks rows 8, 10, 11 and 16 as merged.

Idempotent: a second run finds each BoQ by name, and clears the records an earlier walk carried onto the copy BoQ's
version 2 and onto the revision. The BoQs sit on the oldest project that is not a test project, so a
test teardown never removes them. Prints `COPY_BOQ`, `REVISION_BOQ` and `PROJECT`.
"""

import json
from unittest.mock import patch

import frappe

from nirmaan_stack.api.boq.wizard import commit_pipeline, pricing_lock
from nirmaan_stack.api.boq.wizard.parse_run import _fetch_boq_file_to_tempfile, _run_parse_worker
from nirmaan_stack.api.boq.wizard.pricing import save_amount_formula
from nirmaan_stack.services.boq_parser.tests.fixtures import merged_items as fx

COPY = "Merged rows copy-forward walk"
ORIGINAL = "Merged rows carry walk original"
REVISION = "Merged rows carry walk revision"
PRICED_ROWS = (6, 7, 8, 9, 10, 11, 15, 16)
LAYER_ROWS = (7, 8)

project = frappe.get_all(
    "Projects", filters={"project_name": ["not like", "TEST%"]}, order_by="creation asc", limit=1, pluck="name"
)[0]


def new_boq(title, **extra):
    boq = frappe.new_doc("BOQs")
    boq.project = project
    boq.boq_name = title
    boq.tax_treatment = "Pre-tax"
    boq.source_file_url = str(fx.FIXTURE_PATH)
    boq.update(extra)
    boq.append("sheet_drafts", {
        "sheet_name": fx.SHEET_NAME, "sheet_order": 1,
        "source_sheet_name": fx.SHEET_NAME if extra.get("origin") == "revision" else None,
        "wizard_status": "Config Done", "sheet_config": json.dumps(fx.SHEET_CONFIG),
    })
    boq.insert(ignore_permissions=True)
    frappe.db.commit()
    _run_parse_worker(boq.name)
    draft = frappe.get_all("BoQ Sheet Draft", filters={"parent": boq.name}, pluck="name")[0]
    frappe.db.set_value("BoQ Sheet Draft", draft, "wizard_status", "Finalized")
    frappe.db.commit()
    commit(boq.name)
    return boq.name


def commit(boq_name, confirm_orphan=None):
    with patch.object(commit_pipeline, "_fetch_boq_file_to_tempfile", side_effect=_fetch_boq_file_to_tempfile):
        result = commit_pipeline.commit_boq(boq_name, [fx.SHEET_NAME], confirm_orphan=confirm_orphan)
    assert result["failed"] == [], result["failed"]
    frappe.db.commit()


def current_version(boq_name):
    return frappe.db.get_value(
        "BoQ Sheet", {"boq": boq_name, "sheet_name": fx.SHEET_NAME, "is_current": 1}, "commit_version")


def formula(boq_name):
    save_amount_formula(
        boq_name=boq_name, sheet_name=fx.SHEET_NAME, committed_version=current_version(boq_name),
        target_value_field="amount_total", target_value_key=None, target_rate_subkey=None,
        formula=json.dumps({"op": "*", "operands": [
            {"ref": {"value_field": "qty_total", "value_key": None, "rate_subkey": None}},
            {"ref": {"value_field": "rate_combined", "value_key": None, "rate_subkey": None}},
        ]}),
    )
    frappe.db.commit()


def seed_records(boq_name, version):
    now = frappe.utils.now()

    def mk(doctype, excel_row, **fields):
        d = frappe.new_doc(doctype)
        d.update({"boq": boq_name, "sheet_name": fx.SHEET_NAME, "excel_row": excel_row,
                  "committed_version": version, "is_current": 1, **fields})
        d.insert(ignore_permissions=True)

    for row in PRICED_ROWS:
        mk("BoQ Cell Pricing", row, col_letter="E", area=None, rate_kind="combined_rate",
           rate=1000.0 + row, is_filled=1, pricing_version=1, priced_at=now)
    for row in LAYER_ROWS:
        mk("BoQ Cell Remark", row, remark=f"Site note on row {row}", remark_version=1, remarked_at=now)
        mk("BoQ Cell Color", row, col_letter="E", color="orange", color_version=1, colored_at=now)
    frappe.db.commit()


def release(boq_name):
    pricing_lock.release(boq_name, fx.SHEET_NAME, current_version(boq_name), frappe.session.user)
    frappe.db.commit()


copy_boq = frappe.db.get_value("BOQs", {"boq_name": COPY}, "name")
if not copy_boq:
    copy_boq = new_boq(COPY)  # version 1
    seed_records(copy_boq, 1)
if current_version(copy_boq) == 1:
    # Version 2, from the same parse: the same merged rows. It strands version 1's rates on purpose.
    commit(copy_boq, confirm_orphan=1)
    formula(copy_boq)
release(copy_boq)

revision = frappe.db.get_value("BOQs", {"boq_name": REVISION}, "name")
if not revision:
    original = new_boq(ORIGINAL)
    for name in frappe.get_all("BOQ Nodes", filters={"boq": original, "merged_into_row": [">", 0]}, pluck="name"):
        # Raw write, no BOQ Nodes hooks: a walk seed unmarking its own fixture's original; nothing derives from the mark.
        frappe.db.set_value("BOQ Nodes", name, "merged_into_row", 0, update_modified=False)
    seed_records(original, 1)
    revision = new_boq(REVISION, origin="revision", source_boq=original)
    formula(revision)
release(revision)

# The walk applies both carries; clear what an earlier run carried onto the two destination versions (this seed's own
# BoQs only), so every run applies onto the same empty version. Version 1 of the copy BoQ and the original keep theirs.
# A raw delete: none of these doctypes has doc_events or on_trash, and nothing is derived from the records, so no
# recompute follows.
CARRIED = ("BoQ Cell Pricing", "BoQ Row BCS Rate", "BoQ Row Category", "BoQ Cell Remark", "BoQ Cell Color",
           "BoQ Cell Dismissal", "BoQ Cell Reconciliation Choice")
for destination in (copy_boq, revision):
    for doctype in CARRIED:
        frappe.db.delete(doctype, {"boq": destination, "committed_version": current_version(destination)})
frappe.db.commit()

print("COPY_BOQ", copy_boq)
print("REVISION_BOQ", revision)
print("PROJECT", frappe.db.get_value("Projects", project, "project_name"))
