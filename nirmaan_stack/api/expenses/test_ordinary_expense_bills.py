# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""One door (#1818, spec #1812, GLOSSARY *Expense bill*): every invoice put on an ordinary expense (paid by bank, not
from a wallet or card) becomes an Expense bill, compared with the expense's own amount.

DB tests: `DEVENV test --module nirmaan_stack.api.expenses.test_ordinary_expense_bills`. Each path a person uses is
driven through its endpoint: Mark as Paid, the Payment Done upload, the raiser adding the invoice later and the expense
edit dialogs' save. Expense Request approval has its own module (`api/expense_requests/test_request_bill`). The reader
is replaced and `frappe.enqueue` captured (`test_expense_bills`).
"""

import json
from datetime import date
from decimal import Decimal

import frappe
from frappe.utils import add_days, nowdate

from nirmaan_stack.api.approvals.expense_actions import decide_expenses
from nirmaan_stack.api.expenses.all_expense_bills import get_all_expense_bills
from nirmaan_stack.api.expenses.expense_bill_approval import get_pending_expense_bills
from nirmaan_stack.api.expenses.expense_edit import save_expense_edit
from nirmaan_stack.api.expenses.paid_invoice import set_paid_expense_invoice
from nirmaan_stack.api.expenses.card_invoices import attach_card_invoice
from nirmaan_stack.api.expenses.test_card_invoices import NPE, PROCUREMENT, CardInvoiceCase
from nirmaan_stack.api.expenses.test_expense_bills import (
    APPROVER_FIGURES,
    READ_SPLIT,
    FakeReader,
    bills_of,
    readings_queued,
    run_reading,
)
from nirmaan_stack.api.expenses.test_paid_expense_bill import ReplaceOnPaymentDone
from nirmaan_stack.api.outflow_import.test_card_import import purge_records
from nirmaan_stack.api.outflow_import.test_skip_row import ACCOUNTANT, ACCOUNTANT_LEAD
from nirmaan_stack.cloud_file_fixture import cloud_url
from nirmaan_stack.integrations.controllers.test_nirmaan_users import make_user
from nirmaan_stack.services.expense_bills import BILL_DOCTYPE as BILL
from nirmaan_stack.services.expense_bills.bill_check import BillRead

TYPED_DATE = add_days(nowdate(), -3)


class OrdinaryExpenseCase(ReplaceOnPaymentDone, CardInvoiceCase):
    """A Non Project Expense raised by hand: no Cashbook batch, no card statement."""

    def _ordinary(self, status: str = "Approved", amount: float = 2360, **extra) -> str:
        return self._expense(None, amount=amount, status=status, **extra)

    def _editor(self, profile: str) -> str:
        """A made-up user holding `profile` and its Frappe Roles: an edit dialog saves with the caller's permissions."""
        email = f"t1818_{frappe.generate_hash(length=8)}@example.com"
        make_user(email, profile)
        frappe.db.commit()
        self.users.created.append(email)
        return email


