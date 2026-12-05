"""Tests of release_check.py's pure part: which `tabPatch Log` string each patches.txt entry leaves, and which
fields must have a column. Expected values follow frappe/modules/patch_handler.py and frappe/model/__init__.py.

Stdlib only, no site:  python3 scripts/test_release_check.py   (the DB side: bash scripts/test_release_check.sh)
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from release_check import expected_columns, expected_patch_log, find_gaps, render  # noqa: E402

# frappe.model.no_value_fields as of Frappe v15, copied so this test needs no frappe.
NO_VALUE = {
    "Section Break", "Column Break", "Tab Break", "Attachment Gallery", "HTML", "Table", "Table MultiSelect",
    "Button", "Image", "Fold", "Heading",
}


class TestExpectedPatchLog(unittest.TestCase):
    def test_ini_form_keeps_the_inline_version_tag_and_drops_comment_lines(self):
        text = (
            "[pre_model_sync]\n# a comment\nmyapp.patches.a\n\n"
            "[post_model_sync]\n; also a comment\n  myapp.patches.b #v3  \n"
            'execute:frappe.delete_doc("Page", "x") #2\n'
        )
        self.assertEqual(
            expected_patch_log(text),
            ["myapp.patches.a", "myapp.patches.b #v3", 'execute:frappe.delete_doc("Page", "x") #2'],
        )

    def test_a_finally_patch_is_logged_without_its_prefix(self):
        text = "[pre_model_sync]\n[post_model_sync]\nfinally:myapp.patches.last\n"
        self.assertEqual(expected_patch_log(text), ["myapp.patches.last"])

    def test_a_finally_patch_loses_every_finally_tag_as_frappe_strips_them_all(self):
        text = "[pre_model_sync]\n[post_model_sync]\nfinally:execute:print('finally: done')\n"
        self.assertEqual(expected_patch_log(text), ["execute:print(' done')"])

    def test_only_the_two_sections_frappe_runs_are_read(self):
        text = "[pre_model_sync]\napp.a\n[post_model_sync]\napp.b\n[notes]\napp.never_run\n"
        self.assertEqual(expected_patch_log(text), ["app.a", "app.b"])

    def test_old_form_strips_the_whole_file_before_testing_for_a_hash(self):
        self.assertEqual(expected_patch_log("\n  # first\napp.a\n"), ["app.a"])

    def test_old_form_skips_only_lines_that_start_with_a_hash(self):
        # frappe.get_file_items tests "#" before stripping: an indented "#x" is a patch there, so it is here.
        text = "myapp.patches.a\n# comment\n\n  #myapp.patches.indented\n"
        self.assertEqual(expected_patch_log(text), ["myapp.patches.a", "#myapp.patches.indented"])


class TestExpectedColumns(unittest.TestCase):
    def test_data_fields_have_columns_layout_and_table_fields_do_not(self):
        doctype = {"name": "RC Order", "fields": [
            {"fieldname": "amount", "fieldtype": "Currency"},
            {"fieldname": "sb", "fieldtype": "Section Break"},
            {"fieldname": "rows", "fieldtype": "Table"},
            {"fieldname": "tags", "fieldtype": "Table MultiSelect"},
            {"fieldname": "note", "fieldtype": "Small Text"},
            {"fieldname": "computed", "fieldtype": "Data", "is_virtual": 1},
        ]}
        self.assertEqual(expected_columns(doctype, NO_VALUE), ("tabRC Order", ["amount", "note"]))

    def test_single_and_virtual_doctypes_have_no_table(self):
        field = [{"fieldname": "x", "fieldtype": "Data"}]
        self.assertIsNone(expected_columns({"name": "S", "issingle": 1, "fields": field}, NO_VALUE))
        self.assertIsNone(expected_columns({"name": "V", "is_virtual": 1, "fields": field}, NO_VALUE))


class TestGapsAndVerdict(unittest.TestCase):
    PATCHES = "[pre_model_sync]\n[post_model_sync]\napp.p1\napp.p2 #v2\n"
    DOCTYPES = [{"name": "RC Order", "fields": [{"fieldname": "a", "fieldtype": "Data"},
                                               {"fieldname": "b", "fieldtype": "Int"}]}]

    def test_nothing_missing_is_pass(self):
        gaps = find_gaps(self.PATCHES, self.DOCTYPES, ["app.p1", "app.p2 #v2"], {"tabRC Order": {"a", "b"}}, NO_VALUE)
        self.assertEqual(render(*gaps), ["PASS"])

    def test_every_gap_is_listed_then_fail(self):
        # "app.p2" without its tag is a different Patch Log string: Frappe would run "app.p2 #v2" again.
        gaps = find_gaps(self.PATCHES, self.DOCTYPES, ["app.p1", "app.p2"], {"tabRC Order": {"a"}}, NO_VALUE)
        self.assertEqual(render(*gaps), [
            "patch not in tabPatch Log: app.p2 #v2",
            "field with no column: RC Order.b  (table `tabRC Order`)",
            "1 patch(es) not run, 1 field(s) with no column",
            "FAIL",
        ])

    def test_a_missing_table_lists_every_field(self):
        gaps = find_gaps(self.PATCHES, self.DOCTYPES, ["app.p1", "app.p2 #v2"], {}, NO_VALUE)
        self.assertEqual(gaps[1], [("RC Order", "a"), ("RC Order", "b")])


if __name__ == "__main__":
    unittest.main()
