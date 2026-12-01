"""Merged rows (spec #1773, ticket #1774): Seam 1, the BoQ wizard's API end to end.

Every test parses the shared fixture workbook `synthetic_merged_items.xlsx` (layout in
services/boq_parser/tests/fixtures/merged_items.py) through the parse worker, and the commit
tests commit it. Expected values are read off the workbook's layout, never from a run of the code.
"""
import json
import unittest
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from nirmaan_stack.api.boq.wizard import commit_pipeline
from nirmaan_stack.api.boq.wizard.parse_run import _fetch_boq_file_to_tempfile, _run_parse_worker
from nirmaan_stack.api.boq.wizard.review_screen import get_review_rows
from nirmaan_stack.services.boq_category.persist import (
    merged_into_row_by_node,
    node_merged_into_row,
)
from nirmaan_stack.services.boq_fixture_teardown import fixture_boq_name, purge_boq
from nirmaan_stack.services.boq_parser.tests.fixtures import merged_items as fx

_MERGED = fx.MERGED_ROWS


class _ParsedFixture(FrappeTestCase):
    """A BoQ whose one sheet is the fixture's, parsed once per class."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        fx.build()
        proj = frappe.new_doc("Projects")
        proj.project_name = f"TEST_MERGED_ROWS_{frappe.generate_hash(length=6)}"
        proj.project_start_date = frappe.utils.now()[:19]
        proj.project_end_date = frappe.utils.add_to_date(frappe.utils.now()[:19], years=1)[:19]
        proj.project_scopes = {"scopes": []}
        proj.insert(ignore_permissions=True)
        cls.project = proj.name
        cls.boq_name = None
        # Registered right after the first insert: tearDownClass does not run when setUpClass fails, class
        # cleanups do (after tearDownClass when it does run).
        cls.addClassCleanup(cls._purge)
        boq = frappe.new_doc("BOQs")
        boq.project = cls.project
        boq.boq_name = f"Merged Rows {frappe.generate_hash(length=6)}"
        boq.tax_treatment = "Pre-tax"
        boq.source_file_url = str(fx.FIXTURE_PATH)
        boq.append("sheet_drafts", {
            "sheet_name": fx.SHEET_NAME, "sheet_order": 1,
            "wizard_status": "Config Done", "sheet_config": json.dumps(fx.SHEET_CONFIG),
        })
        boq.insert(set_name=fixture_boq_name("MERGED_ROWS"), ignore_permissions=True)
        cls.boq_name = boq.name
        frappe.db.commit()
        _run_parse_worker(cls.boq_name)

    @classmethod
    def _purge(cls):
        """The one purge of every merged-rows fixture. CODING_STANDARDS § Writing tests: roll back first,
        then each scope on its own, committed, with any failure reported rather than swallowed."""
        frappe.db.rollback()
        failures = []
        scopes = (
            ("review rows", lambda: cls.boq_name and frappe.db.delete("BoQ Review Row", {"boq": cls.boq_name})),
            ("boq", lambda: cls.boq_name and purge_boq(cls.boq_name)),
            ("project", lambda: frappe.delete_doc("Projects", cls.project, force=True,
                                                  ignore_permissions=True)),
        )
        for label, purge in scopes:
            try:
                purge()
                frappe.db.commit()
            except Exception as exc:  # noqa: BLE001 -- reported below, never swallowed
                frappe.db.rollback()
                failures.append(f"{label}: {exc!r}")
        if failures:
            raise AssertionError(f"clean-up of {cls.boq_name} left records: {failures}")

    @classmethod
    def _review_rows(cls):
        rows = frappe.get_all(
            "BoQ Review Row",
            filters={"boq": cls.boq_name, "sheet_name": fx.SHEET_NAME},
            fields=["*"],
        )
        return {r.source_row_number: r for r in rows}

    @staticmethod
    def _marks(rows_by_excel_row):
        return {n: r.merged_into_row for n, r in rows_by_excel_row.items() if r.merged_into_row}


class TestMergedRowsAtParse(_ParsedFixture):

    def test_exactly_the_rows_below_each_merge_top_name_their_top_row(self):
        self.assertEqual(self._marks(self._review_rows()), _MERGED)

    def test_merged_rows_carry_no_qty_rate_or_amount(self):
        rows = self._review_rows()
        for excel_row in _MERGED:
            r = rows[excel_row]
            with self.subTest(row=excel_row):
                self.assertFalse(r.qty_total, "qty copied down from the merge's top")
                self.assertFalse(r.rate_combined, "rate copied down from the merge's top")
                self.assertFalse(r.amount_total, "amount copied down from the merge's top")
                self.assertFalse(frappe.parse_json(r.qty_by_area or "{}"),
                                 "per-area qty copied down from the merge's top")

    def test_merged_rows_keep_their_own_description(self):
        rows = self._review_rows()
        self.assertEqual(rows[8].description, "complete with vibration isolators and canvas connection")
        self.assertEqual(rows[10].description, "with three-way valve")
        self.assertEqual(rows[11].description, "and condensate drain tray")
        self.assertEqual(rows[16].description, "motorised, with actuator")

    def test_top_rows_keep_unit_qty_rate_and_amount(self):
        rows = self._review_rows()
        # (unit, qty, rate, amount, Block A qty) as written in each top row of the workbook.
        expected = {
            7: ("nos", 1, 100000, 100000, 1),
            9: ("nos", 3, 25000, 75000, 3),
            15: ("nos", 6, 900, 5400, 6),
        }
        for excel_row, (unit, qty, rate, amount, area_qty) in expected.items():
            r = rows[excel_row]
            with self.subTest(row=excel_row):
                self.assertEqual(r.unit, unit)
                self.assertEqual(r.qty_total, qty)
                self.assertEqual(r.rate_combined, rate)
                self.assertEqual(r.amount_total, amount)
                self.assertEqual(frappe.parse_json(r.qty_by_area), {fx.AREA: area_qty})

    def test_description_rate_amount_and_title_merges_mark_nothing_and_keep_values(self):
        rows = self._review_rows()
        # Description-only merge B12:B13: both items keep their own figures.
        self.assertEqual((rows[12].unit, rows[12].qty_total, rows[12].rate_combined,
                          rows[12].amount_total), ("nos", 10, 1500, 15000))
        self.assertEqual((rows[13].unit, rows[13].qty_total, rows[13].rate_combined,
                          rows[13].amount_total), ("nos", 4, 1200, 4800))
        # Rate-and-Amount merge E14:F14 (one row): the amount reads the merged value, as today.
        self.assertEqual((rows[14].rate_combined, rows[14].amount_total), (2000, 2000))
        # Title rows 1-3 sit above the header and produce no review rows at all.
        self.assertFalse({1, 2, 3} & set(rows))
        for excel_row in (12, 13, 14):
            self.assertFalse(rows[excel_row].merged_into_row)

    def test_the_review_screen_rows_name_each_merged_rows_top(self):
        payload = get_review_rows(self.boq_name, fx.SHEET_NAME)
        marks = {r["source_row_number"]: r["merged_into_row"]
                 for r in payload["rows"] if r.get("merged_into_row")}
        self.assertEqual(marks, _MERGED)

    def test_a_reparse_produces_the_same_marks(self):
        _run_parse_worker(self.boq_name)
        self.assertEqual(self._marks(self._review_rows()), _MERGED)


class _CommittedFixture(_ParsedFixture):
    """The parsed fixture BoQ, committed once per class (the pricing editor's committed tier)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        draft = frappe.get_all("BoQ Sheet Draft", filters={"parent": cls.boq_name}, pluck="name")[0]
        frappe.db.set_value("BoQ Sheet Draft", draft, "wizard_status", "Finalized")
        frappe.db.commit()
        # The workbook is handed in directly: the commit's fetch reads S3 only, so it is swapped
        # for the parse's, which copies a local path to a tempfile the commit may delete.
        with patch.object(commit_pipeline, "_fetch_boq_file_to_tempfile",
                          side_effect=_fetch_boq_file_to_tempfile):
            cls.commit_result = commit_pipeline.commit_boq(cls.boq_name, [fx.SHEET_NAME])
        if cls.commit_result["failed"]:
            raise AssertionError(f"the fixture did not commit: {cls.commit_result['failed']}")
        cls.cv = frappe.db.get_value(
            "BoQ Sheet", {"boq": cls.boq_name, "sheet_name": fx.SHEET_NAME, "is_current": 1}, "commit_version")
        cls.node_by_row = {
            n.source_row_number: n.name
            for n in frappe.get_all("BOQ Nodes", filters={"boq": cls.boq_name, "is_current": 1},
                                    fields=["name", "source_row_number"])
        }


class TestMergedRowsAtCommit(_CommittedFixture):

    def _nodes(self):
        nodes = frappe.get_all(
            "BOQ Nodes",
            filters={"boq": self.boq_name, "is_current": 1},
            fields=["name", "source_row_number", "merged_into_row"],
        )
        return {n.source_row_number: n for n in nodes}

    def test_commit_copies_the_mark_to_the_committed_node(self):
        self.assertEqual(self.commit_result["failed"], [])
        self.assertEqual(self._marks(self._nodes()), _MERGED)

    def test_the_merged_row_rule_reads_the_committed_nodes(self):
        nodes = self._nodes()
        expected = {n.name: _MERGED.get(row) for row, n in nodes.items()}
        self.assertEqual({name: node_merged_into_row(name) for name in expected}, expected)
        self.assertEqual(
            merged_into_row_by_node(list(expected)),
            {name: top for name, top in expected.items() if top},
        )


class TestTheFixtureLeavesNothingWhenItsSetUpFails(FrappeTestCase):
    """tearDownClass does not run when setUpClass fails, so the fixture's records must still go (#1773 review)."""

    def test_a_subclass_whose_set_up_fails_after_the_parse_leaves_no_records(self):
        class _Broken(_CommittedFixture):
            @classmethod
            def setUpClass(cls):
                super().setUpClass()
                type(self).made = (cls.project, cls.boq_name)
                raise RuntimeError("a later step of the fixture failed")

            def test_nothing(self):
                pass

        result = unittest.TestResult()
        unittest.defaultTestLoader.loadTestsFromTestCase(_Broken).run(result)
        self.assertEqual(len(result.errors), 1, "the failed setUpClass is reported")
        project, boq = self.made
        self.assertFalse(frappe.db.exists("Projects", project))
        self.assertFalse(frappe.db.exists("BOQs", boq))
        self.assertFalse(frappe.db.exists("BoQ Review Row", {"boq": boq}))
        self.assertFalse(frappe.db.exists("BOQ Nodes", {"boq": boq}))
