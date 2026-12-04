# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and Contributors
# See license.txt

"""Expense Request API — create, the server-side review gate, and the ledger row it mints.

⚠️ These run against the LIVE localhost site, so every fixture is namespaced `exr_test_` and
torn down. Nothing here may touch a production row.

Run:
  bench --site localhost run-tests --app nirmaan_stack \
    --module nirmaan_stack.api.expense_requests.test_expense_requests
"""

import json
import os

import frappe
from frappe.tests.utils import FrappeTestCase

from nirmaan_stack.api.expense_requests.create import create_expense_request
from nirmaan_stack.api.expense_requests.read import (
	get_expense_format,
	get_my_expense_requests,
	get_request_catalog,
)
from nirmaan_stack.api.expense_requests.update import update_expense_request
from nirmaan_stack.api.expense_requests.review import (
	approve_expense_request,
	reject_expense_request,
)
from nirmaan_stack.api.expenses.expense_bill_fixture import APPROVER_FIGURES, purge_request_bills
from nirmaan_stack.services import expense_request_routing as routing
from nirmaan_stack.services.approval_tiers import TIER_AUTO_APPROVE_BELOW
from nirmaan_stack.services.payees.pay_to import PAY_TO_FIELDS
from nirmaan_stack.integrations.controllers.test_nirmaan_users import set_role_copy_for_test
from nirmaan_stack.services.expense_type_flag_guard import ExpenseTypeFlagGuard

PM_USER = "exr_test_pm@example.com"
PM2_USER = "exr_test_pm2@example.com"
HR_USER = "exr_test_hr@example.com"
ACC_USER = "exr_test_acc@example.com"
HRL_USER = "exr_test_hrl@example.com"

# Real types, used for their seeded roles and forms. Their flags are the site's (Bus is project=1 on
# some sites), so a test ABOUT a type's kind makes its own type (`_own_type`, #1677). PROJECT_TYPE is
# only relied on to accept a project; NON_PROJECT_TYPE, to accept none.
PROJECT_TYPE = "Rent/PG for Staff"
NON_PROJECT_TYPE = "Travel Expenses (Bus)"
PM_PROFILE = "Nirmaan Project Manager Profile"
# The answers of a type with no form: its Description.
STANDARD_ANSWERS = {"responses": {"detail": {"description": "test req"}}}

#: The auto-approve line, read from the rule (services/approval_tiers) so a moved line moves these
#: tests with it. The rule is a strict `<`: an amount AT the line needs L1, one rupee below it does not.
AT_THE_LINE = int(TIER_AUTO_APPROVE_BELOW)
BELOW_THE_LINE = AT_THE_LINE - 1
ABOVE_THE_LINE = AT_THE_LINE + 5000


def _make_user(email: str, profile: str, roles: tuple[str, ...]):
	"""Create a test actor on BOTH axes, because they are genuinely separate.

	`Nirmaan Users.role_profile` is what this feature's gates read; Frappe's DocPerms read
	the User's ROLES. Nothing syncs them, so a fixture that sets only one passes every check
	on that axis and fails on the other.

	⚠️ Inserting the User ALSO creates the `Nirmaan Users` row — `create_user_profile` is
	wired to User `after_insert`. Never insert that row here (PK collision); set the profile
	on the auto-created one, AFTER `add_roles` (which saves the User and fires
	`on_user_update`).

	The User ends with exactly `roles`: a role an earlier run left on the same email is removed, so
	a user that survived a failed clean-up never keeps a right the test means it to lack.
	"""
	if not frappe.db.exists("User", email):
		u = frappe.new_doc("User")
		u.update({"email": email, "first_name": email.split("@")[0], "send_welcome_email": 0})
		u.flags.no_welcome_mail = True
		u.insert(ignore_permissions=True)
	user = frappe.get_doc("User", email)
	stale = [r.role for r in user.roles if r.role not in roles]
	if stale:
		user.remove_roles(*stale)
	user.add_roles(*roles)
	set_role_copy_for_test(email, profile)


