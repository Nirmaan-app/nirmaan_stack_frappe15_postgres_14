# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""What an Expense bill holds beside its total: the supplier name, supplier GSTIN, base and GST (#1814, spec #1812,
GLOSSARY *Expense bill*).

DB tests: `DEVENV test --module nirmaan_stack.api.expenses.test_expense_bill_details`. A bill is attached in the
Credit Card tab and read through the replaced reader (`expense_bills.reading.read_bill`), so no test touches the
network; then an approver approves it in Pending Approval. The supplier and GSTINs are made up.
"""

import unittest
from datetime import date
from decimal import Decimal

import frappe

from nirmaan_stack.api.expenses.expense_bill_approval import (
    approve_expense_bill,
    get_pending_expense_bills,
    read_expense_bill_again,
)
from nirmaan_stack.api.expenses.expense_bill_fixture import OTHER_SUPPLIER_GSTIN, SUPPLIER_GSTIN
from nirmaan_stack.api.expenses.paid_invoice import set_paid_expense_invoice
from nirmaan_stack.api.expenses.test_expense_bills import NPE, CardBillCase, FakeReader, bills_of, run_reading
from nirmaan_stack.api.expenses.test_paid_expense_bill import TYPED_DATE, ReplaceOnPaymentDone
from nirmaan_stack.api.outflow_import.test_skip_row import ACCOUNTANT, ACCOUNTANT_LEAD
from nirmaan_stack.services.expense_bills import BILL_DOCTYPE as BILL
from nirmaan_stack.services.expense_bills.bill_check import BillRead, ReadFailed
from nirmaan_stack.services.expense_bills.reading import bill_read_from_entities

SUPPLIER = "Test Kumbh Hardware Mart"
GSTIN = SUPPLIER_GSTIN  # a fixture GSTIN, so the Expense Vendor a Matched read creates is purged
OTHER_GSTIN = OTHER_SUPPLIER_GSTIN

#: The statement line is 1180: a bill read at 1180 is Matched, at 1250 Mismatched.
MATCHED_READ = BillRead(
    Decimal("1180.00"), "INV-1", date(2026, 9, 9),
    supplier_name=SUPPLIER, supplier_gstin=GSTIN, base=Decimal("1000.00"), gst=Decimal("180.00"),
)
MISMATCHED_READ = BillRead(
    Decimal("1250.00"), "INV-9", date(2026, 9, 9),
    supplier_name=SUPPLIER, supplier_gstin=GSTIN, base=Decimal("1059.32"), gst=Decimal("190.68"),
)

DETAIL_FIELDS = ["invoice_amount", "invoice_base_amount", "invoice_gst_amount", "supplier_name", "supplier_gstin"]
READ_FIELDS = ["read_total", "read_base_amount", "read_gst_amount", "read_supplier_name", "read_supplier_gstin"]


def details_of(bill: str, fields: list[str]) -> tuple:
    row = frappe.db.get_value(BILL, bill, fields, as_dict=True)
    return tuple(float(row[f]) if isinstance(row[f], (int, float, Decimal)) else row[f] for f in fields)


class TestTheReaderFillsTheBill(CardBillCase):
    def test_a_matched_bill_nobody_typed_takes_the_read_supplier_gstin_base_and_gst(self):
        _, bill = self._attach()

        run_reading(bill, FakeReader(MATCHED_READ))

        self.assertEqual(details_of(bill, READ_FIELDS), (1180.0, 1000.0, 180.0, SUPPLIER, GSTIN))
        self.assertEqual(details_of(bill, DETAIL_FIELDS), (1180.0, 1000.0, 180.0, SUPPLIER, GSTIN))

    def test_a_mismatched_bill_keeps_what_was_read_apart_and_fills_nothing_of_its_own(self):
        _, bill = self._attach()

        run_reading(bill, FakeReader(MISMATCHED_READ))

        self.assertEqual(details_of(bill, READ_FIELDS), (1250.0, 1059.32, 190.68, SUPPLIER, GSTIN))
        self.assertEqual(details_of(bill, DETAIL_FIELDS), (0.0, 0.0, 0.0, None, None))


def _entity(kind: str, value: str) -> dict:
    return {"type": kind, "mention_text": value, "normalized_text": value, "confidence": 1.0}


class TestWhatTheReaderReads(unittest.TestCase):
    """The shared invoice reader's entities as an Expense bill reads them; the GST is derived as the PO invoice
    autofill derives it."""

    def test_cgst_and_sgst_lines_give_the_gst_beside_the_supplier_gstin_and_base(self):
        read = bill_read_from_entities([
            _entity("total_amount", "1,180.00"), _entity("invoice_id", "INV-1"), _entity("supplier_name", SUPPLIER),
            _entity("supplier_gstin", GSTIN), _entity("net_amount", "1000"), _entity("cgst_amount", "90"),
            _entity("sgst_amount", "90"),
        ])

        self.assertEqual(
            (read.total, read.supplier_name, read.supplier_gstin, read.base, read.gst),
            (Decimal("1180.00"), SUPPLIER, GSTIN, Decimal("1000.00"), Decimal("180.00")),
        )

    def test_an_unsure_gst_is_no_read(self):
        # Only CGST: the autofill leaves the GST blank, and so does the bill.
        read = bill_read_from_entities([_entity("net_amount", "1000"), _entity("cgst_amount", "90")])

        self.assertEqual((read.base, read.gst, read.split), (Decimal("1000.00"), None, None))

    def test_a_bill_whose_printed_gst_lines_are_all_0_has_a_gst_of_0(self):
        read = bill_read_from_entities([_entity("net_amount", "500"), _entity("igst_amount", "0")])

        self.assertEqual(read.split, (Decimal("500.00"), Decimal("0.00")))


class TestAutoApproval(CardBillCase):
    def test_a_matched_upload_with_base_and_gst_read_is_auto_approved(self):
        _, bill = self._attach()

        run_reading(bill, FakeReader(MATCHED_READ))

        self.assertEqual(frappe.db.get_value(BILL, bill, ["status", "auto_approved"]), ("Approved", 1))

    def test_a_matched_upload_with_no_gst_read_waits_in_pending_approval_with_its_base_unfilled(self):
        _, bill = self._attach()

        run_reading(bill, FakeReader(BillRead(Decimal("1180.00"), "INV-1", supplier_name=SUPPLIER, base=Decimal("1000"))))

        self.assertEqual(frappe.db.get_value(BILL, bill, ["bill_check", "status"]), ("Matched", "Pending"))
        # Base and GST go together: a base read without its GST is not kept.
        self.assertEqual(
            details_of(bill, ["invoice_base_amount", "invoice_gst_amount", "read_base_amount"]), (0.0, 0.0, 0.0)
        )
        listed = self._as(self.users.make(ACCOUNTANT), get_pending_expense_bills, "card")
        self.assertIn(bill, {r["name"] for r in listed})

    def test_a_matched_upload_left_pending_writes_nothing_to_the_expense_until_a_person_approves_it(self):
        """As before spec #1812: only a bill the system approves fills its Expense's number and date; one left
        Pending waits for the person, whose Approve writes them (#1812 review)."""
        _, bill = self._attach()

        run_reading(bill, FakeReader(BillRead(Decimal("1180.00"), "INV-1", date(2026, 9, 9), supplier_name=SUPPLIER)))

        self.assertEqual(frappe.db.get_value(BILL, bill, ["bill_check", "status", "invoice_no"]),
                         ("Matched", "Pending", "INV-1"))
        self.assertEqual(frappe.db.get_value(NPE, self.spend, ["invoice_ref", "invoice_date"]), (None, None))

        self._as(self.users.make(ACCOUNTANT), approve_expense_bill, bill, invoice_amount="1180",
                 invoice_base_amount="1000", invoice_gst_amount="180")

        self.assertEqual(frappe.db.get_value(NPE, self.spend, ["invoice_ref", "invoice_date"]),
                         ("INV-1", date(2026, 9, 9)))


class TestApproveNeedsTheTotalBaseAndGst(CardBillCase):
    """A Mismatched bill waits; its Approve form starts from what was read, and the approver gives the figures."""

    def setUp(self):
        super().setUp()
        _, self.bill = self._attach()
        run_reading(self.bill, FakeReader(MISMATCHED_READ))
        self.accountant = self.users.make(ACCOUNTANT)

    def _approve(self, **values):
        return self._as(self.accountant, approve_expense_bill, self.bill, **values)

    def test_the_approve_form_starts_from_the_read_total_supplier_gstin_base_and_gst(self):
        row = {r["name"]: r for r in self._as(self.accountant, get_pending_expense_bills, "card")}[self.bill]

        self.assertEqual(
            tuple(float(row[f]) if f.startswith("invoice_") else row[f] for f in DETAIL_FIELDS),
            (1250.0, 1059.32, 190.68, SUPPLIER, GSTIN),
        )

    def test_approve_is_refused_without_the_total_the_base_or_the_gst(self):
        given = {"invoice_amount": "1250", "invoice_base_amount": "1059.32", "invoice_gst_amount": "190.68"}
        for missing in given:
            with self.subTest(missing=missing), self.assertRaises(frappe.ValidationError):
                self._approve(**{**given, missing: ""})
        with self.assertRaises(frappe.ValidationError):
            self._approve(invoice_amount="1250", invoice_base_amount="0", invoice_gst_amount="0")

        self.assertEqual(frappe.db.get_value(BILL, self.bill, "status"), "Pending")

    def test_approve_is_refused_for_a_total_base_or_gst_that_is_not_a_number_or_is_negative(self):
        given = {"invoice_amount": "1250", "invoice_base_amount": "1059.32", "invoice_gst_amount": "190.68"}
        for field in given:
            for bad in ("NaN", "nan", "-190.68"):
                with self.subTest(field=field, value=bad), self.assertRaises(frappe.ValidationError):
                    self._approve(**{**given, field: bad})

        self.assertEqual(frappe.db.get_value(BILL, self.bill, "status"), "Pending")

    def test_a_gst_of_0_and_no_supplier_gstin_are_approved_and_the_approvers_figures_kept(self):
        self._approve(
            invoice_amount="1250", invoice_base_amount="1250", invoice_gst_amount="0",
            supplier_name=" Test Lakeside Tea Stall ", supplier_gstin="",
        )

        self.assertEqual(frappe.db.get_value(BILL, self.bill, "status"), "Approved")
        self.assertEqual(details_of(self.bill, DETAIL_FIELDS), (1250.0, 1250.0, 0.0, "Test Lakeside Tea Stall", None))
        # What was read stays apart.
        self.assertEqual(details_of(self.bill, READ_FIELDS), (1250.0, 1059.32, 190.68, SUPPLIER, GSTIN))


class TestALaterReadNeverOverwritesTheApprover(CardBillCase):
    def test_a_not_read_bill_approved_then_read_again_keeps_the_approvers_figures(self):
        _, bill = self._attach()
        run_reading(bill, FakeReader(ReadFailed("The reader timed out.")))
        self._as(
            self.users.make(ACCOUNTANT), approve_expense_bill, bill, invoice_amount="1180",
            invoice_base_amount="1000", invoice_gst_amount="180", supplier_name="Typed Supplier",
            supplier_gstin=OTHER_GSTIN,
        )
        # Read again (#1645) reaches a Not read bill a person approved.
        self._as(self.users.make(ACCOUNTANT_LEAD), read_expense_bill_again, bill)

        run_reading(bill, FakeReader(BillRead(
            Decimal("1180.00"), supplier_name=SUPPLIER, supplier_gstin=GSTIN, base=Decimal("900"), gst=Decimal("280"),
        )))

        self.assertEqual(frappe.db.get_value(BILL, bill, ["bill_check", "status"]), ("Matched", "Approved"))
        self.assertEqual(details_of(bill, DETAIL_FIELDS), (1180.0, 1000.0, 180.0, "Typed Supplier", OTHER_GSTIN))
        self.assertEqual(details_of(bill, ["read_base_amount", "read_gst_amount"]), (900.0, 280.0))


class TestPaymentDoneApprovesAtOnceWithTheFigures(ReplaceOnPaymentDone, CardBillCase):
    """An Admin or Accountant Lead's new bill on a paid spend is approved at once in their name (#1643), so its
    dialog asks for the total, base and GST."""

    def test_an_approvers_new_bill_is_refused_without_the_total_base_and_gst(self):
        lead = self.users.make(ACCOUNTANT_LEAD)
        url = self._upload(lead)

        with self.assertRaises(frappe.ValidationError):
            self._as(lead, set_paid_expense_invoice, NPE, self.spend, url, "TYPED-77", TYPED_DATE,
                     invoice_amount="1180", invoice_base_amount="1000")

        self.assertEqual(bills_of(NPE, self.spend), [])
        self.assertNotEqual(frappe.db.get_value(NPE, self.spend, "invoice_attachment"), url)

    def test_an_approvers_new_bill_carries_the_figures_they_gave(self):
        lead = self.users.make(ACCOUNTANT_LEAD)
        url = self._upload(lead)

        self._as(lead, set_paid_expense_invoice, NPE, self.spend, url, "TYPED-77", TYPED_DATE,
                 invoice_amount="1180", invoice_base_amount="1000", invoice_gst_amount="180",
                 supplier_name=SUPPLIER, supplier_gstin=GSTIN)

        bill = bills_of(NPE, self.spend)[-1]
        self.assertEqual((bill.status, bill.approved_by), ("Approved", lead))
        self.assertEqual(details_of(bill.name, DETAIL_FIELDS), (1180.0, 1000.0, 180.0, SUPPLIER, GSTIN))

    def test_an_accountants_new_bill_waits_and_needs_no_figures(self):
        accountant = self.users.make(ACCOUNTANT)

        self._replace(accountant, NPE, self.spend)

        self.assertEqual(bills_of(NPE, self.spend)[-1].status, "Pending")
