# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""A bill's GSTIN links its Vendor, and a Matched bill creates an Expense Vendor (#1819, spec #1812, GLOSSARY
*Expense Vendor*, ADR-0056).

DB tests: `DEVENV test --module nirmaan_stack.api.expenses.test_bill_vendor`. A bill is attached in the Credit
Card tab and read through the replaced reader (`expense_bills.reading.read_bill`), so no test touches the network.
The suppliers and GSTINs are made up; each GSTIN has a correct check digit unless the test says otherwise.
"""

import threading
import traceback
from datetime import date
from decimal import Decimal
from unittest.mock import patch

import frappe

from nirmaan_stack.api.expenses.test_expense_bills import NPE, CardBillCase, FakeReader, run_reading
from nirmaan_stack.api.outflow_import.test_card_import import purge_records
from nirmaan_stack.nirmaan_stack.doctype.vendors import vendors as vendors_module
from nirmaan_stack.services.expense_bills import BILL_DOCTYPE as BILL
from nirmaan_stack.services.expense_bills import reading
from nirmaan_stack.services.expense_bills.bill_check import BillRead

SUPPLIER = "Test Neelgiri Paint House"
#: Made-up GSTINs with a correct check digit, held by no real business.
KNOWN_GSTIN = "29QXJPM4821R1Z7"
NEW_GSTIN = "33QXJPM4821R2ZH"


def matched_read(gstin: str, supplier: str = SUPPLIER) -> BillRead:
    """A reading of the card line's 1180, so the bill is Matched."""
    return BillRead(
        Decimal("1180.00"), "INV-V1", date(2026, 9, 9),
        supplier_name=supplier, supplier_gstin=gstin, base=Decimal("1000.00"), gst=Decimal("180.00"),
    )


def mismatched_read(gstin: str, supplier: str = SUPPLIER) -> BillRead:
    """A reading of 1250 against the card line's 1180, so the bill is Mismatched."""
    return BillRead(
        Decimal("1250.00"), "INV-V9", date(2026, 9, 9),
        supplier_name=supplier, supplier_gstin=gstin, base=Decimal("1059.32"), gst=Decimal("190.68"),
    )


def vendors_holding(gstin: str) -> list[dict]:
    return frappe.get_all(
        "Vendors", filters={"vendor_gst": gstin}, fields=["name", "vendor_name", "vendor_type"], order_by="creation"
    )


class BillVendorCase(CardBillCase):
    """A card spend's bill, and every Vendor of this suite's GSTINs removed after each test."""

    GSTINS = (KNOWN_GSTIN, NEW_GSTIN)

    def setUp(self):
        super().setUp()
        self.assertEqual(
            [v for g in self.GSTINS for v in vendors_holding(g)], [], "a Vendor is left from an earlier run"
        )
        self.addCleanup(self._purge_vendors)

    def _purge_vendors(self):
        frappe.db.rollback()
        # Raw: these Vendors have no categories, Payee or address.
        purge_records("Vendors", [v.name for g in self.GSTINS for v in vendors_holding(g)])

    def _vendor(self, gstin: str, vendor_type: str = "Material", name: str = "Test Neelgiri Traders") -> str:
        doc = frappe.get_doc({
            "doctype": "Vendors", "vendor_name": name, "vendor_type": vendor_type, "vendor_gst": gstin,
            "vendor_category": {"categories": []},
        }).insert(ignore_permissions=True)
        frappe.db.commit()
        return doc.name

    def _read(self, read: BillRead) -> str:
        _, bill = self._attach()
        run_reading(bill, FakeReader(read))
        return bill


class TestAReadBillLinksTheVendorHoldingItsGstin(BillVendorCase):
    def test_a_bill_whose_gstin_an_ordinary_vendor_holds_links_to_it(self):
        vendor = self._vendor(KNOWN_GSTIN, "Material")

        bill = self._read(matched_read(KNOWN_GSTIN))

        self.assertEqual(frappe.db.get_value(BILL, bill, "vendor"), vendor)
        self.assertEqual(len(vendors_holding(KNOWN_GSTIN)), 1)

    def test_a_bill_whose_gstin_an_expense_vendor_holds_links_to_it_even_when_not_matched(self):
        vendor = self._vendor(KNOWN_GSTIN, "Expense Vendor")

        bill = self._read(mismatched_read(KNOWN_GSTIN))

        self.assertEqual(frappe.db.get_value(BILL, bill, ["bill_check", "vendor"]), ("Mismatched", vendor))