class TestExpenseRequests(ExpenseTypeFlagGuard, FrappeTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		for email, profile, roles in (
			(PM_USER, "Nirmaan Project Manager Profile", ("Nirmaan Project Manager",)),
			(PM2_USER, "Nirmaan Project Manager Profile", ("Nirmaan Project Manager",)),
			# DELIBERATELY without System Manager. The real HR Executive Profile carries it
			# but HR LEAD does not, and the domain doc warns HR's write access on the
			# ledgers only works via that accident. Testing the strict case proves this
			# feature's own DocPerms stand alone.
			(HR_USER, "Nirmaan HR Executive Profile", ("Nirmaan HR Executive",)),
			# The real profiles' roles, WITHOUT System Manager -- so raising a request proves
			# the Expense Request `create` DocPerm on the role itself.
			(ACC_USER, "Nirmaan Accountant Profile", ("Nirmaan Accountant",)),
			(HRL_USER, "Nirmaan HR Lead Profile", ("Nirmaan HR Executive", "Nirmaan HR Lead")),
		):
			_make_user(email, profile, roles)

		# The suite raises requests as a PM on these REAL types, but who may see a type is
		# master data (`allowed_roles`) and the owner's mapping leaves most of them Admin only.
		# So the PM profile is granted for the run and exactly the rows added are removed after
		# -- never a reset of the type's own list.
		cls.granted_roles = []
		for t in (PROJECT_TYPE, NON_PROJECT_TYPE, "Hotel Expenses"):
			if frappe.db.exists("Expense Type Role", {"parent": t, "parenttype": "Expense Type",
			                                          "role_profile": PM_PROFILE}):
				continue
			row = frappe.get_doc({
				"doctype": "Expense Type Role", "name": frappe.generate_hash(length=10),
				"parent": t, "parenttype": "Expense Type", "parentfield": "allowed_roles",
				"role_profile": PM_PROFILE, "idx": 99,
			})
			row.db_insert()
			cls.granted_roles.append(row.name)

		p = frappe.new_doc("Projects")
		p.project_name = f"exr_test_{frappe.generate_hash(length=6)}"
		p.project_start_date = frappe.utils.now()[:19]
		p.project_end_date = frappe.utils.add_to_date(frappe.utils.now()[:19], years=1)[:19]
		p.project_scopes = {"scopes": []}
		p.insert(ignore_permissions=True)
		cls.project = p.name
		frappe.db.commit()

	@classmethod
	def tearDownClass(cls):
		frappe.set_user("Administrator")
		for n in cls.granted_roles:
			frappe.db.delete("Expense Type Role", {"name": n})
		requests = frappe.get_all("Expense Request", pluck="name",
		                          filters={"owner": ["in", [PM_USER, PM2_USER, HR_USER,
		                                                    ACC_USER, HRL_USER]]})
		# Only the ledger rows born from this suite's own requests: other rows on the site
		# (a browser walk's, say) carry the same "[EXR-" description and must survive.
		# Deleting a row also deletes its request, so the rows go first.
		# ⚠️ NEVER `requests or [""]`: `request_id` is a nullable Link, so `["in", [""]]` renders as
		# `ifnull(request_id, '') in ('')` and matches every expense raised without a request.
		for dt in ("Project Expenses", "Non Project Expenses") if requests else ():
			for r in frappe.get_all(dt, filters={"request_id": ["in", requests]}):
				frappe.delete_doc(dt, r.name, force=True, ignore_permissions=True)
		for name in requests:
			for n in frappe.get_all("Nirmaan Notifications",
			                        filters={"document": "Expense Request", "docname": name}):
				frappe.delete_doc("Nirmaan Notifications", n.name, force=True,
				                  ignore_permissions=True)
			if frappe.db.exists("Expense Request", name):
				frappe.delete_doc("Expense Request", name, force=True, ignore_permissions=True)
		frappe.delete_doc("Projects", cls.project, force=True, ignore_permissions=True)
		for email in (PM_USER, PM2_USER, HR_USER, ACC_USER, HRL_USER):
			for dt in ("Nirmaan Users", "User"):
				if frappe.db.exists(dt, email):
					frappe.delete_doc(dt, email, force=True, ignore_permissions=True)
		frappe.db.commit()
		super().tearDownClass()

	def setUp(self):
		frappe.set_user("Administrator")
		routing.clear_cache()

	def tearDown(self):
		routing.clear_cache()
		frappe.set_user("Administrator")

	# --- helpers -------------------------------------------------------------

	def _raise_as(self, user, **kw):
		"""Raise a request the way the DIALOG does.

		The doctype has NO `description` field -- a format-less description is folded into
		`source_data` under the synthetic `detail.description` key. This helper does the
		same, so `description=` still reads naturally in a test and still exercises the one
		path the product uses. An explicit `source_data=` wins.
		"""
		frappe.set_user(user)
		payload = {"expense_type": NON_PROJECT_TYPE, "amount": 4300}
		desc = kw.pop("description", "test req")
		if desc and "source_data" not in kw:
			kw["source_data"] = {"responses": {"detail": {"description": desc}}}
		payload.update(kw)
		try:
			return create_expense_request(**payload)
		finally:
			frappe.set_user("Administrator")

	def _set_format(self, expense_type: str, fmt: str | None):
		"""Set a type's format for one test, restoring the ORIGINAL afterwards.

		⚠️ NOT `addCleanup(..., None)`. These suites run against the LIVE site, and the
		shipped accommodation/travel formats live on these very types -- resetting to a
		hardcoded None silently wiped one of them, which is precisely the failure the
		capture-the-original rule exists to prevent.
		"""
		# The "Enable Source" switch follows the format, so a test that sets one exercises
		# it whatever the site's switch happens to say. Both are captured and restored.
		original = frappe.db.get_value(
			"Expense Type", expense_type, ["source_format", "source_format_enabled"], as_dict=True
		)
		frappe.db.set_value("Expense Type", expense_type,
		                    {"source_format": fmt, "source_format_enabled": 1 if fmt else 0})
		self.addCleanup(
			frappe.db.set_value, "Expense Type", expense_type,
			{"source_format": original.source_format,
			 "source_format_enabled": original.source_format_enabled},
		)

	# --- create --------------------------------------------------------------

	def test_create_lands_at_pending_approval(self):
		res = self._raise_as(PM_USER)
		self.assertEqual(res["status"], "Pending Approval")
		self.assertIsNone(res["projects"])

	def test_unknown_type_is_refused(self):
		frappe.set_user(PM_USER)
		with self.assertRaises(frappe.PermissionError):
			create_expense_request(expense_type="Definitely Not A Type", amount=100)
		frappe.set_user("Administrator")

	# A test of a type's KIND makes its own type: a real type's flags are the site's to change (#1677).

	def test_project_type_requires_a_project(self):
		project_type = self._own_type(project=1, non_project=0)
		with self.assertRaises(frappe.ValidationError):
			self._raise_as(PM_USER, expense_type=project_type, amount=5000)

	def test_non_project_type_refuses_a_project(self):
		non_project_type = self._own_type(project=0, non_project=1)
		with self.assertRaises(frappe.ValidationError):
			self._raise_as(PM_USER, expense_type=non_project_type, projects=self.project)

	def test_both_flag_type_accepts_either(self):
		both_type = self._own_type(project=1, non_project=1)
		a = self._raise_as(PM_USER, expense_type=both_type, amount=200)
		b = self._raise_as(PM_USER, expense_type=both_type, amount=200, projects=self.project)
		self.assertIsNone(a["projects"])
		self.assertEqual(b["projects"], self.project)

	def test_source_data_accepts_an_object_and_stores_json(self):
		res = self._raise_as(PM_USER, source_data={
			"responses": {"detail": {"description": "two nights"}, "stay": {"nights": 2}}})
		stored = frappe.db.get_value("Expense Request", res["name"], "source_data")
		self.assertIn('"nights"', stored)

	def test_source_data_is_optional(self):
		"""On a type with a form: a type with none needs its Description (#1501)."""
		formed = self._own_type(fmt=json.dumps({"templateId": "exr-test-opt", "templateVersion": 1,
		                                        "sections": []}), enabled=1)
		res = self._raise_as(PM_USER, expense_type=formed, description=None)
		self.assertIsNone(frappe.db.get_value("Expense Request", res["name"], "source_data"))

	def test_a_format_less_request_stores_its_description_in_source_data(self):
		"""`source_data` is the ONLY home for the detail, format or not."""
		res = self._raise_as(PM_USER, description="Bus to site",
		                     source_data={"responses": {"detail": {"description": "Bus to site"}}})
		stored = frappe.db.get_value("Expense Request", res["name"], "source_data")
		self.assertIn("Bus to site", stored)

	def test_a_format_less_request_is_described_by_its_values_alone(self):
		"""No format means no labels: the ledger reads exactly what the requester typed.

		The `detail.description` key is OURS, not something they filled in, so printing it
		would put the word "Description:" on the ledger as if they had written it.
		"""
		self._set_format(NON_PROJECT_TYPE, None)
		res = self._raise_as(PM_USER, description="Bus to site",
		                     source_data={"responses": {"detail": {"description": "Bus to site"}}})
		out = approve_expense_request(res["name"])
		desc = frappe.db.get_value("Non Project Expenses", out["created_expense"], "description")
		self.assertEqual(desc, f"Bus to site · [{res['name']}]")
		self.assertNotIn("Description:", desc)

	# --- the review gate -----------------------------------------------------

	def test_pm_cannot_approve(self):
		res = self._raise_as(PM_USER)
		frappe.set_user(PM_USER)
		with self.assertRaises(frappe.PermissionError):
			approve_expense_request(res["name"])
		frappe.set_user("Administrator")
		self.assertEqual(frappe.db.get_value("Expense Request", res["name"], "status"),
		                 "Pending Approval")

	def test_unrouted_role_cannot_approve(self):
		# A fellow PM reviews nothing -- every request routes to Admin, and PM is not one of
		# the profiles that may also review a PM's request.
		res = self._raise_as(PM_USER)
		frappe.set_user(PM2_USER)
		with self.assertRaises(frappe.PermissionError):
			approve_expense_request(res["name"])
		frappe.set_user("Administrator")

	def test_every_type_routes_to_admin(self):
		"""Per-category reviewers never existed (`Expense Category` was removed 2026-10-27), so a
		Hotel request routes to Admin like every other, and a non-Admin can neither approve nor be
		offered it. No category is derived any more."""
		res = self._raise_as(PM_USER, expense_type="Hotel Expenses", amount=6000)
		frappe.set_user(PM2_USER)
		with self.assertRaises(frappe.PermissionError):
			approve_expense_request(res["name"])
		rows = get_my_expense_requests()["requests"]
		frappe.set_user("Administrator")
		row = next(r for r in rows if r["name"] == res["name"])
		self.assertEqual(row["reviewer_role"], routing.DEFAULT_REVIEWER_ROLE)
		self.assertFalse(row["can_review"])
		self.assertNotIn("request_category", row)

	# --- Accountant / HR on a Project Manager's request (owner, 2026-09-19) ----

	def _row_as(self, user, name):
		frappe.set_user(user)
		try:
			return next(r for r in get_my_expense_requests()["requests"] if r["name"] == name)
		finally:
			frappe.set_user("Administrator")

	def test_accountant_and_hr_may_approve_a_pm_request(self):
		for reviewer in (ACC_USER, HR_USER, HRL_USER):
			with self.subTest(reviewer=reviewer):
				res = self._raise_as(PM_USER)
				row = self._row_as(reviewer, res["name"])
				self.assertTrue(row["can_review"])
				# Review, not a pencil: only the requester or an Admin edits.
				self.assertFalse(row["can_edit"])

				frappe.set_user(reviewer)
				out = approve_expense_request(res["name"])
				frappe.set_user("Administrator")
				self.assertEqual(out["status"], "Approved")
				self.assertTrue(out["created_expense"])
				self.assertEqual(
					frappe.db.get_value("Expense Request", res["name"], "reviewed_by"), reviewer)

	def test_approval_records_the_expense_a_project_manager_may_not_create(self):
		"""A Project Manager holds no create right on either ledger (#1495), yet approving their
		request still records its Expense, on both ledgers."""
		for kw in ({}, {"expense_type": PROJECT_TYPE, "projects": self.project}):
			res = self._raise_as(PM_USER, **kw)
			out = approve_expense_request(res["name"])
			with self.subTest(doctype=out["created_expense_doctype"]):
				self.assertFalse(frappe.has_permission(out["created_expense_doctype"], "create", user=PM_USER))
				self.assertTrue(frappe.db.exists(out["created_expense_doctype"], out["created_expense"]))

	def test_accountant_may_reject_a_pm_request(self):
		res = self._raise_as(PM_USER)
		frappe.set_user(ACC_USER)
		out = reject_expense_request(res["name"], comment="Bill missing")
		frappe.set_user("Administrator")
		self.assertEqual(out["status"], "Rejected")

	def test_accountant_cannot_review_a_request_a_pm_did_not_raise(self):
		# An Admin's request is approved on submit (#1498), so a pending one an Admin owns is
		# put in place directly: this tests the review gate, not the intake.
		doc = frappe.get_doc({
			"doctype": "Expense Request", "type": NON_PROJECT_TYPE, "amount": 4300,
			"status": "Pending Approval",
			"source_data": json.dumps({"responses": {"detail": {"description": "test req"}}}),
		}).insert(ignore_permissions=True)
		res = {"name": doc.name}
		self.addCleanup(frappe.delete_doc, "Expense Request", res["name"],
		                force=True, ignore_permissions=True)
		self.assertFalse(self._row_as(ACC_USER, res["name"])["can_review"])
		frappe.set_user(ACC_USER)
		with self.assertRaises(frappe.PermissionError):
			approve_expense_request(res["name"])
		frappe.set_user("Administrator")
		self.assertEqual(frappe.db.get_value("Expense Request", res["name"], "status"),
		                 "Pending Approval")

	def test_a_refused_approval_mutates_nothing(self):
		res = self._raise_as(PM_USER)
		before = frappe.db.count("Non Project Expenses")
		frappe.set_user(PM_USER)
		with self.assertRaises(frappe.PermissionError):
			approve_expense_request(res["name"])
		frappe.set_user("Administrator")
		self.assertEqual(frappe.db.count("Non Project Expenses"), before)

	# --- what approval creates ----------------------------------------------

	def test_ledger_row_is_created_at_approved_not_requested(self):
		"""The load-bearing one. `Approved` is what bypasses the auto-approve line AND
		what keeps the row out of the `Requested` queue nothing drains."""
		res = self._raise_as(PM_USER, amount=BELOW_THE_LINE)  # deliberately under the limit
		out = approve_expense_request(res["name"])
		self.assertEqual(
			frappe.db.get_value("Non Project Expenses", out["created_expense"], "status"),
			"Approved",
		)

	def test_no_project_targets_the_non_project_ledger(self):
		out = approve_expense_request(self._raise_as(PM_USER)["name"])
		self.assertEqual(out["created_expense_doctype"], "Non Project Expenses")

	def test_a_project_targets_the_project_ledger_and_carries_it(self):
		res = self._raise_as(PM_USER, expense_type=PROJECT_TYPE, amount=AT_THE_LINE,
		                     projects=self.project)
		# An Accountant reviews: an Admin's review would be the L1 step itself (#1499).
		frappe.set_user(ACC_USER)
		out = approve_expense_request(res["name"])
		frappe.set_user("Administrator")
		self.assertEqual(out["created_expense_doctype"], "Project Expenses")
		row = frappe.get_doc("Project Expenses", out["created_expense"])
		self.assertEqual(row.projects, self.project)
		# EXACTLY the line is not below it -- the rule is a strict `<` (services/approval_tiers).
		self.assertEqual(row.status, "Requested")

	def test_the_ledger_rule_decides_the_status_not_the_approval(self):
		"""Owner ruling 2026-08-20: approval no longer forces `Approved`.

		The row is born at the ledger default and each doctype's own `validate` applies the
		SAME threshold it applies to a directly-entered row. An Accountant reviews here: an
		Admin's review is the L1 step (#1499, `test_review_is_l1`).
		"""
		for amount, expected in ((AT_THE_LINE // 10, "Approved"), (BELOW_THE_LINE, "Approved"),
		                         (AT_THE_LINE, "Requested"), (ABOVE_THE_LINE, "Requested")):
			with self.subTest(amount=amount):
				name = self._raise_as(PM_USER, amount=amount)["name"]
				frappe.set_user(ACC_USER)
				try:
					out = approve_expense_request(name)
				finally:
					frappe.set_user("Administrator")
				self.assertEqual(
					frappe.db.get_value(out["created_expense_doctype"],
					                    out["created_expense"], "status"),
					expected)

	def test_amount_is_formatted_per_target_ledger(self):
		npo = approve_expense_request(self._raise_as(PM_USER, amount=7500)["name"])
		# Both ledgers' amount is Currency (Project Expenses since 2026-09-16) -> numeric
		self.assertEqual(
			float(frappe.db.get_value("Non Project Expenses", npo["created_expense"], "amount")),
			7500.0)
		po = approve_expense_request(
			self._raise_as(PM_USER, expense_type=PROJECT_TYPE, amount=7500,
			               projects=self.project)["name"])
		self.assertEqual(
			float(frappe.db.get_value("Project Expenses", po["created_expense"], "amount")), 7500.0)

	def test_comment_and_detail_reach_the_ledger(self):
		res = self._raise_as(PM_USER, description="Bus to site", comment="reimburse Anil")
		out = approve_expense_request(res["name"])
		row = frappe.get_doc("Non Project Expenses", out["created_expense"])
		self.assertIn("Bus to site", row.description)
		self.assertIn(res["name"], row.description)   # the only link back on this ledger
		self.assertEqual(row.comment, "reimburse Anil")

	def test_ledger_row_links_back_to_the_request(self):
		"""The link points BACKWARDS: the expense names its request, not the reverse.

		A ledger row may be raised directly with no request at all, so the side that may or
		may not have a counterpart is the side that carries the field.
		"""
		res = self._raise_as(PM_USER)
		out = approve_expense_request(res["name"])
		self.assertEqual(
			frappe.db.get_value(out["created_expense_doctype"], out["created_expense"],
			                    "request_id"),
			res["name"])

	def test_paid_on_the_ledger_carries_back_to_the_request(self):
		"""Marking the expense Paid is what makes the request Paid. Nothing else does."""
		res = self._raise_as(PM_USER)
		out = approve_expense_request(res["name"])
		self.assertEqual(
			frappe.db.get_value("Expense Request", res["name"], "status"), "Approved")

		row = frappe.get_doc(out["created_expense_doctype"], out["created_expense"])
		row.status = "Paid"
		row.save(ignore_permissions=True)
		frappe.db.commit()

		self.assertEqual(
			frappe.db.get_value("Expense Request", res["name"], "status"), "Paid")

	def test_deleting_the_expense_deletes_its_request(self):
		"""The cascade the framework will NOT do: a Link is a reference, not ownership."""
		res = self._raise_as(PM_USER)
		out = approve_expense_request(res["name"])
		self.assertTrue(frappe.db.exists("Expense Request", res["name"]))

		frappe.delete_doc(out["created_expense_doctype"], out["created_expense"],
		                  ignore_permissions=True)
		frappe.db.commit()

		self.assertFalse(frappe.db.exists("Expense Request", res["name"]))

	def test_deleting_a_PAID_expense_deletes_its_request_and_its_notifications(self):
		"""The case a naive cascade FAILS on.

		`Nirmaan Notifications.docname` is a Dynamic Link, and Frappe's delete guard walks
		dynamic links -- so a paid request (which always carries a Paid notification) cannot
		be deleted until those notifications are cleared.
		"""
		res = self._raise_as(PM_USER)
		out = approve_expense_request(res["name"])
		row = frappe.get_doc(out["created_expense_doctype"], out["created_expense"])
		row.status = "Paid"
		row.save(ignore_permissions=True)
		frappe.db.commit()
		self.assertEqual(len(self._notes_for(res["name"])), 1)   # the guard's trigger

		frappe.delete_doc(out["created_expense_doctype"], out["created_expense"],
		                  ignore_permissions=True)
		frappe.db.commit()

		self.assertFalse(frappe.db.exists("Expense Request", res["name"]))
		self.assertEqual(self._notes_for(res["name"]), [])

	def test_deleting_an_unrelated_expense_deletes_no_request(self):
		"""Fires on EVERY delete of both ledgers; no `request_id` means no-op."""
		res = self._raise_as(PM_USER)
		approve_expense_request(res["name"])

		row = frappe.new_doc("Non Project Expenses")
		row.update({"type": NON_PROJECT_TYPE, "status": "Approved", "amount": 700,
		            "description": "exr_test_ direct expense"})
		row.insert(ignore_permissions=True)
		frappe.db.commit()
		frappe.delete_doc("Non Project Expenses", row.name, ignore_permissions=True)
		frappe.db.commit()

		self.assertTrue(frappe.db.exists("Expense Request", res["name"]))

	def test_paid_on_an_unrelated_expense_touches_no_request(self):
		"""The hook fires on EVERY save of both ledgers; no `request_id` means no-op."""
		res = self._raise_as(PM_USER)
		approve_expense_request(res["name"])

		row = frappe.new_doc("Non Project Expenses")
		row.update({"type": NON_PROJECT_TYPE, "status": "Approved", "amount": 900,
		            "description": "exr_test_ direct expense"})
		row.insert(ignore_permissions=True)
		# This row has no request id, so `tearDownClass` (which finds ledger rows by their
		# `request_id`) never sees it -- it leaked one Paid row per run until deleted here.
		self.addCleanup(lambda: (frappe.delete_doc("Non Project Expenses", row.name, force=True,
		                                           ignore_permissions=True), frappe.db.commit()))
		row.status = "Paid"
		row.save(ignore_permissions=True)
		frappe.db.commit()

		self.assertEqual(
			frappe.db.get_value("Expense Request", res["name"], "status"), "Approved")

	def test_double_approval_is_refused(self):
		res = self._raise_as(PM_USER)
		approve_expense_request(res["name"])
		before = frappe.db.count("Non Project Expenses")
		with self.assertRaises(frappe.ValidationError):
			approve_expense_request(res["name"])
		# A second ledger row for one ask would be real duplicated money.
		self.assertEqual(frappe.db.count("Non Project Expenses"), before)

	# --- the flatten on approve ---------------------------------------------

	def test_source_data_flattens_into_the_ledger_description(self):
		fmt = json.dumps({
			"templateId": "exr-test", "templateVersion": 1,
			"sections": [{"id": "stay", "type": "fields", "fields": [
				{"key": "occupant_name", "label": "Occupant Name", "type": "text"},
				{"key": "nights", "label": "Nights", "type": "number"},
			]}],
		})
		self._set_format(NON_PROJECT_TYPE, fmt)
		if True:
			res = self._raise_as(PM_USER, source_data={"responses": {"stay": {
				"occupant_name": "Wasim Alam", "nights": 2}}})
			out = approve_expense_request(res["name"])
			desc = frappe.db.get_value("Non Project Expenses", out["created_expense"], "description")
			self.assertIn("Occupant Name: Wasim Alam", desc)
			self.assertIn("Nights: 2", desc)
			self.assertIn(res["name"], desc)
			# Envelope metadata must never reach the accountant.
			self.assertNotIn("templateId", desc)

	def test_a_format_less_request_description_is_unchanged(self):
		"""The parity guarantee: no format means exactly the pre-formats description.

		Forces the type format-less for the duration, so the assertion holds whether or not
		this type happens to ship one.
		"""
		self._set_format(NON_PROJECT_TYPE, None)
		res = self._raise_as(PM_USER, description="Plain one")
		out = approve_expense_request(res["name"])
		desc = frappe.db.get_value("Non Project Expenses", out["created_expense"], "description")
		self.assertEqual(desc, f"Plain one · [{res['name']}]")

	def test_a_maps_to_slot_lands_on_invoice_attachment(self):
		fmt = json.dumps({
			"templateId": "exr-test-att", "templateVersion": 1,
			"sections": [{"id": "proof", "type": "image_attachments", "slots": [
				{"key": "bill", "label": "Bill", "maps_to": "invoice_attachment"}]}],
		})
		self._set_format(NON_PROJECT_TYPE, fmt)
		# Approved by the Administrator, a bill approver, its bill is an Expense bill approved at once (#1818).
		purge_request_bills(self, {"owner": PM_USER})
		if True:
			res = self._raise_as(PM_USER, source_data={
				"responses": {}, "attachments": {"bill": ["/private/files/x.pdf"]}})
			out = approve_expense_request(res["name"], **APPROVER_FIGURES)
			self.assertEqual(
				frappe.db.get_value("Non Project Expenses", out["created_expense"],
				                    "invoice_attachment"),
				"/private/files/x.pdf")

	# --- reject --------------------------------------------------------------

	def test_reject_requires_a_comment(self):
		res = self._raise_as(PM_USER)
		with self.assertRaises(frappe.ValidationError):
			reject_expense_request(res["name"], "   ")
		self.assertEqual(frappe.db.get_value("Expense Request", res["name"], "status"),
		                 "Pending Approval")

	def test_reject_is_terminal_and_creates_no_ledger_row(self):
		res = self._raise_as(PM_USER)
		before = frappe.db.count("Non Project Expenses")
		reject_expense_request(res["name"], "duplicate")
		doc = frappe.get_doc("Expense Request", res["name"])
		self.assertEqual(doc.status, "Rejected")
		self.assertEqual(doc.review_comment, "duplicate")
		self.assertFalse(frappe.db.exists("Non Project Expenses", {"request_id": res["name"]}))
		self.assertEqual(frappe.db.count("Non Project Expenses"), before)
		with self.assertRaises(frappe.ValidationError):
			approve_expense_request(res["name"])

	# --- notifications --------------------------------------------------------

	def _notes_for(self, request_name):
		return frappe.get_all("Nirmaan Notifications",
		                      filters={"document": "Expense Request", "docname": request_name},
		                      fields=["title", "recipient", "event_id", "action_url", "type"])

	def test_approval_notifies_nobody(self):
		"""Approval is DELIBERATELY SILENT -- only Rejected and Paid reach the requester.

		Approve and Paid are one story to a requester and the money has not moved yet, so the
		approval message was noise that cost attention from the one that matters.
		"""
		res = self._raise_as(PM_USER)
		approve_expense_request(res["name"])
		self.assertEqual(self._notes_for(res["name"]), [])

	def test_rejection_notifies_with_the_reason(self):
		res = self._raise_as(PM_USER)
		reject_expense_request(res["name"], "over budget this month")
		notes = self._notes_for(res["name"])
		self.assertEqual(len(notes), 1)
		self.assertEqual(notes[0].event_id, "expense_request:rejected")
		self.assertEqual(notes[0].type, "warning")

	def test_marking_the_expense_paid_notifies_the_requester(self):
		res = self._raise_as(PM_USER)
		out = approve_expense_request(res["name"])
		row = frappe.get_doc("Non Project Expenses", out["created_expense"])
		row.status = "Paid"
		row.save(ignore_permissions=True)
		frappe.db.commit()
		# The ONLY notification this request ever produces -- approval said nothing.
		notes = self._notes_for(res["name"])
		self.assertEqual(len(notes), 1)
		self.assertEqual(notes[0].event_id, "expense_request:paid")
		self.assertEqual(notes[0].recipient, PM_USER)
		# The requester can only see the Requests tab -- never link them at the ledger row.
		self.assertEqual(notes[0].action_url, "expense/requests")

	def test_editing_an_already_paid_expense_does_not_re_notify(self):
		"""Fires on the TRANSITION into Paid, not on the state."""
		res = self._raise_as(PM_USER)
		out = approve_expense_request(res["name"])
		row = frappe.get_doc("Non Project Expenses", out["created_expense"])
		row.status = "Paid"; row.save(ignore_permissions=True)
		row.reload(); row.comment = "touched again"; row.save(ignore_permissions=True)
		frappe.db.commit()
		paid = [n for n in self._notes_for(res["name"]) if n.event_id == "expense_request:paid"]
		self.assertEqual(len(paid), 1)

	def test_an_ordinary_expense_paid_notifies_nobody(self):
		"""The hook fires on EVERY save of both ledgers -- it must stay silent for the ~3,300
		rows that were never born from a request."""
		before = frappe.db.count("Nirmaan Notifications")
		row = frappe.new_doc("Non Project Expenses")
		row.update({"type": NON_PROJECT_TYPE, "amount": 100, "status": "Approved",
		            "description": "exr_test ordinary row"})
		row.insert(ignore_permissions=True)
		row.status = "Paid"; row.save(ignore_permissions=True)
		frappe.db.commit()
		self.addCleanup(frappe.delete_doc, "Non Project Expenses", row.name,
		                force=True, ignore_permissions=True)
		self.assertEqual(frappe.db.count("Nirmaan Notifications"), before)

	# --- editing a pending request -------------------------------------------

	def _edit(self, user, res, **kw):
		frappe.set_user(user)
		try:
			# A type with no form needs its Description on every save, as on create (#1503 took
			# the form off NON_PROJECT_TYPE).
			payload = {"name": res["name"], "expense_type": NON_PROJECT_TYPE, "amount": 4300,
			           "source_data": STANDARD_ANSWERS}
			payload.update(kw)
			return update_expense_request(**payload)
		finally:
			frappe.set_user("Administrator")

	def test_the_requester_can_edit_their_pending_request(self):
		res = self._raise_as(PM_USER, amount=4300)
		self._edit(PM_USER, res, amount=7700, comment="corrected")
		doc = frappe.get_doc("Expense Request", res["name"])
		self.assertEqual(doc.amount, 7700)
		self.assertEqual(doc.comment, "corrected")
		self.assertEqual(doc.status, "Pending Approval")

	def test_a_reviewer_may_NOT_edit_someone_elses_request(self):
		"""The asymmetry IS the control.

		`guard_reviewer` stops self-approval; a reviewer who could rewrite the amount and then
		approve it would have walked around it by another door. An ADMIN is now the deliberate
		exception (see below); a routed reviewer is not.
		"""
		res = self._raise_as(PM_USER)
		with self.assertRaises(frappe.PermissionError):
			self._edit(PM2_USER, res, amount=99999)
		self.assertEqual(
			frappe.db.get_value("Expense Request", res["name"], "amount"), 4300)

	def test_an_admin_may_edit_a_request_they_did_not_raise(self):
		"""Owner ruling, REVERSING the earlier admin refusal.

		Pinned on BOTH surfaces on purpose: the write path must accept the save, and the read
		path must offer the pencil. When those two disagreed the button appeared on a row the
		save then refused, which reads as the product being broken rather than as a rule.
		"""
		res = self._raise_as(PM_USER, amount=4300)

		update_expense_request(name=res["name"], expense_type=NON_PROJECT_TYPE, amount=8800,
		                       comment="fixed by admin", source_data=STANDARD_ANSWERS)
		doc = frappe.get_doc("Expense Request", res["name"])
		self.assertEqual(doc.amount, 8800)
		self.assertEqual(doc.comment, "fixed by admin")
		self.assertEqual(doc.owner, PM_USER)          # editing never re-owns the ask
		self.assertEqual(doc.status, "Pending Approval")

		row = next(r for r in get_my_expense_requests()["requests"] if r["name"] == res["name"])
		self.assertTrue(row["can_edit"])

	def test_an_admin_still_cannot_edit_a_DECIDED_request(self):
		"""The pending gate is not what was relaxed -- an approved request has a ledger row,
		and editing it would leave the two describing different money."""
		res = self._raise_as(PM_USER)
		approve_expense_request(res["name"])
		with self.assertRaises(frappe.ValidationError):
			update_expense_request(name=res["name"], expense_type=NON_PROJECT_TYPE, amount=1)

	def test_an_approved_request_can_no_longer_be_edited(self):
		"""A ledger row exists; editing would leave the two describing different money."""
		res = self._raise_as(PM_USER)
		approve_expense_request(res["name"])
		with self.assertRaises(frappe.ValidationError):
			self._edit(PM_USER, res, amount=1)

	def test_a_rejected_request_can_no_longer_be_edited(self):
		res = self._raise_as(PM_USER)
		reject_expense_request(res["name"], "not needed")
		with self.assertRaises(frappe.ValidationError):
			self._edit(PM_USER, res, amount=1)

	def test_an_edit_re_applies_the_vendor_scope_rule(self):
		"""A rule enforced only at create is the same as no rule -- raise clean, edit dirty."""
		res = self._raise_as(PM_USER, expense_type=PROJECT_TYPE, projects=self.project)
		with self.assertRaises(frappe.ValidationError):
			self._edit(PM_USER, res, expense_type=NON_PROJECT_TYPE, projects=None,
			           vendor=self._a_vendor())

	def test_changing_the_type_drops_a_stale_promoted_vendor(self):
		"""`update` MERGES, so a vendor promoted under the old format would otherwise survive."""
		vendor = self._a_vendor()
		res = self._raise_as(PM_USER, expense_type=PROJECT_TYPE, projects=self.project,
		                     vendor=vendor)
		self.assertEqual(frappe.db.get_value("Expense Request", res["name"], "vendor"), vendor)
		self._edit(PM_USER, res, expense_type=NON_PROJECT_TYPE, projects=None)
		self.assertFalse(frappe.db.get_value("Expense Request", res["name"], "vendor"))

	def test_a_pm_may_edit_only_what_they_raised_not_a_peers_request(self):
		"""SEEING a peer's request and being able to EDIT it are different questions.

		Eight roles hold read DocPerm, so `get_my_expense_requests` deliberately returns other
		PMs' rows -- a PM's list is not filtered down to their own. That makes `can_edit` the
		ONLY thing standing between a PM and a peer's pencil, so it is pinned here on the READ
		surface, not just on the write path.
		"""
		mine = self._raise_as(PM_USER, amount=4300)
		theirs = self._raise_as(PM2_USER, amount=4300)

		frappe.set_user(PM_USER)
		rows = {r["name"]: r for r in get_my_expense_requests()["requests"]}
		frappe.set_user("Administrator")

		# The peer's row IS visible -- proving the assertion below is not vacuous.
		self.assertIn(theirs["name"], rows)
		self.assertTrue(rows[mine["name"]]["can_edit"])
		self.assertFalse(rows[theirs["name"]]["can_edit"])
		# Neither PM reviews anything -- the pencil is the only action either row could offer.
		self.assertFalse(rows[theirs["name"]]["can_review"])

	def test_the_scoped_read_carries_every_field_the_edit_dialog_seeds_from(self):
		"""The edit dialog seeds ITSELF from this row, so a missing field is not a missing
		display -- it seeds blank and the save WRITES that blank back. `vendor` was exactly
		this: absent from FIELDS, so opening an edit would silently drop the picked vendor."""
		vendor = self._a_vendor()
		res = self._raise_as(PM_USER, expense_type=PROJECT_TYPE, projects=self.project,
		                     vendor=vendor, amount=4321, comment="seed me")

		frappe.set_user(PM_USER)
		row = next(r for r in get_my_expense_requests()["requests"] if r["name"] == res["name"])
		frappe.set_user("Administrator")

		# One assertion per argument `update_expense_request` accepts -- the dialog can only
		# resubmit what it was given, so this list must not fall behind that signature.
		self.assertEqual(row["type"], PROJECT_TYPE)
		self.assertEqual(row["projects"], self.project)
		self.assertEqual(row["vendor"], vendor)
		self.assertEqual(float(row["amount"]), 4321.0)
		self.assertEqual(row["comment"], "seed me")
		self.assertIn("source_data", row)

	# --- vendor: the native field the dialog actually uses --------------------

	def test_a_vendor_is_stored_and_reaches_the_project_ledger(self):
		vendor = self._a_vendor()
		res = self._raise_as(PM_USER, expense_type=PROJECT_TYPE, projects=self.project,
		                     vendor=vendor)
		self.assertEqual(frappe.db.get_value("Expense Request", res["name"], "vendor"), vendor)
		out = approve_expense_request(res["name"])
		self.assertEqual(
			frappe.db.get_value("Project Expenses", out["created_expense"], "vendor"), vendor)

	def test_a_vendor_without_a_project_is_REFUSED(self):
		"""`Non Project Expenses` has no vendor column, so it could only vanish at approval.

		Refusing is the honest half: the requester is told, rather than discovering it later.
		"""
		with self.assertRaises(frappe.ValidationError):
			self._raise_as(PM_USER, expense_type=NON_PROJECT_TYPE, vendor=self._a_vendor())

	def test_an_explicit_vendor_outranks_a_promoted_one(self):
		"""The requester chose one on screen; a format only inferred one."""
		rows = frappe.get_all("Vendors", limit=2)
		if len(rows) < 2:
			self.skipTest("needs two Vendors")
		chosen, inferred = rows[0].name, rows[1].name
		self._set_format(PROJECT_TYPE, json.dumps(self.VENDOR_FORMAT))
		res = self._raise_as(PM_USER, expense_type=PROJECT_TYPE, projects=self.project,
			vendor=chosen,
			source_data={"responses": {"detail": {"what": "cement", "supplier": inferred}}})
		self.assertEqual(frappe.db.get_value("Expense Request", res["name"], "vendor"), chosen)

	# --- maps_to: a format field that owns a real column ----------------------

	VENDOR_FORMAT = {
		"templateId": "test-vendor", "templateVersion": 1, "title": "T",
		"sections": [{"id": "detail", "type": "fields", "fields": [
			{"key": "what", "label": "Material", "type": "text"},
			# THE DECLARATION -- the same one the bill already uses, on a FIELD
			{"key": "supplier", "label": "Vendor", "type": "link",
			 "options": "Vendors", "maps_to": "vendor"},
		]}],
	}

	def _a_vendor(self):
		rows = frappe.get_all("Vendors", limit=1)
		if not rows:
			self.skipTest("no Vendors on this site")
		return rows[0].name

	def test_a_mapped_answer_is_promoted_to_the_request_column(self):
		vendor = self._a_vendor()
		self._set_format(PROJECT_TYPE, json.dumps(self.VENDOR_FORMAT))
		res = self._raise_as(PM_USER, expense_type=PROJECT_TYPE, projects=self.project,
			source_data={"responses": {"detail": {"what": "cement", "supplier": vendor}}})
		self.assertEqual(frappe.db.get_value("Expense Request", res["name"], "vendor"), vendor)

	def test_a_promoted_answer_is_NOT_repeated_in_the_description(self):
		"""It owns a column now. Printing it too is how the prose and the link disagree."""
		vendor = self._a_vendor()
		self._set_format(PROJECT_TYPE, json.dumps(self.VENDOR_FORMAT))
		res = self._raise_as(PM_USER, expense_type=PROJECT_TYPE, projects=self.project,
			source_data={"responses": {"detail": {"what": "cement", "supplier": vendor}}})
		out = approve_expense_request(res["name"])
		desc = frappe.db.get_value(out["created_expense_doctype"], out["created_expense"],
		                           "description")
		self.assertIn("cement", desc)
		self.assertNotIn(vendor, desc)

	def test_the_vendor_reaches_the_project_ledger(self):
		vendor = self._a_vendor()
		self._set_format(PROJECT_TYPE, json.dumps(self.VENDOR_FORMAT))
		res = self._raise_as(PM_USER, expense_type=PROJECT_TYPE, projects=self.project,
			source_data={"responses": {"detail": {"what": "cement", "supplier": vendor}}})
		out = approve_expense_request(res["name"])
		self.assertEqual(out["created_expense_doctype"], "Project Expenses")
		self.assertEqual(
			frappe.db.get_value("Project Expenses", out["created_expense"], "vendor"), vendor)

	def test_a_maps_to_naming_an_unlisted_column_is_ignored(self):
		"""`maps_to` is read from admin-edited data, so the allowlist is the boundary --
		without it a format could aim at `status` or `amount`."""
		fmt = json.loads(json.dumps(self.VENDOR_FORMAT))
		fmt["sections"][0]["fields"][1]["maps_to"] = "status"
		self._set_format(PROJECT_TYPE, json.dumps(fmt))
		res = self._raise_as(PM_USER, expense_type=PROJECT_TYPE, projects=self.project,
			source_data={"responses": {"detail": {"what": "cement", "supplier": "Paid"}}})
		self.assertEqual(
			frappe.db.get_value("Expense Request", res["name"], "status"), "Pending Approval")

	def test_a_blank_mapped_answer_writes_no_link(self):
		self._set_format(PROJECT_TYPE, json.dumps(self.VENDOR_FORMAT))
		res = self._raise_as(PM_USER, expense_type=PROJECT_TYPE, projects=self.project,
			source_data={"responses": {"detail": {"what": "cement", "supplier": "  "}}})
		self.assertFalse(frappe.db.get_value("Expense Request", res["name"], "vendor"))

	# --- read visibility -----------------------------------------------------

	def test_a_pm_sees_another_pms_request(self):
		"""There is NO row scoping: the `permission_query_conditions` hook was removed.

		Read is the role's read DocPerm and nothing narrower, so a PM sees requests they did
		not raise. This asserts the CURRENT behaviour deliberately -- if scoping is ever
		wanted back, re-wiring the hook flips this test, which is the point of pinning it.
		"""
		mine = self._raise_as(PM_USER)
		theirs = self._raise_as(PM2_USER)
		frappe.set_user(PM_USER)
		names = [r["name"] for r in get_my_expense_requests()["requests"]]
		frappe.set_user("Administrator")
		self.assertIn(mine["name"], names)
		self.assertIn(theirs["name"], names)

	def test_requester_sees_own_but_cannot_review(self):
		res = self._raise_as(PM_USER)
		frappe.set_user(PM_USER)
		rows = get_my_expense_requests()["requests"]
		frappe.set_user("Administrator")
		row = next(r for r in rows if r["name"] == res["name"])
		self.assertFalse(row["can_review"])

	# --- catalog -------------------------------------------------------------

	def test_catalog_reports_flags_and_format_state(self):
		project_type = self._own_type(project=1, non_project=0)
		non_project_type = self._own_type(project=0, non_project=1)
		both_type = self._own_type(project=1, non_project=1)
		catalog = get_request_catalog()
		# One flat list, by name: there are no categories to group by (removed 2026-10-27).
		self.assertNotIn("categories", catalog)
		names = [t["expense_type"] for t in catalog["types"]]
		self.assertEqual(names, sorted(names))
		by_type = {t["expense_type"]: t for t in catalog["types"]}
		self.assertTrue(by_type[project_type]["project_required"])
		self.assertTrue(by_type[project_type]["project_allowed"])
		self.assertFalse(by_type[non_project_type]["project_allowed"])
		# both-flag type: allowed but not required
		self.assertTrue(by_type[both_type]["project_allowed"])
		self.assertFalse(by_type[both_type]["project_required"])
		# `has_format` reports the real state per type, asserted AGAINST THE DATABASE rather
		# than against named types. Naming one has gone stale TWICE now -- first when the
		# accommodation/travel formats shipped, then when `GST Payment` was authored one --
		# because formats are authored in the app, so any hardcoded example is a guess about
		# what an admin has not done yet. Derived, it cannot rot.
		# Since 2026-09-16 it also needs the type's "Enable Source" switch ON.
		for name, entry in by_type.items():
			stored = frappe.db.get_value("Expense Type", name,
			                             ["source_format", "source_format_enabled"], as_dict=True)
			self.assertEqual(
				entry["has_format"],
				bool(stored.source_format_enabled and (stored.source_format or "").strip()),
				msg=f"has_format disagrees with the stored format/switch for {name}")

	# --- per-type visibility and the request-form switch (2026-09-16) --------
	#
	# These build their OWN types, so they hold whatever the site's seeded roles and switches
	# say about the real ones.

	def _own_type(self, *, project=0, non_project=1, roles=(PM_PROFILE,), fmt=None, enabled=0,
	              payee_rule=None):
		name = f"exr_test_et_{frappe.generate_hash(length=6)}"
		d = frappe.new_doc("Expense Type")
		d.update({"expense_name": name, "project": project, "non_project": non_project,
		          "source_format": fmt,
		          "source_format_enabled": enabled})
		if payee_rule:
			d.payee_rule = payee_rule
		d.set("allowed_roles", [{"role_profile": r} for r in roles])
		d.insert(ignore_permissions=True)
		frappe.db.commit()
		routing.clear_cache()

		def _drop():
			frappe.db.rollback()
			frappe.set_user("Administrator")
			frappe.delete_doc("Expense Type", name, force=True, ignore_permissions=True)
			frappe.db.commit()
		self.addCleanup(_drop)
		return name

	def _catalog_types(self, **kw):
		routing.clear_cache()
		return {t["expense_type"]: t for t in get_request_catalog(**kw)["types"]}

	def test_the_catalog_lists_only_types_the_role_may_see(self):
		seen = self._own_type()
		hidden = self._own_type(roles=())
		frappe.set_user(PM_USER)
		types = self._catalog_types()
		self.assertIn(seen, types)
		self.assertNotIn(hidden, types)
		# The edit dialog asks for the request's own type explicitly.
		self.assertIn(hidden, self._catalog_types(include_type=hidden))
		frappe.set_user("Administrator")
		# An admin sees every type, listed or not.
		self.assertIn(hidden, self._catalog_types())

	def test_accountant_and_hr_lead_can_raise_on_a_type_listing_them(self):
		"""The owner's role mapping (2026-09-16) gives Accountant / Accountant Lead and HR their
		own types. Raising one needs `create` on Expense Request, which those roles lacked."""
		acc = self._own_type(roles=("Nirmaan Accountant Profile",))
		hr = self._own_type(roles=("Nirmaan HR Lead Profile",))
		self.assertTrue(self._raise_as(ACC_USER, expense_type=acc)["name"])
		self.assertTrue(self._raise_as(HRL_USER, expense_type=hr)["name"])
		with self.assertRaises(frappe.PermissionError):
			self._raise_as(ACC_USER, expense_type=hr)

	def test_create_refuses_a_type_the_role_may_not_see(self):
		hidden = self._own_type(roles=("Nirmaan HR Executive Profile",))
		with self.assertRaises(frappe.PermissionError):
			self._raise_as(PM_USER, expense_type=hidden)
		self.assertTrue(self._raise_as(PM_USER, expense_type=self._own_type())["name"])

	def test_an_edit_keeps_a_narrowed_type_but_cannot_switch_to_a_hidden_one(self):
		narrowed = self._own_type()
		res = self._raise_as(PM_USER, expense_type=narrowed)

		doc = frappe.get_doc("Expense Type", narrowed)
		doc.set("allowed_roles", [])
		doc.save(ignore_permissions=True)
		frappe.db.commit()
		routing.clear_cache()

		payload = {"projects": None, "amount": 4400,
		           "source_data": {"responses": {"detail": {"description": "kept"}}}}
		self._edit(PM_USER, res, expense_type=narrowed, **payload)
		self.assertEqual(frappe.db.get_value("Expense Request", res["name"], "amount"), 4400)

		hidden = self._own_type(roles=())
		with self.assertRaises(frappe.PermissionError):
			self._edit(PM_USER, res, expense_type=hidden, **payload)

	def test_a_switched_off_form_is_not_served_and_its_answers_are_refused(self):
		fmt = json.dumps({"templateId": "exr-test-off", "templateVersion": 1, "sections": []})
		off = self._own_type(fmt=fmt, enabled=0)
		self.assertIsNone(get_expense_format(off)["source_format"])
		self.assertFalse(self._catalog_types()[off]["has_format"])

		with self.assertRaises(frappe.ValidationError):
			self._raise_as(PM_USER, expense_type=off, source_data={
				"templateId": "exr-test-off", "templateVersion": 1, "responses": {}})
		with self.assertRaises(frappe.ValidationError):
			self._raise_as(PM_USER, expense_type=off, description="")
		self.assertTrue(self._raise_as(PM_USER, expense_type=off, description="ok")["name"])

		on = self._own_type(fmt=fmt, enabled=1)
		self.assertEqual(get_expense_format(on)["source_format"], fmt)
		self.assertTrue(self._catalog_types()[on]["has_format"])

	def test_a_type_with_no_form_needs_a_description_and_the_comment_stays_optional(self):
		"""The short New Expense form (#1501): a type with no per-type form asks only Description
		(required) and Comment (optional)."""
		standard = self._own_type()
		res = self._raise_as(PM_USER, expense_type=standard, description="Diesel for the generator")
		self.assertEqual(res["status"], "Pending Approval")
		self.assertFalse(frappe.db.get_value("Expense Request", res["name"], "comment"))

		with self.assertRaises(frappe.ValidationError):
			self._raise_as(PM_USER, expense_type=standard, description="   ", comment="see bill")

	def test_the_switch_cannot_be_on_without_a_format(self):
		with self.assertRaises(frappe.ValidationError):
			self._own_type(enabled=1)

	# A missing invoice date or number warns and no longer refuses (#1502): `test_request_invoice`.

	def test_a_standard_request_carries_its_invoice_to_the_ledger(self):
		off = self._own_type()
		res = self._raise_as(PM_USER, expense_type=off, source_data={
			"responses": {"detail": {"description": "Cement bags"},
			              "invoice": {"invoice_date": "2026-09-01", "invoice_ref": "INV-77"}},
			"attachments": {"invoice": ["/private/files/exr_test_inv.pdf"]},
		})
		# Approved by the Administrator, a bill approver, its invoice is an Expense bill approved at once (#1818).
		purge_request_bills(self, {"owner": PM_USER})
		out = approve_expense_request(res["name"], **APPROVER_FIGURES)
		row = frappe.db.get_value(
			"Non Project Expenses", out["created_expense"],
			["description", "invoice_date", "invoice_ref", "invoice_attachment"], as_dict=True)
		self.assertEqual(row.description, f"Cement bags · [{res['name']}]")
		self.assertEqual(str(row.invoice_date), "2026-09-01")
		self.assertEqual(row.invoice_ref, "INV-77")
		self.assertEqual(row.invoice_attachment, "/private/files/exr_test_inv.pdf")

	def test_a_request_filled_against_a_form_keeps_it_after_the_switch_goes_off(self):
		fmt = json.dumps({
			"templateId": "exr-test-keep", "templateVersion": 1,
			"description_template": "Stay for {guest}.",
			"sections": [{"id": "detail", "type": "fields", "fields": [
				{"key": "guest", "label": "Guest", "type": "text", "required": True}]}],
		})
		typ = self._own_type(fmt=fmt, enabled=1)
		res = self._raise_as(PM_USER, expense_type=typ, source_data={
			"templateId": "exr-test-keep", "templateVersion": 1,
			"responses": {"detail": {"guest": "Asha"}}})

		frappe.db.set_value("Expense Type", typ, "source_format_enabled", 0)
		frappe.db.commit()
		out = approve_expense_request(res["name"])
		desc = frappe.db.get_value("Non Project Expenses", out["created_expense"], "description")
		self.assertEqual(desc, f"Stay for Asha. · [{res['name']}]")

	def test_an_answer_the_form_no_longer_asks_still_reaches_the_description(self):
		"""#1430 took the free-text bank fields off the forms. A request raised before that and
		approved after keeps its typed text: the form's sentence no longer names it, so it
		follows the sentence, labelled.

		The request is stored as one raised before form snapshots (#1503): with its snapshot it
		would read against the form it was filled with (`test_request_form_snapshot`)."""
		before = json.dumps({
			"templateId": "exr-test-dropped", "templateVersion": 1,
			"description_template": "Stay for {guest}.[[ Pay to {account_holder}.]]",
			"sections": [
				{"id": "detail", "type": "fields", "fields": [
					{"key": "guest", "label": "Guest", "type": "text", "required": True}]},
				{"id": "payee_bank", "type": "fields", "fields": [
					{"key": "account_holder", "label": "Name of Holder", "type": "text"},
					{"key": "ifsc", "label": "IFSC", "type": "text"}]},
			],
		})
		after = json.dumps({
			"templateId": "exr-test-dropped", "templateVersion": 2,
			"description_template": "Stay for {guest}.",
			"sections": [{"id": "detail", "type": "fields", "fields": [
				{"key": "guest", "label": "Guest", "type": "text", "required": True}]}],
		})
		typ = self._own_type(fmt=before, enabled=1)
		res = self._raise_as(PM_USER, expense_type=typ, source_data={
			"templateId": "exr-test-dropped", "templateVersion": 1,
			"responses": {"detail": {"guest": "Asha"},
			              "payee_bank": {"account_holder": "R Kumar", "ifsc": "HDFC0000123"}}})
		data = json.loads(frappe.db.get_value("Expense Request", res["name"], "source_data"))
		data.pop("snapshotHash", None)
		frappe.db.set_value("Expense Request", res["name"], "source_data", json.dumps(data))

		frappe.db.set_value("Expense Type", typ, "source_format", after)
		frappe.db.commit()
		out = approve_expense_request(res["name"])
		desc = frappe.db.get_value("Non Project Expenses", out["created_expense"], "description")
		self.assertEqual(
			desc, f"Stay for Asha. · Account Holder: R Kumar · Ifsc: HDFC0000123 · [{res['name']}]")


class TestExpenseRequestPayee(ExpenseTypeFlagGuard, FrappeTestCase):
	"""Who gets paid (spec #1420 tickets #1429, #1436, ADR-0033): the request's own pay-to account,
	copied from a picked Payee or the vendor's, kept or changed by an edit, and carried onto the
	Expense by approval as it is.

	Builds its own expense types, Payees (`PayeeFixture`, offline IFSC) and vendors (inserted raw
	as `TESTPYE-VEN-*`), so it holds whatever the site's real types and vendors say.
	"""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		_make_user(PM_USER, PM_PROFILE, ("Nirmaan Project Manager",))
		p = frappe.new_doc("Projects")
		p.project_name = f"exr_test_{frappe.generate_hash(length=6)}"
		p.project_start_date = frappe.utils.now()[:19]
		p.project_end_date = frappe.utils.add_to_date(frappe.utils.now()[:19], years=1)[:19]
		p.project_scopes = {"scopes": []}
		p.insert(ignore_permissions=True)
		cls.project = p.name
		frappe.db.commit()

	@classmethod
	def tearDownClass(cls):
		frappe.set_user("Administrator")
		for r in frappe.get_all("Expense Request", filters={"owner": PM_USER}, pluck="name"):
			for dt in ("Project Expenses", "Non Project Expenses"):
				for row in frappe.get_all(dt, filters={"request_id": r}, pluck="name"):
					frappe.delete_doc(dt, row, force=True, ignore_permissions=True)
			frappe.delete_doc("Expense Request", r, force=True, ignore_permissions=True)
		frappe.delete_doc("Projects", cls.project, force=True, ignore_permissions=True)
		for dt in ("Nirmaan Users", "User"):
			if frappe.db.exists(dt, PM_USER):
				frappe.delete_doc(dt, PM_USER, force=True, ignore_permissions=True)
		frappe.db.commit()
		super().tearDownClass()

	def setUp(self):
		from nirmaan_stack.api.payees.payee_fixture import PayeeFixture
		frappe.set_user("Administrator")
		routing.clear_cache()
		self.payees = PayeeFixture.attach(self)

	def tearDown(self):
		routing.clear_cache()
		frappe.set_user("Administrator")

	# --- helpers -------------------------------------------------------------

	_own_type = TestExpenseRequests._own_type

	def _type(self, rule, *, project=False):
		return self._own_type(project=1 if project else 0, non_project=0 if project else 1,
		                      payee_rule=rule)

	def _raise(self, expense_type, **kw):
		frappe.set_user(PM_USER)
		try:
			return create_expense_request(
				expense_type=expense_type, amount=kw.pop("amount", 4300),
				source_data={"responses": {"detail": {"description": "payee test"}}}, **kw)
		finally:
			frappe.set_user("Administrator")

	def _edit(self, res, expense_type, **kw):
		frappe.set_user(PM_USER)
		try:
			return update_expense_request(
				name=res["name"], expense_type=expense_type, amount=kw.pop("amount", 4300),
				source_data={"responses": {"detail": {"description": "payee test"}}}, **kw)
		finally:
			frappe.set_user("Administrator")

	@staticmethod
	def _pay_to(doctype, name):
		"""A record's pay-to account: (holder name, account number, IFSC, bank, branch)."""
		return tuple(frappe.db.get_value(doctype, name, list(PAY_TO_FIELDS)) or ())

	def _request_pay_to(self, res):
		return self._pay_to("Expense Request", res["name"])

	@staticmethod
	def _account_of(payee):
		"""What a Payee's account reads as a pay-to account, straight from the Payee."""
		return tuple(frappe.db.get_value(
			"Payee", payee, ["account_name", "account_number", "ifsc", "bank_name", "bank_branch"]))

	def _count(self):
		return frappe.db.count("Expense Request", {"owner": PM_USER})

	# --- the type's rule -----------------------------------------------------

	def test_a_new_expense_type_does_not_ask_who_gets_paid(self):
		typ = self._own_type()
		self.assertEqual(frappe.db.get_value("Expense Type", typ, "payee_rule"), "Not asked")

	def test_the_rule_options_are_the_payee_modules(self):
		from nirmaan_stack.services.payees.expense_rules import PAYEE_RULES
		options = frappe.get_meta("Expense Type").get_field("payee_rule").options.split("\n")
		self.assertEqual(tuple(options), PAYEE_RULES)

	def test_a_required_type_with_no_account_is_accepted(self):
		"""Required is a screen rule (#1436): the dialog blocks sending, the server does not."""
		res = self._raise(self._type("Required"))
		self.assertEqual(self._request_pay_to(res), (None,) * 5)

	# --- picking a Payee -----------------------------------------------------

	def test_a_picked_payee_is_copied_into_the_request(self):
		payee = self.payees.payee(holder=self.payees.holder("Ramesh"))
		res = self._raise(self._type("Required"), payee=payee)
		self.assertEqual(self._request_pay_to(res), self._account_of(payee))
		self.assertEqual(self._request_pay_to(res)[2:4], ("TEST0PYE001", "Test Bank"))

	def test_a_payee_added_from_the_request_is_copied_like_a_picked_one(self):
		from nirmaan_stack.api.expense_requests.payees import add_request_payee
		frappe.set_user(PM_USER)
		try:
			added = add_request_payee(account_name=self.payees.holder("New"),
			                          account_number=self.payees.account_number(), ifsc="TEST0PYE001")
		finally:
			frappe.set_user("Administrator")
		res = self._raise(self._type("Optional"), payee=added["payee"]["name"])
		self.assertEqual(self._request_pay_to(res), self._account_of(added["payee"]["name"]))

	def test_optional_type_may_leave_the_account_blank(self):
		res = self._raise(self._type("Optional"))
		self.assertEqual(self._request_pay_to(res), (None,) * 5)

	# --- the vendor's Payee --------------------------------------------------

	def test_a_vendor_copies_its_payees_account(self):
		payee = self.payees.payee()
		res = self._raise(self._type("Required", project=True), projects=self.project,
		                  vendor=self.payees.vendor(payee))
		self.assertEqual(self._request_pay_to(res), self._account_of(payee))

	def test_a_vendor_named_outranks_a_payee_sent(self):
		"""With a vendor named the account is the vendor's: a Payee sent alongside is not copied
		(a fill, not a refusal)."""
		payee = self.payees.payee()
		res = self._raise(self._type("Optional", project=True), projects=self.project,
		                  vendor=self.payees.vendor(payee), payee=self.payees.payee())
		self.assertEqual(self._request_pay_to(res), self._account_of(payee))

	def test_changing_the_vendor_re_copies(self):
		typ = self._type("Optional", project=True)
		first, second = self.payees.payee(), self.payees.payee()
		res = self._raise(typ, projects=self.project, vendor=self.payees.vendor(first))
		self._edit(res, typ, projects=self.project, vendor=self.payees.vendor(second))
		self.assertEqual(self._request_pay_to(res), self._account_of(second))

	def test_a_vendor_with_no_account_leaves_a_required_request_blank_and_saved(self):
		res = self._raise(self._type("Required", project=True), projects=self.project,
		                  vendor=self.payees.vendor())
		self.assertEqual(self._request_pay_to(res), (None,) * 5)

	# --- editing -------------------------------------------------------------

	def test_an_edit_can_change_the_account(self):
		typ = self._type("Required")
		first, second = self.payees.payee(), self.payees.payee()
		res = self._raise(typ, payee=first)
		self._edit(res, typ, payee=second)
		self.assertEqual(self._request_pay_to(res), self._account_of(second))

	def test_an_edit_that_keeps_the_account_leaves_the_copy_as_it_was(self):
		"""The raiser saved other changes: the copy stays, even though its Payee has moved banks."""
		typ = self._type("Required")
		payee = self.payees.payee()
		res = self._raise(typ, payee=payee)
		raised = self._request_pay_to(res)
		frappe.db.set_value("Payee", payee, "account_number", self.payees.account_number())
		frappe.db.commit()
		self._edit(res, typ, amount=5100, keep_pay_to=1)
		self.assertEqual(self._request_pay_to(res), raised)
		self.assertEqual(frappe.db.get_value("Expense Request", res["name"], "amount"), 5100)

	def test_an_edit_that_clears_the_account_leaves_it_blank(self):
		typ = self._type("Optional")
		res = self._raise(typ, payee=self.payees.payee())
		self._edit(res, typ)
		self.assertEqual(self._request_pay_to(res), (None,) * 5)

	# --- the copy is the record's own ----------------------------------------

	def test_editing_or_deleting_the_payee_leaves_the_copies_unchanged(self):
		payee = self.payees.payee()
		res = self._raise(self._type("Optional"), payee=payee)
		raised = self._request_pay_to(res)
		out = approve_expense_request(res["name"])
		expense = ("Non Project Expenses", out["created_expense"])

		doc = frappe.get_doc("Payee", payee)
		doc.account_name = self.payees.holder("Renamed")
		doc.account_number = self.payees.account_number()
		doc.save(ignore_permissions=True)
		frappe.db.commit()
		self.assertEqual(self._request_pay_to(res), raised)
		self.assertEqual(self._pay_to(*expense), raised)

		# Not forced: nothing links a request or an expense to the Payee (#1438), so Frappe's link
		# check lets the delete through.
		frappe.delete_doc("Payee", payee, ignore_permissions=True)
		frappe.db.commit()
		self.assertEqual(self._request_pay_to(res), raised)
		self.assertEqual(self._pay_to(*expense), raised)

	# --- approval and review -------------------------------------------------

	def test_approval_copies_the_account_onto_the_non_project_expense(self):
		payee = self.payees.payee()
		res = self._raise(self._type("Required"), payee=payee)
		out = approve_expense_request(res["name"])
		self.assertEqual(out["created_expense_doctype"], "Non Project Expenses")
		self.assertEqual(self._pay_to("Non Project Expenses", out["created_expense"]),
		                 self._account_of(payee))

	def test_approval_copies_the_account_onto_the_project_expense(self):
		payee = self.payees.payee()
		res = self._raise(self._type("Optional", project=True), projects=self.project, payee=payee)
		out = approve_expense_request(res["name"])
		self.assertEqual(out["created_expense_doctype"], "Project Expenses")
		self.assertEqual(self._pay_to("Project Expenses", out["created_expense"]), self._account_of(payee))

	def test_approval_copies_the_requests_account_even_after_the_vendors_payee_changed(self):
		"""The vendor moved to another Payee between the request and its approval: the expense is
		paid where the request said, as the reviewer saw it."""
		first, second = self.payees.payee(), self.payees.payee()
		vendor = self.payees.vendor(first)
		res = self._raise(self._type("Optional", project=True), projects=self.project, vendor=vendor)
		frappe.db.set_value("Vendors", vendor, "payee", second, update_modified=False)
		frappe.db.commit()
		out = approve_expense_request(res["name"])
		self.assertEqual(self._pay_to("Project Expenses", out["created_expense"]), self._account_of(first))

	def test_approval_of_a_request_with_no_account_leaves_the_expense_without_one(self):
		out = approve_expense_request(self._raise(self._type("Optional"))["name"])
		self.assertEqual(self._pay_to("Non Project Expenses", out["created_expense"]), (None,) * 5)

	def test_the_reviewer_sees_the_requests_pay_to_account(self):
		payee = self.payees.payee(holder=self.payees.holder("Ramesh"))
		res = self._raise(self._type("Required"), payee=payee)
		row = next(r for r in get_my_expense_requests()["requests"] if r["name"] == res["name"])
		account_name, account_number, ifsc, bank_name, bank_branch = self._account_of(payee)
		self.assertEqual(row["pay_to"], {
			"account_name": account_name, "account_number": account_number, "ifsc": ifsc,
			"bank_name": bank_name, "bank_branch": bank_branch,
		})

	def test_a_request_with_no_account_shows_none(self):
		res = self._raise(self._type("Optional"))
		row = next(r for r in get_my_expense_requests()["requests"] if r["name"] == res["name"])
		self.assertIsNone(row["pay_to"])

	def test_the_reviewer_reads_the_types_who_gets_paid(self):
		"""The review dialog words a missing account by the type's rule (#1466)."""
		res = self._raise(self._type("Required"), payee=self.payees.payee())
		row = next(r for r in get_my_expense_requests()["requests"] if r["name"] == res["name"])
		self.assertEqual(row["payee_rule"], "Required")

	def test_the_catalog_says_who_gets_paid_for_each_type(self):
		typ = self._type("Optional")
		routing.clear_cache()
		frappe.set_user(PM_USER)
		try:
			types = {t["expense_type"]: t for t in get_request_catalog()["types"]}
		finally:
			frappe.set_user("Administrator")
		self.assertEqual(types[typ]["payee_rule"], "Optional")


class TestExpenseTypeMasters(ExpenseTypeFlagGuard, FrappeTestCase):
	"""The Expense Packages tab writes through admin-gated endpoints.

	This matters because `Expense Type` carries `write = 1` for ~15 roles, Project Manager
	among them — so without a server gate a requester could edit the scope and the form
	governing their own requests.
	"""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		_make_user(PM_USER, "Nirmaan Project Manager Profile", ("Nirmaan Project Manager",))
		frappe.db.commit()
		cls.made: list[str] = []

	@classmethod
	def tearDownClass(cls):
		frappe.set_user("Administrator")
		for n in cls.made:
			if frappe.db.exists("Expense Type", n):
				frappe.delete_doc("Expense Type", n, force=True, ignore_permissions=True)
		if frappe.db.exists("Nirmaan Users", PM_USER):
			frappe.delete_doc("Nirmaan Users", PM_USER, force=True, ignore_permissions=True)
		if frappe.db.exists("User", PM_USER):
			frappe.delete_doc("User", PM_USER, force=True, ignore_permissions=True)
		frappe.db.commit()
		super().tearDownClass()

	def setUp(self):
		frappe.set_user("Administrator")

	def tearDown(self):
		frappe.set_user("Administrator")

	def test_pm_cannot_create_an_expense_type(self):
		from nirmaan_stack.api.expense_requests.masters import create_expense_type
		frappe.set_user(PM_USER)
		with self.assertRaises(frappe.PermissionError):
			create_expense_type(expense_name="exr_test_hack", project=1)
		frappe.set_user("Administrator")
		self.assertFalse(frappe.db.exists("Expense Type", "exr_test_hack"))

	def test_pm_cannot_edit_a_format(self):
		"""The refused write must leave the format EXACTLY as it was.

		Compared against the before-value rather than None: Hotel Expenses ships the
		accommodation format, and asserting None would only pass on an unseeded site.
		"""
		from nirmaan_stack.api.expense_requests.masters import save_expense_format
		before = frappe.db.get_value("Expense Type", "Hotel Expenses", "source_format")
		frappe.set_user(PM_USER)
		with self.assertRaises(frappe.PermissionError):
			save_expense_format(name="Hotel Expenses", source_format='{"a":1}')
		frappe.set_user("Administrator")
		self.assertEqual(
			frappe.db.get_value("Expense Type", "Hotel Expenses", "source_format"), before)

	def test_admin_can_create_and_rescope(self):
		from nirmaan_stack.api.expense_requests.masters import (
			create_expense_type, update_expense_type,
		)
		name = f"exr_test_type_{frappe.generate_hash(length=5)}"
		out = create_expense_type(expense_name=name, project=1, non_project=0)
		self.made.append(out["name"])
		self.assertEqual(frappe.db.get_value("Expense Type", name, "project"), 1)
		update_expense_type(name=name, project=1, non_project=1)
		row = frappe.db.get_value("Expense Type", name, ["project", "non_project"], as_dict=True)
		self.assertEqual((row.project, row.non_project), (1, 1))

	def test_an_expense_type_has_no_category(self):
		"""`Expense Category` and `Expense Type.expense_category` were removed (owner, 2026-10-27):
		the field is gone from the doctype, and the master no longer exists."""
		self.assertFalse(frappe.get_meta("Expense Type").has_field("expense_category"))
		# The DocType record itself goes when migrate runs the patch, so this pins the change in the
		# code -- the doctype's folder is gone and the patch that drops it is registered -- rather
		# than a database that may not have migrated yet.
		app = frappe.get_app_path("nirmaan_stack")
		self.assertFalse(os.path.exists(os.path.join(app, "nirmaan_stack", "doctype", "expense_category")))
		with open(os.path.join(app, "patches.txt")) as f:
			self.assertIn("nirmaan_stack.patches.v3_0.drop_expense_category", f.read().split())

	def test_a_type_made_in_desk_is_requestable(self):
		"""A type created directly in Desk, with nothing but a name and a scope, is requestable
		and routes to Admin."""
		from nirmaan_stack.services import expense_request_routing as r
		name = f"exr_test_desk_{frappe.generate_hash(length=5)}"
		d = frappe.new_doc("Expense Type")
		d.update({"expense_name": name, "non_project": 1})
		d.insert(ignore_permissions=True)
		self.made.append(name)
		frappe.db.commit()
		r.clear_cache()
		self.assertTrue(r.is_requestable(name))
		self.assertEqual(r.reviewer_role_for_type(name), r.DEFAULT_REVIEWER_ROLE)
		r.clear_cache()

	def test_a_type_with_neither_scope_is_refused(self):
		from nirmaan_stack.api.expense_requests.masters import create_expense_type
		with self.assertRaises(frappe.ValidationError):
			create_expense_type(expense_name="exr_test_noscope", project=0, non_project=0)
		self.assertFalse(frappe.db.exists("Expense Type", "exr_test_noscope"))

	def test_format_must_be_a_json_object_and_empty_clears_it(self):
		from nirmaan_stack.api.expense_requests.masters import (
			create_expense_type, save_expense_format,
		)
		name = f"exr_test_fmt_{frappe.generate_hash(length=5)}"
		self.made.append(create_expense_type(expense_name=name, non_project=1)["name"])

		with self.assertRaises(frappe.ValidationError):
			save_expense_format(name=name, source_format="{not json")
		with self.assertRaises(frappe.ValidationError):
			save_expense_format(name=name, source_format='["an array"]')

		save_expense_format(name=name, source_format='{"templateId":"x","templateVersion":1}')
		self.assertTrue(frappe.db.get_value("Expense Type", name, "source_format"))

		# EMPTY IS LEGITIMATE -- it clears the format and the type stays fully requestable.
		save_expense_format(name=name, source_format="")
		self.assertIsNone(frappe.db.get_value("Expense Type", name, "source_format"))

	# --- the request-form switch and per-type roles (2026-09-16) -------------

	def _made_type(self, **kw):
		from nirmaan_stack.api.expense_requests.masters import create_expense_type
		name = f"exr_test_m_{frappe.generate_hash(length=5)}"
		self.made.append(create_expense_type(expense_name=name, non_project=1, **kw)["name"])
		return name

	def test_the_form_switch_needs_a_format_and_clearing_the_format_turns_it_off(self):
		from nirmaan_stack.api.expense_requests.masters import (
			save_expense_format, set_expense_form_enabled,
		)
		name = self._made_type()
		with self.assertRaises(frappe.ValidationError):
			set_expense_form_enabled(name=name, enabled=1)

		save_expense_format(name=name, source_format='{"templateId":"x","templateVersion":1}')
		set_expense_form_enabled(name=name, enabled=1)
		self.assertEqual(frappe.db.get_value("Expense Type", name, "source_format_enabled"), 1)

		save_expense_format(name=name, source_format="")
		self.assertEqual(frappe.db.get_value("Expense Type", name, "source_format_enabled"), 0)

	def test_allowed_roles_are_saved_replaced_and_validated(self):
		from nirmaan_stack.api.expense_requests.masters import update_expense_type

		def stored(n):
			return frappe.get_all("Expense Type Role", filters={"parent": n, "parenttype": "Expense Type"},
			                      pluck="role_profile", order_by="idx asc")

		name = self._made_type(allowed_roles=[
			"Nirmaan Project Manager Profile", "Nirmaan Project Manager Profile",
			"Nirmaan HR Executive Profile"])
		self.assertEqual(stored(name), ["Nirmaan Project Manager Profile", "Nirmaan HR Executive Profile"])

		# Omitted leaves the list alone; sent replaces it (a JSON string is what a form posts).
		update_expense_type(name=name, non_project=1)
		self.assertEqual(len(stored(name)), 2)
		update_expense_type(name=name, non_project=1,
		                    allowed_roles='["Nirmaan PMO Executive Profile"]')
		self.assertEqual(stored(name), ["Nirmaan PMO Executive Profile"])

		with self.assertRaises(frappe.ValidationError):
			update_expense_type(name=name, non_project=1,
			                    allowed_roles=["Nirmaan Admin Profile"])
		with self.assertRaises(frappe.ValidationError):
			update_expense_type(name=name, non_project=1,
			                    allowed_roles=["Not A Profile"])
		self.assertEqual(stored(name), ["Nirmaan PMO Executive Profile"])

	def test_who_gets_paid_is_set_kept_when_omitted_and_validated(self):
		from nirmaan_stack.api.expense_requests.masters import update_expense_type

		def rule(n):
			return frappe.db.get_value("Expense Type", n, "payee_rule")

		name = self._made_type()
		self.assertEqual(rule(name), "Not asked")
		created = self._made_type(payee_rule="Optional")
		self.assertEqual(rule(created), "Optional")

		update_expense_type(name=name, non_project=1,
		                    payee_rule="Required")
		self.assertEqual(rule(name), "Required")
		update_expense_type(name=name, non_project=1)
		self.assertEqual(rule(name), "Required")
		with self.assertRaises(frappe.ValidationError):
			update_expense_type(name=name, non_project=1,
			                    payee_rule="Sometimes")
		self.assertEqual(rule(name), "Required")

	def test_pm_cannot_set_who_gets_paid(self):
		from nirmaan_stack.api.expense_requests.masters import update_expense_type
		name = self._made_type()
		frappe.set_user(PM_USER)
		with self.assertRaises(frappe.PermissionError):
			update_expense_type(name=name, non_project=1,
			                    payee_rule="Required")
		frappe.set_user("Administrator")
		self.assertEqual(frappe.db.get_value("Expense Type", name, "payee_rule"), "Not asked")

	def test_pm_cannot_switch_a_form_set_roles_or_read_access(self):
		from nirmaan_stack.api.expense_requests.masters import (
			get_expense_type_access, set_expense_form_enabled, update_expense_type,
		)
		name = self._made_type()
		frappe.set_user(PM_USER)
		with self.assertRaises(frappe.PermissionError):
			set_expense_form_enabled(name=name, enabled=0)
		with self.assertRaises(frappe.PermissionError):
			update_expense_type(name=name, non_project=1,
			                    allowed_roles=["Nirmaan Project Manager Profile"])
		with self.assertRaises(frappe.PermissionError):
			get_expense_type_access()
		frappe.set_user("Administrator")

	def test_the_access_read_never_offers_the_admin_profile(self):
		from nirmaan_stack.api.expense_requests.masters import get_expense_type_access
		name = self._made_type(allowed_roles=["Nirmaan HR Executive Profile"])
		out = get_expense_type_access()
		self.assertNotIn("Nirmaan Admin Profile", out["role_profiles"])
		self.assertIn("Nirmaan Project Manager Profile", out["role_profiles"])
		self.assertEqual(out["allowed_roles"][name], ["Nirmaan HR Executive Profile"])

	# --- rename (admin only, 2026-09-16) --------------------------------------

	def test_admin_rename_moves_links_roles_and_the_name_field(self):
		from nirmaan_stack.api.expense_requests.masters import rename_expense_type
		old = self._made_type(allowed_roles=["Nirmaan HR Executive Profile"])
		row = frappe.new_doc("Non Project Expenses")
		row.update({"type": old, "status": "Approved", "amount": 700,
		            "description": "exr_test_ rename link"})
		row.insert(ignore_permissions=True)
		frappe.db.commit()
		self.addCleanup(lambda: (frappe.delete_doc("Non Project Expenses", row.name, force=True,
		                                           ignore_permissions=True), frappe.db.commit()))

		new = f"{old}_renamed"
		self.assertEqual(rename_expense_type(name=old, new_name=new)["name"], new)
		self.made.append(new)

		self.assertFalse(frappe.db.exists("Expense Type", old))
		self.assertEqual(frappe.db.get_value("Expense Type", new, "expense_name"), new)
		self.assertEqual(frappe.db.get_value("Non Project Expenses", row.name, "type"), new)
		self.assertEqual(
			frappe.get_all("Expense Type Role", filters={"parent": new}, pluck="role_profile"),
			["Nirmaan HR Executive Profile"])

	def test_rename_refuses_a_name_the_code_uses_a_taken_name_and_a_blank(self):
		from nirmaan_stack.api.expense_requests.masters import (
			names_referenced_in_code, rename_expense_type,
		)
		for used in sorted(names_referenced_in_code()):
			if frappe.db.exists("Expense Type", used):
				with self.assertRaises(frappe.ValidationError):
					rename_expense_type(name=used, new_name=f"{used} exr_test")
				self.assertTrue(frappe.db.exists("Expense Type", used))
				self.assertFalse(frappe.db.exists("Expense Type", f"{used} exr_test"))

		a, b = self._made_type(), self._made_type()
		with self.assertRaises(frappe.ValidationError):
			rename_expense_type(name=a, new_name=b)
		with self.assertRaises(frappe.ValidationError):
			rename_expense_type(name=a, new_name="  ")
		self.assertTrue(frappe.db.exists("Expense Type", a))

	def test_pm_cannot_rename(self):
		from nirmaan_stack.api.expense_requests.masters import rename_expense_type
		name = self._made_type()
		frappe.set_user(PM_USER)
		with self.assertRaises(frappe.PermissionError):
			rename_expense_type(name=name, new_name=f"{name}_x")
		frappe.set_user("Administrator")
		self.assertTrue(frappe.db.exists("Expense Type", name))
