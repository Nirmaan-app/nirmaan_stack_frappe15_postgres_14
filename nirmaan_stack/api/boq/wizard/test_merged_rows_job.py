"""The merged-rows job (spec #1773, tickets #1778, #1790): old committed BoQs are marked once, after upgrade.

The upgrade patch only queues the job. The job reads each stored workbook's merge ranges and each committed
sheet's column map and header row (no parse), marks the merged rows and clears their copied qty, rate and amount.

The shared fixture workbook `synthetic_merged_items.xlsx` (layout in
services/boq_parser/tests/fixtures/merged_items.py) is parsed with the merged-row rule switched
off, as every BoQ committed before #1774 was, and committed: its merged rows are unmarked and
carry the qty, rate and amount copied down from their merge's top. A value is then stored in
every layer a person writes, through that layer's own write. The job runs on this BoQ only
(`run(boqs=[...])`); expected values are read off the workbook's layout.
"""
import contextlib
import io
import json
import tempfile
from pathlib import Path
from unittest.mock import patch

import frappe
import openpyxl
from frappe.tests.utils import FrappeTestCase
from frappe.utils.redis_wrapper import RedisWrapper

from nirmaan_stack.api.boq.wizard import bcs, commit_pipeline, merged_rows_job, pricing
from nirmaan_stack.api.boq.wizard.parse_run import _fetch_boq_file_to_tempfile
from nirmaan_stack.api.boq.wizard.test_merged_rows import _ParsedFixture
from nirmaan_stack.api.boq.wizard.test_template_merged_rows import run_purge_scopes, template_purge_scopes
from nirmaan_stack.patches.v3_0 import mark_merged_rows_on_committed_sheets as the_patch
from nirmaan_stack.services import background_ops
from nirmaan_stack.services.boq_category import persist
from nirmaan_stack.services.boq_parser import reader
from nirmaan_stack.services.boq_parser.tests.fixtures import merged_items as fx

_MERGED = fx.MERGED_ROWS
_SHEET = fx.SHEET_NAME

# Every record a person enters on a committed sheet; the job must leave each exactly as it was.
_PERSON_LAYERS = (
    "BoQ Cell Pricing", "BoQ Row BCS Rate", "BoQ Row Category", "BoQ Cell Remark",
    "BoQ Cell Color", "BoQ Cell Dismissal", "BoQ Cell Reconciliation Choice",
)


class _Crash(BaseException):
    """What kills a worker mid-BoQ (a job timeout, a lost worker): not an `Exception`, so nothing catches it."""


