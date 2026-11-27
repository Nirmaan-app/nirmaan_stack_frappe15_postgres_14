"""Merged rows (spec #1773, tickets #1776 and #1789): both priced workbook downloads on a sheet
with merged items. They keep every merge of the client's file.

Every test parses and commits the shared fixture workbook `synthetic_merged_items.xlsx` (layout in
services/boq_parser/tests/fixtures/merged_items.py), stores rates on it, and downloads it through
the export worker. Expected values are read off the workbook's layout, never from a run of the code.
"""
import base64
import json
import os
import shutil
import tempfile
from unittest.mock import patch

import frappe
import openpyxl
from frappe.tests.utils import FrappeTestCase

from nirmaan_stack.api.boq.wizard import (
    commit_pipeline,
    export_bcs_writeback,
    export_merges,
    export_writeback,
)
from nirmaan_stack.api.boq.wizard.export_bcs_writeback import _generate_internal_workbook
from nirmaan_stack.api.boq.wizard.export_writeback import _generate_priced_workbook
from nirmaan_stack.api.boq.wizard.parse_run import _fetch_boq_file_to_tempfile, _run_parse_worker
from nirmaan_stack.services.boq_fixture_teardown import fixture_boq_name, purge_boq
from nirmaan_stack.services.boq_parser.tests.fixtures import merged_items as fx

# The fixture's merges, read off merged_items.build(): a priced download keeps every one (#1789).
_ALL_MERGES = ({"A1:G1", "A2:G2", "A3:G3", "B12:B13", "E14:F14", "G15:G16"}
               | {f"{col}7:{col}8" for col in "CDEF"} | {f"{col}9:{col}11" for col in "CDEF"})


