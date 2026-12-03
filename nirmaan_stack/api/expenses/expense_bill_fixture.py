# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""Test helpers for every suite that attaches a bill to a wallet spend or a card spend (#1639): the queue captured,
never reached, and the Expense bills purged. A bill URL of real length is `cloud_file_fixture.cloud_url` (#1678)."""

from unittest.mock import patch

import frappe

from nirmaan_stack.api.outflow_import.test_card_import import purge_records
from nirmaan_stack.services.expense_bills import BILL_DOCTYPE


def capture_jobs(case) -> list:
    """Replace `frappe.enqueue` for the rest of `case`'s test with a recorder: [(method, kwargs)].

    ⚠️ THE QUEUE IS SHARED WITH THE MAIN BENCH: a real enqueue would hand this test's bill to its worker."""
    jobs = []
    patcher = patch.object(frappe, "enqueue", side_effect=lambda method, **kw: jobs.append((method, kw)))
    patcher.start()
    case.addCleanup(patcher.stop)
    return jobs


def purge_expense_bills(expenses: list[str]) -> None:
    """Every Expense bill of these Expenses, with its Version rows (a bill owns no File row: its `bill_file` is the
    Expense's own file's URL). Rolls back first (a test may leave the transaction aborted); raw, committed, and a
    failure rolled back and reported (`purge_records`)."""
    frappe.db.rollback()
    bills = frappe.get_all(BILL_DOCTYPE, filters={"expense": ["in", expenses]}, pluck="name") if expenses else []
    if bills:
        purge_records(BILL_DOCTYPE, bills)


#: An approver's figures for a bill: the total, base and GST an approval that approves a bill at once requires (spec
#: #1812, #1814). Passing them where no bill is approved at once changes nothing.
APPROVER_FIGURES = {"invoice_amount": "1180", "invoice_base_amount": "1000", "invoice_gst_amount": "180"}


def purge_request_bills(case, request_filters: dict) -> None:
    """For the rest of `case`'s test: capture the queue (`capture_jobs`), and after it purge the Expense bills of the
    Expenses made from the Expense Requests `request_filters` finds. An Expense Request's invoice becomes its Expense's
    bill (#1818), and a deleted Expense keeps its bills, so a suite that deletes the Expenses purges them first."""
    capture_jobs(case)

    def purge():
        frappe.db.rollback()
        requests = frappe.get_all("Expense Request", filters=request_filters, pluck="name")
        expenses = [
            name
            for doctype in ("Project Expenses", "Non Project Expenses")
            for name in (frappe.get_all(doctype, filters={"request_id": ["in", requests]}, pluck="name") if requests else [])
        ]
        purge_expense_bills(expenses)

    case.addCleanup(purge)
