# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""Request Payment in Cheque mode: the payment and its new one-line Cheque, in one request (#1414).

Both PO / Work Order request endpoints (`project_payments.create_project_payment` and
`create_payment_request_for_service`) call these three steps, in this order:

1. `cheque_header` -- the cheque the dialog sends (read off its photo), or None for Online.
2. `refuse_unless_cheque_can_be_made` -- BEFORE `pay.insert()`. A Project Payment's `after_insert`
   commits (its notifications), so once the payment is inserted a refusal can no longer take it back.
   A bank + cheque number already recorded raises `DuplicateChequeError`. On a Work Order,
   `refuse_unless_wo_cheque_matches` too: the cheque is written for what the request leaves the vendor after
   TDS (ADR-0035 Amendment D). Then `expect_new_cheque` on the new payment: without it the payment's
   `validate` refuses a Cheque-mode insert that no cheque lists (#1552).
3. `put_on_new_cheque` -- after the insert: the cheques service makes the Cheque and puts the payment
   on it. Should that still fail (another user recorded the same number in between), the payment is
   withdrawn, so no Cheque payment is left without its Cheque.

The endpoint then commits and runs the usual cheque move: a payment born Approved goes on to
Reconciliation Pending.
"""

import frappe
from frappe import _

from nirmaan_stack.services import cheque_payments
from nirmaan_stack.services.cheques.payment_rules import (
    CHEQUE_AMOUNT_FLAG,
    CHEQUE_FOLLOWS_FLAG,
    wo_cheque_amount_problem,
)
from nirmaan_stack.services.cheques.rules import WORK_ORDER_DOCTYPE, ChequeHeader, parse_header
from nirmaan_stack.services.payment_tds import BORNE_BY_VENDOR
from nirmaan_stack.services.tds_forecast import forecast, request_amount_as_stored

#: The Cheque's tick for a cheque that pays a Credit PO term (`mark_credit_payment_cheque`).
CREDIT_PAYMENT_CHEQUE_FIELD = "credit_payment_cheque"
from nirmaan_stack.services.cheques.writer import (
    CHEQUES,
    CHEQUES_CHANGED_EVENT,
    DuplicateChequeError,
    create_payment_cheque,
    payment_cheque_problem,
)

def cheque_header(source: dict, *, vendor: str) -> ChequeHeader | None:
    """The cheque a request names, made out to the PO / Work Order's `vendor`; None for Online.

    `source` carries `mode_of_payment`, `bank`, `bank_name`, `cheque_no`, `cheque_date`,
    `cheque_amount` (what the cheque is written for) and `cheque_attachment` (the photo's file URL).
    """
    if (source.get("mode_of_payment") or "").strip() != cheque_payments.MODE_CHEQUE:
        return None
    return parse_header({
        "bank": source.get("bank"),
        "bank_name": source.get("bank_name"),
        "cheque_no": source.get("cheque_no"),
        "cheque_date": source.get("cheque_date"),
        "amount": source.get("cheque_amount"),
        "vendor": vendor,
        "attachment": source.get("cheque_attachment"),
    })


def refuse_unless_cheque_can_be_made(header: ChequeHeader | None) -> None:
    """Throw now if the Cheque could not be made: no photo, a missing field, or a bank + number
    already recorded (`DuplicateChequeError`). Call it before the payment is inserted."""
    if header is None:
        return
    problem, existing = payment_cheque_problem(header)
    if existing:
        frappe.throw(_(problem), DuplicateChequeError, title=_("Cheque Already Exists"))
    if problem:
        frappe.throw(_(problem))


def refuse_unless_wo_cheque_matches(
    src, amount, gst_payment: bool, header: ChequeHeader | None, *, tds_by_company: bool = False
) -> bool:
    """Throw unless a Work Order cheque is written for what the request leaves the vendor (ADR-0035
    Amendment D, rule 1): `amount` less the TDS approval would withhold today, or the whole amount when the
    company bears it, the vendor has no rate, or it is a GST payment. Nothing for Online or a PO. Call it
    before the payment is inserted.

    `tds_by_company`: the requester chose that the company bears a TDS the vendor would otherwise bear, so
    the cheque is written for the whole amount; approval then records the tax as Company-borne (rule 2,
    `tds_forecast.cheque_figures`). Without it a whole-amount cheque is refused, so the company never pays a
    vendor's TDS because a figure was typed wrong. Returns True when that choice took effect (the vendor
    would have borne the TDS), for the caller's comment; False otherwise.

    The figure is the dialog's "Write the cheque for" (`api/payments/tds_forecast.forecast_work_order_tds`):
    the same `tds_forecast.forecast` on the amount as the request will store it. A cheque for the whole
    amount must equal it exactly (the stored amount is whole rupees); one for the net, within ₹2.
    """
    if header is None or src.doctype != WORK_ORDER_DOCTYPE:
        return False
    stored = request_amount_as_stored(amount)
    expected = forecast(WORK_ORDER_DOCTYPE, src.name, src.vendor, stored, gst_payment=gst_payment)
    company_chosen = bool(tds_by_company and expected and expected["borne_by"] == BORNE_BY_VENDOR)
    vendor_gets = stored if company_chosen or not expected else expected["vendor_gets"]
    problem = wo_cheque_amount_problem(header.amount, vendor_gets, whole=vendor_gets == stored)
    if problem:
        frappe.throw(_(problem), title=_("Cheque amount"))
    return company_chosen


def expect_new_cheque(pay, header: ChequeHeader | None) -> None:
    """Mark the not-yet-inserted payment `pay` as getting its new Cheque right after the insert
    (`put_on_new_cheque`), which is what lets its `validate` take a Cheque-mode payment no cheque lists yet
    (`payment_rules.CHEQUE_FOLLOWS_FLAG`), and carry the cheque's amount, from which a Work Order payment born
    Approved has its TDS withheld before the Cheque exists (`payment_rules.CHEQUE_AMOUNT_FLAG`). Nothing for
    Online."""
    if header is not None:
        pay.flags[CHEQUE_FOLLOWS_FLAG] = True
        pay.flags[CHEQUE_AMOUNT_FLAG] = header.amount


def put_on_new_cheque(payment_name: str, header: ChequeHeader | None) -> str | None:
    """Make the one-line Cheque for the just-inserted payment and return its name (None for Online).

    Commits nothing on success. On failure the request is rolled back and the payment, which its
    `after_insert` may already have committed, is deleted; then the error is raised again.
    """
    if header is None:
        return None
    try:
        cheque = create_payment_cheque(header, payment_name, user=frappe.session.user).name
    except Exception:
        frappe.db.rollback()
        _withdraw(payment_name)
        raise
    frappe.publish_realtime(CHEQUES_CHANGED_EVENT, {"cheque": cheque}, after_commit=True)
    return cheque


def mark_credit_payment_cheque(cheque: str) -> None:
    """Tick `Cheques.credit_payment_cheque` on the Cheque just made for a Credit PO term's payment (owner,
    2026-10-31), before or after the term's due date. A label for the Cheque Tracker only: nothing keys on it,
    so `set_value` firing no hook is correct. The Credit Payments tabs read the payment's mode instead, which
    also holds for credit cheques made before the field."""
    frappe.db.set_value(CHEQUES, cheque, CREDIT_PAYMENT_CHEQUE_FIELD, 1, update_modified=False)


def _withdraw(payment_name: str) -> None:
    """Delete a payment whose Cheque could not be made. Its `on_trash` puts a PO term back and
    removes any TDS row, as for any deleted payment. Never raises over the original error."""
    try:
        if frappe.db.exists("Project Payments", payment_name):
            frappe.delete_doc("Project Payments", payment_name, ignore_permissions=True, force=True)
            frappe.db.commit()
    except Exception:
        frappe.db.rollback()
        frappe.log_error(
            title=f"Cheque payment left without its Cheque ({payment_name})",
            message=frappe.get_traceback(),
        )
