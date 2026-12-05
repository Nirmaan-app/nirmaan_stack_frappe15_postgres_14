# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""Test helpers for every suite that attaches a bill to a wallet spend or a card spend (#1639): the queue captured,
never reached, and the Expense bills purged. A bill URL of real length is `cloud_file_fixture.cloud_url` (#1678)."""

from unittest.mock import patch

import frappe

from nirmaan_stack.api.outflow_import.test_card_import import purge_records
from nirmaan_stack.services.expense_bills import BILL_DOCTYPE
from nirmaan_stack.services.vendor_types import EXPENSE_VENDOR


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
    bills = (
        frappe.get_all(BILL_DOCTYPE, filters={"expense": ["in", expenses]}, fields=["name", "vendor"]) if expenses else []
    )
    if bills:
        purge_records(BILL_DOCTYPE, [b.name for b in bills])
        purge_bill_vendors({b.vendor for b in bills if b.vendor})


#: The made-up supplier GSTINs (correct check digits, held by no real business) the bill suites read or approve. A
#: Matched reading of one creates an Expense Vendor (spec #1812, #1819), and `purge_bill_vendors` removes only those.
#: A suite that reads a bill with a new GSTIN adds it here, or its Expense Vendor is left behind. The verify walks use
#: other GSTINs, so an Expense Vendor a walk leaves in the env never holds one of these.
SUPPLIER_GSTIN = "29AAACZ4321Q1ZS"
OTHER_SUPPLIER_GSTIN = "27AABCY9876K1ZE"
REQUEST_SUPPLIER_GSTIN = "29ABCDE1234F1ZW"
FIXTURE_GSTINS = (SUPPLIER_GSTIN, OTHER_SUPPLIER_GSTIN, REQUEST_SUPPLIER_GSTIN)


def purge_bill_vendors(vendors: set[str]) -> None:
    """The Vendors among `vendors` (the ones the purged bills linked) that this suite's readings created: Expense
    Vendors holding one of `FIXTURE_GSTINS` that no Expense bill links any more. Nothing else is touched: no ordinary
    Vendor, and no Expense Vendor of any other GSTIN (a walk's, another task's). Rolls back first; raw (such a Vendor
    has no categories, Payee or address), committed, and a failure rolled back and reported (`purge_records`)."""
    frappe.db.rollback()
    if not vendors:
        return
    made_here = frappe.get_all(
        "Vendors",
        filters={"name": ["in", list(vendors)], "vendor_type": EXPENSE_VENDOR, "vendor_gst": ["in", FIXTURE_GSTINS]},
        pluck="name",
    )
    purge_records("Vendors", [name for name in made_here if not frappe.db.exists(BILL_DOCTYPE, {"vendor": name})])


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
