"""The merged-row patch (spec #1773, ticket #1778): old committed BoQs are marked once, at upgrade.

The shared fixture workbook `synthetic_merged_items.xlsx` (layout in
services/boq_parser/tests/fixtures/merged_items.py) is parsed with the merged-row rule switched
off, as every BoQ committed before #1774 was, and committed: its merged rows are unmarked and
carry the qty, rate and amount copied down from their merge's top. A value is then stored in
every layer a person writes, through that layer's own write. The patch runs on this BoQ only
(`mark_merged_rows(boqs=[...])`); expected values are read off the workbook's layout.
"""
import contextlib
import io
from unittest.mock import patch

import frappe

from nirmaan_stack.api.boq.wizard import bcs, commit_pipeline, pricing
from nirmaan_stack.api.boq.wizard.parse_run import _fetch_boq_file_to_tempfile
from nirmaan_stack.api.boq.wizard.test_merged_rows import _ParsedFixture
from nirmaan_stack.patches.v3_0.mark_merged_rows_on_committed_sheets import mark_merged_rows
from nirmaan_stack.services.boq_category import persist
from nirmaan_stack.services.boq_parser import reader
from nirmaan_stack.services.boq_parser.tests.fixtures import merged_items as fx

_MERGED = fx.MERGED_ROWS
_SHEET = fx.SHEET_NAME

# Every record a person enters on a committed sheet; the patch must leave each exactly as it was.
_PERSON_LAYERS = (
    "BoQ Cell Pricing", "BoQ Row BCS Rate", "BoQ Row Category", "BoQ Cell Remark",
    "BoQ Cell Color", "BoQ Cell Dismissal", "BoQ Cell Reconciliation Choice",
)


