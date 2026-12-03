# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and Contributors
# See license.txt

"""The invoice an Expense Request carries becomes its Expense's Expense bill at approval (#1818, spec #1812 story 3).

Approved in the approver's name when the approver also approves Expense bills (Admin, Accountant, Accountant Lead),
with the total, base and GST they give; Pending, read like any other bill, when an HR reviewer approved it or the
request was recorded without review. The carry-over never names the invoice field
(`flatten.request_invoice`), so the bill-writer guard test cannot see it: this module is its proof.

Every case goes through the review or the intake call and reads the bill a user would see. Every fixture is
namespaced `exr_bill_` and torn down, with the bills.

Run:
  DEVENV test --module nirmaan_stack.api.expense_requests.test_request_bill
"""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from nirmaan_stack.api.expense_requests import convert
from nirmaan_stack.api.expense_requests.create import create_expense_request
from nirmaan_stack.api.expense_requests.invoice import add_request_invoice
from nirmaan_stack.api.expense_requests.read import get_my_expense_requests
from nirmaan_stack.api.expense_requests.review import approve_expense_request
from nirmaan_stack.api.expense_requests.test_expense_requests import _make_user
from nirmaan_stack.api.expenses.expense_bill_fixture import REQUEST_SUPPLIER_GSTIN, capture_jobs, purge_expense_bills
from nirmaan_stack.api.payees.payee_fixture import clean_each
from nirmaan_stack.services import expense_request_routing as routing
from nirmaan_stack.services.expense_bills import BILL_DOCTYPE as BILL
from nirmaan_stack.services.expense_bills import approval
from nirmaan_stack.services.expense_type_flag_guard import ExpenseTypeFlagGuard

def _delete_if_there(doctype: str, name: str) -> None:
	if frappe.db.exists(doctype, name):
		frappe.delete_doc(doctype, name, force=True, ignore_permissions=True)


PM_USER = "exr_bill_pm@example.com"
ADMIN_USER = "exr_bill_admin@example.com"
HR_USER = "exr_bill_hr@example.com"
ACC_USER = "exr_bill_acc@example.com"
USERS = (PM_USER, ADMIN_USER, HR_USER, ACC_USER)

PM_PROFILE = "Nirmaan Project Manager Profile"
HR_PROFILE = "Nirmaan HR Executive Profile"
ADMIN_PROFILE = "Nirmaan Admin Profile"
NON_PROJECT_TYPE = "Travel Expenses (Bus)"     # raised with no project; its flags are the site's (#1677)

BILL_FILE = "/private/files/exr_bill_test_bus_ticket.pdf"
LATER_FILE = "/private/files/exr_bill_test_later.pdf"
FIGURES = {"invoice_amount": "1180", "invoice_base_amount": "1000", "invoice_gst_amount": "180",
           "supplier_name": "Made Up Travels", "supplier_gstin": REQUEST_SUPPLIER_GSTIN}


