# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""Add Vendor promotes an Expense Vendor into an ordinary Vendor (#1821, spec #1812).

Drives `api/create_vendor_and_address` the way the Add Vendor form's Submit does, and reads back what a
user sees: the Vendor's ID, type, address, contact and Payee, a record that links it, and the refusal.

⚠️ RUNS AGAINST THE ENV DATABASE (the endpoint commits). Payees come from `PayeeFixture`; every Vendor,
Address and linked record planted or created here is removed by this module's own clean-up.
"""

import random
import string

import frappe
from frappe.tests.utils import FrappeTestCase

from nirmaan_stack.api.create_vendor_and_address import create_vendor_and_address
from nirmaan_stack.api.payees.payee_fixture import TEST_IFSC, PayeeFixture, clean_each

U = "Administrator"
PROJECT_MANAGER = "Nirmaan Project Manager Profile"
_GSTIN_CHARS = string.digits + string.ascii_uppercase


def made_up_gstin() -> str:
    """A random GSTIN (state 27) with a correct check digit; no real business holds it."""
    body = "27" + "".join(random.choices("QXZ", k=5)) + "".join(random.choices(string.digits, k=4)) + "Q1Z"
    total = 0
    for i, char in enumerate(body):
        product = _GSTIN_CHARS.index(char) * (2 if i % 2 else 1)
        total += product // 36 + product % 36
    return body + _GSTIN_CHARS[(36 - total % 36) % 36]


class TestAddVendorPromotesAnExpenseVendor(FrappeTestCase):
    def setUp(self):
        frappe.set_user(U)
        self.payees = PayeeFixture.attach(self)
        self.vendors: list[str] = []
        self.planted: list[tuple[str, str]] = []
        self.addCleanup(self._clean)
        self.gstin = made_up_gstin()

    def tearDown(self):
        frappe.set_user(U)

    def _clean(self):
        steps = [(f"{d} {n}", lambda d=d, n=n: frappe.db.delete(d, {"name": n})) for d, n in self.planted]
        for vendor in self.vendors:
            steps.append((f"Vendors {vendor}", lambda v=vendor: self._delete_vendor(v)))
        clean_each(steps)

    @staticmethod
    def _delete_vendor(vendor):
        address = frappe.db.get_value("Vendors", vendor, "vendor_address")
        frappe.db.delete("Vendor Category", {"vendor": vendor})
        frappe.db.delete("Version", {"ref_doctype": "Vendors", "docname": vendor})
        frappe.db.delete("Vendors", {"name": vendor})
        if address:
            frappe.db.delete("Address", {"name": address})

    def _vendor(self, vendor_type, vendor_name="_Test Lakeview Hardware"):
        doc = frappe.get_doc({
            "doctype": "Vendors", "vendor_name": vendor_name, "vendor_type": vendor_type,
            "vendor_gst": self.gstin, "vendor_category": {"categories": []},
        }).insert(ignore_permissions=True)
        frappe.db.commit()
        self.vendors.append(doc.name)
        return doc.name

    def _linked_expense_request(self, vendor):
        """A record that links the Vendor, as an Expense bill or Project Expense would."""
        name = f"TEST-1821-{frappe.generate_hash(length=8)}"
        frappe.db.sql(
            """INSERT INTO "tabExpense Request" (name, creation, modified, modified_by, owner, docstatus, idx, vendor)
               VALUES (%s, NOW(), NOW(), %s, %s, 0, 0, %s)""",
            (name, U, U, vendor),
        )
        frappe.db.commit()
        self.planted.append(("Expense Request", name))
        return name

    def _values(self, **over):
        return {
            "vendor_name": "_Test Lakeview Hardware Traders",
            "vendor_contact_person_name": "Test Person",
            "vendor_mobile": "9999999999",
            "vendor_email": "lakeview@example.com",
            "vendor_gst": self.gstin.lower(),
            "vendor_pan": self.gstin[2:12],
            "address_line_1": "12 Test Road",
            "vendor_city": "Pune",
            "vendor_state": "Maharashtra",
            "pin": "411001",
            "tds_deduction_percentage": 2,
            **over,
        }

    def _add(self, promote=None, vendor_type="Material", **values):
        bank = {"account_name": self.payees.holder("Lakeview"), "account_number": self.payees.account_number(),
                "ifsc": TEST_IFSC}
        result = create_vendor_and_address(
            values=self._values(**values), vendorType=vendor_type, service=False, bank=bank, promote=promote,
        )
        # Only the Vendor this call made or promoted is cleaned up, never another one that shares its name.
        vendor = result.get("vendor")
        if vendor and vendor not in self.vendors:
            self.vendors.append(vendor)
        return result

    def test_promoting_an_expense_vendor_keeps_its_id_and_adds_type_address_contact_and_payee(self):
        expense = self._vendor("Expense Vendor")
        linked = self._linked_expense_request(expense)

        result = self._add(promote=expense)

        self.assertEqual(result["status"], 200, result)
        vendor = frappe.get_doc("Vendors", expense)
        self.assertRegex(vendor.name, r"^VEN-Expense-\d{4}$")
        self.assertEqual(vendor.vendor_type, "Material")
        self.assertEqual(vendor.vendor_name, "_Test Lakeview Hardware Traders")
        self.assertEqual((vendor.vendor_contact_person_name, vendor.vendor_mobile), ("Test Person", "9999999999"))
        self.assertEqual(frappe.db.get_value("Address", vendor.vendor_address, ["address_line1", "pincode"]),
                         ("12 Test Road", "411001"))
        self.assertEqual(result["payee"], vendor.payee)
        self.assertTrue(vendor.payee)
        self.assertEqual(frappe.db.get_value("Expense Request", linked, "vendor"), expense)
        # No second Vendor was made with the GSTIN or the name.
        self.assertEqual(frappe.get_all("Vendors", filters={"vendor_name": vendor.vendor_name}, pluck="name"), [expense])

    def test_an_ordinary_vendors_gstin_is_still_refused(self):
        ordinary = self._vendor("Material")

        for promote in (None, ordinary):
            with self.subTest(promote=promote):
                result = self._add(promote=promote)
                self.assertEqual(result["status"], 400, result)
                self.assertEqual(frappe.db.get_value("Vendors", ordinary, ["vendor_type", "vendor_name"]),
                                 ("Material", "_Test Lakeview Hardware"))

    def test_an_expense_vendors_gstin_without_accepting_promotion_is_refused(self):
        expense = self._vendor("Expense Vendor")

        result = self._add()

        self.assertEqual(result["status"], 400, result)
        self.assertEqual(frappe.db.get_value("Vendors", expense, "vendor_type"), "Expense Vendor")

    def test_promotion_keeps_the_gstin_it_was_offered_for(self):
        expense = self._vendor("Expense Vendor")

        result = self._add(promote=expense, vendor_gst=made_up_gstin())

        self.assertEqual(result["status"], 400, result)
        self.assertEqual(frappe.db.get_value("Vendors", expense, "vendor_type"), "Expense Vendor")

    def test_only_the_roles_that_add_vendors_promote(self):
        expense = self._vendor("Expense Vendor")
        user = next((u for u in frappe.get_all("Nirmaan Users", filters={"role_profile": PROJECT_MANAGER},
                                               pluck="name", limit=20) if frappe.db.exists("User", u)), None)
        if not user:
            self.skipTest(f"no user with {PROJECT_MANAGER} on this site")
        frappe.set_user(user)

        with self.assertRaises(frappe.PermissionError):
            self._add(promote=expense)
        frappe.set_user(U)
        self.assertEqual(frappe.db.get_value("Vendors", expense, "vendor_type"), "Expense Vendor")
