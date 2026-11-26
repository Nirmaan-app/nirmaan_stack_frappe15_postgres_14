"""Re-scan merges (spec #1773, ticket #1778): a committed sheet seeded the old way.

The shared fixture workbook `synthetic_merged_items.xlsx` (layout in
services/boq_parser/tests/fixtures/merged_items.py) is parsed with the merged-row rule switched
off, as every BoQ committed before #1774 was, and committed: its merged rows are unmarked and
carry the qty, rate and amount copied down from their merge's top. Each class then stores values
on some rows through the layers' own writes, and drives the plan and the write. Expected values
are read off the workbook's layout and the values the test stored, never from a run of the code.
"""
from unittest.mock import patch

import frappe

from nirmaan_stack.api.boq.wizard import bcs, pricing
from nirmaan_stack.api.boq.wizard.merged_rescan import apply_merged_rescan, get_merged_rescan_plan
from nirmaan_stack.api.boq.wizard.pricing_lock import _LOCK_HELD_MARKER, acquire_or_refresh
from nirmaan_stack.api.boq.wizard.test_merged_rows import _ParsedFixture
from nirmaan_stack.api.boq.wizard import commit_pipeline
from nirmaan_stack.api.boq.wizard.parse_run import _fetch_boq_file_to_tempfile
from nirmaan_stack.services.boq_category import persist
from nirmaan_stack.services.boq_parser import reader
from nirmaan_stack.services.boq_parser.tests.fixtures import merged_items as fx

_MERGED = fx.MERGED_ROWS
_SHEET = fx.SHEET_NAME


class _CommittedTheOldWay(_ParsedFixture):
    """The fixture parsed and committed with the merged-row rule off, then values stored on it."""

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
        cls.stored = cls._store_values()
        frappe.db.commit()

    @classmethod
    def _node_name(cls, excel_row):
        return frappe.db.get_value(
            "BOQ Nodes", {"boq": cls.boq_name, "source_row_number": excel_row, "is_current": 1}, "name"
        )

    @classmethod
    def _store_values(cls) -> dict:
        """Values on merged rows 8 and 16, and on top row 7 and plain row 12 (which must survive).
        Returns {(excel_row, layer): record name} for what was stored."""
        b, s, cv = cls.boq_name, _SHEET, cls.cv
        stored = {}
        for row, rate in ((8, 95000.0), (7, 98000.0)):
            stored[(row, "rate")] = pricing._write_cell_price_record(
                cls._node_name(row), b, s, row, "E", cv, rate, None, "combined", "seeded"
            )["name"]
        bcs.set_bcs_enabled(boq_name=b, sheet_name=s, committed_version=cv, enabled=1)
        stored[(8, "bcs")] = bcs.save_row_bcs_rates(
            boq_name=b, sheet_name=s, excel_row=8, committed_version=cv, supply_rate=500, install_rate=0
        )["name"]
        persist.write_row_categories(b, s, cv, "HVAC", [{"excel_row": 8, "final_category_id": "AHU"}])
        stored[(8, "category")] = persist._current_names(b, s, 8, cv, "HVAC")[0]
        for row in (8, 7, 12):
            stored[(row, "remark")] = pricing.save_row_remark(
                boq_name=b, sheet_name=s, excel_row=row, committed_version=cv, remark=f"remark on {row}"
            )["name"]
        for row in (8, 16):
            stored[(row, "color")] = pricing.save_cell_color(
                boq_name=b, sheet_name=s, excel_row=row, col_letter="E", committed_version=cv, color="yellow"
            )["name"]
        stored[(8, "dismissal")] = pricing.save_cell_dismissal(
            boq_name=b, sheet_name=s, excel_row=8, committed_version=cv, flag_kind="needs_rate", dismissed=1
        )["name"]
        stored[(8, "choice")] = pricing.save_cell_reconciliation_choice(
            boq_name=b, sheet_name=s, excel_row=8, col_letter="F", committed_version=cv,
            choice="keep_document",
        )["name"]
        return stored

    def _plan(self):
        return get_merged_rescan_plan(boq_name=self.boq_name, sheet_name=_SHEET)

    @staticmethod
    def _values(plan, excel_row):
        row = next(r for r in plan["rows"] if r["excel_row"] == excel_row)
        return {(v["layer"], v["field"]): v["value"] for v in row["values"]}

    def _nodes(self):
        return {
            n.source_row_number: n for n in frappe.get_all(
                "BOQ Nodes", filters={"boq": self.boq_name, "is_current": 1},
                fields=["name", "source_row_number", "merged_into_row", "qty", "combined_rate",
                        "total_amount"],
            )
        }

    def _current(self, doctype, excel_row):
        return frappe.get_all(doctype, filters={"boq": self.boq_name, "excel_row": excel_row,
                                                "committed_version": self.cv, "is_current": 1},
                              pluck="name")


class TestTheRescanPlan(_CommittedTheOldWay):
    """The plan, and every refusal: none of these tests may change a stored value."""

    def test_the_plan_lists_exactly_the_merged_rows_and_their_tops(self):
        plan = self._plan()
        self.assertEqual(plan["committed_version"], self.cv)
        self.assertEqual({r["excel_row"]: r["merged_into_row"] for r in plan["rows"]}, _MERGED)
        self.assertEqual(plan["row_count"], len(_MERGED))
