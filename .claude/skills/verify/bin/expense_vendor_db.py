"""A hand-made Expense Vendor for `walk_expense_vendor.py` (#1817), on the env DB, and the Vendor counts the walk
should see.

    devenv.sh script <task> .claude/skills/verify/bin/expense_vendor_db.py          # make it (once), print counts
    devenv.sh script <task> .claude/skills/verify/bin/expense_vendor_db.py --show   # print only

The Vendor is made through the `Vendors` document, as the app will make one from a bill (#1819): a made-up shop and
a made-up GSTIN with a correct check digit. A second run finds it by its GSTIN and makes nothing.
"""

import sys

import frappe

NAME = "Walk Corner Hardware Shop"
GSTIN = "29AAACZ9876K1ZA"

vendor = frappe.db.get_value("Vendors", {"vendor_gst": GSTIN}, ["name", "vendor_name", "vendor_type", "vendor_pan"], as_dict=True)
if not vendor and "--show" not in sys.argv:
    doc = frappe.get_doc({"doctype": "Vendors", "vendor_name": NAME, "vendor_type": "Expense Vendor", "vendor_gst": GSTIN})
    doc.insert(ignore_permissions=True)
    frappe.db.commit()
    vendor = frappe._dict(name=doc.name, vendor_name=doc.vendor_name, vendor_type=doc.vendor_type, vendor_pan=doc.vendor_pan)
print("expense vendor:", dict(vendor) if vendor else None)

by_type = dict(frappe.db.sql('select coalesce(vendor_type, \'\'), count(*) from "tabVendors" group by vendor_type'))
total = sum(by_type.values())
expense = by_type.get("Expense Vendor", 0)
print("vendors per type:", by_type)
print(f"Total Vendors card: {total}, split {total - expense} ordinary / {expense} Expense")
