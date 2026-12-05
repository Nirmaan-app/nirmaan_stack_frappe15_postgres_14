"""
Tests for the removed Bug 19 (sec 9 #106) priced-preamble promotion and
Bug 19-ext (sec 9 #107) PREAMBLE reparenting.

Bug 19 promoted a LINE_ITEM to a PREAMBLE when its Sl No continued a run of
PREAMBLE Sl Nos (safron 8.00, 9.00, 10.00 after 3.0 to 7.0). Replayed on 455
committed production BoQs, reviewers retyped about 82% of those rows back to
line items, so the pass was removed. These rows now stay line items with their
quantity.

Bug 19-ext: resolve_hierarchy reparents PREAMBLE rows by scanning resolved
rows backwards for a PREAMBLE with matching pattern_signature AND matching
first_numeric_token at level-1, overriding the stack-top parent when the
correct parent was evicted from the stack.

Groups:
  TestBug19Removed        -- safron Low Side Works R2 through parse_boq: 8.00, 9.00, 10.00 stay line items
  TestBug19ExtIntegration -- Inovalon BOQ real-fixture (canonical T4, T5)
"""
from __future__ import annotations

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

_FIXTURES = Path(__file__).parent / "tests" / "fixtures"
_SAFRON_FIXTURE = _FIXTURES / "safron_hvac_2026-04-11.xlsx"
_SAFRON_SHEET = "Low Side Works R2 11.4.26"
_SAFRON_HEADER_ROW = 3
_INOVALON_FIXTURE = _FIXTURES / "Inovalon HVAC Unpriced BOQ-21.01.2026.xlsx"

_SAFRON_CONFIG = MappingConfig(
    project="safron_test",
    master_boq=MasterBoqMetadata(boq_name="Safron HVAC BOQ"),
    sheets=[
        SheetConfig(
            sheet_name=_SAFRON_SHEET,
            header_row=_SAFRON_HEADER_ROW,
            column_role_map={
                "A": ColumnRole(role="sl_no"),
                "B": ColumnRole(role="description"),
                "C": ColumnRole(role="unit"),
                "D": ColumnRole(role="qty"),
                "E": ColumnRole(role="rate_supply"),
                "F": ColumnRole(role="rate_install"),
                "G": ColumnRole(role="amount_supply"),
            },
        ),
    ],
)

_INOVALON_CONFIG = MappingConfig(
    project="inovalon_test",
    master_boq=MasterBoqMetadata(boq_name="Inovalon HVAC BOQ"),
    sheets=[
        SheetConfig(sheet_name="SUMMARY ", skip=True, column_role_map={}),
        SheetConfig(
            sheet_name="BOQ",
            header_row=5,
            column_role_map={
                "A": ColumnRole(role="sl_no"),
                "B": ColumnRole(role="description"),
                "C": ColumnRole(role="unit"),
                "D": ColumnRole(role="qty"),
                "E": ColumnRole(role="rate_supply"),
                "F": ColumnRole(role="rate_install"),
                "G": ColumnRole(role="amount_supply"),
                "H": ColumnRole(role="amount_install"),
            },
        ),
        SheetConfig(sheet_name="Make list", skip=True, column_role_map={}),
    ],
)


def _find_resolved_by_row(resolved_rows, xlsx_row: int):
    return next((r for r in resolved_rows if r.classified_row.raw_row.row_number == xlsx_row), None)


# ==================================================================
# Group 1: Safron real fixture through parse_boq (Bug 19 removed)
# ==================================================================

