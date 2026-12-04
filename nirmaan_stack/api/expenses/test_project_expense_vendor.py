# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""A paid Project Expense takes its bill's Vendor (#1823, spec #1812 stories 54-57).

DB tests: `DEVENV test --module nirmaan_stack.api.expenses.test_project_expense_vendor`. A bill lands through the
Payment Done upload (a paid expense) or the edit dialog (an unpaid one), is read through the replaced reader
(`expense_bills.reading.read_bill`), and is rejected through the approver's endpoint. The suppliers, GSTINs (correct
check digits), accounts and amounts are made up.
"""

from datetime import date
from decimal import Decimal

import frappe
from frappe.utils import add_days, nowdate

from nirmaan_stack.api.approvals.expense_actions import decide_expenses
from nirmaan_stack.api.expenses.expense_bill_approval import approve_expense_bill, reject_expense_bill
from nirmaan_stack.api.expenses.expense_bill_fixture import APPROVER_FIGURES, capture_jobs, purge_expense_bills
from nirmaan_stack.api.expenses.expense_edit import save_expense_edit
from nirmaan_stack.api.expenses.test_expense_bills import FakeReader, bills_of, run_reading
from nirmaan_stack.api.expenses.test_paid_invoice import NPE, PE, PaidInvoiceCase
from nirmaan_stack.api.outflow_import.test_card_import import purge_records
from nirmaan_stack.api.outflow_import.test_skip_row import ACCOUNTANT
from nirmaan_stack.cloud_file_fixture import cloud_url
from nirmaan_stack.integrations.controllers.test_nirmaan_users import make_user
from nirmaan_stack.services.expense_bills.bill_check import BillRead
from nirmaan_stack.services.role_profiles import ADMIN_PROFILE, HR_EXECUTIVE_PROFILE
from nirmaan_stack.services.vendor_gstin import gstin_check_digit


def _gstin(base14: str) -> str:
    return base14 + gstin_check_digit(base14)


#: Made-up GSTINs, held by no real business.
BILL_GSTIN = _gstin("29TPVXE4823K1Z")
OTHER_GSTIN = _gstin("27TPVXE4823K2Z")

#: A made-up account, planted as the expense's pay-to copy.
PAY_TO = {
    "pay_to_account_name": "TEST KAVERI TRADERS",
    "pay_to_account_number": "918273645501",
    "pay_to_ifsc": "HDFC0001823",
    "pay_to_bank_name": "HDFC Bank",
    "pay_to_bank_branch": "Test Branch",
}

AMOUNT = 1180.0


def bill_read(gstin: str = BILL_GSTIN, *, split: bool = True) -> BillRead:
    """A reading of the expense's 1180, so the bill is Matched; without its split it waits Pending for a person."""
    return BillRead(
        Decimal("1180.00"), "INV-PEV-1", date(2026, 11, 20), supplier_name="Test Kaveri Traders", supplier_gstin=gstin,
        base=Decimal("1000.00") if split else None, gst=Decimal("180.00") if split else None,
    )


class ProjectExpenseVendorCase(PaidInvoiceCase):
    """Project Expenses planted raw, a Vendor holding the bill's GSTIN and another a person picks."""

    def setUp(self):
        super().setUp()
        self.jobs = capture_jobs(self)
        self.vendors = []
        self.addCleanup(self._purge_vendors_and_bills)
        self.bill_vendor = self._vendor(BILL_GSTIN, "Test Kaveri Traders")
        self.picked_vendor = self._vendor(OTHER_GSTIN, "Test Godavari Suppliers")
        self.uploader = self.users.make(HR_EXECUTIVE_PROFILE)

    def _purge_vendors_and_bills(self):
        frappe.db.rollback()
        purge_expense_bills([name for names in self.expenses.values() for name in names])
        # Raw: these Vendors have no categories, Payee or address.
        purge_records("Vendors", self.vendors)

    def _vendor(self, gstin: str, name: str) -> str:
        doc = frappe.get_doc({
            "doctype": "Vendors", "vendor_name": name, "vendor_type": "Material", "vendor_gst": gstin,
            "vendor_category": {"categories": []},
        }).insert(ignore_permissions=True)
        frappe.db.commit()
        self.vendors.append(doc.name)
        return doc.name

    def _project_expense(self, status: str = "Paid", **extra) -> str:
        return self._expense(PE, status=status, amount=AMOUNT, **PAY_TO, **extra)

    def _upload_bill(self, expense: str, doctype: str = PE) -> str:
        """A bill put on paid `expense` from Payment Done by someone whose bill waits for approval; its name."""
        self._set(self.uploader, doctype, expense, self._upload(self.uploader), ref="INV-PEV-1",
                  date=add_days(nowdate(), -2))
        return self._latest_bill(doctype, expense)

    def _latest_bill(self, doctype: str, expense: str) -> str:
        return next(b.name for b in bills_of(doctype, expense) if b.is_latest)

    def _as_new_user(self, profile: str, fn, *args, **kwargs):
        """`fn(*args, **kwargs)` as a new made-up user holding `profile` and its Frappe Roles (an edit dialog saves
        with the caller's permissions)."""
        email = f"t1823_{frappe.generate_hash(length=8)}@example.com"
        make_user(email, profile)
        frappe.db.commit()
        self.users.created.append(email)
        frappe.set_user(email)
        try:
            return fn(*args, **kwargs)
        finally:
            frappe.set_user("Administrator")

    def _vendor_of(self, expense: str) -> tuple:
        return frappe.db.get_value(PE, expense, ["vendor", "vendor_from_bill"])