class TestTheEditDialogs(OrdinaryExpenseCase):
    """The Project and Non Project Expense edit dialogs save through `expense_edit.save_expense_edit`."""

    def test_an_invoice_uploaded_in_the_edit_dialog_becomes_a_pending_bill_beside_the_other_edits(self):
        expense = self._ordinary()
        accountant = self._editor(ACCOUNTANT)
        url = cloud_url("edited-bill.pdf")

        self._as(accountant, save_expense_edit, NPE, expense, {
            "description": "Diesel for the site generator", "invoice_attachment": url, "invoice_ref": "OB-7",
            "invoice_date": TYPED_DATE,
        })

        self.assertEqual(frappe.db.get_value(NPE, expense, ["description", "invoice_attachment", "invoice_ref"]),
                         ("Diesel for the site generator", url, "OB-7"))
        [bill] = bills_of(NPE, expense)
        self.assertEqual((bill.bill_file, bill.status, bill.uploaded_by, bill.invoice_no, float(bill.line_amount)),
                         (url, "Pending", accountant, "OB-7", 2360.0))

    def test_removing_the_invoice_lands_no_bill(self):
        expense = self._ordinary()
        accountant = self._editor(ACCOUNTANT)
        self._as(accountant, save_expense_edit, NPE, expense, {"invoice_attachment": cloud_url("first.pdf")})

        self._as(accountant, save_expense_edit, NPE, expense, {"invoice_attachment": None, "invoice_ref": None})

        self.assertIsNone(frappe.db.get_value(NPE, expense, "invoice_attachment"))
        self.assertEqual(len(bills_of(NPE, expense)), 1)

    def test_removing_the_invoice_retires_its_bill_so_none_waits_for_approval(self):
        """An Expense with no invoice keeps no bill waiting (#1818 review): Remove retires it, as a new bill would."""
        expense = self._ordinary()
        accountant = self._editor(ACCOUNTANT)
        self._as(accountant, save_expense_edit, NPE, expense, {"invoice_attachment": cloud_url("removed.pdf")})
        [bill] = bills_of(NPE, expense)
        run_reading(bill.name, FakeReader(BillRead(Decimal("1250.00"), "READ-RM", date(2026, 9, 9))))
        self.assertIn(bill.name, [r["name"] for r in self._as(accountant, get_pending_expense_bills, "other")])

        self._as(accountant, save_expense_edit, NPE, expense, {"invoice_attachment": None, "invoice_ref": None})

        self.assertEqual(frappe.db.get_value(BILL, bill.name, ["status", "is_latest"]), ("Pending", 0))
        self.assertNotIn(bill.name, [r["name"] for r in self._as(accountant, get_pending_expense_bills, "other")])

    def test_a_person_who_may_not_edit_the_expense_is_refused_and_nothing_lands(self):
        expense = self._ordinary(status="Paid")
        accountant = self._editor(ACCOUNTANT)  # an Accountant does not edit a Paid expense

        with self.assertRaises(frappe.PermissionError):
            self._as(accountant, save_expense_edit, NPE, expense, {"invoice_attachment": cloud_url("late.pdf")})

        frappe.db.rollback()
        self.assertEqual(bills_of(NPE, expense), [])



class TestAJoinedInvoice(OrdinaryExpenseCase):
    """Two or more files picked in an expense dialog are joined into one PDF, and the save sends how many (owner,
    2026-12-05): its Expense bill is Not checked at once, against the expense's own amount, and never read, as a
    Cashbook bill merged from several bill links is. One file is read as any bill is."""

    def test_one_file_from_the_edit_dialog_is_read(self):
        expense = self._ordinary()

        self._as(self._editor(ACCOUNTANT), save_expense_edit, NPE, expense,
                 {"invoice_attachment": cloud_url("one.pdf")}, bill_count=1)

        [bill] = bills_of(NPE, expense)
        self.assertEqual(bill.bill_check, "Checking")
        self.assertEqual(readings_queued(self.jobs), [("long", bill.name)])

    def test_two_files_joined_in_the_edit_dialog_are_not_checked_and_never_read(self):
        expense = self._ordinary()

        self._as(self._editor(ACCOUNTANT), save_expense_edit, NPE, expense,
                 {"invoice_attachment": cloud_url("joined.pdf"), "invoice_ref": "J-2"}, bill_count=2)

        [bill] = bills_of(NPE, expense)
        self.assertEqual((bill.bill_check, bill.status, float(bill.line_amount), bill.invoice_no),
                         ("Not checked", "Pending", 2360.0, "J-2"))
        self.assertEqual(readings_queued(self.jobs), [])

    def test_two_files_joined_on_payment_done_are_not_checked_and_approved_with_the_figures_given(self):
        expense = self._ordinary(status="Paid", amount=1180)
        lead = self.users.make(ACCOUNTANT_LEAD)

        self._as(lead, set_paid_expense_invoice, NPE, expense, self._upload(lead), "J-3", TYPED_DATE,
                 bill_count=2, **APPROVER_FIGURES)

        [bill] = bills_of(NPE, expense)
        self.assertEqual((bill.bill_check, bill.status, bill.approved_by), ("Not checked", "Approved", lead))
        self.assertEqual((float(bill.invoice_base_amount), float(bill.invoice_gst_amount)), (1000.0, 180.0))
        self.assertEqual(readings_queued(self.jobs), [])

    def test_two_files_joined_for_a_card_spend_are_not_checked(self):
        spend = self._expense(self.statement)

        self._as(self.users.make(PROCUREMENT), attach_card_invoice, spend, cloud_url("joined-card.pdf"),
                 bill_count=2)

        [bill] = bills_of(NPE, spend)
        self.assertEqual(bill.bill_check, "Not checked")
        self.assertEqual(readings_queued(self.jobs), [])