class _CommittedTheOldWay(_ParsedFixture):
    """The fixture parsed and committed with the merged-row rule off, then a value in every layer."""

    @classmethod
    def setUpClass(cls):
        with patch.object(reader, "MERGED_ROW_BLANK_ENABLED", False):
            super().setUpClass()
        draft = frappe.get_all("BoQ Sheet Draft", filters={"parent": cls.boq_name}, pluck="name")[0]
        frappe.db.set_value("BoQ Sheet Draft", draft, "wizard_status", "Finalized")
        frappe.db.commit()
        with patch.object(commit_pipeline, "_fetch_boq_file_to_tempfile",
                          side_effect=_fetch_boq_file_to_tempfile):
            result = commit_pipeline.commit_boq(cls.boq_name, [_SHEET])
        assert result["failed"] == [], result
        cls.cv = frappe.db.get_value(
            "BoQ Sheet", {"boq": cls.boq_name, "sheet_name": _SHEET, "is_current": 1}, "commit_version"
        )
        cls._store_values()
        frappe.db.commit()

    @classmethod
    def _purge(cls):
        frappe.db.rollback()
        merged_rows_job.forget_finished(cls.boq_name)
        frappe.db.commit()
        super()._purge()

    @classmethod
    def _node_name(cls, excel_row):
        return frappe.db.get_value(
            "BOQ Nodes", {"boq": cls.boq_name, "source_row_number": excel_row, "is_current": 1}, "name"
        )

    @classmethod
    def _store_values(cls):
        """A value in every layer on merged row 8, a colour on merged row 16, a rate on top row 7."""
        b, s, cv = cls.boq_name, _SHEET, cls.cv
        for row, rate in ((8, 95000.0), (7, 98000.0)):
            pricing._write_cell_price_record(cls._node_name(row), b, s, row, "E", cv, rate, None,
                                             "combined", "seeded")
        bcs.set_bcs_enabled(boq_name=b, sheet_name=s, committed_version=cv, enabled=1)
        bcs.save_row_bcs_rates(boq_name=b, sheet_name=s, excel_row=8, committed_version=cv, supply_rate=500)
        persist.write_row_categories(b, s, cv, "HVAC", [{"excel_row": 8, "final_category_id": "AHU"}])
        pricing.save_row_remark(boq_name=b, sheet_name=s, excel_row=8, committed_version=cv, remark="seeded")
        for row in (8, 16):
            pricing.save_cell_color(boq_name=b, sheet_name=s, excel_row=row, col_letter="E",
                                    committed_version=cv, color="yellow")
        pricing.save_cell_dismissal(boq_name=b, sheet_name=s, excel_row=8, committed_version=cv,
                                    flag_kind="needs_rate", dismissed=1)
        pricing.save_cell_reconciliation_choice(boq_name=b, sheet_name=s, excel_row=8, col_letter="F",
                                                committed_version=cv, choice="keep_document")

    @classmethod
    def _nodes(cls):
        return {
            n.source_row_number: n for n in frappe.get_all(
                "BOQ Nodes", filters={"boq": cls.boq_name, "is_current": 1},
                fields=["name", "source_row_number", "merged_into_row", "node_type", "qty", "combined_rate",
                        "total_amount", "modified"],
            )
        }

    @classmethod
    def _person_records(cls):
        return {
            doctype: sorted(
                (r.name, r.is_current, str(r.modified))
                for r in frappe.get_all(doctype, filters={"boq": cls.boq_name},
                                        fields=["name", "is_current", "modified"])
            )
            for doctype in _PERSON_LAYERS
        }

    @classmethod
    def _run(cls):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            summary = merged_rows_job.run(boqs=[cls.boq_name])
        frappe.db.commit()
        return summary, out.getvalue()

    def _assert_unmarked(self):
        nodes = self._nodes()
        self.assertEqual({r: nodes[r].merged_into_row for r in _MERGED}, {r: 0 for r in _MERGED})
        self.assertEqual(nodes[8].combined_rate, 100000, "the copied rate is left as it was")


