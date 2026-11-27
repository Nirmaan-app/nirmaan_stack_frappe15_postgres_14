"""Merged rows parse as Notes under their top row (spec #1773, ticket #1788). parse_boq on the shared
fixture workbook and on variants of it, no site needed."""
import shutil
import tempfile
import unittest
from pathlib import Path

import openpyxl

from nirmaan_stack.services.boq_parser.classifier import RowClassification
from nirmaan_stack.services.boq_parser.orchestrator import parse_boq
from nirmaan_stack.services.boq_parser.test_merged_rows_parse import _config
from nirmaan_stack.services.boq_parser.tests.fixtures import merged_items as fx

NOTE = RowClassification.NOTE
SPACER = RowClassification.SPACER


def _parse(edits: dict | None = None) -> dict:
    """{Excel row: (classification, parent's Excel row or None)} for the fixture with `edits`
    ({cell: value}) written over a copy of it."""
    path = fx.build()
    with tempfile.TemporaryDirectory() as tmp:
        if edits:
            copy = Path(tmp) / "variant.xlsx"
            shutil.copy(path, copy)
            wb = openpyxl.load_workbook(copy)
            ws = wb[fx.SHEET_NAME]
            for cell, value in edits.items():
                ws[cell] = value
            wb.save(copy)
            path = copy
        rows = parse_boq(str(path), _config()).sheets[0].resolved_rows
    out = {}
    for r in rows:
        parent = None if r.parent_index is None else rows[r.parent_index].classified_row.raw_row.row_number
        out[r.classified_row.raw_row.row_number] = (r.classified_row.classification, parent)
    return out


class TestMergedRowsParseAsNotes(unittest.TestCase):

    def test_every_merged_row_of_the_fixture_is_a_note_under_its_top_row(self):
        parsed = _parse()
        for row, top in fx.MERGED_ROWS.items():
            self.assertEqual(parsed[row], (NOTE, top), f"row {row}")

    def test_a_merged_row_with_its_own_sl_no_and_qty_is_still_a_note_under_its_top_row(self):
        # Row 10 gets its own Sl No and a per-area qty: on its own cells it would open an item or a
        # section, and row 11 would hang under it.
        parsed = _parse({"A10": "3.1", "G10": 2})
        self.assertEqual(parsed[10], (NOTE, 9))
        self.assertEqual(parsed[11], (NOTE, 9))

    def test_a_merged_row_with_no_content_stays_a_spacer(self):
        parsed = _parse({"B8": None})
        self.assertEqual(parsed[8][0], SPACER)

    def test_a_merged_row_holding_only_junk_stays_a_spacer(self):
        # A lone dash is no content: the unit invariant makes such a row a Spacer, merged or not.
        parsed = _parse({"A8": "-", "B8": None})
        self.assertEqual(parsed[8][0], SPACER)

    def test_a_merged_row_is_a_note_under_its_top_row_when_the_top_row_is_a_note(self):
        # Row 15 loses its Sl No, unit and figures: it parses as a Note itself, and row 16 below it
        # would otherwise hang under the nearest item above (row 14).
        parsed = _parse({"A15": None, "C15": None, "D15": None, "E15": None, "F15": None})
        self.assertEqual(parsed[15][0], NOTE)
        self.assertEqual(parsed[16], (NOTE, 15))

    def test_a_merged_row_under_an_empty_top_row_hangs_under_the_nearest_item(self):
        # Row 15 emptied entirely, its merged G15 too: a Spacer is never a committed node, so row 16
        # falls back to the usual rule (the nearest item above, row 14).
        parsed = _parse({c + "15": None for c in "ABCDEFG"})
        self.assertEqual(parsed[15][0], SPACER)
        self.assertEqual(parsed[16], (NOTE, 14))

    def test_rows_that_are_not_merged_keep_their_parse(self):
        parsed = _parse()
        self.assertEqual(parsed[13][0], RowClassification.LINE_ITEM)
        self.assertEqual(parsed[17][0], RowClassification.LINE_ITEM)


if __name__ == "__main__":
    unittest.main()
