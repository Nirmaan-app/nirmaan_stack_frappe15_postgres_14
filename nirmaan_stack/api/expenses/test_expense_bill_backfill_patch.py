# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""The patch that fills old Expense bills from what the reader already read (#1825, spec #1812 stories 58-60).

DB tests: `DEVENV test --module nirmaan_stack.api.expenses.test_expense_bill_backfill_patch`. Each test seeds bills
shaped as today's (the reader's output stored, the supplier, GSTIN, base, GST and Vendor empty) on Expenses made
here, runs the patch scoped to those bills, and runs it again. The reader and every AI entry point raise, so a
patch that reads a bill afresh fails the test.

⚠️ RUNS AGAINST THE LIVE SITE DATABASE. Every Expense, bill and Vendor of this suite's GSTINs is purged. The
suppliers and GSTINs are made up; each GSTIN has a correct check digit unless its name says otherwise.
"""

import json
import unittest
from unittest.mock import patch

import frappe

from nirmaan_stack.api.expenses.all_expense_bills import get_all_expense_bills
from nirmaan_stack.api.expenses.expense_bill_fixture import capture_jobs, purge_expense_bills
from nirmaan_stack.api.outflow_import.test_card_import import purge_records
from nirmaan_stack.patches.v3_0.backfill_expense_bill_suppliers import backfill_bills
from nirmaan_stack.services.expense_bills import BILL_DOCTYPE as BILL

PE = "Project Expenses"
NPE = "Non Project Expenses"

#: Made-up GSTINs (correct check digits), held by no real business.
NEW_GSTIN = "24QWRTB7315M1ZL"  # no Vendor holds it
HELD_GSTIN = "19QWRTB7315M2ZB"  # an ordinary Vendor of this suite holds it
UNCONFIRMED_GSTIN = "32KPLVN6048D1ZD"  # no Vendor holds it; read on a bill that did not match
PERSON_GSTIN = "07KPLVN6048D3Z4"  # no Vendor holds it; read on a bill a person approved
BAD_GSTIN = NEW_GSTIN[:14] + "X"  # a wrong check digit
GSTINS = (NEW_GSTIN, HELD_GSTIN, UNCONFIRMED_GSTIN, PERSON_GSTIN, BAD_GSTIN)

SUPPLIER = "Test Kesari Hardware"
PERSON = "test-approver-1825@example.com"
APPROVED_ON = "2026-10-02 11:30:00"


def entities(total="1180", supplier=SUPPLIER, gstin=NEW_GSTIN, net="1000", **tax) -> list[dict]:
    """The shared reader's entities for a bill, as a stored reader output holds them. `tax` gives GST lines
    (`cgst_amount=90`, `igst_amount=180`); with none, no GST was read."""
    values = {"total_amount": total, "supplier_name": supplier, "supplier_gstin": gstin, "net_amount": net,
              "invoice_id": "INV-BF-1", "invoice_date": "2026-09-30", **tax}
    return [
        {"type": key, "mention_text": str(value), "normalized_text": str(value), "confidence": 1.0}
        for key, value in values.items()
        if value is not None
    ]


def vendors_holding(gstin: str) -> list[dict]:
    return frappe.get_all(
        "Vendors", filters={"vendor_gst": gstin}, fields=["name", "vendor_name", "vendor_type"], order_by="creation"
    )


def _no_ai(*args, **kwargs):
    raise AssertionError("the backfill called the reader")


class BackfillCase(unittest.TestCase):
    def setUp(self):
        super().setUp()
        frappe.set_user("Administrator")
        self.expenses = {PE: [], NPE: []}
        self.bills = []
        self.assertEqual([v for g in GSTINS for v in vendors_holding(g)], [], "a Vendor is left from an earlier run")
        self.addCleanup(self._purge)
        self.jobs = capture_jobs(self)
        for target in (
            "nirmaan_stack.services.expense_bills.reading.read_bill",
            "nirmaan_stack.services.extraction.extract",
            "nirmaan_stack.services.extraction.gemini.GeminiExtractor.extract",
        ):
            patcher = patch(target, side_effect=_no_ai)
            patcher.start()
            self.addCleanup(patcher.stop)

    def _purge(self):
        frappe.db.rollback()
        frappe.set_user("Administrator")
        purge_expense_bills(self.expenses[PE] + self.expenses[NPE])
        for doctype, names in self.expenses.items():
            purge_records(doctype, names)
        purge_records("Vendors", [v.name for g in GSTINS for v in vendors_holding(g)])

    def _expense(self, doctype=NPE, status="Paid") -> str:
        doc = frappe.get_doc(
            {
                "doctype": doctype,
                "type": frappe.db.get_value("Expense Type", {"project": 1 if doctype == PE else 0}, "name"),
                "status": status,
                "amount": 1180,
                "payment_date": "2026-09-30",
                "description": "Made-up hardware purchase",
            }
        ).insert(ignore_permissions=True)
        self.expenses[doctype].append(doc.name)
        frappe.db.commit()
        return doc.name

    def _bill(self, read: list[dict] | None, *, bill_check="Matched", status="Pending", approved_by=None,
              doctype=NPE, expense=None, **own) -> str:
        """A bill as the reader left it before spec #1812: its output stored, its total, number and date read, and
        no supplier, GSTIN, base, GST or Vendor anywhere. `own` sets what a person typed."""
        expense = expense or self._expense(doctype)
        approval = {}
        if status == "Approved":
            approval = {"approved_by": approved_by, "approved_on": APPROVED_ON,
                        "auto_approved": 1 if approved_by == "System" else 0}
        doc = frappe.get_doc(
            {
                "doctype": BILL,
                "expense_doctype": doctype,
                "expense": expense,
                "is_latest": 1,
                "bill_file": f"/private/files/test-backfill-{frappe.generate_hash(length=8)}.pdf",
                "bill_check": bill_check,
                "line_amount": 1180,
                "read_total": 1180 if read else 0,
                "read_invoice_no": "INV-BF-1" if read else None,
                "reader_output": json.dumps({"entities": read, "line_items": []}) if read is not None else None,
                "status": status,
                **approval,
                **own,
            }
        ).insert(ignore_permissions=True)
        frappe.db.commit()
        self.bills.append(doc.name)
        return doc.name

    def _run(self):
        report = backfill_bills(self.bills)
        frappe.db.commit()
        return report

    def _get(self, bill: str, *fields):
        return frappe.db.get_value(BILL, bill, list(fields))


class TestAMatchedBillNobodyDecidedIsFilledAndCreatesItsVendor(BackfillCase):
    def test_read_and_own_fields_are_filled_and_an_expense_vendor_is_created_without_approving_it(self):
        bill = self._bill(entities(cgst_amount="90", sgst_amount="90"))

        self._run()

        self.assertEqual(
            self._get(bill, "read_supplier_name", "read_supplier_gstin", "read_base_amount", "read_gst_amount"),
            (SUPPLIER, NEW_GSTIN, 1000.0, 180.0),
        )
        self.assertEqual(
            self._get(bill, "supplier_name", "supplier_gstin", "invoice_base_amount", "invoice_gst_amount"),
            (SUPPLIER, NEW_GSTIN, 1000.0, 180.0),
        )
        (created,) = vendors_holding(NEW_GSTIN)
        self.assertEqual((created.vendor_name, created.vendor_type), (SUPPLIER, "Expense Vendor"))
        self.assertEqual(self._get(bill, "vendor"), created.name)
        # The patch decides nothing: a Pending bill stays Pending, though a reading today would approve it.
        self.assertEqual(self._get(bill, "status", "approved_by", "approved_on"), ("Pending", None, None))


class TestTheFillRule(BackfillCase):
    def test_a_bill_a_person_approved_gets_its_read_fields_only_and_keeps_its_approval(self):
        bill = self._bill(entities(gstin=PERSON_GSTIN, igst_amount="180"), status="Approved", approved_by=PERSON)

        self._run()

        self.assertEqual(
            self._get(bill, "read_supplier_name", "read_supplier_gstin", "read_base_amount", "read_gst_amount"),
            (SUPPLIER, PERSON_GSTIN, 1000.0, 180.0),
        )
        self.assertEqual(
            self._get(bill, "supplier_name", "supplier_gstin", "invoice_base_amount", "invoice_gst_amount", "vendor"),
            (None, None, 0.0, 0.0, None),
        )
        self.assertEqual(vendors_holding(PERSON_GSTIN), [])
        status, approver, approved_on = self._get(bill, "status", "approved_by", "approved_on")
        self.assertEqual((status, approver, str(approved_on)), ("Approved", PERSON, APPROVED_ON))

    def test_what_a_person_typed_stands_and_the_rest_is_filled(self):
        bill = self._bill(entities(cgst_amount="90", sgst_amount="90"), status="Approved", approved_by="System",
                          supplier_name="Test Typed Traders")

        self._run()

        self.assertEqual(
            self._get(bill, "supplier_name", "supplier_gstin", "invoice_base_amount", "invoice_gst_amount"),
            ("Test Typed Traders", NEW_GSTIN, 1000.0, 180.0),
        )
        (created,) = vendors_holding(NEW_GSTIN)
        self.assertEqual(created.vendor_name, "Test Typed Traders")
        self.assertEqual(self._get(bill, "vendor", "approved_by"), (created.name, "System"))

    def test_a_bill_that_read_no_gst_gets_no_split(self):
        bill = self._bill(entities())

        self._run()

        self.assertEqual(
            self._get(bill, "read_base_amount", "read_gst_amount", "invoice_base_amount", "invoice_gst_amount"),
            (0.0, 0.0, 0.0, 0.0),
        )
        self.assertEqual(self._get(bill, "supplier_gstin", "status"), (NEW_GSTIN, "Pending"))


def _ordinary_vendor(gstin: str) -> str:
    doc = frappe.get_doc({
        "doctype": "Vendors", "vendor_name": "Test Saffron Traders", "vendor_type": "Material", "vendor_gst": gstin,
        "vendor_category": {"categories": []},
    }).insert(ignore_permissions=True)
    frappe.db.commit()
    return doc.name


class TestABillNotMatchedLinksOnlyAVendorThatExists(BackfillCase):
    def test_a_gstin_an_existing_vendor_holds_links_it_and_fills_no_own_field(self):
        vendor = _ordinary_vendor(HELD_GSTIN)
        bill = self._bill(entities(gstin=HELD_GSTIN, total="1250", igst_amount="180"), bill_check="Mismatched",
                          status="Approved", approved_by="System")

        self._run()

        self.assertEqual(self._get(bill, "vendor", "supplier_gstin", "invoice_base_amount"), (vendor, None, 0.0))
        self.assertEqual(len(vendors_holding(HELD_GSTIN)), 1)

    def test_an_unknown_gstin_creates_nothing_and_the_bill_shows_as_vendor_not_confirmed(self):
        bill = self._bill(entities(gstin=UNCONFIRMED_GSTIN, total="1250", igst_amount="180"),
                          bill_check="Mismatched", status="Approved", approved_by="System")

        self._run()

        self.assertEqual(vendors_holding(UNCONFIRMED_GSTIN), [])
        self.assertEqual(self._get(bill, "vendor", "read_supplier_gstin"), (None, UNCONFIRMED_GSTIN))
        page = get_all_expense_bills(
            doctype=BILL, filters=json.dumps([["kind", "=", "other"], ["details_missing", "=", 1]]),
            limit_page_length=0,
        )
        (row,) = [r for r in page["data"] if r["name"] == bill]
        self.assertEqual(row["vendor_not_confirmed"], 1)

    def test_a_matched_bill_with_a_wrong_check_digit_creates_nothing(self):
        bill = self._bill(entities(gstin=BAD_GSTIN, igst_amount="180"))

        self._run()

        self.assertEqual(vendors_holding(BAD_GSTIN), [])
        self.assertEqual(self._get(bill, "read_supplier_gstin", "supplier_gstin", "vendor"), (BAD_GSTIN, BAD_GSTIN, None))

    def test_a_paid_project_expense_with_no_vendor_takes_its_bills_vendor(self):
        vendor = _ordinary_vendor(HELD_GSTIN)
        expense = self._expense(PE)
        self._bill(entities(gstin=HELD_GSTIN, igst_amount="180"), doctype=PE, expense=expense)

        self._run()

        self.assertEqual(frappe.db.get_value(PE, expense, ["vendor", "vendor_from_bill"]), (vendor, 1))


class TestAnOldBillAPersonApprovedFollowsItsReadGstin(BackfillCase):
    """A person who approved a bill before spec #1812 was asked for no GSTIN, base or GST, so the read GSTIN names
    its Vendor (#1825 review): it links one that holds it, or shows as Vendor not confirmed. It creates none."""

    def test_a_mismatched_bill_links_the_vendor_holding_its_read_gstin_and_keeps_its_approval(self):
        vendor = _ordinary_vendor(HELD_GSTIN)
        bill = self._bill(entities(gstin=HELD_GSTIN, total="1250", igst_amount="180"), bill_check="Mismatched",
                          status="Approved", approved_by=PERSON)

        self._run()

        self.assertEqual(self._get(bill, "vendor", "supplier_gstin", "invoice_base_amount"), (vendor, None, 0.0))
        self.assertEqual(len(vendors_holding(HELD_GSTIN)), 1)
        self.assertEqual(self._get(bill, "status", "approved_by"), ("Approved", PERSON))

    def test_a_matched_bill_links_the_vendor_holding_its_read_gstin(self):
        vendor = _ordinary_vendor(HELD_GSTIN)
        bill = self._bill(entities(gstin=HELD_GSTIN, igst_amount="180"), status="Approved", approved_by=PERSON)

        self._run()

        self.assertEqual(self._get(bill, "vendor", "supplier_gstin"), (vendor, None))

    def test_an_unknown_read_gstin_creates_nothing_and_shows_as_vendor_not_confirmed(self):
        bill = self._bill(entities(gstin=UNCONFIRMED_GSTIN, total="1250", igst_amount="180"),
                          bill_check="Mismatched", status="Approved", approved_by=PERSON)

        self._run()

        self.assertEqual(vendors_holding(UNCONFIRMED_GSTIN), [])
        page = get_all_expense_bills(
            doctype=BILL, filters=json.dumps([["kind", "=", "other"], ["details_missing", "=", 1]]),
            limit_page_length=0,
        )
        (row,) = [r for r in page["data"] if r["name"] == bill]
        self.assertEqual(row["vendor_not_confirmed"], 1)


class TestAnOlderBillLinksTheVendorALaterMatchedBillCreates(BackfillCase):
    def test_both_bills_of_one_new_gstin_end_on_one_vendor_in_one_run(self):
        older = self._bill(entities(total="1250", igst_amount="180"), bill_check="Mismatched", status="Approved",
                           approved_by="System")
        later = self._bill(entities(igst_amount="180"))

        self._run()

        (created,) = vendors_holding(NEW_GSTIN)
        self.assertEqual((self._get(older, "vendor"), self._get(later, "vendor")), (created.name, created.name))
        self.assertEqual(self._run().saved, 0)


class TestASecondRunChangesNothing(BackfillCase):
    def _state(self) -> tuple:
        bills = frappe.get_all(BILL, filters={"name": ["in", self.bills]}, fields=["*"], order_by="name")
        expenses = frappe.get_all(PE, filters={"name": ["in", self.expenses[PE]]}, fields=["*"], order_by="name")
        versions = frappe.db.count("Version", {"ref_doctype": BILL, "docname": ["in", self.bills]})
        return bills, expenses, frappe.db.count("Vendors"), versions

    def test_every_field_every_vendor_and_no_reading(self):
        _ordinary_vendor(HELD_GSTIN)
        self._bill(entities(cgst_amount="90", sgst_amount="90"))
        self._bill(entities(gstin=PERSON_GSTIN, igst_amount="180"), status="Approved", approved_by=PERSON)
        self._bill(entities(gstin=UNCONFIRMED_GSTIN, total="1250"), bill_check="Mismatched", status="Approved",
                   approved_by="System")
        self._bill(entities(gstin=HELD_GSTIN, igst_amount="180"), doctype=PE)
        self._bill(entities(gstin=BAD_GSTIN, igst_amount="180"))
        untouched = self._bill(None, bill_check="Not read")
        first = self._run()
        # Saved: all five with a reading; own fields filled: the three Matched ones nobody decided; a Vendor: the new
        # GSTIN's (created) and the held one's.
        self.assertEqual((first.saved, first.filled, first.linked, first.vendors_created, first.failed),
                         (5, 3, 2, 1, []))
        state = self._state()

        again = self._run()

        self.assertEqual((again.saved, again.filled, again.linked, again.vendors_created, again.failed),
                         (0, 0, 0, 0, []))
        self.assertEqual(self._state(), state)
        self.assertEqual(self._get(untouched, "read_supplier_name", "supplier_name", "vendor"), (None, None, None))
        self.assertEqual(self.jobs, [])
