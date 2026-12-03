# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""A person confirms the Vendor (#1820, spec #1812, GLOSSARY *Vendor not confirmed*, ADR-0056): Approve and Confirm
re-match the bill by the GSTIN the person gave, and a Vendor that comes to hold a GSTIN links the bills waiting with
it.

DB tests: `DEVENV test --module nirmaan_stack.api.expenses.test_vendor_confirmed`. A bill is attached in the Credit
Card tab, or arrives through the Cashbook import, and is read through the replaced reader, so no test touches the
network. The suppliers and GSTINs are made up; each GSTIN has a correct check digit.
"""

import json

import frappe

from nirmaan_stack.api.expenses.all_expense_bills import get_all_expense_bills
from nirmaan_stack.api.expenses.expense_bill_approval import (
    approve_expense_bill,
    confirm_expense_bill,
    get_expense_bill_to_confirm,
    read_expense_bill_again,
)
from nirmaan_stack.api.expenses.expense_bill_fixture import APPROVER_FIGURES
from nirmaan_stack.api.expenses.test_bill_vendor import (
    KNOWN_GSTIN,
    NEW_GSTIN,
    BillVendorCase,
    matched_read,
    mismatched_read,
    vendors_holding,
)
from nirmaan_stack.api.expenses.cashbook_invoices import attach_cashbook_invoice
from nirmaan_stack.api.expenses.test_details_missing import GSTIN, SUPPLIER, DetailsMissingCase
from nirmaan_stack.api.expenses.test_expense_bill_approval import _as
from nirmaan_stack.api.expenses.test_expense_bills import FakeReader, bills_of, run_reading
from nirmaan_stack.api.outflow_import.test_card_import import purge_records
from nirmaan_stack.api.outflow_import.test_cashbook_bills import NO_LINK
from nirmaan_stack.api.outflow_import.test_cashbook_expense_bills import _line_amount
from nirmaan_stack.api.outflow_import.test_skip_row import ACCOUNTANT_LEAD
from nirmaan_stack.cloud_file_fixture import cloud_url
from nirmaan_stack.services.expense_bills import BILL_DOCTYPE as BILL
from nirmaan_stack.services.expense_bills.bill_check import BillRead, ReadFailed

APPROVED_SUPPLIER = "Test Kaveri Hardware Mart"


class ApproverCase(BillVendorCase):
    def setUp(self):
        super().setUp()
        self.lead = self.users.make(ACCOUNTANT_LEAD)

    def _approve(self, bill: str, gstin: str, supplier: str = APPROVED_SUPPLIER) -> None:
        self._as(self.lead, approve_expense_bill, bill, **APPROVER_FIGURES, supplier_name=supplier,
                 supplier_gstin=gstin)


class TestApproveReMatchesByTheApproversGstin(ApproverCase):
    def test_a_bill_read_onto_one_vendor_moves_to_the_expense_vendor_the_approvers_gstin_creates(self):
        misread = self._vendor(KNOWN_GSTIN)
        bill = self._read(mismatched_read(KNOWN_GSTIN))
        self.assertEqual(frappe.db.get_value(BILL, bill, "vendor"), misread)

        self._approve(bill, NEW_GSTIN.lower())

        (created,) = vendors_holding(NEW_GSTIN)
        self.assertEqual((created.vendor_name, created.vendor_type), (APPROVED_SUPPLIER, "Expense Vendor"))
        self.assertEqual(frappe.db.get_value(BILL, bill, "vendor"), created.name)

    def test_approve_links_the_vendor_that_holds_the_approvers_gstin(self):
        held = self._vendor(KNOWN_GSTIN)
        bill = self._read(mismatched_read(NEW_GSTIN))
        self.assertIsNone(frappe.db.get_value(BILL, bill, "vendor"))

        self._approve(bill, KNOWN_GSTIN)

        self.assertEqual(frappe.db.get_value(BILL, bill, "vendor"), held)
        self.assertEqual(vendors_holding(NEW_GSTIN), [])

    def test_an_approver_who_leaves_the_gstin_blank_leaves_the_bill_with_no_vendor(self):
        self._vendor(KNOWN_GSTIN)
        bill = self._read(mismatched_read(KNOWN_GSTIN))

        self._approve(bill, "")

        self.assertIsNone(frappe.db.get_value(BILL, bill, "vendor"))

    def test_a_reading_after_the_approval_never_links_the_gstin_it_read(self):
        self._vendor(KNOWN_GSTIN)
        bill = self._read(ReadFailed("The file is blurred."))
        self._approve(bill, "")
        self._as(self.users.make(ACCOUNTANT_LEAD), read_expense_bill_again, bill)

        run_reading(bill, FakeReader(matched_read(KNOWN_GSTIN)))

        self.assertEqual(frappe.db.get_value(BILL, bill, ["status", "read_supplier_gstin", "vendor"]),
                         ("Approved", KNOWN_GSTIN, None))


#: What the Accountant types in the Confirm view of a Cashbook import bill.
CONFIRMED = {"invoice_amount": "1180", "invoice_base_amount": "1000", "invoice_gst_amount": "180"}


class VendorNotConfirmedCase(DetailsMissingCase):
    """A Cashbook import bill, approved on arrival, read Mismatched: no reading of it is trusted."""

    def _row(self) -> dict:
        page = _as(
            self.accountant, get_all_expense_bills, doctype=BILL,
            filters=json.dumps([["kind", "=", "cashbook"], ["expense", "=", self.expense.name]]), limit_page_length=5,
        )
        (row,) = [r for r in page["data"] if r["name"] == self.bill]
        return row

    def _read_mismatched(self, gstin: str | None) -> None:
        self._read(total=_line_amount(self.expense) + 50, supplier_name=SUPPLIER, supplier_gstin=gstin)


class TestVendorNotConfirmed(VendorNotConfirmedCase):
    def test_an_import_bill_not_matched_with_a_gstin_shows_in_details_missing_as_vendor_not_confirmed(self):
        self._read_mismatched(GSTIN)

        self.assertIn(self.bill, self._missing())
        self.assertEqual(self._row()["vendor_not_confirmed"], 1)
        view = _as(self.accountant, get_expense_bill_to_confirm, self.bill)
        self.assertEqual((view["supplier_gstin"], view["vendor"], view["vendor_not_confirmed"]), (GSTIN, None, 1))

    def test_a_bill_with_no_gstin_never_shows_as_vendor_not_confirmed(self):
        self._read_mismatched(None)

        self.assertIn(self.bill, self._missing())  # its base and GST are missing
        self.assertEqual(self._row()["vendor_not_confirmed"], 0)

    def test_a_bill_a_person_gave_a_gstin_no_vendor_holds_and_no_name_is_listed_for_its_vendor_alone(self):
        self._read_mismatched(None)
        _as(self.accountant, confirm_expense_bill, self.bill, **CONFIRMED, supplier_name="", supplier_gstin="")
        self.assertNotIn(self.bill, self._missing())
        # As an approver on Pending Approval leaves it: a GSTIN no Vendor holds and no name, so no Vendor.
        frappe.db.set_value(BILL, self.bill, "supplier_gstin", GSTIN)
        frappe.db.commit()

        row = self._row()
        self.assertIn(self.bill, self._missing())
        self.assertEqual((row["details_missing"], row["vendor_not_confirmed"]), (1, 1))


class TestConfirmLinksOrCreatesTheVendor(VendorNotConfirmedCase):
    def setUp(self):
        super().setUp()
        self._read_mismatched(GSTIN)

    def test_confirm_creates_the_expense_vendor_and_the_bill_leaves_the_list(self):
        _as(self.accountant, confirm_expense_bill, self.bill, **CONFIRMED, supplier_name=SUPPLIER,
            supplier_gstin=GSTIN)

        (created,) = vendors_holding(GSTIN)
        self.assertEqual((created.vendor_name, created.vendor_type), (SUPPLIER, "Expense Vendor"))
        self.assertEqual(frappe.db.get_value(BILL, self.bill, "vendor"), created.name)
        self.assertEqual((self._row()["vendor"], self._row()["vendor_name"]), (created.name, SUPPLIER))
        self.assertNotIn(self.bill, self._missing())

    def test_confirm_links_the_vendor_that_holds_the_gstin(self):
        held = frappe.get_doc({
            "doctype": "Vendors", "vendor_name": "Test Pashupati Traders", "vendor_type": "Material",
            "vendor_gst": GSTIN, "vendor_category": {"categories": []},
        }).insert(ignore_permissions=True).name
        frappe.db.commit()
        self.addCleanup(lambda: (frappe.db.rollback(), purge_records("Vendors", [held])))

        _as(self.accountant, confirm_expense_bill, self.bill, **CONFIRMED, supplier_name="", supplier_gstin=GSTIN)

        self.assertEqual(frappe.db.get_value(BILL, self.bill, "vendor"), held)
        self.assertEqual(len(vendors_holding(GSTIN)), 1)
        self.assertNotIn(self.bill, self._missing())

    def test_confirm_without_a_supplier_name_for_a_new_gstin_is_refused_and_the_bill_stays_listed(self):
        with self.assertRaises(frappe.ValidationError) as refused:
            _as(self.accountant, confirm_expense_bill, self.bill, **CONFIRMED, supplier_name=" ",
                supplier_gstin=GSTIN)

        self.assertIn("supplier name", str(refused.exception))
        self.assertEqual(vendors_holding(GSTIN), [])
        self.assertIn(self.bill, self._missing())


class TestAVendorThatComesToHoldAGstinLinksTheBillsWaitingWithIt(VendorNotConfirmedCase):
    def setUp(self):
        super().setUp()
        self._read_mismatched(GSTIN)
        self.assertEqual(self._row()["vendor_not_confirmed"], 1)

    def _new_vendor(self, gstin: str | None) -> str:
        name = frappe.get_doc({
            "doctype": "Vendors", "vendor_name": "Test Pashupati Traders", "vendor_type": "Material",
            "vendor_gst": gstin, "vendor_category": {"categories": []},
        }).insert(ignore_permissions=True).name
        frappe.db.commit()
        self.addCleanup(lambda: (frappe.db.rollback(), purge_records("Vendors", [name])))
        return name

    def test_a_new_vendor_with_the_gstin_links_the_waiting_bill(self):
        vendor = self._new_vendor(GSTIN.lower())

        self.assertEqual(frappe.db.get_value(BILL, self.bill, "vendor"), vendor)
        self.assertEqual(self._row()["vendor_not_confirmed"], 0)  # still listed for its base and GST

    def test_a_vendor_whose_gstin_is_edited_to_it_links_the_waiting_bill(self):
        vendor = self._new_vendor(None)
        self.assertIsNone(frappe.db.get_value(BILL, self.bill, "vendor"))

        doc = frappe.get_doc("Vendors", vendor)
        doc.vendor_gst = GSTIN
        doc.save(ignore_permissions=True)
        frappe.db.commit()

        self.assertEqual(frappe.db.get_value(BILL, self.bill, "vendor"), vendor)

    def test_an_expense_vendor_another_bills_approval_creates_links_the_waiting_bill(self):
        other = self._expense(NO_LINK)
        _as(self.accountant, attach_cashbook_invoice, other.name, other.doctype, cloud_url("other-shop.pdf"))
        (upload,) = bills_of(other.doctype, other.name)
        run_reading(upload.name, FakeReader(BillRead(total=_line_amount(other) + 50)))

        _as(self.accountant, approve_expense_bill, upload.name, **CONFIRMED, supplier_name=SUPPLIER,
            supplier_gstin=GSTIN)

        (created,) = vendors_holding(GSTIN)
        self.assertEqual(frappe.db.get_value(BILL, upload.name, "vendor"), created.name)
        self.assertEqual(frappe.db.get_value(BILL, self.bill, "vendor"), created.name)
        self.assertEqual(self._row()["vendor_not_confirmed"], 0)  # still listed for its base and GST

    def test_a_rejected_bill_and_a_replaced_bill_with_the_gstin_stay_unlinked(self):
        """Only a waiting bill links (spec: "every waiting bill with that GSTIN and no Vendor"): one a person
        rejected, or one a newer bill replaced, is a record of what happened and keeps no Vendor."""
        for fields in ({"status": "Rejected"}, {"is_latest": 0}):
            with self.subTest(fields=fields):
                # Planted raw: the bill as a rejection or a replacing bill leaves it, nothing derived from either.
                frappe.db.set_value(BILL, self.bill, fields, update_modified=False)
                frappe.db.commit()

                vendor = self._new_vendor(GSTIN)

                self.assertIsNone(frappe.db.get_value(BILL, self.bill, "vendor"))
                frappe.db.rollback()
                purge_records("Vendors", [vendor])
                frappe.db.set_value(BILL, self.bill, {"status": "Approved", "is_latest": 1}, update_modified=False)
                frappe.db.commit()

    def test_a_bill_a_person_confirmed_with_no_gstin_stays_without_a_vendor(self):
        _as(self.accountant, confirm_expense_bill, self.bill, **CONFIRMED, supplier_name=SUPPLIER, supplier_gstin="")

        self._new_vendor(GSTIN)

        self.assertIsNone(frappe.db.get_value(BILL, self.bill, "vendor"))
