# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""Join several picked invoice files into one PDF, for the shared Upload Invoice dialog (owner, 2026-12-03).

URL: /api/method/nirmaan_stack.api.expenses.invoice_files.join_invoice_files

The dialog uploads two or more files loose, calls this, and saves the returned PDF through its screen's own save as it
would one uploaded file. The rules are `services/joined_invoice.py`.
"""

import frappe
from frappe.handler import check_write_permission

from nirmaan_stack.services.joined_invoice import EXPENSE_DOCTYPES, join_uploaded_files


@frappe.whitelist(methods=["POST"])
def join_invoice_files(
    file_urls: list[str] | str,
    doctype: str | None = None,
    docname: str | None = None,
    name_for: str | None = None,
) -> dict:
    """Join the caller's loose uploads at `file_urls` (2 to 20, PDFs and pictures), in order, into one private PDF of
    at most 25 MB, delete the uploads, and return `{"file_url": ...}`.

    With `doctype` / `docname` (a Project or Non Project expense) the PDF is filed under that expense's invoice field;
    the caller needs the write permission a file upload against that expense needs (`check_write_permission`, the
    upload handler's own check). Without them it stays loose and the caller's, like any upload made with no record.

    `name_for` (Payment Done, whose user may not write the expense) only names a loose PDF `<expense>-invoice.pdf`,
    made safe for a file name: nothing is attached, so no permission is checked; its own save files it later.
    Example: `{"file_urls": [...], "name_for": "NPE-0042"}` -> `{"file_url": "/private/files/NPE-0042-invoice.pdf"}`,
    loose and the caller's.

    Example: `{"file_urls": ["/private/files/ticket.pdf", "/private/files/pass.jpg"], "doctype": "Non Project
    Expenses", "docname": "NPE-0042"}` -> `{"file_url": "/private/files/NPE-0042-invoice.pdf"}`.
    """
    urls = [u for u in (frappe.parse_json(file_urls) or []) if u]
    if doctype or docname:
        if doctype not in EXPENSE_DOCTYPES or not docname:
            frappe.throw(f"'{doctype}' is not an expense ledger.")
        check_write_permission(doctype, docname)
    return {"file_url": join_uploaded_files(urls, frappe.session.user, doctype, docname, name_for)}
