"""Merged rows in the pricing editor (spec #1773, ticket #1775): the rate lock, at the API.

The fixture workbook `synthetic_merged_items.xlsx` is parsed and committed once (the shared
`_CommittedFixture`), its amount column gets a formula and its rows a category, so every other
gate of `save_cell_price` is open and only the merged-row rule decides. Merged rows: 8 (top 7),
10 and 11 (top 9), 16 (top 15); the rate column is E.
"""
import json

import frappe

from nirmaan_stack.api.boq.wizard.pricing import (
    get_priced_rows,
    save_amount_formula,
    save_cell_price,
)
from nirmaan_stack.api.boq.wizard.test_merged_rows import _CommittedFixture
from nirmaan_stack.services.boq_category import persist
from nirmaan_stack.services.boq_parser.tests.fixtures import merged_items as fx

_RATE_COL = "E"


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
        blanks = persist.blank_category_eligible_rows(
            cls.boq_name, fx.SHEET_NAME, cls.cv, population="eligible"
        )
        if blanks:
            persist.write_row_categories(cls.boq_name, fx.SHEET_NAME, cls.cv, "Electrical", [
                {"excel_row": b["excel_row"], "rule_category_id": "", "ai_category_id": "",
                 "final_category_id": "db_switchgear", "routing": "Auto-accepted"}
                for b in blanks
            ])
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
