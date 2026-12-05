# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# See license.txt

"""`Vendors.validate` sets the Vendor Code from the GSTIN on every save (`services/vendor_code.py`, whose
pure rule is pinned by `services/test_vendor_code.py`).

    bench --site localhost run-tests --module nirmaan_stack.nirmaan_stack.doctype.vendors.test_vendor_code

⚠️ RUNS AGAINST THE LIVE SITE DB. Each vendor is inserted and saved through the document layer inside the
test's own transaction, and `tearDown` rolls it back: nothing on this save path commits, so no vendor,
Version row or naming-series step survives the run. The GSTINs are made up, with a PAN no real vendor holds.
"""

import frappe
from frappe.tests.utils import FrappeTestCase

VENDOR_NAME = "_Test Vendor Code Vendor"
GSTIN = "29ZZQCZ9876Q2ZN"  # -> C-29-9876-2
GSTIN_OTHER_STATE = "33ZZQCZ9876Q1ZQ"  # same PAN, Tamil Nadu -> C-33-9876-1
# Two different firms whose PANs share the type letter F and the digits 9875: one code for both.
FIRM_A = "29ZZQFA9875Q1ZA"
FIRM_B = "29ZZRFB9875R1ZB"


class TestVendorCodeOnSave(FrappeTestCase):
	def tearDown(self):
		frappe.db.rollback()

	def _insert(self, gstin=None, vendor_type="Material", **values):
		doc = frappe.get_doc({
			"doctype": "Vendors",
			"vendor_name": VENDOR_NAME,
			"vendor_type": vendor_type,
			"vendor_gst": gstin,
			# Never None: the after_insert hook reads vendor_category["categories"].
			"vendor_category": {"categories": []},
			**values,
		})
		doc.insert(ignore_permissions=True)
		return doc.name

	def _edit(self, name, **values):
		doc = frappe.get_doc("Vendors", name)
		doc.update(values)
		doc.save(ignore_permissions=True)

	def _code(self, name):
		return frappe.db.get_value("Vendors", name, "vendor_code")

	# --- create ---

	def test_create_with_a_gstin_sets_the_code(self):
		self.assertEqual(self._code(self._insert(GSTIN)), "C-29-9876-2")

	def test_create_without_a_gstin_leaves_it_blank(self):
		self.assertIsNone(self._code(self._insert(None, vendor_type="Service")))

	def test_a_gstin_typed_in_small_letters_with_spaces_is_read(self):
		self.assertEqual(self._code(self._insert(" 29zzqcz 9876q2zn ")), "C-29-9876-2")

	def test_a_code_sent_by_a_form_is_overwritten(self):
		self.assertEqual(self._code(self._insert(GSTIN, vendor_code="X-00-0000-0")), "C-29-9876-2")

	def test_a_code_sent_without_a_gstin_is_cleared(self):
		self.assertIsNone(self._code(self._insert(None, vendor_type="Service", vendor_code="X-00-0000-0")))

	def test_an_expense_vendor_gets_one_too(self):
		self.assertEqual(self._code(self._insert(GSTIN, vendor_type="Expense Vendor")), "C-29-9876-2")

	# --- update ---

	def test_gstin_added_later_sets_the_code(self):
		name = self._insert(None, vendor_type="Service")
		self._edit(name, vendor_gst=GSTIN)
		self.assertEqual(self._code(name), "C-29-9876-2")

	def test_gstin_changed_changes_the_code(self):
		name = self._insert(GSTIN)
		self._edit(name, vendor_gst=GSTIN_OTHER_STATE)
		self.assertEqual(self._code(name), "C-33-9876-1")

	def test_gstin_cleared_blanks_the_code(self):
		name = self._insert(GSTIN, vendor_type="Service")
		self._edit(name, vendor_gst=None)
		self.assertIsNone(self._code(name))

	def test_a_save_that_leaves_the_gstin_keeps_the_code(self):
		name = self._insert(GSTIN)
		self._edit(name, vendor_mobile="9999999999")
		self.assertEqual(self._code(name), "C-29-9876-2")

	def test_a_code_edited_by_hand_is_put_back(self):
		name = self._insert(GSTIN)
		self._edit(name, vendor_code="X-00-0000-0")
		self.assertEqual(self._code(name), "C-29-9876-2")

	# --- not unique ---

	def test_two_vendors_may_share_a_code(self):
		a = self._insert(FIRM_A)
		b = self._insert(FIRM_B)
		self.assertEqual(self._code(a), "F-29-9875-1")
		self.assertEqual(self._code(b), "F-29-9875-1")
