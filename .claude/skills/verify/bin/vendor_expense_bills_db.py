"""The Vendor Expense Bills walk's DB read (#1824): each named Vendor, the Expense bills linking it, and whether it is
on the cleanup list.

    devenv.sh script <task> .claude/skills/verify/bin/vendor_expense_bills_db.py <vendor> [<vendor> ...]

Prints one line `VENDOR_EXPENSE_BILLS_DB {json}`: {vendor: {"exists", "vendor_type", "bills": [...], "porter_invoices",
"on_cleanup_list"}}, bills newest first. Read only.
"""

import json
import sys

import frappe

from nirmaan_stack.services.expense_bills.unlinked_vendors import UNLINKED_EXPENSE_VENDORS_SQL

answer = {}
for vendor in sys.argv[1:]:
    on_list = frappe.db.sql(f"SELECT q.name FROM ({UNLINKED_EXPENSE_VENDORS_SQL}) q WHERE q.name = %s", vendor)
    answer[vendor] = {
        "exists": bool(frappe.db.exists("Vendors", vendor)),
        "vendor_type": frappe.db.get_value("Vendors", vendor, "vendor_type"),
        "bills": frappe.get_all(
            "Expense Bill", filters={"vendor": vendor}, order_by="creation desc",
            fields=["name", "expense", "status", "auto_approved", "is_latest", "invoice_amount",
                    "invoice_base_amount", "invoice_gst_amount", "bill_file"],
        ),
        "porter_invoices": frappe.get_all("Porter Invoice", filters={"vendor": vendor}, pluck="name"),
        "on_cleanup_list": bool(on_list),
    }
print("VENDOR_EXPENSE_BILLS_DB " + json.dumps(answer, default=str))
