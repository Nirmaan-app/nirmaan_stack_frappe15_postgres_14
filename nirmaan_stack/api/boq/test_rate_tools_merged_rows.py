"""Merged rows (spec #1773, ticket #1777): rate suggestions and rate matching never offer or target a merged row.

The BoQ is the shared fixture workbook `synthetic_merged_items.xlsx` (layout in
services/boq_parser/tests/fixtures/merged_items.py), parsed and committed through the wizard. Its merged rows are 8
(top 7), 10 and 11 (top 9) and 16 (top 15). The parser types a description-only merged row `Other`, which is already
not rate-editable; the case this ticket guards is a merged row that is rate-editable all the same. Here the reviewer
classifies rows 8 and 16 as Line Items before the commit (as one would a merged row with its own Sl No), so only the
merged-row rule keeps them out. Expected rows are read off the workbook's layout, never from a run of the code.
"""
import uuid
from unittest import mock
from unittest.mock import patch

import frappe

from nirmaan_stack.api.boq import rate_master
from nirmaan_stack.api.boq.wizard import commit_pipeline
from nirmaan_stack.api.boq.wizard.parse_run import _fetch_boq_file_to_tempfile
from nirmaan_stack.api.boq.wizard.test_merged_rows import _ParsedFixture
from nirmaan_stack.services.boq_parser.tests.fixtures import merged_items as fx
from nirmaan_stack.services.boq_rate_master import extraction
from nirmaan_stack.services.boq_rate_match import cards

# Rows 8 and 16 are merged rows the reviewer classed as Line Items (see the module docstring).
_RETYPED_MERGED = (8, 16)
# The fixture's Line Items (6, 7, 9, 12-15, 17) plus the two retyped merged rows: every row a category is filed for.
_FILED = (6, 7, 8, 9, 12, 13, 14, 15, 16, 17)
# The rows a rate tool may offer or target: the filed rows minus the merged rows.
_RATE_TOOL_ROWS = [6, 7, 9, 12, 13, 14, 15, 17]
# `earthing` is an eligible live config (non-empty pipelines and definitions), as test_rate_suggest.test_01 uses it.
_CATEGORY, _DISCIPLINE = "earthing", "Electrical"


class _CommittedFixture(_ParsedFixture):
    """The fixture BoQ committed with rows 8 and 16 retyped as Line Items, and a category filed for every
    rate-editable row. Shared by the pool test (services/boq_rate_match/test_pool_merged_rows.py)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        for excel_row in _RETYPED_MERGED:
            frappe.db.set_value("BoQ Review Row", {"boq": cls.boq_name, "source_row_number": excel_row},
                                "human_classification", "line_item")
        draft = frappe.get_all("BoQ Sheet Draft", filters={"parent": cls.boq_name}, pluck="name")[0]
        frappe.db.set_value("BoQ Sheet Draft", draft, "wizard_status", "Finalized")
        frappe.db.commit()
        with patch.object(commit_pipeline, "_fetch_boq_file_to_tempfile",
                          side_effect=_fetch_boq_file_to_tempfile):
            result = commit_pipeline.commit_boq(cls.boq_name, [fx.SHEET_NAME])
        assert result["failed"] == [], result
        cls.cv = result["committed"][0]["commit_version"]
        for excel_row in _FILED:
            frappe.get_doc({
                "doctype": "BoQ Row Category", "boq": cls.boq_name, "sheet_name": fx.SHEET_NAME,
                "excel_row": excel_row, "committed_version": cls.cv, "discipline": _DISCIPLINE, "is_current": 1,
                "rule_category_id": _CATEGORY, "ai_category_id": _CATEGORY, "ai_confidence": 0.9,
                "final_category_id": _CATEGORY, "routing": "Auto-accepted", "routing_reason": "consensus",
                "description": "committed line", "prompt_version": "v1.3", "model": "test-model",
            }).insert(ignore_permissions=True)
        frappe.db.commit()

    @classmethod
    def tearDownClass(cls):
        frappe.db.rollback()
        try:
            frappe.db.delete("BoQ Row Category", {"boq": cls.boq_name})
            frappe.db.commit()
        except Exception:  # noqa: BLE001 -- the base class's purge still runs and reports its own scopes
            frappe.db.rollback()
            raise
        finally:
            super().tearDownClass()


class TestRateToolsSkipMergedRows(_CommittedFixture):

    def test_the_fixture_makes_the_retyped_merged_rows_line_items(self):
        types = dict(frappe.get_all("BOQ Nodes", filters={"boq": self.boq_name, "is_current": 1,
                                                          "source_row_number": ["in", list(_RETYPED_MERGED)]},
                                    fields=["source_row_number", "node_type"], as_list=True))
        self.assertEqual(types, {8: "Line Item", 16: "Line Item"})

    def test_the_suggestion_population_leaves_out_merged_rows(self):
        cv, rows = extraction.assemble_population(self.boq_name, fx.SHEET_NAME)
        self.assertEqual(cv, self.cv)
        self.assertEqual(sorted(r["excel_row"] for r in rows), _RATE_TOOL_ROWS)

    def test_rate_matching_cards_no_merged_row(self):
        _cv, items, _missing = cards.sheet_items(self.boq_name, fx.SHEET_NAME)
        self.assertEqual([er for er, _item in items], _RATE_TOOL_ROWS)

    def _start_selected(self, only_rows):
        with mock.patch("nirmaan_stack.api.boq.wizard.pricing._sheet_formulas_complete", return_value=True), \
             mock.patch("nirmaan_stack.api.boq.wizard.pricing._categories_gate_ok", return_value=True), \
             mock.patch("nirmaan_stack.api.boq.wizard.ai_settings.get_boq_ai_settings",
                        return_value={"enabled": True}), \
             mock.patch("nirmaan_stack.api.boq.wizard.ai_settings.get_boq_ai_api_key", return_value="k"), \
             mock.patch.object(rate_master.background_ops, "start") as queued:
            try:
                rate_master.start_suggest(boq=self.boq_name, sheet_name=fx.SHEET_NAME, only_rows=only_rows,
                                          op_id=str(uuid.uuid4()))
            finally:
                frappe.cache().delete_value(rate_master._s_marker_key(self.boq_name, fx.SHEET_NAME))
        return queued

    def test_a_selected_run_naming_a_merged_row_is_refused_and_names_its_top_row(self):
        with self.assertRaises(frappe.ValidationError) as ctx:
            self._start_selected([7, 8])
        message = str(ctx.exception)
        self.assertIn("Row 8 is merged with row 7 in the client's file", message)
        self.assertIn("Price it on row 7", message)

    def test_a_selected_run_naming_several_merged_rows_names_each(self):
        with self.assertRaises(frappe.ValidationError) as ctx:
            self._start_selected([8, 16])
        message = str(ctx.exception)
        self.assertIn("Row 8 is merged with row 7", message)
        self.assertIn("Row 16 is merged with row 15", message)

    def test_a_selected_run_of_top_rows_only_is_queued(self):
        queued = self._start_selected([7, 15])
        self.assertEqual(queued.call_args.kwargs["only_rows"], [7, 15])
