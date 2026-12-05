"""Read one BoQ's pricing lock, the current prices on one Excel row, and the lock-refresh errors logged since a time.

    devenv.sh script <task> .claude/skills/verify/bin/boq_pricing_lock_db.py <BOQ name> <excel row> <since, YYYY-MM-DD HH:MM:SS>

Prints `LOCKS <json>`, `PRICES <json>` and `ERRORS <json>` (Error Log rows since <since> naming SerializationFailure).
"""

import json
import sys

import frappe

boq, excel_row, since = sys.argv[1], int(sys.argv[2]), sys.argv[3]
locks = frappe.get_all("BoQ Sheet Pricing Lock", filters={"boq": boq},
                       fields=["sheet_name", "committed_version", "locked_by", "last_edit_at"])
prices = frappe.get_all("BoQ Cell Pricing", filters={"boq": boq, "excel_row": excel_row, "is_current": 1},
                        fields=["col_letter", "rate", "pricing_version"], order_by="col_letter asc")
errors = frappe.get_all("Error Log", filters={"creation": [">=", since], "error": ["like", "%SerializationFailure%"]},
                        fields=["creation", "method"], order_by="creation asc")
print("LOCKS " + json.dumps(locks, default=str))
print("PRICES " + json.dumps(prices, default=str))
print("ERRORS " + json.dumps(errors, default=str))
