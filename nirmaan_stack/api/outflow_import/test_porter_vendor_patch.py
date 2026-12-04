# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""The patch that links a Vendor to every Porter Invoice validated before #1822 (spec #1812 stories 51-52, owner
ruling 2026-12-04).

    devenv.sh test --module nirmaan_stack.api.outflow_import.test_porter_vendor_patch

Seam 3, a backfill patch: Porter Invoices are seeded as #1822 found them (a Porter GSTIN and billing entity from the
statement, no Vendor), the patch runs scoped to them, then runs again. The billing entities and GSTINs are made up;
each GSTIN is new each run, so the Vendors removed after each test are only the ones it made or the patch created.
"""

import unittest

import frappe

from nirmaan_stack.api.outflow_import.test_card_import import purge_records
from nirmaan_stack.api.outflow_import.test_porter_invoice_vendor import _made_up_gstin, vendors_holding
from nirmaan_stack.patches.v3_0.link_porter_invoice_vendors import link_porter_invoice_vendors
from nirmaan_stack.services.vendor_types import EXPENSE_VENDOR

PORTER_INVOICE = "Porter Invoice"
LOGISTICS = "PORTERTEST LOGISTICS PRIVATE LIMITED"


class TestThePatchLinksEveryPorterInvoicesVendor(unittest.TestCase):
    def setUp(self):
        frappe.set_user("Administrator")
        self.invoices: list[str] = []
        self.new_gstin = _made_up_gstin("29")
        self.held_gstin = _made_up_gstin("24")
        self.bad_gstin = self.new_gstin[:14] + ("A" if self.new_gstin[14] != "A" else "B")  # a wrong check digit
        self.addCleanup(self._purge)
        self.held = frappe.get_doc({
            "doctype": "Vendors", "vendor_name": "Test Swiftcart Movers", "vendor_type": "Service",
            "vendor_gst": self.held_gstin, "vendor_category": {"categories": []},
        }).insert(ignore_permissions=True).name
        frappe.db.commit()

    def _purge(self):
        frappe.db.rollback()
        purge_records(PORTER_INVOICE, self.invoices)
        # Raw: these Vendors have no categories, Payee or address.
        purge_records("Vendors", [v.name for g in (self.new_gstin, self.held_gstin) for v in vendors_holding(g)])

    def _invoice(self, gstin: str, vendor: str | None = None) -> str:
        """A Porter Invoice as one validated before #1822 left it: GSTIN and billing entity, no Vendor."""
        number = f"TEST-PORTER-{frappe.generate_hash(length=8)}"
        frappe.get_doc({
            "doctype": PORTER_INVOICE, "invoice_number": number, "porter_gstin": gstin, "billing_entity": LOGISTICS,
            "vendor": vendor,
        }).insert(ignore_permissions=True)
        frappe.db.commit()
        self.invoices.append(number)
        return number

    def _run(self):
        link_porter_invoice_vendors(self.invoices)
        frappe.db.commit()

    def _links(self) -> dict:
        return dict(frappe.get_all(PORTER_INVOICE, filters={"name": ["in", self.invoices]}, fields=["name", "vendor"],
                                   as_list=True))

    def test_an_unknown_gstin_creates_one_expense_vendor_named_as_the_statement_bills_and_links_both_its_invoices(self):
        first, second = self._invoice(self.new_gstin), self._invoice(self.new_gstin)

        self._run()

        [vendor] = vendors_holding(self.new_gstin)
        self.assertEqual((vendor.vendor_type, vendor.vendor_name), (EXPENSE_VENDOR, LOGISTICS))
        self.assertEqual(self._links(), {first: vendor.name, second: vendor.name})

    def test_a_gstin_a_vendor_holds_links_that_vendor_and_creates_none(self):
        invoice = self._invoice(self.held_gstin)

        self._run()

        self.assertEqual([v.name for v in vendors_holding(self.held_gstin)], [self.held])
        self.assertEqual(self._links(), {invoice: self.held})

    def test_a_gstin_with_a_wrong_check_digit_links_none(self):
        invoice = self._invoice(self.bad_gstin)

        self._run()

        self.assertEqual(self._links(), {invoice: None})
        self.assertEqual(vendors_holding(self.bad_gstin), [])

    def test_an_invoice_that_already_links_a_vendor_keeps_it(self):
        invoice = self._invoice(self.new_gstin, vendor=self.held)

        self._run()

        self.assertEqual(self._links(), {invoice: self.held})
        self.assertEqual(vendors_holding(self.new_gstin), [])

    def test_a_second_run_changes_nothing(self):
        self._invoice(self.new_gstin)
        self._invoice(self.held_gstin)
        self._invoice(self.bad_gstin)
        self._run()
        links = self._links()
        vendors = [v.name for g in (self.new_gstin, self.held_gstin) for v in vendors_holding(g)]
        modified = dict(frappe.get_all(PORTER_INVOICE, filters={"name": ["in", self.invoices]},
                                       fields=["name", "modified"], as_list=True))

        self._run()

        self.assertEqual(self._links(), links)
        self.assertEqual([v.name for g in (self.new_gstin, self.held_gstin) for v in vendors_holding(g)], vendors)
        self.assertEqual(dict(frappe.get_all(PORTER_INVOICE, filters={"name": ["in", self.invoices]},
                                             fields=["name", "modified"], as_list=True)), modified)
