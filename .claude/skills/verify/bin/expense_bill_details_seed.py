"""Seed the Expense bill details walk (`walk_expense_bill_details.py`, #1814, spec #1812) on an env DB.

    devenv.sh script <task> .claude/skills/verify/bin/expense_bill_details_seed.py <bill>

Gives waiting Expense bill `<bill>` (one `expense_bill_approval_seed.py` made: a made-up card spend read Mismatched at
₹1,250.00) what a reader that read its supplier, GSTIN, base and GST would have left: a made-up supplier "Test Kumbh
Hardware Mart <bill>", the made-up GSTIN 29AAACZ1234Q1ZU (correct check digit), base ₹1,059.32 and GST ₹190.68, in its
`read_*` fields; its own fields stay empty, as a Mismatched read leaves them. Saved through the document layer.
Prints one line `EXPENSE_BILL_DETAILS_SEED {json}`. Writes to the env DB only (its own commit).
"""

import json
import sys

import frappe

bill = frappe.get_doc("Expense Bill", sys.argv[1])
read = {
    "read_supplier_name": f"Test Kumbh Hardware Mart {bill.name}",
    "read_supplier_gstin": "29AAACZ1234Q1ZU",
    "read_base_amount": 1059.32,
    "read_gst_amount": 190.68,
}
bill.update(read)
bill.save(ignore_permissions=True)
frappe.db.commit()
print("EXPENSE_BILL_DETAILS_SEED " + json.dumps({"bill": bill.name, **read}))
