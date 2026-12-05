# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""The Vendor page's Expense Bills tab, and the Expense Vendors listed for cleanup (#1824, spec #1812 stories 39
and 45, GLOSSARY *Expense Vendor*).

DB tests: `DEVENV test --module nirmaan_stack.api.expenses.test_vendor_expense_bills`. A bill is attached in the
Credit Card tab and read through the replaced reader, so no test touches the network. The suppliers and GSTINs are
made up; each GSTIN has a correct check digit and is new each run, so the Vendors removed after each test are only
the ones it made.
"""

import json

import frappe

from nirmaan_stack.api.expenses.test_bill_vendor import matched_read
from nirmaan_stack.api.expenses.test_expense_bills import CardBillCase, FakeReader, run_reading
from nirmaan_stack.api.expenses.vendor_expense_bills import get_unlinked_expense_vendors, get_vendor_expense_bills
from nirmaan_stack.api.outflow_import.test_card_import import purge_records
from nirmaan_stack.api.outflow_import.test_porter_invoice_vendor import _made_up_gstin
from nirmaan_stack.api.outflow_import.test_skip_row import ACCOUNTANT, OUTSIDER
from nirmaan_stack.services.role_profiles import HR_EXECUTIVE_PROFILE, HR_LEAD_PROFILE, PROCUREMENT_PROFILES
from nirmaan_stack.services.vendor_types import EXPENSE_VENDOR

PORTER_INVOICE = "Porter Invoice"


def _bills(vendor: str) -> dict:
    """One page of the Vendor's Expense Bills tab, as the data table asks for it."""
    return get_vendor_expense_bills(
        doctype="Expense Bill", filters=json.dumps([["vendor", "=", vendor]]), limit_start=0, limit_page_length=50
    )


def _cleanup_list() -> set[str]:
    """Every Vendor on the cleanup list (one page as long as the list)."""
    page = get_unlinked_expense_vendors(doctype="Vendors", limit_start=0, limit_page_length=500)
    return {row["name"] for row in page["data"]}


class VendorBillsCase(CardBillCase):
    """A card spend, and Vendors of made-up GSTINs this test creates, removed after it with what links them."""

    def setUp(self):
        super().setUp()
        self.accountant = self.users.make(ACCOUNTANT)
        self.made_vendors: list[str] = []
        self.made_porter_invoices: list[str] = []
        self.addCleanup(self._purge_made)

    def _purge_made(self):
        frappe.db.rollback()
        purge_records(PORTER_INVOICE, self.made_porter_invoices)
        # The card spend's bills go in CardBillCase's own cleanup, which runs after this one; a bill still linking a
        # Vendor is only a dangling link until then, as no foreign key holds it.
        purge_records("Vendors", self.made_vendors)

    def _vendor(self, vendor_type: str = EXPENSE_VENDOR, name: str = "Test Kesar Hardware Mart") -> tuple[str, str]:
        """A Vendor of a new made-up GSTIN: (its name, its GSTIN)."""
        gstin = _made_up_gstin("29")
        doc = frappe.get_doc({
            "doctype": "Vendors", "vendor_name": name, "vendor_type": vendor_type, "vendor_gst": gstin,
            "vendor_category": {"categories": []},
        }).insert(ignore_permissions=True)
        frappe.db.commit()
        self.made_vendors.append(doc.name)
        return doc.name, gstin

    def _read_bill(self, gstin: str) -> str:
        """A card bill read Matched with `gstin`, so it links the Vendor holding it."""
        _, bill = self._attach()
        run_reading(bill, FakeReader(matched_read(gstin)))
        return bill


