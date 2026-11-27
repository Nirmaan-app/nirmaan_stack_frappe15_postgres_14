"""Merged rows in the two carries (spec #1773, ticket #1783): copy-forward and the revision carry.

A carry never puts a rate, BCS cost, category, remark, colour or dismissal on a merged row of the
destination, and reports each such skip under the reason `merged_row`.

The destination is always the shared fixture workbook `synthetic_merged_items.xlsx`, parsed and
committed through the real pipeline, so its merged rows (8 -> 7, 10 and 11 -> 9, 16 -> 15) are the
ones the parser found. The SOURCE records are inserted directly, on top rows and merged rows alike:
that is what a version committed before the merged-row lock (or a legacy original) holds, and it is
the only way a merged row's source cell can carry a value at all.
"""
import json
from unittest.mock import patch

import frappe

from nirmaan_stack.api.boq.wizard import commit_pipeline, committed_carry
from nirmaan_stack.api.boq.wizard.parse_run import _fetch_boq_file_to_tempfile
from nirmaan_stack.api.boq.wizard.pricing import (
    apply_copy_forward,
    get_copy_forward_plan,
    save_amount_formula,
)
from nirmaan_stack.api.boq.wizard.test_merged_rows import _CommittedFixture
from nirmaan_stack.services.boq_category import persist
from nirmaan_stack.services.boq_parser.tests.fixtures import merged_items as fx

_RATE_COL = "E"
_MERGED = sorted(fx.MERGED_ROWS)            # 8, 10, 11, 16
_TOPS = sorted(set(fx.MERGED_ROWS.values()))  # 7, 9, 15
_PRICED_ROWS = [6] + _TOPS + _MERGED        # a plain row, every top row, every merged row
_LAYER_ROWS = (7, 8, 16)                    # one top row and two merged rows carry every layer

_PRICING = "BoQ Cell Pricing"
_REMARK = "BoQ Cell Remark"
_COLOR = "BoQ Cell Color"
_DISMISSAL = "BoQ Cell Dismissal"
_BCS = "BoQ Row BCS Rate"
_ROW_CATEGORY = "BoQ Row Category"
_ALL_LAYERS = {k: {"carry": True, "overwrite": False} for k in committed_carry.LAYER_KEYS}


def _commit(boq_name):
    with patch.object(commit_pipeline, "_fetch_boq_file_to_tempfile",
                      side_effect=_fetch_boq_file_to_tempfile):
        result = commit_pipeline.commit_boq(boq_name, [fx.SHEET_NAME])
    assert result["failed"] == [], result["failed"]
    return result


def _formula_complete(boq_name, version):
    save_amount_formula(
        boq_name=boq_name, sheet_name=fx.SHEET_NAME, committed_version=version,
        target_value_field="amount_total", target_value_key=None, target_rate_subkey=None,
        formula=json.dumps({"ref": {"value_field": "qty_total", "value_key": None,
                                    "rate_subkey": None}}),
    )


def _seed_source(boq_name, version):
    """Every carried record kind on `version`, on top rows and merged rows alike."""
    def mk(doctype, excel_row, **fields):
        d = frappe.new_doc(doctype)
        d.boq = boq_name
        d.sheet_name = fx.SHEET_NAME
        d.excel_row = excel_row
        d.committed_version = version
        d.is_current = 1
        d.update(fields)
        d.insert(ignore_permissions=True)

    now = frappe.utils.now()
    for row in _PRICED_ROWS:
        mk(_PRICING, row, col_letter=_RATE_COL, area=None, rate_kind="combined_rate",
           rate=100.0 + row, is_filled=1, pricing_version=1, priced_at=now)
    for row in _LAYER_ROWS:
        mk(_REMARK, row, remark=f"note {row}", remark_version=1, remarked_at=now)
        mk(_COLOR, row, col_letter=_RATE_COL, color="orange", color_version=1, colored_at=now)
        mk(_DISMISSAL, row, flag_kind="remark", dismissal_version=1, dismissed_at=now,
           is_finalized=0)
        mk(_BCS, row, combined_rate=40.0 + row, is_filled=1, bcs_version=1, bcs_rated_at=now)
    persist.write_row_categories(boq_name, fx.SHEET_NAME, version, "Electrical", [
        {"excel_row": row, "rule_category_id": "", "ai_category_id": "",
         "final_category_id": "db_switchgear", "routing": "Auto-accepted"}
        for row in _LAYER_ROWS
    ])