class TestAPaidProjectExpenseTakesItsBillsVendor(ProjectExpenseVendorCase):
    def test_a_paid_project_expense_with_no_vendor_takes_its_bills_vendor_and_keeps_its_pay_to(self):
        expense = self._project_expense()
        bill = self._upload_bill(expense)

        run_reading(bill, FakeReader(bill_read()))

        self.assertEqual(frappe.db.get_value("Expense Bill", bill, "vendor"), self.bill_vendor)
        self.assertEqual(self._vendor_of(expense), (self.bill_vendor, 1))
        self.assertEqual(frappe.db.get_value(PE, expense, list(PAY_TO), as_dict=True), PAY_TO)

    def test_the_vendor_stays_when_the_reading_also_fills_the_expenses_number_and_date(self):
        """Marked as Paid with the bill alone: the Matched reading takes the Vendor and fills the empty number and
        date on the same Expense."""
        expense = self._project_expense(status="Approved")
        result = self._as_new_user(
            ACCOUNTANT, decide_expenses, [expense], "mark_paid",
            payment={"payment_date": nowdate(), "payment_ref": "UTR-1823", "payment_attachment": cloud_url("pev-utr.pdf")},
            invoice={"invoice_attachment": cloud_url("pev-paid.pdf")},
        )
        self.assertEqual(result["data"]["failed"], [])

        run_reading(self._latest_bill(PE, expense), FakeReader(bill_read()))

        self.assertEqual(frappe.db.get_value(PE, expense, "invoice_ref"), "INV-PEV-1")
        self.assertEqual(self._vendor_of(expense), (self.bill_vendor, 1))
        self.assertEqual(frappe.db.get_value(PE, expense, list(PAY_TO), as_dict=True), PAY_TO)

    def test_a_vendor_a_person_picked_is_kept_when_the_bills_vendor_differs(self):
        expense = self._project_expense(vendor=self.picked_vendor)
        bill = self._upload_bill(expense)

        run_reading(bill, FakeReader(bill_read()))

        self.assertEqual(frappe.db.get_value("Expense Bill", bill, "vendor"), self.bill_vendor)
        self.assertEqual(self._vendor_of(expense), (self.picked_vendor, 0))


class TestRejectingOrReplacingTheBillClearsABillSetVendorOnly(ProjectExpenseVendorCase):
    def _reject(self, bill: str) -> None:
        approver = self.users.make(ACCOUNTANT)
        frappe.set_user(approver)
        try:
            reject_expense_bill(bill, "Bill of another shop")
        finally:
            frappe.set_user("Administrator")

    def test_rejecting_the_bill_clears_the_vendor_it_set(self):
        expense = self._project_expense()
        bill = self._upload_bill(expense)
        run_reading(bill, FakeReader(bill_read(split=False)))  # Matched, but waits for a person
        self.assertEqual(self._vendor_of(expense), (self.bill_vendor, 1))

        self._reject(bill)

        self.assertEqual(self._vendor_of(expense), (None, 0))

    def test_rejecting_the_bill_keeps_a_vendor_a_person_picked(self):
        expense = self._project_expense(vendor=self.picked_vendor)
        bill = self._upload_bill(expense)
        run_reading(bill, FakeReader(bill_read(split=False)))

        self._reject(bill)

        self.assertEqual(self._vendor_of(expense), (self.picked_vendor, 0))

    def test_a_new_bill_replacing_it_clears_the_vendor_it_set(self):
        expense = self._project_expense()
        run_reading(self._upload_bill(expense), FakeReader(bill_read()))
        self.assertEqual(self._vendor_of(expense), (self.bill_vendor, 1))

        self._upload_bill(expense)

        self.assertEqual(self._vendor_of(expense), (None, 0))

    def test_a_new_bill_keeps_a_vendor_a_person_picked_after_a_bill_set_one(self):
        expense = self._project_expense()
        run_reading(self._upload_bill(expense), FakeReader(bill_read()))
        self._as_new_user(ADMIN_PROFILE, save_expense_edit, PE, expense, {"vendor": self.picked_vendor})
        self.assertEqual(self._vendor_of(expense), (self.picked_vendor, 0))

        self._upload_bill(expense)

        self.assertEqual(self._vendor_of(expense), (self.picked_vendor, 0))


