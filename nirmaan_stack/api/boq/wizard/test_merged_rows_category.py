"""Merged rows take no category (spec #1773, ticket #1780).

The fixture workbook `synthetic_merged_items.xlsx` is parsed and committed once (the shared
`_CommittedFixture`). Merged rows: 8 (top 7), 10 and 11 (top 9), 16 (top 15).
"""
import frappe

from nirmaan_stack.api.boq.wizard.classify import set_row_category
from nirmaan_stack.api.boq.wizard.test_merged_rows import _CommittedFixture
from nirmaan_stack.services.boq_parser.tests.fixtures import merged_items as fx

_CATEGORY = "db_switchgear"


class TestMergedRowCategory(_CommittedFixture):

    def setUp(self):
        frappe.db.delete("BoQ Row Category", {"boq": self.boq_name})
        frappe.db.commit()

    def _categories(self):
        return frappe.get_all(
            "BoQ Row Category", filters={"boq": self.boq_name, "is_current": 1}, pluck="excel_row"
        )

    def test_the_category_save_refuses_a_merged_row_and_names_its_top_row(self):
        for excel_row, top in fx.MERGED_ROWS.items():
            with self.subTest(row=excel_row):
                with self.assertRaises(frappe.ValidationError) as ctx:
                    set_row_category(boq=self.boq_name, sheet_name=fx.SHEET_NAME,
                                     excel_row=excel_row, human_category_id=_CATEGORY)
                self.assertIn(f"row {top}", str(ctx.exception))
        self.assertEqual(self._categories(), [])

    def test_the_top_row_takes_its_category(self):
        for top in sorted(set(fx.MERGED_ROWS.values())):
            with self.subTest(row=top):
                res = set_row_category(boq=self.boq_name, sheet_name=fx.SHEET_NAME,
                                       excel_row=top, human_category_id=_CATEGORY)
                self.assertEqual(res["effective_category_id"], _CATEGORY)
        self.assertEqual(sorted(self._categories()), [7, 9, 15])
