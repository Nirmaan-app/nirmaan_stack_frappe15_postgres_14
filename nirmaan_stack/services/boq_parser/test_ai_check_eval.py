# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# See license.txt

import json
import tempfile
import unittest
from pathlib import Path

from nirmaan_stack.services.boq_parser.ai_check_eval import _derived_levels, apply_check, score_run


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


def _truth(x, label, parent=None, copied=False):
    return {"excel_row": x, "final_label": label, "final_parent": parent, "stored_label": label,
            "stored_parent": parent, "copied": copied, "skip": False}


class TestScoreRun(unittest.TestCase):
    """One sheet, scored against the reviewer's answers: rows 10 preamble, 11 preamble under 10, 12 item, 13 note,
    14 item. The parser hangs 12 and 14 under 11; the reviewer put 12 under 10 and kept 14 under 11."""

    ROWS = [_row(0, "preamble"), _row(1, "preamble", 0), _row(2, "line_item", 1), _row(3, "note", 0),
            _row(4, "line_item", 1)]
    TRUTH = [_truth(10, "preamble"), _truth(11, "preamble", 10), _truth(12, "line_item", 10),
             _truth(13, "note", 10), _truth(14, "line_item", 11)]

    def _score(self, answers, truth=None, failed=False):
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp)
            (data / "dataset.json").write_text(json.dumps({"B": {"project": "P", "sheets": {
                "S": {"rows": truth or self.TRUTH}}}}))
            (data / "frozen.json").write_text(json.dumps({"skip_sheets": [], "unseen_label": [], "unseen_parent": []}))
            run = data / "ai" / "r"
            run.mkdir(parents=True)
            (run / "sheets.json").write_text(json.dumps([{"boq": "B", "sheet": "S", "rows": self.ROWS,
                                                         "idx_map": {}, "chunks": [{"id": "c0", "allowed": None}]}]))
            a = {"error": "errored"} if failed else {"suggestions": answers}
            (run / "answers1.json").write_text(json.dumps({"usage": {}, "cost": 0, "answers": {"c0": a}}))
            return score_run(data, "r")

    def test_a_right_parent_answer_is_caught_and_a_wrong_one_is_a_wrong_flag(self):
        c = self._score([_sug(2, parent=0), _sug(4, parent=0)])
        self.assertEqual((c["parent caught"], c["parent caught, fix right"], c["parent wrong flag"],
                          c["parent missed"], c["headline"]), (1, 1, 1, 0, 1))

    def test_no_answer_leaves_the_wrong_parent_missed(self):
        c = self._score([])
        self.assertEqual((c["parent missed"], c["parent wrong flag"], c["rows"], c["headline"]), (1, 0, 5, 1))

    def test_a_sheet_with_a_failed_chunk_is_scored_without_claude(self):
        c = self._score([_sug(2, parent=0)], failed=True)
        self.assertEqual((c["sheets with a failed chunk (scored without Claude)"], c["parent missed"]), (1, 1))

    def test_a_wrong_parent_under_a_rightly_retyped_preamble_is_surfaced_not_missed(self):
        truth = [_truth(10, "preamble"), _truth(11, "note", 10), _truth(12, "line_item", 10),
                 _truth(13, "note", 10), _truth(14, "line_item", 10)]
        c = self._score([_sug(1, "note", "High")], truth)
        self.assertEqual((c["label caught"], c["parent surfaced by a right retype"], c["parent missed"]), (1, 2, 0))

    def test_a_copied_revision_row_is_never_flagged(self):
        truth = [*self.TRUTH[:4], _truth(14, "line_item", 11, copied=True)]
        c = self._score([_sug(4, parent=0)], truth)
        self.assertEqual(c["parent wrong flag"], 0)


if __name__ == "__main__":
    unittest.main()