class TestABillThatChangesItsVendorMovesABillSetVendor(ProjectExpenseVendorCase):
    """Approve re-matches a bill by the approver's GSTIN (#1820): a vendor the bill set on its paid Project Expense
    follows it, to the new Vendor or to none; a vendor a person picked stays (#1812 review, #1823 x #1820)."""

    def _approve(self, bill: str, gstin: str) -> None:
        approver = self.users.make(ACCOUNTANT)
        frappe.set_user(approver)
        try:
            approve_expense_bill(bill, **APPROVER_FIGURES, supplier_name="Test Godavari Suppliers",
                                 supplier_gstin=gstin)
        finally:
            frappe.set_user("Administrator")

    def _bill_set_vendor(self, expense: str) -> str:
        bill = self._upload_bill(expense)
        run_reading(bill, FakeReader(bill_read(split=False)))  # Matched, but waits for a person
        self.assertEqual(self._vendor_of(expense), (self.bill_vendor, 1))
        return bill

    def test_approving_with_another_gstin_moves_the_bill_set_vendor_to_the_new_one(self):
        expense = self._project_expense()
        bill = self._bill_set_vendor(expense)

        self._approve(bill, OTHER_GSTIN)

        self.assertEqual(frappe.db.get_value("Expense Bill", bill, "vendor"), self.picked_vendor)
        self.assertEqual(self._vendor_of(expense), (self.picked_vendor, 1))

    def test_approving_with_no_gstin_clears_the_bill_set_vendor(self):
        expense = self._project_expense()
        bill = self._bill_set_vendor(expense)

        self._approve(bill, "")

        self.assertIsNone(frappe.db.get_value("Expense Bill", bill, "vendor"))
        self.assertEqual(self._vendor_of(expense), (None, 0))

    def test_approving_with_another_gstin_keeps_a_vendor_a_person_picked(self):
        third = self._vendor(_gstin("24TPVXE4823K3Z"), "Test Narmada Stores")
        expense = self._project_expense(vendor=third)
        bill = self._upload_bill(expense)
        run_reading(bill, FakeReader(bill_read(split=False)))

        self._approve(bill, OTHER_GSTIN)

        self.assertEqual(self._vendor_of(expense), (third, 0))


class TestAnUnpaidProjectExpenseIsUntouchedByABill(ProjectExpenseVendorCase):
    def _bill_from_the_edit_dialog(self, expense: str) -> str:
        self._as_new_user(ACCOUNTANT, save_expense_edit, PE, expense,
                          {"invoice_attachment": cloud_url("pev-unpaid.pdf"), "invoice_ref": "INV-PEV-1"})
        return self._latest_bill(PE, expense)

    def test_an_unpaid_project_expense_with_no_vendor_gets_none_and_keeps_its_pay_to(self):
        expense = self._project_expense(status="Approved")
        bill = self._bill_from_the_edit_dialog(expense)

        run_reading(bill, FakeReader(bill_read()))

        self.assertEqual(frappe.db.get_value("Expense Bill", bill, "vendor"), self.bill_vendor)
        self.assertEqual(self._vendor_of(expense), (None, 0))
        self.assertEqual(frappe.db.get_value(PE, expense, list(PAY_TO), as_dict=True), PAY_TO)

    def test_an_unpaid_project_expenses_own_vendor_and_pay_to_stay(self):
        expense = self._project_expense(status="Approved", vendor=self.picked_vendor)
        bill = self._bill_from_the_edit_dialog(expense)

        run_reading(bill, FakeReader(bill_read()))

        self.assertEqual(self._vendor_of(expense), (self.picked_vendor, 0))
        self.assertEqual(frappe.db.get_value(PE, expense, list(PAY_TO), as_dict=True), PAY_TO)


