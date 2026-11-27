"""Merged rows at parse (spec #1773): parse_boq on the shared fixture workbook, no site needed."""
import unittest

from nirmaan_stack.services.boq_parser.config import (
    ColumnRole,
    MappingConfig,
    MasterBoqMetadata,
    SheetConfig,
)
from nirmaan_stack.services.boq_parser.orchestrator import detect_merged_rows, parse_boq
from nirmaan_stack.services.boq_parser.tests.fixtures import merged_items as fx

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


class TestDetectMergedRows(unittest.TestCase):
    """The merged-row patch's read (ticket #1778): the same rule parse uses, on a committed sheet's config."""

    def _sheet(self, **overrides) -> SheetConfig:
        return _config(**overrides).sheets[0]

    def test_it_finds_each_row_below_a_merge_top_and_its_top(self):
        self.assertEqual(detect_merged_rows(str(fx.build()), self._sheet()), _MERGED)

    def test_an_excluded_merged_row_is_not_reported(self):
        # The reviewer excluded row 10: it has no committed node, so nothing to mark.
        expected = {row: top for row, top in _MERGED.items() if row != 10}
        self.assertEqual(
            detect_merged_rows(str(fx.build()), self._sheet(skip_top_rows_after_header=[10])),
            expected,
        )


if __name__ == "__main__":
    unittest.main()
