"""Print each BoQ Review Row's Excel row, merged_into_row and qty_total for one BoQ, as JSON (#1774).

    devenv.sh script <task> .claude/skills/verify/bin/boq_merged_rows_db.py <boq name>
"""

import json
import sys

import frappe

rows = frappe.get_all(
    "BoQ Review Row",
    filters={"boq": sys.argv[1]},
    fields=["source_row_number", "merged_into_row", "qty_total"],
    order_by="row_index",
)
print("ROWS " + json.dumps([[r.source_row_number, r.merged_into_row or 0, r.qty_total] for r in rows]))