class TestMarkAsPaid(OrdinaryExpenseCase):
    def test_the_invoice_given_with_mark_as_paid_becomes_a_pending_bill_compared_with_the_expense_amount(self):
        expense = self._ordinary()
        accountant = self.users.make(ACCOUNTANT)
        url = cloud_url("paid-with-bill.pdf")

        result = self._as(
            accountant, decide_expenses, [expense], "mark_paid",
            payment={"payment_date": nowdate(), "payment_ref": "UTR-1818", "payment_attachment": cloud_url("utr.pdf")},
            invoice={"invoice_attachment": url, "invoice_ref": "OB-1", "invoice_date": TYPED_DATE},
        )

        self.assertEqual(result["data"]["failed"], [])
        self.assertEqual(frappe.db.get_value(NPE, expense, ["status", "invoice_attachment"]), ("Paid", url))
        [bill] = bills_of(NPE, expense)
        self.assertEqual(
            (bill.bill_file, bill.status, bill.uploaded_by, bill.statement_line, float(bill.line_amount), bill.invoice_no),
            (url, "Pending", accountant, None, 2360.0, "OB-1"),
        )
        self.assertEqual(readings_queued(self.jobs), [("long", bill.name)])


class TestBillCheck(OrdinaryExpenseCase):
    """An ordinary expense's bill is compared with the expense's own amount, even when bank lines settle it (a part of
    it here), since it has no statement line of its own (spec #1812 story 5)."""

    def setUp(self):
        super().setUp()
        self.expense = self._ordinary(status="Paid")
        self._settle_part(self.expense, 1180)

    def _settle_part(self, expense: str, amount: float) -> None:
        batch = frappe.get_doc({"doctype": "Outflow Import Batch", "source": "ICICI Bank Statement"}).insert(
            ignore_permissions=True).name
        self.addCleanup(self._purge_batch, batch)
        line = frappe.get_doc(
            {"doctype": "Outflow Import Row", "import_batch": batch, "transfer_id": "UTR18180001", "amount": amount,
             "row_status": "Settled", "direction": "Debit"}).insert(ignore_permissions=True).name
        frappe.get_doc(
            {"doctype": "Outflow Row Match", "import_row": line, "import_batch": batch, "source": "ICICI Bank Statement",
             "transfer_id": "UTR18180001", "target_doctype": NPE, "target_name": expense, "target_amount": amount,
             "match_kind": "Settled", "match_basis": "reference", "created_by_import": 1}
        ).insert(ignore_permissions=True)
        frappe.db.commit()

    def _purge_batch(self, batch: str) -> None:
        frappe.db.rollback()
        for doctype, field in (("Outflow Row Match", "import_batch"), ("Outflow Import Row", "import_batch"),
                               ("Outflow Import Batch", "name")):
            purge_records(doctype, frappe.get_all(doctype, filters={field: batch}, pluck="name"))

    def _bill(self) -> str:
        self._replace(self.users.make(ACCOUNTANT), NPE, self.expense)
        return bills_of(NPE, self.expense)[-1].name

    def test_a_bill_for_the_expense_amount_is_matched(self):
        name = self._bill()
        self.assertEqual(frappe.db.get_value(BILL, name, ["statement_line", "line_amount"]), (None, 2360.0))

        run_reading(name, FakeReader(BillRead(Decimal("2360.00"), "READ-18", date(2026, 9, 9), **READ_SPLIT)))

        self.assertEqual(frappe.db.get_value(BILL, name, ["bill_check", "status"]), ("Matched", "Approved"))

    def test_a_bill_for_the_bank_lines_amount_is_mismatched_against_the_expense(self):
        name = self._bill()

        run_reading(name, FakeReader(BillRead(Decimal("1180.00"), "READ-18", date(2026, 9, 9))))

        self.assertEqual(
            frappe.db.get_value(BILL, name, ["bill_check", "bill_check_reason"]),
            ("Mismatched", "The bill's total is ₹1,180.00; the expense is ₹2,360.00."),
        )


