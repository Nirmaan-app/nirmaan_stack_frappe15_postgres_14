"""The DB read of `walk_icici_one_expense.py`: every line of one Tran. Id with its live Settled matches, and the Non
Project Expenses that carry each line's payment reference.

    devenv.sh script <task> .claude/skills/verify/bin/icici_one_expense_db.py <tran id>

Prints one line `JSON:{"lines": {<line>: {"batch", "remarks", "row_status", "settled": [...], "expenses": [...]}}}`.
Reads only.
"""

import json
import sys

import frappe

lines = {}
for line in frappe.get_all(
    "Outflow Import Row",
    filters={"transfer_id": sys.argv[1]},
    fields=["name", "import_batch", "remarks", "row_status", "settlement_reference"],
    order_by="name asc",
):
    lines[line.name] = {
        "batch": line.import_batch,
        "remarks": line.remarks,
        "row_status": line.row_status,
        "settled": frappe.get_all(
            "Outflow Row Match",
            filters={"import_row": line.name, "match_kind": "Settled"},
            fields=["target_doctype", "target_name", "created_by_import", "source", "line_identity"],
        ),
        "expenses": frappe.get_all(
            "Non Project Expenses", filters={"payment_ref": line.settlement_reference}, pluck="name", order_by="name asc"
        ),
    }
print("JSON:" + json.dumps({"lines": lines}, default=str))
