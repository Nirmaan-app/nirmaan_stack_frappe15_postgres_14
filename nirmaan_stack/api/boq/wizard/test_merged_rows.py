"""Merged rows (spec #1773, ticket #1774): Seam 1, the BoQ wizard's API end to end.

Every test parses the shared fixture workbook `synthetic_merged_items.xlsx` (layout in
services/boq_parser/tests/fixtures/merged_items.py) through the parse worker, and some commit it.
Expected values are read off the workbook's layout, never from a run of the code.
"""
import json

import frappe
from frappe.tests.utils import FrappeTestCase

from nirmaan_stack.api.boq.wizard.parse_run import _run_parse_worker
from nirmaan_stack.services.boq_fixture_teardown import fixture_boq_name, purge_boq
from nirmaan_stack.services.boq_parser.tests.fixtures import merged_items as fx

# Excel row -> the top row it is merged into, read off the fixture's merges.
_MERGED = {8: 7, 10: 9, 11: 9, 16: 15}


class TestMergedRowsAtParse(FrappeTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        fx.build()
        proj = frappe.new_doc("Projects")
        proj.project_name = f"TEST_MERGED_ROWS_{frappe.generate_hash(length=6)}"
        proj.project_start_date = frappe.utils.now()[:19]
        proj.project_end_date = frappe.utils.add_to_date(frappe.utils.now()[:19], years=1)[:19]
        proj.project_scopes = {"scopes": []}
        proj.insert(ignore_permissions=True)
        cls.project = proj.name
        boq = frappe.new_doc("BOQs")
        boq.project = cls.project
        boq.boq_name = f"Merged Rows {frappe.generate_hash(length=6)}"
        boq.tax_treatment = "Pre-tax"
        boq.source_file_url = str(fx.FIXTURE_PATH)
        boq.append("sheet_drafts", {
            "sheet_name": fx.SHEET_NAME, "sheet_order": 1,
            "wizard_status": "Config Done", "sheet_config": json.dumps(fx.SHEET_CONFIG),
        })
        boq.insert(set_name=fixture_boq_name("MERGED_ROWS"), ignore_permissions=True)
        cls.boq_name = boq.name
        frappe.db.commit()
        _run_parse_worker(cls.boq_name)

    @classmethod
    def tearDownClass(cls):
        frappe.db.delete("BoQ Review Row", {"boq": cls.boq_name})
        purge_boq(cls.boq_name)
        frappe.delete_doc("Projects", cls.project, force=True, ignore_permissions=True)
        frappe.db.commit()
        super().tearDownClass()

    def _review_rows(self):
        rows = frappe.get_all(
            "BoQ Review Row",
            filters={"boq": self.boq_name, "sheet_name": fx.SHEET_NAME},
            fields=["*"],
        )
        return {r.source_row_number: r for r in rows}

    def test_merged_rows_carry_no_qty_rate_or_amount(self):
        rows = self._review_rows()
        for excel_row in _MERGED:
            r = rows[excel_row]
            with self.subTest(row=excel_row):
                self.assertFalse(r.qty_total, "qty copied down from the merge's top")
                self.assertFalse(r.rate_combined, "rate copied down from the merge's top")
                self.assertFalse(r.amount_total, "amount copied down from the merge's top")
                self.assertFalse(frappe.parse_json(r.qty_by_area or "{}"),
                                 "per-area qty copied down from the merge's top")