class TestTheUpgradeOnlyQueuesTheJob(_CommittedTheOldWay):
    def test_migrate_queues_the_job_and_reads_no_workbook(self):
        with patch.object(frappe, "enqueue") as enqueue, \
                patch("openpyxl.load_workbook", side_effect=AssertionError("a workbook was read")):
            the_patch.execute()
            frappe.db.commit()  # migrate commits each patch; the operation is queued on that commit
        enqueue.assert_called_once()
        queued = enqueue.call_args.kwargs
        self.addCleanup(background_ops._end, queued["op_id"], background_ops.FAILED, error="a test's queue")
        self.assertEqual(queued.get("queue"), "long")
        self.assertEqual(queued["work"], f"{merged_rows_job.__name__}.run_queued")
        self._assert_unmarked()

    def test_a_second_queue_while_one_waits_is_refused_and_does_not_raise(self):
        with patch.object(frappe, "enqueue") as enqueue, contextlib.redirect_stdout(io.StringIO()) as out:
            first = merged_rows_job.queue()
            frappe.db.commit()
            self.addCleanup(background_ops._end, first, background_ops.FAILED, error="a test's queue")
            second = merged_rows_job.queue()
            frappe.db.commit()
        self.assertIsNone(second)
        enqueue.assert_called_once()
        self.assertIn("already queued or running", out.getvalue())

    def test_migrate_does_not_fail_when_redis_is_down(self):
        # Frappe's own cache client on a port nothing listens on: Redis down, as during a migrate.
        down = RedisWrapper.from_url("redis://127.0.0.1:1/0")
        started = frappe.utils.now()
        with patch.object(frappe, "cache", down), patch.object(frappe, "enqueue") as enqueue, \
                contextlib.redirect_stdout(io.StringIO()) as out:
            the_patch.execute()
        enqueue.assert_not_called()
        self.assertIn("not queued", out.getvalue())
        self.assertIn(".queue", out.getvalue(), "it says how to queue it later")
        # One printed line scrolls away in a long migrate: an Error Log entry keeps it (#1773 review).
        logs = frappe.get_all("Error Log", filters={"method": merged_rows_job.NOT_QUEUED_TITLE,
                                                    "creation": [">=", started]},
                              fields=["name", "error"], order_by="creation desc", limit=1)
        self.assertTrue(logs, "no Error Log entry says the job was not queued")
        self.addCleanup(lambda: (frappe.db.delete("Error Log", {"name": logs[0].name}), frappe.db.commit()))
        self.assertIn(f"execute {merged_rows_job.__name__}.queue", logs[0].error)
        self.assertIn("not queued (", logs[0].error, "it names why")

    def test_the_job_refuses_to_run_inside_migrate(self):
        # frappe.enqueue runs a job in place when Redis is down during migrate; the job must not.
        before = frappe.flags.in_migrate
        frappe.flags.in_migrate = True  # a frappe._dict: patch.object cannot reach its keys
        try:
            with patch("openpyxl.load_workbook", side_effect=AssertionError("a workbook was read")):
                summary, printed = self._run()
        finally:
            frappe.flags.in_migrate = before
        self.assertEqual(summary["marked"], [])
        self.assertIn("not run inside migrate", printed)
        self._assert_unmarked()