class TestTheVendorPageListsItsExpenseBills(VendorBillsCase):
    def test_a_vendor_with_a_linked_bill_lists_it_with_its_total_base_gst_status_and_file(self):
        vendor, gstin = self._vendor()
        bill = self._read_bill(gstin)

        page = self._as(self.accountant, _bills, vendor)

        self.assertEqual(page["total_count"], 1)
        row = page["data"][0]
        self.assertEqual((row["name"], row["expense"], row["vendor"]), (bill, self.spend, vendor))
        self.assertEqual(
            (float(row["invoice_amount"]), float(row["invoice_base_amount"]), float(row["invoice_gst_amount"])),
            (1180.0, 1000.0, 180.0),
        )
        self.assertEqual(row["approval"], "Auto-approved")
        self.assertEqual(row["bill_file"], self.bill_url)

    def test_a_vendor_no_bill_links_lists_none(self):
        _, gstin = self._vendor()
        self._read_bill(gstin)
        other, _ = self._vendor(name="Test Kesar Paper Stores")

        page = self._as(self.accountant, _bills, other)

        self.assertEqual((page["data"], page["total_count"]), ([], 0))

    def test_the_hr_profiles_and_every_procurement_profile_list_a_vendors_bills(self):
        """Owner rulings 2026-12-04 and 2026-12-05: the tab is theirs too, besides Admin, Developer and the
        Accountants; HR Lead has everything HR Executive has."""
        vendor, gstin = self._vendor()
        bill = self._read_bill(gstin)

        for profile in (HR_EXECUTIVE_PROFILE, HR_LEAD_PROFILE, *PROCUREMENT_PROFILES):
            with self.subTest(profile=profile):
                page = self._as(self.users.make(profile), _bills, vendor)
                self.assertEqual([row["name"] for row in page["data"]], [bill])

    def test_someone_outside_those_profiles_cannot_list(self):
        vendor, gstin = self._vendor()
        self._read_bill(gstin)

        with self.assertRaises(frappe.PermissionError):
            self._as(self.users.make(OUTSIDER), _bills, vendor)


class TestUnlinkedExpenseVendorsAreListedForCleanup(VendorBillsCase):
    def test_an_expense_vendor_no_bill_or_porter_invoice_links_is_listed(self):
        unlinked, _ = self._vendor()

        self.assertIn(unlinked, self._as(self.accountant, _cleanup_list))

    def test_an_expense_vendor_a_bill_links_is_not_listed(self):
        vendor, gstin = self._vendor()
        self._read_bill(gstin)

        self.assertNotIn(vendor, self._as(self.accountant, _cleanup_list))

    def test_an_expense_vendor_a_porter_invoice_links_is_not_listed(self):
        vendor, _ = self._vendor()
        self._porter_invoice(vendor)

        self.assertNotIn(vendor, self._as(self.accountant, _cleanup_list))

    def test_an_ordinary_vendor_is_never_listed(self):
        ordinary, _ = self._vendor("Material", name="Test Kesar Cement Depot")

        self.assertNotIn(ordinary, self._as(self.accountant, _cleanup_list))

    def test_listing_deletes_no_vendor(self):
        unlinked, _ = self._vendor()

        self._as(self.accountant, _cleanup_list)
        self._as(self.accountant, _cleanup_list)

        self.assertTrue(frappe.db.exists("Vendors", unlinked))

    def test_someone_outside_admin_and_the_accountant_profiles_cannot_list(self):
        for profile in (OUTSIDER, HR_EXECUTIVE_PROFILE, HR_LEAD_PROFILE, *PROCUREMENT_PROFILES):
            with self.subTest(profile=profile), self.assertRaises(frappe.PermissionError):
                self._as(self.users.make(profile), _cleanup_list)

    def _porter_invoice(self, vendor: str) -> None:
        """A made-up Porter Invoice linking `vendor`. The link is written raw: only the Porter invoice check sets it
        (#1822), and this test is about who links a Vendor, not how; nothing derives from it."""
        number = f"TEST-PORTER-{frappe.generate_hash(length=8)}"
        frappe.get_doc({"doctype": PORTER_INVOICE, "invoice_number": number}).insert(ignore_permissions=True)
        frappe.db.set_value(PORTER_INVOICE, number, "vendor", vendor, update_modified=False)
        frappe.db.commit()
        self.made_porter_invoices.append(number)
