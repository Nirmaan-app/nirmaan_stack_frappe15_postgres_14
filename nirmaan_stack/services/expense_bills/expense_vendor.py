# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""A paid Project Expense takes its bill's Vendor (spec #1812 stories 54-57, #1823).

* `take_bill_vendor(bill)`: when an Expense bill's Vendor is set (`vendor_by_gstin.put_vendor`, the one place, so
  every path: the reader, approve and confirm, the auto-link of waiting bills, the backfill), and the bill is its
  Expense's latest, not Rejected, and the Expense is a Project Expense that is paid (`PAID_STATUSES`) with no vendor,
  the Expense takes the Vendor and `vendor_from_bill` records that a bill set it. A bill re-matched to another
  Vendor or to none (Approve, Confirm, #1820) moves a vendor it set with it.
* `take_vendor_on_paid(expense)`: the other way round (owner ruling 2026-12-04, the state reading of story 54). A
  Project Expense that a save makes paid, by any path (Mark as Paid or Mark as Done, a bank line, a cheque, an
  import), with no vendor takes its latest bill's Vendor unless that bill is Rejected, flagged the same way. Run
  from the Project Expenses `on_update` (`integrations/controllers/expense_bills.on_project_expense_update`): every
  status change of an Expense is a document save (`expense_decision`, `expense_bank_links`, the cheque and import
  writers), none raw. Only on the move into paid, so a person who later clears a paid Expense's vendor keeps it
  cleared.
* `reread_bill_vendor(expense)`: a caller that holds the Expense and saves it after setting its bill's Vendor
  (Approve) first takes what the bill wrote, so its save does not write the old vendor back.
* `drop_bill_vendor(expense)`: rejecting the bill or a new bill replacing it clears a vendor a bill set, and only that.
* `keep_bill_vendor` / `release_bill_vendor`: the Project Expense's own save (`ProjectExpenses.validate`). A person who
  picks another vendor (or clears it) makes it theirs (the flag clears); a save from a copy read before a bill set
  the vendor never saw it, and keeps it.

A vendor a person picked is never touched. An unpaid Expense is never given a Vendor by a bill, so the pay-to rule
(`payees.pay_to.fill_from_vendor`: a vendor change refills the pay-to account) never fires from a bill; on a paid one
that rule copies nothing anyway. Non Project Expenses hold no vendor (spec #1812 Out of Scope).

⚠️ EVERY WRITE HERE IS RAW, `modified` untouched. A caller may hold the Expense, read before, and save it after (approval,
`reading.record_check`): a document-layer save here would make that save fail its timestamp check. The raw write
skips the Expense's hooks, which is correct: none derives anything from `vendor` (the cashflow hold, the bank-line
rules, the request status and notifications read amount and status), and the pay-to fill is the one rule a bill must
not run. The caller locks the Expense before the bill (THE ONE LOCK ORDER, the package docstring), as the UPDATE
here locks the Expense row; `take_vendor_on_paid` runs inside the Expense's own save, which already holds that lock,
and only reads the bill.
"""

from __future__ import annotations

import frappe

from nirmaan_stack.services.expense_bills import BILL_DOCTYPE, REJECTED
from nirmaan_stack.services.payees.rules import PAID_STATUSES

PROJECT_EXPENSES = "Project Expenses"
FLAG = "vendor_from_bill"


def take_bill_vendor(bill) -> None:
    """Bill `bill`'s Vendor onto its Expense when it is a paid Project Expense with no vendor, or with one a bill set
    (the bill moved to another Vendor); a vendor a bill set is cleared when the bill now has none (the module
    docstring). A person's vendor stays. Raw: see the module docstring."""
    if not (
        bill.doctype == BILL_DOCTYPE
        and bill.get("expense_doctype") == PROJECT_EXPENSES
        and bill.get("is_latest")
        and bill.get("status") != REJECTED
    ):
        return
    if not bill.get("vendor"):
        frappe.db.sql(
            f"""UPDATE "tab{PROJECT_EXPENSES}" SET vendor = NULL, {FLAG} = 0 WHERE name = %s AND {FLAG} = 1""",
            (bill.expense,),
        )
        return
    frappe.db.sql(
        f"""UPDATE "tab{PROJECT_EXPENSES}" SET vendor = %s, {FLAG} = 1
            WHERE name = %s AND (COALESCE(vendor, '') = '' OR {FLAG} = 1) AND status IN %s""",
        (bill.vendor, bill.expense, tuple(PAID_STATUSES)),
    )


def take_vendor_on_paid(expense) -> None:
    """Project Expense `expense`, just saved: when this save made it paid and it has no vendor, it takes its latest
    bill's Vendor unless that bill is Rejected, and `vendor_from_bill` records that a bill set it (the module
    docstring). Raw, and mirrored onto `expense`, which the caller may save again."""
    if expense.doctype != PROJECT_EXPENSES or expense.get("vendor") or expense.get("status") not in PAID_STATUSES:
        return
    before = expense.get_doc_before_save()
    if before is not None and before.get("status") in PAID_STATUSES:
        return
    vendor = frappe.db.get_value(
        BILL_DOCTYPE,
        {"expense_doctype": PROJECT_EXPENSES, "expense": expense.name, "is_latest": 1, "status": ["!=", REJECTED]},
        "vendor",
    )
    if not vendor:
        return
    frappe.db.sql(
        f"""UPDATE "tab{PROJECT_EXPENSES}" SET vendor = %s, {FLAG} = 1 WHERE name = %s AND COALESCE(vendor, '') = ''""",
        (vendor, expense.name),
    )
    expense.vendor = vendor
    expense.set(FLAG, 1)


def reread_bill_vendor(expense) -> None:
    """Expense `expense` (held by the caller, read before its bill's Vendor was set) takes the vendor and flag its
    bill wrote since, so the caller's save keeps them (`ProjectExpenses.validate` would otherwise read the old vendor
    as a person's pick)."""
    if expense.doctype != PROJECT_EXPENSES:
        return
    vendor, flag = frappe.db.get_value(PROJECT_EXPENSES, expense.name, ["vendor", FLAG])
    expense.vendor = vendor
    expense.set(FLAG, flag)


def drop_bill_vendor(expense) -> None:
    """Clear Expense `expense`'s vendor when a bill set it: its bill was rejected or replaced. A person's vendor
    stays. Written raw (the module docstring) and mirrored onto `expense`, which the caller may still save."""
    if expense.doctype != PROJECT_EXPENSES:
        return
    frappe.db.sql(
        f"""UPDATE "tab{PROJECT_EXPENSES}" SET vendor = NULL, {FLAG} = 0 WHERE name = %s AND {FLAG} = 1""",
        (expense.name,),
    )
    if expense.get(FLAG):
        expense.vendor = None
        expense.set(FLAG, 0)


def keep_bill_vendor(doc) -> None:
    """`ProjectExpenses.validate`, before `guard_hand_save`: a save from a copy of Project Expense `doc` read before a
    bill set its vendor (it holds no vendor and no flag) keeps that vendor, so a system save that never saw it does
    not undo it, and a person's save is not refused for a field they never changed."""
    from nirmaan_stack.services.vendor_by_gstin import put_vendor

    before = doc.get_doc_before_save()
    if before is None or not before.get(FLAG) or doc.get(FLAG) or doc.get("vendor"):
        return
    put_vendor(doc, before.vendor)
    doc.set(FLAG, 1)


def release_bill_vendor(doc) -> None:
    """`ProjectExpenses.validate`, after `guard_hand_save`: a vendor a bill set that this save changes (a person
    picked another, or cleared it) is the person's from now on."""
    before = doc.get_doc_before_save()
    if before is not None and doc.get(FLAG) and (doc.get("vendor") or None) != (before.get("vendor") or None):
        doc.set(FLAG, 0)
