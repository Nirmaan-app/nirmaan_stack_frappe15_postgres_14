"""Read an Expense bill for `walk_vendor_not_confirmed.py` (#1820): its approval, its own supplier and GSTIN, its
Vendor (and that Vendor's name, type and GSTIN), whether it is in Details missing and whether it is Vendor not
confirmed (`bill_details.details_missing_sql`, `vendor_not_confirmed_sql`), and every Vendor holding `<gstin>`.

    devenv.sh script <task> .claude/skills/verify/bin/vendor_not_confirmed_db.py <bill> <gstin>

Prints one line `VENDOR_NOT_CONFIRMED_DB {json}`. Read only.
"""

import json
import sys

import frappe

from nirmaan_stack.services.expense_bills.bill_details import details_missing_sql, vendor_not_confirmed_sql

name, gstin = sys.argv[1], sys.argv[2]
row = frappe.db.get_value(
    "Expense Bill", name,
    ["status", "auto_approved", "approved_by", "approved_on", "bill_check", "supplier_name", "supplier_gstin", "vendor"],
    as_dict=True,
)
row["approved_on"] = str(row["approved_on"]) if row["approved_on"] else None


def holds(sql: str) -> bool:
    return bool(frappe.db.sql(f'SELECT 1 FROM "tabExpense Bill" b WHERE b.name = %s AND {sql}', name))


row["details_missing"] = holds(details_missing_sql("b"))
row["vendor_not_confirmed"] = holds(f'{details_missing_sql("b")} AND {vendor_not_confirmed_sql("b")}')
row["vendor_doc"] = (
    frappe.db.get_value("Vendors", row["vendor"], ["name", "vendor_name", "vendor_type", "vendor_gst"], as_dict=True)
    if row["vendor"] else None
)
row["vendors_holding_gstin"] = frappe.get_all(
    "Vendors", filters={"vendor_gst": gstin}, fields=["name", "vendor_name", "vendor_type"]
)
print("VENDOR_NOT_CONFIRMED_DB " + json.dumps(row, default=str))