def _dest_rows(doctype, boq_name, version):
    return sorted(frappe.get_all(doctype, filters={
        "boq": boq_name, "sheet_name": fx.SHEET_NAME, "committed_version": version,
        "is_current": 1}, pluck="excel_row"))


class TestCopyForwardSkipsMergedRows(_CommittedFixture):
    """The fixture committed twice: v1 (superseded) holds the source records, v2 is current."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()  # v1
        _commit(cls.boq_name)  # v2, from the same parse: the same merged rows
        _formula_complete(cls.boq_name, 2)
        sheet_v2 = frappe.db.get_value("BoQ Sheet", {
            "boq": cls.boq_name, "sheet_name": fx.SHEET_NAME, "commit_version": 2}, "name")
        frappe.db.set_value("BoQ Sheet", sheet_v2, "bcs_enabled", 1)  # the cost layer can land
        _seed_source(cls.boq_name, 1)
        frappe.db.commit()

    def setUp(self):
        for doctype in (_PRICING, _REMARK, _COLOR, _DISMISSAL, _BCS, _ROW_CATEGORY):
            frappe.db.delete(doctype, {"boq": self.boq_name, "committed_version": 2})
        frappe.db.delete("BoQ Sheet Pricing Lock", {"boq": self.boq_name})
        frappe.db.commit()

    def _plan(self):
        return get_copy_forward_plan(
            boq_name=self.boq_name, sheet_name=fx.SHEET_NAME, from_version=1)

    def _apply(self, layers=None):
        return apply_copy_forward(
            boq_name=self.boq_name, sheet_name=fx.SHEET_NAME, from_version=1,
            decisions=json.dumps([
                {"excel_row": row, "area": None, "rate_kind": "combined_rate"}
                for row in _PRICED_ROWS]),
            layers=json.dumps(layers) if layers else None,
        )

    def test_the_plan_reports_each_merged_row_as_a_merged_row_skip(self):
        plan = self._plan()
        skips = {r["excel_row"]: r["skip_reason"] for r in plan["plan"] if r["outcome"] == 1}
        self.assertEqual(skips, {row: "merged_row" for row in _MERGED})
        self.assertEqual(plan["counts"]["merged_row"], len(_MERGED))
        self.assertEqual(plan["counts"]["clean"], 1 + len(_TOPS))

    def test_apply_writes_no_rate_on_a_merged_row_and_counts_each_skip(self):
        res = self._apply()
        self.assertEqual(res["skipped"]["merged_row"], len(_MERGED))
        self.assertEqual(res["copied"], 1 + len(_TOPS))
        self.assertEqual(_dest_rows(_PRICING, self.boq_name, 2), [6] + _TOPS)

    def test_no_layer_lands_on_a_merged_row_and_each_reports_its_merged_row_skips(self):
        res = self._apply(_ALL_LAYERS)
        merged_layer_rows = [r for r in _LAYER_ROWS if r in fx.MERGED_ROWS]  # 8, 16
        for key, doctype in (("categories", _ROW_CATEGORY), ("remarks", _REMARK),
                             ("colors", _COLOR), ("remark_dismissals", _DISMISSAL),
                             ("bcs_costs", _BCS)):
            with self.subTest(layer=key):
                outcome = res["layers"][key]
                self.assertEqual(outcome["merged_row"], len(merged_layer_rows))
                self.assertEqual(outcome["carried"], 1)
                self.assertEqual(outcome["ineligible"], 0)
                self.assertEqual(_dest_rows(doctype, self.boq_name, 2), [7])

    def test_the_layer_preview_counts_the_same_merged_row_skips(self):
        layers = self._plan()["layers"]
        for key in committed_carry.LAYER_KEYS:
            with self.subTest(layer=key):
                self.assertEqual(layers[key]["merged_row"], 2)
                self.assertEqual(layers[key]["carried"], 1)
