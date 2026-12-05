# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# See license.txt
"""Pure rule for a Vendor's Vendor Code from its GSTIN. No DB.

The save path (`Vendors.validate`) is pinned by `doctype/vendors/test_vendor_code.py`.

    bench --site localhost run-tests --module nirmaan_stack.services.test_vendor_code
"""

import unittest

from nirmaan_stack.services.vendor_code import vendor_code_from_gstin


class TestVendorCodeFromGstin(unittest.TestCase):
	def test_the_owner_example(self):
		# 6th, 1st-2nd, 8th-11th, 13th characters.
		self.assertEqual(vendor_code_from_gstin("29AARCA4819R2ZN"), "C-29-4819-2")

	def test_other_states_and_holder_types(self):
		cases = {
			"33AARCA4819R1ZQ": "C-33-4819-1",
			"29ABCFS1234K1Z5": "F-29-1234-1",
			"27ABCPK1234L1ZX": "P-27-1234-1",
			"07ABCHE5678M9ZA": "H-07-5678-9",
		}
		for gstin, code in cases.items():
			with self.subTest(gstin):
				self.assertEqual(vendor_code_from_gstin(gstin), code)

	def test_a_letter_registration_number_is_kept(self):
		self.assertEqual(vendor_code_from_gstin("29AARCA4819RAZN"), "C-29-4819-A")

	def test_read_in_normal_form(self):
		for gstin in ("29aarca4819r2zn", " 29AARCA 4819R2ZN ", "29 aarca 4819 r2zn"):
			with self.subTest(gstin):
				self.assertEqual(vendor_code_from_gstin(gstin), "C-29-4819-2")

	def test_blank_when_there_is_no_gstin(self):
		for gstin in (None, "", "   "):
			with self.subTest(gstin=gstin):
				self.assertEqual(vendor_code_from_gstin(gstin), "")

	def test_blank_when_not_15_characters(self):
		for gstin in ("29AARCA4819R2Z", "29AARCA4819R2ZNX", "AARCA4819R"):
			with self.subTest(gstin):
				self.assertEqual(vendor_code_from_gstin(gstin), "")
