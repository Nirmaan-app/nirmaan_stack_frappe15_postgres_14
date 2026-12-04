"""The joined invoice walk's DB read: an Expense's invoice, the pages of the file it holds and its Expense bills.

    devenv.sh script <task> .claude/skills/verify/bin/joined_invoice_bills_db.py <doctype> <name>

Prints one line `JOINED_INVOICE_BILLS_DB {json}`: {"expense": {...}, "file": {"name", "file_name", "pages"},
"bills": [...]}, bills oldest first.
"""

import io
import json
import sys

import frappe
from pypdf import PdfReader

doctype, name = sys.argv[1:3]
expense = frappe.db.get_value(
    doctype, name, ["invoice_attachment", "invoice_ref", "invoice_date", "status", "amount"], as_dict=True)
file = None
if expense.invoice_attachment:
    row = frappe.db.get_value("File", {"file_url": expense.invoice_attachment}, ["name", "file_name"], as_dict=True)
    content = frappe.get_doc("File", row.name).get_content()
    pages = len(PdfReader(io.BytesIO(content)).pages) if content[:5] == b"%PDF-" else None
    file = {"name": row.name, "file_name": row.file_name, "pages": pages}
bills = frappe.get_all(
    "Expense Bill", filters={"expense_doctype": doctype, "expense": name}, order_by="creation asc",
    fields=["name", "bill_check", "bill_check_reason", "status", "approved_by", "is_latest", "line_amount",
            "invoice_no", "invoice_amount", "invoice_base_amount", "invoice_gst_amount", "uploaded_by", "bill_file",
            "read_claimed_at"],
)
print("JOINED_INVOICE_BILLS_DB " + json.dumps(
    {"expense": expense, "file": file, "bills": bills}, default=str))
