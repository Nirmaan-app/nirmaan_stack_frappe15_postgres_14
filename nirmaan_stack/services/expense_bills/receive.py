# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""THE ONE ENTRY POINT for a bill landing on an Expense (#1639, spec #1637, ADR-0045): a wallet spend, a card spend,
or since #1818 (spec #1812) an ordinary expense, paid by bank. A card or wallet refund and a Porter expense take no
Expense bill (`takes_expense_bill`).

`receive_bill` mirrors the file (and any number and date a person typed) onto the Expense, records the Expense
bill as Checking -- the previous one of that Expense stays as history, no longer latest -- and queues its reading
(`expense_bills.reading`) for after the commit. A file merged from several bills (the Cashbook import's, #1641) is
recorded Not checked at once, its total the line amount, and is never read. It never refuses a bill and never waits for the reading
(GLOSSARY *Bill check*: a Bill check never stops a bill from being attached).

Every code path that writes `invoice_attachment` on an Expense that takes a bill must come through here;
`services/expense_bills/test_bill_writers.py` proves it, and names every other writer of the field with its reason.
"""

from __future__ import annotations

from decimal import Decimal

import frappe
from frappe.utils import now_datetime

from nirmaan_stack.services.card_invoices import is_card_spend, is_cashbook_spend
from nirmaan_stack.services.expense_bills import APPROVED, BILL_DOCTYPE, PENDING
from nirmaan_stack.services.expense_bills.bill_check import CHECKING, ReadFailed, check_bill, money
from nirmaan_stack.services.expense_bills.bill_details import BillDetails, put_details
from nirmaan_stack.services.expense_bills.expense_vendor import drop_bill_vendor
from nirmaan_stack.services.expense_bills.reading import (
    Reading,
    queue_reading,
    reading_stopped,
    record_check,
    system_approval,
)
from nirmaan_stack.services.outflow_import.expense_links import list_expense_lines


def is_wallet_or_card_spend(doc) -> bool:
    """Is Expense `doc` a wallet spend or a card spend, whose bill is compared with its statement line? A card refund
    (#1673) or a wallet refund (#1709) is neither: it needs no bill (`card_invoices`)."""
    return is_cashbook_spend(doc.get("cashbook_batch"), doc.get("amount")) or is_card_spend(
        doc.get("credit_card_statement"), doc.get("amount")
    )


def takes_expense_bill(doc) -> bool:
    """Does an invoice put on Expense `doc` become an Expense bill (GLOSSARY *Expense bill*, #1818)? Every Expense's
    does, but a card or wallet refund's (it needs no bill: it carries the statement or the Cashbook marker at minus its
    amount) and a Porter expense's (its invoice is the shared Porter Invoice, spec #1812 story 53)."""
    if doc.get("porter_order"):
        return False
    refund = doc.get("cashbook_batch") or doc.get("credit_card_statement")
    return not refund or is_wallet_or_card_spend(doc)


def receive_bill(
    doc,
    file_url: str,
    invoice_ref: str | None,
    invoice_date: str | None,
    user: str,
    bill_count: int = 1,
    *,
    approve: bool = False,
    details: BillDetails | None = None,
    system_approve: bool = False,
    file_stays: bool = False,
    uploaded_by: str | None = None,
) -> str:
    """File `file_url` as Expense `doc`'s bill (`doc` read `FOR UPDATE` by the caller) and record it; returns the
    Expense bill's name. Saves `doc` through the document layer (its `doc_events` run). Never commits: the caller
    does, and the reading is queued only once that commit lands.

    `bill_count` is how many bills the file holds. Two or more (one PDF merged from a line's bill links) give the
    verdict's Not checked straight away: its total is the line amount, no number or date, Pending, and no reading
    is queued (a merged file gives one guessed total, spec #1637 story 6).

    The typed `invoice_ref` and `invoice_date` go on the Expense and on the bill alike (`invoice_no`, `invoice_date`);
    a Matched reading later fills only what is still empty (`reading.record_check`).

    `approve`: the bill is approved at once in `user`'s name (an approver replacing a paid Expense's bill on Payment
    Done, #1643), with the total, base, GST and supplier they gave (`details`, required with it, spec #1812). Its Bill
    check still runs and is recorded, and never replaces that number, date or `details`.

    `system_approve`: the bill is approved at once by the system (auto-approved, `approved_by` "System"), as the
    Cashbook import's copy of a wallet bill is (#1755, spec #1753): only `cashbook_bills._attach_invoice` passes it.
    Its Bill check still runs and records its verdict, remark and read figures, and a Matched one still fills the
    number and date as on a Pending bill (`reading.record_check`).

    `uploaded_by` is who attached the file when that is not `user` (an Expense Request's raiser, whose bill its
    approver approves, #1818); `user` by default.

    `file_stays` keeps the file's one `File` where it is (an open Collect payment's bill stored on its line before
    #1708 stays there; `patches/v3_0/create_open_collect_payment_expenses`): the URL is
    written after the save, raw, so Frappe's attach-on-save hook mints no `File` on the Expense sharing its stored
    object (an undo deletes an Expense with every File attached to it, and the cloud app deletes the object by its
    key). The Expense bill never gets a `File` row of its own: `bill_file` is a plain URL (Small Text, not Attach,
    which alone makes Frappe mint one; a text column, since the cloud storage app's URLs run up to 270 characters),
    so the one `File` stays the Expense's (or the line's).
    """
    url = file_url.strip()
    if not file_stays:
        doc.invoice_attachment = url
    doc.invoice_ref = (invoice_ref or "").strip() or None
    doc.invoice_date = invoice_date or None
    doc.save(ignore_permissions=True)
    if file_stays:
        # Raw, after the save: see the docstring. Nothing is derived from `invoice_attachment`, so no hook is owed.
        frappe.db.set_value(doc.doctype, doc.name, "invoice_attachment", url, update_modified=False)
        doc.invoice_attachment = url

    line, line_amount = (
        statement_line_of(doc.doctype, doc.name, doc.amount) if is_wallet_or_card_spend(doc) else (None, money(doc.amount))
    )
    retire_bills(doc.doctype, doc.name)
    # The bill this one replaces no longer counts: a Project Expense vendor it set goes with it (#1823).
    drop_bill_vendor(doc)
    merged = Reading(ReadFailed("A merged file is not read.")) if bill_count > 1 else None
    verdict = check_bill(merged.read, line_amount, bill_count) if merged is not None else None
    bill = frappe.get_doc(
        {
            "doctype": BILL_DOCTYPE,
            "expense_doctype": doc.doctype,
            "expense": doc.name,
            "is_latest": 1,
            "bill_file": url,
            "uploaded_by": uploaded_by or user,
            "status": PENDING,
            "statement_line": line,
            "line_amount": float(line_amount),
            "bill_check": verdict.result if verdict else CHECKING,
            "invoice_no": doc.invoice_ref,
            "invoice_date": doc.invoice_date,
        }
    )
    if approve:
        if details is None:
            raise ValueError("A bill approved at once needs its total, base and GST.")
        put_details(bill, details)
        bill.update({"status": APPROVED, "approved_by": user, "approved_on": now_datetime()})
    elif system_approve:
        bill.update(system_approval())
    bill.insert(ignore_permissions=True)
    if verdict is None:
        queue_reading(bill.name)
    else:
        record_check(bill.name, merged, verdict)
    return bill.name


INVOICE_FIELDS = ("invoice_date", "invoice_ref", "invoice_attachment")


def put_invoice(
    doc, invoice: dict, user: str, *, approve: bool = False, details: BillDetails | None = None, bill_count: int = 1
) -> str | None:
    """Put `invoice` on Expense `doc` (read `FOR UPDATE` by the caller) and save it elevated: the one way a person's
    invoice reaches an Expense (#1818: Mark as Paid, the Payment Done upload, the raiser adding it later, the edit
    dialogs). Returns the new Expense bill's name, or None when no bill landed.

    `invoice` holds any of `INVOICE_FIELDS`: a field given replaces the stored one, a blank one clears it, a field
    left out keeps it. A new file on an Expense that takes a bill (`takes_expense_bill`) is filed by `receive_bill` as
    its Expense bill, with `approve`, `details` and `bill_count` as there (a dialog's files joined into one PDF send
    their count, owner 2026-12-05); anything else (the number or date alone, a cleared file, a
    refund's or Porter expense's file) is written as given. A cleared file retires the Expense's bills
    (`retire_removed_invoice`). Never commits."""
    for field in INVOICE_FIELDS:
        if field in invoice:
            value = invoice[field]
            invoice = {**invoice, field: (value.strip() if isinstance(value, str) else value) or None}
    if "invoice_ref" in invoice:
        doc.invoice_ref = invoice["invoice_ref"]
    if "invoice_date" in invoice:
        doc.invoice_date = invoice["invoice_date"]
    new_file = invoice.get("invoice_attachment")
    if new_file and new_file != (doc.invoice_attachment or "") and takes_expense_bill(doc):
        return receive_bill(
            doc, new_file, doc.invoice_ref, doc.invoice_date, user, bill_count, approve=approve, details=details
        )
    removed = "invoice_attachment" in invoice and not new_file and bool(doc.invoice_attachment)
    if "invoice_attachment" in invoice:
        doc.invoice_attachment = new_file
    doc.save(ignore_permissions=True)
    if removed:
        retire_removed_invoice(doc)
    return None


def retire_removed_invoice(doc) -> None:
    """Expense `doc`'s invoice file was removed (an edit dialog's Remove, any cleared file; saved by the caller): on
    an Expense that takes an Expense bill, its bills become history (`retire_bills`), as when a new bill replaces
    them, so none waits in Pending Approval or counts for an Expense with no invoice; a Project Expense vendor a bill
    set goes with them (#1823). Never commits."""
    if not takes_expense_bill(doc):
        return
    retire_bills(doc.doctype, doc.name)
    drop_bill_vendor(doc)


def retire_bills(doctype: str, expense: str) -> None:
    """Every Expense bill of Expense `expense` becomes history (`is_latest` 0): a new bill is landing, or the
    Expense is being deleted (an Unreconcile's undo, or any other delete; `integrations/controllers/expense_bills.on_trash`).
    A deleted Expense's bills are never deleted, and every queue and list joins the Expense, so they leave them all."""
    # Raw: `Expense Bill` has no doc_events, and `is_latest` is a history marker nothing is derived from.
    frappe.db.sql(
        f"""UPDATE "tab{BILL_DOCTYPE}" SET is_latest = 0
            WHERE expense_doctype = %s AND expense = %s AND is_latest = 1""",
        (doctype, expense),
    )


def bill_being_read(doctype: str, expense: str, *, for_update: bool = False) -> bool:
    """Is a reading under way on a bill of Expense `expense`: Checking and claimed by its reader (`read_claimed_at`
    set, `reading.claim`), and not stopped (`reading.reading_stopped`)? That reader holds the expense's name and writes
    its verdict there, so the expense must not be replaced under it (Move, #1757). A reading that stopped never comes
    back, so it holds nothing.

    `for_update` locks every bill of the expense first, as `reading.claim` locks the bill it claims: a claim then
    either committed before this read, and is seen, or waits for the caller's commit."""
    rows = frappe.db.sql(
        f"""SELECT bill_check, read_claimed_at FROM "tab{BILL_DOCTYPE}"
            WHERE expense_doctype = %s AND expense = %s{" FOR UPDATE" if for_update else ""}""",
        (doctype, expense),
        as_dict=True,
    )
    return any(
        row.bill_check == CHECKING and row.read_claimed_at and not reading_stopped(row.bill_check, row.read_claimed_at)
        for row in rows
    )


def move_bills(old_doctype: str, old: str, new_doctype: str, new: str) -> None:
    """Every Expense bill of Expense `old`, latest and history, becomes Expense `new`'s as it is: its Bill check, its
    approval and its `is_latest` unchanged (Move, #1757, spec #1753 stories 18-19). Run BEFORE `old` is removed, so
    its `on_trash` (`retire_bills`) finds none to retire. A bill's file is a plain URL (`bill_file`); the expense's
    one `File` follows with the expense's own attachments.

    The Bill check stays true: it compared the bill with its statement line (`statement_line`, `line_amount`), and a
    Move keeps both.
    """
    # Raw: `Expense Bill` has no doc_events, and nothing is derived from which expense holds a bill.
    frappe.db.sql(
        f"""UPDATE "tab{BILL_DOCTYPE}" SET expense_doctype = %s, expense = %s
            WHERE expense_doctype = %s AND expense = %s""",
        (new_doctype, new, old_doctype, old),
    )


def statement_line_of(doctype: str, expense: str, expense_amount) -> tuple[str | None, Decimal]:
    """The statement line that recorded a wallet spend or a card spend and that line's amount, read through the one
    live-link read (`outflow_import.expense_links.list_expense_lines`). An ordinary expense's bill is never compared
    with a line (bank lines that settle it may be many, ADR-0027): `receive_bill` compares it with its own amount.

    A wallet spend or a card spend is made from exactly one line, its amount equal to the line's at creation, so its
    one line is the one. Should it carry several, the latest is taken. An Expense with no line (none is expected),
    or whose line was deleted, is compared against its own amount, with no line named.
    """
    lines = [line for line in list_expense_lines(doctype, expense) if line.line_amount is not None]
    if lines:
        return lines[-1].import_row, money(lines[-1].line_amount)
    return None, money(expense_amount)