class TestBug19Removed(unittest.TestCase):
    """
    Safron Low Side Works R2, parsed by the real parse_boq.

    r34 (8.00), r35 (9.00) and r37 (10.00) follow PREAMBLEs 3.0 to 7.0 and carry
    a unit and a quantity. Bug 19 made them PREAMBLEs; they are line items and
    keep their quantity.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.rows = None
        if not _SAFRON_FIXTURE.exists():
            return
        result = parse_boq(str(_SAFRON_FIXTURE), _SAFRON_CONFIG)
        sheet = next(s for s in result.sheets if s.sheet_name == _SAFRON_SHEET)
        cls.rows = sheet.resolved_rows

    def setUp(self):
        if not _SAFRON_FIXTURE.exists():
            self.skipTest(f"safron fixture missing: {_SAFRON_FIXTURE}")

    def _assert_line_item_with_qty(self, xlsx_row: int, sl_no: str):
        r = _find_resolved_by_row(self.rows, xlsx_row)
        self.assertIsNotNone(r, f"r{xlsx_row} not found")
        cr = r.classified_row
        self.assertEqual(cr.sl_no_value, sl_no)
        self.assertEqual(cr.classification, RowClassification.LINE_ITEM)
        self.assertEqual(cr.unit, "Nos")
        self.assertGreater(cr.qty or 0, 0)
        self.assertFalse(cr.is_rate_only)

    def test_r34_8_00_stays_line_item(self):
        self._assert_line_item_with_qty(34, "8.00")

    def test_r35_9_00_stays_line_item(self):
        self._assert_line_item_with_qty(35, "9.00")

    def test_r37_10_00_stays_line_item(self):
        self._assert_line_item_with_qty(37, "10.00")


# ==================================================================
# Group 2: Inovalon real-fixture integration (Bug 19-ext canonical T4 + T5)
# ==================================================================

class TestBug19ExtIntegration(unittest.TestCase):
    """
    Bug 19-ext (sec 9 #107) — Inovalon HVAC BOQ real-fixture.

    Canonical T4: r22 (sl='1.3') is a PREAMBLE that belongs to section
    '1.0' (r6). Without Bug 19-ext, '2.0' (r19) evicts '1.0' from the
    stack and r22 would parent under '2.0'. With Bug 19-ext, the backward
    resolved-row scan finds '1.0' and reparents r22 under it.

    T5 (fallback): r22 parents under r6 (index 0), not r19 (index 13).
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if not _INOVALON_FIXTURE.exists():
            cls.result = None
            cls.boq_sheet = None
            return
        cls.result = parse_boq(str(_INOVALON_FIXTURE), _INOVALON_CONFIG)
        cls.boq_sheet = next(
            (s for s in cls.result.sheets if s.sheet_name == "BOQ"), None
        )

    def setUp(self):
        if not _INOVALON_FIXTURE.exists():
            self.skipTest(f"Inovalon fixture missing: {_INOVALON_FIXTURE}")

    def test_fixture_exists(self):
        self.assertTrue(_INOVALON_FIXTURE.exists(), f"Fixture missing: {_INOVALON_FIXTURE}")

    def test_r22_is_preamble(self):
        """r22 sl='1.3' is classified as PREAMBLE in the resolved sheet."""
        r22 = _find_resolved_by_row(self.boq_sheet.resolved_rows, 22)
        self.assertIsNotNone(r22, "r22 not found in resolved rows")
        self.assertEqual(r22.classified_row.sl_no_value, "1.3")
        self.assertEqual(r22.classified_row.classification, RowClassification.PREAMBLE)

    def test_r22_parents_under_r6_not_r19(self):
        """r22 (sl='1.3') parents under r6 (sl='1.0'), not r19 (sl='2.0')."""
        resolved = self.boq_sheet.resolved_rows
        r22_rr = _find_resolved_by_row(resolved, 22)
        self.assertIsNotNone(r22_rr, "r22 not found")

        r6_rr = _find_resolved_by_row(resolved, 6)
        r19_rr = _find_resolved_by_row(resolved, 19)
        self.assertIsNotNone(r6_rr, "r6 not found")
        self.assertIsNotNone(r19_rr, "r19 not found")

        r6_idx = resolved.index(r6_rr)
        r19_idx = resolved.index(r19_rr)

        self.assertEqual(
            r22_rr.parent_index, r6_idx,
            f"r22 should parent under r6 (idx={r6_idx}) but got parent_index={r22_rr.parent_index} "
            f"(r19 idx={r19_idx})"
        )

    def test_r22_not_parented_under_r19(self):
        """Explicit negative: r22.parent_index must not equal r19's resolved index."""
        resolved = self.boq_sheet.resolved_rows
        r22_rr = _find_resolved_by_row(resolved, 22)
        r19_rr = _find_resolved_by_row(resolved, 19)
        self.assertIsNotNone(r22_rr, "r22 not found")
        self.assertIsNotNone(r19_rr, "r19 not found")
        r19_idx = resolved.index(r19_rr)
        self.assertNotEqual(
            r22_rr.parent_index, r19_idx,
            "r22 must NOT parent under r19 (sl='2.0')"
        )
