"""Merged rows in the pricing editor (spec #1773, ticket #1775): the rate lock, at the API.

The fixture workbook `synthetic_merged_items.xlsx` is parsed and committed once (the shared
`_CommittedFixture`), its amount column gets a formula and its rows a category, so every other
gate of `save_cell_price` is open and only the merged-row rule decides. Merged rows: 8 (top 7),
10 and 11 (top 9), 16 (top 15); the rate column is E.
"""
import json

import frappe

from nirmaan_stack.api.boq.wizard.bcs import (
    confirm_bcs_columns,
    save_row_bcs_rates,
    set_bcs_enabled,
)
from nirmaan_stack.api.boq.wizard.pricing import (
    get_priced_rows,
    save_amount_formula,
    save_cell_color,
    save_cell_dismissal,
    save_cell_price,
    save_cell_reconciliation_choice,
    save_row_remark,
)
from nirmaan_stack.api.boq.wizard.test_merged_rows import _CommittedFixture
from nirmaan_stack.api.boq.wizard.test_pricing import _categorise_fixture_eligible_rows
from nirmaan_stack.services.boq_parser.tests.fixtures import merged_items as fx

_RATE_COL = "E"
# Where the five other per-row inputs (#1781) are stored.
_INPUT_DOCTYPES = ("BoQ Row BCS Rate", "BoQ Cell Remark", "BoQ Cell Color", "BoQ Cell Dismissal",
                   "BoQ Cell Reconciliation Choice")


class TestMergedRowRateLock(_CommittedFixture):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.cv = frappe.db.get_value(
            "BoQ Sheet", {"boq": cls.boq_name, "sheet_name": fx.SHEET_NAME, "is_current": 1},
            "commit_version",
        )
        save_amount_formula(
            boq_name=cls.boq_name, sheet_name=fx.SHEET_NAME, committed_version=cls.cv,
            target_value_field="amount_total", target_value_key=None, target_rate_subkey=None,
            formula=json.dumps({"ref": {"value_field": "qty_total", "value_key": None,
                                        "rate_subkey": None}}),
        )
        _categorise_fixture_eligible_rows(cls.boq_name, fx.SHEET_NAME, cls.cv)
        frappe.db.commit()

    def setUp(self):
        frappe.db.delete("BoQ Cell Pricing", {"boq": self.boq_name})
        frappe.db.delete("BoQ Sheet Pricing Lock", {"boq": self.boq_name})
        frappe.db.commit()

    def _save(self, excel_row, allow_non_priceable=None):
        return save_cell_price(
            boq_name=self.boq_name, sheet_name=fx.SHEET_NAME, excel_row=excel_row,
            col_letter=_RATE_COL, committed_version=self.cv, rate=1234,
            allow_non_priceable=allow_non_priceable,
        )

    def _prices(self):
        return frappe.get_all("BoQ Cell Pricing", filters={"boq": self.boq_name}, pluck="excel_row")

    def test_a_rate_on_a_merged_row_is_refused_and_names_the_top_row(self):
        for excel_row, top in fx.MERGED_ROWS.items():
            with self.subTest(row=excel_row):
                with self.assertRaises(frappe.ValidationError) as ctx:
                    self._save(excel_row)
                self.assertIn(f"row {top}", str(ctx.exception))
        self.assertEqual(self._prices(), [])

    def test_price_any_row_does_not_unlock_a_merged_row(self):
        for excel_row, top in fx.MERGED_ROWS.items():
            with self.subTest(row=excel_row):
                with self.assertRaises(frappe.ValidationError) as ctx:
                    self._save(excel_row, allow_non_priceable=1)
                self.assertIn(f"row {top}", str(ctx.exception))
        self.assertEqual(self._prices(), [])

    def test_the_top_row_takes_its_rate(self):
        for top in sorted(set(fx.MERGED_ROWS.values())):
            with self.subTest(row=top):
                self.assertTrue(self._save(top)["ok"])
        self.assertEqual(sorted(self._prices()), [7, 9, 15])

    def test_the_grid_rows_name_each_merged_rows_top(self):
        rows = get_priced_rows(self.boq_name, fx.SHEET_NAME)["rows"]
        marks = {r["source_row_number"]: r["merged_into_row"]
                 for r in rows if r.get("merged_into_row")}
        self.assertEqual(marks, fx.MERGED_ROWS)


class TestMergedRowInputsRefused(_CommittedFixture):
    """Ticket #1781: the five other per-row saves refuse a merged row and name its top row.

    The BCS save is driven with BCS set up (the only gate it has beside the sheet lock), and the
    other four have no gate a merged row could fail, so the refusal can only be the merged-row
    rule. The top rows still take every one of them."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.cv = frappe.db.get_value(
            "BoQ Sheet", {"boq": cls.boq_name, "sheet_name": fx.SHEET_NAME, "is_current": 1},
            "commit_version",
        )
        set_bcs_enabled(boq_name=cls.boq_name, sheet_name=fx.SHEET_NAME,
                        committed_version=cls.cv, enabled=1)
        confirm_bcs_columns(boq_name=cls.boq_name, sheet_name=fx.SHEET_NAME,
                            committed_version=cls.cv, qty_cols=json.dumps(["D"]),
                            amount_cols=json.dumps(["F"]))
        frappe.db.commit()

    def setUp(self):
        for doctype in _INPUT_DOCTYPES + ("BoQ Sheet Pricing Lock",):
            frappe.db.delete(doctype, {"boq": self.boq_name})
        frappe.db.commit()

    def _saves(self, excel_row):
        common = dict(boq_name=self.boq_name, sheet_name=fx.SHEET_NAME, excel_row=excel_row,
                      committed_version=self.cv)
        return {
            "bcs cost": lambda: save_row_bcs_rates(**common, combined_rate=500),
            "remark": lambda: save_row_remark(**common, remark="Check with site"),
            "colour": lambda: save_cell_color(**common, col_letter=_RATE_COL, color="yellow"),
            "looks ok": lambda: save_cell_dismissal(**common, flag_kind="needs_rate", dismissed=1),
            "document or formula": lambda: save_cell_reconciliation_choice(
                **common, col_letter="F", choice="take_formula"),
        }

    def _stored(self):
        return {doctype: frappe.get_all(doctype, filters={"boq": self.boq_name}, pluck="excel_row")
                for doctype in _INPUT_DOCTYPES}

    def test_each_save_refuses_a_merged_row_and_names_the_top_row(self):
        for excel_row, top in fx.MERGED_ROWS.items():
            for what, save in self._saves(excel_row).items():
                with self.subTest(row=excel_row, save=what):
                    with self.assertRaises(frappe.ValidationError) as ctx:
                        save()
                    self.assertIn(f"row {top}", str(ctx.exception))
        self.assertEqual(self._stored(), {doctype: [] for doctype in _INPUT_DOCTYPES})

    def test_each_save_still_lands_on_a_top_row(self):
        for top in sorted(set(fx.MERGED_ROWS.values())):
            for what, save in self._saves(top).items():
                with self.subTest(row=top, save=what):
                    self.assertTrue(save()["ok"])
        self.assertEqual({d: sorted(rows) for d, rows in self._stored().items()},
                         {doctype: [7, 9, 15] for doctype in _INPUT_DOCTYPES})