class TestAnExpensePaidAfterItsBillWasReadTakesTheBillsVendor(ProjectExpenseVendorCase):
    """Owner ruling 1 (2026-12-04), the state reading of story 54: whenever a Project Expense becomes paid, by any
    path, with no vendor, it takes its latest bill's Vendor, unless that bill is Rejected."""

    def _read_while_unpaid(self, expense: str, read: BillRead | None = None) -> str:
        before = self._vendor_of(expense)
        self._as_new_user(ACCOUNTANT, save_expense_edit, PE, expense,
                          {"invoice_attachment": cloud_url("pev-before-paid.pdf"), "invoice_ref": "INV-PEV-1"})
        bill = self._latest_bill(PE, expense)
        run_reading(bill, FakeReader(read or bill_read()))
        self.assertEqual(frappe.db.get_value("Expense Bill", bill, "vendor"), self.bill_vendor)
        self.assertEqual(self._vendor_of(expense), before, "an unpaid expense takes no Vendor from its bill")
        return bill

    def _decide(self, expense: str, action: str, **kwargs) -> None:
        result = self._as_new_user(ACCOUNTANT, decide_expenses, [expense], action, **kwargs)
        self.assertEqual(result["data"]["failed"], [])

    def _mark_paid(self, expense: str) -> None:
        self._decide(expense, "mark_paid", payment={
            "payment_date": nowdate(), "payment_ref": "UTR-1823", "payment_attachment": cloud_url("pev-utr.pdf"),
        })

    def test_mark_as_paid_gives_an_expense_with_no_vendor_its_bills_vendor_and_keeps_its_pay_to(self):
        expense = self._project_expense(status="Approved")
        self._read_while_unpaid(expense)

        self._mark_paid(expense)

        self.assertEqual(self._vendor_of(expense), (self.bill_vendor, 1))
        self.assertEqual(frappe.db.get_value(PE, expense, list(PAY_TO), as_dict=True), PAY_TO)

    def test_mark_as_done_gives_it_too(self):
        expense = self._project_expense(status="Approved")
        self._read_while_unpaid(expense)

        self._decide(expense, "mark_done")

        self.assertEqual(frappe.db.get_value(PE, expense, "status"), "Reconciliation Pending")
        self.assertEqual(self._vendor_of(expense), (self.bill_vendor, 1))

    def test_a_vendor_a_person_picked_is_kept(self):
        expense = self._project_expense(status="Approved", vendor=self.picked_vendor)
        self._read_while_unpaid(expense)

        self._mark_paid(expense)

        self.assertEqual(self._vendor_of(expense), (self.picked_vendor, 0))

    def test_a_rejected_bill_gives_no_vendor(self):
        expense = self._project_expense(status="Approved")
        bill = self._read_while_unpaid(expense, bill_read(split=False))  # Matched, but waits for a person
        frappe.set_user(self.users.make(ACCOUNTANT))
        try:
            reject_expense_bill(bill, "Bill of another shop")
        finally:
            frappe.set_user("Administrator")

        self._mark_paid(expense)

        self.assertEqual(self._vendor_of(expense), (None, 0))

    def test_a_person_who_clears_the_vendor_of_a_paid_expense_keeps_it_cleared(self):
        expense = self._project_expense(status="Approved")
        self._read_while_unpaid(expense)
        self._mark_paid(expense)

        self._as_new_user(ADMIN_PROFILE, save_expense_edit, PE, expense, {"vendor": None})

        self.assertEqual(self._vendor_of(expense), (None, 0))


class TestANonProjectExpenseIsUnchanged(ProjectExpenseVendorCase):
    def test_a_paid_non_project_expenses_row_is_unchanged_by_its_bills_vendor(self):
        expense = self._expense(NPE, amount=AMOUNT)
        bill = self._upload_bill(expense, NPE)
        before = frappe.db.get_value(NPE, expense, "*", as_dict=True)

        run_reading(bill, FakeReader(bill_read()))

        self.assertEqual(frappe.db.get_value("Expense Bill", bill, "vendor"), self.bill_vendor)
        self.assertEqual(frappe.db.get_value(NPE, expense, "*", as_dict=True), before)
