"""Merged rows without a parse (spec #1773, ticket #1790): which cells make a merged row, read off the merge
ranges alone, and which stored figures of a merged row are the parser's copies of its top row's. No site needed."""
import tempfile
import unittest
from pathlib import Path

import openpyxl

from nirmaan_stack.services.boq_parser import merged_row_copies as copies
from nirmaan_stack.services.boq_parser import reader
from nirmaan_stack.services.boq_parser.config import MERGE_ROLE_ROLES
from nirmaan_stack.services.boq_parser.reader import covered_rows, first_data_row
from nirmaan_stack.services.boq_parser.tests.fixtures import merged_items as fx
from nirmaan_stack.services.boq_parser.tests.fixtures import merged_no_price

_ROLE_MAP = fx.SHEET_CONFIG["column_role_map"]
_A = fx.AREA


class TestCoveredRows(unittest.TestCase):
    def test_the_fixture_gives_each_merged_row_its_covered_columns_and_top(self):
        wb = openpyxl.load_workbook(fx.build())
        try:
            ranges = list(wb[fx.SHEET_NAME].merged_cells.ranges)
        finally:
            wb.close()
        roles = {c: e["role"] for c, e in _ROLE_MAP.items() if e["role"] in MERGE_ROLE_ROLES}
        cells = covered_rows(ranges, roles, first_data_row(fx.HEADER_ROW, []), lambda r, c: False)
        self.assertEqual({row: m.merged_into for row, m in cells.items()}, fx.MERGED_ROWS)
        self.assertEqual(cells[8].columns, {"C", "D", "E", "F"})
        self.assertEqual(cells[16].columns, {"G"})

    def test_a_merge_whose_top_is_above_the_first_data_row_makes_no_merged_row(self):
        ws = openpyxl.Workbook().active
        ws.merge_cells("D4:D6")   # from the header row down
        ws.merge_cells("D8:D9")   # in the data
        self.assertEqual(covered_rows(ws.merged_cells.ranges, {"D": "rate_combined"}, 5, lambda r, c: False),
                         {9: reader.CoveredRow(merged_into=8, top=8, columns=frozenset({"D"}))})

    def test_a_one_row_merge_or_a_column_outside_the_roles_makes_no_merged_row(self):
        ws = openpyxl.Workbook().active
        ws.merge_cells("E14:F14")
        ws.merge_cells("B12:B13")
        roles = {"C": "unit", "D": "qty_total", "E": "rate_combined", "F": "amount_total"}
        self.assertEqual(covered_rows(ws.merged_cells.ranges, roles, 5, lambda r, c: False), {})

    def test_a_merge_over_no_rate_or_amount_column_marks_a_row_only_when_it_holds_no_qty_or_rate_of_its_own(self):
        # Owner decision Q1 (corrected 2026-11-28): Unit merged alone, or a per-area qty and make/model, over rows
        # that each have their own qty and rate frees them; Unit and Qty merged over rows holding nothing keeps them.
        for shape, build in merged_no_price.SHAPES:
            with self.subTest(sheet=shape["sheet_name"]), tempfile.TemporaryDirectory() as tmp:
                wb = openpyxl.load_workbook(build(Path(tmp) / "shape.xlsx"))
                ws = wb.active
                roles = {c: e["role"] for c, e in shape["column_role_map"].items() if e["role"] in MERGE_ROLE_ROLES}
                cells = covered_rows(ws.merged_cells.ranges, roles, merged_no_price.HEADER_ROW + 1,
                                     reader.cell_has_figure(ws))
                wb.close()
                self.assertEqual({row: c.merged_into for row, c in cells.items()}, shape["covered"])


    def test_only_a_number_in_an_uncovered_qty_or_rate_cell_frees_a_row(self):
        # "RO" (rate only), a dash or a 0 in the Qty cell is no quantity of the row's own: the row stays merged.
        roles = {"C": "unit", "D": "qty_total", "E": "rate_combined"}
        for own, merged_into in (("RO", 5), ("-", 5), (" ", 5), (0, 5), ("0.0", 5), ("3", None), (2.5, None)):
            with self.subTest(own=own):
                ws = openpyxl.Workbook().active
                ws["C5"], ws["D5"], ws["E5"] = "nos", 4, 900
                ws["D6"] = own
                ws.merge_cells("C5:C6")
                cells = covered_rows(ws.merged_cells.ranges, roles, 5, reader.cell_has_figure(ws))
                self.assertEqual(cells[6].merged_into, merged_into)


    def test_a_row_under_two_merges_is_merged_into_the_nearer_top(self):
        # A group Unit merge C2:C5 over two items; item B on row 3 has its own Rate/Amount merge E3:E5 / F3:F5.
        # Rows 4-5 sit under row 3's rate, so they are row 3's merged rows, not row 2's; row 3 (its own rate) is
        # freed by Q1.
        roles = {"C": "unit", "D": "qty_total", "E": "rate_combined", "F": "amount_total"}
        ws = openpyxl.Workbook().active
        ws["C2"], ws["D2"], ws["E2"], ws["F2"] = "nos", 1, 100, 100
        ws["D3"], ws["E3"], ws["F3"] = 2, 200, 400
        for rng in ("C2:C5", "E3:E5", "F3:F5"):
            ws.merge_cells(rng)
        cells = covered_rows(ws.merged_cells.ranges, roles, 2, reader.cell_has_figure(ws))
        self.assertEqual({row: (c.merged_into, c.top) for row, c in cells.items()},
                         {3: (None, 2), 4: (3, 3), 5: (3, 3)})

    def test_a_nearer_top_that_is_itself_a_merged_row_hands_on_its_own_top(self):
        # C2:C6 Unit over the group, D4:D6 Qty from row 4, whose Qty cell is empty: row 4 is row 2's merged row, so
        # rows 5-6 (under row 4's Qty merge) are priced on row 2 too -- never a merged row of a merged row.
        roles = {"C": "unit", "D": "qty_total", "E": "rate_combined"}
        ws = openpyxl.Workbook().active
        ws["C2"], ws["D2"], ws["E2"] = "nos", 1, 100
        for rng in ("C2:C6", "D4:D6"):
            ws.merge_cells(rng)
        cells = covered_rows(ws.merged_cells.ranges, roles, 2, reader.cell_has_figure(ws))
        self.assertEqual({row: (c.merged_into, c.top) for row, c in cells.items()},
                         {3: (2, 2), 4: (2, 2), 5: (2, 4), 6: (2, 4)})

    def test_a_figure_in_a_one_row_merge_across_columns_is_the_rows_own(self):
        # Row 6's rate is written in D6 and merged across D6:E6 (E is the rate column): the parse reads E6 as that
        # rate, so the row holds a rate of its own and the Unit merge over it frees it.
        roles = {"C": "unit", "E": "rate_combined"}
        ws = openpyxl.Workbook().active
        ws["C5"], ws["E5"], ws["D6"] = "nos", 900, 750
        ws.merge_cells("C5:C6")
        ws.merge_cells("D6:E6")
        cells = covered_rows(ws.merged_cells.ranges, roles, 5, reader.cell_has_figure(ws))
        self.assertIsNone(cells[6].merged_into)


