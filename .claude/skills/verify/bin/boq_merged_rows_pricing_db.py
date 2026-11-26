"""Print one BoQ's committed nodes (Excel row, merged_into_row) and its current saved rates, as JSON (#1775).

    devenv.sh script <task> .claude/skills/verify/bin/boq_merged_rows_pricing_db.py <boq name>

Prints `NODES [[excel_row, merged_into_row], ...]` and `PRICES [[excel_row, col_letter, rate], ...]` (current
BoQ Cell Pricing records only).
"""

import json
import sys

import frappe

boq = sys.argv[1]
nodes = frappe.get_all(
    "BOQ Nodes",
    filters={"boq": boq, "is_current": 1},
    fields=["source_row_number", "merged_into_row"],
    order_by="sort_order",
)
prices = frappe.get_all(
    "BoQ Cell Pricing",
    filters={"boq": boq, "is_current": 1},
    fields=["excel_row", "col_letter", "rate"],
    order_by="excel_row, col_letter",
)
print("NODES " + json.dumps([[n.source_row_number, n.merged_into_row or 0] for n in nodes]))
print("PRICES " + json.dumps([[p.excel_row, p.col_letter, p.rate] for p in prices]))
