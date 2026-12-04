# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""A Porter Invoice links its Vendor by its Porter GSTIN (#1822, spec #1812 stories 51-53, ADR-0056).

    devenv.sh test --module nirmaan_stack.api.outflow_import.test_porter_invoice_vendor

Seam 2, the Porter invoice check: each test uploads the synthetic statement through the real endpoint and runs
the validation job as the queue would (`test_porter_validation`, Gemini and the download faked), then reads which
Vendor each Porter Invoice links and which Vendors exist. The last class goes on to Create (`test_porter_create`)
and asserts that no Porter expense gets an Expense bill.

The shared fixture's Porter GSTINs fail the check digit, so no other Porter suite makes a Vendor. Here three
invoices are given made-up GSTINs with a correct check digit, new each run:

    29SS27A0900001  -> FIRST   (PORTERTEST LOGISTICS PRIVATE LIMITED)
    29SM27A0900003  -> FIRST   (PORTERTEST MARKETING PRIVATE LIMITED): one GSTIN, two invoices
    24SS27A0900002  -> SECOND  (PORTERTEST LOGISTICS PRIVATE LIMITED)
    36SM27A0900004  keeps the fixture's GSTIN, whose check digit is wrong

⚠️ Each test removes exactly the Vendors holding its own two GSTINs (they are new each run, so nothing else holds
them), besides what the Porter suites' own purges remove.
"""

import random
import string
from unittest.mock import patch

import frappe

from nirmaan_stack.api.expenses.expense_edit import save_expense_edit
from nirmaan_stack.api.outflow_import import porter as porter_api
from nirmaan_stack.api.outflow_import import porter_validation
from nirmaan_stack.api.outflow_import import test_porter_validation
from nirmaan_stack.api.outflow_import.test_card_import import purge_records
from nirmaan_stack.api.outflow_import.test_porter_create import PorterCreateCase
from nirmaan_stack.api.outflow_import.test_porter_import import INVOICE_DOCTYPE, _fresh_fixture
from nirmaan_stack.api.outflow_import.test_porter_validation import PorterValidationCase
from nirmaan_stack.cloud_file_fixture import cloud_url
from nirmaan_stack.services.expense_bills import BILL_DOCTYPE as EXPENSE_BILL
from nirmaan_stack.services.vendor_gstin import gstin_check_digit
from nirmaan_stack.services.vendor_types import EXPENSE_VENDOR

LOGISTICS = "PORTERTEST LOGISTICS PRIVATE LIMITED"


def _made_up_gstin(state: str) -> str:
    """A GSTIN no one holds, with a correct check digit: state code, a made-up PAN, entity 1, Z."""
    letters = "".join(random.choices(string.ascii_uppercase, k=3))
    digits = "".join(random.choices(string.digits, k=4))
    base = f"{state}ZQ{letters}{digits}X1Z"
    return base + gstin_check_digit(base)


def vendors_holding(gstin: str) -> list[dict]:
    return frappe.get_all(
        "Vendors", filters={"vendor_gst": gstin}, fields=["name", "vendor_name", "vendor_type"], order_by="creation"
    )


class PorterVendorCase(PorterValidationCase):
    """The validation case, its statement carrying this run's two made-up Porter GSTINs."""

    def setUp(self):
        self.first = _made_up_gstin("29")
        self.second = _made_up_gstin("24")
        self.addCleanup(self._purge_vendors)
        with patch.object(test_porter_validation, "_fresh_fixture", self._fixture):
            super().setUp()

    def _fixture(self):
        content, numbers = _fresh_fixture()
        text = (
            content.decode()
            .replace("29AAATP0000A1Z1", self.first)
            .replace("29AAATQ1111B1Z2", self.first)
            .replace("24AAATP0000A1Z7", self.second)
        )
        return text.encode(), numbers

    def _purge_vendors(self):
        frappe.db.rollback()
        # Raw: an Expense Vendor has no categories, Payee or address.
        purge_records("Vendors", [v.name for g in (self.first, self.second) for v in vendors_holding(g)])

    def _vendor_of(self, old_number: str):
        return self._invoice(old_number).vendor


