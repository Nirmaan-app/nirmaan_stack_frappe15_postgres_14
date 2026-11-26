"""Merged rows (spec #1773, ticket #1777): the historical pool never holds a merged row, so matching never offers one.

The BoQ is the shared fixture workbook, committed with merged rows 8 (top 7) and 16 (top 15) retyped as Line Items
(api/boq/test_rate_tools_merged_rows._CommittedFixture). Rows 7, 8, 15 and 16 are given a current combined rate here,
as an editor without #1775's lock would have let a merged row be priced. The pool reads every current committed sheet
(about a minute on a full dev DB), so it is read once for the class. The Cell Pricing rows go with the fixture BoQ:
the base class's purge_boq removes every record whose `boq` names it.
"""
import frappe

from nirmaan_stack.api.boq.test_rate_tools_merged_rows import _CommittedFixture
from nirmaan_stack.services.boq_parser.tests.fixtures import merged_items as fx
from nirmaan_stack.services.boq_rate_match import pool

_PRICED = {7: 100000, 8: 5000, 15: 900, 16: 300}


class TestPoolSkipsMergedRows(_CommittedFixture):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        for excel_row, rate in _PRICED.items():
            frappe.get_doc({
                "doctype": "BoQ Cell Pricing", "boq": cls.boq_name, "sheet_name": fx.SHEET_NAME,
                "excel_row": excel_row, "col_letter": "E", "committed_version": cls.cv, "pricing_version": 1,
                "rate_kind": "combined_rate", "rate": rate, "is_filled": 1, "is_current": 1,
                "priced_at": frappe.utils.now(),
            }).insert(ignore_permissions=True)
        frappe.db.commit()
        cls.corpus_rows = pool._corpus()[-1]

    def test_the_pool_holds_the_priced_top_rows_and_no_merged_row(self):
        rows = sorted(r["row"] for r in self.corpus_rows if r["boq"] == self.boq_name)
        self.assertEqual(rows, [7, 15])
