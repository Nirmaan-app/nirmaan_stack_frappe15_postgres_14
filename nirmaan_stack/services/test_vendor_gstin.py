# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# See license.txt

"""`normalize_gstin`: the one normal form two GSTINs are compared in (#1815). Pure: `DEVENV unit`."""

import unittest

from nirmaan_stack.services.vendor_gstin import normalize_gstin

# Made-up GSTIN with a correct check digit.
GSTIN = "27ZQXCV7319R1ZD"


class TestNormalizeGstin(unittest.TestCase):
    def test_upper_case_with_every_space_removed(self):
        for typed in (GSTIN, GSTIN.lower(), f" {GSTIN[:2]} {GSTIN[2:7]}\t{GSTIN[7:]}\n"):
            with self.subTest(typed=typed):
                self.assertEqual(normalize_gstin(typed), GSTIN)

    def test_blank_is_empty(self):
        for blank in (None, "", "   "):
            with self.subTest(blank=blank):
                self.assertEqual(normalize_gstin(blank), "")
