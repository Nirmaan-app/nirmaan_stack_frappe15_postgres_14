# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# See license.txt

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from nirmaan_stack.services.boq_parser import replay_eval
from nirmaan_stack.services.boq_parser.review_feedback_report import ROOT, final_answer


def _truth(excel_row, final_label="line_item", final_parent=None, stored_label=None, stored_parent="same",
           copied=False, skip=False):
    return {
        "excel_row": excel_row, "final_label": final_label, "final_parent": final_parent,
        "stored_label": final_label if stored_label is None else stored_label,
        "stored_parent": final_parent if stored_parent == "same" else stored_parent,
        "copied": copied, "skip": skip, "committed_at": "2026-11-01",
    }


# Sheet "S" of BOQ-1: row 1 a preamble, rows 2-3 its line items, row 4 a spacer (never scored).
SHEET_ROWS = [
    _truth(1, "preamble"),
    _truth(2, "line_item", 1),
    # The reviewer moved row 3 from the root to under row 1: a corrected row.
    _truth(3, "line_item", 1, stored_parent=None),
    _truth(4, "spacer"),
]
TODAY = {1: ("preamble", None, {}), 2: ("line_item", 1, {}), 3: ("line_item", None, {}), 4: ("spacer", None, {})}


def replay_today(job):
    return {"boq": job[0], "error": None, "sheets": {"S": dict(TODAY)}}


def replay_broken(job):
    """Row 2 becomes a note at the root: one label and one parent mistake on a row the reviewer kept."""
    return {"boq": job[0], "error": None, "sheets": {"S": {**TODAY, 2: ("note", None, {})}}}


def replay_fixed(job):
    return {"boq": job[0], "error": None, "sheets": {"S": {**TODAY, 3: ("line_item", 1, {})}}}


def replay_extra_row(job):
    return {"boq": job[0], "error": None, "sheets": {"S": {**TODAY, 5: ("note", None, {})}}}


class TestSplit(unittest.TestCase):
    def test_revisions_of_one_project_share_a_side(self):
        for project in (f"PROJ-{i:05}" for i in range(200)):
            self.assertEqual(replay_eval.split_of("BOQ-26-00001", project),
                             replay_eval.split_of("BOQ-26-00999", project))

    def test_about_a_third_of_projects_are_test(self):
        sides = [replay_eval.split_of("x", f"PROJ-{i:05}") for i in range(1000)]
        self.assertTrue(250 <= sides.count("test") <= 350, sides.count("test"))

    def test_a_boq_without_project_splits_by_its_own_name(self):
        self.assertEqual(replay_eval.split_of("BOQ-26-00007", ""), replay_eval.split_of("x", "BOQ-26-00007"))


class TestRowVerdict(unittest.TestCase):
    def test_a_row_the_reviewer_kept_is_right_when_the_replay_matches_it(self):
        t = _truth(2, "line_item", 1)
        self.assertEqual(replay_eval.row_verdict(t, ("line_item", 1)), (False, False, True, True))

    def test_a_kept_row_the_baseline_saw_is_wrong_once_a_change_moves_it(self):
        t = _truth(2, "line_item", 1)
        self.assertEqual(replay_eval.row_verdict(t, ("note", None), False, False), (False, False, False, False))

    def test_a_new_answer_where_the_reviewer_left_the_stored_one_is_unseen(self):
        t = _truth(2, "note", 1, stored_label="note", stored_parent=1)
        self.assertEqual(replay_eval.row_verdict(t, ("preamble", 1)), (True, False, True, True))

    def test_a_corrected_row_counts_against_a_replay_that_keeps_the_old_answer(self):
        t = _truth(3, "line_item", 1, stored_parent=None)
        self.assertEqual(replay_eval.row_verdict(t, ("line_item", None)), (False, False, True, False))

    def test_a_copied_revision_row_is_never_unseen(self):
        t = _truth(2, "note", 1, copied=True)
        self.assertEqual(replay_eval.row_verdict(t, ("preamble", 1)), (False, False, False, True))

    def test_frozen_flags_win_over_the_unseen_test(self):
        t = _truth(2, "note", 1)
        self.assertEqual(replay_eval.row_verdict(t, ("note", 1), True, False), (True, False, True, True))
        self.assertEqual(replay_eval.row_verdict(t, ("preamble", 9), False, False), (False, False, False, False))

    def test_a_missing_row_is_wrong_both_ways(self):
        self.assertEqual(replay_eval.row_verdict(_truth(2), None), (False, False, False, False))