class TestFirstDataRow(unittest.TestCase):
    def test_it_is_the_row_after_the_header(self):
        self.assertEqual(first_data_row(4, []), 5)

    def test_it_moves_past_the_excluded_rows_right_after_the_header_only(self):
        self.assertEqual(first_data_row(4, [5, 6]), 7)
        self.assertEqual(first_data_row(4, [9]), 5)


class TestCopyCandidates(unittest.TestCase):
    """The figures a merged row's covered cells fed, less those a cell of its own also feeds."""

    def test_qty_rate_and_amount_merged_down(self):
        self.assertEqual(
            copies.copy_candidates(_ROLE_MAP, covered={"C", "D", "E", "F"}, own=set()),
            {(None, "qty"), (None, "combined_rate"), (None, "total_amount")},
        )

    def test_a_per_area_qty_merged_down_feeds_the_area_and_the_derived_totals(self):
        self.assertEqual(
            copies.copy_candidates(_ROLE_MAP, covered={"G"}, own=set()),
            {(None, "qty"), (_A, "qty"), (_A, "total_amount"), (None, "total_amount")},
        )

    def test_a_figure_the_row_has_a_cell_of_its_own_for_is_no_copy(self):
        self.assertEqual(copies.copy_candidates(_ROLE_MAP, covered={"C"}, own={"D", "E", "F"}), set())
        self.assertEqual(
            copies.copy_candidates(_ROLE_MAP, covered={"E"}, own={"D", "F"}), {(None, "combined_rate")}
        )
        # the total qty column empty, the per-area qty its own: the derived qty is the row's own
        self.assertEqual(copies.copy_candidates(_ROLE_MAP, covered={"D"}, own={"G"}), set())


class TestSplitCopies(unittest.TestCase):
    QTY, RATE, AMOUNT = (None, "qty"), (None, "combined_rate"), (None, "total_amount")

    def test_a_candidate_equal_to_the_top_is_a_copy(self):
        row = top = {self.QTY: 3, self.RATE: 25000, self.AMOUNT: 75000}
        self.assertEqual(copies.split_copies(row, top, [self.QTY, self.RATE, self.AMOUNT]),
                         ([self.QTY, self.RATE, self.AMOUNT], []))

    def test_a_candidate_that_differs_from_the_top_is_kept(self):
        self.assertEqual(
            copies.split_copies({self.QTY: 5, self.RATE: 25000}, {self.QTY: 3, self.RATE: 25000},
                                [self.QTY, self.RATE]),
            ([self.RATE], [self.QTY]),
        )

    def test_an_empty_figure_or_one_that_is_no_candidate_is_neither(self):
        self.assertEqual(copies.split_copies({self.QTY: 0, self.RATE: 9}, {self.QTY: 3, self.RATE: 9},
                                             [self.QTY]), ([], []))

    def test_a_row_with_no_top_node_keeps_every_figure(self):
        self.assertEqual(copies.split_copies({self.QTY: 3}, {}, [self.QTY]), ([], [self.QTY]))