class _CommittedFixture(FrappeTestCase):
    """A BoQ whose one sheet is the fixture's, parsed and committed once per class."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        fx.build()
        proj = frappe.new_doc("Projects")
        proj.project_name = f"TEST_MERGED_EXPORT_{frappe.generate_hash(length=6)}"
        proj.project_start_date = frappe.utils.now()[:19]
        proj.project_end_date = frappe.utils.add_to_date(frappe.utils.now()[:19], years=1)[:19]
        proj.project_scopes = {"scopes": []}
        proj.insert(ignore_permissions=True)
        cls.project = proj.name
        boq = frappe.new_doc("BOQs")
        boq.project = cls.project
        boq.boq_name = f"Merged Export {frappe.generate_hash(length=6)}"
        boq.tax_treatment = "Pre-tax"
        boq.source_file_url = str(fx.FIXTURE_PATH)
        boq.append("sheet_drafts", {
            "sheet_name": fx.SHEET_NAME, "sheet_order": 1,
            "wizard_status": "Config Done", "sheet_config": json.dumps(fx.SHEET_CONFIG),
        })
        cls.boq_name = None
        try:
            boq.insert(set_name=fixture_boq_name("MERGED_EXPORT"), ignore_permissions=True)
            cls.boq_name = boq.name
            frappe.db.commit()
            cls._parse_and_commit()
        except Exception:
            cls._purge()  # tearDownClass does not run when setUpClass fails
            raise

    @classmethod
    def _parse_and_commit(cls):
        _run_parse_worker(cls.boq_name)
        draft = frappe.get_all("BoQ Sheet Draft", filters={"parent": cls.boq_name}, pluck="name")[0]
        frappe.db.set_value("BoQ Sheet Draft", draft, "wizard_status", "Finalized")
        frappe.db.commit()
        # The commit's fetch reads S3 only, so it is swapped for the parse's local-path copy.
        with patch.object(commit_pipeline, "_fetch_boq_file_to_tempfile",
                          side_effect=_fetch_boq_file_to_tempfile):
            result = commit_pipeline.commit_boq(cls.boq_name, [fx.SHEET_NAME])
        if result["failed"]:
            raise AssertionError(f"the fixture did not commit: {result['failed']}")
        cls.cv = frappe.db.get_value(
            "BoQ Sheet", {"boq": cls.boq_name, "sheet_name": fx.SHEET_NAME, "is_current": 1},
            "commit_version")
        cls.node_by_row = {
            n.source_row_number: n.name
            for n in frappe.get_all("BOQ Nodes", filters={"boq": cls.boq_name, "is_current": 1},
                                    fields=["name", "source_row_number"])
        }

    @classmethod
    def tearDownClass(cls):
        cls._purge()
        super().tearDownClass()

    @classmethod
    def _purge(cls):
        # CODING_STANDARDS § Writing tests: roll back first, then each scope on its own, committed,
        # with any failure reported rather than swallowed. purge_boq takes every row naming the BoQ.
        frappe.db.rollback()
        failures = []
        scopes = (
            ("boq", lambda: purge_boq(cls.boq_name)),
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

    def setUp(self):
        frappe.db.delete("BoQ Cell Pricing", {"boq": self.boq_name})
        frappe.db.commit()

    _OWN_NODE = object()

    def _add_rate(self, excel_row, rate, col_letter="E", node=_OWN_NODE):
        doc = frappe.new_doc("BoQ Cell Pricing")
        doc.update({
            "boq": self.boq_name, "sheet_name": fx.SHEET_NAME, "excel_row": excel_row,
            "col_letter": col_letter, "committed_version": self.cv,
            "node": self.node_by_row[excel_row] if node is self._OWN_NODE else node,
            "rate": rate, "is_filled": 1,
            "pricing_version": 1, "is_current": 1, "priced_at": frappe.utils.now(),
            "is_finalized": 0,
        })
        doc.insert(ignore_permissions=True)
        frappe.db.commit()

    def _export(self, workbook_path=None, generate=_generate_priced_workbook):
        """Download a priced workbook (default: the client one) from a throwaway copy of
        `workbook_path` (default: the fixture). Returns (response, the downloaded worksheet)."""
        fd, copy = tempfile.mkstemp(suffix=".xlsx")
        os.close(fd)
        shutil.copy(workbook_path or fx.FIXTURE_PATH, copy)
        try:
            res = generate(self.boq_name, [fx.SHEET_NAME], copy)
        finally:
            os.unlink(copy)
        fd, out = tempfile.mkstemp(suffix=".xlsx")
        os.write(fd, base64.b64decode(res["content_base64"]))
        os.close(fd)
        try:
            wb = openpyxl.load_workbook(out, data_only=False)
        finally:
            os.unlink(out)
        return res, wb[fx.SHEET_NAME]

    @staticmethod
    def _edited_copy(edit):
        """A temp copy of the fixture with `edit(ws)` applied to its sheet; the caller unlinks."""
        wb = openpyxl.load_workbook(fx.FIXTURE_PATH)
        edit(wb[fx.SHEET_NAME])
        fd, path = tempfile.mkstemp(suffix=".xlsx")
        os.close(fd)
        wb.save(path)
        return path


class TestPricedWorkbookOnMergedItems(_CommittedFixture):

    def test_a_rate_stored_on_a_merged_row_is_not_written_and_is_counted(self):
        self._add_rate(7, 111.0)
        self._add_rate(8, 222.0)
        res, ws = self._export()
        self.assertEqual(ws["E7"].value, 111.0, "the top row's rate is written")
        self.assertIsNone(ws["E8"].value, "a merged row's stored rate is never written")
        self.assertEqual(res["merged_row_values_skipped"], {fx.SHEET_NAME: 1})

    def test_a_rate_on_a_merged_row_with_no_node_is_not_written_either(self):
        # A carried rate may be stored without its node; its row still decides.
        self._add_rate(10, 444.0, node=None)
        res, ws = self._export()
        self.assertIsNone(ws["E10"].value)
        self.assertEqual(res["merged_row_values_skipped"], {fx.SHEET_NAME: 1})

    def test_rates_land_on_top_rows_and_every_amount_value_stays(self):
        self._add_rate(9, 333.0)
        res, ws = self._export()
        self.assertEqual(ws["E9"].value, 333.0)
        self.assertIsNone(ws["E10"].value)
        self.assertIsNone(ws["E11"].value)
        # The client's amounts as written in the workbook (no merged row carries one).
        self.assertEqual([ws[f"F{r}"].value for r in range(6, 18)],
                         [102000, 100000, None, 75000, None, None, 15000, 4800, None, 5400,
                          None, 2000])
        self.assertEqual(res["merged_row_values_skipped"], {})

    def test_a_sheet_not_being_downloaded_keeps_its_merges(self):
        def add_other_sheet(ws):
            other = ws.parent.create_sheet("Other")
            other["E7"] = 10
            other.merge_cells("E7:E8")

        path = self._edited_copy(add_other_sheet)
        try:
            _, ws = self._export(path)
        finally:
            os.unlink(path)
        self.assertEqual({r.coord for r in ws.parent["Other"].merged_cells.ranges}, {"E7:E8"})


class TestWhichColumnsAreFree(FrappeTestCase):
    """The one rule both downloads place their added columns by (#1786), on merges alone."""

    def test_a_merge_takes_a_column_only_when_it_reaches_the_header_row_or_below(self):
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.merge_cells("H1:J1")  # a title, wholly above header row 4
        ws.merge_cells("K3:K5")  # starts above the header row, runs into the data
        ws.merge_cells("L4:M4")  # on the header row itself
        ws.merge_cells("N9:O9")  # in the data, across: its top-left cell is in N
        free = {letter: export_merges.column_is_free(ws, idx, fx.HEADER_ROW)
                for idx, letter in enumerate("HIJKLMNOP", start=8)}
        self.assertEqual(free, {"H": True, "I": True, "J": True, "K": False, "L": False,
                                "M": False, "N": False, "O": False, "P": True})


class _CommittedFixtureWithCosts(_CommittedFixture):
    """The committed fixture with cost tracking switched on, and its BCS costs cleared per test."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        frappe.db.set_value("BoQ Sheet",
                            {"boq": cls.boq_name, "sheet_name": fx.SHEET_NAME, "is_current": 1},
                            "bcs_enabled", 1, update_modified=False)
        frappe.db.commit()

    def setUp(self):
        super().setUp()
        frappe.db.delete("BoQ Row BCS Rate", {"boq": self.boq_name})
        frappe.db.commit()

    def _add_cost(self, excel_row, combined):
        doc = frappe.new_doc("BoQ Row BCS Rate")
        doc.update({
            "boq": self.boq_name, "sheet_name": fx.SHEET_NAME, "excel_row": excel_row,
            "committed_version": self.cv, "supply_rate": 0.0, "install_rate": 0.0,
            "combined_rate": combined, "is_filled": 1, "bcs_version": 1, "is_current": 1,
            "bcs_rated_at": frappe.utils.now(),
        })
        doc.insert(ignore_permissions=True)
        frappe.db.commit()


class TestInternalWorkbookOnMergedItems(_CommittedFixtureWithCosts):
    """The internal priced workbook with BCS (#1782) on the same committed fixture: it keeps every
    merge, as the client download does, and writes its BCS columns on top rows only."""

    def _export_internal(self):
        return self._export(generate=_generate_internal_workbook)

    @staticmethod
    def _column_under(ws, header):
        """The column letter whose header-row cell reads `header`."""
        for cell in ws[fx.HEADER_ROW]:
            if cell.value == header:
                return cell.column_letter
        raise AssertionError(f"no {header!r} column on the header row")

    def test_bcs_cost_total_and_margin_appear_on_top_rows_only(self):
        # Costs on both top rows and on the merged rows below them (stale: saved before the lock).
        for row, cost in ((7, 90000.0), (8, 1.0), (9, 20000.0), (10, 2.0), (11, 3.0)):
            self._add_cost(row, cost)
        _, ws = self._export_internal()
        for header in ("BCS Cost", "BCS Total Amount", "% Margin"):
            col = self._column_under(ws, header)
            with self.subTest(column=header):
                self.assertIsNotNone(ws[f"{col}7"].value)
                self.assertIsNotNone(ws[f"{col}9"].value)
                self.assertEqual([ws[f"{col}{r}"].value for r in (8, 10, 11)], [None] * 3)
        self.assertEqual(ws[f"{self._column_under(ws, 'BCS Cost')}9"].value, 20000.0)

    def test_a_stale_bcs_cost_on_a_merged_row_is_not_written_and_is_counted(self):
        self._add_cost(7, 90000.0)
        self._add_cost(8, 1.0)
        self._add_cost(16, 5.0)
        res, ws = self._export_internal()
        self.assertIsNone(ws[f"{self._column_under(ws, 'BCS Cost')}16"].value)
        self.assertEqual(res["merged_row_costs_skipped"], {fx.SHEET_NAME: 2})
        self.assertEqual(res["cost_blocks"][fx.SHEET_NAME]["rows"], 1, "only row 7 is costed")

    def test_a_sheet_whose_every_cost_is_on_a_merged_row_gets_no_cost_block_and_says_why(self):
        self._add_cost(8, 1.0)
        self._add_cost(10, 2.0)
        res, ws = self._export_internal()
        self.assertNotIn(fx.SHEET_NAME, res["cost_blocks"])
        # The exact text test_export_bcs_writeback's every-skip-reason guard counts as pinned here.
        self.assertEqual(res["cost_skipped"][fx.SHEET_NAME],
                         "every cost on this sheet is on a merged row, below its item's top row, "
                         "so none was written")
        self.assertEqual(res["merged_row_costs_skipped"], {fx.SHEET_NAME: 2})
        self.assertEqual({r.coord for r in ws.merged_cells.ranges}, _ALL_MERGES)

    def test_a_rate_stored_on_a_merged_row_is_not_written_and_is_counted(self):
        self._add_rate(7, 111.0)
        self._add_rate(8, 222.0)
        res, ws = self._export_internal()
        self.assertEqual(ws["E7"].value, 111.0)
        self.assertIsNone(ws["E8"].value)
        self.assertEqual(res["merged_row_values_skipped"], {fx.SHEET_NAME: 1})


def _merge_past_the_mapped_edge(ws):
    """H is the first column past the fixture's mapped A:G. An empty merge down H6:H7 covers
    item 2's top row 7, which carries a rate and a BCS cost."""
    ws.merge_cells("H6:H7")


class TestAddedColumnsPastAMergeBeyondTheMappedColumns(_CommittedFixtureWithCosts):
    """#1786: both priced downloads place each added column in the first column none of whose
    cells holds a value and none of whose cells from the header row down is part of a merge."""

    def setUp(self):
        super().setUp()
        frappe.db.delete("BoQ Cell Remark", {"boq": self.boq_name})
        frappe.db.commit()

    def _add_remark(self, excel_row, text):
        doc = frappe.new_doc("BoQ Cell Remark")
        doc.update({
            "boq": self.boq_name, "sheet_name": fx.SHEET_NAME, "excel_row": excel_row,
            "committed_version": self.cv, "remark": text, "remark_version": 1, "is_current": 1,
            "remarked_at": frappe.utils.now(),
        })
        doc.insert(ignore_permissions=True)
        frappe.db.commit()

    def _export_edited(self, edit, generate=_generate_priced_workbook):
        path = self._edited_copy(edit)
        try:
            return self._export(path, generate=generate)
        finally:
            os.unlink(path)

    @staticmethod
    def _headers_past_the_mapped_edge(ws):
        """{column letter: header} for every header-row cell past G that carries a value."""
        return {c.column_letter: c.value for c in ws[fx.HEADER_ROW][7:] if c.value is not None}

    def test_the_client_download_puts_remarks_past_the_merge_and_succeeds(self):
        self._add_rate(7, 111.0)
        self._add_remark(7, "Confirm make with site")
        res, ws = self._export_edited(_merge_past_the_mapped_edge)
        self.assertEqual(res["remark_columns"], {fx.SHEET_NAME: "I"})
        self.assertEqual(ws["I7"].value, "Confirm make with site")
        self.assertEqual(self._headers_past_the_mapped_edge(ws), {"I": "Nirmaan Remarks"})

    def test_the_internal_download_puts_remarks_then_bcs_columns_past_the_merge(self):
        self._add_rate(7, 111.0)
        self._add_remark(7, "Confirm make with site")
        self._add_cost(7, 90000.0)
        res, ws = self._export_edited(_merge_past_the_mapped_edge,
                                      generate=_generate_internal_workbook)
        self.assertEqual(self._headers_past_the_mapped_edge(ws), {
            "I": "Nirmaan Remarks", "J": "BCS Cost", "K": "BCS Total Amount", "L": "% Margin",
        })
        self.assertEqual(ws["J7"].value, 90000.0)
        self.assertEqual(res["remark_columns"], {fx.SHEET_NAME: "I"})

    def test_the_internal_download_without_remarks_starts_its_bcs_columns_past_the_merge(self):
        self._add_rate(7, 111.0)
        self._add_cost(7, 90000.0)
        res, ws = self._export_edited(_merge_past_the_mapped_edge,
                                      generate=_generate_internal_workbook)
        self.assertEqual(res["cost_blocks"][fx.SHEET_NAME]["cost_columns"], {"combined": "I"})
        self.assertEqual(ws["I7"].value, 90000.0)

    def test_a_merge_whose_top_left_cell_is_in_the_column_takes_it_too(self):
        # An empty merge across H9:I9 on item 3's top row: H9 is writable, yet a remark there
        # would sit inside the merge, so H and I are both taken.
        self._add_remark(9, "Check valve make")
        res, ws = self._export_edited(lambda ws: ws.merge_cells("H9:I9"))
        self.assertEqual(res["remark_columns"], {fx.SHEET_NAME: "J"})
        self.assertEqual(ws["J9"].value, "Check valve make")

    def test_merges_past_the_mapped_columns_are_kept_by_both_downloads(self):
        self._add_rate(7, 111.0)
        self._add_remark(7, "Confirm make with site")
        self._add_cost(7, 90000.0)
        for generate in (_generate_priced_workbook, _generate_internal_workbook):
            with self.subTest(download=generate.__name__):
                # Each download runs its own safety check on the saved file and fails on a
                # merge count other than the one it expects; reaching here means it passed.
                _, ws = self._export_edited(_merge_past_the_mapped_edge, generate=generate)
                self.assertEqual({r.coord for r in ws.merged_cells.ranges}, _ALL_MERGES | {"H6:H7"})

    def test_a_title_merge_above_the_header_row_leaves_the_column_free(self):
        # Title row 2 merged out to J: nothing is written above the header row, so the added
        # columns land in H and onward exactly as on the plain fixture.
        def widen_the_title(ws):
            ws.unmerge_cells("A2:G2")
            ws.merge_cells("A2:J2")

        self._add_rate(7, 111.0)
        self._add_remark(7, "Confirm make with site")
        self._add_cost(7, 90000.0)
        res, ws = self._export_edited(widen_the_title)
        self.assertEqual(res["remark_columns"], {fx.SHEET_NAME: "H"})
        _, ws = self._export_edited(widen_the_title, generate=_generate_internal_workbook)
        self.assertEqual(self._headers_past_the_mapped_edge(ws), {
            "H": "Nirmaan Remarks", "I": "BCS Cost", "J": "BCS Total Amount", "K": "% Margin",
        })


class TestBothDownloadsKeepEveryMerge(_CommittedFixtureWithCosts):
    """#1789: neither priced download splits a merge of the client's file."""

    def test_both_downloads_keep_every_merge_of_the_fixture(self):
        self._add_rate(7, 111.0)
        self._add_cost(7, 90000.0)
        for generate in (_generate_priced_workbook, _generate_internal_workbook):
            with self.subTest(download=generate.__name__):
                _, ws = self._export(generate=generate)
                self.assertEqual({r.coord for r in ws.merged_cells.ranges}, _ALL_MERGES)

    def _unmark_merged_rows(self):
        """Clear the merged-row mark on the committed nodes, as on a BoQ committed before #1774,
        and put it back after the test. set_value skips the BOQ Nodes hooks on purpose: none of
        them derives anything from merged_into_row, and the test wants the bare stored state."""
        marks = {n.name: n.merged_into_row for n in frappe.get_all(
            "BOQ Nodes", filters={"boq": self.boq_name, "merged_into_row": [">", 0]},
            fields=["name", "merged_into_row"])}
        self.assertEqual(len(marks), len(fx.MERGED_ROWS), "the fixture's merged rows are marked")

        def restore():
            frappe.db.rollback()  # CODING_STANDARDS § Writing tests: a failed statement aborts it
            for name, top in marks.items():
                frappe.db.set_value("BOQ Nodes", name, "merged_into_row", top,
                                    update_modified=False)
            frappe.db.commit()

        self.addCleanup(restore)
        for name in marks:
            frappe.db.set_value("BOQ Nodes", name, "merged_into_row", 0, update_modified=False)
        frappe.db.commit()

    def test_a_boq_whose_merged_rows_are_not_marked_still_downloads(self):
        # E8 and E10 are covered cells of the merges E7:E8 and E9:E11: never written, counted.
        # The BCS costs on rows 7 and 8 go in a BCS column no merge covers, so neither crashes.
        self._unmark_merged_rows()
        self._add_rate(7, 111.0)
        self._add_rate(8, 222.0)
        self._add_rate(10, 333.0)
        self._add_cost(7, 90000.0)
        self._add_cost(8, 1.0)
        for generate in (_generate_priced_workbook, _generate_internal_workbook):
            with self.subTest(download=generate.__name__):
                res, ws = self._export(generate=generate)
                self.assertEqual(ws["E7"].value, 111.0)
                self.assertEqual([ws["E8"].value, ws["E10"].value], [None, None])
                self.assertEqual(res["merged_row_values_skipped"], {fx.SHEET_NAME: 2})
                self.assertEqual({r.coord for r in ws.merged_cells.ranges}, _ALL_MERGES)

    def test_a_value_aimed_at_a_covered_cell_of_an_across_merge_is_not_written(self):
        # Row 14 is no merged row, but its E14:F14 merge covers F14: a rate stored there (as on a
        # sheet whose supply and install rates sit side by side under one merge) is counted.
        self._add_rate(14, 2000.0, col_letter="E")
        self._add_rate(14, 50.0, col_letter="F")
        for generate in (_generate_priced_workbook, _generate_internal_workbook):
            with self.subTest(download=generate.__name__):
                res, ws = self._export(generate=generate)
                self.assertEqual(ws["E14"].value, 2000.0, "the merge's top cell takes its rate")
                self.assertIsNone(ws["F14"].value)
                self.assertEqual(res["merged_row_values_skipped"], {fx.SHEET_NAME: 1})

    def test_the_safety_check_refuses_a_merge_lost_or_added(self):
        n = len(_ALL_MERGES)
        cases = (("lost", lambda ws: ws.unmerge_cells("B12:B13"), n - 1),
                 ("added", lambda ws: ws.merge_cells("B6:B7"), n + 1))
        for module, generate in ((export_writeback, _generate_priced_workbook),
                                 (export_bcs_writeback, _generate_internal_workbook)):
            real = module._stamp_rates
            for label, change, after in cases:
                def stamp_and_change(ws, pricing, change=change):
                    result = real(ws, pricing)
                    change(ws)
                    return result

                with self.subTest(download=generate.__name__, merge=label):
                    with patch.object(module, "_stamp_rates", side_effect=stamp_and_change):
                        with self.assertRaises(frappe.ValidationError) as ctx:
                            self._export(generate=generate)
                    self.assertIn(f"merges: {n} -> {after}", str(ctx.exception))
