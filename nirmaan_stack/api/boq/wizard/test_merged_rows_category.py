"""Merged rows take no category (spec #1773, ticket #1780).

The fixture workbook `synthetic_merged_items.xlsx` is parsed and committed once (the shared
`_CommittedFixture`). Merged rows: 8 (top 7), 10 and 11 (top 9), 16 (top 15).
"""
import json

import frappe

from nirmaan_stack.api.boq.wizard.classify import (
    freeze_classification,
    get_freeze_summary,
    set_row_category,
)
from nirmaan_stack.api.boq.wizard.pricing import (
    get_priced_rows,
    save_amount_formula,
    save_cell_price,
)
from nirmaan_stack.api.boq.wizard.test_merged_rows import _CommittedFixture
from nirmaan_stack.services.boq_category import orchestrator, persist
from nirmaan_stack.services.boq_parser.tests.fixtures import merged_items as fx

_CATEGORY = "db_switchgear"
_AI_SETTINGS = "BOQ Upload Review AI Settings"
# Merged rows the count tests retype from the parser's note to an eligible type (see setUpClass).
_RETYPED = {8: "Line Item", 10: "Preamble"}


def _classify_with_ai_off(boq_name):
    """A whole-sheet classify run with the AI voter off, so no outside call is made."""
    enabled = frappe.db.get_single_value(_AI_SETTINGS, "enabled")
    frappe.db.set_single_value(_AI_SETTINGS, "enabled", 0)
    try:
        return orchestrator.classify_sheet_rows(boq_name, fx.SHEET_NAME, "Electrical")
    finally:
        frappe.db.set_single_value(_AI_SETTINGS, "enabled", enabled)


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

    def test_a_classify_run_skips_merged_rows_under_their_own_reason(self):
        summary = _classify_with_ai_off(self.boq_name)
        self.assertEqual(summary["skipped_by_reason"].get("merged"), len(fx.MERGED_ROWS))
        classified = set(self._categories())
        self.assertEqual(classified & set(fx.MERGED_ROWS), set())
        self.assertEqual(summary["eligible_classified"], len(classified))
        self.assertEqual(summary["skipped_total"], sum(summary["skipped_by_reason"].values()))


class TestMergedRowCategoryCounts(_CommittedFixture):
    """The gate, the freeze summary and the grid's count leave merged rows out, as one number."""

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
        # The parser types the fixture's merged rows as notes, which no category surface counts. A
        # merge over rows that each carry their own number parses them as items, so two merged rows
        # are retyped here to put merged rows in the eligible set. Test setup only: no hook reads
        # node_type on a set_value.
        for excel_row, node_type in _RETYPED.items():
            frappe.db.set_value(
                "BOQ Nodes",
                {"boq": cls.boq_name, "is_current": 1, "source_row_number": excel_row},
                "node_type", node_type,
            )
        cls.eligible = sorted(frappe.get_all(
            "BOQ Nodes",
            filters={"boq": cls.boq_name, "is_current": 1,
                     "node_type": ["in", ["Line Item", "Preamble"]]},
            pluck="source_row_number",
        ))
        frappe.db.commit()

    def setUp(self):
        frappe.db.delete("BoQ Row Category", {"boq": self.boq_name})
        frappe.db.delete("BoQ Category Truth Snapshot", {"boq": self.boq_name})
        frappe.db.delete("BoQ Cell Pricing", {"boq": self.boq_name})
        frappe.db.delete("BoQ Sheet Pricing Lock", {"boq": self.boq_name})
        frappe.db.set_value("BoQ Sheet", {"boq": self.boq_name, "is_current": 1},
                            {"classification_frozen": 0, "frozen_by": None, "frozen_at": None},
                            update_modified=False)
        frappe.db.commit()

    def _categorise(self, excel_rows):
        persist.write_row_categories(self.boq_name, fx.SHEET_NAME, self.cv, "Electrical", [
            {"excel_row": r, "rule_category_id": "", "ai_category_id": "",
             "final_category_id": _CATEGORY, "routing": "Auto-accepted"}
            for r in excel_rows
        ])
        frappe.db.commit()

    def _counts(self):
        summary = get_freeze_summary(boq_name=self.boq_name, sheet_name=fx.SHEET_NAME)
        priced = get_priced_rows(self.boq_name, fx.SHEET_NAME)
        return (
            summary["uncategorised_preambles"] + summary["uncategorised_line_items"],
            priced["eligible_blank_category_count"],
        )

    def test_the_fixture_has_merged_rows_of_an_eligible_type(self):
        # Guards the tests below: they prove nothing if no merged row is in the eligible set.
        self.assertEqual(set(fx.MERGED_ROWS) & set(self.eligible), set(_RETYPED))

    def test_the_freeze_summary_and_the_grid_count_leave_merged_rows_out(self):
        not_merged = [r for r in self.eligible if r not in fx.MERGED_ROWS]
        self.assertEqual(self._counts(), (len(not_merged), len(not_merged)))
        self._categorise(not_merged[:2])
        self.assertEqual(self._counts(), (len(not_merged) - 2, len(not_merged) - 2))

    def test_the_gate_opens_with_every_non_merged_row_categorised(self):
        self._categorise([r for r in self.eligible if r not in fx.MERGED_ROWS])
        self.assertEqual(self._counts(), (0, 0))
        self.assertTrue(get_priced_rows(self.boq_name, fx.SHEET_NAME)["categories_complete"])
        res = save_cell_price(
            boq_name=self.boq_name, sheet_name=fx.SHEET_NAME, excel_row=7, col_letter="E",
            committed_version=self.cv, rate=1234,
        )
        self.assertTrue(res["ok"])

    def test_a_classify_run_classifies_no_merged_row_of_an_item_type(self):
        summary = _classify_with_ai_off(self.boq_name)
        self.assertEqual(summary["skipped_by_reason"].get("merged"), len(fx.MERGED_ROWS))
        classified = frappe.get_all(
            "BoQ Row Category", filters={"boq": self.boq_name, "is_current": 1}, pluck="excel_row"
        )
        self.assertEqual(sorted(classified), [r for r in self.eligible if r not in fx.MERGED_ROWS])

    def test_the_freeze_stamps_no_category_on_merged_rows(self):
        # A category stored on a merged row before #1780 stays where it is, unused (#1778 re-scans).
        self._categorise(self.eligible)
        res = freeze_classification(boq_name=self.boq_name, sheet_name=fx.SHEET_NAME)
        not_merged = [r for r in self.eligible if r not in fx.MERGED_ROWS]
        self.assertEqual(res["snapshots_banked"], len(not_merged))
        stamped = frappe.get_all(
            "BoQ Row Category",
            filters={"boq": self.boq_name, "is_current": 1, "human_category_id": ["is", "set"]},
            pluck="excel_row",
        )
        self.assertEqual(sorted(stamped), not_merged)
        banked = frappe.get_all("BoQ Category Truth Snapshot", filters={"boq": self.boq_name},
                                pluck="excel_row")
        self.assertEqual(sorted(banked), not_merged)
