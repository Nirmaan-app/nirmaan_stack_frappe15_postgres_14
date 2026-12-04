"""A person's edit of an Expense from the Project or Non Project Expense edit and pay dialogs (#1818, spec #1812).

The dialogs save through `api/expenses/expense_edit.save_expense_edit`, never the REST resource API, so a new invoice
file among the values becomes the Expense's Expense bill (`expense_bills.receive.put_invoice`) instead of a bare field.
"""

from __future__ import annotations

import frappe
from frappe import _

from nirmaan_stack.services.expense_bills.receive import put_invoice, retire_removed_invoice, takes_expense_bill
from nirmaan_stack.services.expense_decision import assert_may_edit
from nirmaan_stack.services.outflow_import.ledgers import EXPENSE_DOCTYPES


def save_expense_edit(doctype: str, name: str, values: dict, user: str, bill_count: int = 1) -> None:
    """`values` saved on Expense `name` through the document door with `user`'s permissions, so `guard_hand_save` holds
    them to `edit_access`. A new invoice file among them is not written by that save: once `user` may change the
    invoice (`assert_may_edit`), it becomes the Expense's Expense bill, waiting like any other a person uploads
    (`expense_bills.receive.put_invoice`), holding `bill_count` bills. Clearing the file, or a file on an Expense that
    takes no bill, is part of the save; a cleared file retires the Expense's bills
    (`expense_bills.receive.retire_removed_invoice`). Never commits."""
    if doctype not in EXPENSE_DOCTYPES:
        frappe.throw(_("{0} is not an expense ledger.").format(doctype))
    doc = frappe.get_doc(doctype, name, for_update=True)
    stored = doc.status
    values = {k: v for k, v in values.items() if k not in ("name", "doctype", "modified")}
    new_file = (values.get("invoice_attachment") or "").strip() if isinstance(values.get("invoice_attachment"), str) else None
    lands_bill = bool(new_file) and new_file != (doc.invoice_attachment or "") and takes_expense_bill(doc)
    removes_file = "invoice_attachment" in values and not new_file and bool(doc.invoice_attachment)
    if lands_bill:
        values.pop("invoice_attachment")
        assert_may_edit(doc, stored, user, ["invoice_attachment"])
    doc.update(values)
    doc.save()
    if removes_file:
        retire_removed_invoice(doc)
    if lands_bill:
        put_invoice(doc, {"invoice_attachment": new_file}, user, bill_count=bill_count)