class TestAMatchedBillCreatesAnExpenseVendor(BillVendorCase):
    def test_a_matched_bill_with_an_unknown_valid_gstin_creates_one_expense_vendor_and_links_it(self):
        bill = self._read(matched_read(NEW_GSTIN.lower()))

        created = vendors_holding(NEW_GSTIN)
        self.assertEqual([(v.vendor_name, v.vendor_type) for v in created], [(SUPPLIER, "Expense Vendor")])
        self.assertTrue(created[0].name.startswith("VEN-Expense-"))
        self.assertEqual(frappe.db.get_value(BILL, bill, "vendor"), created[0].name)


class TestNothingIsCreatedFromAnUntrustedOrUnfitGstin(BillVendorCase):
    BAD_CHECK_DIGIT = NEW_GSTIN[:14] + "J"
    GSTINS = (KNOWN_GSTIN, NEW_GSTIN, BAD_CHECK_DIGIT)

    def test_a_bill_not_matched_with_an_unknown_gstin_creates_nothing_and_keeps_its_supplier_and_gstin(self):
        bill = self._read(mismatched_read(NEW_GSTIN))

        self.assertEqual(vendors_holding(NEW_GSTIN), [])
        self.assertEqual(
            frappe.db.get_value(BILL, bill, ["vendor", "read_supplier_name", "read_supplier_gstin"]),
            (None, SUPPLIER, NEW_GSTIN),
        )

    def test_a_gstin_with_a_wrong_check_digit_creates_nothing(self):
        bill = self._read(matched_read(self.BAD_CHECK_DIGIT))

        self.assertEqual(vendors_holding(self.BAD_CHECK_DIGIT), [])
        self.assertEqual(frappe.db.get_value(BILL, bill, ["bill_check", "vendor"]), ("Matched", None))

    def test_a_blank_supplier_name_creates_nothing(self):
        bill = self._read(matched_read(NEW_GSTIN, supplier="  "))

        self.assertEqual(vendors_holding(NEW_GSTIN), [])
        self.assertIsNone(frappe.db.get_value(BILL, bill, "vendor"))

    def test_one_of_the_companys_own_gstins_creates_nothing(self):
        self._own_gstin(NEW_GSTIN)

        bill = self._read(matched_read(NEW_GSTIN))

        self.assertEqual(vendors_holding(NEW_GSTIN), [])
        self.assertIsNone(frappe.db.get_value(BILL, bill, "vendor"))

    def _own_gstin(self, gstin: str) -> None:
        """A made-up Project GST record: one of the company's own GSTINs, for this test."""
        frappe.get_doc({"doctype": "Project GST", "gstin": gstin, "gst_name": "Test Own Office"}).insert(
            ignore_permissions=True
        )
        frappe.db.commit()
        self.addCleanup(lambda: (frappe.db.rollback(), purge_records("Project GST", [gstin])))


def read_entities(supplier: str, gstin: str) -> BillRead:
    """The card line's 1180 read from the shared reader's entities (`reading.bill_read_from_entities`, the boundary
    where a reading becomes fields), with `supplier` and `gstin` exactly as the reader gave them."""
    values = {"total_amount": "1180", "net_amount": "1000", "igst_amount": "180", "invoice_id": "INV-V2",
              "invoice_date": "2026-09-09", "supplier_name": supplier, "supplier_gstin": gstin}
    return reading.bill_read_from_entities(
        [{"type": key, "mention_text": value, "normalized_text": value, "confidence": 1.0} for key, value in values.items()]
    )


