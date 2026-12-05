# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""Upload or replace a Paid expense's invoice from the Payments queue's Payment Done tab (owner, 2026-10-31).

URLs: /api/method/nirmaan_stack.api.expenses.paid_invoice.<set_paid_expense_invoice | get_paid_invoice_form>

WHO: `role_profiles.PAID_INVOICE_PROFILES` (Admin, Accountant, Accountant Lead, HR Executive, HR Lead). Only
Admin and the Accountant Lead may edit a Paid expense by hand (`expense_decision.edit_access`); this changes
the invoice file, number and date and nothing else, so it is open to more people. The rules are
`expense_decision.save_paid_invoice`. A new bill on any Expense that takes an Expense bill (a wallet spend, a card
spend or an ordinary expense, #1818) is an Expense bill, approved at once when an Admin or Accountant Lead puts it
there (#1643).
"""

import frappe

from nirmaan_stack.services.expense_decision import approves_paid_bill_at_once, save_paid_invoice
from nirmaan_stack.services.outflow_import.ledgers import EXPENSE_DOCTYPES
from nirmaan_stack.services.role_profiles import PAID_INVOICE_PROFILES, has_role_profile


def _require_uploader() -> str:
    user = frappe.session.user
    if not has_role_profile(user, PAID_INVOICE_PROFILES):
        frappe.throw("Only Admin, Accounts or HR can add a paid expense's invoice.", frappe.PermissionError,
                     title="Not permitted")
    return user


@frappe.whitelist()
def get_paid_invoice_form(doctype: str, expense: str) -> dict:
    """What the Upload / Edit Inv dialog of Paid expense `expense` asks for: `approves_bill_at_once` is True when a new
    bill the caller puts there is approved at once in their name (an Admin or Accountant Lead, on a wallet spend, a
    card spend or an ordinary expense: `expense_decision.approves_paid_bill_at_once`, #1643, #1818), so the dialog
    also asks for the bill's total, base and GST (required) and supplier name and GSTIN (optional).

    Example: `{"doctype": "Non Project Expenses", "expense": "NPE-0042"}` -> `{"approves_bill_at_once": true}`.
    """
    user = _require_uploader()
    if doctype not in EXPENSE_DOCTYPES:
        frappe.throw(f"{doctype} is not an expense ledger.")
    return {"approves_bill_at_once": approves_paid_bill_at_once(frappe.get_doc(doctype, expense), user)}


@frappe.whitelist(methods=["POST"])
def set_paid_expense_invoice(
    doctype: str,
    expense: str,
    invoice_attachment: str,
    invoice_ref: str,
    invoice_date: str,
    invoice_amount: str | None = None,
    invoice_base_amount: str | None = None,
    invoice_gst_amount: str | None = None,
    supplier_name: str | None = None,
    supplier_gstin: str | None = None,
    bill_count: int = 1,
) -> dict:
    """Set the invoice of Paid expense `expense` (`doctype`: Project Expenses or Non Project Expenses),
    replacing any it had. `invoice_attachment` is the File URL already on it, or one the caller just uploaded
    (unattached). All three are required; the date may not be after today.

    When the new bill is approved at once (`get_paid_invoice_form`), `invoice_amount` (the total),
    `invoice_base_amount` and `invoice_gst_amount` are required too (GST may be 0) and `supplier_name` and
    `supplier_gstin` are kept; otherwise they are not used. `bill_count` is how many picked files the dialog joined
    into the file: two or more make its bill Not checked at once, never read.

    Example: `{"doctype": "Non Project Expenses", "expense": "NPE-0042", "invoice_attachment":
    "/private/files/bill.pdf", "invoice_ref": "INV-77", "invoice_date": "2026-10-30", "invoice_amount": 1180,
    "invoice_base_amount": 1000, "invoice_gst_amount": 180}` -> `{"name": "NPE-0042"}`.
    """
    user = _require_uploader()
    details = {
        "invoice_amount": invoice_amount,
        "invoice_base_amount": invoice_base_amount,
        "invoice_gst_amount": invoice_gst_amount,
        "supplier_name": supplier_name,
        "supplier_gstin": supplier_gstin,
    }
    save_paid_invoice(doctype, expense, invoice_attachment, invoice_ref, invoice_date, user, details, bill_count)
    frappe.db.commit()
    return {"name": expense}
