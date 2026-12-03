# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# See license.txt

"""The Vendor types: the doctype's Select options are `VENDOR_TYPES`, and an Expense Vendor's ID
and PAN (spec #1812, #1817). Pure: no site, no DB.

    devenv.sh unit nirmaan_stack.services.test_vendor_types
"""

import json
import unittest
from pathlib import Path

from nirmaan_stack.services.vendor_types import VENDOR_TYPES, id_prefix, pan_from_gstin

VENDORS_JSON = Path(__file__).resolve().parents[1] / "nirmaan_stack" / "doctype" / "vendors" / "vendors.json"


class TestVendorTypes(unittest.TestCase):
    def test_the_doctype_offers_exactly_the_vendor_types(self):
        fields = json.loads(VENDORS_JSON.read_text())["fields"]
        options = next(f["options"] for f in fields if f["fieldname"] == "vendor_type").split("\n")
        self.assertEqual(tuple(options), VENDOR_TYPES)

    def test_an_expense_vendor_is_numbered_in_ven_expense(self):
        self.assertEqual(id_prefix("Expense Vendor"), "VEN-Expense-")

    def test_other_types_keep_their_prefixes(self):
        self.assertEqual(id_prefix("Material"), "VEN-Material-")
        self.assertEqual(id_prefix("Service"), "VEN-Service-")
        self.assertEqual(id_prefix("Material & Service"), "VEN-Material & Service-")

    def test_the_pan_is_characters_3_to_12_of_the_gstin(self):
        self.assertEqual(pan_from_gstin("29AAACZ9876K1ZA"), "AAACZ9876K")
        self.assertEqual(pan_from_gstin(" 29aaacz9876k1za "), "AAACZ9876K")

    def test_no_pan_from_a_gstin_that_is_not_15_characters(self):
        for gstin in (None, "", "29AAACZ9876K1Z", "29AAACZ9876K1ZAB"):
            with self.subTest(gstin=gstin):
                self.assertIsNone(pan_from_gstin(gstin))
