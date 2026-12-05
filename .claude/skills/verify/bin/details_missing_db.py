"""Read Expense bills for `walk_details_missing.py` (#1816): each one's approval, figures, and whether it is in
Details missing (`bill_details.details_missing_sql`, the rule the All Invoices filter reads); and how many Cashbook
bills the filter holds in all.

    devenv.sh script <task> .claude/skills/verify/bin/details_missing_db.py <bill> [<bill> ...]

Prints one line `DETAILS_MISSING_DB {"bills": {name: {...}}, "cashbook_missing": n}`; amounts as floats. Read only.
"""

import json
import sys

import frappe

from nirmaan_stack.services.card_invoices import CASHBOOK_SPEND_SQL
from nirmaan_stack.services.expense_bills.bill_details import details_missing_sql

FIELDS = ["status", "auto_approved", "approved_by", "approved_on", "invoice_amount", "invoice_base_amount",
          "invoice_gst_amount", "supplier_name", "supplier_gstin", "read_total", "read_base_amount", "read_gst_amount"]
AMOUNTS = {"invoice_amount", "invoice_base_amount", "invoice_gst_amount", "read_total", "read_base_amount",
           "read_gst_amount"}

bills = {}
for name in sys.argv[1:]:
    row = frappe.db.get_value("Expense Bill", name, FIELDS, as_dict=True)
    row = {k: float(v) if k in AMOUNTS else (str(v) if v is not None and k == "approved_on" else v) for k, v in row.items()}
    row["details_missing"] = bool(frappe.db.sql(
        f'SELECT 1 FROM "tabExpense Bill" b WHERE b.name = %s AND {details_missing_sql("b")}', name
    ))
    bills[name] = row

# The Cashbook pill's bills in Details missing, counted as the list counts them (both ledgers).
count = 0
for doctype in ("Project Expenses", "Non Project Expenses"):
    count += frappe.db.sql(
        f"""SELECT COUNT(*) FROM "tabExpense Bill" b JOIN "tab{doctype}" e ON e.name = b.expense
            WHERE b.expense_doctype = %s AND {CASHBOOK_SPEND_SQL} AND {details_missing_sql("b")}""",
        doctype,
    )[0][0]
print("DETAILS_MISSING_DB " + json.dumps({"bills": bills, "cashbook_missing": count}))
