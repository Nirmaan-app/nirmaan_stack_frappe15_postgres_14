# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# See license.txt

"""One GSTIN, one Vendor, held by the database (#1815, spec #1812): the unique rule, the patch that adds it,
and two connections saving the same GSTIN at once.

    DEVENV test --module nirmaan_stack.nirmaan_stack.doctype.vendors.test_vendor_gstin_unique

⚠️ RUNS AGAINST THE SITE DATABASE. The rule and patch cases roll back (PostgreSQL DDL is transactional, so an
index a case drops comes back). The race case must commit on two connections: it removes only the Vendors it
made, found by its own made-up name and GSTIN. The two Vendors' naming-series steps stay used.
"""

import threading
import traceback
import unittest

import frappe
from frappe.tests.utils import FrappeTestCase

from nirmaan_stack.nirmaan_stack.doctype.vendors.vendors import GSTIN_UNIQUE_INDEX, is_gstin_taken
from nirmaan_stack.patches.v3_0 import vendors_one_per_gstin
from nirmaan_stack.services.outflow_import.test_concurrency import _unique_violation_by
from nirmaan_stack.services.vendor_by_gstin import _is_concurrent_refusal

# Made-up GSTINs with a correct check digit; no real business holds them.
GSTIN_A = "33QWZPT4826M1Z2"
GSTIN_B = "24QWZPT4826M2Z0"
RULE_VENDOR = "_Test GSTIN Rule Vendor"
RACE_VENDOR = "_Test GSTIN Race Vendor"
ACTOR = "Administrator"


def _new_vendor(name, gst, vendor_type="Material"):
	return frappe.get_doc({
		"doctype": "Vendors",
		"vendor_name": name,
		"vendor_type": vendor_type,
		"vendor_gst": gst,
		"vendor_category": {"categories": []},
	})


def _unchecked_insert(name, gst, vendor_type="Material"):
	"""A Vendor written past the save's own check, as a raw import or an old row would be: only the
	database can refuse it."""
	doc = _new_vendor(name, gst, vendor_type)
	doc.set_new_name()
	doc.db_insert()
	return doc.name


def _vendors_holding(name, gst):
	return frappe.get_all(
		"Vendors",
		filters={"vendor_name": name, "vendor_gst": ["in", [gst, gst.lower()]]},
		pluck="name",
	)


class TestTheDatabaseRule(FrappeTestCase):
	def tearDown(self):
		frappe.db.rollback()

	def test_the_rule_is_on_after_the_patch(self):
		vendors_one_per_gstin.execute()
		self.assertTrue(frappe.db.sql("SELECT 1 FROM pg_indexes WHERE indexname = %s", GSTIN_UNIQUE_INDEX))

	def test_the_database_refuses_a_second_vendor_with_a_held_gstin_whatever_its_case_or_spacing(self):
		vendors_one_per_gstin.execute()
		_unchecked_insert(RULE_VENDOR, GSTIN_A)
		for typed in (GSTIN_A.lower(), f"{GSTIN_A[:2]} {GSTIN_A[2:]}"):
			with self.subTest(typed=typed):
				frappe.db.savepoint("second")
				with self.assertRaises(frappe.ValidationError) as refused:
					_unchecked_insert(RULE_VENDOR, typed, vendor_type="Service")
				frappe.db.rollback(save_point="second")
				self.assertIn("already registered to another vendor", str(refused.exception))

	def test_blank_gstins_are_allowed_many_times(self):
		vendors_one_per_gstin.execute()
		names = [_unchecked_insert(RULE_VENDOR, gst, vendor_type="Service") for gst in (None, "", "  ", None)]
		self.assertEqual(len(set(names)), 4)


class TestThePatchRefusesSharedGstins(FrappeTestCase):
	def tearDown(self):
		frappe.db.rollback()

	def test_the_patch_names_the_vendors_that_share_a_gstin_and_adds_no_rule(self):
		frappe.db.sql(f'DROP INDEX IF EXISTS "{GSTIN_UNIQUE_INDEX}"')
		first = _unchecked_insert(RULE_VENDOR, GSTIN_B)
		second = _unchecked_insert(RULE_VENDOR, f" {GSTIN_B.lower()}", vendor_type="Service")
		with self.assertRaises(frappe.ValidationError) as refused:
			vendors_one_per_gstin.execute()
		message = str(refused.exception)
		self.assertIn(GSTIN_B, message)
		self.assertIn(first, message)
		self.assertIn(second, message)
		self.assertFalse(frappe.db.sql("SELECT 1 FROM pg_indexes WHERE indexname = %s", GSTIN_UNIQUE_INDEX))