class TestAPorterInvoiceLinksItsVendor(PorterVendorCase):
    def test_an_unknown_porter_gstin_creates_one_expense_vendor_named_as_the_statement_bills(self):
        self._run_job()

        [vendor] = vendors_holding(self.second)
        self.assertEqual((vendor.vendor_type, vendor.vendor_name), (EXPENSE_VENDOR, LOGISTICS))
        self.assertEqual(self._vendor_of("24SS27A0900002"), vendor.name)

    def test_a_porter_gstin_a_vendor_already_holds_links_that_vendor_and_creates_none(self):
        held = frappe.get_doc({
            "doctype": "Vendors", "vendor_name": "Test Swiftcart Movers", "vendor_type": "Service",
            "vendor_gst": self.second, "vendor_category": {"categories": []},
        }).insert(ignore_permissions=True).name
        frappe.db.commit()

        self._run_job()

        self.assertEqual([v.name for v in vendors_holding(self.second)], [held])
        self.assertEqual(self._vendor_of("24SS27A0900002"), held)

    def test_two_invoices_of_one_gstin_link_one_vendor(self):
        self._run_job()

        [vendor] = vendors_holding(self.first)
        self.assertEqual(vendor.vendor_type, EXPENSE_VENDOR)
        self.assertEqual(self._vendor_of("29SS27A0900001"), vendor.name)
        self.assertEqual(self._vendor_of("29SM27A0900003"), vendor.name)

    def test_different_gstins_give_different_vendors(self):
        self._run_job()

        first, second = self._vendor_of("29SS27A0900001"), self._vendor_of("24SS27A0900002")
        self.assertTrue(first and second)
        self.assertNotEqual(first, second)

    def test_a_gstin_with_a_wrong_check_digit_links_no_vendor_and_the_invoice_still_passes(self):
        self._run_job()

        invoice = self._invoice("36SM27A0900004")
        self.assertIsNone(invoice.vendor)
        self.assertEqual(vendors_holding(invoice.porter_gstin), [])
        self.assertEqual(invoice.validation_status, "Passed")

    def test_a_vendor_that_cannot_be_found_or_created_leaves_the_invoice_without_one_and_the_check_goes_on(self):
        """The check does not depend on the Vendor (#1812 review): its failure is logged, the invoice has none."""

        def refuse(*args, **kwargs):
            raise frappe.ValidationError("Test: the Vendor could not be saved")

        with patch.object(porter_validation, "resolve_vendor", refuse):
            self._run_job()

        invoice = self._invoice("24SS27A0900002")
        self.assertEqual((invoice.validation_status, invoice.vendor), ("Passed", None))
        self.assertEqual(vendors_holding(self.second), [])

    def test_a_failed_invoice_links_its_vendor_and_a_retry_keeps_the_one_vendor(self):
        name = self.numbers["24SS27A0900002"]
        reply = self.replies[name]
        reply["net_amount"] += 500  # the PDF disagrees with the statement
        self._run_job()
        self.assertEqual(self._invoice("24SS27A0900002").validation_status, "Failed")
        vendor = self._vendor_of("24SS27A0900002")
        self.assertTrue(vendor)

        reply["net_amount"] -= 500  # Porter corrected its PDF
        with patch.object(frappe, "enqueue"):
            porter_api.retry_porter_invoice(name)
        self._run_job()

        self.assertEqual(self._invoice("24SS27A0900002").validation_status, "Passed")
        self.assertEqual([v.name for v in vendors_holding(self.second)], [vendor])
        self.assertEqual(self._vendor_of("24SS27A0900002"), vendor)


class TestNoPorterExpenseGetsAnExpenseBill(PorterVendorCase, PorterCreateCase):
    """Story 53: one Porter Invoice is never counted once per order. Its expenses share its PDF and no Expense bill."""

    def setUp(self):
        super().setUp()
        self._validate()
        self._press_create()
        self._run_create()

    def _bills(self, expense) -> list:
        return frappe.get_all(EXPENSE_BILL, filters={"expense_doctype": expense.doctype, "expense": expense.name})

    def test_created_porter_expenses_carry_the_invoice_pdf_and_no_expense_bill(self):
        expenses = self._expenses()
        self.assertTrue(expenses)
        for expense in expenses:
            self.assertTrue(expense.invoice_attachment, expense.name)
            self.assertEqual(self._bills(expense), [], expense.name)

    def test_an_invoice_uploaded_in_the_edit_dialog_lands_no_expense_bill(self):
        expense = self._expense_of("004")
        url = cloud_url("porter-reupload.pdf")

        save_expense_edit(expense.doctype, expense.name, {"invoice_attachment": url})

        self.assertEqual(frappe.db.get_value(expense.doctype, expense.name, "invoice_attachment"), url)
        self.assertEqual(self._bills(expense), [])
