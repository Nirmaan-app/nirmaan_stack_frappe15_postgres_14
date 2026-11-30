"""Print one BoQ's committed nodes (Excel row, merged_into_row) and its current saved rates, as JSON (#1775).

    devenv.sh script <task> .claude/skills/verify/bin/boq_merged_rows_pricing_db.py <boq name>

Prints `NODES [[excel_row, merged_into_row], ...]` and `PRICES [[excel_row, col_letter, rate], ...]` (current
BoQ Cell Pricing records only), then the current records of the other per-row inputs (#1781), each as
`<NAME> [[excel_row, ...], ...]`: `BCS` (combined_rate), `REMARKS` (remark), `COLORS` (col_letter, color),
`DISMISSALS` (flag_kind) and `CHOICES` (col_letter, choice).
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

for label, doctype, fields in (
    ("BCS", "BoQ Row BCS Rate", ["combined_rate"]),
    ("REMARKS", "BoQ Cell Remark", ["remark"]),
    ("COLORS", "BoQ Cell Color", ["col_letter", "color"]),
    ("DISMISSALS", "BoQ Cell Dismissal", ["flag_kind"]),
    ("CHOICES", "BoQ Cell Reconciliation Choice", ["col_letter", "choice"]),
):
    rows = frappe.get_all(doctype, filters={"boq": boq, "is_current": 1}, fields=["excel_row", *fields],
                          order_by="excel_row")
    print(label + " " + json.dumps([[r.excel_row, *(r[f] for f in fields)] for r in rows]))