class TestAnUnfitSupplierNameOrGstinStillRecordsTheReading(BillVendorCase):
    """A NUL or a name past a Data field's 140 characters would make PostgreSQL refuse the save, and the bill end Not
    read (#1812 review): the reading is cleaned where it becomes fields."""

    def test_a_nul_in_the_supplier_name_and_gstin_still_records_matched_and_fills(self):
        bill = self._read(read_entities("Test Neelgiri\x00 Paint House", NEW_GSTIN[:6] + "\x00" + NEW_GSTIN[6:]))

        self.assertEqual(
            frappe.db.get_value(BILL, bill, ["bill_check", "read_supplier_name", "supplier_name", "supplier_gstin"]),
            ("Matched", SUPPLIER, SUPPLIER, NEW_GSTIN),
        )
        self.assertEqual([(v.vendor_name, v.vendor_type) for v in vendors_holding(NEW_GSTIN)],
                         [(SUPPLIER, "Expense Vendor")])

    def test_a_supplier_name_over_140_characters_still_records_matched_and_fills_cut_to_140(self):
        long_name = "Test Neelgiri Paint House " + "and Hardware " * 20

        bill = self._read(read_entities(long_name, NEW_GSTIN))

        cut = long_name[:140].strip()
        self.assertEqual(
            frappe.db.get_value(BILL, bill, ["bill_check", "read_supplier_name", "supplier_name"]),
            ("Matched", cut, cut),
        )
        self.assertEqual([v.vendor_name for v in vendors_holding(NEW_GSTIN)], [cut])


def _read_on_own_connection(site, sites_path, bill, out):
    """The reading job for `bill` as a worker runs it: its own connection, its own commits."""
    frappe.init(site=site, sites_path=sites_path)
    try:
        frappe.connect()
        frappe.flags.in_test = True
        frappe.set_user("Administrator")
        reading.check_expense_bill(bill=bill)
    except Exception as exc:
        out["error"] = f"{exc!r}\n{traceback.format_exc()}"
    finally:
        frappe.destroy()