class TestTheJobMarksOldCommittedSheets(_CommittedTheOldWay):
    """The job runs once in setUpClass; each test reads what it left."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # A reviewer typed a qty of 5 over row 10's copied 3 before #1774: a person's value, not a copy.
        frappe.db.set_value("BOQ Nodes", cls._node_name(10), "qty", 5)
        frappe.db.commit()
        cls.person_before = cls._person_records()
        cls.types_before = {r: n.node_type for r, n in cls._nodes().items()}
        with patch("nirmaan_stack.services.boq_parser.orchestrator.parse_boq",
                   side_effect=AssertionError("the job parsed the workbook")):
            cls.summary, cls.printed = cls._run()

    def test_it_marks_exactly_the_merged_rows_with_their_top_row(self):
        nodes = self._nodes()
        self.assertEqual({row: n.merged_into_row for row, n in nodes.items() if n.merged_into_row}, _MERGED)

    def test_it_blanks_the_copied_qty_rate_and_amount_on_merged_rows_only(self):
        nodes = self._nodes()
        for excel_row in _MERGED:
            with self.subTest(row=excel_row):
                n = nodes[excel_row]
                expected_qty = 5 if excel_row == 10 else 0  # row 10's qty was typed (setUpClass)
                self.assertEqual((n.qty, n.combined_rate, n.total_amount), (expected_qty, 0, 0))
        area_qty = frappe.get_all("BOQ Node Qty By Area", filters={"parent": nodes[16].name}, pluck="qty")
        self.assertFalse(any(area_qty), "row 16's per-area qty copied from row 15")
        # The tops and the unmerged rows keep the figures the workbook gives them (merged_items.py).
        self.assertEqual((nodes[7].qty, nodes[7].combined_rate, nodes[7].total_amount), (1, 100000, 100000))
        self.assertEqual((nodes[9].qty, nodes[9].combined_rate, nodes[9].total_amount), (3, 25000, 75000))
        self.assertEqual((nodes[13].qty, nodes[13].combined_rate, nodes[13].total_amount), (4, 1200, 4800))

    def test_no_row_type_changes(self):
        self.assertEqual({r: n.node_type for r, n in self._nodes().items()}, self.types_before)

    def test_no_record_a_person_entered_is_changed_or_removed(self):
        self.assertEqual(self._person_records(), self.person_before)

    def test_a_second_run_changes_nothing_and_does_not_read_the_finished_boq(self):
        nodes_before = self._nodes()
        with patch("openpyxl.load_workbook", side_effect=AssertionError("a finished BoQ was read again")):
            summary, _ = self._run()
        self.assertEqual(self._nodes(), nodes_before)
        self.assertEqual(self._person_records(), self.person_before)
        self.assertEqual((summary["marked"], summary["skipped"]), ([], []))
        self.assertEqual(summary["already_finished"], [self.boq_name])

    def test_it_reports_what_it_marked(self):
        self.assertEqual(self.summary["marked"], [(self.boq_name, _SHEET, len(_MERGED))])
        self.assertIn(self.boq_name, self.printed)

    def test_a_value_typed_over_a_copy_is_kept_and_logged(self):
        self.assertEqual(self._nodes()[10].qty, 5)
        self.assertEqual([(b, s, r) for b, s, r, _ in self.summary["kept"]], [(self.boq_name, _SHEET, 10)])
        self.assertIn("kept qty", self.printed)


class TestTheJobResumesAfterACrash(_CommittedTheOldWay):
    def test_a_boq_the_crash_stopped_is_done_on_the_next_run(self):
        with patch("openpyxl.load_workbook", side_effect=_Crash()), self.assertRaises(_Crash):
            self._run()
        frappe.db.rollback()
        self._assert_unmarked()
        summary, _ = self._run()
        self.assertEqual(summary["marked"], [(self.boq_name, _SHEET, len(_MERGED))])
        self.assertEqual({r: self._nodes()[r].merged_into_row for r in _MERGED}, _MERGED)


class TestTheJobRetriesASheetAWriteFailedOn(_CommittedTheOldWay):
    """A failure on one sheet (a lock timeout, a lost connection) must not record its BoQ as finished."""

    def test_a_sheet_a_write_failed_on_is_skipped_logged_and_done_on_the_next_run(self):
        with patch.object(frappe.db, "set_value", side_effect=frappe.QueryTimeoutError("lock timeout")):
            summary, printed = self._run()
        self.assertEqual([(b, s) for b, s, _ in summary["skipped"]], [(self.boq_name, _SHEET)])
        self.assertIn("lock timeout", printed)
        self._assert_unmarked()
        summary, _ = self._run()
        self.assertEqual(summary["marked"], [(self.boq_name, _SHEET, len(_MERGED))])


class TestTheJobSkipsWhatItCannotRead(_CommittedTheOldWay):
    """Each test changes the BoQ so it cannot be read, runs the job, and puts the BoQ back."""

    def _with_boq_fields(self, values):
        before = frappe.db.get_value("BOQs", self.boq_name, list(values), as_dict=True)
        frappe.db.set_value("BOQs", self.boq_name, values, update_modified=False)
        frappe.db.commit()
        self.addCleanup(self._restore, before)

    def _restore(self, before):
        frappe.db.rollback()
        frappe.db.set_value("BOQs", self.boq_name, dict(before), update_modified=False)
        merged_rows_job.forget_finished(self.boq_name)
        frappe.db.commit()

    def test_an_unreadable_workbook_is_skipped_and_logged_and_does_not_fail(self):
        self._with_boq_fields({"source_file_url": "/no/such/workbook.xlsx"})
        summary, printed = self._run()
        self.assertEqual([(b, s) for b, s, _ in summary["skipped"]], [(self.boq_name, _SHEET)])
        self.assertIn(self.boq_name, printed)
        self.assertIn(_SHEET, printed)
        self._assert_unmarked()

    def test_a_workbook_that_cannot_be_opened_is_skipped_and_logged(self):
        with patch("openpyxl.load_workbook", side_effect=ValueError("not a zip file")):
            summary, printed = self._run()
        self.assertEqual([(b, s) for b, s, _ in summary["skipped"]], [(self.boq_name, _SHEET)])
        self.assertIn("could not be read", printed)
        self._assert_unmarked()

    def test_a_sheet_already_marked_by_its_parse_is_left_alone(self):
        # A commit since #1774 marks its merged rows itself; the job gives such a sheet no new mark.
        node = self._node_name(8)
        frappe.db.set_value("BOQ Nodes", node, "merged_into_row", 7, update_modified=False)
        frappe.db.commit()
        self.addCleanup(self._unmark, node)
        summary, _ = self._run()
        self.assertEqual((summary["marked"], summary["skipped"]), ([], []))
        nodes = self._nodes()
        self.assertEqual((nodes[10].merged_into_row, nodes[10].combined_rate), (0, 25000))

    def _unmark(self, node):
        frappe.db.rollback()
        frappe.db.set_value("BOQ Nodes", node, "merged_into_row", 0, update_modified=False)
        merged_rows_job.forget_finished(self.boq_name)
        frappe.db.commit()

    def test_a_template_origin_boq_is_skipped_and_logged(self):
        self._with_boq_fields({"origin": "template"})
        summary, printed = self._run()
        self.assertEqual([(b, s) for b, s, _ in summary["skipped"]], [(self.boq_name, _SHEET)])
        self.assertIn("template", printed)
        self._assert_unmarked()


class TestTheJobMarksTheReviewRowsToo(_CommittedTheOldWay):
    """A re-commit and "Set as master template" read the review rows, not the nodes (#1773 review, finding 1)."""

    @classmethod
    def setUpClass(cls):
        cls.template = None  # read by _purge, which runs even when setUpClass fails
        super().setUpClass()
        cls._run()

    @classmethod
    def _purge(cls):
        failures = run_purge_scopes(template_purge_scopes(cls.template))
        super()._purge()
        if failures:
            raise AssertionError(f"clean-up of the job test's template left records: {failures}")

    def test_the_review_rows_name_each_merged_rows_top_and_carry_no_copies(self):
        rows = {r.source_row_number: r for r in frappe.get_all(
            "BoQ Review Row", filters={"boq": self.boq_name, "sheet_name": _SHEET}, fields=["*"])}
        self.assertEqual({n: r.merged_into_row for n, r in rows.items() if r.merged_into_row}, _MERGED)
        for excel_row in _MERGED:
            r = rows[excel_row]
            with self.subTest(row=excel_row):
                self.assertFalse(r.qty_total)
                self.assertFalse(r.rate_combined)
                self.assertFalse(r.amount_total)
                self.assertFalse(any((frappe.parse_json(r.qty_by_area or "{}") or {}).values()))
        self.assertEqual((rows[7].qty_total, rows[7].rate_combined, rows[7].amount_total), (1, 100000, 100000))

    def test_a_recommit_keeps_the_marks_and_the_blanked_copies(self):
        with patch.object(commit_pipeline, "_fetch_boq_file_to_tempfile",
                          side_effect=_fetch_boq_file_to_tempfile):
            result = commit_pipeline.commit_boq(self.boq_name, [_SHEET], confirm_orphan=1)
        self.assertEqual(result["failed"], [])
        nodes = self._nodes()
        self.assertEqual({r: n.merged_into_row for r, n in nodes.items() if n.merged_into_row}, _MERGED)
        for excel_row in _MERGED:
            n = nodes[excel_row]
            with self.subTest(row=excel_row):
                self.assertEqual((n.qty, n.combined_rate, n.total_amount), (0, 0, 0))
        area_qty = frappe.get_all("BOQ Node Qty By Area", filters={"parent": nodes[16].name}, pluck="qty")
        self.assertFalse(any(area_qty), "row 16's per-area qty copied from row 15")

    def test_the_review_rows_it_matches_by_excel_row_cannot_be_inserted_or_removed(self):
        # #1773 review Q6: the job finds a review row by its source_row_number. Only a template-origin BoQ inserts or
        # removes review rows (renumbering them), and the job skips those; a workbook BoQ refuses both.
        from nirmaan_stack.api.boq.wizard import template_rows

        def numbers():
            return frappe.get_all("BoQ Review Row", filters={"boq": self.boq_name, "sheet_name": _SHEET},
                                  fields=["row_index", "source_row_number"], order_by="row_index asc")

        before = numbers()
        with self.assertRaisesRegex(frappe.ValidationError, "only available for template-origin"):
            template_rows.create_review_row(boq_name=self.boq_name, sheet_name=_SHEET, anchor_row_index=3,
                                            position="above", classification="line_item", parent_index=-1,
                                            description="Sample inserted row")
        with self.assertRaisesRegex(frappe.ValidationError, "only available for template-origin"):
            template_rows.delete_review_row(boq_name=self.boq_name, sheet_name=_SHEET, row_index=3)
        frappe.db.rollback()
        self.assertEqual(numbers(), before)

    def test_a_template_made_from_the_job_marked_boq_keeps_the_marks(self):
        from nirmaan_stack.api.boq.wizard import template_materialize

        frappe.db.set_value("BOQs", self.boq_name, "is_template_source", 1)
        frappe.db.commit()
        with patch.object(template_materialize, "_existing_master", return_value=None):
            type(self).template = template_materialize.set_as_master_template(seed_boq=self.boq_name)["template"]
        rows = frappe.get_all("BoQ Template Row", filters={"template": self.template, "sheet_name": _SHEET},
                              fields=["source_row_number", "merged_into_row"])
        self.assertEqual({r.source_row_number: r.merged_into_row for r in rows if r.merged_into_row}, _MERGED)


class TestTheJobFreesARowThatHoldsItsOwnQtyOrRate(_CommittedTheOldWay):
    """Owner decision Q1 (corrected 2026-11-28): a row under a merge over no rate or amount column that holds a qty
    or rate of its own in a cell no merge covers is no merged row. The stored workbook here is the fixture with Unit
    and the per-area qty also merged down C12:C13 and G12:G13 (the shape of a real 'Task Light' sheet): items 4 and
    5 each keep their own qty, rate and amount. As a commit before #1774 did, row 13 holds row 12's per-area qty
    (10), copied from under the merge.

    First run: row 13 is not marked, and its copied per-area qty is zeroed and logged. Then row 13 is given the mark
    the earlier rule gave it (top 12), on its node and its review row, as a parse since #1774 or an earlier run did;
    the second run clears both marks, logs them, and leaves every figure and every other mark as it was."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._workbook_dir = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls._workbook_dir.cleanup)
        wb = openpyxl.load_workbook(fx.FIXTURE_PATH)
        wb[_SHEET].merge_cells("C12:C13")
        wb[_SHEET].merge_cells("G12:G13")
        path = Path(cls._workbook_dir.name) / "unit_and_area_qty_merged.xlsx"
        wb.save(path)
        wb.close()
        frappe.db.set_value("BOQs", cls.boq_name, "source_file_url", str(path), update_modified=False)
        frappe.db.set_value("BOQ Node Qty By Area", cls._area_child(13), "qty", 10, update_modified=False)
        frappe.db.set_value("BoQ Review Row", cls._review_row(13), "qty_by_area", json.dumps({fx.AREA: 10}),
                            update_modified=False)
        frappe.db.commit()
        cls.first, _ = cls._run()
        frappe.db.set_value("BOQ Nodes", cls._node_name(13), "merged_into_row", 12, update_modified=False)
        frappe.db.set_value("BoQ Review Row", cls._review_row(13), "merged_into_row", 12, update_modified=False)
        merged_rows_job.forget_finished(cls.boq_name)
        frappe.db.commit()
        cls.nodes_before = cls._nodes()
        cls.summary, cls.printed = cls._run()

    @classmethod
    def _review_row(cls, excel_row):
        return frappe.db.get_value(
            "BoQ Review Row", {"boq": cls.boq_name, "sheet_name": _SHEET, "source_row_number": excel_row}, "name")

    @classmethod
    def _area_child(cls, excel_row):
        return frappe.db.get_value("BOQ Node Qty By Area", {"parent": cls._node_name(excel_row),
                                                            "area_name": fx.AREA}, "name")

    def test_the_first_run_marks_the_merged_rows_only_and_zeroes_the_freed_rows_copied_area_qty(self):
        self.assertEqual(self.first["marked"], [(self.boq_name, _SHEET, len(_MERGED))])
        self.assertEqual([(b, s, r) for b, s, r, _ in self.first["freed"]], [(self.boq_name, _SHEET, 13)])
        self.assertEqual(frappe.db.get_value("BOQ Node Qty By Area", self._area_child(13), "qty"), 0)
        self.assertEqual(frappe.db.get_value("BOQ Node Qty By Area", self._area_child(12), "qty"), 10)
        review = frappe.db.get_value("BoQ Review Row", self._review_row(13), "qty_by_area")
        self.assertEqual(frappe.parse_json(review), {fx.AREA: 0})

    def test_the_mark_is_cleared_on_the_node_and_the_review_row(self):
        nodes = self._nodes()
        self.assertEqual({r: n.merged_into_row for r, n in nodes.items() if n.merged_into_row}, _MERGED)
        self.assertEqual(frappe.db.get_value("BoQ Review Row", self._review_row(13), "merged_into_row"), 0)
        review = frappe.get_all("BoQ Review Row", filters={"boq": self.boq_name, "sheet_name": _SHEET,
                                                           "merged_into_row": [">", 0]},
                                fields=["source_row_number", "merged_into_row"])
        self.assertEqual({r.source_row_number: r.merged_into_row for r in review}, _MERGED)

    def test_every_figure_stays(self):
        figures = ("qty", "combined_rate", "total_amount")
        self.assertEqual({r: tuple(n[f] for f in figures) for r, n in self._nodes().items()},
                         {r: tuple(n[f] for f in figures) for r, n in self.nodes_before.items()})
        self.assertEqual(tuple(self._nodes()[13][f] for f in figures), (4, 1200, 4800))

    def test_each_cleared_mark_is_logged(self):
        self.assertEqual(sorted((b, s, r) for b, s, r, _ in self.summary["unmarked"]),
                         [(self.boq_name, _SHEET, 13), (self.boq_name, _SHEET, 13)])
        self.assertIn("unmarked", self.printed)
        self.assertEqual((self.summary["marked"], self.summary["freed"]), ([], []))


class TestTheReviewRowPerAreaShapes(FrappeTestCase):
    """The review row's per-area JSON, read and zeroed the way the commit explodes it into node children: a nested
    rate or amount keeps its other kinds, a flat one is a combined rate or a total (#1773 review)."""

    ROW = {
        "qty_total": 2, "rate_supply": 0, "rate_install": 0, "rate_combined": 0,
        "amount_supply": 0, "amount_install": 0, "amount_total": 0,
        "qty_by_area": json.dumps({"A": 2, "B": 1}),
        "rate_by_area": json.dumps({"A": {"supply_rate": 10, "install_rate": 3}, "B": 7}),
        "amount_by_area": json.dumps({"A": {"supply": 20, "install": 6, "total": 26}, "B": 7}),
    }

    def test_each_shape_is_read_as_the_commit_reads_it(self):
        figures = merged_rows_job._review_figures(self.ROW)
        self.assertEqual(
            {k: v for k, v in figures.items() if k[0] is not None},
            {("A", "qty"): 2, ("B", "qty"): 1, ("A", "supply_rate"): 10, ("A", "install_rate"): 3,
             ("B", "combined_rate"): 7, ("A", "supply_amount"): 20, ("A", "install_amount"): 6,
             ("A", "total_amount"): 26, ("B", "total_amount"): 7},
        )

    def test_zeroing_keeps_every_figure_not_named(self):
        updates = merged_rows_job._zeroed_review_copies(
            self.ROW, [(None, "qty"), ("A", "supply_rate"), ("B", "combined_rate"), ("A", "total_amount"),
                       ("B", "total_amount"), ("B", "qty")])
        self.assertEqual(updates["qty_total"], 0)
        self.assertEqual(json.loads(updates["qty_by_area"]), {"A": 2, "B": 0})
        self.assertEqual(json.loads(updates["rate_by_area"]), {"A": {"supply_rate": 0, "install_rate": 3}, "B": 0})
        self.assertEqual(json.loads(updates["amount_by_area"]),
                         {"A": {"supply": 20, "install": 6, "total": 0}, "B": 0})
