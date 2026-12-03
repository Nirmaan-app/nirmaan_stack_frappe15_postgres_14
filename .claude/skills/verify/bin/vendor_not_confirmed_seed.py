"""Seed the Vendor not confirmed walk (`walk_vendor_not_confirmed.py`, #1820, spec #1812) on an env DB.

    devenv.sh script <task> .claude/skills/verify/bin/vendor_not_confirmed_seed.py <bill> <stamp>

Gives Cashbook import bill `<bill>` (one `cashbook_bills_seed.py` made: approved on arrival by System, read
Mismatched) what a reader that read its supplier and GSTIN would have left: the made-up supplier "Test Kaveri Stores
<stamp>" and a made-up GSTIN no Vendor holds, with a correct check digit and its PAN part made from `<stamp>`, in its
`read_*` fields; its own fields and its Vendor stay empty, as a Mismatched read leaves them. Saved through the
document layer. Prints one line `VENDOR_NOT_CONFIRMED_SEED {json}`. Writes to the env DB only (its own commit).
"""

import json
import sys

import frappe

from nirmaan_stack.nirmaan_stack.doctype.vendors.vendors import vendor_holding_gstin
from nirmaan_stack.services.vendor_gstin import gstin_check_digit

bill_name, stamp = sys.argv[1], sys.argv[2]
digits = stamp[-4:]
base14 = f"29QWNPK{digits}Q1Z"
gstin = base14 + gstin_check_digit(base14)
if vendor_holding_gstin(gstin):
    raise SystemExit(f"A Vendor already holds the made-up GSTIN {gstin}: run the walk again for a new stamp.")

bill = frappe.get_doc("Expense Bill", bill_name)
if bill.vendor or bill.supplier_gstin:
    raise SystemExit(f"{bill_name} already has a Vendor or a GSTIN of its own.")
read = {"read_supplier_name": f"Test Kaveri Stores {stamp}", "read_supplier_gstin": gstin}
bill.update(read)
bill.save(ignore_permissions=True)
frappe.db.commit()
print("VENDOR_NOT_CONFIRMED_SEED " + json.dumps({"bill": bill.name, **read}))