class TestTwoBillsOfOneNewGstinReadAtOnce(BillVendorCase):
    """Two bills with the same new GSTIN, read by two workers at the same moment, end on one Vendor with no error.

    HOW THE RACE IS FORCED, WITHOUT SLEEPS (as `vendors.test_vendor_gstin_unique` and
    `outflow_import.test_cashbook_one_expense_race`). The LATE worker reads its bill and goes to create the Expense
    Vendor: its last look found no Vendor holding the GSTIN. There it waits, while the EARLY worker reads its bill,
    creates the Vendor and commits. Then the late worker's save is refused (the GSTIN is taken), so only the
    resolution rule's handling of a lost race links it to the winner. (It waits before its save takes the next
    `VEN-Expense-` number: past that point it holds the series row the early worker needs.)

    ⚠️ COMMITS ON TWO CONNECTIONS: it removes only the records it made (the suite's GSTINs, its spends and bills)."""

    def setUp(self):
        super().setUp()
        _, self.early_bill = self._attach()
        self.spend = self._second_spend()
        _, self.late_bill = self._attach()
        frappe.db.commit()

    def _second_spend(self) -> str:
        """A second card spend of 1180 with its own Settled statement line, as `CardBillCase.setUp` makes the first."""
        spend = self._expense(self.statement, amount=1180, serno="70000000002")
        line = frappe.get_doc(
            {"doctype": "Outflow Import Row", "import_batch": self.batch, "transfer_id": "70000000002",
             "amount": 1180, "row_status": "Settled", "direction": "Debit"}
        ).insert(ignore_permissions=True).name
        frappe.get_doc(
            {"doctype": "Outflow Row Match", "import_row": line, "import_batch": self.batch,
             "source": "ICICI Credit Card Statement",
             "transfer_id": "70000000002", "target_doctype": NPE, "target_name": spend, "target_amount": 1180,
             "match_kind": "Settled", "match_basis": "card statement", "created_by_import": 1}
        ).insert(ignore_permissions=True)
        frappe.db.commit()
        return spend

    def test_two_bills_of_one_new_gstin_read_at_once_end_on_one_vendor_with_no_error(self):
        about_to_insert, release = threading.Event(), threading.Event()
        holding = vendors_module.vendor_holding_gstin
        late_checks = []

        def holding_then_wait(gstin, exclude=None):
            """The late worker's second look for a Vendor holding the GSTIN (the last before it creates one; the first
            is the resolution rule's own) found none: it waits there."""
            holder = holding(gstin, exclude=exclude)
            if threading.current_thread().name == "late":
                late_checks.append(holder)
                if len(late_checks) == 2:
                    about_to_insert.set()
                    release.wait(120)
            return holder

        site = (frappe.local.site, frappe.local.sites_path)
        late_out, early_out = {}, {}
        with (
            patch.object(reading, "read_bill", lambda file_url: reading.Reading(matched_read(NEW_GSTIN))),
            patch.object(vendors_module, "vendor_holding_gstin", holding_then_wait),
        ):
            late = threading.Thread(
                target=_read_on_own_connection, args=(*site, self.late_bill, late_out), name="late"
            )
            late.start()
            try:
                self.assertTrue(about_to_insert.wait(60), late_out.get("error"))
                early = threading.Thread(
                    target=_read_on_own_connection, args=(*site, self.early_bill, early_out), name="early"
                )
                early.start()
                early.join(120)
            finally:
                release.set()
                late.join(120)

        self.assertEqual((early_out, late_out), ({}, {}))
        self.assertEqual(late_checks[:2], [None, None], "the late worker did not go to create the Vendor")
        frappe.db.commit()  # a fresh snapshot, after both workers finished
        vendors = vendors_holding(NEW_GSTIN)
        self.assertEqual([v.vendor_type for v in vendors], ["Expense Vendor"])
        for bill in (self.early_bill, self.late_bill):
            with self.subTest(bill=bill):
                self.assertEqual(
                    frappe.db.get_value(BILL, bill, ["bill_check", "bill_check_reason", "vendor"]),
                    ("Matched", None, vendors[0].name),
                )

    def test_a_bill_not_matched_read_while_another_bill_creates_the_vendor_still_links_it(self):
        """The LATE worker reads Mismatched, so it may only link: its one look inside its transaction finds no Vendor,
        and it waits there, holding its bill, while the EARLY worker reads Matched, creates the Vendor and commits.
        That Vendor's link of waiting bills cannot see the late bill (not committed yet). The late bill still ends on
        it: it looks again once its result is committed (`waiting_bills.link_if_held`)."""
        looked, release = threading.Event(), threading.Event()
        holding = vendors_module.vendor_holding_gstin

        def holding_then_wait(gstin, exclude=None):
            holder = holding(gstin, exclude=exclude)
            if threading.current_thread().name == "late" and not looked.is_set():
                looked.set()
                release.wait(120)
            return holder

        def read_by_worker(file_url):
            late = threading.current_thread().name == "late"
            return reading.Reading(mismatched_read(NEW_GSTIN) if late else matched_read(NEW_GSTIN))

        site = (frappe.local.site, frappe.local.sites_path)
        late_out, early_out = {}, {}
        with (
            patch.object(reading, "read_bill", read_by_worker),
            patch.object(vendors_module, "vendor_holding_gstin", holding_then_wait),
        ):
            late = threading.Thread(
                target=_read_on_own_connection, args=(*site, self.late_bill, late_out), name="late"
            )
            late.start()
            try:
                self.assertTrue(looked.wait(60), late_out.get("error"))
                early = threading.Thread(
                    target=_read_on_own_connection, args=(*site, self.early_bill, early_out), name="early"
                )
                early.start()
                early.join(120)
            finally:
                release.set()
                late.join(120)

        self.assertEqual((early_out, late_out), ({}, {}))
        frappe.db.commit()  # a fresh snapshot, after both workers finished
        vendors = vendors_holding(NEW_GSTIN)
        self.assertEqual([v.vendor_type for v in vendors], ["Expense Vendor"])
        self.assertEqual(frappe.db.get_value(BILL, self.early_bill, ["bill_check", "vendor"]),
                         ("Matched", vendors[0].name))
        self.assertEqual(frappe.db.get_value(BILL, self.late_bill, ["bill_check", "vendor"]),
                         ("Mismatched", vendors[0].name))
