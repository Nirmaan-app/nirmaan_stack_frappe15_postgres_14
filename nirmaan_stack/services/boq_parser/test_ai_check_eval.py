# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# See license.txt

import unittest

from nirmaan_stack.services.boq_parser.ai_check_eval import _derived_levels, apply_check


def _row(i, label, parent=-1, unit="", qty=None, merged=0):
    return {"row_index": i, "source_row_number": 10 + i, "classification": label, "parent_index": parent,
            "unit": unit, "qty_total": qty, "qty_by_area": None, "merged_into_row": merged}


def _sug(i, label=None, conf=None, parent=None, root=False):
    return {"row_index": i, "ai_suggested_classification": label, "ai_classification_confidence": conf,
            "ai_suggested_parent": -1 if root else parent, "ai_suggested_is_root": root}


# 0 preamble; 1 preamble under 0; 2 item under 1; 3 a "preamble" with a unit under 0 (a leaf); 4 note under 2
SHEET = [_row(0, "preamble"), _row(1, "preamble", 0), _row(2, "line_item", 1, "Nos", 3), _row(3, "preamble", 0),
         _row(4, "note", 2)]


class TestApplyCheck(unittest.TestCase):
    def test_no_answers_flags_only_a_non_item_with_a_unit_or_quantity(self):
        sheet = [*SHEET[:3], _row(3, "preamble", 0, "Nos"), SHEET[4]]
        view = apply_check(sheet, [])
        self.assertEqual({i for i, v in view.items() if v[2] or v[3]}, {3})
        self.assertEqual(view[3][:4], ("preamble", 0, True, False))

    def test_a_sure_preamble_to_item_answer_is_applied_and_leaves_no_flag(self):
        view = apply_check(SHEET, [_sug(3, "line_item", "High")])
        self.assertEqual(view[3][:4], ("line_item", 0, False, False))

    def test_a_sure_answer_on_a_preamble_with_a_preamble_child_is_only_flagged(self):
        view = apply_check(SHEET, [_sug(0, "line_item", "High")])
        self.assertEqual(view[0][:3], ("preamble", None, True))

    def test_a_medium_answer_is_only_flagged(self):
        view = apply_check(SHEET, [_sug(3, "line_item", "Medium")])
        self.assertEqual(view[3][:3], ("preamble", 0, True))
        self.assertEqual(view[3][4], "line_item")

    def test_a_parent_answer_flags_the_parent_and_keeps_the_parsed_one_shown(self):
        view = apply_check(SHEET, [_sug(4, parent=1)])
        self.assertEqual(view[4], ("note", 2, False, True, "note", 1))

    def test_a_root_answer_flags_only_a_row_that_has_a_parent(self):
        view = apply_check(SHEET, [_sug(0, root=True), _sug(1, root=True)])
        self.assertFalse(view[0][3])
        self.assertEqual(view[1][3:], (True, "preamble", None))

    def test_a_merged_row_is_never_flagged(self):
        sheet = [*SHEET[:4], _row(4, "note", 2, "Nos", merged=11)]
        view = apply_check(sheet, [_sug(4, "line_item", "Low", parent=0)])
        self.assertEqual(view[4][2:4], (False, False))


class TestDerivedLevels(unittest.TestCase):
    def test_a_preamble_level_counts_its_preamble_ancestors(self):
        rows = [dict(r) for r in SHEET]
        _derived_levels(rows)
        self.assertEqual([r["effective_level"] for r in rows], [1, 2, None, 2, None])


if __name__ == "__main__":
    unittest.main()
