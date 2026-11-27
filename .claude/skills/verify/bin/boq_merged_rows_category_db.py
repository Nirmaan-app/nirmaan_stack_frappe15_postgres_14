"""Print one BoQ's category counts and its merged rows' categories, as JSON (#1780).

    devenv.sh script <task> .claude/skills/verify/bin/boq_merged_rows_category_db.py <boq name>

Prints `GATE <n>` (the category gate's blank rows: persist.blank_category_eligible_rows, its default "eligible"
population, as _categories_gate_ok reads it),
`SUMMARY <json>` (get_freeze_summary's two blank counts) and `MERGED [[excel_row, merged_into_row, node_type,
final_category_id], ...]` for every current merged row of the fixture's one sheet (its stored category, or "").
"""

import json
import sys

import frappe

from nirmaan_stack.api.boq.wizard.classify import get_freeze_summary
from nirmaan_stack.services.boq_category import persist
from nirmaan_stack.services.boq_parser.tests.fixtures import merged_items as fx

boq = sys.argv[1]
cv = frappe.db.get_value("BoQ Sheet", {"boq": boq, "sheet_name": fx.SHEET_NAME, "is_current": 1}, "commit_version")
summary = get_freeze_summary(boq_name=boq, sheet_name=fx.SHEET_NAME)
merged = frappe.get_all(
    "BOQ Nodes",
    filters={"boq": boq, "is_current": 1, "merged_into_row": [">", 0]},
    fields=["source_row_number", "merged_into_row", "node_type"],
    order_by="source_row_number",
)
stored = {
    r.excel_row: r.final_category_id or ""
    for r in frappe.get_all(
        "BoQ Row Category",
        filters={"boq": boq, "sheet_name": fx.SHEET_NAME, "committed_version": cv},
        fields=["excel_row", "final_category_id"],
    )
}
print("GATE " + json.dumps(len(persist.blank_category_eligible_rows(boq, fx.SHEET_NAME, cv))))
print("SUMMARY " + json.dumps({k: summary[k] for k in ("uncategorised_preambles", "uncategorised_line_items")}))
print("MERGED " + json.dumps(
    [[n.source_row_number, n.merged_into_row, n.node_type, stored.get(n.source_row_number, "")] for n in merged]
))
