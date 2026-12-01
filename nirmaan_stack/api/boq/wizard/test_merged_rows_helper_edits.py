"""PR #1803 x spec #1773: a saved helper edit (BCS-4, `helper_edits`) is a per-row input, so a merged row refuses it.

Spec #1773 has the server refuse every per-row save on a merged row and name its top row; a clear is refused too, so
nothing a merged row holds can change from it (`pricing._guard_not_merged_row`). PR #1803's helper-edit save and clear
were written before merged rows existed. The fixture is develop's committed `synthetic_merged_items.xlsx`
(`_CommittedFixture`): merged rows 8 (top 7), 10 and 11 (top 9), 16 (top 15).
"""
import frappe

from nirmaan_stack.api.boq.wizard.helper_edits import (
    clear_row_helper_edits,
    get_row_helper_edits,
    save_row_helper_edit,
)
from nirmaan_stack.api.boq.wizard.test_merged_rows import _CommittedFixture
from nirmaan_stack.services.boq_parser.tests.fixtures import merged_items as fx

_EDIT = "BoQ Row Helper Edit"


class TestMergedRowHelperEdits(_CommittedFixture):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.cv = frappe.db.get_value(
            "BoQ Sheet", {"boq": cls.boq_name, "sheet_name": fx.SHEET_NAME, "is_current": 1},
            "commit_version",
        )

    def setUp(self):
        frappe.db.delete(_EDIT, {"boq": self.boq_name})
        frappe.db.delete("BoQ Sheet Pricing Lock", {"boq": self.boq_name})
        frappe.db.commit()

    def _common(self, excel_row):
        return dict(boq_name=self.boq_name, sheet_name=fx.SHEET_NAME, excel_row=excel_row, committed_version=self.cv)

    def _save(self, excel_row):
        return save_row_helper_edit(**self._common(excel_row), attr_id="curve", value="D", from_kind="supply")

    def _saved_rows(self):
        return sorted(get_row_helper_edits(boq_name=self.boq_name, sheet_name=fx.SHEET_NAME,
                                           committed_version=self.cv)["rows"])

    def test_a_helper_edit_on_a_merged_row_is_refused_and_names_the_top_row(self):
        for excel_row, top in fx.MERGED_ROWS.items():
            with self.subTest(row=excel_row):
                with self.assertRaises(frappe.ValidationError) as ctx:
                    self._save(excel_row)
                self.assertIn(f"row {top}", str(ctx.exception))
        self.assertEqual(frappe.get_all(_EDIT, filters={"boq": self.boq_name}, pluck="name"), [])

    def test_a_clear_on_a_merged_row_is_refused(self):
        for excel_row, top in fx.MERGED_ROWS.items():
            with self.subTest(row=excel_row):
                with self.assertRaises(frappe.ValidationError) as ctx:
                    clear_row_helper_edits(**self._common(excel_row))
                self.assertIn(f"row {top}", str(ctx.exception))

    def test_the_top_rows_still_take_a_helper_edit(self):
        for top in sorted(set(fx.MERGED_ROWS.values())):
            with self.subTest(row=top):
                self.assertTrue(self._save(top)["ok"])
        self.assertEqual(self._saved_rows(), [7, 9, 15])
