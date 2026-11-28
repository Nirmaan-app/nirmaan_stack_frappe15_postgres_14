"""Merged rows at parse (spec #1773): parse_boq on the shared fixture workbook, no site needed."""
import tempfile
import unittest
from pathlib import Path

from nirmaan_stack.services.boq_parser.classifier import RowClassification
from nirmaan_stack.services.boq_parser.config import (
    ColumnRole,
    MappingConfig,
    MasterBoqMetadata,
    SheetConfig,
)
from nirmaan_stack.services.boq_parser.orchestrator import parse_boq
from nirmaan_stack.services.boq_parser.tests.fixtures import merged_items as fx
from nirmaan_stack.services.boq_parser.tests.fixtures import merged_no_price

_MERGED = fx.MERGED_ROWS


def _config(**overrides) -> MappingConfig:
    sheet = dict(fx.SHEET_CONFIG)
    sheet.update(overrides)
    return MappingConfig(
        project="test",
        master_boq=MasterBoqMetadata(boq_name="merged"),
        sheets=[SheetConfig(
            sheet_name=fx.SHEET_NAME,
            header_row=sheet["header_row"],
            area_dimensions=sheet["area_dimensions"],
            skip_top_rows_after_header=sheet["skip_top_rows_after_header"],
            column_role_map={c: ColumnRole(**r) for c, r in sheet["column_role_map"].items()},
        )],
    )


def _marks(config: MappingConfig) -> dict:
    parsed = parse_boq(str(fx.build()), config)
    return {
        r.classified_row.raw_row.row_number: r.classified_row.raw_row.merged_into_row
        for r in parsed.sheets[0].resolved_rows
        if r.classified_row.raw_row.merged_into_row
    }


class TestMergedRowsParse(unittest.TestCase):

    def test_the_fixture_marks_each_row_below_a_merge_top(self):
        self.assertEqual(_marks(_config()), _MERGED)

    def test_an_excluded_row_further_down_does_not_stop_the_marks_above_it(self):
        # Row 17 (the last item) excluded by the reviewer: the merges above it still mark.
        self.assertEqual(_marks(_config(skip_top_rows_after_header=[17])), _MERGED)


def _parse_shape(shape, build) -> dict:
    """{excel row: (merged_into_row, qty, combined rate, per-area qty, classification)} of one shape's data rows."""
    with tempfile.TemporaryDirectory() as tmp:
        path = build(Path(tmp) / "shape.xlsx")
        config = MappingConfig(
            project="test",
            master_boq=MasterBoqMetadata(boq_name="merged"),
            sheets=[SheetConfig(
                sheet_name=shape["sheet_name"],
                header_row=merged_no_price.HEADER_ROW,
                area_dimensions=[merged_no_price.AREA],
                skip_top_rows_after_header=[],
                column_role_map={c: ColumnRole(**r) for c, r in shape["column_role_map"].items()},
            )],
        )
        parsed = parse_boq(str(path), config)
    return {
        r.classified_row.raw_row.row_number: (
            r.classified_row.raw_row.merged_into_row, r.classified_row.qty_total_raw, r.classified_row.rate_combined,
            r.classified_row.qty_by_area_raw, r.classified_row.classification,
        )
        for r in parsed.sheets[0].resolved_rows
        if r.classified_row.raw_row.row_number in shape["rows"]
    }


class TestAMergeOverNoRateOrAmountColumn(unittest.TestCase):
    """Owner decision Q1 (corrected 2026-11-28): a row under a merge over no rate or amount column is a merged row
    unless it holds a qty or rate of its own in a cell no merge covers; then it is an ordinary row priced on its own.
    Either way a covered cell never reads the top row's copied figure."""

    def test_rows_with_their_own_qty_and_rate_are_not_marked_and_keep_their_figures(self):
        for shape, build in merged_no_price.SHAPES[:2]:
            with self.subTest(sheet=shape["sheet_name"]):
                rows = _parse_shape(shape, build)
                self.assertEqual(set(rows), set(shape["rows"]))
                for row, (qty, rate) in shape["figures"].items():
                    self.assertEqual(rows[row][:3], (None, qty, rate), f"row {row}")
                    self.assertEqual(rows[row][4], RowClassification.LINE_ITEM, f"row {row}")

    def test_a_covered_per_area_qty_on_a_freed_row_is_not_the_top_rows_copy(self):
        shape, build = merged_no_price.SHAPES[1]
        rows = _parse_shape(shape, build)
        self.assertEqual(rows[5][3], {merged_no_price.AREA: 59})
        for row in (6, 7, 8):
            self.assertEqual(rows[row][3], {}, f"row {row}")

    def test_rows_that_hold_nothing_of_their_own_under_a_unit_and_qty_merge_stay_merged_with_no_qty(self):
        shape, build = merged_no_price.SHAPES[2]
        rows = _parse_shape(shape, build)
        self.assertEqual({r: v[0] for r, v in rows.items() if v[0]}, shape["covered"])
        self.assertEqual(rows[5][:3], (None, 12, 450))
        for row in (6, 7):
            self.assertEqual(rows[row][:3], (5, None, None), f"row {row}")
            self.assertEqual(rows[row][4], RowClassification.NOTE, f"row {row}")


if __name__ == "__main__":
    unittest.main()
