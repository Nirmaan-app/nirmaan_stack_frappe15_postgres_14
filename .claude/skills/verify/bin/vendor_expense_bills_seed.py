"""Seed the Vendor Expense Bills walk (`walk_vendor_expense_bills.py`, #1824, spec #1812) on an env DB.

    devenv.sh script <task> .claude/skills/verify/bin/vendor_expense_bills_seed.py <stamp> <bill> [<bill> ...]

Makes two made-up Expense Vendors through the app's own resolver (`vendor_by_gstin.resolve_vendor`, trusted), each
with a made-up GSTIN (correct check digit, its PAN part made from `<stamp>`):

* LINKED -- "Test Kesar Hardware Mart <stamp>": the named Expense bills (ones `cashbook_bills_seed.py` made) are given
  its GSTIN, the supplier name and a made-up split of their total (base = total / 1.18), and linked to it through
  `put_vendor`, the one place a bill's Vendor is set; saved through the document layer.
* UNLINKED -- "Test Kesar Paper Stores <stamp>": nothing links it, as a re-match leaves one behind.

Prints one line `VENDOR_EXPENSE_BILLS_SEED {json}`. Writes to the env DB only (its own commit).
"""

import json
import sys
from decimal import ROUND_HALF_UP, Decimal

import frappe

from nirmaan_stack.nirmaan_stack.doctype.vendors.vendors import vendor_holding_gstin
from nirmaan_stack.services.vendor_by_gstin import put_vendor, resolve_vendor
from nirmaan_stack.services.vendor_gstin import gstin_check_digit

stamp, bills = sys.argv[1], sys.argv[2:]
digits = stamp[-4:]


def made_up_gstin(letters: str) -> str:
    base14 = f"29{letters}{digits}K1Z"
    gstin = base14 + gstin_check_digit(base14)
    if vendor_holding_gstin(gstin):
        raise SystemExit(f"A Vendor already holds the made-up GSTIN {gstin}: run the walk again for a new stamp.")
    return gstin


linked_name, linked_gstin = f"Test Kesar Hardware Mart {stamp}", made_up_gstin("KSRHM")
unlinked_name, unlinked_gstin = f"Test Kesar Paper Stores {stamp}", made_up_gstin("KSRPS")
linked = resolve_vendor(linked_gstin, linked_name, trusted=True)
unlinked = resolve_vendor(unlinked_gstin, unlinked_name, trusted=True)

for name in bills:
    bill = frappe.get_doc("Expense Bill", name)
    total = Decimal(str(bill.invoice_amount or bill.line_amount))
    base = (total / Decimal("1.18")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    bill.update({
        "supplier_name": linked_name, "supplier_gstin": linked_gstin,
        "invoice_amount": total, "invoice_base_amount": base, "invoice_gst_amount": total - base,
    })
    put_vendor(bill, linked)
    bill.save(ignore_permissions=True)
frappe.db.commit()
print("VENDOR_EXPENSE_BILLS_SEED " + json.dumps({
    "LINKED": {"name": linked, "vendor_name": linked_name, "vendor_gst": linked_gstin, "bills": bills},
    "UNLINKED": {"name": unlinked, "vendor_name": unlinked_name, "vendor_gst": unlinked_gstin},
}))