def _on_own_connection(site, sites_path, fn, out, snapshot_taken=None, release=None):
	"""Run `fn` as one web request does: its own connection, a commit at the end. With `snapshot_taken`,
	first make one read -- the transaction's snapshot -- then wait for `release`."""
	frappe.init(site=site, sites_path=sites_path)
	try:
		frappe.connect()
		frappe.flags.in_test = True
		frappe.set_user(ACTOR)
		if snapshot_taken is not None:
			frappe.db.sql('SELECT 1 FROM "tabVendors" LIMIT 1')
			snapshot_taken.set()
			release.wait(120)
		out["result"] = fn()
		frappe.db.commit()
	except Exception as exc:
		frappe.db.rollback()
		out["error"] = f"{exc!r}\n{traceback.format_exc()}"
	finally:
		frappe.destroy()


class TestTwoSavesOfOneGstinAtOnce(FrappeTestCase):
	"""Two connections save a Vendor with one new GSTIN at the same moment: exactly one Vendor results.

	HOW THE RACE IS FORCED, WITHOUT SLEEPS (as `api/outflow_import/test_cashbook_one_expense_race`). Frappe
	runs PostgreSQL at REPEATABLE READ: the LATE connection takes its snapshot, the EARLY one saves and
	commits, then the late one saves. Its own check reads the old snapshot and finds no holder, so only the
	database rule can refuse it. The two are of different types, so they take different naming series and
	cannot collide on the series row instead."""

	def setUp(self):
		super().setUp()
		frappe.db.commit()
		self.assertEqual(_vendors_holding(RACE_VENDOR, GSTIN_A), [], "a race Vendor is left from an earlier run")
		self.addCleanup(self._remove_race_vendors)

	def _remove_race_vendors(self):
		frappe.db.rollback()
		for name in _vendors_holding(RACE_VENDOR, GSTIN_A):
			# Raw, no hook skipped that matters: the race Vendors have no categories, Payee or address.
			frappe.db.delete("Vendors", {"name": name})
		frappe.db.commit()

	def test_two_saves_of_one_new_gstin_at_once_make_one_vendor(self):
		site = (frappe.local.site, frappe.local.sites_path)
		snapshot_taken, release = threading.Event(), threading.Event()
		late_out, early_out = {}, {}
		late = threading.Thread(
			target=_on_own_connection,
			args=(*site, lambda: _new_vendor(RACE_VENDOR, GSTIN_A.lower(), "Service").insert(ignore_permissions=True).name,
				  late_out, snapshot_taken, release),
		)
		late.start()
		try:
			self.assertTrue(snapshot_taken.wait(60), late_out.get("error"))
			early = threading.Thread(
				target=_on_own_connection,
				args=(*site, lambda: _new_vendor(RACE_VENDOR, GSTIN_A).insert(ignore_permissions=True).name, early_out),
			)
			early.start()
			early.join(120)
		finally:
			release.set()
			late.join(120)

		self.assertNotIn("error", early_out, early_out.get("error"))
		frappe.db.commit()  # a fresh snapshot, after both connections finished
		self.assertEqual(_vendors_holding(RACE_VENDOR, GSTIN_A), [early_out["result"]])
		self.assertIn("already registered to another vendor", late_out.get("error", ""))


class TestARefusalIsKnownByItsConstraintName(unittest.TestCase):
	"""A unique refusal is recognised by the refusing constraint's name, never by searching the error's text
	(`outflow_import.concurrency.is_unique_refusal_by_index`, #1812 review)."""

	def _raised_from(self, cause):
		"""`cause` re-raised as Frappe's insert does: a ValidationError chained from it."""
		try:
			try:
				raise cause
			except Exception:
				raise frappe.UniqueValidationError("Vendors", "VEN-Expense-0001", cause)
		except frappe.UniqueValidationError as wrapped:
			return wrapped

	def test_the_gstin_index_refusal_is_a_taken_gstin(self):
		self.assertTrue(is_gstin_taken(self._raised_from(_unique_violation_by(GSTIN_UNIQUE_INDEX))))

	def test_an_error_that_only_names_the_gstin_index_is_not_a_taken_gstin(self):
		self.assertFalse(is_gstin_taken(frappe.ValidationError(f"index {GSTIN_UNIQUE_INDEX} is being rebuilt")))
		self.assertFalse(is_gstin_taken(self._raised_from(_unique_violation_by("tabVendors_pkey"))))

	def test_the_series_key_refusal_is_a_refusal_a_fresh_try_gets_past(self):
		self.assertTrue(_is_concurrent_refusal(self._raised_from(_unique_violation_by("tabSeries_pkey"))))

	def test_an_error_that_only_names_the_series_key_is_not(self):
		self.assertFalse(_is_concurrent_refusal(frappe.ValidationError("tabSeries_pkey could not be read")))