class TestTheRequestsInvoiceBecomesAnExpenseBill(ExpenseTypeFlagGuard, FrappeTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		_make_user(PM_USER, PM_PROFILE, ("Nirmaan Project Manager",))
		_make_user(ADMIN_USER, ADMIN_PROFILE, ("System Manager",))
		_make_user(HR_USER, HR_PROFILE, ("Nirmaan HR Executive",))
		_make_user(ACC_USER, "Nirmaan Accountant Profile", ("Nirmaan Accountant",))
		# Who may raise a type is master data; grant the profiles for the run and remove exactly the rows added.
		cls.granted_roles = []
		for profile in (PM_PROFILE, ADMIN_PROFILE):
			if frappe.db.exists("Expense Type Role", {"parent": NON_PROJECT_TYPE, "parenttype": "Expense Type",
			                                          "role_profile": profile}):
				continue
			row = frappe.get_doc({
				"doctype": "Expense Type Role", "name": frappe.generate_hash(length=10),
				"parent": NON_PROJECT_TYPE, "parenttype": "Expense Type",
				"parentfield": "allowed_roles", "role_profile": profile, "idx": 99,
			})
			row.db_insert()
			cls.granted_roles.append(row.name)
		frappe.db.commit()

	@classmethod
	def tearDownClass(cls):
		frappe.set_user("Administrator")
		# Each scope in its own step, rolled back first and committed after (`payee_fixture.clean_each`): one failure
		# strands nothing else, and is reported.
		clean_each(cls._clean_up_steps())
		super().tearDownClass()

	@classmethod
	def _clean_up_steps(cls):
		"""The clean-up, one `(label, step)` per scope. A generator: what it reads, it reads after the rollback."""
		yield "granted Expense Type Roles", lambda: frappe.db.delete("Expense Type Role", {"name": ["in", cls.granted_roles]})
		for request in frappe.get_all("Expense Request", filters={"owner": ["in", list(USERS)]}, pluck="name"):
			for dt in ("Project Expenses", "Non Project Expenses"):
				expenses = frappe.get_all(dt, filters={"request_id": request}, pluck="name")
				yield f"bills of {request}'s {dt}", lambda e=expenses: purge_expense_bills(e)
				for expense in expenses:
					yield f"{dt} {expense}", lambda d=dt, n=expense: _delete_if_there(d, n)
			yield f"Expense Request {request}", lambda n=request: (
				frappe.db.delete("Nirmaan Notifications", {"document": "Expense Request", "docname": n}),
				_delete_if_there("Expense Request", n),
			)
		for email in USERS:
			for dt in ("Nirmaan Users", "User"):
				yield f"{dt} {email}", lambda d=dt, n=email: _delete_if_there(d, n)

	def setUp(self):
		frappe.set_user("Administrator")
		routing.clear_cache()
		self.jobs = capture_jobs(self)

	def tearDown(self):
		routing.clear_cache()
		frappe.set_user("Administrator")

	def _as(self, user, fn, *args, **kw):
		frappe.set_user(user)
		try:
			return fn(*args, **kw)
		finally:
			frappe.set_user("Administrator")

	def _raise(self, user=PM_USER, amount=1180) -> dict:
		return self._as(user, create_expense_request, expense_type=NON_PROJECT_TYPE, amount=amount, source_data={
			"responses": {"detail": {"description": "bus to site"},
			              "invoice": {"invoice_date": "2026-10-01", "invoice_ref": "BUS-18"}},
			"attachments": {"invoice": [BILL_FILE]},
		})

	def _bills(self, out: dict) -> list:
		return frappe.get_all(BILL, filters={"expense_doctype": out["created_expense_doctype"],
		                                     "expense": out["created_expense"]}, fields=["*"])

	def test_an_accountants_approval_gives_a_bill_approved_in_their_name_with_their_figures(self):
		out = self._as(ACC_USER, approve_expense_request, self._raise()["name"], **FIGURES)

		[bill] = self._bills(out)
		self.assertEqual((bill.bill_file, bill.status, bill.approved_by, bill.uploaded_by, bill.invoice_no),
		                 (BILL_FILE, "Approved", ACC_USER, PM_USER, "BUS-18"))
		self.assertEqual((float(bill.invoice_amount), float(bill.invoice_base_amount), float(bill.invoice_gst_amount),
		                  bill.supplier_gstin), (1180.0, 1000.0, 180.0, REQUEST_SUPPLIER_GSTIN))
		self.assertEqual(
			frappe.db.get_value(out["created_expense_doctype"], out["created_expense"], ["invoice_attachment", "owner"]),
			(BILL_FILE, PM_USER))

	def test_a_bill_approver_must_give_the_figures(self):
		name = self._raise()["name"]

		with self.assertRaisesRegex(frappe.ValidationError, "total"):
			self._as(ADMIN_USER, approve_expense_request, name)

		self.assertEqual(frappe.db.get_value("Expense Request", name, "status"), "Pending Approval")

	def test_the_review_list_says_when_approval_approves_the_bill_at_once(self):
		name = self._raise()["name"]

		def offered(user):
			rows = self._as(user, get_my_expense_requests)["requests"]
			return next(r for r in rows if r["name"] == name)["approves_bill_at_once"]

		self.assertEqual((offered(ACC_USER), offered(HR_USER)), (True, False))

	def test_the_review_list_asks_who_approves_bills_once_and_reads_no_form_per_row(self):
		"""No N+1 (#1812 review): the caller's bill-approver role is read once per page, and each row's form comes from
		the page's one read of the forms."""
		names = {self._raise()["name"], self._raise()["name"]}
		role_reads = []
		real = approval.has_role_profile

		def counting(*args, **kwargs):
			role_reads.append(args)
			return real(*args, **kwargs)

		with patch.object(approval, "has_role_profile", counting), \
				patch.object(convert, "governing_form", side_effect=AssertionError("a form read per row")):
			rows = self._as(ACC_USER, get_my_expense_requests)["requests"]

		self.assertEqual({r["name"]: r["approves_bill_at_once"] for r in rows if r["name"] in names},
		                 dict.fromkeys(names, True))
		self.assertEqual(len(role_reads), 1)

	def test_an_hr_reviewers_approval_gives_a_pending_bill(self):
		out = self._as(HR_USER, approve_expense_request, self._raise()["name"])

		[bill] = self._bills(out)
		self.assertEqual((bill.status, bill.approved_by, bill.bill_check, bill.uploaded_by),
		                 ("Pending", None, "Checking", PM_USER))
		self.assertEqual(float(bill.line_amount), 1180.0)

	def test_a_request_recorded_without_review_gives_a_pending_bill(self):
		res = self._raise(user=ADMIN_USER)

		expense = frappe.get_all("Non Project Expenses", filters={"request_id": res["name"]}, pluck="name")
		self.assertEqual(len(expense), 1)
		[bill] = frappe.get_all(BILL, filters={"expense": expense[0]}, fields=["status", "approved_by", "uploaded_by"])
		self.assertEqual((bill.status, bill.approved_by, bill.uploaded_by), ("Pending", None, ADMIN_USER))

	def test_the_raiser_adding_the_invoice_later_lands_a_pending_bill(self):
		name = self._as(PM_USER, create_expense_request, expense_type=NON_PROJECT_TYPE, amount=1180, source_data={
			"responses": {"detail": {"description": "bus to site"}}})["name"]
		out = self._as(ACC_USER, approve_expense_request, name)
		self.assertEqual(self._bills(out), [])

		self._as(PM_USER, add_request_invoice, name, invoice_attachment=LATER_FILE, invoice_ref="BUS-19")

		[bill] = self._bills(out)
		self.assertEqual((bill.bill_file, bill.status, bill.uploaded_by, bill.invoice_no),
		                 (LATER_FILE, "Pending", PM_USER, "BUS-19"))
		self.assertEqual(
			frappe.db.get_value(out["created_expense_doctype"], out["created_expense"], "invoice_attachment"), LATER_FILE)
