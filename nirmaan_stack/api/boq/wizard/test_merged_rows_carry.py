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
from nirmaan_stack.api.boq.wizard.cross_boq_carry import (
    apply_sheet_carry,
    get_cross_boq_carry_plan,
)
from nirmaan_stack.api.boq.wizard.parse_run import _fetch_boq_file_to_tempfile, _run_parse_worker
from nirmaan_stack.api.boq.wizard.pricing import (
    apply_copy_forward,
    get_copy_forward_plan,
    save_amount_formula,
)
from nirmaan_stack.api.boq.wizard.test_merged_rows import _CommittedFixture
from nirmaan_stack.services.boq_category import persist
from nirmaan_stack.services.boq_fixture_teardown import fixture_boq_name, purge_boq
from nirmaan_stack.services.boq_parser.tests.fixtures import merged_items as fx
from nirmaan_stack.services.boq_revision.carry import COPIED

_RATE_COL = "E"
_MERGED = sorted(fx.MERGED_ROWS)            # 8, 10, 11, 16
_TOPS = sorted(set(fx.MERGED_ROWS.values()))  # 7, 9, 15
_PRICED_ROWS = [6] + _TOPS + _MERGED        # a plain row, every top row, every merged row
_LAYER_ROWS = (7, 8, 16)                    # one top row and two merged rows carry every layer
_MERGED_LAYER_ROWS = [r for r in _LAYER_ROWS if r in fx.MERGED_ROWS]  # 8, 16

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

    def test_each_merged_row_skip_names_its_top_row(self):
        """Owner, 2026-11-27: the reason names the row that carries the rate, like the
        "Merged into row N" pill. Row 11's top is row 9, not the row above it."""
        rows = {r["excel_row"]: r for r in self._plan()["plan"] if r["outcome"] == 1}
        for row, top in fx.MERGED_ROWS.items():
            with self.subTest(row=row):
                self.assertEqual(rows[row]["merged_into_row"], top)
                self.assertEqual(rows[row]["reason"],
                                 f"Merged into row {top} in the current version -- not copied.")

    def test_apply_writes_no_rate_on_a_merged_row_and_counts_each_skip(self):
        res = self._apply()
        self.assertEqual(res["skipped"]["merged_row"], len(_MERGED))
        self.assertEqual(res["copied"], 1 + len(_TOPS))
        self.assertEqual(_dest_rows(_PRICING, self.boq_name, 2), [6] + _TOPS)

    def test_no_layer_lands_on_a_merged_row_and_each_reports_its_merged_row_skips(self):
        res = self._apply(_ALL_LAYERS)
        for key, doctype in (("categories", _ROW_CATEGORY), ("remarks", _REMARK),
                             ("colors", _COLOR), ("remark_dismissals", _DISMISSAL),
                             ("bcs_costs", _BCS)):
            with self.subTest(layer=key):
                outcome = res["layers"][key]
                self.assertEqual(outcome["merged_row"], len(_MERGED_LAYER_ROWS))
                self.assertEqual(outcome["carried"], 1)
                self.assertEqual(outcome["ineligible"], 0)
                self.assertEqual(_dest_rows(doctype, self.boq_name, 2), [7])

    def test_the_layer_preview_counts_the_same_merged_row_skips(self):
        layers = self._plan()["layers"]
        for key in committed_carry.LAYER_KEYS:
            with self.subTest(layer=key):
                self.assertEqual(layers[key]["merged_row"], len(_MERGED_LAYER_ROWS))
                self.assertEqual(layers[key]["carried"], 1)