class TestScore(unittest.TestCase):
    """The harness proof from the hillclimb discipline: today's parser scores its stored mistakes only, a
    deliberately broken rule moves the metric up, a fix moves it down."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data = Path(self.tmp.name)
        boqs = {"BOQ-1": {"project": "PROJ-1", "boq_name": "A", "version": 1, "tax_treatment": "Pre-tax",
                          "split": "stale", "sheets": {"S": {"config": {}, "rows": SHEET_ROWS}}}}
        (self.data / "dataset.json").write_text(json.dumps(boqs))
        self.side = replay_eval.split_of("BOQ-1", "PROJ-1")

    def tearDown(self):
        self.tmp.cleanup()

    def _score(self, replay, freeze=False):
        with contextlib.redirect_stdout(io.StringIO()):
            return replay_eval.score(self.data, None, 1, None, freeze, replay=replay)

    def test_today_scores_only_the_corrected_parent(self):
        s = self._score(replay_today, freeze=True)[self.side]
        self.assertEqual((s["rows"], s["label wrong"], s["parent wrong"], s["mistakes"]), (3, 0, 1, 1))

    def test_the_split_comes_from_the_project_not_the_stored_field(self):
        self.assertIn("rows", self._score(replay_today, freeze=True)[self.side])

    def test_a_broken_rule_raises_the_metric_and_a_fix_lowers_it(self):
        self._score(replay_today, freeze=True)
        self.assertEqual(self._score(replay_broken)[self.side]["mistakes"], 3)
        self.assertEqual(self._score(replay_fixed)[self.side]["mistakes"], 0)

    def test_score_refuses_to_run_without_a_frozen_baseline(self):
        with self.assertRaises(SystemExit):
            self._score(replay_today)

    def test_a_sheet_whose_replay_reads_other_rows_is_skipped_and_stays_skipped(self):
        s = self._score(replay_extra_row, freeze=True)
        self.assertEqual(s["sheets_skipped_row_set_differs"], {self.side: 1})
        self.assertEqual(self._score(replay_today)["sheets_skipped_row_set_differs"], {self.side: 1})


class TestPairedDiff(unittest.TestCase):
    def test_changes_split_into_corrected_and_left_alone_rows(self):
        from nirmaan_stack.services.boq_parser.replay_analysis import paired_diff

        project = next(f"P{i}" for i in range(100) if replay_eval.split_of("B", f"P{i}") == "train")
        test_project = next(f"P{i}" for i in range(100) if replay_eval.split_of("B", f"P{i}") == "test")
        boqs = {"B": {"project": project, "sheets": {"S": {"rows": SHEET_ROWS}}},
                "T": {"project": test_project, "sheets": {"S": {"rows": SHEET_ROWS}}}}

        def rows(boq, parents):
            return [{"boq": boq, "sheet": "S", "excel_row": str(t["excel_row"]), "parser_label": t["final_label"],
                     "final_label": t["final_label"], "parser_parent": str(parents.get(t["excel_row"], "")),
                     "final_parent": "" if t["final_parent"] is None else str(t["final_parent"])}
                    for t in SHEET_ROWS]

        before = rows("B", {2: 1}) + rows("T", {2: 1})
        after = rows("B", {3: 1}) + rows("T", {3: 1})  # row 3 fixed, row 2 moved off its kept parent
        self.assertEqual(paired_diff(boqs, before, after), {
            ("parent", "reviewer corrected this row", "now right"): 1,
            ("parent", "reviewer left the stored answer", "moved away from it"): 1,
        })


def _review_row(**kw):
    base = {"ai_suggestion_status": "", "human_classification": "", "ai_suggested_classification": "",
            "classification": "line_item", "human_parent": "", "ai_suggested_parent": "", "human_is_root": "0",
            "ai_suggested_is_root": "0", "parent_index": "3"}
    return {**base, **kw}


class TestFinalAnswer(unittest.TestCase):
    def test_no_edits_keeps_the_parse(self):
        self.assertEqual(final_answer(_review_row()), ("line_item", 3))

    def test_an_accepted_claude_answer_beats_the_parse(self):
        r = _review_row(ai_suggestion_status="Accepted", ai_suggested_classification="note", ai_suggested_parent="5")
        self.assertEqual(final_answer(r), ("note", 5))

    def test_a_pending_claude_answer_is_ignored(self):
        r = _review_row(ai_suggestion_status="Pending", ai_suggested_classification="note", ai_suggested_parent="5")
        self.assertEqual(final_answer(r), ("line_item", 3))

    def test_the_human_beats_an_accepted_claude_answer(self):
        r = _review_row(ai_suggestion_status="Accepted", ai_suggested_classification="note", ai_suggested_parent="5",
                        human_classification="preamble", human_parent="7")
        self.assertEqual(final_answer(r), ("preamble", 7))

    def test_human_root_beats_every_parent(self):
        r = _review_row(human_is_root="1", human_parent="7")
        self.assertEqual(final_answer(r)[1], ROOT)

    def test_a_negative_parent_index_is_the_root(self):
        self.assertEqual(final_answer(_review_row(parent_index="-1"))[1], ROOT)


if __name__ == "__main__":
    unittest.main()
