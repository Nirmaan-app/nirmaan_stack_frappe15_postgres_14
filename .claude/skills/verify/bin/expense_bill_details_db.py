"""Read one Expense bill's approval, figures and read figures for `walk_expense_bill_details.py` (#1814).

    devenv.sh script <task> .claude/skills/verify/bin/expense_bill_details_db.py <bill>

Prints one line `EXPENSE_BILL_DETAILS_DB {json}`; amounts as floats. Read only.
"""

import json
import sys

import frappe

FIELDS = ["status", "approved_by", "invoice_amount", "invoice_base_amount", "invoice_gst_amount", "supplier_name",
          "supplier_gstin", "read_total", "read_base_amount", "read_gst_amount", "read_supplier_name",
          "read_supplier_gstin"]
row = frappe.db.get_value("Expense Bill", sys.argv[1], FIELDS, as_dict=True)
print("EXPENSE_BILL_DETAILS_DB " + json.dumps(
    {k: float(v) if k.startswith(("invoice_", "read_")) and "supplier" not in k and v is not None else v
     for k, v in row.items()}
))
