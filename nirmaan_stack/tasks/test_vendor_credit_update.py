# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# See license.txt

"""The daily credit job (`tasks/vendor_credit_update.update_all_vendor_credits`) skips an Expense
Vendor (spec #1812, #1817): no credit figures, hold status or ledger row; an ordinary vendor still
gets its nightly row.

    devenv.sh test --module nirmaan_stack.tasks.test_vendor_credit_update

⚠️ RUNS AGAINST THE ENV DATABASE and recalculates EVERY vendor in it (about 2.5 minutes on the
2026-11-28 data). The job's own commit is stubbed out and `tearDown` rolls everything back, so no
vendor, ledger row or naming-series step survives the run.
"""

from unittest import mock

import frappe
from frappe.tests.utils import FrappeTestCase

from nirmaan_stack.services.vendor_types import an_ordinary_vendor
from nirmaan_stack.tasks.vendor_credit_update import update_all_vendor_credits

# Made-up GSTIN with a correct check digit.
GSTIN = "27AAFCQ4321M1Z8"


class TestCreditJobSkipsExpenseVendors(FrappeTestCase):
    def tearDown(self):
        frappe.db.rollback()

    def _vendor(self, **values) -> str:
        doc = frappe.get_doc({
            "doctype": "Vendors",
            "vendor_name": "_Test Credit Job Vendor",
            "vendor_category": {"categories": []},
            **values,
        })
        doc.insert(ignore_permissions=True)
        return doc.name

    def _credit(self, name):
        return frappe.db.get_value(
            "Vendors", name, ["credit_limit", "credit_used", "available_credit", "vendor_status"], as_dict=True
        )

    def _ledger_rows(self, name) -> int:
        return frappe.db.count("Vendor Credit Ledger", {"parent": name, "parenttype": "Vendors"})

    def test_a_new_expense_vendor_has_no_credit_limit_and_no_hold(self):
        """Never ordered from, it gets no credit limit (#1817); its status is the one a vendor the job never
        touched keeps: Active, not On-Hold."""
        expense = self._vendor(vendor_type="Expense Vendor", vendor_gst=GSTIN)

        credit = self._credit(expense)
        self.assertEqual(
            (credit.credit_limit, credit.credit_used, credit.available_credit, credit.vendor_status),
            (0, 0, 0, "Active"),
        )

    def test_a_vendor_with_no_type_is_an_ordinary_vendor(self):
        """One definition of "not an Expense Vendor" (`vendor_types.NOT_EXPENSE_VENDOR_SQL`): a blank type is
        ordinary, for a fixture's pick as for the credit job and bank-line suggestions."""
        blank = self._vendor(vendor_type=None)
        self._vendor(vendor_type="Expense Vendor", vendor_gst=GSTIN)  # modified last: never the pick

        self.assertEqual(an_ordinary_vendor().name, blank)

    def test_the_job_leaves_an_expense_vendor_alone_and_recalculates_an_ordinary_one(self):
        expense = self._vendor(vendor_type="Expense Vendor", vendor_gst=GSTIN)
        ordinary = self._vendor(vendor_type="Material")
        expense_before = self._credit(expense)

        with mock.patch.object(frappe.db, "commit"):
            update_all_vendor_credits()

        self.assertEqual(self._credit(expense), expense_before)
        self.assertEqual(self._ledger_rows(expense), 0)
        self.assertEqual(self._ledger_rows(ordinary), 1)
