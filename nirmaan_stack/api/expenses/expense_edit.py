# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""Save a person's edit of a Project or Non Project Expense from its edit dialogs (#1818, spec #1812).

URL: /api/method/nirmaan_stack.api.expenses.expense_edit.save_expense_edit

The Edit Project Expense, Edit Non-Project Expense, Update Invoice Details and Update Payment dialogs save here
instead of the REST resource API, so a new invoice file becomes the Expense's Expense bill through the one bill
writer (`expense_bills.receive.receive_bill`). WHO: whoever may edit the Expense by hand
(`expense_decision.edit_access`); the save runs with the caller's permissions.
"""

import json

import frappe

from nirmaan_stack.services.expense_edit import save_expense_edit as save_edit


@frappe.whitelist(methods=["POST"])
def save_expense_edit(doctype: str, name: str, values, bill_count: int = 1) -> dict:
    """Save `values` (fields of Expense `name`, a dict or its JSON; a null clears a field) on `doctype` (Project
    Expenses or Non Project Expenses). A new `invoice_attachment` lands an Expense bill, Pending and read like any
    other bill a person uploads. `bill_count` is how many picked files the dialog joined into that file: two or more
    make the bill Not checked at once, never read (`expense_bills.receive.receive_bill`).

    Example: `{"doctype": "Project Expenses", "name": "PE-0042", "values": {"description": "Diesel",
    "invoice_attachment": "/private/files/bill.pdf", "invoice_ref": "INV-9"}}` -> `{"name": "PE-0042"}`.
    """
    if isinstance(values, str):
        values = json.loads(values)
    if not isinstance(values, dict):
        frappe.throw("values must be an object of fields.")
    save_edit(doctype, name, values, frappe.session.user, bill_count)
    frappe.db.commit()
    return {"name": name}