class _CommittedTheOldWay(_ParsedFixture):
    """The fixture parsed and committed with the merged-row rule off, then a value in every layer."""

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
        cls._store_values()
        frappe.db.commit()

    @classmethod
    def _node_name(cls, excel_row):
        return frappe.db.get_value(
            "BOQ Nodes", {"boq": cls.boq_name, "source_row_number": excel_row, "is_current": 1}, "name"
        )

    @classmethod
    def _store_values(cls):
        """A value in every layer on merged row 8, a colour on merged row 16, a rate on top row 7."""
        b, s, cv = cls.boq_name, _SHEET, cls.cv
        for row, rate in ((8, 95000.0), (7, 98000.0)):
            pricing._write_cell_price_record(cls._node_name(row), b, s, row, "E", cv, rate, None,
                                             "combined", "seeded")
        bcs.set_bcs_enabled(boq_name=b, sheet_name=s, committed_version=cv, enabled=1)
        bcs.save_row_bcs_rates(boq_name=b, sheet_name=s, excel_row=8, committed_version=cv, supply_rate=500)
        persist.write_row_categories(b, s, cv, "HVAC", [{"excel_row": 8, "final_category_id": "AHU"}])
        pricing.save_row_remark(boq_name=b, sheet_name=s, excel_row=8, committed_version=cv, remark="seeded")
        for row in (8, 16):
            pricing.save_cell_color(boq_name=b, sheet_name=s, excel_row=row, col_letter="E",
                                    committed_version=cv, color="yellow")
        pricing.save_cell_dismissal(boq_name=b, sheet_name=s, excel_row=8, committed_version=cv,
                                    flag_kind="needs_rate", dismissed=1)
        pricing.save_cell_reconciliation_choice(boq_name=b, sheet_name=s, excel_row=8, col_letter="F",
                                                committed_version=cv, choice="keep_document")

    def _nodes(self):
        return {
            n.source_row_number: n for n in frappe.get_all(
                "BOQ Nodes", filters={"boq": self.boq_name, "is_current": 1},
                fields=["name", "source_row_number", "merged_into_row", "qty", "combined_rate",
                        "total_amount", "modified"],
            )
        }

    def _person_records(self):
        return {
            doctype: sorted(
                (r.name, r.is_current, str(r.modified))
                for r in frappe.get_all(doctype, filters={"boq": self.boq_name},
                                        fields=["name", "is_current", "modified"])
            )
            for doctype in _PERSON_LAYERS
        }

    def _run(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            summary = mark_merged_rows(boqs=[self.boq_name])
        frappe.db.commit()
        return summary, out.getvalue()


class TestThePatchMarksOldCommittedSheets(_CommittedTheOldWay):
    """The patch runs once in setUpClass; each test reads what it left."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.person_before = cls._person_records(cls)
        cls.summary, cls.printed = cls._run(cls)

    def test_it_marks_exactly_the_merged_rows_with_their_top_row(self):
        nodes = self._nodes()
        self.assertEqual({row: n.merged_into_row for row, n in nodes.items() if n.merged_into_row}, _MERGED)

    def test_it_blanks_the_copied_qty_rate_and_amount_on_merged_rows_only(self):
        nodes = self._nodes()
        for excel_row in _MERGED:
            with self.subTest(row=excel_row):
                n = nodes[excel_row]
                self.assertEqual((n.qty, n.combined_rate, n.total_amount), (0, 0, 0))
        area_qty = frappe.get_all("BOQ Node Qty By Area", filters={"parent": nodes[16].name}, pluck="qty")
        self.assertFalse(any(area_qty), "row 16's per-area qty copied from row 15")
        # The tops keep the figures the workbook gives them (merged_items.py).
        self.assertEqual((nodes[7].qty, nodes[7].combined_rate, nodes[7].total_amount), (1, 100000, 100000))
        self.assertEqual((nodes[9].qty, nodes[9].combined_rate, nodes[9].total_amount), (3, 25000, 75000))

    def test_no_record_a_person_entered_is_changed_or_removed(self):
        self.assertEqual(self._person_records(), self.person_before)

    def test_a_second_run_changes_nothing(self):
        nodes_before = self._nodes()
        summary, _ = self._run()
        self.assertEqual(self._nodes(), nodes_before)
        self.assertEqual(self._person_records(), self.person_before)
        self.assertEqual(summary["marked"], [])

    def test_it_reports_what_it_marked(self):
        self.assertEqual(self.summary["marked"], [(self.boq_name, _SHEET, len(_MERGED))])
        self.assertIn(self.boq_name, self.printed)


class TestThePatchSkipsWhatItCannotRead(_CommittedTheOldWay):
    """Each test changes the BoQ so it cannot be read, runs the patch, and puts the BoQ back."""

    def _with_boq_fields(self, values):
        before = frappe.db.get_value("BOQs", self.boq_name, list(values), as_dict=True)
        frappe.db.set_value("BOQs", self.boq_name, values, update_modified=False)
        frappe.db.commit()
        self.addCleanup(self._restore, before)

    def _restore(self, before):
        frappe.db.rollback()
        frappe.db.set_value("BOQs", self.boq_name, dict(before), update_modified=False)
        frappe.db.commit()

    def _assert_unmarked(self):
        nodes = self._nodes()
        self.assertEqual({r: nodes[r].merged_into_row for r in _MERGED}, {r: 0 for r in _MERGED})
        self.assertEqual(nodes[8].combined_rate, 100000, "the copied rate is left as it was")

    def test_an_unreadable_workbook_is_skipped_and_logged_and_does_not_fail(self):
        self._with_boq_fields({"source_file_url": "/no/such/workbook.xlsx"})
        summary, printed = self._run()
        self.assertEqual([(b, s) for b, s, _ in summary["skipped"]], [(self.boq_name, _SHEET)])
        self.assertIn(self.boq_name, printed)
        self.assertIn(_SHEET, printed)
        self._assert_unmarked()

    def test_a_template_origin_boq_is_skipped_and_logged(self):
        self._with_boq_fields({"origin": "template"})
        summary, printed = self._run()
        self.assertEqual([(b, s) for b, s, _ in summary["skipped"]], [(self.boq_name, _SHEET)])
        self.assertIn("template", printed)
        self._assert_unmarked()