class TestRevisionCarrySkipsMergedRows(_CommittedFixture):
    """A revision of the fixture BoQ, parsed from the same workbook and committed.

    The ORIGINAL's merged-row marks are cleared after its commit: the original stands for a BoQ
    committed before the merged-row lock, which holds rates and layers on rows the revision's own
    parse now finds merged. So every mark the revision has came from its own workbook."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()  # the original, committed at v1
        original_nodes = frappe.get_all(
            "BOQ Nodes", filters={"boq": cls.boq_name, "merged_into_row": [">", 0]}, pluck="name")
        # A fixture write: no node hook has anything to recompute from a mark (CODING_STANDARDS
        # § Writing raw SQL, rule 1).
        for name in original_nodes:
            frappe.db.set_value("BOQ Nodes", name, "merged_into_row", 0, update_modified=False)
        _seed_source(cls.boq_name, 1)
        frappe.db.commit()

        rev = frappe.new_doc("BOQs")
        rev.project = cls.project
        rev.boq_name = f"Merged Rows Revision {frappe.generate_hash(length=6)}"
        rev.tax_treatment = "Pre-tax"
        rev.origin = "revision"
        rev.source_boq = cls.boq_name
        rev.source_file_url = str(fx.FIXTURE_PATH)
        rev.append("sheet_drafts", {
            "sheet_name": fx.SHEET_NAME, "sheet_order": 1, "source_sheet_name": fx.SHEET_NAME,
            "wizard_status": "Config Done", "sheet_config": json.dumps(fx.SHEET_CONFIG),
        })
        rev.insert(set_name=fixture_boq_name("MERGED_REV"), ignore_permissions=True)
        cls.rev = rev.name
        frappe.db.commit()
        _run_parse_worker(cls.rev)
        cls.review_rows = {
            r.source_row_number: r for r in frappe.get_all(
                "BoQ Review Row", filters={"boq": cls.rev, "sheet_name": fx.SHEET_NAME},
                fields=["source_row_number", "merged_into_row", "revision_carry_status"])}
        draft = frappe.get_all("BoQ Sheet Draft", filters={"parent": cls.rev}, pluck="name")[0]
        frappe.db.set_value("BoQ Sheet Draft", draft, "wizard_status", "Finalized")
        frappe.db.commit()
        _commit(cls.rev)
        _formula_complete(cls.rev, 1)
        sheet = frappe.db.get_value("BoQ Sheet", {"boq": cls.rev, "is_current": 1}, "name")
        frappe.db.set_value("BoQ Sheet", sheet, "bcs_enabled", 1)
        frappe.db.commit()

    @classmethod
    def tearDownClass(cls):
        # CODING_STANDARDS § Writing tests: roll back first, then each scope on its own, committed,
        # with any failure reported once the original's own teardown has run too.
        frappe.db.rollback()
        failures = []
        scopes = (
            ("revision review rows", lambda: frappe.db.delete("BoQ Review Row", {"boq": cls.rev})),
            ("revision boq", lambda: purge_boq(cls.rev)),
        )
        for label, purge in scopes:
            try:
                purge()
                frappe.db.commit()
            except Exception as exc:  # noqa: BLE001 -- reported below, never swallowed
                frappe.db.rollback()
                failures.append(f"{label}: {exc!r}")
        super().tearDownClass()
        if failures:
            raise AssertionError(f"clean-up of {cls.rev} left records: {failures}")

    def setUp(self):
        for doctype in (_PRICING, _REMARK, _COLOR, _DISMISSAL, _BCS, _ROW_CATEGORY):
            frappe.db.delete(doctype, {"boq": self.rev})
        frappe.db.delete("BoQ Sheet Pricing Lock", {"boq": self.rev})
        frappe.db.commit()

    def _plan_sheet(self):
        return get_cross_boq_carry_plan(dest_boq=self.rev)["sheets"][0]

    def _apply(self, layers=None):
        return apply_sheet_carry(
            dest_boq=self.rev, sheet_name=fx.SHEET_NAME,
            decisions=json.dumps([
                {"dest_excel_row": row, "area": None, "rate_kind": "combined_rate"}
                for row in _PRICED_ROWS]),
            layers=json.dumps(layers) if layers else None,
        )

    def test_the_review_carry_leaves_the_revisions_own_merged_marks(self):
        marks = {n: r.merged_into_row for n, r in self.review_rows.items() if r.merged_into_row}
        self.assertEqual(marks, fx.MERGED_ROWS)
        copied = {n for n, r in self.review_rows.items() if r.revision_carry_status == COPIED}
        self.assertTrue(set(fx.MERGED_ROWS) <= copied,
                        "the carry wrote on every merged row, so the kept mark proves something")

    def test_the_committed_revision_marks_its_merged_rows(self):
        nodes = frappe.get_all("BOQ Nodes", filters={"boq": self.rev, "merged_into_row": [">", 0]},
                               fields=["source_row_number", "merged_into_row"])
        self.assertEqual({n.source_row_number: n.merged_into_row for n in nodes}, fx.MERGED_ROWS)

    def test_the_plan_reports_each_merged_row_as_a_merged_row_skip(self):
        sheet = self._plan_sheet()
        skips = {r["dest_excel_row"]: r["skip_reason"] for r in sheet["plan"] if r["outcome"] == 1}
        self.assertEqual(skips, {row: "merged_row" for row in _MERGED})
        self.assertEqual(sheet["counts"]["merged_row"], len(_MERGED))
        rows = {r["dest_excel_row"]: r for r in sheet["plan"] if r["outcome"] == 1}
        for row, top in fx.MERGED_ROWS.items():
            with self.subTest(row=row):
                self.assertEqual(rows[row]["merged_into_row"], top)
                self.assertEqual(rows[row]["reason"],
                                 f"Merged into row {top} in the revision -- not carried.")
        for key in committed_carry.LAYER_KEYS:
            with self.subTest(layer=key):
                self.assertEqual(sheet["layers"][key]["merged_row"], len(_MERGED_LAYER_ROWS))

    def test_apply_writes_nothing_on_a_merged_row_and_counts_each_skip(self):
        res = self._apply(_ALL_LAYERS)
        self.assertEqual(res["skipped"]["merged_row"], len(_MERGED))
        self.assertEqual(_dest_rows(_PRICING, self.rev, 1), [6] + _TOPS)
        for key, doctype in (("categories", _ROW_CATEGORY), ("remarks", _REMARK),
                             ("colors", _COLOR), ("remark_dismissals", _DISMISSAL),
                             ("bcs_costs", _BCS)):
            with self.subTest(layer=key):
                self.assertEqual(res["layers"][key]["merged_row"], len(_MERGED_LAYER_ROWS))
                self.assertEqual(_dest_rows(doctype, self.rev, 1), [7])

    def test_an_unmatched_merged_row_never_needs_a_new_value(self):
        """Row 8 loses its twin (the original's text differs) and, as a merged row that kept its
        own Sl No would, is a Line Item: priceable by type, yet its rate lives on row 7."""
        original_8 = frappe.db.get_value(
            "BOQ Nodes", {"boq": self.boq_name, "source_row_number": 8}, ["name", "description"])
        revision_8 = frappe.db.get_value(
            "BOQ Nodes", {"boq": self.rev, "source_row_number": 8}, ["name", "node_type"])
        # Fixture writes restored below; no node hook reads a description or a type
        # (CODING_STANDARDS § Writing raw SQL, rule 1).
        try:
            frappe.db.set_value("BOQ Nodes", original_8[0], "description", "a different item")
            frappe.db.set_value("BOQ Nodes", revision_8[0], "node_type", "Line Item")
            self.assertEqual(self._plan_sheet()["needs_new_value_count"], 0)
        finally:
            frappe.db.set_value("BOQ Nodes", original_8[0], "description", original_8[1])
            frappe.db.set_value("BOQ Nodes", revision_8[0], "node_type", revision_8[1])
            frappe.db.commit()
