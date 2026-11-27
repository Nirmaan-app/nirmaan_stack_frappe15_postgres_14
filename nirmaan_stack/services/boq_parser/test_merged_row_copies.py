"""Merged rows without a parse (spec #1773, ticket #1790): which cells make a merged row, read off the merge
ranges alone, and which stored figures of a merged row are the parser's copies of its top row's. No site needed."""
import unittest

import openpyxl

from nirmaan_stack.services.boq_parser import merged_row_copies as copies
from nirmaan_stack.services.boq_parser.orchestrator import MERGE_ROLE_ROLES
from nirmaan_stack.services.boq_parser.reader import first_data_row, merged_row_cells
from nirmaan_stack.services.boq_parser.tests.fixtures import merged_items as fx

_ROLE_MAP = fx.SHEET_CONFIG["column_role_map"]
_A = fx.AREA


class TestMergedRowCellsFromTheRangesAlone(unittest.TestCase):
    def test_the_fixture_gives_each_merged_row_its_covered_columns_and_top(self):
        wb = openpyxl.load_workbook(fx.build())
        try:
            ranges = list(wb[fx.SHEET_NAME].merged_cells.ranges)
        finally:
            wb.close()
        role_columns = {c for c, e in _ROLE_MAP.items() if e["role"] in MERGE_ROLE_ROLES}
        cells = merged_row_cells(ranges, role_columns, first_data_row(fx.HEADER_ROW, []))
        self.assertEqual({row: min(cols.values()) for row, cols in cells.items()}, fx.MERGED_ROWS)
        self.assertEqual(cells[8], {"C": 7, "D": 7, "E": 7, "F": 7})
        self.assertEqual(cells[16], {"G": 15})

    def test_a_merge_whose_top_is_above_the_first_data_row_makes_no_merged_row(self):
        ws = openpyxl.Workbook().active
        ws.merge_cells("D4:D6")   # from the header row down
        ws.merge_cells("D8:D9")   # in the data
        self.assertEqual(merged_row_cells(ws.merged_cells.ranges, {"D"}, 5), {9: {"D": 8}})

    def test_a_one_row_merge_or_a_column_outside_the_roles_makes_no_merged_row(self):
        ws = openpyxl.Workbook().active
        ws.merge_cells("E14:F14")
        ws.merge_cells("B12:B13")
        self.assertEqual(merged_row_cells(ws.merged_cells.ranges, {"C", "D", "E", "F"}, 5), {})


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
