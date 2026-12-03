# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""Details missing: the approved bills that lack their total, base or GST, and Confirm (#1816, spec #1812,
GLOSSARY *Details missing*).

Seam 1 of the spec: bills arrive through the Cashbook import job (approved on arrival, #1755) with the bill download
and the reader replaced, then All Invoices -> Cashbook lists them filtered by Details missing, and an Accountant
confirms one. The supplier and GSTIN are made up.

Run: DEVENV test --module nirmaan_stack.api.expenses.test_details_missing
"""

import json
from decimal import Decimal

import frappe

from nirmaan_stack.api.expenses.all_expense_bills import get_all_expense_bills
from nirmaan_stack.api.expenses.cashbook_invoices import attach_cashbook_invoice
from nirmaan_stack.api.expenses.expense_bill_approval import confirm_expense_bill, get_expense_bill_to_confirm
from nirmaan_stack.api.expenses.expense_bill_fixture import SUPPLIER_GSTIN
from nirmaan_stack.api.expenses.test_expense_bill_approval import _as
from nirmaan_stack.api.expenses.test_expense_bill_details import DETAIL_FIELDS, details_of
from nirmaan_stack.api.expenses.test_expense_bills import FakeReader, bills_of, run_reading
from nirmaan_stack.api.outflow_import.test_cashbook_bills import NO_LINK, ONE_LINK, CashbookBillsCase
from nirmaan_stack.api.outflow_import.test_cashbook_expense_bills import _line_amount
from nirmaan_stack.api.outflow_import.test_skip_row import ACCOUNTANT, ACCOUNTANT_LEAD, ADMIN, OUTSIDER, _Users
from nirmaan_stack.cloud_file_fixture import cloud_url
from nirmaan_stack.services.expense_bills import BILL_DOCTYPE as BILL
from nirmaan_stack.services.expense_bills.bill_check import BillRead
from nirmaan_stack.services.role_profiles import DEVELOPER_PROFILE

SUPPLIER = "Test Pashupati Paint Depot"
GSTIN = SUPPLIER_GSTIN  # a fixture GSTIN, so the Expense Vendor a Matched read creates is purged


class DetailsMissingCase(CashbookBillsCase):
    """The Cashbook import ran: its bills are approved on arrival, waiting to be read."""

    def setUp(self):
        super().setUp()
        self.users = _Users()
        self.addCleanup(self.users.purge)
        self._run()
        self.accountant = self.users.make(ACCOUNTANT)
        self.expense = self._expense(ONE_LINK)
        (bill,) = bills_of(self.expense.doctype, self.expense.name)
        self.bill = bill.name

    def _read(self, **read):
        run_reading(self.bill, FakeReader(BillRead(**read)))

    def _missing(self, user=None) -> set[str]:
        """The bills All Invoices -> Cashbook lists under the Details missing filter."""
        page = _as(
            user or self.accountant, get_all_expense_bills, doctype=BILL,
            filters=json.dumps([["kind", "=", "cashbook"], ["details_missing", "=", "1"]]), limit_page_length=500,
        )
        return {r["name"] for r in page["data"]}


class TestWhichBillsAreDetailsMissing(DetailsMissingCase):
    def test_an_import_bill_read_mismatched_has_no_total_base_or_gst_and_is_listed(self):
        self._read(total=_line_amount(self.expense) + 50, invoice_no="IMP-1")

        self.assertEqual(frappe.db.get_value(BILL, self.bill, "status"), "Approved")
        self.assertIn(self.bill, self._missing())

    def test_an_import_bill_read_matched_with_its_base_and_gst_is_complete_and_not_listed(self):
        self._read(total=_line_amount(self.expense), supplier_name=SUPPLIER, supplier_gstin=GSTIN,
                   base=_line_amount(self.expense) - 18, gst=Decimal("18.00"))

        self.assertNotIn(self.bill, self._missing())

    def test_a_gst_of_0_beside_a_base_is_a_real_value_and_not_listed(self):
        self._read(total=_line_amount(self.expense), base=_line_amount(self.expense), gst=Decimal("0"))

        self.assertNotIn(self.bill, self._missing())

    def test_an_import_bill_read_matched_without_base_and_gst_is_listed(self):
        self._read(total=_line_amount(self.expense), supplier_name=SUPPLIER)

        self.assertEqual(float(frappe.db.get_value(BILL, self.bill, "invoice_amount")), float(_line_amount(self.expense)))
        self.assertIn(self.bill, self._missing())

    def test_a_bill_waiting_for_approval_is_not_listed_however_little_it_holds(self):
        waiting = self._expense(NO_LINK)
        _as(self.accountant, attach_cashbook_invoice, waiting.name, waiting.doctype, cloud_url("person-upload.pdf"))
        (upload,) = bills_of(waiting.doctype, waiting.name)
        run_reading(upload.name, FakeReader(BillRead(total=_line_amount(waiting) + 50)))

        self.assertEqual(frappe.db.get_value(BILL, upload.name, "status"), "Pending")
        self.assertNotIn(upload.name, self._missing())

    def test_a_replaced_bill_is_not_listed(self):
        self._read(total=_line_amount(self.expense) + 50)
        # As a newer bill leaves it (a replace on Payment Done): history, not the bill that counts.
        frappe.db.set_value(BILL, self.bill, "is_latest", 0)
        frappe.db.commit()

        self.assertNotIn(self.bill, self._missing())


#: What the Accountant types in the Confirm view.
CONFIRMED = {
    "invoice_amount": "1180", "invoice_base_amount": "1000", "invoice_gst_amount": "180",
    "supplier_name": SUPPLIER, "supplier_gstin": GSTIN,
}
DECISION = ["status", "auto_approved", "approved_by", "approved_on"]


class TestConfirm(DetailsMissingCase):
    def setUp(self):
        super().setUp()
        self._read(total=_line_amount(self.expense) + 50, invoice_no="IMP-1")

    def test_confirm_saves_the_values_and_the_bill_leaves_the_list_still_approved_by_the_system(self):
        decision = frappe.db.get_value(BILL, self.bill, DECISION)

        _as(self.accountant, confirm_expense_bill, self.bill, **CONFIRMED)

        self.assertEqual(details_of(self.bill, DETAIL_FIELDS), (1180.0, 1000.0, 180.0, SUPPLIER, GSTIN))
        self.assertEqual(frappe.db.get_value(BILL, self.bill, DECISION), decision)
        self.assertEqual(decision[:3], ("Approved", 1, "System"))
        self.assertNotIn(self.bill, self._missing())

    def test_the_confirm_view_shows_the_file_and_starts_from_what_was_read(self):
        frappe.db.set_value(BILL, self.bill, {"read_supplier_name": SUPPLIER, "read_supplier_gstin": GSTIN,
                                              "read_base_amount": 1059.32, "read_gst_amount": 190.68})
        frappe.db.commit()

        view = _as(self.accountant, get_expense_bill_to_confirm, self.bill)

        self.assertEqual(view["bill_file"], frappe.db.get_value(BILL, self.bill, "bill_file"))
        self.assertEqual(
            (float(view["invoice_amount"]), float(view["invoice_base_amount"]), float(view["invoice_gst_amount"]),
             view["supplier_name"], view["supplier_gstin"]),
            (float(_line_amount(self.expense) + 50), 1059.32, 190.68, SUPPLIER, GSTIN),
        )

    def test_confirm_is_refused_without_base_and_gst_and_the_bill_stays_listed(self):
        with self.assertRaises(frappe.ValidationError):
            _as(self.accountant, confirm_expense_bill, self.bill, **{**CONFIRMED, "invoice_base_amount": "",
                                                                     "invoice_gst_amount": ""})

        self.assertIn(self.bill, self._missing())

    def test_confirm_takes_a_gst_of_0_and_no_gstin(self):
        _as(self.accountant, confirm_expense_bill, self.bill, invoice_amount="500", invoice_base_amount="500",
            invoice_gst_amount="0", supplier_name="", supplier_gstin="")

        self.assertEqual(details_of(self.bill, DETAIL_FIELDS), (500.0, 500.0, 0.0, None, None))
        self.assertNotIn(self.bill, self._missing())

    def test_a_bill_not_in_details_missing_cannot_be_confirmed(self):
        _as(self.accountant, confirm_expense_bill, self.bill, **CONFIRMED)

        with self.assertRaises(frappe.ValidationError) as refused:
            _as(self.accountant, confirm_expense_bill, self.bill, **{**CONFIRMED, "invoice_amount": "999"})

        self.assertIn("not in Details missing", str(refused.exception))
        self.assertEqual(details_of(self.bill, ["invoice_amount"]), (1180.0,))

    def test_only_an_admin_or_an_accountant_can_confirm(self):
        for profile in (ACCOUNTANT_LEAD, ADMIN, DEVELOPER_PROFILE):
            with self.subTest(profile):
                _as(self.users.make(profile), get_expense_bill_to_confirm, self.bill)
        for fn, args in ((confirm_expense_bill, CONFIRMED), (get_expense_bill_to_confirm, {})):
            with self.subTest(fn.__name__), self.assertRaises(frappe.PermissionError):
                _as(self.users.make(OUTSIDER), fn, self.bill, **args)

        self.assertIn(self.bill, self._missing())
