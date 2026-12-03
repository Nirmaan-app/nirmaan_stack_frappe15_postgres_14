# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""`fit_data_field`: outside text made fit for a Data field. Pure: `DEVENV unit nirmaan_stack.services.test_data_field`."""

import unittest

from nirmaan_stack.services.data_field import fit_data_field


class TestFitDataField(unittest.TestCase):
    def test_a_nul_and_other_control_characters_are_dropped(self):
        self.assertEqual(fit_data_field("Test\x00 Neelgiri\x07 Paints\x1b"), "Test Neelgiri Paints")

    def test_tabs_and_line_breaks_become_spaces_and_the_ends_are_trimmed(self):
        self.assertEqual(fit_data_field("  Test Neelgiri\nPaints\t\r\n"), "Test Neelgiri Paints")

    def test_text_past_the_length_is_cut_and_trimmed_again(self):
        self.assertEqual(fit_data_field("ab " * 60), ("ab " * 60)[:140].strip())
        self.assertEqual(len(fit_data_field("x" * 500)), 140)
        self.assertEqual(fit_data_field("abcdef", length=4), "abcd")

    def test_blank_and_none_are_empty(self):
        for value in (None, "", " \x00 "):
            with self.subTest(value=value):
                self.assertEqual(fit_data_field(value), "")

    def test_letters_outside_ascii_stay(self):
        self.assertEqual(fit_data_field("Shrī Gaṇeśa Traders"), "Shrī Gaṇeśa Traders")