class TestPaymentDone(OrdinaryExpenseCase):
    """The Payment Done upload on a paid ordinary expense follows the rule it follows on a wallet or card spend
    (spec #1812 story 18): an Admin's or Accountant Lead's new bill is approved at once with their figures."""

    def test_an_accountant_leads_new_bill_is_approved_at_once_with_their_figures(self):
        expense = self._ordinary(status="Paid", amount=1180)
        lead = self.users.make(ACCOUNTANT_LEAD)

        url = self._replace(lead, NPE, expense)

        [bill] = bills_of(NPE, expense)
        self.assertEqual((bill.bill_file, bill.status, bill.approved_by), (url, "Approved", lead))
        self.assertEqual((float(bill.invoice_base_amount), float(bill.invoice_gst_amount)), (1000.0, 180.0))
        self.assertEqual(frappe.db.get_value(NPE, expense, "invoice_attachment"), url)

    def test_an_approver_must_give_the_figures(self):
        expense = self._ordinary(status="Paid", amount=1180)
        lead = self.users.make(ACCOUNTANT_LEAD)
        url = self._upload(lead)

        with self.assertRaisesRegex(frappe.ValidationError, "total"):
            self._as(lead, set_paid_expense_invoice, NPE, expense, url, "OB-2", TYPED_DATE)

    def test_an_accountants_new_bill_waits(self):
        expense = self._ordinary(status="Paid", amount=1180)
        accountant = self.users.make(ACCOUNTANT)

        self._replace(accountant, NPE, expense)

        [bill] = bills_of(NPE, expense)
        self.assertEqual((bill.status, bill.approved_by, bill.bill_check), ("Pending", None, "Checking"))


class TestARefundTakesNoBill(OrdinaryExpenseCase):
    def test_a_card_refunds_invoice_is_written_on_it_and_lands_no_bill(self):
        refund = self._expense(self.statement, amount=-412.5, serno="70000000009")
        lead = self.users.make(ACCOUNTANT_LEAD)

        url = self._replace(lead, NPE, refund)

        self.assertEqual(bills_of(NPE, refund), [])
        self.assertEqual(frappe.db.get_value(NPE, refund, "invoice_attachment"), url)
        self.assertEqual(readings_queued(self.jobs), [])


class TestTheOtherExpensesPill(OrdinaryExpenseCase):
    """All Invoices and Pending Approval list ordinary expenses' bills under Other expenses (spec #1812 story 6)."""

    def setUp(self):
        super().setUp()
        self.accountant = self.users.make(ACCOUNTANT)
        self.ordinary = self._ordinary(status="Paid", amount=1180)
        self._replace(self.accountant, NPE, self.ordinary)
        self.bill = bills_of(NPE, self.ordinary)[-1].name
        run_reading(self.bill, FakeReader(BillRead(Decimal("1250.00"), "READ-20", date(2026, 9, 9))))
        self.card = self._expense(self.statement, amount=1180, serno="70000000020")
        self._replace(self.accountant, NPE, self.card)

    def _all(self, kind: str) -> set[str]:
        page = self._as(self.accountant, get_all_expense_bills, doctype=BILL,
                        filters=json.dumps([["kind", "=", kind], ["expense", "in", [self.ordinary, self.card]]]),
                        limit_start=0, limit_page_length=50)
        return {r["name"] for r in page["data"]}

    def _pending(self, kind: str) -> dict:
        return {r["name"]: r for r in self._as(self.accountant, get_pending_expense_bills, kind)}

    def test_all_invoices_lists_an_ordinary_expenses_bill_under_other_expenses_only(self):
        card_bill = bills_of(NPE, self.card)[-1].name
        self.assertEqual(self._all("other"), {self.bill})
        self.assertEqual(self._all("card"), {card_bill})

    def test_pending_approval_lists_a_waiting_ordinary_bill_under_other_expenses(self):
        row = self._pending("other")[self.bill]

        self.assertEqual((row["expense"], row["bill_check"], float(row["line_amount"])),
                         (self.ordinary, "Mismatched", 1180.0))
        self.assertNotIn(self.bill, self._pending("card"))
        self.assertNotIn(self.bill, self._pending("cashbook"))
