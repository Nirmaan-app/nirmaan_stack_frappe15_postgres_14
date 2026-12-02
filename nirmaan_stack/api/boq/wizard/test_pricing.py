# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and Contributors
# See license.txt

"""Tests for the BoQ pricing layer (Phase 5 Slice 1b): the BoQ Cell Pricing doctype +
the save_cell_price / get_sheet_pricing endpoints.

Coverage matrix:
  POS  save -> a current, is_filled=1 pricing record at the Excel-address key, pricing_version=1.
  POS  re-save the same cell -> prior frozen (is_current=0), new current pricing_version=2
       (freeze-and-supersede), exactly ONE current (the invariant).
  POS  multi-area -> two prices at the same excel_row, different col_letter, both current + distinct.
  POS  read -> get_sheet_pricing returns the current set for (boq, sheet, committed_version).
  NEG  save to a non-existent cell / sheet / committed_version -> throws (no price for a non-cell).
  NEG  missing required args -> throws.

The committed-node fixture (build_committed_sheet_fixture) is the SHARED hermetic builder
(defined in test_review_screen.py) -- the committed tier is read-only here; the pricing layer
sits on top of it. sheet_name carries a trailing space (#152) throughout.
"""
import json
import threading
import traceback
from contextlib import contextmanager
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from nirmaan_stack.api.boq.wizard.pricing import (
    _get_sheet_is_locked,
    acquire_pricing_lock,
    _sheet_formulas_complete,
    get_committed_sheet_grid,
    get_priced_rows,
    get_version_priced_rows,
    get_copy_forward_plan,
    apply_copy_forward,
    get_sheet_amount_formulas,
    get_sheet_colors,
    get_sheet_dismissals,
    get_sheet_pricing,
    get_sheet_reconciliation_choices,
    get_sheet_remarks,
    lock_sheet,
    save_amount_formula,
    save_cell_color,
    save_cell_dismissal,
    save_cell_price,
    save_cell_reconciliation_choice,
    save_row_remark,
    unlock_sheet,
)
from nirmaan_stack.api.boq.wizard.commit_gate import get_committed_state
from nirmaan_stack.api.boq.wizard.classify import get_freeze_summary
from nirmaan_stack.api.boq.wizard import committed_carry, pricing
from nirmaan_stack.services.boq_category import persist
from nirmaan_stack.api.boq.wizard import pricing_lock
from nirmaan_stack.services.boq_fixture_teardown import fixture_boq_name, purge_boq, purge_docs
from nirmaan_stack.api.boq.wizard.pricing_lock import (
    LOCK_STALE_SECONDS,
    _LOCK_HELD_MARKER,
    _lock_identity,
    acquire_or_refresh,
    read_lock_info,
)
from nirmaan_stack.api.boq.wizard.review_screen import (
    get_committed_rows,
    get_committed_rows_at_version,
)
from nirmaan_stack.api.boq.wizard.test_review_screen import (
    _cleanup_project,
    _make_project,
    build_committed_sheet_fixture,
    cleanup_committed_fixture,
)

_PRICING = "BoQ Cell Pricing"
_LOCK_DT = "BoQ Sheet Pricing Lock"
_REMARK_DT = "BoQ Cell Remark"
_COLOR_DT = "BoQ Cell Color"
_FORMULA_DT = "BoQ Cell Amount Formula"
_DISMISSAL_DT = "BoQ Cell Dismissal"
_BCS_DT = "BoQ Row BCS Rate"  # BCS-S6: the fifth carry layer
_CHOICE_DT = "BoQ Cell Reconciliation Choice"


# A minimal structurally-valid amount formula (a single leaf -- presence is what coverage needs;
# F1 validates structure only, never the ref against descriptors).
_FIXTURE_FORMULA_LEAF = json.dumps(
    {"ref": {"value_field": "qty_by_area", "value_key": None, "rate_subkey": None}}
)


def _declare_fixture_amount_formulas(boq_name, sheet_name, commit_version):
    """Make the SHARED per-area committed fixture (build_committed_sheet_fixture: amount cols
    F [Phase 1, rate_subkey "total"] + I [Phase 2, rate_subkey "install"]) formula-COMPLETE for
    the MANDATORY amount-formula gate (save_cell_price -> _sheet_formulas_complete rejects ANY
    rate write until every amount column has a declared formula).

    The two amount columns carry DIFFERENT rate_subkeys (total + install), so a wildcard-DEFAULT
    formula is declared for EACH (one (amount_by_area, value_key=None, "total") + one
    (..., "install")); together they cover both columns via pickFormula's area-wildcard
    resolution. This is exactly the spec's "declare formulas in-test to flip completeness", kept
    LOCAL to test_pricing.py so neither the shared fixture nor any other test file is touched.
    sheet_name VERBATIM (#152). save_amount_formula commits internally."""
    for kind in ("total", "install"):
        save_amount_formula(
            boq_name=boq_name, sheet_name=sheet_name, committed_version=commit_version,
            target_value_field="amount_by_area", target_value_key=None,
            target_rate_subkey=kind, formula=_FIXTURE_FORMULA_LEAF,
        )


def _categorise_fixture_eligible_rows(boq_name, sheet_name, commit_version,
                                      discipline="Electrical"):
    """Slice G2b/G2e test support -- write REAL category records (Auto-accepted, a valid frozen
    category id) for every ELIGIBLE row (the MASTER SET: node_type in {Line Item, Preamble}) on the
    fixture so the sheet legitimately SATISFIES the widened "empty is empty" category gate
    (_guard_categories_complete). This MIRRORS _declare_fixture_amount_formulas, which satisfies the
    FORMULA gate the same way: setup drives THROUGH the live gate on every run rather than bypassing
    it (owner ruling: NOT the admin override in tests). It writes through the normal persistence path
    (persist.write_row_categories) -- production-plausible (an auto-accepted classify) -- and
    categorises exactly the rows that would otherwise gate (the eligible BLANK set), so it is a no-op
    once a sheet is already fully categorised. WIDENED from the rate-editable set at G2e: the shared
    committed fixture's zero-qty Preamble (row 6) is eligible and would now gate, so it MUST be
    categorised too. sheet_name VERBATIM (#152)."""
    blanks = persist.blank_category_eligible_rows(
        boq_name, sheet_name, commit_version, population="eligible"
    )
    if not blanks:
        return
    persist.write_row_categories(boq_name, sheet_name, commit_version, discipline, [
        {"excel_row": b["excel_row"], "rule_category_id": "", "ai_category_id": "",
         "final_category_id": "db_switchgear", "routing": "Auto-accepted"}
        for b in blanks
    ])


class TestCellPricing(FrappeTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.test_project = _make_project()
        boq = frappe.new_doc("BOQs")
        boq.project = cls.test_project.name
        boq.boq_name = "Pricing Test BoQ"
        boq.tax_treatment = "Pre-tax"
        boq.insert(set_name=fixture_boq_name("PRICING"), ignore_permissions=True)
        frappe.db.commit()
        cls.boq = boq.name
        cls.sheet = "Pricing Fix "  # VERBATIM trailing space (#152)
        cls.cv = 1
        cls.fixture = build_committed_sheet_fixture(cls.boq, cls.sheet, commit_version=cls.cv)
        # fixture line items: source_row 34 (li[0]) + 35 (li[1]); rate cols E (Phase 1) / H (Phase 2)
        cls.li_34 = cls.fixture["line_items"][0]
        # MANDATORY amount-formula gate: the fixture has amount cols F/I -> declare covering
        # formulas so save_cell_price is not rejected (see _declare_fixture_amount_formulas).
        _declare_fixture_amount_formulas(cls.boq, cls.sheet, cls.cv)
        # Slice G2b: categorise the fixture's rate-editable rows so the category gate is satisfied.
        _categorise_fixture_eligible_rows(cls.boq, cls.sheet, cls.cv)

    @classmethod
    def tearDownClass(cls):
        cleanup_committed_fixture(cls.boq)
        purge_boq(cls.boq)
        _cleanup_project(cls.test_project.name)
        super().tearDownClass()

    def setUp(self):
        # Each test starts with a clean pricing layer + lock (the committed fixture persists).
        # save_cell_price now acquires a single-editor lock, so clear it for isolation.
        frappe.db.delete(_PRICING, {"boq": self.boq})
        frappe.db.delete(_LOCK_DT, {"boq": self.boq})
        frappe.db.commit()

    # -- helpers ------------------------------------------------------------

    def _current(self, excel_row, col_letter):
        return frappe.get_all(
            _PRICING,
            filters={"boq": self.boq, "sheet_name": self.sheet, "excel_row": excel_row,
                     "col_letter": col_letter, "committed_version": self.cv, "is_current": 1},
            fields=["name", "rate", "is_filled", "pricing_version", "node", "area", "rate_kind"],
        )

    def _all_versions(self, excel_row, col_letter):
        return frappe.get_all(
            _PRICING,
            filters={"boq": self.boq, "sheet_name": self.sheet, "excel_row": excel_row,
                     "col_letter": col_letter, "committed_version": self.cv},
            fields=["pricing_version", "is_current", "rate"],
            order_by="pricing_version asc",
        )

    # -- POSITIVE -----------------------------------------------------------

    def test_save_creates_current_filled_record_v1(self):
        res = save_cell_price(
            boq_name=self.boq, sheet_name=self.sheet, excel_row=34, col_letter="E",
            committed_version=self.cv, rate=150.0, area="Phase 1", rate_kind="combined",
            description="cable 1.1.2",
        )
        self.assertTrue(res["ok"])
        self.assertEqual(res["pricing_version"], 1)
        self.assertEqual(res["froze_prior"], 0, "first save freezes nothing")
        cur = self._current(34, "E")
        self.assertEqual(len(cur), 1, "exactly one current pricing record")
        self.assertEqual(cur[0]["rate"], 150.0)
        self.assertEqual(cur[0]["is_filled"], 1, "the layer's own filled-flag is set (node 0.0 is not it)")
        self.assertEqual(cur[0]["node"], self.li_34, "the resolved committed node is stored as the pointer")
        self.assertEqual(cur[0]["area"], "Phase 1")

    def test_resave_freezes_prior_and_supersedes(self):
        save_cell_price(boq_name=self.boq, sheet_name=self.sheet, excel_row=34, col_letter="E",
                        committed_version=self.cv, rate=150.0)
        res2 = save_cell_price(boq_name=self.boq, sheet_name=self.sheet, excel_row=34, col_letter="E",
                               committed_version=self.cv, rate=175.0)
        self.assertEqual(res2["pricing_version"], 2)
        self.assertEqual(res2["froze_prior"], 1, "the re-save froze the prior current")
        cur = self._current(34, "E")
        self.assertEqual(len(cur), 1, "exactly ONE current after re-save (freeze-and-supersede)")
        self.assertEqual(cur[0]["pricing_version"], 2)
        self.assertEqual(cur[0]["rate"], 175.0)
        versions = self._all_versions(34, "E")
        self.assertEqual([v["pricing_version"] for v in versions], [1, 2])
        self.assertEqual([v["is_current"] for v in versions], [0, 1], "v1 frozen, v2 current")

    def test_one_current_invariant_after_multiple_resaves(self):
        for r in (10.0, 20.0, 30.0):
            save_cell_price(boq_name=self.boq, sheet_name=self.sheet, excel_row=35, col_letter="H",
                            committed_version=self.cv, rate=r)
        cur = self._current(35, "H")
        self.assertEqual(len(cur), 1, "exactly one current per cell identity after N re-saves")
        self.assertEqual(cur[0]["pricing_version"], 3)
        self.assertEqual(cur[0]["rate"], 30.0)

    def test_multi_area_two_cells_same_row_distinct(self):
        # Same excel_row 34, different col_letter (E = Phase 1, H = Phase 2) -> two distinct
        # current records that do NOT freeze each other.
        save_cell_price(boq_name=self.boq, sheet_name=self.sheet, excel_row=34, col_letter="E",
                        committed_version=self.cv, rate=100.0, area="Phase 1")
        save_cell_price(boq_name=self.boq, sheet_name=self.sheet, excel_row=34, col_letter="H",
                        committed_version=self.cv, rate=200.0, area="Phase 2")
        self.assertEqual(len(self._current(34, "E")), 1)
        self.assertEqual(len(self._current(34, "H")), 1)
        self.assertEqual(self._current(34, "E")[0]["rate"], 100.0)
        self.assertEqual(self._current(34, "H")[0]["rate"], 200.0)

    def test_get_sheet_pricing_returns_current_set(self):
        save_cell_price(boq_name=self.boq, sheet_name=self.sheet, excel_row=34, col_letter="E",
                        committed_version=self.cv, rate=100.0)
        save_cell_price(boq_name=self.boq, sheet_name=self.sheet, excel_row=34, col_letter="H",
                        committed_version=self.cv, rate=200.0)
        # a re-save of one cell -> still only the CURRENT shows in the read
        save_cell_price(boq_name=self.boq, sheet_name=self.sheet, excel_row=34, col_letter="E",
                        committed_version=self.cv, rate=125.0)
        res = get_sheet_pricing(boq_name=self.boq, sheet_name=self.sheet, committed_version=self.cv)
        prices = res["pricing"]
        self.assertEqual(len(prices), 2, "two current cells (E re-saved once, H once)")
        by_col = {p["col_letter"]: p for p in prices}
        self.assertEqual(by_col["E"]["rate"], 125.0)
        self.assertEqual(by_col["E"]["pricing_version"], 2)
        self.assertEqual(by_col["H"]["rate"], 200.0)
        for p in prices:
            self.assertEqual(p["is_current"], 1)

    def test_get_sheet_pricing_empty_when_unpriced(self):
        res = get_sheet_pricing(boq_name=self.boq, sheet_name=self.sheet, committed_version=self.cv)
        self.assertEqual(res, {"pricing": []})

    # -- NEGATIVE -----------------------------------------------------------

    def test_save_to_nonexistent_excel_row_throws(self):
        with self.assertRaises(frappe.ValidationError):
            save_cell_price(boq_name=self.boq, sheet_name=self.sheet, excel_row=9999,
                            col_letter="E", committed_version=self.cv, rate=10.0)
        self.assertEqual(self._current(9999, "E"), [], "no price created for a non-existent cell")

    def test_save_to_nonexistent_version_throws(self):
        with self.assertRaises(frappe.ValidationError):
            save_cell_price(boq_name=self.boq, sheet_name=self.sheet, excel_row=34,
                            col_letter="E", committed_version=99, rate=10.0)

    def test_save_to_nonexistent_sheet_throws(self):
        with self.assertRaises(frappe.ValidationError):
            save_cell_price(boq_name=self.boq, sheet_name="No Such Sheet ", excel_row=34,
                            col_letter="E", committed_version=self.cv, rate=10.0)

    def test_save_nonexistent_boq_throws(self):
        with self.assertRaises(frappe.ValidationError):
            save_cell_price(boq_name="NOPE-DOES-NOT-EXIST", sheet_name=self.sheet, excel_row=34,
                            col_letter="E", committed_version=self.cv, rate=10.0)

    def test_save_missing_args_throw(self):
        with self.assertRaises(frappe.ValidationError):
            save_cell_price(boq_name=self.boq, sheet_name=self.sheet, excel_row=34,
                            committed_version=self.cv, rate=10.0)  # no col_letter
        with self.assertRaises(frappe.ValidationError):
            save_cell_price(boq_name=self.boq, sheet_name=self.sheet, col_letter="E",
                            committed_version=self.cv, rate=10.0)  # no excel_row

    def test_read_missing_args_throw(self):
        with self.assertRaises(frappe.ValidationError):
            get_sheet_pricing(boq_name=self.boq, sheet_name=self.sheet)  # no committed_version


def _build_scalar_rate_committed_sheet(boq_name: str, sheet_name: str, commit_version: int = 1) -> str:
    """Insert a minimal committed sheet whose rate column is SCALAR (area=None) -- the branch
    the per-area shared fixture (all rate cols are *_by_area) does NOT exercise. 1 BoQ Sheet
    (role D = scalar rate_combined) + 1 Preamble root + 1 Line Item child carrying a scalar
    combined_rate at Excel row 10. Returns the line-item node name. sheet_name VERBATIM (#152).
    Cleaned up by cleanup_committed_fixture (deletes all committed rows for the boq)."""
    now = frappe.utils.now()
    bs = frappe.new_doc("BoQ Sheet")
    bs.boq = boq_name
    bs.sheet_name = sheet_name  # VERBATIM (#152)
    bs.sheet_order = 2
    bs.treat_as = "data"
    bs.header_row = 1
    bs.header_row_count = 1
    bs.column_role_map = {
        "A": {"role": "sl_no", "area": None},
        "B": {"role": "description", "area": None},
        "C": {"role": "qty_total", "area": None},
        "D": {"role": "rate_combined", "area": None},  # SCALAR rate (area=None)
    }
    bs.column_headers = {}
    bs.area_dimensions = json.dumps([])
    bs.commit_version = commit_version
    bs.is_current = 1
    bs.committed_at = now
    bs.insert(ignore_permissions=True)

    pre = frappe.new_doc("BOQ Nodes")
    pre.sheet = bs.name
    pre.node_type = "Preamble"
    pre.row_class = "preamble"
    pre.level = 1
    pre.description = "SCALAR PREAMBLE"
    pre.code = "S.0"
    pre.sort_order = 0
    pre.source_row_number = 8
    pre.commit_version = commit_version
    pre.is_current = 1
    pre.committed_at = now
    pre.insert(ignore_permissions=True)

    li = frappe.new_doc("BOQ Nodes")
    li.sheet = bs.name
    li.node_type = "Line Item"
    li.row_class = "line_item"
    li.description = "scalar item"
    li.code = "S.1"
    li.parent_node = pre.name
    li.qty = 5.0
    li.unit = "Nos"
    li.combined_rate = 999.0  # the committed scalar rate (the un-priced baseline)
    li.source_row_number = 10
    li.sort_order = 1
    li.commit_version = commit_version
    li.is_current = 1
    li.committed_at = now
    li.insert(ignore_permissions=True)

    frappe.db.commit()
    return li.name


class TestGetPricedRows(FrappeTestCase):
    """get_priced_rows -- the pricing-overlay read (committed rows + current prices merged).

    Reuses the shared per-area committed fixture (build_committed_sheet_fixture: line items
    at excel_row 34/35; rate cols E [Phase 1] / H [Phase 2]) + a local SCALAR-rate committed
    sheet (rate col D, area=None) so both descriptor branches are covered. sheet_name carries
    a trailing space (#152) throughout. The committed tier is read-only here; each test starts
    with a clean pricing layer.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.test_project = _make_project()
        boq = frappe.new_doc("BOQs")
        boq.project = cls.test_project.name
        boq.boq_name = "Priced-Rows Test BoQ"
        boq.tax_treatment = "Pre-tax"
        boq.insert(set_name=fixture_boq_name("PRICING"), ignore_permissions=True)
        frappe.db.commit()
        cls.boq = boq.name
        cls.cv = 1
        cls.sheet = "Priced Fix "  # VERBATIM trailing space (#152)
        cls.fixture = build_committed_sheet_fixture(cls.boq, cls.sheet, commit_version=cls.cv)
        cls.scalar_sheet = "Scalar Fix "  # VERBATIM trailing space (#152)
        cls.scalar_node = _build_scalar_rate_committed_sheet(cls.boq, cls.scalar_sheet, cls.cv)
        # MANDATORY amount-formula gate: the per-area fixture has amount cols F/I -> declare
        # covering formulas so save_cell_price succeeds. The scalar sheet has zero amount cols
        # (trivially complete), so it needs none.
        _declare_fixture_amount_formulas(cls.boq, cls.sheet, cls.cv)
        # Slice G2b: categorise the fixture's rate-editable rows so the category gate is satisfied.
        _categorise_fixture_eligible_rows(cls.boq, cls.sheet, cls.cv)
        # ... and the local scalar-rate sheet (its Line Item row 10 is rate-editable too).
        _categorise_fixture_eligible_rows(cls.boq, cls.scalar_sheet, cls.cv)

    @classmethod
    def tearDownClass(cls):
        cleanup_committed_fixture(cls.boq)
        purge_boq(cls.boq)
        _cleanup_project(cls.test_project.name)
        super().tearDownClass()

    def setUp(self):
        frappe.db.delete(_PRICING, {"boq": self.boq})
        frappe.db.delete(_LOCK_DT, {"boq": self.boq})  # save_cell_price acquires a lock now
        frappe.db.commit()

    # -- helpers ------------------------------------------------------------

    def _row(self, res, excel_row):
        return next((r for r in res["rows"] if r.get("source_row_number") == excel_row), None)

    # -- POSITIVE -----------------------------------------------------------

    def test_priced_and_unpriced_in_one_row(self):
        # Price col E (Phase 1 combined); leave col H (Phase 2 combined) un-priced.
        save_cell_price(boq_name=self.boq, sheet_name=self.sheet, excel_row=34, col_letter="E",
                        committed_version=self.cv, rate=150.0, area="Phase 1", rate_kind="combined")
        res = get_priced_rows(boq_name=self.boq, sheet_name=self.sheet)
        row = self._row(res, 34)
        self.assertIsNotNone(row, "row at excel_row 34 must be present")
        # E priced: saved rate stamped + marked priced.
        self.assertEqual(row["rate_by_area"]["Phase 1"]["combined_rate"], 150.0)
        self.assertTrue(row["priced_by_area"]["Phase 1"]["combined_rate"], "E is marked priced")
        # H un-priced: committed value (0.0) untouched + NO priced marker.
        self.assertEqual(row["rate_by_area"]["Phase 2"]["combined_rate"], 0.0,
                         "un-priced H keeps its committed value")
        self.assertNotIn("combined_rate", row.get("priced_by_area", {}).get("Phase 2", {}),
                         "H carries no priced marker")

    def test_zero_rate_is_priced_not_unpriced(self):
        # The load-bearing correctness case: a saved rate of 0.0 is PRICED (record present +
        # is_filled), NOT un-priced. A zero-check marker would fail this.
        save_cell_price(boq_name=self.boq, sheet_name=self.sheet, excel_row=34, col_letter="E",
                        committed_version=self.cv, rate=0.0, area="Phase 1", rate_kind="combined")
        res = get_priced_rows(boq_name=self.boq, sheet_name=self.sheet)
        row = self._row(res, 34)
        self.assertEqual(row["rate_by_area"]["Phase 1"]["combined_rate"], 0.0)
        self.assertTrue(row["priced_by_area"]["Phase 1"]["combined_rate"],
                        "a 0.0 saved rate is PRICED (presence + is_filled), not un-priced")

    def test_multi_area_independence(self):
        # Price BOTH E and H on row 34 with different rates -> each stamped to its own cell,
        # both marked priced, neither bleeds into the other.
        save_cell_price(boq_name=self.boq, sheet_name=self.sheet, excel_row=34, col_letter="E",
                        committed_version=self.cv, rate=111.0, area="Phase 1", rate_kind="combined")
        save_cell_price(boq_name=self.boq, sheet_name=self.sheet, excel_row=34, col_letter="H",
                        committed_version=self.cv, rate=222.0, area="Phase 2", rate_kind="combined")
        res = get_priced_rows(boq_name=self.boq, sheet_name=self.sheet)
        row = self._row(res, 34)
        self.assertEqual(row["rate_by_area"]["Phase 1"]["combined_rate"], 111.0)
        self.assertEqual(row["rate_by_area"]["Phase 2"]["combined_rate"], 222.0)
        self.assertTrue(row["priced_by_area"]["Phase 1"]["combined_rate"])
        self.assertTrue(row["priced_by_area"]["Phase 2"]["combined_rate"])

    def test_commit_version_passthrough(self):
        save_cell_price(boq_name=self.boq, sheet_name=self.sheet, excel_row=34, col_letter="E",
                        committed_version=self.cv, rate=150.0, area="Phase 1", rate_kind="combined")
        res = get_priced_rows(boq_name=self.boq, sheet_name=self.sheet)
        self.assertEqual(res["commit_version"], self.cv,
                         "the overlay surfaces the committed version it priced")
        # And the price from THAT version is what merged.
        self.assertEqual(self._row(res, 34)["rate_by_area"]["Phase 1"]["combined_rate"], 150.0)

    def test_free_sheet_editable_and_no_lock(self):
        # A committed sheet with NO lock (no one has edited it) -> free: editable True,
        # lock_info None. (Slice A: lock_info is no longer ALWAYS None -- see
        # TestSingleEditorLock for the locked shapes.)
        res = get_priced_rows(boq_name=self.boq, sheet_name=self.sheet)
        self.assertIs(res["editable"], True, "a free sheet is editable")
        self.assertIsNone(res["lock_info"], "a free sheet (no lock) has lock_info None")

    def test_scalar_rate_cell_priced(self):
        # Un-priced baseline: the committed scalar rate (999.0) shows, no marker.
        res0 = get_priced_rows(boq_name=self.boq, sheet_name=self.scalar_sheet)
        row0 = self._row(res0, 10)
        self.assertIsNotNone(row0, "scalar sheet must return its row")
        self.assertEqual(row0["rate_combined"], 999.0)
        self.assertNotIn("priced_rate_combined", row0, "un-priced scalar carries no marker")
        # Price the scalar rate cell (col D, area=None).
        save_cell_price(boq_name=self.boq, sheet_name=self.scalar_sheet, excel_row=10,
                        col_letter="D", committed_version=self.cv, rate=750.0, rate_kind="combined")
        res1 = get_priced_rows(boq_name=self.boq, sheet_name=self.scalar_sheet)
        row1 = self._row(res1, 10)
        self.assertEqual(row1["rate_combined"], 750.0, "scalar saved rate stamped in place")
        self.assertTrue(row1["priced_rate_combined"], "scalar priced cell is marked")

    def test_descriptors_pass_through_unchanged(self):
        committed = get_committed_rows(boq_name=self.boq, sheet_name=self.sheet)
        res = get_priced_rows(boq_name=self.boq, sheet_name=self.sheet)
        self.assertEqual(res["column_descriptors"], committed["column_descriptors"],
                         "column_descriptors pass through from get_committed_rows unchanged")

    def test_no_amount_or_qty_stamping(self):
        # A saved price must land ONLY on a rate cell -- never amount / qty.
        baseline = get_committed_rows(boq_name=self.boq, sheet_name=self.sheet)
        base_row = self._row({"rows": baseline["rows"]}, 34)
        base_amount = base_row["amount_by_area"]
        base_qty = base_row["qty_by_area"]
        save_cell_price(boq_name=self.boq, sheet_name=self.sheet, excel_row=34, col_letter="E",
                        committed_version=self.cv, rate=150.0, area="Phase 1", rate_kind="combined")
        res = get_priced_rows(boq_name=self.boq, sheet_name=self.sheet)
        row = self._row(res, 34)
        self.assertEqual(row["amount_by_area"], base_amount, "amount cells untouched")
        self.assertEqual(row["qty_by_area"], base_qty, "qty cells untouched")
        self.assertNotIn("priced_amount_total", row)
        self.assertNotIn("priced_qty_total", row)
        # priced_by_area carries ONLY rate kinds (never amount kinds supply/install/total).
        for area, kinds in row.get("priced_by_area", {}).items():
            self.assertTrue(
                set(kinds).issubset({"supply_rate", "install_rate", "combined_rate"}),
                "priced_by_area carries only rate kinds",
            )

    # -- BCS-6a K2e: the rate-only mark and the file's quantity-cell text (read only) ------

    def _scalar_grid(self, qty_cell_value):
        """A committed faithful grid for the scalar sheet (qty col C): row 8 blank, row 10 = qty_cell_value."""
        grid = frappe.new_doc("BoQ Committed Sheet Grid")
        grid.boq = self.boq
        grid.source_sheet_name = self.scalar_sheet  # VERBATIM (#152)
        grid.commit_version = self.cv
        grid.is_current = 1
        grid.committed_at = "2026-11-27 12:00:00"
        grid.append("rows", {"row_number": 8, "row_order": 0, "cells": {"B": "SCALAR PREAMBLE", "C": None}})
        grid.append("rows", {"row_number": 10, "row_order": 1, "cells": {"B": "scalar item", "C": qty_cell_value, "D": 999.0}})
        grid.insert(ignore_permissions=True, ignore_links=True)
        frappe.db.commit()

    def _qty_text_for(self, qty_cell_value):
        self._scalar_grid(qty_cell_value)
        try:
            res = get_priced_rows(boq_name=self.boq, sheet_name=self.scalar_sheet)
            return self._row(res, 10)["qty_cell_text"], self._row(res, 8)["qty_cell_text"]
        finally:
            purge_docs("BoQ Committed Sheet Grid", {"boq": self.boq, "source_sheet_name": self.scalar_sheet})
            frappe.db.commit()

    def test_qty_cell_text_rate_only_text_is_stamped(self):
        li_text, pre_text = self._qty_text_for("RO")
        self.assertEqual(li_text, "RO", "the file's own text in the qty cell")
        self.assertIsNone(pre_text, "a blank qty cell stamps None")

    def test_qty_cell_text_any_text_is_stamped_verbatim_trimmed(self):
        self.assertEqual(self._qty_text_for("  Qro ")[0], "Qro")

    def test_qty_cell_text_number_is_none(self):
        self.assertIsNone(self._qty_text_for(5.0)[0], "a numeric cell is not text")
        self.assertIsNone(self._qty_text_for("1,250")[0], "a number written as text (commas) is not text")
        self.assertIsNone(self._qty_text_for("   ")[0], "a blank string is not text")

    def test_qty_cell_text_none_without_a_grid(self):
        res = get_priced_rows(boq_name=self.boq, sheet_name=self.scalar_sheet)
        self.assertIn("qty_cell_text", self._row(res, 10), "the key is always present on a committed row")
        self.assertIsNone(self._row(res, 10)["qty_cell_text"], "no committed grid -> None")

    def test_is_rate_only_reaches_priced_rows(self):
        res = get_priced_rows(boq_name=self.boq, sheet_name=self.scalar_sheet)
        self.assertEqual(self._row(res, 10)["is_rate_only"], 0, "a node without the mark reads 0")
        frappe.db.set_value("BOQ Nodes", self.scalar_node, "is_rate_only", 1, update_modified=False)
        frappe.db.commit()
        try:
            res = get_priced_rows(boq_name=self.boq, sheet_name=self.scalar_sheet)
            self.assertEqual(self._row(res, 10)["is_rate_only"], 1, "the parser's stored mark reaches the grid")
        finally:
            frappe.db.set_value("BOQ Nodes", self.scalar_node, "is_rate_only", 0, update_modified=False)
            frappe.db.commit()

    # -- NEGATIVE / edge ----------------------------------------------------

    def test_uncommitted_sheet_returns_empty_merged_shape(self):
        res = get_priced_rows(boq_name=self.boq, sheet_name="No Such Sheet ZZ ")
        self.assertEqual(res["rows"], [])
        self.assertEqual(res["column_descriptors"], [])
        self.assertIsNone(res["commit_version"])
        self.assertIs(res["editable"], True)
        self.assertIsNone(res["lock_info"])

    def test_missing_args_and_unknown_boq_throw(self):
        with self.assertRaises(frappe.ValidationError):
            get_priced_rows(sheet_name=self.sheet)  # no boq_name
        with self.assertRaises(frappe.ValidationError):
            get_priced_rows(boq_name=self.boq)  # no sheet_name
        with self.assertRaises(frappe.ValidationError):
            get_priced_rows(boq_name="NOPE-DOES-NOT-EXIST", sheet_name="X")


def _request_on_own_connection(site, sites_path, user, request, out):
    """Run `request` as another web request does: its own connection and transaction, committed at the end."""
    frappe.init(site=site, sites_path=sites_path)
    try:
        frappe.connect()
        frappe.set_user(user)
        request()
        frappe.db.commit()
    except Exception as exc:
        out["error"] = f"{exc!r}\n{traceback.format_exc()}"
        if getattr(frappe.local, "db", None):
            frappe.db.rollback()
    finally:
        frappe.destroy()


class TestSingleEditorLock(FrappeTestCase):
    """Single-editor pricing lock (slice A): acquire-on-first-edit, refresh, reject,
    stale takeover, the ATOMIC exactly-one-winner guarantee, and the get_priced_rows
    lock_info shapes. Reuses the shared per-area committed fixture so save_cell_price's
    committed-cell check passes. sheet_name carries a trailing space (#152).

    `me` = the session user (the saver in save_cell_price); `other` = a DIFFERENT real
    User used to stand up a competing lock holder.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.test_project = _make_project()
        boq = frappe.new_doc("BOQs")
        boq.project = cls.test_project.name
        boq.boq_name = "Pricing Lock Test BoQ"
        boq.tax_treatment = "Pre-tax"
        boq.insert(set_name=fixture_boq_name("PRICING"), ignore_permissions=True)
        frappe.db.commit()
        cls.boq = boq.name
        cls.sheet = "Lock Fix "  # VERBATIM trailing space (#152)
        cls.cv = 1
        cls.fixture = build_committed_sheet_fixture(cls.boq, cls.sheet, commit_version=cls.cv)
        # MANDATORY amount-formula gate: declare covering formulas so save_cell_price reaches the
        # lock logic (the gate fires BEFORE the lock acquire). setUp clears the lock this leaves.
        _declare_fixture_amount_formulas(cls.boq, cls.sheet, cls.cv)
        # Slice G2b: categorise the fixture's rate-editable rows so the category gate is satisfied.
        _categorise_fixture_eligible_rows(cls.boq, cls.sheet, cls.cv)
        cls.me = frappe.session.user
        cls.other = frappe.db.get_value(
            "User", {"name": ["not in", [cls.me, "Guest"]], "enabled": 1}, "name"
        )
        assert cls.other, "need a second real User to play the competing lock holder"

    @classmethod
    def tearDownClass(cls):
        frappe.db.rollback()  # a failed two-connection test may leave this transaction aborted
        frappe.db.delete(_LOCK_DT, {"boq": cls.boq})
        cleanup_committed_fixture(cls.boq)
        purge_boq(cls.boq)
        _cleanup_project(cls.test_project.name)
        super().tearDownClass()

    def setUp(self):
        frappe.db.delete(_PRICING, {"boq": self.boq})
        frappe.db.delete(_LOCK_DT, {"boq": self.boq})
        frappe.db.commit()

    # -- helpers ------------------------------------------------------------

    def _lock_row(self):
        name = _lock_identity(self.boq, self.sheet, self.cv)
        return frappe.db.get_value(
            _LOCK_DT, name, ["locked_by", "last_edit_at"], as_dict=True
        )

    def _lock_count(self):
        return frappe.db.count(
            _LOCK_DT,
            {"boq": self.boq, "sheet_name": self.sheet, "committed_version": self.cv},
        )

    def _seed_lock(self, user, last_edit_at):
        """Stand up a lock row owned by `user` with a controlled last_edit_at."""
        acquire_or_refresh(self.boq, self.sheet, self.cv, user, frappe.utils.now_datetime())
        name = _lock_identity(self.boq, self.sheet, self.cv)
        frappe.db.set_value(_LOCK_DT, name, "last_edit_at", last_edit_at, update_modified=False)
        frappe.db.commit()

    # -- lost PK race (REPEATABLE READ) -------------------------------------

    def _force_duplicate_insert(self):
        """Make the acquire INSERT collide, as a concurrent first-edit does.

        Simulated rather than threaded: under REPEATABLE READ the real loser can never see
        the winner's row (its snapshot predates the winner's commit), so the observable
        contract is exactly "the insert raised DuplicateEntryError and the row is unreadable"
        -- which is what this reproduces. The genuine two-connection race was verified out of
        band (12/12: one 'acquired', one marker-prefixed reject)."""
        real_new_doc = frappe.new_doc

        class _CollidingDoc:
            def insert(self, *a, **kw):
                raise frappe.exceptions.DuplicateEntryError(_LOCK_DT, "collision", None)

        def fake_new_doc(doctype, *a, **kw):
            if doctype == _LOCK_DT:
                return _CollidingDoc()
            return real_new_doc(doctype, *a, **kw)

        return real_new_doc, fake_new_doc

    def test_lost_insert_race_rejects_with_marker_not_duplicate_error(self):
        # REGRESSION: the loser used to re-read the winner and re-raise when it saw None,
        # leaking a raw DuplicateEntryError (HTTP 409) that the caller could not interpret.
        # Under REPEATABLE READ that re-read returns None 100% of the time, so EVERY race
        # loser hit it. The loser must reject with the lock marker instead.
        real_new_doc, fake_new_doc = self._force_duplicate_insert()
        frappe.new_doc = fake_new_doc
        try:
            with self.assertRaises(frappe.ValidationError) as cm:
                acquire_or_refresh(
                    self.boq, self.sheet, self.cv, self.me, frappe.utils.now_datetime()
                )
        finally:
            frappe.new_doc = real_new_doc
        msg = str(cm.exception)
        self.assertIn(_LOCK_HELD_MARKER, msg)
        self.assertNotIsInstance(cm.exception, frappe.exceptions.DuplicateEntryError)

    def test_lost_insert_race_writes_nothing(self):
        # The reject path must mutate NOTHING (the same guarantee branch 3 carries).
        real_new_doc, fake_new_doc = self._force_duplicate_insert()
        frappe.new_doc = fake_new_doc
        try:
            with self.assertRaises(frappe.ValidationError):
                acquire_or_refresh(
                    self.boq, self.sheet, self.cv, self.me, frappe.utils.now_datetime()
                )
        finally:
            frappe.new_doc = real_new_doc
        self.assertEqual(self._lock_count(), 0)

    def test_lost_insert_race_carries_the_callers_marker(self):
        # The DRAFT tier reuses this engine with its own marker -- a race loser on the draft
        # tier must reject as BOQ_DRAFT_LOCKED, not as the pricing marker.
        real_new_doc, fake_new_doc = self._force_duplicate_insert()
        frappe.new_doc = fake_new_doc
        try:
            with self.assertRaises(frappe.ValidationError) as cm:
                acquire_or_refresh(
                    self.boq, self.sheet, 0, self.me, frappe.utils.now_datetime(),
                    marker="BOQ_DRAFT_LOCKED", activity="edited",
                )
        finally:
            frappe.new_doc = real_new_doc
        self.assertIn("BOQ_DRAFT_LOCKED", str(cm.exception))

    def test_transaction_stays_usable_after_a_lost_race(self):
        # The savepoint rollback must leave the caller's transaction usable, or the endpoint's
        # own error handling would fail on the next statement.
        real_new_doc, fake_new_doc = self._force_duplicate_insert()
        frappe.new_doc = fake_new_doc
        try:
            with self.assertRaises(frappe.ValidationError):
                acquire_or_refresh(
                    self.boq, self.sheet, self.cv, self.me, frappe.utils.now_datetime()
                )
        finally:
            frappe.new_doc = real_new_doc
        # A plain read must still work on this connection.
        self.assertEqual(frappe.db.get_value("BOQs", self.boq, "name"), self.boq)

    # -- acquire / refresh --------------------------------------------------

    def test_first_save_acquires_lock(self):
        save_cell_price(boq_name=self.boq, sheet_name=self.sheet, excel_row=34, col_letter="E",
                        committed_version=self.cv, rate=150.0)
        lock = self._lock_row()
        self.assertIsNotNone(lock, "the first save acquires a lock")
        self.assertEqual(lock["locked_by"], self.me, "holder is the saver (session user)")
        self.assertIsNotNone(lock["last_edit_at"], "last_edit_at is stamped")
        self.assertEqual(self._lock_count(), 1)

    def test_second_save_by_holder_refreshes_and_keeps_holder(self):
        save_cell_price(boq_name=self.boq, sheet_name=self.sheet, excel_row=34, col_letter="E",
                        committed_version=self.cv, rate=150.0)
        name = _lock_identity(self.boq, self.sheet, self.cv)
        # Backdate so the refresh is observable.
        old = frappe.utils.add_to_date(frappe.utils.now_datetime(), minutes=-2)
        frappe.db.set_value(_LOCK_DT, name, "last_edit_at", old, update_modified=False)
        frappe.db.commit()
        save_cell_price(boq_name=self.boq, sheet_name=self.sheet, excel_row=34, col_letter="E",
                        committed_version=self.cv, rate=175.0)
        lock = self._lock_row()
        self.assertEqual(lock["locked_by"], self.me, "holder unchanged on a refresh")
        self.assertGreater(
            frappe.utils.get_datetime(lock["last_edit_at"]),
            frappe.utils.get_datetime(old),
            "last_edit_at advanced on the holder's save",
        )
        self.assertEqual(self._lock_count(), 1)

    # -- reject (held fresh by another) -------------------------------------

    def test_save_by_other_while_fresh_is_rejected_and_mutates_nothing(self):
        # `other` holds a FRESH lock; `me` (session user) tries to save -> reject.
        self._seed_lock(self.other, frappe.utils.now_datetime())
        before = self._lock_row()
        with self.assertRaises(frappe.ValidationError) as ctx:
            save_cell_price(boq_name=self.boq, sheet_name=self.sheet, excel_row=34, col_letter="E",
                            committed_version=self.cv, rate=150.0)
        msg = str(ctx.exception)
        self.assertIn(_LOCK_HELD_MARKER, msg, "reject carries the stable lock marker")
        self.assertIn(
            pricing_lock._get_user_full_name(self.other), msg,
            "reject names the current holder",
        )
        # REJECT MUTATES NOTHING: no pricing row was written...
        self.assertEqual(
            frappe.get_all(_PRICING, filters={"boq": self.boq, "excel_row": 34, "col_letter": "E"}),
            [], "a rejected save creates no pricing record",
        )
        # ...and the lock holder + timestamp are untouched.
        after = self._lock_row()
        self.assertEqual(after["locked_by"], self.other, "holder unchanged after a reject")
        self.assertEqual(
            frappe.utils.get_datetime(after["last_edit_at"]),
            frappe.utils.get_datetime(before["last_edit_at"]),
            "the holder's last_edit_at is untouched by a rejected save",
        )

    # -- stale takeover -----------------------------------------------------

    def test_stale_lock_taken_over_by_new_user(self):
        # `other` holds a STALE lock (last edit > 5 min ago); `me` saves -> takeover.
        stale = frappe.utils.add_to_date(
            frappe.utils.now_datetime(), seconds=-(LOCK_STALE_SECONDS + 60)
        )
        self._seed_lock(self.other, stale)
        save_cell_price(boq_name=self.boq, sheet_name=self.sheet, excel_row=34, col_letter="E",
                        committed_version=self.cv, rate=150.0)
        lock = self._lock_row()
        self.assertEqual(lock["locked_by"], self.me, "a stale lock flips to the new saver")
        self.assertGreater(
            frappe.utils.get_datetime(lock["last_edit_at"]),
            frappe.utils.get_datetime(stale),
            "last_edit_at refreshed on takeover",
        )
        self.assertEqual(self._lock_count(), 1, "takeover overwrites in place (no second row)")
        # The price WAS written (takeover proceeds).
        cur = frappe.get_all(_PRICING, filters={"boq": self.boq, "excel_row": 34,
                             "col_letter": "E", "is_current": 1}, pluck="rate")
        self.assertEqual(cur, [150.0])

    # -- THE ATOMICITY TEST (exactly one winner) ----------------------------

    def test_atomicity_concurrent_first_edit_exactly_one_winner(self):
        """Deterministically exercise the PK-collision path: a winner A already holds a
        FRESH lock; we force B's acquire to BELIEVE the sheet is free (patch _read_lock to
        None) so B attempts the INSERT -- which COLLIDES on the deterministic primary key.
        The collision must RAISE (DuplicateEntryError), be caught, and B rejected. Proves
        exactly-one-winner: the duplicate insert does NOT create a second row, and the
        holder stays A.

        _read_lock is stubbed to return None on EVERY call, which is what a real race loser
        actually observes: Frappe runs Postgres at REPEATABLE READ, so B's snapshot predates
        A's commit and B can never see A's row inside this transaction. (The previous version
        of this test returned the real row on the second call -- a fake that made the
        unreachable re-read branch appear to work, which is how the raw-DuplicateEntryError
        leak survived. Do not reintroduce that.)"""
        now = frappe.utils.now_datetime()
        # A wins first (fresh holder).
        acquire_or_refresh(self.boq, self.sheet, self.cv, self.other, now)
        frappe.db.commit()
        name = _lock_identity(self.boq, self.sheet, self.cv)

        real_read = pricing_lock._read_lock
        pricing_lock._read_lock = lambda boq, sheet_name, version: None
        try:
            with self.assertRaises(frappe.ValidationError) as ctx:
                acquire_or_refresh(self.boq, self.sheet, self.cv, self.me, now)
        finally:
            pricing_lock._read_lock = real_read

        # The collision RAISED + was HANDLED (rejected) -- not swallowed: if the duplicate
        # insert had been silently allowed, acquire would have returned (B holder), not
        # thrown the reject below. And it is a LOCK rejection, not a raw DuplicateEntryError.
        self.assertIn(_LOCK_HELD_MARKER, str(ctx.exception), "B was rejected (collision handled)")
        self.assertNotIsInstance(ctx.exception, frappe.exceptions.DuplicateEntryError)
        # EXACTLY ONE row survived -- the duplicate insert collided, it did not duplicate.
        self.assertEqual(self._lock_count(), 1, "exactly one winner -- no duplicate row")
        # The holder is still A (the winner); B never overwrote.
        self.assertEqual(frappe.db.get_value(_LOCK_DT, name, "locked_by"), self.other)

    # -- overlapping requests on two connections (#1652) --------------------

    def test_holders_heartbeat_during_their_save_fails_neither(self):
        """Production's SerializationFailure at the MINE refresh: the holder's ~30 s heartbeat commits a refresh
        between the save's lock read and its own refresh."""
        self._heartbeat_during_my_save(lock_age_seconds=10)

    def test_holders_heartbeat_during_their_save_near_expiry_fails_neither(self):
        """The same, on a lock close to the 120 s expiry (a refresh is skipped below some age by no rule)."""
        self._heartbeat_during_my_save(lock_age_seconds=LOCK_STALE_SECONDS - 20)

    def _heartbeat_during_my_save(self, lock_age_seconds):
        seeded = frappe.utils.add_to_date(frappe.utils.now_datetime(), seconds=-lock_age_seconds)
        self._seed_lock(self.me, seeded)
        with self._other_request_after_my_lock_read(
            self.me, lambda: acquire_pricing_lock(self.boq, self.sheet, self.cv)
        ) as heartbeat:
            save_cell_price(boq_name=self.boq, sheet_name=self.sheet, excel_row=34, col_letter="E",
                            committed_version=self.cv, rate=150.0)
        self.assertNotIn("error", heartbeat, heartbeat.get("error"))
        lock = self._lock_row()
        self.assertEqual(lock["locked_by"], self.me)
        self.assertGreater(frappe.utils.get_datetime(lock["last_edit_at"]), seeded)
        self.assertEqual(self._lock_count(), 1)
        cur = frappe.get_all(_PRICING, filters={"boq": self.boq, "excel_row": 34,
                             "col_letter": "E", "is_current": 1}, pluck="rate")
        self.assertEqual(cur, [150.0], "the save's own write landed")

    def test_save_on_my_stale_lock_taken_over_meanwhile_is_not_saved(self):
        """My lock went stale; another user takes it over between my save's lock read and its refresh. My save
        must not land: the sheet is theirs now."""
        stale = frappe.utils.add_to_date(frappe.utils.now_datetime(), seconds=-(LOCK_STALE_SECONDS + 60))
        self._seed_lock(self.me, stale)
        with self._other_request_after_my_lock_read(
            self.other,
            lambda: acquire_or_refresh(self.boq, self.sheet, self.cv, self.other, frappe.utils.now_datetime()),
        ) as takeover, self.assertRaises(Exception):
            save_cell_price(boq_name=self.boq, sheet_name=self.sheet, excel_row=34, col_letter="E",
                            committed_version=self.cv, rate=150.0)
        self.assertNotIn("error", takeover, takeover.get("error"))
        self.assertEqual(self._lock_row()["locked_by"], self.other)
        self.assertEqual(frappe.get_all(_PRICING, filters={"boq": self.boq}), [])

    def test_save_overlapping_a_release_of_my_lock_is_not_saved(self):
        """My lock is released (my own leave, or an admin's force-release) between my save's lock read and its
        refresh. Nobody holds the sheet then, so my save fails, as before #1652."""
        self._seed_lock(self.me, frappe.utils.now_datetime())
        with self._other_request_after_my_lock_read(
            self.me, lambda: pricing_lock.release(self.boq, self.sheet, self.cv, self.me)
        ) as release, self.assertRaises(Exception):
            save_cell_price(boq_name=self.boq, sheet_name=self.sheet, excel_row=34, col_letter="E",
                            committed_version=self.cv, rate=150.0)
        self.assertNotIn("error", release, release.get("error"))
        self.assertIsNone(self._lock_row())
        self.assertEqual(frappe.get_all(_PRICING, filters={"boq": self.boq}), [])

    def test_save_overlapping_a_release_and_another_users_first_edit_is_not_saved(self):
        """My fresh lock is released and another user's first edit takes the free sheet, both between my save's
        lock read and its refresh. My save must not land on their lock."""
        self._seed_lock(self.me, frappe.utils.now_datetime())

        def release_then_other_takes_it():
            pricing_lock.release(self.boq, self.sheet, self.cv, self.me, is_admin=True)
            acquire_or_refresh(self.boq, self.sheet, self.cv, self.other, frappe.utils.now_datetime())

        with self._other_request_after_my_lock_read(self.other, release_then_other_takes_it) as other, \
                self.assertRaises(Exception):
            save_cell_price(boq_name=self.boq, sheet_name=self.sheet, excel_row=34, col_letter="E",
                            committed_version=self.cv, rate=150.0)
        self.assertNotIn("error", other, other.get("error"))
        self.assertEqual(self._lock_row()["locked_by"], self.other)
        self.assertEqual(frappe.get_all(_PRICING, filters={"boq": self.boq}), [])

    def test_release_and_another_users_first_edit_wait_for_my_save_that_lost_its_refresh(self):
        """My heartbeat wins the refresh race, so my save goes on after reading that I still hold the lock. A release
        and another user's first edit that start after that read must wait until my save commits: otherwise my save
        lands on their lock."""
        self._seed_lock(self.me, frappe.utils.now_datetime())
        site, sites_path = frappe.local.site, frappe.local.sites_path
        other, threads = {}, []
        real_holder = pricing_lock._committed_holder

        def release_then_other_takes_it():
            pricing_lock.release(self.boq, self.sheet, self.cv, self.me, is_admin=True)
            acquire_or_refresh(self.boq, self.sheet, self.cv, self.other, frappe.utils.now_datetime())

        def read_holder_then_start_the_other_request(name):
            holder = real_holder(name)
            thread = threading.Thread(target=_request_on_own_connection,
                                      args=(site, sites_path, self.other, release_then_other_takes_it, other))
            thread.start()
            thread.join(3)
            threads.append(thread)
            return holder

        try:
            with patch.object(pricing_lock, "_committed_holder", read_holder_then_start_the_other_request), \
                    self._other_request_after_my_lock_read(
                        self.me, lambda: acquire_pricing_lock(self.boq, self.sheet, self.cv)) as heartbeat:
                save_cell_price(boq_name=self.boq, sheet_name=self.sheet, excel_row=34, col_letter="E",
                                committed_version=self.cv, rate=150.0)
                waiting_at_my_commit = bool(threads) and threads[0].is_alive()
                frappe.db.commit()
        finally:
            for thread in threads:
                thread.join(60)
        self.assertNotIn("error", heartbeat, heartbeat.get("error"))
        self.assertEqual(len(threads), 1, "my save's refresh never lost the race")
        self.assertTrue(waiting_at_my_commit, "the release ran before my save committed")
        self.assertNotIn("error", other, other.get("error"))
        self.assertEqual(self._lock_row()["locked_by"], self.other, "their first edit came after my save")
        cur = frappe.get_all(_PRICING, filters={"boq": self.boq, "excel_row": 34,
                             "col_letter": "E", "is_current": 1}, pluck="rate")
        self.assertEqual(cur, [150.0], "my save landed while I held the lock")

    @contextmanager
    def _other_request_after_my_lock_read(self, user, request):
        """Inside the block, `request` runs as `user` on its own connection, and commits, right after this
        connection's first lock read: the moment a save has read the lock and not yet refreshed it.
        Yields the dict its error lands in."""
        site, sites_path = frappe.local.site, frappe.local.sites_path
        out = {}
        real_read = pricing_lock._read_lock
        # A web request's transaction is its connection's first, which psycopg2 opens at REPEATABLE READ. This
        # connection has committed before, and Frappe's later START TRANSACTION runs at the server default
        # (READ COMMITTED), where the overlap would only wait, so the level is set by hand.
        frappe.db.commit()
        frappe.db.sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")

        def read_then_let_the_other_request_run(boq, sheet_name, version):
            lock = real_read(boq, sheet_name, version)
            if "ran" not in out:
                out["ran"] = True
                other = threading.Thread(
                    target=_request_on_own_connection, args=(site, sites_path, user, request, out)
                )
                other.start()
                other.join(60)
                if other.is_alive():
                    out["error"] = "the other request did not end within 60 s"
            return lock

        try:
            with patch.object(pricing_lock, "_read_lock", read_then_let_the_other_request_run):
                yield out
        finally:
            frappe.db.rollback()  # ends an aborted transaction; the next read sees what both requests committed
        self.assertIn("ran", out, "the other request never ran")

    # -- lock_info shapes out of get_priced_rows (PURE READ) ----------------

    def test_lock_info_free(self):
        res = get_priced_rows(boq_name=self.boq, sheet_name=self.sheet)
        self.assertIsNone(res["lock_info"], "free sheet -> lock_info None")
        self.assertIs(res["editable"], True)

    def test_lock_info_mine(self):
        self._seed_lock(self.me, frappe.utils.now_datetime())
        res = get_priced_rows(boq_name=self.boq, sheet_name=self.sheet)
        li = res["lock_info"]
        self.assertIsNotNone(li)
        self.assertTrue(li["is_locked_by_me"], "session user holds it")
        self.assertFalse(li["is_stale"])
        self.assertEqual(li["locked_by_user"], self.me)
        self.assertIs(res["editable"], True, "editable when I hold it")

    def test_lock_info_other_fresh_blocks(self):
        self._seed_lock(self.other, frappe.utils.now_datetime())
        res = get_priced_rows(boq_name=self.boq, sheet_name=self.sheet)
        li = res["lock_info"]
        self.assertFalse(li["is_locked_by_me"], "another user holds it")
        self.assertEqual(li["locked_by_user"], self.other)
        self.assertEqual(li["locked_by_name"], pricing_lock._get_user_full_name(self.other))
        self.assertFalse(li["is_stale"])
        self.assertIs(res["editable"], False, "NOT editable when held fresh by another")
        # PURE READ: the read did not mutate the lock (still exactly one, holder unchanged).
        self.assertEqual(self._lock_count(), 1)
        self.assertEqual(self._lock_row()["locked_by"], self.other)

    def test_lock_info_other_stale_allows(self):
        stale = frappe.utils.add_to_date(
            frappe.utils.now_datetime(), seconds=-(LOCK_STALE_SECONDS + 60)
        )
        self._seed_lock(self.other, stale)
        res = get_priced_rows(boq_name=self.boq, sheet_name=self.sheet)
        li = res["lock_info"]
        self.assertFalse(li["is_locked_by_me"])
        self.assertTrue(li["is_stale"], "another user's lock is stale")
        self.assertIs(res["editable"], True, "a stale lock is acquirable -> editable")
        # get_priced_rows did NOT take over (still held by other; only save_cell_price acquires).
        self.assertEqual(self._lock_row()["locked_by"], self.other)


class TestLockPerSheetIsolation(FrappeTestCase):
    """Single-editor pricing lock -- PER-SHEET isolation (the MIRROR of slice A's same-sheet
    guarantee). Two users editing two DIFFERENT sheets of the SAME BoQ acquire two
    INDEPENDENT locks and never contend.

    TRUE BY CONSTRUCTION: the lock identity is name = sha1(boq \\x00 sheet_name \\x00 version),
    so a different sheet_name => a different primary key => a different lock row => no
    collision. These tests CERTIFY that deterministically (a substitute for a two-user live
    cert, which is not possible on a single local machine) AND guard against a regression
    that drops sheet_name from the identity. They drive BOTH layers: acquire_or_refresh (the
    lock core) AND save_cell_price (the real entry point the frontend calls). A same-sheet
    contrast test proves the lock DOES block -- so the different-sheet passes are meaningful.

    TWO committed sheets on ONE boq; sheet A carries a trailing space (#152). me = the
    session user (the real save_cell_price saver); other = a second real User holding the
    OTHER sheet via acquire_or_refresh -- mirroring the existing lock suite, which never
    frappe.set_user()s (so the suite is never left on a switched user). Driving me's save
    through the real save_cell_price endpoint still proves isolation at the layer the
    frontend calls; other-as-holder via acquire_or_refresh is permission-agnostic.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.test_project = _make_project()
        boq = frappe.new_doc("BOQs")
        boq.project = cls.test_project.name
        boq.boq_name = "Pricing Lock Isolation Test BoQ"
        boq.tax_treatment = "Pre-tax"
        boq.insert(set_name=fixture_boq_name("PRICING"), ignore_permissions=True)
        frappe.db.commit()
        cls.boq = boq.name
        cls.cv = 1
        cls.sheet_a = "Iso Sheet A "  # VERBATIM trailing space (#152)
        cls.sheet_b = "Iso Sheet B"
        # TWO committed sheets on the SAME boq -- the helper keys on (boq, sheet_name), so two
        # distinct names build two distinct committed sheets + node sets on the one BOQs.
        cls.fixture_a = build_committed_sheet_fixture(cls.boq, cls.sheet_a, commit_version=cls.cv)
        cls.fixture_b = build_committed_sheet_fixture(cls.boq, cls.sheet_b, commit_version=cls.cv)
        # MANDATORY amount-formula gate: BOTH committed sheets carry amount cols F/I -> declare
        # covering formulas on EACH so save_cell_price reaches the lock logic on either sheet.
        _declare_fixture_amount_formulas(cls.boq, cls.sheet_a, cls.cv)
        _declare_fixture_amount_formulas(cls.boq, cls.sheet_b, cls.cv)
        # Slice G2b: categorise the rate-editable rows on BOTH sheets so the category gate passes.
        _categorise_fixture_eligible_rows(cls.boq, cls.sheet_a, cls.cv)
        _categorise_fixture_eligible_rows(cls.boq, cls.sheet_b, cls.cv)
        cls.me = frappe.session.user
        cls.other = frappe.db.get_value(
            "User", {"name": ["not in", [cls.me, "Guest"]], "enabled": 1}, "name"
        )
        assert cls.other, "need a second real User to play the competing lock holder"

    @classmethod
    def tearDownClass(cls):
        # cleanup_committed_fixture deletes ALL nodes/sheets/pricing for the boq -> BOTH sheets.
        frappe.db.delete(_LOCK_DT, {"boq": cls.boq})
        cleanup_committed_fixture(cls.boq)
        purge_boq(cls.boq)
        _cleanup_project(cls.test_project.name)
        super().tearDownClass()

    def setUp(self):
        frappe.db.delete(_PRICING, {"boq": self.boq})
        frappe.db.delete(_LOCK_DT, {"boq": self.boq})
        frappe.db.commit()

    # -- helpers ------------------------------------------------------------

    def _lock_row(self, sheet_name):
        name = _lock_identity(self.boq, sheet_name, self.cv)
        return frappe.db.get_value(
            _LOCK_DT, name, ["locked_by", "last_edit_at"], as_dict=True
        )

    def _boq_lock_count(self):
        return frappe.db.count(_LOCK_DT, {"boq": self.boq})

    # -- Test 1: identity is per-(sheet, version) ---------------------------

    def test_lock_identity_is_per_sheet_and_per_version(self):
        """The construction proof: the deterministic lock name is keyed on sheet_name AND
        committed_version -- a one-liner guard against a regression dropping either."""
        ia = _lock_identity(self.boq, self.sheet_a, self.cv)
        ib = _lock_identity(self.boq, self.sheet_b, self.cv)
        ia_v2 = _lock_identity(self.boq, self.sheet_a, self.cv + 1)
        self.assertNotEqual(ia, ib, "different sheet_name -> different lock identity")
        self.assertNotEqual(ia, ia_v2, "different committed_version -> different lock identity")
        self.assertNotEqual(ib, ia_v2)

    # -- Test 2: two users, two sheets, both acquire, no contention ---------

    def test_two_users_two_sheets_both_acquire_no_contention(self):
        """acquire_or_refresh layer: me holds A, other holds B -- two independent rows, and
        neither acquire touched/blocked the other."""
        now = frappe.utils.now_datetime()
        # me acquires sheet A.
        acquire_or_refresh(self.boq, self.sheet_a, self.cv, self.me, now)
        frappe.db.commit()
        row_a = self._lock_row(self.sheet_a)
        self.assertIsNotNone(row_a, "sheet A lock acquired")
        self.assertEqual(row_a["locked_by"], self.me)
        a_edit_at = row_a["last_edit_at"]

        # other acquires sheet B -- must SUCCEED (no throw) despite me holding A.
        acquire_or_refresh(self.boq, self.sheet_b, self.cv, self.other, now)
        frappe.db.commit()
        row_b = self._lock_row(self.sheet_b)
        self.assertIsNotNone(row_b, "sheet B lock acquired independently (me holding A did not block)")
        self.assertEqual(row_b["locked_by"], self.other)

        # TWO distinct lock rows for this boq, with distinct identities.
        self.assertEqual(self._boq_lock_count(), 2, "two independent locks -- no collision")
        self.assertNotEqual(
            _lock_identity(self.boq, self.sheet_a, self.cv),
            _lock_identity(self.boq, self.sheet_b, self.cv),
        )

        # NO CONTENTION: other's sheet-B acquire did NOT touch sheet A (holder + timestamp).
        row_a_after = self._lock_row(self.sheet_a)
        self.assertEqual(row_a_after["locked_by"], self.me, "sheet A holder unchanged by B's acquire")
        self.assertEqual(
            frappe.utils.get_datetime(row_a_after["last_edit_at"]),
            frappe.utils.get_datetime(a_edit_at),
            "sheet A last_edit_at untouched by sheet B's acquire",
        )

    def test_read_lock_info_is_independent_per_sheet(self):
        """Cross-check via read_lock_info: each user sees their OWN sheet as theirs and the
        OTHER's sheet as not-theirs -- the locks are independent per sheet."""
        now = frappe.utils.now_datetime()
        acquire_or_refresh(self.boq, self.sheet_a, self.cv, self.me, now)
        acquire_or_refresh(self.boq, self.sheet_b, self.cv, self.other, now)
        frappe.db.commit()

        # other looking at sheet A: held by me, NOT by other.
        li_a = read_lock_info(self.boq, self.sheet_a, self.cv, self.other, now)
        self.assertIsNotNone(li_a)
        self.assertFalse(li_a["is_locked_by_me"], "sheet A is not other's")
        self.assertEqual(li_a["locked_by_user"], self.me)

        # me looking at sheet B: held by other, NOT by me.
        li_b = read_lock_info(self.boq, self.sheet_b, self.cv, self.me, now)
        self.assertIsNotNone(li_b)
        self.assertFalse(li_b["is_locked_by_me"], "sheet B is not mine")
        self.assertEqual(li_b["locked_by_user"], self.other)

        # Each user sees their OWN sheet as theirs.
        self.assertTrue(
            read_lock_info(self.boq, self.sheet_a, self.cv, self.me, now)["is_locked_by_me"],
            "me sees sheet A as mine",
        )
        self.assertTrue(
            read_lock_info(self.boq, self.sheet_b, self.cv, self.other, now)["is_locked_by_me"],
            "other sees sheet B as theirs",
        )

    # -- Test 3: same isolation at the save_cell_price entry point ----------

    def test_save_cell_price_isolation_across_sheets(self):
        """The real frontend path: me drives save_cell_price on sheet A while other holds
        sheet B -- the save succeeds (acquires A for me), and sheet B's lock is undisturbed."""
        now = frappe.utils.now_datetime()
        # other independently holds sheet B (fresh) via the lock core.
        acquire_or_refresh(self.boq, self.sheet_b, self.cv, self.other, now)
        frappe.db.commit()
        b_before = self._lock_row(self.sheet_b)

        # me drives the REAL endpoint on sheet A -- must SUCCEED despite other holding B.
        save_cell_price(boq_name=self.boq, sheet_name=self.sheet_a, excel_row=34,
                        col_letter="E", committed_version=self.cv, rate=150.0)

        # me's save acquired sheet A's lock for me...
        row_a = self._lock_row(self.sheet_a)
        self.assertIsNotNone(row_a, "save_cell_price acquired sheet A's lock")
        self.assertEqual(row_a["locked_by"], self.me, "holder is the saver (session user)")
        # ...and wrote a current pricing row on sheet A (the save was NOT blocked by B's lock).
        cur = frappe.get_all(
            _PRICING,
            filters={"boq": self.boq, "sheet_name": self.sheet_a, "excel_row": 34,
                     "col_letter": "E", "is_current": 1},
            pluck="rate",
        )
        self.assertEqual(cur, [150.0], "sheet A price written -- not blocked by sheet B's lock")

        # sheet B's lock is UNDISTURBED by me's save on sheet A (holder + timestamp).
        b_after = self._lock_row(self.sheet_b)
        self.assertEqual(b_after["locked_by"], self.other, "sheet B still held by other")
        self.assertEqual(
            frappe.utils.get_datetime(b_after["last_edit_at"]),
            frappe.utils.get_datetime(b_before["last_edit_at"]),
            "sheet B last_edit_at untouched by the sheet A save",
        )
        # TWO independent locks now exist (A=me via the endpoint, B=other).
        self.assertEqual(self._boq_lock_count(), 2)

    # -- Test 4: same-sheet STILL contends (the contrast guard) -------------

    def test_same_sheet_still_contends_contrast_guard(self):
        """CONTRAST: the SAME sheet (A) DOES still contend -- proves the different-sheet tests
        pass BECAUSE the sheets differ, not because the lock never blocks. Driven through the
        real save_cell_price endpoint: other holds A fresh -> me's save on A is rejected."""
        now = frappe.utils.now_datetime()
        acquire_or_refresh(self.boq, self.sheet_a, self.cv, self.other, now)  # other holds A fresh
        frappe.db.commit()
        with self.assertRaises(frappe.ValidationError) as ctx:
            save_cell_price(boq_name=self.boq, sheet_name=self.sheet_a, excel_row=34,
                            col_letter="E", committed_version=self.cv, rate=150.0)
        self.assertIn(
            _LOCK_HELD_MARKER, str(ctx.exception),
            "same-sheet save by another user is REJECTED -- the lock DOES block",
        )
        # The reject mutated nothing: sheet A is still held by other (unchanged).
        self.assertEqual(self._lock_row(self.sheet_a)["locked_by"], self.other)


class TestGetCommittedSheetGrid(FrappeTestCase):
    """The faithful committed-grid read for the read-only general-specs view.

    Seeds two committed grids DIRECTLY (no commit pipeline run): a CONFIGURED data sheet
    (non-empty column_role_map etc.) and an EMPTY-CONFIG general-specs sheet (empty
    column_role_map -- the SOW shape) -- proving the row return is NEVER gated on config.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.test_project = _make_project()
        cls.cv = 1

        boq = frappe.new_doc("BOQs")
        boq.project = cls.test_project.name
        boq.boq_name = "TEST faithful grid BoQ"
        boq.insert(set_name=fixture_boq_name("PRICING"), ignore_permissions=True, ignore_links=True)
        cls.boq = boq.name

        # (1) CONFIGURED sheet -- a non-empty column-config snapshot + 2 grid rows.
        cls.cfg_sheet = "Electrical"
        cls._make_grid(
            cls.cfg_sheet,
            rows=[
                {"row_number": 5, "cells": {"A": "1.1", "B": "Cabling", "C": 12}},
                {"row_number": 6, "cells": {"A": "1.2", "B": "Trunking", "C": 8}},
            ],
        )
        cls._make_boq_sheet(
            cls.cfg_sheet,
            column_role_map={"A": {"role": "sl_no", "area": None},
                             "B": {"role": "description", "area": None}},
            column_headers={"A": "Sl.No", "B": "Description"},
            area_dimensions=["Phase 1"],
            header_row=2,
            header_row_count=1,
        )

        # (2) EMPTY-CONFIG general-specs sheet -- the SOW shape (empty maps), rows still present.
        cls.gen_sheet = "SOW"
        cls._make_grid(
            cls.gen_sheet,
            rows=[
                {"row_number": 1, "cells": {"A": "Scope of Work"}},
                {"row_number": 2, "cells": {"A": "1. General", "B": "All works as per drawings"}},
                {"row_number": 3, "cells": {"A": "2. Exclusions"}},
            ],
        )
        cls._make_boq_sheet(
            cls.gen_sheet,
            column_role_map={},
            column_headers={},
            area_dimensions=[],
            header_row=0,
            header_row_count=1,
        )
        frappe.db.commit()

    @classmethod
    def _make_grid(cls, sheet_name, rows):
        grid = frappe.new_doc("BoQ Committed Sheet Grid")
        grid.boq = cls.boq
        grid.source_sheet_name = sheet_name
        grid.commit_version = cls.cv
        grid.is_current = 1
        grid.committed_at = "2026-06-21 10:00:00"
        # Seed rows OUT of row_order to prove the order_by row_order asc.
        for order, r in reversed(list(enumerate(rows))):
            grid.append("rows", {
                "row_number": r["row_number"],
                "row_order": order,
                "cells": r["cells"],
            })
        grid.insert(ignore_permissions=True, ignore_links=True)
        return grid.name

    @classmethod
    def _make_boq_sheet(cls, sheet_name, column_role_map, column_headers,
                        area_dimensions, header_row, header_row_count):
        bs = frappe.new_doc("BoQ Sheet")
        bs.boq = cls.boq
        bs.sheet_name = sheet_name
        bs.sheet_order = 0
        bs.commit_version = cls.cv
        bs.is_current = 1
        # JSON fields stored as json.dumps strings (the commit pipeline's pattern).
        bs.column_role_map = json.dumps(column_role_map)
        bs.column_headers = json.dumps(column_headers)
        bs.area_dimensions = json.dumps(area_dimensions)
        bs.header_row = header_row
        bs.header_row_count = header_row_count
        bs.insert(ignore_permissions=True, ignore_links=True)
        return bs.name

    @classmethod
    def tearDownClass(cls):
        purge_docs("BoQ Committed Sheet Grid", {"boq": cls.boq})
        purge_docs("BoQ Sheet", {"boq": cls.boq})
        purge_boq(cls.boq)
        _cleanup_project(cls.test_project.name)
        super().tearDownClass()

    def test_configured_sheet_returns_rows_and_config(self):
        res = get_committed_sheet_grid(self.boq, self.cfg_sheet, self.cv)
        # Rows returned in row_order (seeded reversed) -> ascending by row_number here.
        self.assertEqual([r["row_number"] for r in res["rows"]], [5, 6])
        self.assertEqual(res["rows"][0]["cells"], {"A": "1.1", "B": "Cabling", "C": 12})
        # Config snapshot parsed back to Python objects.
        self.assertEqual(res["column_role_map"]["A"], {"role": "sl_no", "area": None})
        self.assertEqual(res["column_headers"], {"A": "Sl.No", "B": "Description"})
        self.assertEqual(res["area_dimensions"], ["Phase 1"])
        self.assertEqual(res["header_row"], 2)
        self.assertEqual(res["header_row_count"], 1)

    def test_empty_config_general_specs_returns_rows(self):
        """THE empty-config case: a general-specs sheet (SOW shape) with an empty
        column_role_map STILL returns its grid rows -- the return is never config-gated."""
        res = get_committed_sheet_grid(self.boq, self.gen_sheet, self.cv)
        self.assertEqual(len(res["rows"]), 3, "all 3 grid rows returned despite empty config")
        self.assertEqual([r["row_number"] for r in res["rows"]], [1, 2, 3])
        self.assertEqual(res["rows"][1]["cells"], {"A": "1. General", "B": "All works as per drawings"})
        # Config is empty -- and that is fine, not an error.
        self.assertEqual(res["column_role_map"], {})
        self.assertEqual(res["column_headers"], {})
        self.assertEqual(res["area_dimensions"], [])

    def test_missing_args_throw(self):
        with self.assertRaises(frappe.ValidationError):
            get_committed_sheet_grid(None, self.gen_sheet, self.cv)
        with self.assertRaises(frappe.ValidationError):
            get_committed_sheet_grid(self.boq, None, self.cv)
        with self.assertRaises(frappe.ValidationError):
            get_committed_sheet_grid(self.boq, self.gen_sheet, None)

    def test_unknown_boq_throws(self):
        with self.assertRaises(frappe.ValidationError):
            get_committed_sheet_grid("BOQ-DOES-NOT-EXIST-999", self.gen_sheet, self.cv)

    def test_unknown_sheet_or_version_throws(self):
        with self.assertRaises(frappe.ValidationError):
            get_committed_sheet_grid(self.boq, "Nonexistent Sheet", self.cv)
        with self.assertRaises(frappe.ValidationError):
            get_committed_sheet_grid(self.boq, self.gen_sheet, 999)


class TestPriceabilityGuard(FrappeTestCase):
    """Slice 3e: save_cell_price rejects a rate on a NON-priceable committed row (node_type
    'Other') by default, and ACCEPTS it only when allow_non_priceable is asserted. Reuses the
    shared committed fixture (Preamble row 6 + Line Items 34/35) and ADDS one 'Other' node
    (a note row) at source_row 50 -- seeded in THIS class's own setup (the shared builder is
    untouched). Also asserts node_type now rides the delivered committed/priced row."""

    OTHER_ROW = 50  # the Other node's Excel source_row_number

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.test_project = _make_project()
        boq = frappe.new_doc("BOQs")
        boq.project = cls.test_project.name
        boq.boq_name = "Priceability Guard Test BoQ"
        boq.insert(set_name=fixture_boq_name("PRICING"), ignore_permissions=True)
        frappe.db.commit()
        cls.boq = boq.name
        cls.sheet = "Guard Fix "  # VERBATIM trailing space (#152)
        cls.cv = 1
        cls.fixture = build_committed_sheet_fixture(cls.boq, cls.sheet, commit_version=cls.cv)

        # ADD an 'Other' (non-priceable) node to the SAME committed sheet -- a note row.
        # boq auto-fills from sheet (P4-2); Other carries no qty/level/parent requirement.
        other = frappe.new_doc("BOQ Nodes")
        other.sheet = cls.fixture["bqsh"]
        other.node_type = "Other"
        other.row_class = "note"
        other.description = "NOTE: rates are exclusive of taxes"
        other.sort_order = 3
        other.source_row_number = cls.OTHER_ROW
        other.commit_version = cls.cv
        other.is_current = 1
        other.committed_at = frappe.utils.now()
        other.insert(ignore_permissions=True)
        cls.other_node = other.name
        frappe.db.commit()
        # MANDATORY amount-formula gate: declare covering formulas so the sheet is formula-COMPLETE
        # -- the formula gate fires BEFORE the priceability block, so without this the formula
        # throw would PRE-EMPT the priceability throw and these tests would assert the wrong
        # message. With the sheet complete, save_cell_price reaches the priceability check.
        _declare_fixture_amount_formulas(cls.boq, cls.sheet, cls.cv)
        # Slice G2b: categorise the fixture's rate-editable rows so save reaches the priceability
        # check (the category gate sits between the formula gate and priceability).
        _categorise_fixture_eligible_rows(cls.boq, cls.sheet, cls.cv)

    @classmethod
    def tearDownClass(cls):
        cleanup_committed_fixture(cls.boq)
        purge_boq(cls.boq)
        _cleanup_project(cls.test_project.name)
        super().tearDownClass()

    def setUp(self):
        frappe.db.delete(_PRICING, {"boq": self.boq})
        frappe.db.delete(_LOCK_DT, {"boq": self.boq})
        frappe.db.commit()

    def _price_count(self, excel_row):
        return frappe.db.count(
            _PRICING, {"boq": self.boq, "sheet_name": self.sheet, "excel_row": excel_row}
        )

    def _lock_count(self):
        return frappe.db.count(_LOCK_DT, {"boq": self.boq})

    # -- the guard: non-priceable rejected without override --------------------

    def test_non_priceable_rejected_without_override(self):
        with self.assertRaises(frappe.ValidationError) as ctx:
            save_cell_price(
                boq_name=self.boq, sheet_name=self.sheet, excel_row=self.OTHER_ROW,
                col_letter="E", committed_version=self.cv, rate=99.0,
            )
        self.assertIn("not priceable", str(ctx.exception).lower())
        # A rejected write mutated NOTHING -- no price row AND the lock was never acquired
        # (the guard sits BEFORE acquire_or_refresh).
        self.assertEqual(self._price_count(self.OTHER_ROW), 0, "no price row written")
        self.assertEqual(self._lock_count(), 0, "the lock was not acquired on a rejected write")

    # -- the override: non-priceable accepted with allow_non_priceable ---------

    def test_non_priceable_accepted_with_override(self):
        res = save_cell_price(
            boq_name=self.boq, sheet_name=self.sheet, excel_row=self.OTHER_ROW,
            col_letter="E", committed_version=self.cv, rate=99.0,
            allow_non_priceable=True,
        )
        self.assertTrue(res["ok"])
        cur = frappe.get_all(
            _PRICING,
            filters={"boq": self.boq, "sheet_name": self.sheet, "excel_row": self.OTHER_ROW,
                     "col_letter": "E", "committed_version": self.cv, "is_current": 1},
            fields=["rate", "node", "is_filled"],
        )
        self.assertEqual(len(cur), 1, "the override accepted the write -> one current price row")
        self.assertEqual(cur[0]["rate"], 99.0)
        self.assertEqual(cur[0]["node"], self.other_node, "stores the resolved Other node pointer")

    def test_override_accepts_http_string_true(self):
        # HTTP coercion: the whitelisted endpoint receives a STRING. "true" must read truthy.
        res = save_cell_price(
            boq_name=self.boq, sheet_name=self.sheet, excel_row=self.OTHER_ROW,
            col_letter="E", committed_version=self.cv, rate=12.0,
            allow_non_priceable="true",
        )
        self.assertTrue(res["ok"])
        self.assertEqual(self._price_count(self.OTHER_ROW), 1)

    # -- priceable rows save normally either way (regression) ------------------

    def test_priceable_saves_without_override(self):
        res = save_cell_price(
            boq_name=self.boq, sheet_name=self.sheet, excel_row=34, col_letter="E",
            committed_version=self.cv, rate=150.0, area="Phase 1",
        )
        self.assertTrue(res["ok"])
        self.assertEqual(self._price_count(34), 1)

    def test_priceable_saves_with_override_too(self):
        # The override does not break a priceable save (it just isn't needed there).
        res = save_cell_price(
            boq_name=self.boq, sheet_name=self.sheet, excel_row=34, col_letter="E",
            committed_version=self.cv, rate=150.0, area="Phase 1", allow_non_priceable=True,
        )
        self.assertTrue(res["ok"])
        self.assertEqual(self._price_count(34), 1)

    # -- node_type rides the delivered row (the gate's data dependency) --------

    def test_node_type_on_committed_and_priced_rows(self):
        committed = get_committed_rows(boq_name=self.boq, sheet_name=self.sheet)
        by_row = {r["source_row_number"]: r for r in committed["rows"]}
        self.assertIn("node_type", by_row[6], "node_type is surfaced on the committed row")
        self.assertEqual(by_row[6]["node_type"], "Preamble")
        self.assertEqual(by_row[34]["node_type"], "Line Item")
        self.assertEqual(by_row[self.OTHER_ROW]["node_type"], "Other")
        # get_priced_rows passes the committed rows through -> node_type rides it too.
        priced = get_priced_rows(boq_name=self.boq, sheet_name=self.sheet)
        p_by_row = {r["source_row_number"]: r for r in priced["rows"]}
        self.assertEqual(p_by_row[self.OTHER_ROW]["node_type"], "Other")


class TestPreambleQtyBearingGuard(FrappeTestCase):
    """The ASYMMETRIC rate-edit gate (owner-locked): on save_cell_price,
      - a ZERO-QTY PREAMBLE is rejected (read-only) unless override;
      - a QTY-BEARING PREAMBLE (scalar qty OR any per-area qty non-zero) is accepted;
      - a LINE ITEM is ALWAYS accepted (a zero-qty Line Item is a valid rate-only line);
      - a non-priceable type ("Other") is rejected unless override (unchanged);
      - allow_non_priceable unlocks BOTH a zero-qty Preamble AND a non-priceable type.

    Reuses the shared committed fixture (Preamble row 6 is ZERO-QTY; Line Items 34/35 are
    qty-bearing) and ADDS, in THIS class's setup: a qty-bearing Preamble (scalar qty, row 7),
    a qty-bearing-via-area Preamble (scalar qty 0 + a non-zero BOQ Node Qty By Area child,
    row 8), a ZERO-QTY Line Item (row 51), and an 'Other' node (row 52). The shared builder is
    untouched. sheet_name carries a trailing space (#152)."""

    QTY_PREAMBLE_ROW = 7      # Preamble, scalar qty non-zero -> editable
    AREA_PREAMBLE_ROW = 8     # Preamble, scalar qty 0 but a non-zero per-area child -> editable
    ZERO_LINE_ITEM_ROW = 51   # Line Item, zero qty -> STILL editable (rate-only)
    OTHER_ROW = 52            # Other -> non-priceable, rejected unless override
    ZERO_PREAMBLE_ROW = 6     # the shared fixture's Preamble (zero-qty) -> read-only

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.test_project = _make_project()
        boq = frappe.new_doc("BOQs")
        boq.project = cls.test_project.name
        boq.boq_name = "Preamble Qty Gate Test BoQ"
        boq.insert(set_name=fixture_boq_name("PRICING"), ignore_permissions=True)
        frappe.db.commit()
        cls.boq = boq.name
        cls.sheet = "Qty Gate "  # VERBATIM trailing space (#152)
        cls.cv = 1
        cls.fixture = build_committed_sheet_fixture(cls.boq, cls.sheet, commit_version=cls.cv)
        bqsh = cls.fixture["bqsh"]
        now = frappe.utils.now()

        def _node(node_type, row_class, source_row, sort_order, qty=None, area_qty=None, level=None):
            n = frappe.new_doc("BOQ Nodes")
            n.sheet = bqsh
            n.node_type = node_type
            n.row_class = row_class
            n.description = f"{node_type} @ {source_row}"
            n.sort_order = sort_order
            n.source_row_number = source_row
            if qty is not None:
                n.qty = qty
            if level is not None:
                n.level = level
            n.commit_version = cls.cv
            n.is_current = 1
            n.committed_at = now
            if area_qty is not None:
                for area_name, q in area_qty.items():
                    n.append("qty_by_area", {"area_name": area_name, "qty": q})
            n.insert(ignore_permissions=True)
            return n.name

        # Preamble WITH a scalar qty -> editable.
        cls.qty_preamble = _node("Preamble", "preamble", cls.QTY_PREAMBLE_ROW, 4, qty=10.0, level=1)
        # Preamble with scalar qty 0 but a NON-ZERO per-area child -> editable (the child read).
        cls.area_preamble = _node(
            "Preamble", "preamble", cls.AREA_PREAMBLE_ROW, 5, qty=0.0, level=1,
            area_qty={"Phase 1": 0.0, "Phase 2": 7.0},
        )
        # Line Item with ZERO qty (and a zero per-area child) -> STILL editable (rate-only).
        cls.zero_line_item = _node(
            "Line Item", "line_item", cls.ZERO_LINE_ITEM_ROW, 6, qty=0.0,
            area_qty={"Phase 1": 0.0, "Phase 2": 0.0},
        )
        # A non-priceable 'Other' node -> rejected unless override.
        cls.other_node = _node("Other", "note", cls.OTHER_ROW, 7)
        frappe.db.commit()
        # MANDATORY amount-formula gate: declare covering formulas so the sheet is formula-COMPLETE
        # -- the formula gate fires BEFORE the qty/priceability block, so without this it would
        # PRE-EMPT the qty-gate throws these tests assert. With the sheet complete, save_cell_price
        # reaches the asymmetric qty gate.
        _declare_fixture_amount_formulas(cls.boq, cls.sheet, cls.cv)
        # Slice G2b: categorise the rate-editable rows so save reaches the qty/priceability check
        # (rows 7/8/51 + the base fixture line items; the qty-less Preamble 6 is not rate-editable).
        _categorise_fixture_eligible_rows(cls.boq, cls.sheet, cls.cv)

    @classmethod
    def tearDownClass(cls):
        cleanup_committed_fixture(cls.boq)
        purge_boq(cls.boq)
        _cleanup_project(cls.test_project.name)
        super().tearDownClass()

    def setUp(self):
        frappe.db.delete(_PRICING, {"boq": self.boq})
        frappe.db.delete(_LOCK_DT, {"boq": self.boq})
        frappe.db.commit()

    def _price_count(self, excel_row):
        return frappe.db.count(
            _PRICING, {"boq": self.boq, "sheet_name": self.sheet, "excel_row": excel_row}
        )

    def _lock_count(self):
        return frappe.db.count(_LOCK_DT, {"boq": self.boq})

    def _save(self, excel_row, **kw):
        return save_cell_price(
            boq_name=self.boq, sheet_name=self.sheet, excel_row=excel_row,
            col_letter="E", committed_version=self.cv, rate=99.0, **kw,
        )

    # -- Preamble: zero-qty rejected, qty-bearing accepted ---------------------

    def test_zero_qty_preamble_rejected_without_override(self):
        with self.assertRaises(frappe.ValidationError) as ctx:
            self._save(self.ZERO_PREAMBLE_ROW)
        self.assertIn("not priceable", str(ctx.exception).lower())
        # A rejected write mutated NOTHING (the guard sits BEFORE acquire_or_refresh).
        self.assertEqual(self._price_count(self.ZERO_PREAMBLE_ROW), 0, "no price row written")
        self.assertEqual(self._lock_count(), 0, "the lock was not acquired on a rejected write")

    def test_qty_bearing_preamble_accepted_scalar_qty(self):
        res = self._save(self.QTY_PREAMBLE_ROW)
        self.assertTrue(res["ok"])
        self.assertEqual(self._price_count(self.QTY_PREAMBLE_ROW), 1)

    def test_qty_bearing_preamble_accepted_via_area_child(self):
        # scalar qty is 0 but a per-area child qty is non-zero -> the child read makes it editable.
        res = self._save(self.AREA_PREAMBLE_ROW)
        self.assertTrue(res["ok"])
        self.assertEqual(self._price_count(self.AREA_PREAMBLE_ROW), 1)

    def test_zero_qty_preamble_accepted_with_override(self):
        res = self._save(self.ZERO_PREAMBLE_ROW, allow_non_priceable=True)
        self.assertTrue(res["ok"])
        self.assertEqual(self._price_count(self.ZERO_PREAMBLE_ROW), 1)

    # -- Line Item: always editable, even at zero qty (rate-only) --------------

    def test_zero_qty_line_item_accepted_without_override(self):
        res = self._save(self.ZERO_LINE_ITEM_ROW)
        self.assertTrue(res["ok"], "a zero-qty Line Item is a valid rate-only line -> editable")
        self.assertEqual(self._price_count(self.ZERO_LINE_ITEM_ROW), 1)

    def test_qty_bearing_line_item_accepted(self):
        # the shared fixture's Line Item 34 (qty-bearing) -- unchanged behaviour.
        res = self._save(34, area="Phase 1")
        self.assertTrue(res["ok"])
        self.assertEqual(self._price_count(34), 1)

    # -- non-priceable type: unchanged (rejected unless override) --------------

    def test_other_type_rejected_without_override(self):
        with self.assertRaises(frappe.ValidationError) as ctx:
            self._save(self.OTHER_ROW)
        self.assertIn("not priceable", str(ctx.exception).lower())
        self.assertEqual(self._price_count(self.OTHER_ROW), 0)

    def test_other_type_accepted_with_override(self):
        res = self._save(self.OTHER_ROW, allow_non_priceable=True)
        self.assertTrue(res["ok"])
        self.assertEqual(self._price_count(self.OTHER_ROW), 1)


class TestQtyBearingRelocation(FrappeTestCase):
    """Slice G1: the committed-node qty-bearing test was RELOCATED from pricing.py DOWN to the
    service layer (persist.node_is_qty_bearing / persist.is_nonzero_qty). This slice is
    behaviour-PRESERVING; the end-to-end guard behaviour is pinned by TestPreambleQtyBearingGuard
    (unchanged). These tests pin the relocation SEAM itself:

      (a) IDENTITY -- pricing.py uses the RELOCATED function object, not a copy, and the old
          private names are gone (so there is exactly ONE definition, no drift).
      (b) NEGATIVE -- a qty-less Preamble is still non-priceable via the moved logic (the guard
          still bites).
      (c) POSITIVE -- a qty-bearing Preamble and a zero-qty Line Item are still priceable.

    The predicate _node_priceable_without_override IS the logic behind save_cell_price's
    priceability guard; testing it directly is the tightest test of the relocation. The qty-0
    child read on a synthetic node name safely returns [] (no fixture needed)."""

    def test_relocated_function_is_shared_not_copied(self):
        # (a) pricing.py imported the relocated name -- it MUST be the SAME object as persist's.
        self.assertIs(pricing.node_is_qty_bearing, persist.node_is_qty_bearing)
        # No lingering private copy in pricing.py (proves there is not a second definition).
        self.assertFalse(hasattr(pricing, "_node_is_qty_bearing"))
        self.assertFalse(hasattr(pricing, "_is_nonzero_qty"))

    def test_is_nonzero_qty_semantics_unchanged(self):
        # is_nonzero_qty: finite non-zero number (incl. negative) True; 0/None/bool/non-numeric False.
        self.assertTrue(persist.is_nonzero_qty(5.0))
        self.assertTrue(persist.is_nonzero_qty(-3))
        self.assertFalse(persist.is_nonzero_qty(0))
        self.assertFalse(persist.is_nonzero_qty(0.0))
        self.assertFalse(persist.is_nonzero_qty(None))
        self.assertFalse(persist.is_nonzero_qty(True))   # a bool is not a qty
        self.assertFalse(persist.is_nonzero_qty("5"))    # non-numeric

    def test_qtyless_preamble_not_priceable(self):
        # (b) NEGATIVE -- scalar qty 0 and no per-area child (synthetic node -> child read []) -> False.
        self.assertFalse(persist.node_is_qty_bearing("nonexistent-node-G1", 0))
        self.assertFalse(
            pricing._node_priceable_without_override("Preamble", "nonexistent-node-G1", 0)
        )

    def test_qty_bearing_preamble_and_zero_qty_line_item_priceable(self):
        # (c) POSITIVE -- a scalar-qty Preamble is priceable; a zero-qty Line Item is ALWAYS
        # priceable (the rate-only line); a non-priceable "Other" stays non-priceable.
        self.assertTrue(persist.node_is_qty_bearing("nonexistent-node-G1", 10.0))  # scalar path, no DB
        self.assertTrue(
            pricing._node_priceable_without_override("Preamble", "nonexistent-node-G1", 10.0)
        )
        self.assertTrue(
            pricing._node_priceable_without_override("Line Item", "nonexistent-node-G1", 0)
        )
        self.assertFalse(
            pricing._node_priceable_without_override("Other", "nonexistent-node-G1", 10.0)
        )


class TestRowRemark(FrappeTestCase):
    """Slice 4a: the per-ROW remark layer (BoQ Cell Remark) -- save_row_remark + the
    get_priced_rows merge. Reuses the shared per-area committed fixture (line items at
    excel_row 34/35). sheet_name carries a trailing space (#152). Each test starts with a
    clean remark layer + lock (the committed fixture persists)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.test_project = _make_project()
        boq = frappe.new_doc("BOQs")
        boq.project = cls.test_project.name
        boq.boq_name = "Row-Remark Test BoQ"
        boq.tax_treatment = "Pre-tax"
        boq.insert(set_name=fixture_boq_name("PRICING"), ignore_permissions=True)
        frappe.db.commit()
        cls.boq = boq.name
        cls.sheet = "Remark Fix "  # VERBATIM trailing space (#152)
        cls.cv = 1
        cls.fixture = build_committed_sheet_fixture(cls.boq, cls.sheet, commit_version=cls.cv)
        cls.me = frappe.session.user
        cls.other = frappe.db.get_value(
            "User", {"name": ["not in", [cls.me, "Guest"]], "enabled": 1}, "name"
        )
        assert cls.other, "need a second real User to play the competing lock holder"

    @classmethod
    def tearDownClass(cls):
        frappe.db.delete(_LOCK_DT, {"boq": cls.boq})
        frappe.db.delete(_REMARK_DT, {"boq": cls.boq})
        cleanup_committed_fixture(cls.boq)
        purge_boq(cls.boq)
        _cleanup_project(cls.test_project.name)
        super().tearDownClass()

    def setUp(self):
        frappe.db.delete(_REMARK_DT, {"boq": self.boq})
        frappe.db.delete(_LOCK_DT, {"boq": self.boq})
        frappe.db.commit()

    # -- helpers ------------------------------------------------------------

    def _current(self, excel_row):
        return frappe.get_all(
            _REMARK_DT,
            filters={"boq": self.boq, "sheet_name": self.sheet, "excel_row": excel_row,
                     "committed_version": self.cv, "is_current": 1},
            fields=["name", "remark", "remark_version", "description"],
        )

    def _seed_lock(self, user):
        acquire_or_refresh(self.boq, self.sheet, self.cv, user, frappe.utils.now_datetime())
        frappe.db.commit()

    # -- POSITIVE -----------------------------------------------------------

    def test_save_creates_current_remark_v1(self):
        res = save_row_remark(boq_name=self.boq, sheet_name=self.sheet, excel_row=34,
                              committed_version=self.cv, remark="check the quantity",
                              description="cable 1.1.2")
        self.assertTrue(res["ok"])
        self.assertEqual(res["remark_version"], 1)
        self.assertEqual(res["froze_prior"], 0, "first save freezes nothing")
        self.assertFalse(res["cleared"])
        cur = self._current(34)
        self.assertEqual(len(cur), 1, "exactly one current remark record")
        self.assertEqual(cur[0]["remark"], "check the quantity")
        self.assertEqual(cur[0]["description"], "cable 1.1.2", "guard carried, not branched on")

    def test_resave_freezes_prior_and_supersedes(self):
        save_row_remark(boq_name=self.boq, sheet_name=self.sheet, excel_row=34,
                        committed_version=self.cv, remark="first")
        res2 = save_row_remark(boq_name=self.boq, sheet_name=self.sheet, excel_row=34,
                               committed_version=self.cv, remark="second")
        self.assertEqual(res2["remark_version"], 2)
        self.assertEqual(res2["froze_prior"], 1, "the re-save froze the prior current")
        cur = self._current(34)
        self.assertEqual(len(cur), 1, "exactly ONE current after re-save (freeze-and-supersede)")
        self.assertEqual(cur[0]["remark"], "second")
        self.assertEqual(cur[0]["remark_version"], 2)

    def test_clear_blank_reads_as_no_remark(self):
        save_row_remark(boq_name=self.boq, sheet_name=self.sheet, excel_row=34,
                        committed_version=self.cv, remark="to be cleared")
        res = save_row_remark(boq_name=self.boq, sheet_name=self.sheet, excel_row=34,
                              committed_version=self.cv, remark="   ")
        self.assertTrue(res["cleared"], "blank/whitespace clears the remark")
        self.assertEqual(res["froze_prior"], 1)
        self.assertEqual(self._current(34), [], "no current remark after a clear")
        got = get_sheet_remarks(boq_name=self.boq, sheet_name=self.sheet, committed_version=self.cv)
        self.assertEqual(got["remarks"], [], "a cleared remark does not surface")

    def test_cap_250_ok_251_throws(self):
        ok = save_row_remark(boq_name=self.boq, sheet_name=self.sheet, excel_row=34,
                             committed_version=self.cv, remark="x" * 250)
        self.assertTrue(ok["ok"], "exactly 250 chars is allowed")
        with self.assertRaises(frappe.ValidationError):
            save_row_remark(boq_name=self.boq, sheet_name=self.sheet, excel_row=35,
                            committed_version=self.cv, remark="y" * 251)
        self.assertEqual(self._current(35), [], "the over-cap remark wrote nothing")

    # -- NEGATIVE -----------------------------------------------------------

    def test_nonexistent_row_throws(self):
        with self.assertRaises(frappe.ValidationError):
            save_row_remark(boq_name=self.boq, sheet_name=self.sheet, excel_row=9999,
                            committed_version=self.cv, remark="orphan")
        self.assertEqual(self._current(9999), [], "no remark for a non-existent row")

    def test_lock_held_by_other_rejects_and_mutates_nothing(self):
        self._seed_lock(self.other)  # other holds a FRESH lock
        with self.assertRaises(frappe.ValidationError) as ctx:
            save_row_remark(boq_name=self.boq, sheet_name=self.sheet, excel_row=34,
                            committed_version=self.cv, remark="blocked")
        self.assertIn(_LOCK_HELD_MARKER, str(ctx.exception), "reject carries the lock marker")
        self.assertEqual(self._current(34), [], "a lock-rejected remark wrote nothing")

    # -- MERGE into get_priced_rows -----------------------------------------

    def test_get_priced_rows_surfaces_remark(self):
        save_row_remark(boq_name=self.boq, sheet_name=self.sheet, excel_row=34,
                        committed_version=self.cv, remark="see drawing rev B")
        res = get_priced_rows(boq_name=self.boq, sheet_name=self.sheet)
        by_row = {r["source_row_number"]: r for r in res["rows"]}
        self.assertEqual(by_row[34]["remark"], "see drawing rev B", "remark merged onto its row")
        self.assertIsNone(by_row[35]["remark"], "a row with no remark surfaces remark None")


class TestCellColor(FrappeTestCase):
    """Slice 4a: the per-CELL color layer (BoQ Cell Color) -- save_cell_color + the
    get_priced_rows merge. Reuses the shared committed fixture (line items 34/35) and ADDS
    one 'Other' (non-priceable) node at source_row 50 to prove color is allowed where a
    PRICE would be rejected. sheet_name carries a trailing space (#152)."""

    OTHER_ROW = 50

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.test_project = _make_project()
        boq = frappe.new_doc("BOQs")
        boq.project = cls.test_project.name
        boq.boq_name = "Cell-Color Test BoQ"
        boq.tax_treatment = "Pre-tax"
        boq.insert(set_name=fixture_boq_name("PRICING"), ignore_permissions=True)
        frappe.db.commit()
        cls.boq = boq.name
        cls.sheet = "Color Fix "  # VERBATIM trailing space (#152)
        cls.cv = 1
        cls.fixture = build_committed_sheet_fixture(cls.boq, cls.sheet, commit_version=cls.cv)

        # An 'Other' (non-priceable) node -- a note row at source_row 50.
        other = frappe.new_doc("BOQ Nodes")
        other.sheet = cls.fixture["bqsh"]
        other.node_type = "Other"
        other.row_class = "note"
        other.description = "NOTE: rates exclusive of taxes"
        other.sort_order = 3
        other.source_row_number = cls.OTHER_ROW
        other.commit_version = cls.cv
        other.is_current = 1
        other.committed_at = frappe.utils.now()
        other.insert(ignore_permissions=True)
        cls.other_node = other.name
        frappe.db.commit()

        cls.me = frappe.session.user
        cls.other_user = frappe.db.get_value(
            "User", {"name": ["not in", [cls.me, "Guest"]], "enabled": 1}, "name"
        )
        assert cls.other_user, "need a second real User to play the competing lock holder"

    @classmethod
    def tearDownClass(cls):
        frappe.db.delete(_LOCK_DT, {"boq": cls.boq})
        frappe.db.delete(_COLOR_DT, {"boq": cls.boq})
        cleanup_committed_fixture(cls.boq)
        purge_boq(cls.boq)
        _cleanup_project(cls.test_project.name)
        super().tearDownClass()

    def setUp(self):
        frappe.db.delete(_COLOR_DT, {"boq": self.boq})
        frappe.db.delete(_PRICING, {"boq": self.boq})
        frappe.db.delete(_LOCK_DT, {"boq": self.boq})
        frappe.db.commit()

    # -- helpers ------------------------------------------------------------

    def _current(self, excel_row, col_letter):
        return frappe.get_all(
            _COLOR_DT,
            filters={"boq": self.boq, "sheet_name": self.sheet, "excel_row": excel_row,
                     "col_letter": col_letter, "committed_version": self.cv, "is_current": 1},
            fields=["name", "color", "color_version"],
        )

    def _seed_lock(self, user):
        acquire_or_refresh(self.boq, self.sheet, self.cv, user, frappe.utils.now_datetime())
        frappe.db.commit()

    # -- POSITIVE -----------------------------------------------------------

    def test_save_creates_current_color_v1(self):
        res = save_cell_color(boq_name=self.boq, sheet_name=self.sheet, excel_row=34,
                              col_letter="E", committed_version=self.cv, color="red",
                              description="cable 1.1.2")
        self.assertTrue(res["ok"])
        self.assertEqual(res["color_version"], 1)
        self.assertFalse(res["cleared"])
        cur = self._current(34, "E")
        self.assertEqual(len(cur), 1)
        self.assertEqual(cur[0]["color"], "red")

    def test_resave_freezes_prior_and_supersedes(self):
        save_cell_color(boq_name=self.boq, sheet_name=self.sheet, excel_row=34,
                        col_letter="E", committed_version=self.cv, color="red")
        res2 = save_cell_color(boq_name=self.boq, sheet_name=self.sheet, excel_row=34,
                               col_letter="E", committed_version=self.cv, color="blue")
        self.assertEqual(res2["color_version"], 2)
        self.assertEqual(res2["froze_prior"], 1)
        cur = self._current(34, "E")
        self.assertEqual(len(cur), 1, "exactly ONE current after re-save")
        self.assertEqual(cur[0]["color"], "blue")

    def test_all_8_tokens_accepted(self):
        for token in ("red", "orange", "yellow", "green", "blue", "purple", "pink", "grey"):
            res = save_cell_color(boq_name=self.boq, sheet_name=self.sheet, excel_row=34,
                                  col_letter="E", committed_version=self.cv, color=token)
            self.assertTrue(res["ok"], f"token {token} accepted")
        self.assertEqual(self._current(34, "E")[0]["color"], "grey", "last token is current")

    def test_invalid_color_throws(self):
        with self.assertRaises(frappe.ValidationError):
            save_cell_color(boq_name=self.boq, sheet_name=self.sheet, excel_row=34,
                            col_letter="E", committed_version=self.cv, color="teal")
        self.assertEqual(self._current(34, "E"), [], "an invalid color wrote nothing")

    def test_color_allowed_on_non_priceable_cell(self):
        # THE contrast: a PRICE on the Other row is rejected without the override...
        with self.assertRaises(frappe.ValidationError):
            save_cell_price(boq_name=self.boq, sheet_name=self.sheet, excel_row=self.OTHER_ROW,
                            col_letter="E", committed_version=self.cv, rate=10.0)
        # ...but a COLOR on the SAME non-priceable cell is accepted (no priceability gate).
        res = save_cell_color(boq_name=self.boq, sheet_name=self.sheet, excel_row=self.OTHER_ROW,
                              col_letter="E", committed_version=self.cv, color="green")
        self.assertTrue(res["ok"])
        cur = self._current(self.OTHER_ROW, "E")
        self.assertEqual(len(cur), 1, "color saved on a non-priceable cell")
        self.assertEqual(cur[0]["color"], "green")

    def test_clear_blank_no_current(self):
        save_cell_color(boq_name=self.boq, sheet_name=self.sheet, excel_row=34,
                        col_letter="E", committed_version=self.cv, color="red")
        res = save_cell_color(boq_name=self.boq, sheet_name=self.sheet, excel_row=34,
                              col_letter="E", committed_version=self.cv, color="  ")
        self.assertTrue(res["cleared"])
        self.assertEqual(self._current(34, "E"), [], "no current color after a clear")
        got = get_sheet_colors(boq_name=self.boq, sheet_name=self.sheet, committed_version=self.cv)
        self.assertEqual(got["colors"], [])

    # -- NEGATIVE -----------------------------------------------------------

    def test_nonexistent_row_throws(self):
        with self.assertRaises(frappe.ValidationError):
            save_cell_color(boq_name=self.boq, sheet_name=self.sheet, excel_row=9999,
                            col_letter="E", committed_version=self.cv, color="red")

    def test_lock_held_by_other_rejects_and_mutates_nothing(self):
        self._seed_lock(self.other_user)
        with self.assertRaises(frappe.ValidationError) as ctx:
            save_cell_color(boq_name=self.boq, sheet_name=self.sheet, excel_row=34,
                            col_letter="E", committed_version=self.cv, color="red")
        self.assertIn(_LOCK_HELD_MARKER, str(ctx.exception))
        self.assertEqual(self._current(34, "E"), [], "a lock-rejected color wrote nothing")

    # -- MERGE into get_priced_rows -----------------------------------------

    def test_get_priced_rows_surfaces_color_by_cell(self):
        save_cell_color(boq_name=self.boq, sheet_name=self.sheet, excel_row=34,
                        col_letter="E", committed_version=self.cv, color="yellow")
        res = get_priced_rows(boq_name=self.boq, sheet_name=self.sheet)
        by_row = {r["source_row_number"]: r for r in res["rows"]}
        self.assertEqual(by_row[34]["color_by_cell"], {"E": "yellow"}, "color merged per cell")
        self.assertNotIn("color_by_cell", by_row[35], "a row with no color carries no color_by_cell")


def _build_scalar_amount_committed_sheet(boq_name: str, sheet_name: str, commit_version: int = 1) -> str:
    """Insert a minimal committed sheet whose AMOUNT column is SCALAR (area=None) -- the
    branch the per-area shared fixture (amount cols are *_by_area) does NOT exercise. Columns
    A=sl_no, B=description, C=qty_total, D=rate_combined (scalar rate), E=amount_total (scalar
    amount). 1 Preamble + 1 Line Item at Excel row 10. Returns the line-item node name.
    sheet_name VERBATIM (#152). Cleaned up by cleanup_committed_fixture (deletes all committed
    rows for the boq)."""
    now = frappe.utils.now()
    bs = frappe.new_doc("BoQ Sheet")
    bs.boq = boq_name
    bs.sheet_name = sheet_name  # VERBATIM (#152)
    bs.sheet_order = 3
    bs.treat_as = "data"
    bs.header_row = 1
    bs.header_row_count = 1
    bs.column_role_map = {
        "A": {"role": "sl_no", "area": None},
        "B": {"role": "description", "area": None},
        "C": {"role": "qty_total", "area": None},
        "D": {"role": "rate_combined", "area": None},   # SCALAR rate
        "E": {"role": "amount_total", "area": None},    # SCALAR amount (the formula target)
    }
    bs.column_headers = {}
    bs.area_dimensions = json.dumps([])
    bs.commit_version = commit_version
    bs.is_current = 1
    bs.committed_at = now
    bs.insert(ignore_permissions=True)

    pre = frappe.new_doc("BOQ Nodes")
    pre.sheet = bs.name
    pre.node_type = "Preamble"
    pre.row_class = "preamble"
    pre.level = 1
    pre.description = "SCALAR AMOUNT PREAMBLE"
    pre.code = "SA.0"
    pre.sort_order = 0
    pre.source_row_number = 8
    pre.commit_version = commit_version
    pre.is_current = 1
    pre.committed_at = now
    pre.insert(ignore_permissions=True)

    li = frappe.new_doc("BOQ Nodes")
    li.sheet = bs.name
    li.node_type = "Line Item"
    li.row_class = "line_item"
    li.description = "scalar amount item"
    li.code = "SA.1"
    li.parent_node = pre.name
    li.qty = 5.0
    li.unit = "Nos"
    li.combined_rate = 999.0
    li.total_amount = 4995.0
    li.source_row_number = 10
    li.sort_order = 1
    li.commit_version = commit_version
    li.is_current = 1
    li.committed_at = now
    li.insert(ignore_permissions=True)

    frappe.db.commit()
    return li.name


# A well-formed token tree: qty x rate (the area-WILDCARD default; area-bound operands carry
# value_key=None = "bind to the current area" -- the F1 default-template shape).
_WILDCARD_QTY_X_RATE = {
    "op": "*",
    "operands": [
        {"ref": {"value_field": "qty_by_area", "value_key": None, "rate_subkey": None}},
        {"ref": {"value_field": "rate_by_area", "value_key": None, "rate_subkey": "combined_rate"}},
    ],
}
# The PER-AREA OVERRIDE analog: operands name a concrete area (value_key set).
_PHASE1_QTY_X_RATE = {
    "op": "*",
    "operands": [
        {"ref": {"value_field": "qty_by_area", "value_key": "Phase 1", "rate_subkey": None}},
        {"ref": {"value_field": "rate_by_area", "value_key": "Phase 1", "rate_subkey": "combined_rate"}},
    ],
}
# A SCALAR formula: scalar qty_total x scalar rate_combined.
_SCALAR_QTY_X_RATE = {
    "op": "*",
    "operands": [
        {"ref": {"value_field": "qty_total", "value_key": None, "rate_subkey": None}},
        {"ref": {"value_field": "rate_combined", "value_key": None, "rate_subkey": None}},
    ],
}


class TestAmountFormula(FrappeTestCase):
    """Formula Builder F1: the BoQ Cell Amount Formula doctype + save_amount_formula /
    get_sheet_amount_formulas + the get_priced_rows column_formulas merge.

    Reuses the shared per-area committed fixture (build_committed_sheet_fixture: amount cols
    F [Phase 1, total] + I [Phase 2, install]; rate cols E/H combined) + a local SCALAR-amount
    committed sheet (amount col E = amount_total scalar). sheet_name carries a trailing space
    (#152). The committed tier is read-only here; each test starts with a clean formula layer
    + lock. `me` = session user; `other` = a second real User for the lock-contention test.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.test_project = _make_project()
        boq = frappe.new_doc("BOQs")
        boq.project = cls.test_project.name
        boq.boq_name = "Amount-Formula Test BoQ"
        boq.tax_treatment = "Pre-tax"
        boq.insert(set_name=fixture_boq_name("PRICING"), ignore_permissions=True)
        frappe.db.commit()
        cls.boq = boq.name
        cls.cv = 1
        cls.sheet = "Formula Fix "  # VERBATIM trailing space (#152)
        cls.fixture = build_committed_sheet_fixture(cls.boq, cls.sheet, commit_version=cls.cv)
        cls.scalar_sheet = "Formula Scalar Fix "  # VERBATIM trailing space (#152)
        cls.scalar_node = _build_scalar_amount_committed_sheet(cls.boq, cls.scalar_sheet, cls.cv)
        cls.me = frappe.session.user
        cls.other = frappe.db.get_value(
            "User", {"name": ["not in", [cls.me, "Guest"]], "enabled": 1}, "name"
        )
        assert cls.other, "need a second real User to play the competing lock holder"

    @classmethod
    def tearDownClass(cls):
        frappe.db.delete(_FORMULA_DT, {"boq": cls.boq})
        frappe.db.delete(_LOCK_DT, {"boq": cls.boq})
        cleanup_committed_fixture(cls.boq)
        purge_boq(cls.boq)
        _cleanup_project(cls.test_project.name)
        super().tearDownClass()

    def setUp(self):
        frappe.db.delete(_FORMULA_DT, {"boq": self.boq})
        frappe.db.delete(_LOCK_DT, {"boq": self.boq})
        frappe.db.commit()

    # -- helpers ------------------------------------------------------------

    def _current(self, sheet, tvf, tvk, trs):
        """Current records for one column identity (None-safe identity match in Python --
        avoids NULL-filter subtleties)."""
        recs = frappe.get_all(
            _FORMULA_DT,
            filters={"boq": self.boq, "sheet_name": sheet, "committed_version": self.cv,
                     "is_current": 1},
            fields=["name", "target_value_field", "target_value_key", "target_rate_subkey",
                    "formula", "formula_version"],
        )
        return [r for r in recs
                if r["target_value_field"] == tvf and r["target_value_key"] == tvk
                and r["target_rate_subkey"] == trs]

    def _all_current(self, sheet):
        return frappe.get_all(
            _FORMULA_DT,
            filters={"boq": self.boq, "sheet_name": sheet, "committed_version": self.cv,
                     "is_current": 1},
            fields=["target_value_field", "target_value_key", "target_rate_subkey"],
        )

    def _count(self, sheet):
        return frappe.db.count(_FORMULA_DT, {"boq": self.boq, "sheet_name": sheet})

    def _seed_lock(self, user):
        acquire_or_refresh(self.boq, self.sheet, self.cv, user, frappe.utils.now_datetime())
        frappe.db.commit()

    # -- POSITIVE: default / override / scalar ------------------------------

    def test_save_default_wildcard_current_v1(self):
        # A per-area DEFAULT for the "total" amount column: target_value_key NULL (wildcard).
        res = save_amount_formula(
            boq_name=self.boq, sheet_name=self.sheet, committed_version=self.cv,
            target_value_field="amount_by_area", target_value_key=None,
            target_rate_subkey="total", formula=_WILDCARD_QTY_X_RATE, target_col="F",
            description="amount total",
        )
        self.assertTrue(res["ok"])
        self.assertEqual(res["formula_version"], 1)
        self.assertEqual(res["froze_prior"], 0)
        self.assertFalse(res["cleared"])
        cur = self._current(self.sheet, "amount_by_area", None, "total")
        self.assertEqual(len(cur), 1, "exactly one current default record")
        # formula stored verbatim (parsed back to the same object).
        self.assertEqual(json.loads(cur[0]["formula"]), _WILDCARD_QTY_X_RATE)

    def test_default_and_override_coexist_as_distinct(self):
        # DEFAULT (key NULL) + OVERRIDE (concrete area) for the SAME logical column -> two
        # SEPARATE current records (distinct identities), both current.
        save_amount_formula(
            boq_name=self.boq, sheet_name=self.sheet, committed_version=self.cv,
            target_value_field="amount_by_area", target_value_key=None,
            target_rate_subkey="total", formula=_WILDCARD_QTY_X_RATE,
        )
        save_amount_formula(
            boq_name=self.boq, sheet_name=self.sheet, committed_version=self.cv,
            target_value_field="amount_by_area", target_value_key="Phase 1",
            target_rate_subkey="total", formula=_PHASE1_QTY_X_RATE,
        )
        default_cur = self._current(self.sheet, "amount_by_area", None, "total")
        override_cur = self._current(self.sheet, "amount_by_area", "Phase 1", "total")
        self.assertEqual(len(default_cur), 1, "the wildcard default is its own current record")
        self.assertEqual(len(override_cur), 1, "the per-area override is a DISTINCT current record")
        self.assertEqual(len(self._all_current(self.sheet)), 2,
                         "default + override coexist (distinct identities)")

    def test_save_scalar_amount_formula(self):
        res = save_amount_formula(
            boq_name=self.boq, sheet_name=self.scalar_sheet, committed_version=self.cv,
            target_value_field="amount_total", target_value_key=None,
            target_rate_subkey=None, formula=_SCALAR_QTY_X_RATE, target_col="E",
        )
        self.assertTrue(res["ok"])
        cur = self._current(self.scalar_sheet, "amount_total", None, None)
        self.assertEqual(len(cur), 1, "one current scalar formula")

    # -- freeze-and-supersede + clear ---------------------------------------

    def test_resave_freezes_prior_and_supersedes(self):
        save_amount_formula(
            boq_name=self.boq, sheet_name=self.sheet, committed_version=self.cv,
            target_value_field="amount_by_area", target_value_key=None,
            target_rate_subkey="total", formula=_WILDCARD_QTY_X_RATE,
        )
        res2 = save_amount_formula(
            boq_name=self.boq, sheet_name=self.sheet, committed_version=self.cv,
            target_value_field="amount_by_area", target_value_key=None,
            target_rate_subkey="total", formula=_PHASE1_QTY_X_RATE,  # a different (valid) tree
        )
        self.assertEqual(res2["formula_version"], 2)
        self.assertEqual(res2["froze_prior"], 1, "the re-save froze the prior current")
        cur = self._current(self.sheet, "amount_by_area", None, "total")
        self.assertEqual(len(cur), 1, "exactly ONE current after re-save (the invariant)")
        self.assertEqual(cur[0]["formula_version"], 2)
        # total versions for this identity = 2 (v1 frozen, v2 current).
        allv = frappe.get_all(
            _FORMULA_DT,
            filters={"boq": self.boq, "sheet_name": self.sheet, "committed_version": self.cv,
                     "target_value_field": "amount_by_area", "target_rate_subkey": "total",
                     "target_value_key": ["is", "not set"]},
            fields=["formula_version", "is_current"], order_by="formula_version asc",
        )
        self.assertEqual([v["formula_version"] for v in allv], [1, 2])
        self.assertEqual([v["is_current"] for v in allv], [0, 1], "v1 frozen, v2 current")

    def test_clear_blank_formula_removes_current(self):
        save_amount_formula(
            boq_name=self.boq, sheet_name=self.sheet, committed_version=self.cv,
            target_value_field="amount_by_area", target_value_key=None,
            target_rate_subkey="total", formula=_WILDCARD_QTY_X_RATE,
        )
        res = save_amount_formula(
            boq_name=self.boq, sheet_name=self.sheet, committed_version=self.cv,
            target_value_field="amount_by_area", target_value_key=None,
            target_rate_subkey="total", formula="",  # CLEAR
        )
        self.assertTrue(res["cleared"])
        self.assertEqual(res["froze_prior"], 1, "clear froze the prior current")
        self.assertEqual(self._current(self.sheet, "amount_by_area", None, "total"), [],
                         "no current formula after clear")

    def test_accepts_json_string_formula(self):
        # The wire may send the formula as a JSON STRING (not a dict) -- both accepted.
        res = save_amount_formula(
            boq_name=self.boq, sheet_name=self.sheet, committed_version=self.cv,
            target_value_field="amount_by_area", target_value_key=None,
            target_rate_subkey="total", formula=json.dumps(_WILDCARD_QTY_X_RATE),
        )
        self.assertTrue(res["ok"])
        cur = self._current(self.sheet, "amount_by_area", None, "total")
        self.assertEqual(json.loads(cur[0]["formula"]), _WILDCARD_QTY_X_RATE)

    # -- NEGATIVE: amount-target gate ---------------------------------------

    def test_reject_non_amount_target_rate(self):
        # A RATE target (value_field rate_by_area) is rejected -> nothing written.
        with self.assertRaises(frappe.ValidationError):
            save_amount_formula(
                boq_name=self.boq, sheet_name=self.sheet, committed_version=self.cv,
                target_value_field="rate_by_area", target_value_key="Phase 1",
                target_rate_subkey="combined_rate", formula=_WILDCARD_QTY_X_RATE,
            )
        self.assertEqual(self._count(self.sheet), 0, "a non-amount target wrote nothing")

    def test_reject_non_amount_target_qty(self):
        with self.assertRaises(frappe.ValidationError):
            save_amount_formula(
                boq_name=self.boq, sheet_name=self.sheet, committed_version=self.cv,
                target_value_field="qty_by_area", target_value_key="Phase 1",
                target_rate_subkey=None, formula=_WILDCARD_QTY_X_RATE,
            )
        self.assertEqual(self._count(self.sheet), 0)

    def test_reject_amount_target_not_on_sheet(self):
        # An amount value_field that has no matching committed column (rate_subkey 'supply'
        # is not mapped on this sheet) -> throw, nothing written.
        with self.assertRaises(frappe.ValidationError):
            save_amount_formula(
                boq_name=self.boq, sheet_name=self.sheet, committed_version=self.cv,
                target_value_field="amount_by_area", target_value_key=None,
                target_rate_subkey="supply", formula=_WILDCARD_QTY_X_RATE,
            )
        self.assertEqual(self._count(self.sheet), 0)

    # -- NEGATIVE: structural validation ------------------------------------

    def test_reject_literal_node(self):
        with self.assertRaises(frappe.ValidationError):
            save_amount_formula(
                boq_name=self.boq, sheet_name=self.sheet, committed_version=self.cv,
                target_value_field="amount_by_area", target_value_key=None,
                target_rate_subkey="total",
                formula={"op": "+", "operands": [{"literal": 5},
                                                 {"ref": {"value_field": "qty_by_area",
                                                          "value_key": None, "rate_subkey": None}}]},
            )
        self.assertEqual(self._count(self.sheet), 0, "a literal node wrote nothing")

    def test_reject_bad_operator(self):
        # NOTE: this used to use "-" as its example of an unsupported operator. F5 made "-"
        # (and "/") part of the vocabulary, so the example had to move to an operator that is
        # genuinely outside it -- otherwise this test would have gone green against the exact
        # widening it is meant to fence. See test_accepts_subtraction / _division below.
        with self.assertRaises(frappe.ValidationError):
            save_amount_formula(
                boq_name=self.boq, sheet_name=self.sheet, committed_version=self.cv,
                target_value_field="amount_by_area", target_value_key=None,
                target_rate_subkey="total",
                formula={"op": "^", "operands": [
                    {"ref": {"value_field": "qty_by_area", "value_key": None, "rate_subkey": None}}]},
            )
        self.assertEqual(self._count(self.sheet), 0)

    # -- POSITIVE: the F5 operator widening --------------------------------

    def _two_operand(self, op: str) -> dict:
        """A well-formed two-operand tree over the operator under test."""
        return {"op": op, "operands": [
            {"ref": {"value_field": "qty_by_area", "value_key": None, "rate_subkey": None}},
            {"ref": {"value_field": "rate_by_area", "value_key": None,
                     "rate_subkey": "combined_rate"}},
        ]}

    def test_accepts_subtraction(self):
        save_amount_formula(
            boq_name=self.boq, sheet_name=self.sheet, committed_version=self.cv,
            target_value_field="amount_by_area", target_value_key=None,
            target_rate_subkey="total", formula=self._two_operand("-"),
        )
        cur = self._current(self.sheet, "amount_by_area", None, "total")
        self.assertEqual(json.loads(cur[0]["formula"]), self._two_operand("-"))

    def test_accepts_division(self):
        save_amount_formula(
            boq_name=self.boq, sheet_name=self.sheet, committed_version=self.cv,
            target_value_field="amount_by_area", target_value_key=None,
            target_rate_subkey="total", formula=self._two_operand("/"),
        )
        cur = self._current(self.sheet, "amount_by_area", None, "total")
        self.assertEqual(json.loads(cur[0]["formula"]), self._two_operand("/"))

    def test_operand_order_is_stored_verbatim(self):
        """`-` and `/` are NOT commutative, so the stored operand ORDER is the arithmetic.
        A round-trip that reordered operands would silently change every such formula's
        answer -- this pins that the stored list comes back in the order it went in."""
        tree = self._two_operand("/")
        save_amount_formula(
            boq_name=self.boq, sheet_name=self.sheet, committed_version=self.cv,
            target_value_field="amount_by_area", target_value_key=None,
            target_rate_subkey="total", formula=tree,
        )
        cur = self._current(self.sheet, "amount_by_area", None, "total")
        stored = json.loads(cur[0]["formula"])["operands"]
        self.assertEqual(
            [o["ref"]["value_field"] for o in stored],
            ["qty_by_area", "rate_by_area"],
            "operand order must survive the round-trip verbatim",
        )

    def test_zero_divisor_is_not_this_layers_business(self):
        """F1 is STRUCTURAL only. A divide-by-zero is a runtime fact about one ROW's data, not
        a property of the tree, so it is the evaluator's refusal (frontend amountFormula ->
        the cell reads 'check formula'), exactly as cycle detection is F2's and not F1's.
        Storing such a formula must therefore SUCCEED here."""
        save_amount_formula(
            boq_name=self.boq, sheet_name=self.sheet, committed_version=self.cv,
            target_value_field="amount_by_area", target_value_key=None,
            target_rate_subkey="total", formula=self._two_operand("/"),
        )
        self.assertEqual(len(self._current(self.sheet, "amount_by_area", None, "total")), 1)

    def test_reject_empty_operands(self):
        with self.assertRaises(frappe.ValidationError):
            save_amount_formula(
                boq_name=self.boq, sheet_name=self.sheet, committed_version=self.cv,
                target_value_field="amount_by_area", target_value_key=None,
                target_rate_subkey="total", formula={"op": "+", "operands": []},
            )
        self.assertEqual(self._count(self.sheet), 0)

    def test_reject_malformed_validates_before_lock(self):
        # A malformed formula must mutate nothing -- including NOT acquiring the lock (the
        # structural check is BEFORE acquire_or_refresh).
        with self.assertRaises(frappe.ValidationError):
            save_amount_formula(
                boq_name=self.boq, sheet_name=self.sheet, committed_version=self.cv,
                target_value_field="amount_by_area", target_value_key=None,
                target_rate_subkey="total", formula={"nonsense": True},
            )
        self.assertEqual(self._count(self.sheet), 0)
        self.assertEqual(frappe.db.count(_LOCK_DT, {"boq": self.boq}), 0,
                         "a malformed-formula reject never acquired the lock")

    # -- NEGATIVE: lock contention ------------------------------------------

    def test_lock_held_by_other_rejects_and_mutates_nothing(self):
        self._seed_lock(self.other)
        with self.assertRaises(frappe.ValidationError) as ctx:
            save_amount_formula(
                boq_name=self.boq, sheet_name=self.sheet, committed_version=self.cv,
                target_value_field="amount_by_area", target_value_key=None,
                target_rate_subkey="total", formula=_WILDCARD_QTY_X_RATE,
            )
        self.assertIn(_LOCK_HELD_MARKER, str(ctx.exception))
        self.assertEqual(self._count(self.sheet), 0, "a lock-rejected formula wrote nothing")

    # -- READ + MERGE -------------------------------------------------------

    def test_get_sheet_amount_formulas_returns_current_parsed(self):
        save_amount_formula(
            boq_name=self.boq, sheet_name=self.sheet, committed_version=self.cv,
            target_value_field="amount_by_area", target_value_key=None,
            target_rate_subkey="total", formula=_WILDCARD_QTY_X_RATE,
        )
        res = get_sheet_amount_formulas(
            boq_name=self.boq, sheet_name=self.sheet, committed_version=self.cv
        )
        self.assertEqual(len(res["formulas"]), 1)
        f = res["formulas"][0]
        self.assertEqual(f["formula"], _WILDCARD_QTY_X_RATE, "formula returned PARSED (object)")
        self.assertIsNone(f["target_value_key"], "default is target_value_key NULL")

    def test_get_sheet_amount_formulas_empty_when_none(self):
        res = get_sheet_amount_formulas(
            boq_name=self.boq, sheet_name=self.sheet, committed_version=self.cv
        )
        self.assertEqual(res, {"formulas": []})

    def test_get_priced_rows_surfaces_column_formulas(self):
        # default + override both appear as DISTINCT per-column entries in column_formulas.
        save_amount_formula(
            boq_name=self.boq, sheet_name=self.sheet, committed_version=self.cv,
            target_value_field="amount_by_area", target_value_key=None,
            target_rate_subkey="total", formula=_WILDCARD_QTY_X_RATE, target_col="F",
        )
        save_amount_formula(
            boq_name=self.boq, sheet_name=self.sheet, committed_version=self.cv,
            target_value_field="amount_by_area", target_value_key="Phase 1",
            target_rate_subkey="total", formula=_PHASE1_QTY_X_RATE, target_col="F",
        )
        res = get_priced_rows(boq_name=self.boq, sheet_name=self.sheet)
        self.assertIn("column_formulas", res, "the envelope carries column_formulas")
        cf = res["column_formulas"]
        self.assertEqual(len(cf), 2, "default + override both surface as distinct entries")
        # shape: per-column (NOT per-row); keys present + formula parsed.
        keys = {(e["target_value_field"], e["target_value_key"], e["target_rate_subkey"]) for e in cf}
        self.assertEqual(
            keys,
            {("amount_by_area", None, "total"), ("amount_by_area", "Phase 1", "total")},
        )
        for e in cf:
            self.assertIn("formula", e)
            self.assertIn("target_col", e)
            self.assertIsInstance(e["formula"], dict, "formula is a parsed object")
        # And NOT stamped onto any row.
        for row in res["rows"]:
            self.assertNotIn("column_formulas", row)
            self.assertNotIn("formula", row)

    def test_get_priced_rows_column_formulas_empty_uncommitted(self):
        res = get_priced_rows(boq_name=self.boq, sheet_name="No Such Sheet ZZ ")
        self.assertEqual(res["column_formulas"], [], "uncommitted sheet -> empty column_formulas")

    # -- missing args -------------------------------------------------------

    def test_missing_args_throw(self):
        with self.assertRaises(frappe.ValidationError):
            save_amount_formula(
                boq_name=self.boq, sheet_name=self.sheet, committed_version=self.cv,
                target_value_field=None, formula=_WILDCARD_QTY_X_RATE,  # no target_value_field
            )
        with self.assertRaises(frappe.ValidationError):
            get_sheet_amount_formulas(boq_name=self.boq, sheet_name=self.sheet)  # no version


class TestCellDismissal(FrappeTestCase):
    """Slice 4b-ACKNOWLEDGE: the per-(row, flag_kind) DISMISSAL layer (BoQ Cell Dismissal) --
    save_cell_dismissal + get_sheet_dismissals + the get_priced_rows merge + the save_cell_price
    RE-ARM. A dismissal HIDES a review-strip entry (a computed flag or a remark) from the active
    view WITHOUT changing the underlying condition. Reuses the shared committed fixture (line
    items 34/35, preamble row 6) and ADDS one 'Other' (non-priceable) node at source_row 50 to
    drive the success-only re-arm proof via a priceability reject. sheet_name carries a trailing
    space (#152). Each test starts with a clean dismissal + pricing + lock layer."""

    OTHER_ROW = 50

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.test_project = _make_project()
        boq = frappe.new_doc("BOQs")
        boq.project = cls.test_project.name
        boq.boq_name = "Cell-Dismissal Test BoQ"
        boq.tax_treatment = "Pre-tax"
        boq.insert(set_name=fixture_boq_name("PRICING"), ignore_permissions=True)
        frappe.db.commit()
        cls.boq = boq.name
        cls.sheet = "Dismiss Fix "  # VERBATIM trailing space (#152)
        cls.cv = 1
        cls.fixture = build_committed_sheet_fixture(cls.boq, cls.sheet, commit_version=cls.cv)

        # An 'Other' (non-priceable) node -- a note row at source_row 50. A rate save on it is
        # rejected by the priceability guard (no override), which is the T7 success-only proof.
        other = frappe.new_doc("BOQ Nodes")
        other.sheet = cls.fixture["bqsh"]
        other.node_type = "Other"
        other.row_class = "note"
        other.description = "NOTE: rates exclusive of taxes"
        other.sort_order = 3
        other.source_row_number = cls.OTHER_ROW
        other.commit_version = cls.cv
        other.is_current = 1
        other.committed_at = frappe.utils.now()
        other.insert(ignore_permissions=True)
        cls.other_node = other.name
        frappe.db.commit()

        cls.me = frappe.session.user
        cls.other = frappe.db.get_value(
            "User", {"name": ["not in", [cls.me, "Guest"]], "enabled": 1}, "name"
        )
        assert cls.other, "need a second real User to play the competing lock holder"
        # MANDATORY amount-formula gate: declare covering formulas so the SUCCESS-path rate save
        # (the re-arm proof on a Line Item) is not rejected by the gate. setUp clears the lock
        # this leaves; the formula records persist (cleared in tearDownClass).
        _declare_fixture_amount_formulas(cls.boq, cls.sheet, cls.cv)
        # Slice G2b: categorise the fixture's rate-editable rows so the category gate is satisfied.
        _categorise_fixture_eligible_rows(cls.boq, cls.sheet, cls.cv)

    @classmethod
    def tearDownClass(cls):
        frappe.db.delete(_FORMULA_DT, {"boq": cls.boq})
        frappe.db.delete(_DISMISSAL_DT, {"boq": cls.boq})
        frappe.db.delete(_PRICING, {"boq": cls.boq})
        frappe.db.delete(_LOCK_DT, {"boq": cls.boq})
        cleanup_committed_fixture(cls.boq)
        purge_boq(cls.boq)
        _cleanup_project(cls.test_project.name)
        super().tearDownClass()

    def setUp(self):
        frappe.db.delete(_DISMISSAL_DT, {"boq": self.boq})
        frappe.db.delete(_PRICING, {"boq": self.boq})
        frappe.db.delete(_LOCK_DT, {"boq": self.boq})
        frappe.db.commit()

    # -- helpers ------------------------------------------------------------

    def _current(self, excel_row, flag_kind):
        return frappe.get_all(
            _DISMISSAL_DT,
            filters={"boq": self.boq, "sheet_name": self.sheet, "excel_row": excel_row,
                     "flag_kind": flag_kind, "committed_version": self.cv, "is_current": 1},
            fields=["name", "flag_kind", "dismissal_version", "description", "dismissed_by"],
        )

    def _all_versions(self, excel_row, flag_kind):
        return frappe.get_all(
            _DISMISSAL_DT,
            filters={"boq": self.boq, "sheet_name": self.sheet, "excel_row": excel_row,
                     "flag_kind": flag_kind, "committed_version": self.cv},
            fields=["dismissal_version", "is_current"],
            order_by="dismissal_version asc",
        )

    def _seed_lock(self, user):
        acquire_or_refresh(self.boq, self.sheet, self.cv, user, frappe.utils.now_datetime())
        frappe.db.commit()

    # -- T1: dismiss -> one current at (row,kind); the read surfaces it ------

    def test_dismiss_creates_current_v1(self):
        res = save_cell_dismissal(
            boq_name=self.boq, sheet_name=self.sheet, excel_row=34,
            committed_version=self.cv, flag_kind="needs_rate", dismissed=True,
            description="cable 1.1.2",
        )
        self.assertTrue(res["ok"])
        self.assertEqual(res["dismissal_version"], 1)
        self.assertEqual(res["froze_prior"], 0, "first dismiss freezes nothing")
        self.assertTrue(res["dismissed"])
        cur = self._current(34, "needs_rate")
        self.assertEqual(len(cur), 1, "exactly one current dismissal record")
        self.assertEqual(cur[0]["description"], "cable 1.1.2", "guard carried, not branched on")
        self.assertEqual(cur[0]["dismissed_by"], self.me, "stamps the dismissing user")
        got = get_sheet_dismissals(
            boq_name=self.boq, sheet_name=self.sheet, committed_version=self.cv
        )["dismissals"]
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]["excel_row"], 34)
        self.assertEqual(got[0]["flag_kind"], "needs_rate")

    # -- T2: re-dismiss same (row,kind) -> freeze v1, insert v2, one current --

    def test_redismiss_freezes_and_supersedes(self):
        save_cell_dismissal(boq_name=self.boq, sheet_name=self.sheet, excel_row=34,
                            committed_version=self.cv, flag_kind="needs_rate", dismissed=True)
        res2 = save_cell_dismissal(boq_name=self.boq, sheet_name=self.sheet, excel_row=34,
                                   committed_version=self.cv, flag_kind="needs_rate", dismissed=True)
        self.assertEqual(res2["dismissal_version"], 2)
        self.assertEqual(res2["froze_prior"], 1, "the re-dismiss froze the prior current")
        cur = self._current(34, "needs_rate")
        self.assertEqual(len(cur), 1, "exactly ONE current after re-dismiss (freeze-and-supersede)")
        self.assertEqual(cur[0]["dismissal_version"], 2)

    # -- T3: two kinds, same row -> two independent currents (the discriminator) --

    def test_two_kinds_same_row_independent(self):
        save_cell_dismissal(boq_name=self.boq, sheet_name=self.sheet, excel_row=34,
                            committed_version=self.cv, flag_kind="needs_rate", dismissed=True)
        save_cell_dismissal(boq_name=self.boq, sheet_name=self.sheet, excel_row=34,
                            committed_version=self.cv, flag_kind="qty_anomaly", dismissed=True)
        self.assertEqual(len(self._current(34, "needs_rate")), 1)
        self.assertEqual(len(self._current(34, "qty_anomaly")), 1)
        got = get_sheet_dismissals(
            boq_name=self.boq, sheet_name=self.sheet, committed_version=self.cv
        )["dismissals"]
        self.assertEqual(len(got), 2, "two independent dismissals on the same row")

    # -- T4: un-dismiss (falsy) -> current frozen, none current, nothing inserted --

    def test_undismiss_freezes_inserts_nothing(self):
        save_cell_dismissal(boq_name=self.boq, sheet_name=self.sheet, excel_row=34,
                            committed_version=self.cv, flag_kind="needs_rate", dismissed=True)
        res = save_cell_dismissal(boq_name=self.boq, sheet_name=self.sheet, excel_row=34,
                                  committed_version=self.cv, flag_kind="needs_rate", dismissed=False)
        self.assertFalse(res["dismissed"])
        self.assertEqual(res["froze_prior"], 1)
        self.assertIsNone(res["name"], "un-dismiss inserts no new current")
        self.assertIsNone(res["dismissal_version"])
        self.assertEqual(self._current(34, "needs_rate"), [], "no current dismissal after un-dismiss")
        allv = self._all_versions(34, "needs_rate")
        self.assertEqual(len(allv), 1, "still only v1 -- the un-dismiss inserted nothing")
        self.assertEqual(allv[0]["is_current"], 0, "v1 frozen")
        got = get_sheet_dismissals(
            boq_name=self.boq, sheet_name=self.sheet, committed_version=self.cv
        )["dismissals"]
        self.assertEqual(got, [], "an un-dismissed entry does not surface")

    # -- T5: RE-ARM -- a rate write on the row freezes its computed dismissal --

    def test_rate_edit_rearms_computed_dismissal(self):
        save_cell_dismissal(boq_name=self.boq, sheet_name=self.sheet, excel_row=34,
                            committed_version=self.cv, flag_kind="needs_rate", dismissed=True)
        res = save_cell_price(
            boq_name=self.boq, sheet_name=self.sheet, excel_row=34, col_letter="E",
            committed_version=self.cv, rate=150.0, area="Phase 1",
        )
        self.assertEqual(res["rearmed_dismissals"], 1, "the rate write re-armed the needs_rate dismissal")
        self.assertEqual(self._current(34, "needs_rate"), [], "the dismissal is no longer current")

    # -- T6: RE-ARM EXCLUDES REMARK (the load-bearing exclusion) -------------

    def test_rate_edit_excludes_remark_dismissal(self):
        save_cell_dismissal(boq_name=self.boq, sheet_name=self.sheet, excel_row=34,
                            committed_version=self.cv, flag_kind="remark", dismissed=True)
        save_cell_dismissal(boq_name=self.boq, sheet_name=self.sheet, excel_row=34,
                            committed_version=self.cv, flag_kind="needs_rate", dismissed=True)
        res = save_cell_price(
            boq_name=self.boq, sheet_name=self.sheet, excel_row=34, col_letter="E",
            committed_version=self.cv, rate=150.0, area="Phase 1",
        )
        self.assertEqual(res["rearmed_dismissals"], 1, "ONLY the computed kind re-armed")
        self.assertEqual(self._current(34, "needs_rate"), [], "needs_rate frozen by the rate edit")
        self.assertEqual(len(self._current(34, "remark")), 1, "the remark dismissal SURVIVES a rate edit")

    # -- T7: RE-ARM only on SUCCESS -- a rejected rate write mutates nothing --

    def test_rejected_rate_save_leaves_dismissals(self):
        # Dismiss qty_anomaly on the non-priceable Other row, then attempt a rate save there
        # WITHOUT the override -> the priceability guard throws BEFORE the re-arm runs.
        save_cell_dismissal(boq_name=self.boq, sheet_name=self.sheet, excel_row=self.OTHER_ROW,
                            committed_version=self.cv, flag_kind="qty_anomaly", dismissed=True)
        with self.assertRaises(frappe.ValidationError) as ctx:
            save_cell_price(
                boq_name=self.boq, sheet_name=self.sheet, excel_row=self.OTHER_ROW,
                col_letter="E", committed_version=self.cv, rate=99.0,
            )
        self.assertIn("not priceable", str(ctx.exception).lower())
        self.assertEqual(len(self._current(self.OTHER_ROW, "qty_anomaly")), 1,
                         "a rejected rate save left the dismissal untouched (re-arm never ran)")

    # -- T8: NEG -- dismissal for a non-existent row throws, mutates nothing --

    def test_nonexistent_row_throws(self):
        with self.assertRaises(frappe.ValidationError):
            save_cell_dismissal(boq_name=self.boq, sheet_name=self.sheet, excel_row=9999,
                                committed_version=self.cv, flag_kind="needs_rate", dismissed=True)
        self.assertEqual(self._current(9999, "needs_rate"), [], "no dismissal for a non-existent row")

    # -- T9: NEG -- bad / missing flag_kind throws --------------------------

    def test_bad_flag_kind_throws(self):
        with self.assertRaises(frappe.ValidationError) as ctx:
            save_cell_dismissal(boq_name=self.boq, sheet_name=self.sheet, excel_row=34,
                                committed_version=self.cv, flag_kind="bogus", dismissed=True)
        self.assertIn("flag_kind", str(ctx.exception).lower())
        self.assertEqual(self._current(34, "bogus"), [], "a bad-kind dismissal wrote nothing")

    def test_missing_flag_kind_throws(self):
        with self.assertRaises(frappe.ValidationError):
            save_cell_dismissal(boq_name=self.boq, sheet_name=self.sheet, excel_row=34,
                                committed_version=self.cv, flag_kind=None, dismissed=True)

    # -- the lock guard: a fresh lock by another user rejects + mutates nothing --

    def test_lock_held_by_other_rejects_and_mutates_nothing(self):
        self._seed_lock(self.other)  # other holds a FRESH lock
        with self.assertRaises(frappe.ValidationError) as ctx:
            save_cell_dismissal(boq_name=self.boq, sheet_name=self.sheet, excel_row=34,
                                committed_version=self.cv, flag_kind="needs_rate", dismissed=True)
        self.assertIn(_LOCK_HELD_MARKER, str(ctx.exception), "reject carries the lock marker")
        self.assertEqual(self._current(34, "needs_rate"), [], "a lock-rejected dismissal wrote nothing")

    # -- HTTP coercion: the wire sends `dismissed` as a string --------------

    def test_dismissed_http_string_coercion(self):
        # "true" reads truthy -> dismiss.
        save_cell_dismissal(boq_name=self.boq, sheet_name=self.sheet, excel_row=34,
                            committed_version=self.cv, flag_kind="needs_rate", dismissed="true")
        self.assertEqual(len(self._current(34, "needs_rate")), 1, '"true" dismisses')
        # "false" reads falsy -> un-dismiss (freeze, insert nothing).
        save_cell_dismissal(boq_name=self.boq, sheet_name=self.sheet, excel_row=34,
                            committed_version=self.cv, flag_kind="needs_rate", dismissed="false")
        self.assertEqual(self._current(34, "needs_rate"), [], '"false" un-dismisses')

    # -- T10: get_priced_rows surfaces the additive dismissals key ----------

    def test_get_priced_rows_surfaces_dismissals(self):
        save_cell_dismissal(boq_name=self.boq, sheet_name=self.sheet, excel_row=34,
                            committed_version=self.cv, flag_kind="needs_rate", dismissed=True)
        res = get_priced_rows(boq_name=self.boq, sheet_name=self.sheet)
        self.assertIn("dismissals", res, "the additive sheet-level key is present")
        self.assertEqual(
            res["dismissals"], [{"excel_row": 34, "flag_kind": "needs_rate"}],
            "the current dismissal is delivered as a flat sheet-level list",
        )

    def test_get_priced_rows_dismissals_empty_when_none(self):
        res = get_priced_rows(boq_name=self.boq, sheet_name=self.sheet)
        self.assertIn("dismissals", res, "the key is always present (backwards-compat shape)")
        self.assertEqual(res["dismissals"], [], "a no-dismissal sheet returns it empty")


class TestMandatoryFormulaGate(FrappeTestCase):
    """The MANDATORY amount-formula gate (Phase 5): save_cell_price rejects ANY rate write until
    every amount column on the sheet has a declared formula. The gate is ABSOLUTE -- the
    allow_non_priceable override does NOT bypass it (it loosens ONLY the type/qty axis). The
    predicate is _sheet_formulas_complete (per-COVERAGE: an area-wildcard default covers all its
    per-area columns; zero amount columns -> trivially complete). Declaration (save_amount_formula)
    stays usable while rates are locked.

    Uses the SHARED per-area committed fixture (amount cols F [Phase 1, total] + I [Phase 2,
    install]) -- INCOMPLETE by default (no formulas) -- plus a SCALAR-RATE committed sheet (zero
    amount columns -> trivially complete). sheet_name carries a trailing space (#152)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.test_project = _make_project()
        boq = frappe.new_doc("BOQs")
        boq.project = cls.test_project.name
        boq.boq_name = "Formula-Gate Test BoQ"
        boq.tax_treatment = "Pre-tax"
        boq.insert(set_name=fixture_boq_name("PRICING"), ignore_permissions=True)
        frappe.db.commit()
        cls.boq = boq.name
        cls.cv = 1
        cls.sheet = "Gate Fix "  # amount-bearing per-area fixture -> INCOMPLETE by default (#152)
        cls.fixture = build_committed_sheet_fixture(cls.boq, cls.sheet, commit_version=cls.cv)
        cls.noamt_sheet = "Gate NoAmt "  # scalar rate, ZERO amount cols -> trivially complete
        cls.noamt_node = _build_scalar_rate_committed_sheet(cls.boq, cls.noamt_sheet, cls.cv)
        # Slice G2b: categorise the rate-editable rows on BOTH sheets so the category gate is
        # satisfied (this is orthogonal to formula-completeness -- the FORMULA-gate tests here still
        # start formula-INCOMPLETE and reject on the formula gate, which fires first).
        _categorise_fixture_eligible_rows(cls.boq, cls.sheet, cls.cv)
        _categorise_fixture_eligible_rows(cls.boq, cls.noamt_sheet, cls.cv)

    @classmethod
    def tearDownClass(cls):
        frappe.db.delete(_FORMULA_DT, {"boq": cls.boq})
        frappe.db.delete(_PRICING, {"boq": cls.boq})
        frappe.db.delete(_LOCK_DT, {"boq": cls.boq})
        cleanup_committed_fixture(cls.boq)
        purge_boq(cls.boq)
        _cleanup_project(cls.test_project.name)
        super().tearDownClass()

    def setUp(self):
        # Each test starts INCOMPLETE: clean formula layer + pricing + lock (fixture persists).
        frappe.db.delete(_FORMULA_DT, {"boq": self.boq})
        frappe.db.delete(_PRICING, {"boq": self.boq})
        frappe.db.delete(_LOCK_DT, {"boq": self.boq})
        frappe.db.commit()

    # -- helpers ------------------------------------------------------------

    def _declare(self, rate_subkey):
        """Declare ONE wildcard-default amount formula for the per-area fixture sheet."""
        save_amount_formula(
            boq_name=self.boq, sheet_name=self.sheet, committed_version=self.cv,
            target_value_field="amount_by_area", target_value_key=None,
            target_rate_subkey=rate_subkey, formula=_FIXTURE_FORMULA_LEAF,
        )

    def _price(self, **kw):
        return save_cell_price(
            boq_name=self.boq, sheet_name=self.sheet, excel_row=34, col_letter="E",
            committed_version=self.cv, rate=100.0, area="Phase 1", rate_kind="combined_rate",
            description="cable", **kw,
        )

    # -- _sheet_formulas_complete (the predicate) ---------------------------

    def test_predicate_zero_amount_cols_is_trivially_complete(self):
        # The scalar-rate sheet has NO amount columns -> trivially complete (nothing to declare).
        self.assertTrue(_sheet_formulas_complete(self.boq, self.noamt_sheet, self.cv))

    def test_predicate_false_when_uncovered_or_partial(self):
        # No formulas -> INCOMPLETE (two amount cols F[total] + I[install] uncovered).
        self.assertFalse(_sheet_formulas_complete(self.boq, self.sheet, self.cv))
        # Only ONE of the two distinct rate_subkeys covered -> still INCOMPLETE.
        self._declare("total")
        self.assertFalse(_sheet_formulas_complete(self.boq, self.sheet, self.cv))

    def test_predicate_true_when_all_covered(self):
        self._declare("total")
        self._declare("install")
        self.assertTrue(_sheet_formulas_complete(self.boq, self.sheet, self.cv))

    # -- save_cell_price gate (override can NOT bypass) ----------------------

    def test_save_cell_price_rejected_when_incomplete_even_with_override(self):
        # Row 34/col E is a qty-bearing Line Item (priceable) -> the ONLY possible reject here is
        # the formula gate. allow_non_priceable=True must NOT bypass it.
        with self.assertRaises(frappe.ValidationError) as ctx:
            self._price(allow_non_priceable=True)
        self.assertIn("declared formula", str(ctx.exception),
                      "the FORMULA gate rejected it (not priceability) -- override can't bypass")
        # Reject mutated NOTHING: no pricing row, no lock acquired (the gate is before both).
        self.assertEqual(frappe.db.count(_PRICING, {"boq": self.boq}), 0, "no price row written")
        self.assertEqual(frappe.db.count(_LOCK_DT, {"boq": self.boq}), 0, "no lock acquired")

    def test_save_cell_price_succeeds_once_complete(self):
        self._declare("total")
        self._declare("install")
        frappe.db.delete(_LOCK_DT, {"boq": self.boq})  # clear the lock declaration left
        frappe.db.commit()
        res = self._price()
        self.assertTrue(res["ok"])
        self.assertEqual(res["is_filled"], 1)
        self.assertEqual(frappe.db.count(_PRICING, {"boq": self.boq, "is_current": 1}), 1)

    # -- declaration under the gate (the usability seam) --------------------

    def test_declaration_works_while_sheet_is_rate_locked(self):
        # The sheet is INCOMPLETE (rates locked). Declaring a formula MUST still succeed --
        # save_amount_formula carries no rate-editability precondition.
        self.assertFalse(_sheet_formulas_complete(self.boq, self.sheet, self.cv))
        self._declare("total")  # must not raise
        recs = get_sheet_amount_formulas(
            boq_name=self.boq, sheet_name=self.sheet, committed_version=self.cv
        )["formulas"]
        self.assertEqual(len(recs), 1, "the formula was declared despite the sheet being locked")


# A qty x rate(combined) amount formula -- references a RATE operand (rate_by_area wildcard,
# combined_rate), so its amount column DEPENDS on the per-area combined rate. Bound per-area, a
# wildcard rate leaf resolves to that area's combined rate (col E for Phase 1, col H for Phase 2).
_QTY_TIMES_RATE_FORMULA = json.dumps({
    "op": "*",
    "operands": [
        {"ref": {"value_field": "qty_by_area", "value_key": None, "rate_subkey": None}},
        {"ref": {"value_field": "rate_by_area", "value_key": None, "rate_subkey": "combined_rate"}},
    ],
})


class TestReconciliationChoice(FrappeTestCase):
    """Cluster B: the per-CELL formula-vs-document reconciliation choice (BoQ Cell Reconciliation
    Choice + save_cell_reconciliation_choice / get_sheet_reconciliation_choices + the surgical,
    column-aware re-arm in save_cell_price / save_amount_formula).

    Fixture columns (COMMITTED_FIXTURE_ROLE_MAP): E = rate Phase 1 combined; F = amount Phase 1
    total; H = rate Phase 2 combined; I = amount Phase 2 install. Line items at rows 34 + 35.
    Per-test formulas: total (col F) = qty x rate(combined) [references the Phase-1 combined rate
    -> col E]; install (col I) = qty-only [references NO rate]. So a rate save on E re-arms a
    choice on F at the SAME row only -- never col I (qty-only) nor F at a DIFFERENT row.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.test_project = _make_project()
        boq = frappe.new_doc("BOQs")
        boq.project = cls.test_project.name
        boq.boq_name = "Recon Choice Test BoQ"
        boq.tax_treatment = "Pre-tax"
        boq.insert(set_name=fixture_boq_name("PRICING"), ignore_permissions=True)
        frappe.db.commit()
        cls.boq = boq.name
        cls.sheet = "Recon Fix "  # VERBATIM trailing space (#152)
        cls.cv = 1
        cls.fixture = build_committed_sheet_fixture(cls.boq, cls.sheet, commit_version=cls.cv)
        # Slice G2b: categorise the fixture's rate-editable rows (formulas are declared per-test in
        # setUp; categories persist across tests) so save_cell_price passes the category gate.
        _categorise_fixture_eligible_rows(cls.boq, cls.sheet, cls.cv)

    @classmethod
    def tearDownClass(cls):
        cleanup_committed_fixture(cls.boq)
        purge_boq(cls.boq)
        _cleanup_project(cls.test_project.name)
        super().tearDownClass()

    def setUp(self):
        # Clean every overlay each test, then re-declare BOTH covering formulas (so the mandatory
        # gate passes for the rate-save re-arm test) -- total references a rate, install does not.
        for dt in (_CHOICE_DT, _PRICING, _FORMULA_DT, _LOCK_DT):
            purge_docs(dt, {"boq": self.boq})
        frappe.db.commit()
        save_amount_formula(
            boq_name=self.boq, sheet_name=self.sheet, committed_version=self.cv,
            target_value_field="amount_by_area", target_value_key=None,
            target_rate_subkey="total", formula=_QTY_TIMES_RATE_FORMULA,
        )
        save_amount_formula(
            boq_name=self.boq, sheet_name=self.sheet, committed_version=self.cv,
            target_value_field="amount_by_area", target_value_key=None,
            target_rate_subkey="install", formula=_FIXTURE_FORMULA_LEAF,
        )
        frappe.db.delete(_LOCK_DT, {"boq": self.boq})
        frappe.db.commit()

    # -- helpers ------------------------------------------------------------

    def _current_choice(self, excel_row, col_letter):
        return frappe.get_all(
            _CHOICE_DT,
            filters={"boq": self.boq, "sheet_name": self.sheet, "excel_row": excel_row,
                     "col_letter": col_letter, "committed_version": self.cv, "is_current": 1},
            fields=["name", "choice", "choice_version"],
        )

    def _all_choice_versions(self, excel_row, col_letter):
        return frappe.get_all(
            _CHOICE_DT,
            filters={"boq": self.boq, "sheet_name": self.sheet, "excel_row": excel_row,
                     "col_letter": col_letter, "committed_version": self.cv},
            fields=["choice_version", "is_current", "choice"],
            order_by="choice_version asc",
        )

    def _save_choice(self, excel_row, col_letter, choice):
        return save_cell_reconciliation_choice(
            boq_name=self.boq, sheet_name=self.sheet, excel_row=excel_row,
            col_letter=col_letter, committed_version=self.cv, choice=choice,
        )

    # -- POSITIVE: CRUD + freeze-and-supersede ------------------------------

    def test_save_creates_current_choice_v1(self):
        res = self._save_choice(34, "F", "keep_document")
        self.assertTrue(res["ok"])
        self.assertEqual(res["choice_version"], 1)
        self.assertEqual(res["froze_prior"], 0, "first choice freezes nothing")
        self.assertEqual(res["choice"], "keep_document")
        cur = self._current_choice(34, "F")
        self.assertEqual(len(cur), 1, "exactly one current choice")
        self.assertEqual(cur[0]["choice"], "keep_document")

    def test_resave_freezes_prior_and_supersedes(self):
        self._save_choice(34, "F", "keep_document")
        res2 = self._save_choice(34, "F", "take_formula")
        self.assertEqual(res2["choice_version"], 2)
        self.assertEqual(res2["froze_prior"], 1, "the prior current was frozen")
        cur = self._current_choice(34, "F")
        self.assertEqual(len(cur), 1, "still exactly ONE current after re-save (the invariant)")
        self.assertEqual(cur[0]["choice"], "take_formula")
        allv = self._all_choice_versions(34, "F")
        self.assertEqual(len(allv), 2, "both versions retained (frozen, never deleted)")
        self.assertEqual([v["is_current"] for v in allv], [0, 1])

    def test_keep_vs_take_are_distinct_per_cell(self):
        self._save_choice(34, "F", "keep_document")
        self._save_choice(34, "I", "take_formula")
        f = self._current_choice(34, "F")
        i = self._current_choice(34, "I")
        self.assertEqual(f[0]["choice"], "keep_document")
        self.assertEqual(i[0]["choice"], "take_formula")

    def test_clear_freezes_only_no_current(self):
        self._save_choice(34, "F", "keep_document")
        res = save_cell_reconciliation_choice(
            boq_name=self.boq, sheet_name=self.sheet, excel_row=34, col_letter="F",
            committed_version=self.cv, choice="",  # blank -> CLEAR
        )
        self.assertEqual(res["froze_prior"], 1)
        self.assertEqual(res["is_current"], 0)
        self.assertIsNone(res["choice"])
        self.assertEqual(len(self._current_choice(34, "F")), 0, "cleared -> no current (unset)")
        # but the frozen historical record is retained (never deleted)
        self.assertEqual(len(self._all_choice_versions(34, "F")), 1)

    # -- READ ---------------------------------------------------------------

    def test_get_sheet_reconciliation_choices(self):
        self._save_choice(34, "F", "keep_document")
        self._save_choice(34, "I", "take_formula")
        out = get_sheet_reconciliation_choices(
            boq_name=self.boq, sheet_name=self.sheet, committed_version=self.cv,
        )["choices"]
        by_col = {c["col_letter"]: c["choice"] for c in out}
        self.assertEqual(by_col, {"F": "keep_document", "I": "take_formula"})

    def test_get_priced_rows_includes_reconciliation_choices(self):
        self._save_choice(34, "F", "take_formula")
        res = get_priced_rows(boq_name=self.boq, sheet_name=self.sheet)
        self.assertIn("reconciliation_choices", res)
        self.assertEqual(
            res["reconciliation_choices"],
            [{"excel_row": 34, "col_letter": "F", "choice": "take_formula"}],
        )

    # -- NEGATIVE -----------------------------------------------------------

    def test_save_to_nonexistent_cell_throws(self):
        with self.assertRaises(frappe.ValidationError):
            self._save_choice(9999, "F", "keep_document")

    def test_save_to_nonexistent_sheet_throws(self):
        with self.assertRaises(frappe.ValidationError):
            save_cell_reconciliation_choice(
                boq_name=self.boq, sheet_name="No Such Sheet ", excel_row=34, col_letter="F",
                committed_version=self.cv, choice="keep_document",
            )

    def test_save_to_nonexistent_boq_throws(self):
        with self.assertRaises(frappe.ValidationError):
            save_cell_reconciliation_choice(
                boq_name="NOPE-DOES-NOT-EXIST", sheet_name=self.sheet, excel_row=34,
                col_letter="F", committed_version=self.cv, choice="keep_document",
            )

    def test_missing_col_letter_throws(self):
        with self.assertRaises(frappe.ValidationError):
            save_cell_reconciliation_choice(
                boq_name=self.boq, sheet_name=self.sheet, excel_row=34,
                committed_version=self.cv, choice="keep_document",
            )

    def test_missing_committed_version_throws(self):
        with self.assertRaises(frappe.ValidationError):
            save_cell_reconciliation_choice(
                boq_name=self.boq, sheet_name=self.sheet, excel_row=34, col_letter="F",
                choice="keep_document",
            )

    def test_invalid_choice_token_throws(self):
        with self.assertRaises(frappe.ValidationError):
            self._save_choice(34, "F", "bogus_choice")

    # -- INVALIDATION (D3): surgical, per-cell, column-aware re-arm ----------

    def test_rate_save_rearms_only_the_referencing_column_choice(self):
        # Choices on F@34 (references E via qty x rate), I@34 (qty-only -> no rate), F@35 (refs E
        # but a DIFFERENT row).
        self._save_choice(34, "F", "keep_document")
        self._save_choice(34, "I", "keep_document")
        self._save_choice(35, "F", "keep_document")
        # Save a rate on E (rate Phase 1 combined) at row 34.
        res = save_cell_price(
            boq_name=self.boq, sheet_name=self.sheet, excel_row=34, col_letter="E",
            committed_version=self.cv, rate=125.0, area="Phase 1", rate_kind="combined_rate",
        )
        self.assertEqual(res["rearmed_choices"], 1, "exactly the one referencing cell re-armed")
        self.assertEqual(len(self._current_choice(34, "F")), 0, "F@34 references E -> re-armed")
        self.assertEqual(len(self._current_choice(34, "I")), 1, "I@34 is qty-only -> NOT re-armed")
        self.assertEqual(len(self._current_choice(35, "F")), 1, "F@35 is a different row -> NOT re-armed")

    def test_rate_save_on_unreferenced_rate_rearms_nothing(self):
        # H = rate Phase 2 combined. F's formula binds to Phase 1, so it references E (Phase 1),
        # NOT H. A rate save on H@34 must re-arm NOTHING (F@34's choice survives).
        self._save_choice(34, "F", "keep_document")
        res = save_cell_price(
            boq_name=self.boq, sheet_name=self.sheet, excel_row=34, col_letter="H",
            committed_version=self.cv, rate=80.0, area="Phase 2", rate_kind="combined_rate",
        )
        self.assertEqual(res["rearmed_choices"], 0, "F binds Phase 1 -> H (Phase 2) feeds it nothing")
        self.assertEqual(len(self._current_choice(34, "F")), 1, "F@34 choice survives")

    def test_formula_remove_clears_column_choices_silently(self):
        self._save_choice(34, "F", "keep_document")
        self._save_choice(35, "F", "take_formula")
        res = save_amount_formula(
            boq_name=self.boq, sheet_name=self.sheet, committed_version=self.cv,
            target_value_field="amount_by_area", target_value_key=None,
            target_rate_subkey="total", formula="",  # CLEAR
        )
        self.assertTrue(res["cleared"])
        self.assertEqual(res["rearmed_choices"], 2, "both F rows cleared on formula remove")
        self.assertEqual(len(self._current_choice(34, "F")), 0)
        self.assertEqual(len(self._current_choice(35, "F")), 0)

    def test_formula_save_rearms_column_choices(self):
        self._save_choice(34, "F", "keep_document")
        res = save_amount_formula(
            boq_name=self.boq, sheet_name=self.sheet, committed_version=self.cv,
            target_value_field="amount_by_area", target_value_key=None,
            target_rate_subkey="total", formula=_FIXTURE_FORMULA_LEAF,  # a NEW formula
        )
        self.assertFalse(res["cleared"])
        self.assertGreaterEqual(res["rearmed_choices"], 1)
        self.assertEqual(len(self._current_choice(34, "F")), 0, "the column's choice re-armed on save")


# ====================================================================================
# Slice 5a -- Excel write-back backend (export_writeback)
# ====================================================================================
import base64 as _b64
import os as _os
import tempfile as _tempfile

import openpyxl as _openpyxl

from nirmaan_stack.api.boq.wizard import export_merges
from nirmaan_stack.api.boq.wizard.export_writeback import (
    _COLOR_HEX,
    _PRICED_HIGHLIGHT_HEX,
    _apply_colors,
    _apply_priced_highlight,
    _assert_fidelity,
    _fidelity_snapshot,
    _generate_priced_workbook,
    _resolve_sheet_plan,
    _rightmost_mapped_col_index,
    _safe_export_basename,
    _stamp_rates,
    _write_remark_column,
    export_priced_workbook,
)

# The committed fixture's role map (mirrors test_review_screen.COMMITTED_FIXTURE_ROLE_MAP):
# A-I mapped, so the TRUE data edge is I (9) and the remark column is J (10).
_FIX_ROLE_MAP = {
    "A": {"role": "sl_no", "area": None},
    "B": {"role": "description", "area": None},
    "C": {"role": "unit", "area": None},
    "D": {"role": "qty", "area": "Phase 1"},
    "E": {"role": "rate_combined_by_area", "area": "Phase 1"},
    "F": {"role": "amount_total_by_area", "area": "Phase 1"},
    "G": {"role": "qty", "area": "Phase 2"},
    "H": {"role": "rate_combined_by_area", "area": "Phase 2"},
    "I": {"role": "amount_install_by_area", "area": "Phase 2"},
}


def _new_ws(title="S"):
    """A fresh single-sheet workbook for pure-helper tests."""
    wb = _openpyxl.Workbook()
    ws = wb.active
    ws.title = title
    return wb, ws


def _save_tmp(wb):
    """Save a workbook to a throwaway temp path; caller unlinks."""
    fd, path = _tempfile.mkstemp(suffix=".xlsx")
    _os.close(fd)
    wb.save(path)
    return path


class TestExportWritebackPureHelpers(FrappeTestCase):
    """Pure worksheet/fidelity helpers -- hermetic, no DB, synthetic workbooks."""

    def test_stamp_rates_lands_value_preserves_paired_formula(self):
        wb, ws = _new_ws()
        ws["D36"] = 10
        ws["E36"] = None                  # a blank rate cell
        ws["F36"] = "=D36*E36"            # paired amount formula
        skipped, written = _stamp_rates(ws, [{"excel_row": 36, "col_letter": "E", "rate": 123.45}])
        self.assertEqual(ws["E36"].value, 123.45, "rate stamped into the blank cell")
        self.assertEqual(ws["F36"].value, "=D36*E36", "paired amount formula preserved")
        self.assertEqual(skipped, [], "a value cell is not skipped")
        self.assertEqual(written, [("E", 36)], "the stamped cell is reported as written")

    def test_stamp_rates_skips_formula_cell(self):
        wb, ws = _new_ws()
        ws["E10"] = "=SUM(H10:I10)"       # the VRF combined-rate case (a formula rate cell)
        skipped, written = _stamp_rates(ws, [{"excel_row": 10, "col_letter": "E", "rate": 999.0}])
        self.assertEqual(ws["E10"].value, "=SUM(H10:I10)", "formula rate cell NOT overwritten")
        self.assertEqual(skipped, [{"excel_row": 10, "col_letter": "E"}], "formula cell reported skipped")
        self.assertEqual(written, [], "a skipped formula cell is NOT reported written (-> no highlight)")

    def test_stamp_rates_distinguishes_formula_vs_value_vs_blank(self):
        wb, ws = _new_ws()
        ws["E1"] = "=A1+B1"   # formula -> skip
        ws["E2"] = 500        # static value -> overwrite
        ws["E3"] = None       # blank -> overwrite
        skipped, written = _stamp_rates(ws, [
            {"excel_row": 1, "col_letter": "E", "rate": 1.0},
            {"excel_row": 2, "col_letter": "E", "rate": 2.0},
            {"excel_row": 3, "col_letter": "E", "rate": 3.0},
        ])
        self.assertEqual(ws["E1"].value, "=A1+B1")
        self.assertEqual(ws["E2"].value, 2.0)
        self.assertEqual(ws["E3"].value, 3.0)
        self.assertEqual(skipped, [{"excel_row": 1, "col_letter": "E"}],
                         "only the formula cell is skipped")
        self.assertEqual(written, [("E", 2), ("E", 3)],
                         "only the two value/blank cells are reported written")

    def test_priced_highlight_on_stamped_cell(self):
        wb, ws = _new_ws()
        ws["E36"] = None
        _, written = _stamp_rates(ws, [{"excel_row": 36, "col_letter": "E", "rate": 50.0}])
        n = _apply_priced_highlight(ws, written)
        self.assertEqual(n, 1)
        self.assertEqual(ws["E36"].fill.fill_type, "solid")
        self.assertIn(_PRICED_HIGHLIGHT_HEX, ws["E36"].fill.fgColor.rgb or "",
                      "stamped rate cell carries the muted-teal verification fill")
        self.assertEqual(ws["E36"].value, 50.0, "the fill does not disturb the stamped rate value")

    def test_priced_highlight_excludes_skipped_formula_cell(self):
        wb, ws = _new_ws()
        ws["E10"] = "=SUM(H10:I10)"   # a formula rate cell -> skipped, never written
        _, written = _stamp_rates(ws, [{"excel_row": 10, "col_letter": "E", "rate": 999.0}])
        _apply_priced_highlight(ws, written)
        # RULE 1: a skipped formula cell gets NO teal (no fill applied).
        self.assertIsNone(ws["E10"].fill.fill_type, "skipped formula cell has NO highlight")
        self.assertNotIn(_PRICED_HIGHLIGHT_HEX, ws["E10"].fill.fgColor.rgb or "")

    def test_priced_highlight_distinct_from_user_tokens(self):
        # The system teal must not collide with any of the 8 user token hexes.
        self.assertNotIn(_PRICED_HIGHLIGHT_HEX, set(_COLOR_HEX.values()),
                         "the system highlight hex is distinct from every user color token")

    def test_priced_highlight_wins_collision_user_color_on_nonstamped_untouched(self):
        # Simulate the worker's pass order: stamp -> apply_colors -> apply_priced_highlight.
        wb, ws = _new_ws()
        ws["E5"] = None   # will be stamped
        _, written = _stamp_rates(ws, [{"excel_row": 5, "col_letter": "E", "rate": 7.0}])
        _apply_colors(ws, [
            {"excel_row": 5, "col_letter": "E", "color": "red"},   # collision: same as a stamped cell
            {"excel_row": 5, "col_letter": "B", "color": "blue"},  # non-stamped cell
        ])
        _apply_priced_highlight(ws, written)
        # RULE 2: system teal WINS on the stamped cell (overrides the user red there)...
        self.assertIn(_PRICED_HIGHLIGHT_HEX, ws["E5"].fill.fgColor.rgb or "",
                      "system teal overrides the user color on a stamped rate cell")
        self.assertNotIn(_COLOR_HEX["red"], ws["E5"].fill.fgColor.rgb or "")
        # ...but a user color on a NON-stamped cell is untouched.
        self.assertIn(_COLOR_HEX["blue"], ws["B5"].fill.fgColor.rgb or "",
                      "user color on a non-stamped cell is preserved")

    def test_apply_colors_fills_any_cell_incl_formula(self):
        wb, ws = _new_ws()
        ws["B5"] = "description text"       # a NON-rate cell
        ws["F36"] = "=D36*E36"             # a formula cell
        applied = _apply_colors(ws, [
            {"excel_row": 5, "col_letter": "B", "color": "red"},
            {"excel_row": 36, "col_letter": "F", "color": "green"},
        ])
        self.assertEqual(applied, 2)
        self.assertEqual(ws["B5"].fill.fill_type, "solid", "fill applied to non-rate cell")
        self.assertIn(_COLOR_HEX["red"], ws["B5"].fill.fgColor.rgb or "")
        self.assertEqual(ws["F36"].value, "=D36*E36", "formula intact under a color fill")
        self.assertIn(_COLOR_HEX["green"], ws["F36"].fill.fgColor.rgb or "")

    def test_apply_colors_skips_unknown_token(self):
        wb, ws = _new_ws()
        applied = _apply_colors(ws, [{"excel_row": 1, "col_letter": "A", "color": "chartreuse"}])
        self.assertEqual(applied, 0, "an unknown token is skipped, never invented")

    def test_rightmost_mapped_col_index(self):
        self.assertEqual(_rightmost_mapped_col_index(_FIX_ROLE_MAP), 9, "I is the edge")
        self.assertEqual(_rightmost_mapped_col_index({}), 0)
        self.assertEqual(_rightmost_mapped_col_index({"A": {}, "AB": {}}), 28, "AB beyond Z")

    def test_write_remark_column_at_true_edge(self):
        wb, ws = _new_ws()
        col = _write_remark_column(
            ws, [{"excel_row": 34, "remark": "check with Nitesh"}], _FIX_ROLE_MAP, 3
        )
        self.assertEqual(col, "J", "one past the true edge (I) -- NOT inflated max_column")
        self.assertEqual(ws["J3"].value, "Nirmaan Remarks", "header at the data header row")
        self.assertEqual(ws["J34"].value, "check with Nitesh")

    def test_write_remark_column_scans_past_nonempty_target(self):
        # A pre-existing cell in the would-be remark column (J, = edge I + 1) must NOT dead-end
        # the export -- the writer scans rightward to the first genuinely-empty column (K) and
        # places there, leaving the existing data untouched.
        wb, ws = _new_ws()
        ws["J10"] = "real data already here"
        col = _write_remark_column(
            ws, [{"excel_row": 34, "remark": "check with Nitesh"}], _FIX_ROLE_MAP, 3
        )
        self.assertEqual(col, "K", "scanned past the occupied J to the first empty column K")
        self.assertEqual(ws["J10"].value, "real data already here", "pre-existing data untouched")
        self.assertEqual(ws["K3"].value, "Nirmaan Remarks", "header at the data header row")
        self.assertEqual(ws["K34"].value, "check with Nitesh")

    def test_write_remark_column_scans_past_stray_far_row(self):
        # Mirrors BOQ-26-00065 (Electrical): the tender's own "Remarks" is the mapped edge and a
        # single stray estimator note sits far down in the very next column (J167 here). The
        # writer must skip the whole occupied column J -- scanned across ALL rows -- and land at
        # the first empty column K, never throwing.
        wb, ws = _new_ws()
        ws["J167"] = "Item description, scope & Quantities added."
        col = _write_remark_column(ws, [{"excel_row": 34, "remark": "x"}], _FIX_ROLE_MAP, 3)
        self.assertEqual(col, "K", "one stray cell far down still forces a skip to K")
        self.assertEqual(
            ws["J167"].value, "Item description, scope & Quantities added.",
            "the stray note is preserved, never overwritten",
        )
        self.assertEqual(ws["K34"].value, "x")

    def test_write_remark_column_scans_past_consecutive_occupied(self):
        # Two occupied trailing columns in a row (J and K) -> land at L (first empty after both).
        wb, ws = _new_ws()
        ws["J10"] = "a"
        ws["K200"] = "b"
        col = _write_remark_column(ws, [{"excel_row": 34, "remark": "x"}], _FIX_ROLE_MAP, 3)
        self.assertEqual(col, "L", "skips every occupied trailing column, not just the first")
        self.assertEqual(ws["L34"].value, "x")

    def test_column_is_free(self):
        wb, ws = _new_ws()
        self.assertTrue(export_merges.column_is_free(ws, 10, 1))
        ws["J7"] = 0          # a real 0 is data, not empty
        self.assertFalse(export_merges.column_is_free(ws, 10, 1))

    def test_fidelity_snapshot_clean_round_trip_passes(self):
        wb, ws = _new_ws()
        ws["F1"] = "=A1+B1"
        ws["F2"] = "=A2+B2"
        ws.merge_cells("A1:B1")
        before = _fidelity_snapshot(wb)
        path = _save_tmp(wb)
        try:
            wb2 = _openpyxl.load_workbook(path, data_only=False)
            after = _fidelity_snapshot(wb2)
            wb2.close()
        finally:
            _os.unlink(path)
        self.assertEqual(before["formulas"], 2)
        self.assertEqual(before["merges"], 1)
        _assert_fidelity(before, after)  # must NOT raise on a clean round-trip

    def test_assert_fidelity_fails_on_divergence(self):
        base = {"formulas": 5, "merges": 2, "sheets": 3, "defined_names": 4585}
        # Each of the four invariants must be caught (non-vacuous).
        for k in ("formulas", "merges", "sheets", "defined_names"):
            bad = dict(base)
            bad[k] = base[k] - 1
            with self.assertRaises(frappe.exceptions.ValidationError, msg=f"{k} divergence must raise"):
                _assert_fidelity(base, bad)
        _assert_fidelity(base, dict(base))  # identical -> no raise

    # -- _safe_export_basename (the download-filename base) ------------------
    def test_safe_basename_prefers_display_name(self):
        self.assertEqual(
            _safe_export_basename("Tender ABC Project", "BOQ-26-00001"),
            "Tender ABC Project")

    def test_safe_basename_falls_back_to_docname_when_blank(self):
        for blank in (None, "", "   "):
            self.assertEqual(_safe_export_basename(blank, "BOQ-26-00001"), "BOQ-26-00001")

    def test_safe_basename_strips_unsafe_chars(self):
        # Slashes/colons etc. are illegal in filenames -> stripped, not left in.
        self.assertEqual(
            _safe_export_basename('Site A/B: Q1 "final"?', "BOQ-26-00001"),
            "Site AB Q1 final")

    def test_safe_basename_docname_fallback_when_all_chars_unsafe(self):
        self.assertEqual(_safe_export_basename('/\\:*?"<>|', "BOQ-26-00001"), "BOQ-26-00001")

    def test_safe_basename_collapses_whitespace(self):
        self.assertEqual(
            _safe_export_basename("  Tender   ABC  ", "BOQ-26-00001"), "Tender ABC")


class TestExportWritebackEndToEnd(FrappeTestCase):
    """The worker against the committed fixture + a synthetic workbook injected (bypassing
    the S3 fetch, which is a one-line reused helper). Exercises version resolution, stamping,
    the fidelity guard, last_exported_at, and the skipped-formula report."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.test_project = _make_project()
        boq = frappe.new_doc("BOQs")
        boq.project = cls.test_project.name
        boq.boq_name = "Export WB Test BoQ"
        boq.tax_treatment = "Pre-tax"
        boq.insert(set_name=fixture_boq_name("PRICING"), ignore_permissions=True)
        frappe.db.commit()
        cls.boq = boq.name
        cls.sheet = "Export Fix "          # VERBATIM trailing space (#152)
        cls.sheet_stripped = "Export Fix"   # openpyxl tab title (Excel trims trailing space)
        cls.cv = 1
        cls.fixture = build_committed_sheet_fixture(cls.boq, cls.sheet, commit_version=cls.cv)

    @classmethod
    def tearDownClass(cls):
        cleanup_committed_fixture(cls.boq)
        purge_boq(cls.boq)
        _cleanup_project(cls.test_project.name)
        super().tearDownClass()

    def setUp(self):
        frappe.db.delete(_PRICING, {"boq": self.boq})
        frappe.db.delete(_COLOR_DT, {"boq": self.boq})
        frappe.db.delete(_REMARK_DT, {"boq": self.boq})
        # reset last_exported_at on the committed sheet so each test starts unstamped
        frappe.db.set_value("BoQ Sheet", self.fixture["bqsh"], "last_exported_at", None,
                            update_modified=False)
        frappe.db.commit()

    # -- builders -----------------------------------------------------------
    def _add_price(self, excel_row, col_letter, rate):
        doc = frappe.new_doc(_PRICING)
        doc.boq = self.boq
        doc.sheet_name = self.sheet  # VERBATIM
        doc.excel_row = excel_row
        doc.col_letter = col_letter
        doc.committed_version = self.cv
        doc.rate = rate
        doc.is_filled = 1
        doc.pricing_version = 1
        doc.is_current = 1
        doc.priced_at = frappe.utils.now()
        doc.is_finalized = 0
        doc.insert(ignore_permissions=True)
        frappe.db.commit()

    def _add_color(self, excel_row, col_letter, color):
        doc = frappe.new_doc(_COLOR_DT)
        doc.boq = self.boq
        doc.sheet_name = self.sheet
        doc.excel_row = excel_row
        doc.col_letter = col_letter
        doc.committed_version = self.cv
        doc.color = color
        doc.color_version = 1
        doc.is_current = 1
        doc.colored_at = frappe.utils.now()
        doc.insert(ignore_permissions=True)
        frappe.db.commit()

    def _add_remark(self, excel_row, remark):
        doc = frappe.new_doc(_REMARK_DT)
        doc.boq = self.boq
        doc.sheet_name = self.sheet
        doc.excel_row = excel_row
        doc.committed_version = self.cv
        doc.remark = remark
        doc.remark_version = 1
        doc.is_current = 1
        doc.remarked_at = frappe.utils.now()
        doc.insert(ignore_permissions=True)
        frappe.db.commit()

    def _synthetic_path(self, formula_rate=False):
        """A workbook whose tab matches the fixture sheet (stripped title), with the role-map
        columns + a paired amount formula (fidelity anchor) and the priced rate cells."""
        wb = _openpyxl.Workbook()
        ws = wb.active
        ws.title = self.sheet_stripped
        for r in (34, 35):
            ws["D{}".format(r)] = 10
            ws["E{}".format(r)] = "=H{0}:I{0}".format(r) if formula_rate else None
            ws["F{}".format(r)] = "=D{0}*E{0}".format(r)   # amount formula -> the fidelity anchor
        return _save_tmp(wb)

    def _load_b64(self, content_base64):
        raw = _b64.b64decode(content_base64)
        fd, path = _tempfile.mkstemp(suffix=".xlsx")
        _os.write(fd, raw)
        _os.close(fd)
        wb = _openpyxl.load_workbook(path, data_only=False)
        _os.unlink(path)
        return wb

    # -- POSITIVE -----------------------------------------------------------
    def test_generate_stamps_rate_and_sets_last_exported_at(self):
        self._add_price(34, "E", 250.0)
        path = self._synthetic_path()
        try:
            res = _generate_priced_workbook(self.boq, [self.sheet], path)
        finally:
            _os.unlink(path)
        self.assertEqual(res["exported_sheets"], [self.sheet])
        self.assertEqual(res["skipped_formula_columns"], {})
        wb = self._load_b64(res["content_base64"])
        ws = wb[self.sheet_stripped]
        self.assertEqual(ws["E34"].value, 250.0, "rate stamped")
        self.assertEqual(ws["F34"].value, "=D34*E34", "paired amount formula preserved")
        wb.close()
        # last_exported_at stamped on the committed BoQ Sheet via set_value
        stamped = frappe.db.get_value("BoQ Sheet", self.fixture["bqsh"], "last_exported_at")
        self.assertIsNotNone(stamped, "last_exported_at stamped on the exported sheet")

    def test_filename_uses_display_name_not_docname(self):
        # The download filename mirrors the ORIGINAL uploaded BoQ name (the friendly
        # boq_name field), not the docname primary key.
        self._add_price(34, "E", 250.0)
        path = self._synthetic_path()
        try:
            res = _generate_priced_workbook(
                self.boq, [self.sheet], path, display_name="Tender ABC Project"
            )
        finally:
            _os.unlink(path)
        self.assertTrue(res["filename"].startswith("Tender ABC Project_priced_"),
                        f"friendly name expected, got {res['filename']!r}")
        self.assertTrue(res["filename"].endswith(".xlsx"))
        self.assertNotIn(self.boq, res["filename"], "docname must not leak into the filename")

    def test_filename_falls_back_to_docname_when_no_display_name(self):
        # display_name omitted (the pre-existing 3-arg call shape) -> docname fallback.
        self._add_price(34, "E", 250.0)
        path = self._synthetic_path()
        try:
            res = _generate_priced_workbook(self.boq, [self.sheet], path)
        finally:
            _os.unlink(path)
        self.assertTrue(res["filename"].startswith(f"{self.boq}_priced_"),
                        f"docname fallback expected, got {res['filename']!r}")

    def test_generate_priced_highlight_only_on_stamped_rate_cells(self):
        self._add_price(34, "E", 250.0)         # stamped rate cell -> teal
        self._add_color(34, "B", "purple")      # user color on a non-stamped (description) cell
        self._add_remark(34, "verify qty")      # remark -> Nirmaan Remarks column J
        path = self._synthetic_path()
        try:
            res = _generate_priced_workbook(self.boq, [self.sheet], path)
        finally:
            _os.unlink(path)
        wb = self._load_b64(res["content_base64"])
        ws = wb[self.sheet_stripped]
        # stamped rate cell carries the system teal
        self.assertIn(_PRICED_HIGHLIGHT_HEX, ws["E34"].fill.fgColor.rgb or "",
                      "stamped rate cell highlighted teal")
        # RULE 3: NOT on the amount/formula cell, NOT on the remark column, NOT on the user-color cell
        self.assertNotIn(_PRICED_HIGHLIGHT_HEX, ws["F34"].fill.fgColor.rgb or "",
                         "amount/formula cell never highlighted")
        self.assertNotIn(_PRICED_HIGHLIGHT_HEX, ws["J34"].fill.fgColor.rgb or "",
                         "remark cell never highlighted")
        self.assertIn(_COLOR_HEX["purple"], ws["B34"].fill.fgColor.rgb or "",
                      "user color on a non-stamped cell is preserved (not teal)")
        self.assertEqual(ws["E34"].value, 250.0, "the highlight did not disturb the stamped rate")
        wb.close()

    def test_generate_highlight_skips_formula_rate_cell(self):
        self._add_price(34, "E", 999.0)
        path = self._synthetic_path(formula_rate=True)  # E34 is a formula
        try:
            res = _generate_priced_workbook(self.boq, [self.sheet], path)
        finally:
            _os.unlink(path)
        wb = self._load_b64(res["content_base64"])
        # RULE 1: a skipped formula rate cell gets NO teal (it was never written).
        self.assertNotIn(_PRICED_HIGHLIGHT_HEX, wb[self.sheet_stripped]["E34"].fill.fgColor.rgb or "",
                         "skipped formula rate cell carries no highlight")
        self.assertEqual(res["skipped_formula_columns"], {self.sheet: ["E"]})
        wb.close()

    def test_generate_reports_skipped_formula_rate_column(self):
        self._add_price(34, "E", 999.0)
        path = self._synthetic_path(formula_rate=True)  # E34/E35 are formulas
        try:
            res = _generate_priced_workbook(self.boq, [self.sheet], path)
        finally:
            _os.unlink(path)
        self.assertEqual(res["skipped_formula_columns"], {self.sheet: ["E"]},
                         "the formula rate column is reported skipped")
        wb = self._load_b64(res["content_base64"])
        self.assertEqual(wb[self.sheet_stripped]["E34"].value, "=H34:I34",
                         "formula rate cell left untouched")
        wb.close()

    def test_generate_applies_remark_column(self):
        self._add_remark(34, "verify qty")
        path = self._synthetic_path()
        try:
            res = _generate_priced_workbook(self.boq, [self.sheet], path)
        finally:
            _os.unlink(path)
        self.assertEqual(res["remark_columns"], {self.sheet: "J"})
        wb = self._load_b64(res["content_base64"])
        ws = wb[self.sheet_stripped]
        self.assertEqual(ws["J3"].value, "Nirmaan Remarks")
        self.assertEqual(ws["J34"].value, "verify qty")
        wb.close()

    def test_generate_color_fill_present_in_output(self):
        self._add_color(34, "B", "blue")     # color on a non-rate (description) column
        path = self._synthetic_path()
        try:
            res = _generate_priced_workbook(self.boq, [self.sheet], path)
        finally:
            _os.unlink(path)
        wb = self._load_b64(res["content_base64"])
        self.assertEqual(wb[self.sheet_stripped]["B34"].fill.fill_type, "solid",
                         "color fill survived the save round-trip")
        wb.close()

    # -- NEGATIVE -----------------------------------------------------------
    def test_resolve_plan_throws_for_uncommitted_sheet(self):
        with self.assertRaises(frappe.exceptions.ValidationError):
            _resolve_sheet_plan(self.boq, "No Such Sheet")

    def test_endpoint_unknown_boq_throws(self):
        with self.assertRaises(frappe.exceptions.ValidationError):
            export_priced_workbook(boq_name="BOQ-NOPE-99999", sheet_names=[self.sheet])

    def test_endpoint_empty_sheet_names_throws(self):
        with self.assertRaises(frappe.exceptions.ValidationError):
            export_priced_workbook(boq_name=self.boq, sheet_names=[])

    def test_endpoint_missing_boq_throws(self):
        with self.assertRaises(frappe.exceptions.ValidationError):
            export_priced_workbook(boq_name=None, sheet_names=[self.sheet])


class TestSheetLock(FrappeTestCase):
    """Slice (3): the DELIBERATE, per-sheet, persisted, server-enforced read-only lock --
    the pricing twin of the review-screen "Finalized" freeze.

    Covers: lock_sheet/unlock_sheet stamp+clear BoQ Sheet.is_locked/locked_by/locked_at;
    ANY user may unlock (no role/ownership check); _guard_sheet_not_locked REJECTS all SIX
    pricing write endpoints when locked (reject-mutates-nothing); get_priced_rows +
    get_committed_state surface is_locked; a re-commit (a fresh BoQ Sheet row) starts UNLOCKED
    (the lock NEVER carries forward). Reuses the shared committed fixture (Line Item row 34 is
    qty-bearing on rate col E / amount cols F[total] + I[install]); sheet_name VERBATIM (#152)."""

    _SHEET_DT = "BoQ Sheet"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.test_project = _make_project()
        boq = frappe.new_doc("BOQs")
        boq.project = cls.test_project.name
        boq.boq_name = "Sheet Lock Test BoQ"
        boq.insert(set_name=fixture_boq_name("PRICING"), ignore_permissions=True)
        frappe.db.commit()
        cls.boq = boq.name
        cls.sheet = "Lock Me "  # VERBATIM trailing space (#152)
        cls.cv = 1
        cls.fixture = build_committed_sheet_fixture(cls.boq, cls.sheet, commit_version=cls.cv)
        cls.bqsh = cls.fixture["bqsh"]
        # Make the sheet formula-COMPLETE so save_cell_price reaches the lock/priceability/write
        # (the mandatory-formula gate fires before priceability; the lock guard fires first).
        _declare_fixture_amount_formulas(cls.boq, cls.sheet, cls.cv)
        # Slice G2b: categorise the fixture's rate-editable rows so the category gate is satisfied.
        _categorise_fixture_eligible_rows(cls.boq, cls.sheet, cls.cv)
        # get_committed_state iterates BoQ Committed Sheet Grid rows -- the shared node fixture
        # doesn't create one, so add a minimal is_current grid row for the is_locked-surface test.
        grid = frappe.new_doc("BoQ Committed Sheet Grid")
        grid.boq = cls.boq
        grid.source_sheet_name = cls.sheet  # VERBATIM (#152)
        grid.commit_version = cls.cv
        grid.is_current = 1
        grid.committed_at = frappe.utils.now()
        grid.sheet_disposition = "grid_and_nodes"
        grid.insert(ignore_permissions=True)
        cls.grid = grid.name
        frappe.db.commit()

    @classmethod
    def tearDownClass(cls):
        purge_docs("BoQ Committed Sheet Grid", {"boq": cls.boq})
        frappe.db.delete(_FORMULA_DT, {"boq": cls.boq})
        cleanup_committed_fixture(cls.boq)
        purge_boq(cls.boq)
        _cleanup_project(cls.test_project.name)
        super().tearDownClass()

    def setUp(self):
        # Clean slate: clear the overlays + the concurrency lock, and UNLOCK the sheet.
        for dt in (_PRICING, _LOCK_DT, _REMARK_DT, _COLOR_DT, _DISMISSAL_DT, _CHOICE_DT):
            purge_docs(dt, {"boq": self.boq})
        unlock_sheet(boq_name=self.boq, sheet_name=self.sheet, committed_version=self.cv)
        frappe.db.commit()

    # -- lock_sheet / unlock_sheet stamp + clear the three fields ----------------

    def test_lock_then_unlock_sets_and_clears_fields(self):
        res = lock_sheet(boq_name=self.boq, sheet_name=self.sheet, committed_version=self.cv)
        self.assertEqual(res["is_locked"], 1)
        self.assertTrue(res["locked_by"])
        self.assertEqual(frappe.db.get_value(self._SHEET_DT, self.bqsh, "is_locked"), 1)
        self.assertTrue(frappe.db.get_value(self._SHEET_DT, self.bqsh, "locked_by"))
        self.assertTrue(frappe.db.get_value(self._SHEET_DT, self.bqsh, "locked_at"))
        res2 = unlock_sheet(boq_name=self.boq, sheet_name=self.sheet, committed_version=self.cv)
        self.assertEqual(res2["is_locked"], 0)
        self.assertIsNone(res2["locked_by"])
        self.assertEqual(frappe.db.get_value(self._SHEET_DT, self.bqsh, "is_locked"), 0)
        self.assertFalse(frappe.db.get_value(self._SHEET_DT, self.bqsh, "locked_by"))

    def test_unlock_works_regardless_of_who_locked(self):
        # ANY user may unlock -- there is NO ownership/role check. Lock, then forge a DIFFERENT
        # locked_by, then unlock as the current (non-locker) user: it must still clear.
        lock_sheet(boq_name=self.boq, sheet_name=self.sheet, committed_version=self.cv)
        frappe.db.set_value(self._SHEET_DT, self.bqsh, "locked_by", "someone.else@example.com")
        frappe.db.commit()
        res = unlock_sheet(boq_name=self.boq, sheet_name=self.sheet, committed_version=self.cv)
        self.assertEqual(res["is_locked"], 0)
        self.assertIsNone(frappe.db.get_value(self._SHEET_DT, self.bqsh, "locked_by"))

    # -- the guard: ALL SIX save_* paths rejected when locked, mutating nothing --

    def test_locked_rejects_every_save_path_and_writes_nothing(self):
        lock_sheet(boq_name=self.boq, sheet_name=self.sheet, committed_version=self.cv)

        def assert_locked(thunk):
            with self.assertRaises(frappe.ValidationError) as ctx:
                thunk()
            self.assertIn("locked", str(ctx.exception).lower())

        assert_locked(lambda: save_cell_price(
            boq_name=self.boq, sheet_name=self.sheet, excel_row=34, col_letter="E",
            committed_version=self.cv, rate=10.0, area="Phase 1"))
        # override does NOT bypass the lock (it loosens only the priceability axis).
        assert_locked(lambda: save_cell_price(
            boq_name=self.boq, sheet_name=self.sheet, excel_row=34, col_letter="E",
            committed_version=self.cv, rate=10.0, area="Phase 1", allow_non_priceable=True))
        assert_locked(lambda: save_cell_color(
            boq_name=self.boq, sheet_name=self.sheet, excel_row=34, col_letter="E",
            committed_version=self.cv, color="green"))
        assert_locked(lambda: save_row_remark(
            boq_name=self.boq, sheet_name=self.sheet, excel_row=34,
            committed_version=self.cv, remark="x"))
        assert_locked(lambda: save_cell_dismissal(
            boq_name=self.boq, sheet_name=self.sheet, excel_row=34,
            committed_version=self.cv, flag_kind="needs_rate", dismissed=True))
        assert_locked(lambda: save_cell_reconciliation_choice(
            boq_name=self.boq, sheet_name=self.sheet, excel_row=34, col_letter="F",
            committed_version=self.cv, choice="keep_document"))
        assert_locked(lambda: save_amount_formula(
            boq_name=self.boq, sheet_name=self.sheet, committed_version=self.cv,
            target_value_field="amount_by_area", target_value_key=None,
            target_rate_subkey="total", formula=_FIXTURE_FORMULA_LEAF))

        # reject-mutates-nothing: no overlay rows written, and the concurrency lock never acquired
        # (the deliberate-lock guard sits BEFORE acquire_or_refresh).
        for dt in (_PRICING, _REMARK_DT, _COLOR_DT, _DISMISSAL_DT, _CHOICE_DT):
            self.assertEqual(
                frappe.db.count(dt, {"boq": self.boq, "is_current": 1}), 0,
                f"{dt}: a locked reject wrote a record",
            )
        self.assertEqual(frappe.db.count(_LOCK_DT, {"boq": self.boq}), 0,
                         "the concurrency lock was acquired on a locked reject")

    def test_unlocked_allows_saves(self):
        # After setUp (unlocked), a priceable rate save passes through byte-for-byte (regression).
        res = save_cell_price(
            boq_name=self.boq, sheet_name=self.sheet, excel_row=34, col_letter="E",
            committed_version=self.cv, rate=150.0, area="Phase 1")
        self.assertTrue(res["ok"])
        self.assertEqual(
            frappe.db.count(_PRICING, {"boq": self.boq, "sheet_name": self.sheet,
                                       "excel_row": 34, "is_current": 1}), 1)

    # -- the flag rides the existing reads ---------------------------------------

    def test_get_priced_rows_surfaces_is_locked(self):
        self.assertFalse(get_priced_rows(boq_name=self.boq, sheet_name=self.sheet)["is_locked"])
        lock_sheet(boq_name=self.boq, sheet_name=self.sheet, committed_version=self.cv)
        self.assertTrue(get_priced_rows(boq_name=self.boq, sheet_name=self.sheet)["is_locked"])

    def test_get_committed_state_surfaces_is_locked(self):
        def my_row():
            state = get_committed_state(boq_name=self.boq)["committed_state"]
            return next(r for r in state if r["sheet_name"] == self.sheet)
        self.assertIn("is_locked", my_row())
        self.assertFalse(my_row()["is_locked"])
        lock_sheet(boq_name=self.boq, sheet_name=self.sheet, committed_version=self.cv)
        self.assertTrue(my_row()["is_locked"])

    # -- re-commit invalidates: a fresh version starts UNLOCKED ------------------

    def test_recommit_starts_unlocked_lock_does_not_carry_forward(self):
        lock_sheet(boq_name=self.boq, sheet_name=self.sheet, committed_version=self.cv)
        self.assertEqual(_get_sheet_is_locked(self.boq, self.sheet, self.cv), 1)
        # Simulate a re-commit (freeze-and-supersede): freeze v1, insert a FRESH is_current=1
        # BoQ Sheet at v2 -- mirrors _write_committed_boq_sheet, which new_doc()s the row and
        # NEVER sets is_locked, so the new version defaults is_locked=0 (no carry-forward).
        frappe.db.set_value(self._SHEET_DT, self.bqsh, "is_current", 0)
        bs = frappe.new_doc(self._SHEET_DT)
        bs.boq = self.boq
        bs.sheet_name = self.sheet  # VERBATIM (#152)
        bs.sheet_order = 0
        bs.treat_as = "data"
        bs.commit_version = 2
        bs.is_current = 1
        bs.column_role_map = json.dumps({})
        bs.column_headers = json.dumps({})
        bs.area_dimensions = json.dumps([])
        bs.insert(ignore_permissions=True)
        frappe.db.commit()
        try:
            # the NEW current version is UNLOCKED -- the lock did not carry forward.
            self.assertEqual(_get_sheet_is_locked(self.boq, self.sheet, 2), 0)
        finally:
            # Restore the fixture: drop v2, re-mark v1 current (test isolation within the class).
            frappe.db.delete(self._SHEET_DT, bs.name)
            frappe.db.set_value(self._SHEET_DT, self.bqsh, "is_current", 1)
            frappe.db.commit()


class TestGetVersionPricedRows(FrappeTestCase):
    """get_version_priced_rows + get_committed_rows_at_version -- the READ-ONLY version-history
    read (Phase 5 version-view). Builds TWO committed versions of the SAME sheet: an OLD frozen
    v1 (is_current=0) priced at 150 and a CURRENT v2 (is_current=1) priced at 999, and proves the
    cross-version read returns EACH version's own rows + pricing, with editable forced False and no
    lock touch. The CURRENT live read (get_priced_rows) is asserted to still see v2 only -- the hot
    path is untouched. sheet_name carries a trailing space (#152) throughout."""

    _SHEET_DT = "BoQ Sheet"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.test_project = _make_project()
        boq = frappe.new_doc("BOQs")
        boq.project = cls.test_project.name
        boq.boq_name = "Version-View Test BoQ"
        boq.tax_treatment = "Pre-tax"
        boq.insert(set_name=fixture_boq_name("PRICING"), ignore_permissions=True)
        frappe.db.commit()
        cls.boq = boq.name
        cls.sheet = "Ver Fix "  # VERBATIM trailing space (#152)

        # v1: build (is_current=1), declare formulas, price col E (Phase 1 combined) = 150 -> freeze.
        cls.v1 = build_committed_sheet_fixture(cls.boq, cls.sheet, commit_version=1)
        _declare_fixture_amount_formulas(cls.boq, cls.sheet, 1)
        # Slice G2b: categorise BEFORE the setUpClass save below (the gate is on the save path).
        _categorise_fixture_eligible_rows(cls.boq, cls.sheet, 1)
        save_cell_price(boq_name=cls.boq, sheet_name=cls.sheet, excel_row=34, col_letter="E",
                        committed_version=1, rate=150.0, area="Phase 1", rate_kind="combined")
        # Freeze v1 (BoQ Sheet + its nodes) so the CURRENT path resolves v2 unambiguously.
        frappe.db.set_value(cls._SHEET_DT, cls.v1["bqsh"], "is_current", 0)
        frappe.db.sql("UPDATE `tabBOQ Nodes` SET is_current=0 WHERE sheet=%s", cls.v1["bqsh"])
        frappe.db.commit()

        # v2: build (is_current=1), declare formulas, price the SAME cell = 999 (a different rate).
        cls.v2 = build_committed_sheet_fixture(cls.boq, cls.sheet, commit_version=2)
        _declare_fixture_amount_formulas(cls.boq, cls.sheet, 2)
        # Slice G2b: categorise BEFORE the setUpClass save below (the gate is on the save path).
        _categorise_fixture_eligible_rows(cls.boq, cls.sheet, 2)
        save_cell_price(boq_name=cls.boq, sheet_name=cls.sheet, excel_row=34, col_letter="E",
                        committed_version=2, rate=999.0, area="Phase 1", rate_kind="combined")
        frappe.db.commit()

    @classmethod
    def tearDownClass(cls):
        cleanup_committed_fixture(cls.boq)
        purge_boq(cls.boq)
        _cleanup_project(cls.test_project.name)
        super().tearDownClass()

    def _row(self, res, excel_row):
        return next((r for r in res["rows"] if r.get("source_row_number") == excel_row), None)

    # -- the cross-version read returns EACH version's own pricing --------------------

    def test_old_version_returns_its_own_price(self):
        res = get_version_priced_rows(boq_name=self.boq, sheet_name=self.sheet, committed_version=1)
        self.assertEqual(res["commit_version"], 1)
        self.assertEqual(self._row(res, 34)["rate_by_area"]["Phase 1"]["combined_rate"], 150.0,
                         "the OLD version reads its OWN frozen price (150), not the current (999)")
        self.assertTrue(self._row(res, 34)["priced_by_area"]["Phase 1"]["combined_rate"])

    def test_current_version_via_version_read(self):
        res = get_version_priced_rows(boq_name=self.boq, sheet_name=self.sheet, committed_version=2)
        self.assertEqual(res["commit_version"], 2)
        self.assertEqual(self._row(res, 34)["rate_by_area"]["Phase 1"]["combined_rate"], 999.0)

    def test_live_hot_path_still_sees_only_current(self):
        # get_priced_rows (the untouched live editor read) resolves is_current=1 -> v2 (999).
        res = get_priced_rows(boq_name=self.boq, sheet_name=self.sheet)
        self.assertEqual(res["commit_version"], 2)
        self.assertEqual(self._row(res, 34)["rate_by_area"]["Phase 1"]["combined_rate"], 999.0,
                         "the current-version hot path is unchanged and version-isolated")

    # -- read-only posture: editable forced False, no lock touch ----------------------

    def test_version_read_is_read_only(self):
        res = get_version_priced_rows(boq_name=self.boq, sheet_name=self.sheet, committed_version=1)
        self.assertIs(res["editable"], False, "a historical read is never editable")
        self.assertIsNone(res["lock_info"], "a historical read never surfaces a lock holder")

    def test_version_read_no_concurrency_lock_acquired(self):
        # A historical read must NOT create/touch a single-editor lock (unlike a save). The setup
        # pricing acquired locks, so assert the count is UNCHANGED across the read, not absolute-0.
        before = frappe.db.count(_LOCK_DT, {"boq": self.boq})
        get_version_priced_rows(boq_name=self.boq, sheet_name=self.sheet, committed_version=1)
        self.assertEqual(frappe.db.count(_LOCK_DT, {"boq": self.boq}), before,
                         "a read-only version view changed the concurrency-lock state")

    # -- the underlying node read crosses versions ------------------------------------

    def test_committed_rows_at_version_reads_old_nodes(self):
        res = get_committed_rows_at_version(boq_name=self.boq, sheet_name=self.sheet,
                                            committed_version=1)
        self.assertEqual(res["commit_version"], 1)
        row = self._row(res, 34)
        self.assertIsNotNone(row, "the OLD (is_current=0) version's nodes are still readable")
        self.assertTrue(res["column_descriptors"], "old-version descriptors rebuild from its config")

    # -- graceful empty for a version with no node-tier row ---------------------------

    def test_missing_version_returns_empty_rows(self):
        res = get_version_priced_rows(boq_name=self.boq, sheet_name=self.sheet, committed_version=99)
        self.assertEqual(res["rows"], [], "a version with no node-tier sheet returns empty rows")
        self.assertEqual(res["commit_version"], 99)
        self.assertIs(res["editable"], False)

    # -- arg guards -------------------------------------------------------------------

    def test_missing_args_and_unknown_boq_throw(self):
        with self.assertRaises(frappe.ValidationError):
            get_version_priced_rows(boq_name=self.boq, sheet_name=self.sheet)  # no version
        with self.assertRaises(frappe.ValidationError):
            get_version_priced_rows(boq_name="NO_SUCH_BOQ", sheet_name=self.sheet, committed_version=1)


class TestCopyForward(FrappeTestCase):
    """get_copy_forward_plan + apply_copy_forward -- copy RATES from an OLD version into CURRENT
    (version-view slice 2). Seeds a CURRENT v2 + an OLD v1 (priced) with a custom scalar role map
    and crafted node differences to exercise ALL outcomes server-side: clean copy, conflict
    (overwrite/keep), the THREE hard-skips (non_match / no_rate_column / non_priceable), the
    rate-role column re-resolution (column drift), the crafted-client guard, and atomic rollback.
    No amount columns -> the current version is trivially formula-complete. sheet_name #152."""

    _SHEET_DT = "BoQ Sheet"
    _CUR_MAP = {
        "B": {"role": "description", "area": None},
        "C": {"role": "unit", "area": None},
        "D": {"role": "rate_combined", "area": None},
    }
    _OLD_MAP = {
        "B": {"role": "description", "area": None},
        "C": {"role": "unit", "area": None},
        "D": {"role": "rate_combined", "area": None},
        "E": {"role": "rate_supply", "area": None},
    }

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.test_project = _make_project()
        boq = frappe.new_doc("BOQs")
        boq.project = cls.test_project.name
        boq.boq_name = "Copy-Forward Test BoQ"
        boq.tax_treatment = "Pre-tax"
        boq.insert(set_name=fixture_boq_name("PRICING"), ignore_permissions=True)
        frappe.db.commit()
        cls.boq = boq.name
        cls.sheet = "CF Fix "  # VERBATIM trailing space (#152)

        cls._seed_sheet(cls.boq, cls.sheet, 2, 1, cls._CUR_MAP, [
            {"srn": 10, "node_type": "Line Item", "description": "Item A", "qty": 5.0},
            {"srn": 11, "node_type": "Line Item", "description": "Item B EDITED", "qty": 5.0},
            {"srn": 12, "node_type": "Preamble", "description": "Header", "qty": 0.0},
            {"srn": 13, "node_type": "Line Item", "description": "Item D", "qty": 5.0},
            {"srn": 15, "node_type": "Line Item", "description": "Item F", "qty": 5.0},
        ])
        cls._price(cls.boq, cls.sheet, 2, 13, "D", None, "combined_rate", 999.0)

        cls._seed_sheet(cls.boq, cls.sheet, 1, 0, cls._OLD_MAP, [
            {"srn": 10, "node_type": "Line Item", "description": "Item A", "qty": 5.0},
            {"srn": 11, "node_type": "Line Item", "description": "Item B", "qty": 5.0},
            {"srn": 12, "node_type": "Preamble", "description": "Header", "qty": 0.0},
            {"srn": 13, "node_type": "Line Item", "description": "Item D", "qty": 5.0},
            {"srn": 14, "node_type": "Line Item", "description": "Item E", "qty": 5.0},
            {"srn": 15, "node_type": "Line Item", "description": "Item F", "qty": 5.0},
        ])
        cls._price(cls.boq, cls.sheet, 1, 10, "D", None, "combined_rate", 100.0)  # clean
        cls._price(cls.boq, cls.sheet, 1, 11, "D", None, "combined_rate", 200.0)  # non_match desc
        cls._price(cls.boq, cls.sheet, 1, 12, "D", None, "combined_rate", 300.0)  # non_priceable
        cls._price(cls.boq, cls.sheet, 1, 13, "D", None, "combined_rate", 400.0)  # conflict
        cls._price(cls.boq, cls.sheet, 1, 14, "D", None, "combined_rate", 500.0)  # non_match absent
        cls._price(cls.boq, cls.sheet, 1, 15, "E", None, "supply_rate", 600.0)    # no_rate_column
        frappe.db.commit()
        # WBC-S10: this fixture used to categorise the DESTINATION v2 here, purely to stop the G2c
        # category gate refusing every carry in the class. That gate is gone, so the setup went with
        # it -- and these outcome/apply tests now run against a destination with no categories at
        # all, which is the more honest fixture for what they are about (rates, columns,
        # priceability). Category behaviour on this path lives in TestCopyForwardCategoryGate below.

    @classmethod
    def tearDownClass(cls):
        cleanup_committed_fixture(cls.boq)
        purge_boq(cls.boq)
        _cleanup_project(cls.test_project.name)
        super().tearDownClass()

    def setUp(self):
        frappe.db.delete(_PRICING, {"boq": self.boq, "committed_version": 2})
        self._price(self.boq, self.sheet, 2, 13, "D", None, "combined_rate", 999.0)
        frappe.db.delete(_LOCK_DT, {"boq": self.boq})
        frappe.db.commit()

    @staticmethod
    def _seed_sheet(boq, sheet, version, is_current, role_map, nodes):
        bs = frappe.new_doc("BoQ Sheet")
        bs.boq = boq
        bs.sheet_name = sheet  # VERBATIM (#152)
        bs.sheet_order = 1
        bs.treat_as = "data"
        bs.header_row = 1
        bs.header_row_count = 1
        bs.column_role_map = role_map
        bs.column_headers = {}
        bs.area_dimensions = json.dumps([])
        bs.commit_version = version
        bs.is_current = is_current
        bs.committed_at = frappe.utils.now()
        bs.insert(ignore_permissions=True)
        for i, n in enumerate(nodes):
            nd = frappe.new_doc("BOQ Nodes")
            nd.sheet = bs.name  # boq auto-fetched from sheet (mirrors the shared fixture)
            nd.node_type = n["node_type"]
            nd.row_class = "line_item" if n["node_type"] == "Line Item" else "preamble"
            if n["node_type"] != "Line Item":
                nd.level = 1  # the controller forbids `level` on Line Item nodes
            nd.description = n["description"]
            nd.source_row_number = n["srn"]
            nd.sort_order = i
            nd.qty = n.get("qty", 0.0)
            nd.commit_version = version
            nd.is_current = is_current
            nd.committed_at = frappe.utils.now()
            nd.insert(ignore_permissions=True)
        return bs.name

    @staticmethod
    def _price(boq, sheet, version, excel_row, col_letter, area, rate_kind, rate):
        d = frappe.new_doc(_PRICING)
        d.boq = boq
        d.sheet_name = sheet
        d.excel_row = excel_row
        d.col_letter = col_letter
        d.committed_version = version
        d.area = area
        d.rate_kind = rate_kind
        d.rate = rate
        d.is_filled = 1
        d.pricing_version = 1
        d.is_current = 1
        d.priced_at = frappe.utils.now()
        d.insert(ignore_permissions=True)

    def _plan_by_row(self):
        plan = get_copy_forward_plan(boq_name=self.boq, sheet_name=self.sheet, from_version=1)["plan"]
        return {r["excel_row"]: r for r in plan}

    def _current_cell(self, excel_row, col_letter):
        return frappe.db.get_value(
            _PRICING,
            {"boq": self.boq, "sheet_name": self.sheet, "committed_version": 2,
             "excel_row": excel_row, "col_letter": col_letter, "is_current": 1, "is_filled": 1},
            "rate",
        )

    def test_plan_classifies_every_outcome(self):
        by = self._plan_by_row()
        self.assertEqual(by[10]["outcome"], 2, "match + dest empty -> clean")
        self.assertEqual(by[10]["target_col_letter"], "D")
        self.assertEqual(by[13]["outcome"], 3, "match + dest filled -> conflict")
        self.assertEqual(by[13]["current_rate"], 999.0)
        self.assertEqual(by[11]["outcome"], 1)
        self.assertEqual(by[11]["skip_reason"], "non_match")
        self.assertEqual(by[14]["skip_reason"], "non_match")
        self.assertEqual(by[12]["skip_reason"], "non_priceable")
        self.assertEqual(by[15]["skip_reason"], "no_rate_column")
        for srn in (11, 12, 14, 15):
            self.assertIsNone(by[srn]["target_col_letter"])

    def test_plan_counts(self):
        res = get_copy_forward_plan(boq_name=self.boq, sheet_name=self.sheet, from_version=1)
        self.assertEqual(res["counts"], {
            "clean": 1, "conflict": 1, "non_match": 2, "no_rate_column": 1, "merged_row": 0,
            "non_priceable": 1,
        })
        self.assertEqual(res["current_version"], 2)
        self.assertTrue(res["current_formulas_complete"])

    def test_apply_clean_copy(self):
        res = apply_copy_forward(
            boq_name=self.boq, sheet_name=self.sheet, from_version=1,
            decisions=json.dumps([{"excel_row": 10, "area": None, "rate_kind": "combined_rate"}]),
        )
        self.assertEqual(res["copied"], 1)
        self.assertEqual(self._current_cell(10, "D"), 100.0)

    def test_apply_conflict_overwrite(self):
        apply_copy_forward(
            boq_name=self.boq, sheet_name=self.sheet, from_version=1,
            decisions=json.dumps([{"excel_row": 13, "area": None, "rate_kind": "combined_rate",
                                   "overwrite": True}]),
        )
        self.assertEqual(self._current_cell(13, "D"), 400.0)

    def test_apply_conflict_keep(self):
        res = apply_copy_forward(
            boq_name=self.boq, sheet_name=self.sheet, from_version=1,
            decisions=json.dumps([{"excel_row": 13, "area": None, "rate_kind": "combined_rate",
                                   "overwrite": False}]),
        )
        self.assertEqual(res["conflicts_kept"], 1)
        self.assertEqual(self._current_cell(13, "D"), 999.0)

    def test_apply_never_writes_hard_skips(self):
        res = apply_copy_forward(
            boq_name=self.boq, sheet_name=self.sheet, from_version=1,
            decisions=json.dumps([
                {"excel_row": 11, "area": None, "rate_kind": "combined_rate", "overwrite": True},
                {"excel_row": 12, "area": None, "rate_kind": "combined_rate", "overwrite": True},
                {"excel_row": 14, "area": None, "rate_kind": "combined_rate", "overwrite": True},
                {"excel_row": 15, "area": None, "rate_kind": "supply_rate", "overwrite": True},
            ]),
        )
        self.assertEqual(res["copied"], 0)
        self.assertEqual(res["skipped"]["non_match"], 2)
        self.assertEqual(res["skipped"]["non_priceable"], 1)
        self.assertEqual(res["skipped"]["no_rate_column"], 1)
        for srn, col in ((11, "D"), (12, "D"), (14, "D"), (15, "E")):
            self.assertIsNone(self._current_cell(srn, col))

    def test_apply_invalid_decision_ignored(self):
        res = apply_copy_forward(
            boq_name=self.boq, sheet_name=self.sheet, from_version=1,
            decisions=json.dumps([{"excel_row": 999, "area": None, "rate_kind": "combined_rate"}]),
        )
        self.assertEqual(res["skipped"]["invalid"], 1)
        self.assertEqual(res["copied"], 0)

    def test_apply_re_resolves_drifted_column(self):
        sheet = "CF Drift "
        self._seed_sheet(self.boq, sheet, 2, 1,
                         {"B": {"role": "description", "area": None},
                          "D": {"role": "unit", "area": None},
                          "E": {"role": "rate_combined", "area": None}},
                         [{"srn": 20, "node_type": "Line Item", "description": "Drift A", "qty": 5.0}])
        self._seed_sheet(self.boq, sheet, 1, 0,
                         {"B": {"role": "description", "area": None},
                          "C": {"role": "unit", "area": None},
                          "D": {"role": "rate_combined", "area": None}},
                         [{"srn": 20, "node_type": "Line Item", "description": "Drift A", "qty": 5.0}])
        self._price(self.boq, sheet, 1, 20, "D", None, "combined_rate", 777.0)
        frappe.db.commit()
        # WBC-S10: the drift DEST no longer needs categorising -- the carry is not category-gated.
        try:
            by = {r["excel_row"]: r for r in
                  get_copy_forward_plan(boq_name=self.boq, sheet_name=sheet, from_version=1)["plan"]}
            self.assertEqual(by[20]["target_col_letter"], "E", "re-resolved to current's rate col E")
            apply_copy_forward(
                boq_name=self.boq, sheet_name=sheet, from_version=1,
                decisions=json.dumps([{"excel_row": 20, "area": None, "rate_kind": "combined_rate"}]),
            )
            on_e = frappe.db.get_value(_PRICING, {"boq": self.boq, "sheet_name": sheet,
                "committed_version": 2, "excel_row": 20, "col_letter": "E", "is_current": 1}, "rate")
            on_d = frappe.db.get_value(_PRICING, {"boq": self.boq, "sheet_name": sheet,
                "committed_version": 2, "excel_row": 20, "col_letter": "D", "is_current": 1}, "rate")
            self.assertEqual(on_e, 777.0, "the rate landed on the CURRENT letter E (re-resolved)")
            self.assertIsNone(on_d, "the rate did NOT land on the source bare letter D")
        finally:
            frappe.db.delete(_PRICING, {"boq": self.boq, "sheet_name": sheet})
            sheet_names = frappe.get_all("BoQ Sheet", {"boq": self.boq, "sheet_name": sheet}, pluck="name")
            if sheet_names:
                purge_docs("BOQ Nodes", {"sheet": ["in", sheet_names]})
            purge_docs("BoQ Sheet", {"boq": self.boq, "sheet_name": sheet})
            frappe.db.commit()

    def test_apply_rolls_back_on_mid_batch_failure(self):
        from unittest import mock
        calls = {"n": 0}
        real = pricing._write_cell_price_record

        def flaky(*a, **k):
            calls["n"] += 1
            if calls["n"] == 2:
                raise RuntimeError("boom mid-batch")
            return real(*a, **k)

        with mock.patch.object(pricing, "_write_cell_price_record", side_effect=flaky):
            with self.assertRaises(RuntimeError):
                apply_copy_forward(
                    boq_name=self.boq, sheet_name=self.sheet, from_version=1,
                    decisions=json.dumps([
                        {"excel_row": 10, "area": None, "rate_kind": "combined_rate"},
                        {"excel_row": 13, "area": None, "rate_kind": "combined_rate", "overwrite": True},
                    ]),
                )
        self.assertIsNone(self._current_cell(10, "D"), "the first write rolled back")
        self.assertEqual(self._current_cell(13, "D"), 999.0, "the conflict cell is unchanged")

    def test_plan_missing_args_and_same_version_throw(self):
        with self.assertRaises(frappe.ValidationError):
            get_copy_forward_plan(boq_name=self.boq, sheet_name=self.sheet)
        with self.assertRaises(frappe.ValidationError):
            get_copy_forward_plan(boq_name=self.boq, sheet_name=self.sheet, from_version=2)


class TestCopyForwardN2Matching(FrappeTestCase):
    """WBC S2 / ADR-0014 Amendment F R5 -- the within-BoQ copy-forward adopts the SHARED N2
    description rule (committed_carry.version_addressed_excel_row_match) in place of its own raw
    string comparison. The owner signed off on five behaviour changes with his eyes open; each one
    gets a test here, because each one is a case where the button now does something different.

        source desc     dest desc    before        after
        'Item A '       'Item A'     no carry  ->  CARRIES   (trailing whitespace)
        'Item A'        'item a'     no carry  ->  CARRIES   (case)
        'Item  A'       'Item A'     no carry  ->  CARRIES   (internal whitespace run)
        ' '             ' '          carries   ->  NO CARRY  (blank N2 never enters the index)
        row dup'd       row          last wins ->  NO CARRY  (duplicate position dropped)

    The blank row is seeded as a WHITESPACE-ONLY description, not an empty one: the BOQ Nodes
    controller requires a description on Line Item / Preamble, so `''` is unreachable on a priceable
    row, while `' '` is truthy for the controller, priceable, production-plausible (a stray Excel
    space) and normalizes to blank under N2. It is the reachable form of the owner's fourth row.

    Fixture: sheet "CFN2 Fix ", scalar rate map, no amount columns (trivially formula-complete) so
    the MATCH is what bites. Source v1 is superseded (is_current=0), destination v2 is current --
    the shape the version-addressed matcher exists for. sheet_name VERBATIM (#152)."""

    _SHEET_DT = "BoQ Sheet"
    _MAP = {
        "B": {"role": "description", "area": None},
        "C": {"role": "unit", "area": None},
        "D": {"role": "rate_combined", "area": None},
    }
    SHEET = "CFN2 Fix "  # VERBATIM trailing space (#152)

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.test_project = _make_project()
        boq = frappe.new_doc("BOQs")
        boq.project = cls.test_project.name
        boq.boq_name = "Copy-Forward N2 Matching BoQ"
        boq.insert(set_name=fixture_boq_name("PRICING"), ignore_permissions=True)
        frappe.db.commit()
        cls.boq = boq.name

        # DEST (current v2) -- the canonical spellings.
        TestCopyForward._seed_sheet(cls.boq, cls.SHEET, 2, 1, cls._MAP, [
            {"srn": 20, "node_type": "Line Item", "description": "Trail A", "qty": 5.0},
            {"srn": 21, "node_type": "Line Item", "description": "case b", "qty": 5.0},
            {"srn": 22, "node_type": "Line Item", "description": "Inner C", "qty": 5.0},
            {"srn": 23, "node_type": "Line Item", "description": " ", "qty": 5.0},
            {"srn": 24, "node_type": "Line Item", "description": "Dup D", "qty": 5.0},
        ])
        # SOURCE (superseded v1) -- the same rows, spelled with the noise N2 absorbs, plus a
        # DUPLICATED Excel position at row 24.
        TestCopyForward._seed_sheet(cls.boq, cls.SHEET, 1, 0, cls._MAP, [
            {"srn": 20, "node_type": "Line Item", "description": "Trail A ", "qty": 5.0},
            {"srn": 21, "node_type": "Line Item", "description": "Case B", "qty": 5.0},
            {"srn": 22, "node_type": "Line Item", "description": "Inner  C", "qty": 5.0},
            {"srn": 23, "node_type": "Line Item", "description": " ", "qty": 5.0},
            {"srn": 24, "node_type": "Line Item", "description": "Dup D", "qty": 5.0},
            {"srn": 24, "node_type": "Line Item", "description": "Dup D", "qty": 5.0},
        ])
        for srn, rate in ((20, 120.0), (21, 121.0), (22, 122.0), (23, 123.0), (24, 124.0)):
            TestCopyForward._price(cls.boq, cls.SHEET, 1, srn, "D", None, "combined_rate", rate)
        frappe.db.commit()
        _categorise_fixture_eligible_rows(cls.boq, cls.SHEET, 2)

    @classmethod
    def tearDownClass(cls):
        frappe.db.delete("BoQ Row Category", {"boq": cls.boq})
        cleanup_committed_fixture(cls.boq)
        purge_boq(cls.boq)
        _cleanup_project(cls.test_project.name)
        super().tearDownClass()

    def setUp(self):
        frappe.db.delete(_PRICING, {"boq": self.boq, "committed_version": 2})
        frappe.db.delete(_LOCK_DT, {"boq": self.boq})
        frappe.db.commit()

    def _plan_by_row(self):
        return {r["excel_row"]: r for r in get_copy_forward_plan(
            boq_name=self.boq, sheet_name=self.SHEET, from_version=1)["plan"]}

    def _copy(self, excel_row):
        return apply_copy_forward(
            boq_name=self.boq, sheet_name=self.SHEET, from_version=1,
            decisions=json.dumps([
                {"excel_row": excel_row, "area": None, "rate_kind": "combined_rate"}]),
        )

    def _dest_rate(self, excel_row):
        return frappe.db.get_value(_PRICING, {
            "boq": self.boq, "sheet_name": self.SHEET, "committed_version": 2,
            "excel_row": excel_row, "col_letter": "D", "is_current": 1, "is_filled": 1}, "rate")

    # R5 row 1 -- trailing whitespace ------------------------------------------------------------
    def test_trailing_whitespace_now_carries(self):
        self.assertEqual(self._plan_by_row()[20]["outcome"], 2, "'Trail A ' pairs with 'Trail A'")
        self.assertEqual(self._copy(20)["copied"], 1)
        self.assertEqual(self._dest_rate(20), 120.0)

    # R5 row 2 -- case ---------------------------------------------------------------------------
    def test_case_difference_now_carries(self):
        self.assertEqual(self._plan_by_row()[21]["outcome"], 2, "'Case B' pairs with 'case b'")
        self.assertEqual(self._copy(21)["copied"], 1)
        self.assertEqual(self._dest_rate(21), 121.0)

    # R5 row 3 -- internal whitespace run --------------------------------------------------------
    def test_internal_whitespace_run_now_carries(self):
        self.assertEqual(self._plan_by_row()[22]["outcome"], 2, "'Inner  C' pairs with 'Inner C'")
        self.assertEqual(self._copy(22)["copied"], 1)
        self.assertEqual(self._dest_rate(22), 122.0)

    # R5 row 4 -- a blank description no longer pairs --------------------------------------------
    def test_blank_description_no_longer_carries(self):
        """Both sides read ' ', which compared raw-equal and carried. Under N2 a blank description
        never enters the index at all, on either side, so there is no pair to carry."""
        row = self._plan_by_row()[23]
        self.assertEqual(row["outcome"], 1)
        self.assertEqual(row["skip_reason"], "non_match")
        self.assertEqual(self._copy(23)["copied"], 0)
        self.assertIsNone(self._dest_rate(23), "a blank-description row carries nothing")

    # R5 row 5 -- a duplicated Excel position is dropped, not silently won -----------------------
    def test_duplicated_source_position_is_dropped_not_last_wins(self):
        """Two source nodes share Excel row 24. The raw comparison matched on description and let
        whichever node the query returned last decide. The shared matcher drops a position seen twice
        on either side outright -- conservative, and it can never mis-pair."""
        row = self._plan_by_row()[24]
        self.assertEqual(row["outcome"], 1)
        self.assertEqual(row["skip_reason"], "non_match")
        self.assertEqual(self._copy(24)["copied"], 0)
        self.assertIsNone(self._dest_rate(24), "an ambiguous position carries nothing")

    def test_counts_reflect_the_n2_rule(self):
        res = get_copy_forward_plan(boq_name=self.boq, sheet_name=self.SHEET, from_version=1)
        self.assertEqual(res["counts"], {
            "clean": 3, "conflict": 0, "non_match": 2, "no_rate_column": 0, "merged_row": 0,
            "non_priceable": 0,
        })

    def test_the_written_description_is_the_destinations_not_the_sources(self):
        """A consequence of R5 that did not exist before it: the two descriptions can now legitimately
        DIFFER on a matched pair. The pricing record is the DESTINATION row's cell, so it must carry
        the destination's spelling -- stamping the source's stale text would put 'Trail A ' on a row
        the sheet calls 'Trail A'. The cross-BoQ carry already writes `dest_description` for exactly
        this reason; under the old byte-equality rule the two were identical and the choice was moot."""
        self._copy(20)
        self.assertEqual(
            frappe.db.get_value(_PRICING, {
                "boq": self.boq, "sheet_name": self.SHEET, "committed_version": 2,
                "excel_row": 20, "col_letter": "D", "is_current": 1}, "description"),
            "Trail A",
        )


class TestCopyForwardCategoryGate(FrappeTestCase):
    """WBC-S10 (owner ruling) -- apply_copy_forward (FLAVOUR 1, WITHIN-BoQ version carry) is NOT gated
    on the destination sheet's categories. Slice G2c had gated it, and Amendment F R2 had reordered
    that gate to run after the layer carry; S10 removes it outright.

    The owner's reasoning: the gate stops a HAND-TYPED rate landing on an uncategorised row. A copy
    moves known values from a known-good source, which is a different risk. The identical reasoning
    already governs the cross-BoQ carry (Amendment E), so this is that logic extended to the
    same-sheet copy, not a reversal of it. Rate EDITING stays locked until the categories are
    complete -- that protection is _guard_categories_complete on the SAVE path, untouched, and it has
    its own suites (TestCategoryGate, TestEligibleGateWidened).

    The class is kept under its original name because its FIXTURE is the useful thing: a destination
    that is blank on the category axis is precisely where the removed gate used to bite, so these are
    the tests that prove it no longer does.

    Fixture: sheet "CFG Fix " with an OLD priced v1 (source) + a CURRENT v2 (dest), scalar rate map
    (no amount cols -> trivially formula-complete). A second sheet "CFG Amt " carries an amount column
    with NO formula, for the precedence check -- the formula gate is UNAFFECTED by S10 and still
    refuses. sheet_name VERBATIM (#152)."""

    _SHEET_DT = "BoQ Sheet"
    _ROW_CATEGORY = "BoQ Row Category"
    _MAP = {
        "B": {"role": "description", "area": None},
        "C": {"role": "unit", "area": None},
        "D": {"role": "rate_combined", "area": None},
    }
    _AMT_MAP = {
        "B": {"role": "description", "area": None},
        "C": {"role": "unit", "area": None},
        "D": {"role": "rate_combined", "area": None},
        "F": {"role": "amount_total", "area": None},
    }
    SHEET = "CFG Fix "  # VERBATIM trailing space (#152)
    AMT = "CFG Amt "

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.test_project = _make_project()
        boq = frappe.new_doc("BOQs")
        boq.project = cls.test_project.name
        boq.boq_name = "Copy-Forward Category-Gate BoQ"
        boq.insert(set_name=fixture_boq_name("PRICING"), ignore_permissions=True)
        frappe.db.commit()
        cls.boq = boq.name

        # The gated sheet: CURRENT v2 (dest, blank categories) + OLD v1 (source, priced). Row 32 is a
        # qty-less Preamble on the DEST only (not priced/copied) -- it exercises the G2e widening: an
        # uncategorised qty-less Preamble on the destination gates the carry (test_h).
        TestCopyForward._seed_sheet(cls.boq, cls.SHEET, 2, 1, cls._MAP, [
            {"srn": 30, "node_type": "Line Item", "description": "Item A", "qty": 5.0},
            {"srn": 31, "node_type": "Line Item", "description": "Item B", "qty": 5.0},
            {"srn": 32, "node_type": "Preamble", "description": "Header", "qty": 0.0},
        ])
        cls.dest_sheet_v2 = frappe.db.get_value(
            cls._SHEET_DT, {"boq": cls.boq, "sheet_name": cls.SHEET, "commit_version": 2}, "name")
        TestCopyForward._seed_sheet(cls.boq, cls.SHEET, 1, 0, cls._MAP, [
            {"srn": 30, "node_type": "Line Item", "description": "Item A", "qty": 5.0},
            {"srn": 31, "node_type": "Line Item", "description": "Item B", "qty": 5.0},
        ])
        TestCopyForward._price(cls.boq, cls.SHEET, 1, 30, "D", None, "combined_rate", 100.0)
        TestCopyForward._price(cls.boq, cls.SHEET, 1, 31, "D", None, "combined_rate", 200.0)

        # The precedence sheet: an amount column with NO formula (the formula gate must win).
        TestCopyForward._seed_sheet(cls.boq, cls.AMT, 2, 1, cls._AMT_MAP, [
            {"srn": 40, "node_type": "Line Item", "description": "Amt A", "qty": 5.0},
        ])
        TestCopyForward._seed_sheet(cls.boq, cls.AMT, 1, 0, cls._AMT_MAP, [
            {"srn": 40, "node_type": "Line Item", "description": "Amt A", "qty": 5.0},
        ])
        TestCopyForward._price(cls.boq, cls.AMT, 1, 40, "D", None, "combined_rate", 300.0)
        frappe.db.commit()

    @classmethod
    def tearDownClass(cls):
        frappe.db.delete(cls._ROW_CATEGORY, {"boq": cls.boq})
        cleanup_committed_fixture(cls.boq)
        purge_boq(cls.boq)
        _cleanup_project(cls.test_project.name)
        super().tearDownClass()

    def setUp(self):
        # Reset to the seeded state: no dest pricing, no categories, override OFF, no lock.
        frappe.db.delete(_PRICING, {"boq": self.boq, "committed_version": 2})
        frappe.db.delete(self._ROW_CATEGORY, {"boq": self.boq})
        frappe.db.set_value(self._SHEET_DT, self.dest_sheet_v2, "category_gate_override", 0,
                            update_modified=False)
        frappe.db.delete(_LOCK_DT, {"boq": self.boq})
        frappe.db.commit()

    def _apply_30(self):
        return apply_copy_forward(
            boq_name=self.boq, sheet_name=self.SHEET, from_version=1,
            decisions=json.dumps([{"excel_row": 30, "area": None, "rate_kind": "combined_rate"}]),
        )

    def _dest_rate(self, excel_row):
        return frappe.db.get_value(_PRICING, {
            "boq": self.boq, "sheet_name": self.SHEET, "committed_version": 2,
            "excel_row": excel_row, "col_letter": "D", "is_current": 1, "is_filled": 1}, "rate")

    def _categorise_dest(self):
        _categorise_fixture_eligible_rows(self.boq, self.SHEET, 2)

    # (a) INVERTED at S10 -- the blank destination is exactly the case that now COPIES.
    def test_a_copies_into_a_blank_destination(self):
        """Was test_a_refused_when_destination_blank, which asserted the G3a refusal text. The
        refusal is gone, so the test asserts its opposite over the same fixture: the destination has
        NOT ONE category (row 32, the qty-less Preamble, is blank too), and the rate lands anyway."""
        self.assertEqual(frappe.db.count(self._ROW_CATEGORY, {
            "boq": self.boq, "sheet_name": self.SHEET, "committed_version": 2}), 0,
            "the destination starts with no categories at all")
        res = self._apply_30()
        self.assertEqual(res["copied"], 1)
        self.assertEqual(self._dest_rate(30), 100.0)
        self.assertEqual(frappe.db.count(self._ROW_CATEGORY, {
            "boq": self.boq, "sheet_name": self.SHEET, "committed_version": 2}), 0,
            "and nothing categorised it on the way past -- the rate is ON an uncategorised row")

    # (c) POSITIVE -- succeeds once the destination is fully categorised.
    def test_c_succeeds_once_categorised(self):
        self._categorise_dest()
        res = self._apply_30()
        self.assertEqual(res["copied"], 1)
        self.assertEqual(self._dest_rate(30), 100.0)

    # (d) DELETED at S10. It protected "the admin category override is the escape from the
    # copy-forward category gate" -- void, because there is no longer a gate on this path to escape.
    # The override's surviving job is the SAVE path, covered by TestCategoryGate test_d/test_e.

    # (e) SOURCE IRRELEVANT -- neither side's categories bear on the copy. Kept because it is the one
    # test that pins the SOURCE axis; since S10 it is true for a stronger reason than when written.
    def test_e_uncategorised_source_does_not_block(self):
        self._categorise_dest()  # categorise ONLY the destination (current v2)
        self.assertEqual(frappe.db.count(self._ROW_CATEGORY, {
            "boq": self.boq, "committed_version": 1, "is_current": 1}), 0,
            "the source version carries no categories")
        self.assertEqual(self._apply_30()["copied"], 1)

    # (f) REPLAY -- run, re-run, no double-apply. The opening "refused while blank" step went at S10.
    def test_f_replay_and_no_double_apply(self):
        self._categorise_dest()
        self._apply_30()
        self.assertEqual(self._dest_rate(30), 100.0)
        self._apply_30()  # re-run must not double-apply the value
        self.assertEqual(self._dest_rate(30), 100.0)
        self.assertEqual(frappe.db.count(_PRICING, {
            "boq": self.boq, "sheet_name": self.SHEET, "committed_version": 2,
            "excel_row": 30, "col_letter": "D", "is_current": 1}), 1,
            "exactly one current row after replay (freeze-and-supersede)")

    # (g) PRECEDENCE -- the formula gate still wins when both formulas AND categories are missing.
    def test_g_formula_gate_wins_precedence(self):
        with self.assertRaises(frappe.ValidationError) as cm:
            apply_copy_forward(
                boq_name=self.boq, sheet_name=self.AMT, from_version=1,
                decisions=json.dumps([
                    {"excel_row": 40, "area": None, "rate_kind": "combined_rate"}]),
            )
        msg = str(cm.exception).lower()
        self.assertIn("formula", msg, "the formula gate message must surface, not the category one")
        self.assertNotIn("nothing was copied", msg)

    # (h) DELETED at S10. It protected the G2e widening AS A CARRY REFUSAL -- a blank qty-less
    # Preamble on the destination refusing the copy. Void: no category state refuses the copy now.
    # The widening itself still governs the SAVE path and is covered by TestCategoryGate test_g and
    # the whole of TestEligibleGateWidened.

    # (j) INVERTED at S10 -- the copy runs, and a pre-existing destination rate is still KEPT --------
    def test_j_preexisting_dest_rate_is_kept_as_a_conflict_not_overwritten(self):
        """Was test_j_preexisting_dest_rate_survives_refused_carry, which proved a pre-existing rate
        survived the CATEGORY refusal. That refusal is gone -- so the same fixture now proves the
        thing actually worth protecting: ungating did NOT turn a conflict into an overwrite.

        Row 30 already holds 777.0, so the plan classifies it outcome 3 (conflict) and _apply_30
        arms no overwrite. The copy therefore RUNS (uncategorised destination and all) and still
        leaves the existing rate byte-identical, with no superseded history row minted."""
        TestCopyForward._price(self.boq, self.SHEET, 2, 30, "D", None, "combined_rate", 777.0)
        frappe.db.commit()
        rows_before = frappe.db.count(_PRICING, {
            "boq": self.boq, "sheet_name": self.SHEET, "committed_version": 2,
            "excel_row": 30, "col_letter": "D"})
        self.assertEqual(self._dest_rate(30), 777.0)
        res = self._apply_30()  # categories still blank -- and no longer a refusal
        self.assertEqual(res["conflicts_kept"], 1, "the copy ran and KEPT the existing rate")
        self.assertEqual(res["copied"], 0)
        # Byte-identical: same value, still the one current row, no superseded history row created.
        self.assertEqual(self._dest_rate(30), 777.0, "the pre-existing rate survived byte-identically")
        rows_after = frappe.db.count(_PRICING, {
            "boq": self.boq, "sheet_name": self.SHEET, "committed_version": 2,
            "excel_row": 30, "col_letter": "D"})
        self.assertEqual(rows_after, rows_before, "the kept conflict minted no superseded history row")
        self.assertEqual(rows_after, 1, "still exactly one pricing row for the cell")

    # (k) KEPT at S10 -- the only direct test of the surviving _categories_gate_ok helper -----------
    def test_k_gate_sees_uncommitted_category_writes_in_the_same_transaction(self):
        """KEPT DELIBERATELY. This test calls `_categories_gate_ok` DIRECTLY, never through
        apply_copy_forward, so S10 does not touch what it exercises. It was written to prove the
        Amendment F R2 precondition (a gate reordered inside the transaction must see that
        transaction's own writes); R2's gate is gone, but the HELPER survives as
        `rate_master._guard_suggest_gate`'s condition, and this is its only direct coverage.

        What it now pins is the helper's read semantics: `_categories_gate_ok` is a LIVE read, not a
        committed-only one. Cheap, and the guard against a future caller re-siting it mid-transaction
        on the assumption that it reads stale state.

        `persist.carry_row_categories` is the probe on purpose -- it is the REAL carry path and does
        NOT commit. `persist.write_row_categories` commits internally and would prove nothing about
        transaction visibility."""
        self.assertFalse(pricing._categories_gate_ok(self.boq, self.SHEET, 2))
        try:
            persist.carry_row_categories(
                self.boq, self.SHEET, 2,
                [{"excel_row": er, "discipline": "Electrical",
                  "final_category_id": "db_switchgear", "routing": "Auto-accepted"}
                 for er in (30, 31, 32)],
                source_boq=self.boq, source_version=1,
            )
            self.assertTrue(
                pricing._categories_gate_ok(self.boq, self.SHEET, 2),
                "the gate MUST see uncommitted category writes made in its own transaction",
            )
        finally:
            frappe.db.rollback()


class TestCopyForwardLayers(FrappeTestCase):
    """WBC S2 / ADR-0014 Amendment F R1 -- the WITHIN-BoQ version carry moves rates PLUS an opt-in,
    provenance-stamped subset of committed_carry.LAYER_KEYS.

    ⚠️ WBC-S10 removed the category gate from this path entirely. The sequence is now:

        lock -> formulas -> acquire -> CARRY LAYERS -> rates -> commit

    (G2c gated pre-flight; Amendment F R2 moved the gate after the layer carry; S10 deleted it, on
    the owner's rule that the gate stops a HAND-TYPED rate landing on an uncategorised row while a
    copy moves known values from a known-good source -- the same reasoning Amendment E already
    applied to the cross-BoQ carry.) Rate EDITING stays gated on the SAVE path, untouched.

    Layers still run BEFORE the rates, which is now simply an ordering fact rather than a gate
    workaround.

    Fixture: sheet "CFL Fix ", scalar rate map, no amount columns (trivially formula-complete, so the
    only surviving content gate cannot fire). Source v1 is superseded and carries every layer;
    destination v2 is current and starts completely blank -- no categories at all, which is precisely
    the state that used to be unrecoverable. sheet_name VERBATIM (#152)."""

    _SHEET_DT = "BoQ Sheet"
    _ROW_CATEGORY = "BoQ Row Category"
    _MAP = {
        "B": {"role": "description", "area": None},
        "C": {"role": "unit", "area": None},
        "D": {"role": "rate_combined", "area": None},
    }
    SHEET = "CFL Fix "  # VERBATIM trailing space (#152)

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.test_project = _make_project()
        boq = frappe.new_doc("BOQs")
        boq.project = cls.test_project.name
        boq.boq_name = "Copy-Forward Layers BoQ"
        boq.insert(set_name=fixture_boq_name("PRICING"), ignore_permissions=True)
        frappe.db.commit()
        cls.boq = boq.name

        TestCopyForward._seed_sheet(cls.boq, cls.SHEET, 2, 1, cls._MAP, [
            {"srn": 50, "node_type": "Line Item", "description": "Item A", "qty": 5.0},
            {"srn": 51, "node_type": "Line Item", "description": "Item B", "qty": 5.0},
        ])
        cls.dest_sheet_v2 = frappe.db.get_value(
            cls._SHEET_DT, {"boq": cls.boq, "sheet_name": cls.SHEET, "commit_version": 2}, "name")
        TestCopyForward._seed_sheet(cls.boq, cls.SHEET, 1, 0, cls._MAP, [
            {"srn": 50, "node_type": "Line Item", "description": "Item A", "qty": 5.0},
            {"srn": 51, "node_type": "Line Item", "description": "Item B", "qty": 5.0},
        ])
        TestCopyForward._price(cls.boq, cls.SHEET, 1, 50, "D", None, "combined_rate", 150.0)
        TestCopyForward._price(cls.boq, cls.SHEET, 1, 51, "D", None, "combined_rate", 151.0)
        frappe.db.commit()

    @classmethod
    def tearDownClass(cls):
        for dt in (cls._ROW_CATEGORY, _REMARK_DT, _COLOR_DT, _DISMISSAL_DT, _BCS_DT):
            purge_docs(dt, {"boq": cls.boq})
        cleanup_committed_fixture(cls.boq)
        purge_boq(cls.boq)
        _cleanup_project(cls.test_project.name)
        super().tearDownClass()

    def setUp(self):
        """Reset to: destination v2 completely blank (no rates, NO categories, no annotations,
        no costs, override OFF, unlocked, not classification-frozen), source v1 carrying every
        layer. BCS cost rows are seeded PER TEST (`_seed_source_bcs_costs`) rather than here --
        most of this class predates the fifth layer and must keep running without it."""
        frappe.db.delete(_PRICING, {"boq": self.boq, "committed_version": 2})
        for dt in (self._ROW_CATEGORY, _REMARK_DT, _COLOR_DT, _DISMISSAL_DT, _BCS_DT):
            purge_docs(dt, {"boq": self.boq})
        frappe.db.delete(_LOCK_DT, {"boq": self.boq})
        frappe.db.set_value(self._SHEET_DT, self.dest_sheet_v2, {
            "category_gate_override": 0, "classification_frozen": 0}, update_modified=False)
        self._seed_source_layers()
        frappe.db.commit()

    # ── source-side layer seeding ────────────────────────────────────────────────────
    def _seed_source_layers(self, category_rows=(50, 51)):
        persist.write_row_categories(self.boq, self.SHEET, 1, "Electrical", [
            {"excel_row": er, "rule_category_id": "", "ai_category_id": "",
             "final_category_id": "db_switchgear", "routing": "Auto-accepted"}
            for er in category_rows
        ])
        self._mk(_REMARK_DT, excel_row=50, remark="carried note", remark_version=1,
                 remarked_at=frappe.utils.now())
        self._mk(_COLOR_DT, excel_row=50, col_letter="D", color="orange", color_version=1,
                 colored_at=frappe.utils.now())
        self._mk(_DISMISSAL_DT, excel_row=50, flag_kind="remark", dismissal_version=1,
                 dismissed_at=frappe.utils.now(), is_finalized=0)

    def _mk(self, doctype, **fields):
        d = frappe.new_doc(doctype)
        d.boq = self.boq
        d.sheet_name = self.SHEET  # VERBATIM (#152)
        d.committed_version = 1
        d.is_current = 1
        for k, v in fields.items():
            setattr(d, k, v)
        d.insert(ignore_permissions=True)
        return d.name

    # ── call helpers ─────────────────────────────────────────────────────────────────
    @staticmethod
    def _choices(*keys, overwrite=False):
        return {k: {"carry": True, "overwrite": overwrite} for k in keys}

    def _apply(self, layers=None, rows=(50,)):
        kwargs = {
            "boq_name": self.boq, "sheet_name": self.SHEET, "from_version": 1,
            "decisions": json.dumps([
                {"excel_row": r, "area": None, "rate_kind": "combined_rate"} for r in rows]),
        }
        if layers is not None:
            kwargs["layers"] = json.dumps(layers)
        return apply_copy_forward(**kwargs)

    def _dest_rate(self, excel_row):
        return frappe.db.get_value(_PRICING, {
            "boq": self.boq, "sheet_name": self.SHEET, "committed_version": 2,
            "excel_row": excel_row, "col_letter": "D", "is_current": 1, "is_filled": 1}, "rate")

    def _dest_count(self, doctype):
        return frappe.db.count(doctype, {
            "boq": self.boq, "sheet_name": self.SHEET, "committed_version": 2, "is_current": 1})

    # ── WBC-S10: the copy path is UNGATED on categories ──────────────────────────────
    def test_rates_only_carry_lands_on_a_destination_with_no_categories(self):
        """WBC-S10, the headline. The destination has NO categories at all and NO layers are
        requested, so nothing in this call could populate them -- precisely the state the removed
        gate refused outright.

        The last assertion is the one that matters and no other test makes it: the destination is
        STILL uncategorised after the copy, so the rate demonstrably landed ON an uncategorised row.
        That is safe because a copy is not the risky step -- it moves known values from a known-good
        source -- and rate EDITING remains locked by _guard_categories_complete until the categories
        are complete."""
        res = self._apply()  # layers omitted -> rates only
        self.assertEqual(res["copied"], 1)
        self.assertEqual(res["layers"], {}, "no layer ran, so nothing could have categorised anything")
        self.assertEqual(self._dest_rate(50), 150.0, "the rate landed")
        self.assertEqual(self._dest_count(self._ROW_CATEGORY), 0,
                         "the rate landed on a row that still has no category")

    # ── R2: the layer carry runs before the rates ────────────────────────────────────
    def test_r2_carried_categories_and_rates_land_in_one_action(self):
        """Categories and rates arrive together in ONE action, both stamped to the destination. Under
        G2c this call was refused outright and under R2 it passed only because the carried categories
        opened the gate; since S10 there is no gate either way, and what is left to protect is that
        BOTH axes still land on the same call."""
        res = self._apply(self._choices("categories"), rows=(50, 51))
        self.assertEqual(res["copied"], 2)
        self.assertEqual(self._dest_rate(50), 150.0)
        self.assertEqual(self._dest_rate(51), 151.0)
        self.assertEqual(res["layers"]["categories"]["carried"], 2)

    def test_without_the_category_layer_the_rates_still_land(self):
        """Was test_r2_without_the_category_layer_the_gate_still_refuses. Untick categories and the
        destination stays blank -- which used to refuse the whole call. Since S10 the rates land and
        the destination is legitimately left priced-but-uncategorised, with rate EDITING still locked
        by the save-path guard until someone categorises it."""
        res = self._apply(self._choices("remarks"))
        self.assertEqual(res["copied"], 1)
        self.assertEqual(self._dest_rate(50), 150.0)
        self.assertEqual(self._dest_count(self._ROW_CATEGORY), 0,
                         "no category layer ran, so the destination is still uncategorised")
        self.assertEqual(res["layers"]["remarks"]["carried"], 1, "the ticked layer still carried")

    def test_incomplete_source_categories_carry_what_exists_and_still_price_both_rows(self):
        """Was test_r2_incomplete_source_categories_refuse_and_roll_back_every_layer. R2 required
        that an incomplete SOURCE still refuse; S10 drops that, and the honest outcome is the one the
        owner described: what exists carries, what does not is left blank, and the rates land anyway.

        Source row 51 has no category. Destination row 51 therefore ends up PRICED but UNCATEGORISED
        -- which is exactly the state the removed gate existed to prevent, and exactly the state the
        owner ruled is fine because editing, not copying, is the risky step."""
        frappe.db.delete(self._ROW_CATEGORY, {"boq": self.boq, "excel_row": 51})
        frappe.db.commit()
        res = self._apply(self._choices("categories", "remarks", "colors", "remark_dismissals"),
                          rows=(50, 51))
        self.assertEqual(res["copied"], 2, "both rates landed despite the incomplete source")
        self.assertEqual(self._dest_rate(50), 150.0)
        self.assertEqual(self._dest_rate(51), 151.0)
        self.assertEqual(res["layers"]["categories"]["carried"], 1,
                         "only the ONE source category that exists carried")
        self.assertEqual(self._dest_count(self._ROW_CATEGORY), 1)
        self.assertIsNone(frappe.db.get_value(self._ROW_CATEGORY, {
            "boq": self.boq, "sheet_name": self.SHEET, "committed_version": 2,
            "excel_row": 51, "is_current": 1}, "name"),
            "row 51 is priced but still uncategorised -- the state S10 deliberately permits")
        self.assertEqual(self._dest_count(_REMARK_DT), 1, "the other layers carried as normal")
        self.assertEqual(self._dest_count(_COLOR_DT), 1)
        self.assertEqual(self._dest_count(_DISMISSAL_DT), 1)

    # DELETED at S10: test_r2_a_refused_carry_leaves_a_preexisting_destination_rate_byte_identical.
    # It protected "a CATEGORY-refused carry leaves a pre-existing destination rate byte-identical
    # under R2's post-carry ordering" -- void, because no category state refuses the carry now. That
    # a refusal on a SURVIVING axis writes nothing is pinned by
    # test_a_lock_held_by_another_user_refuses_before_any_layer_is_written and
    # test_r2_the_formula_gate_keeps_precedence_over_everything; that a NON-refused carry still keeps
    # a pre-existing rate rather than overwriting it is pinned by
    # TestCopyForwardCategoryGate.test_j_preexisting_dest_rate_is_kept_as_a_conflict_not_overwritten.

    def test_r2_the_formula_gate_keeps_precedence_over_everything(self):
        """The mandatory amount-formula gate is ABSOLUTE and still runs FIRST -- before the lock, the
        layers and the category gate. Nothing may be carried on a formula-incomplete sheet."""
        amt = "CFL Amt "
        amt_map = dict(self._MAP, F={"role": "amount_total", "area": None})
        TestCopyForward._seed_sheet(self.boq, amt, 2, 1, amt_map, [
            {"srn": 60, "node_type": "Line Item", "description": "Amt A", "qty": 5.0}])
        TestCopyForward._seed_sheet(self.boq, amt, 1, 0, amt_map, [
            {"srn": 60, "node_type": "Line Item", "description": "Amt A", "qty": 5.0}])
        TestCopyForward._price(self.boq, amt, 1, 60, "D", None, "combined_rate", 300.0)
        persist.write_row_categories(self.boq, amt, 1, "Electrical", [
            {"excel_row": 60, "rule_category_id": "", "ai_category_id": "",
             "final_category_id": "db_switchgear", "routing": "Auto-accepted"}])
        frappe.db.commit()
        with self.assertRaises(frappe.ValidationError) as cm:
            apply_copy_forward(
                boq_name=self.boq, sheet_name=amt, from_version=1,
                decisions=json.dumps([
                    {"excel_row": 60, "area": None, "rate_kind": "combined_rate"}]),
                layers=json.dumps(self._choices("categories")),
            )
        self.assertIn("formula", str(cm.exception).lower())
        self.assertEqual(frappe.db.count(self._ROW_CATEGORY, {
            "boq": self.boq, "sheet_name": amt, "committed_version": 2}), 0,
            "the formula gate fires BEFORE the layer carry -- nothing was written")

    def test_a_lock_held_by_another_user_refuses_before_any_layer_is_written(self):
        """R2 acquires the single-editor lock BEFORE the layer writes, so a lock held by someone else
        must stop the carry with nothing written -- not even a carried annotation. This also records a
        deliberate consequence of the reorder: when a sheet is BOTH contended and uncategorised, the
        lock message now wins where the category message used to. The failure mode is unchanged (the
        carry is refused and writes nothing); only which of two simultaneous faults is named moved,
        and it moved because R2 fixes the acquire before the gate."""
        other = frappe.db.get_value(
            "User", {"name": ["not in", [frappe.session.user, "Guest"]], "enabled": 1}, "name")
        self.assertTrue(other, "need a second real User to play the competing lock holder")
        acquire_or_refresh(self.boq, self.SHEET, 2, other, frappe.utils.now_datetime())
        frappe.db.commit()
        with self.assertRaises(frappe.ValidationError) as cm:
            self._apply(self._choices("categories", "remarks", "colors", "remark_dismissals"))
        self.assertIn(_LOCK_HELD_MARKER, str(cm.exception), "reject carries the lock marker")
        self.assertIsNone(self._dest_rate(50))
        for dt in (self._ROW_CATEGORY, _REMARK_DT, _COLOR_DT, _DISMISSAL_DT):
            self.assertEqual(self._dest_count(dt), 0, f"nothing written past the lock: {dt}")

    # ── R1: the four layers, opt-in ──────────────────────────────────────────────────
    def test_omitted_layers_is_rates_only(self):
        """The backend default is "no layers at all" -- a client that never learned about layers keeps
        getting exactly the old behaviour. (Pre-S10 this test had to categorise the destination first,
        because with no category layer requested there was nothing to open the gate. The gate is gone,
        so the setup went with it.)"""
        res = self._apply()
        self.assertEqual(res["copied"], 1)
        self.assertEqual(res["layers"], {})
        self.assertEqual(self._dest_count(_REMARK_DT), 0)
        self.assertEqual(self._dest_count(_COLOR_DT), 0)
        self.assertEqual(self._dest_count(_DISMISSAL_DT), 0)

    def test_each_layer_carries_when_ticked(self):
        res = self._apply(self._choices("categories", "remarks", "colors", "remark_dismissals"))
        self.assertEqual(res["layers"]["categories"]["carried"], 2)
        self.assertEqual(res["layers"]["remarks"]["carried"], 1)
        self.assertEqual(res["layers"]["colors"]["carried"], 1)
        self.assertEqual(res["layers"]["remark_dismissals"]["carried"], 1)
        self.assertEqual(self._dest_count(self._ROW_CATEGORY), 2)
        self.assertEqual(self._dest_count(_REMARK_DT), 1)
        self.assertEqual(self._dest_count(_COLOR_DT), 1)
        self.assertEqual(self._dest_count(_DISMISSAL_DT), 1)

    def test_an_unticked_layer_does_not_run_at_all(self):
        """An absent or carry-False layer is skipped ENTIRELY and omitted from the result, so the
        summary reports what actually ran rather than rows of zeros the caller must interpret."""
        res = self._apply({"categories": {"carry": True},
                           "remarks": {"carry": False},
                           "colors": {"carry": False}})
        self.assertEqual(set(res["layers"]), {"categories"})
        self.assertEqual(self._dest_count(_REMARK_DT), 0)
        self.assertEqual(self._dest_count(_COLOR_DT), 0)
        self.assertEqual(self._dest_count(_DISMISSAL_DT), 0)

    def test_every_carried_record_is_provenance_stamped(self):
        """Amendment E's attribution half, inherited by this seam. Within one BoQ carried_from_boq is
        that same BoQ, and carried_from_version is what makes the record honest -- it is the only
        field that says WHICH version this came from."""
        self._apply(self._choices("categories", "remarks", "colors", "remark_dismissals"))
        for dt in (self._ROW_CATEGORY, _REMARK_DT, _COLOR_DT, _DISMISSAL_DT):
            rows = frappe.get_all(dt, filters={
                "boq": self.boq, "sheet_name": self.SHEET, "committed_version": 2, "is_current": 1},
                fields=["name", "carried_from_boq", "carried_from_version", "carried_at"])
            self.assertTrue(rows, dt)
            for r in rows:
                self.assertEqual(r.carried_from_boq, self.boq, dt)
                self.assertEqual(r.carried_from_version, 1, dt)
                self.assertIsNotNone(r.carried_at, dt)

    def test_a_carried_human_verdict_keeps_the_sources_older_timestamp(self):
        """Load-bearing, not incidental: resolve_row_ladder breaks a human-vs-human tie on the most
        recent human_verdict_at, so keeping the carried one OLD is exactly what makes a verdict made
        on this version outrank a carried one, with no precedence code anywhere."""
        frappe.db.set_value(self._ROW_CATEGORY, frappe.db.get_value(self._ROW_CATEGORY, {
            "boq": self.boq, "committed_version": 1, "excel_row": 50}, "name"), {
            "human_category_id": "db_switchgear", "human_verdict_at": "2020-01-01 00:00:00"},
            update_modified=False)
        frappe.db.commit()
        self._apply(self._choices("categories"))
        carried = frappe.db.get_value(self._ROW_CATEGORY, {
            "boq": self.boq, "committed_version": 2, "excel_row": 50, "is_current": 1},
            ["human_category_id", "human_verdict_at"], as_dict=True)
        self.assertEqual(carried.human_category_id, "db_switchgear")
        self.assertEqual(str(carried.human_verdict_at), "2020-01-01 00:00:00")

    def test_formulas_never_carry_in_this_seam_either(self):
        """ADR-0014 Amendment C, unchanged by R1: formulas are hand-declared per sheet and never
        carry, in either seam. `formulas` is not a layer key, and asking for it is dropped silently
        rather than throwing -- so this doubles as the guard that a formula carry cannot be smuggled
        in through the layers payload."""
        self.assertNotIn("formulas", committed_carry.LAYER_KEYS)
        res = self._apply({"categories": {"carry": True}, "formulas": {"carry": True}})
        self.assertNotIn("formulas", res["layers"])
        self.assertEqual(frappe.db.count(_FORMULA_DT, {
            "boq": self.boq, "sheet_name": self.SHEET, "committed_version": 2}), 0)

    def test_a_classification_frozen_destination_takes_no_category_write(self):
        """The classification freeze guard lives in `carry_category_layer` and is the ONLY one on that
        path -- routing this seam through `walk_layers` inherits it rather than duplicating it. Frozen
        is category-only: the rates and annotations still carry, and the sheet is silently left
        uncategorised. Pre-S10 that left the rates refused by the category gate; since S10 they land,
        and the sheet is simply priced-but-uncategorised until someone unfreezes and classifies it."""
        frappe.db.set_value(self._SHEET_DT, self.dest_sheet_v2, "classification_frozen", 1,
                            update_modified=False)
        frappe.db.commit()
        before = self._dest_count(self._ROW_CATEGORY)
        res = self._apply(self._choices("categories", "remarks"))
        self.assertEqual(res["layers"]["categories"], committed_carry.zero_layer_outcome(),
                         "a frozen destination takes no category write and reports zeros")
        self.assertEqual(self._dest_count(self._ROW_CATEGORY), before)
        self.assertEqual(res["layers"]["remarks"]["carried"], 1, "annotations are unaffected")
        self.assertEqual(res["copied"], 1, "rates are unaffected by the classification freeze")

    def test_replay_is_idempotent_across_rates_and_layers(self):
        """Running the same carry twice is safe. Rates freeze-and-supersede to one current row;
        layers see the destination record they wrote last time and KEEP it (overwrite not armed)."""
        first = self._apply(self._choices("categories", "remarks", "colors", "remark_dismissals"))
        self.assertEqual(first["layers"]["remarks"]["carried"], 1)
        second = self._apply(self._choices("categories", "remarks", "colors", "remark_dismissals"))
        self.assertEqual(second["layers"]["remarks"]["kept"], 1, "the second run keeps, not doubles")
        self.assertEqual(second["layers"]["categories"]["kept"], 2)
        self.assertEqual(self._dest_rate(50), 150.0)
        for dt, n in ((self._ROW_CATEGORY, 2), (_REMARK_DT, 1), (_COLOR_DT, 1), (_DISMISSAL_DT, 1)):
            self.assertEqual(self._dest_count(dt), n, f"exactly one current record per identity: {dt}")
        self.assertEqual(frappe.db.count(_PRICING, {
            "boq": self.boq, "sheet_name": self.SHEET, "committed_version": 2,
            "excel_row": 50, "col_letter": "D", "is_current": 1}), 1)

    def test_overwrite_supersedes_a_destination_record(self):
        # Categories ride along on the first call because that is what the dialog does -- categories
        # default ON. (Pre-S10 they were also REQUIRED, since a remarks-only carry into a blank sheet
        # was refused; S10 removed that gate, so this is now a fixture choice, not a necessity.)
        self._apply(self._choices("categories", "remarks"))
        res = self._apply(self._choices("remarks", overwrite=True))
        self.assertEqual(res["layers"]["remarks"]["replaced"], 1)
        self.assertEqual(self._dest_count(_REMARK_DT), 1, "still exactly one current")
        self.assertEqual(frappe.db.count(_REMARK_DT, {
            "boq": self.boq, "committed_version": 2, "is_current": 0}), 1, "the prior is frozen")

    # ── the plan endpoint's per-layer preview ────────────────────────────────────────
    def test_the_plan_previews_every_layer_without_writing(self):
        """Every layer is planned regardless of what the user has ticked -- the dialog cannot offer a
        choice it has no counts for, and a layer the user has not yet considered is exactly the one
        whose numbers they need to see. PURE READ."""
        res = get_copy_forward_plan(boq_name=self.boq, sheet_name=self.SHEET, from_version=1)
        self.assertEqual(set(res["layers"]), set(committed_carry.LAYER_KEYS))
        self.assertEqual(res["layers"]["categories"]["carried"], 2)
        self.assertEqual(res["layers"]["remarks"]["carried"], 1)
        self.assertEqual(res["layers"]["colors"]["carried"], 1)
        self.assertEqual(res["layers"]["remark_dismissals"]["carried"], 1)
        for dt in (self._ROW_CATEGORY, _REMARK_DT, _COLOR_DT, _DISMISSAL_DT):
            self.assertEqual(self._dest_count(dt), 0, f"the plan wrote nothing: {dt}")

    def test_the_plan_reports_kept_for_a_destination_record_that_already_exists(self):
        """overwrite=False is the planning assumption (Keep is the default), so `kept` tells the dialog
        how many destination rows already hold a record. Arming Overwrite moves those into `replaced`
        at apply time WITHOUT changing the total -- the dialog needs both numbers to be honest."""
        self._apply(self._choices("categories", "remarks"))  # seed a destination remark to re-plan
        layers = get_copy_forward_plan(
            boq_name=self.boq, sheet_name=self.SHEET, from_version=1)["layers"]
        self.assertEqual(layers["remarks"], dict(committed_carry.zero_layer_outcome(), kept=1))

    # ── BCS-S6: the NOT-READY half of the fifth layer ────────────────────────────────
    # This fixture's destination has no BCS section at all -- `_MAP` carries no quantity column
    # and no amount column, so BCS could not be enabled on it even deliberately. That makes it
    # the natural home for the not-ready contract, with no setup: the READY half lives in
    # test_bcs.TestBcsCostCarryLayer, which builds a BCS-capable two-version fixture.
    #
    # ⚠️ THE CONTRACT IS A SILENT SKIP, and it is the layer's most dangerous property: not-ready
    # carries nothing, reports zeros, raises NOTHING, and lets the rest of the carry proceed.
    # Refusing the whole action instead would mean one unconfigured cost section blocked a rate
    # carry the user actually asked for. The safety net is the PLAN, which runs the SAME guard --
    # so the dialog shows the layer with nothing to carry and disables it, and the user is never
    # offered a write that would be dropped.
    def test_bcs_costs_is_registered_as_a_layer_key(self):
        self.assertIn("bcs_costs", committed_carry.LAYER_KEYS)

    def test_a_destination_with_no_bcs_section_takes_no_cost_write_and_says_so_with_zeros(self):
        self._seed_source_bcs_costs()
        res = self._apply(self._choices("bcs_costs"))
        self.assertEqual(res["layers"]["bcs_costs"], committed_carry.zero_layer_outcome(),
                         "a not-ready destination reports the zero outcome, not partial counts")
        self.assertEqual(self._dest_count(_BCS_DT), 0)

    def test_the_rates_still_land_when_the_cost_layer_silently_skips(self):
        """The whole reason the skip is silent rather than a refusal."""
        self._seed_source_bcs_costs()
        res = self._apply(self._choices("bcs_costs"))
        self.assertEqual(res["copied"], 1)
        self.assertEqual(self._dest_rate(50), 150.0)

    def test_the_other_layers_are_unaffected_by_the_cost_layers_skip(self):
        """Per-layer isolation: one layer's sheet-level precondition must not quietly take the
        rest of the carry down with it."""
        self._seed_source_bcs_costs()
        res = self._apply(self._choices("categories", "remarks", "bcs_costs"))
        self.assertEqual(res["layers"]["bcs_costs"], committed_carry.zero_layer_outcome())
        self.assertEqual(res["layers"]["categories"]["carried"], 2)
        self.assertEqual(res["layers"]["remarks"]["carried"], 1)

    def test_the_plan_read_runs_the_SAME_guard_so_the_dialog_cannot_offer_the_write(self):
        """⚠️ THE SYMMETRY, and it is what makes a silent skip acceptable. If the plan did not
        run the guard, the dialog would show "2 to copy", the user would tick it, apply, and
        nothing would land with no explanation anywhere. PURE READ -- nothing written."""
        self._seed_source_bcs_costs()
        layers = get_copy_forward_plan(
            boq_name=self.boq, sheet_name=self.SHEET, from_version=1)["layers"]
        self.assertEqual(layers["bcs_costs"], committed_carry.zero_layer_outcome())
        self.assertEqual(frappe.db.count(_BCS_DT, {"boq": self.boq}), 2,
                         "the plan wrote nothing -- only the two seeded SOURCE rows exist")

    def test_omitting_layers_still_means_rates_only_for_costs_too(self):
        self._seed_source_bcs_costs()
        res = self._apply()
        self.assertEqual(res["layers"], {})
        self.assertEqual(self._dest_count(_BCS_DT), 0)

    def _seed_source_bcs_costs(self):
        """Two BCS cost rows on the SOURCE version. Inserted directly: v1 is superseded, so
        `save_row_bcs_rates` cannot reach it (readiness resolves the CURRENT sheet row), and this
        fixture's sheet has no BCS-capable columns in any case."""
        for excel_row, combined in ((50, 40.0), (51, 41.0)):
            d = frappe.new_doc(_BCS_DT)
            d.boq = self.boq
            d.sheet_name = self.SHEET  # VERBATIM (#152)
            d.excel_row = excel_row
            d.committed_version = 1
            d.combined_rate = combined
            d.is_filled = 1
            d.bcs_version = 1
            d.is_current = 1
            d.bcs_rated_at = frappe.utils.now()
            d.insert(ignore_permissions=True)
        frappe.db.commit()


class TestRateEditableBlankCount(FrappeTestCase):
    """Slice G2a: persist.blank_category_eligible_rows(..., population="rate_editable") counts
    blank-category rows over the RATE-EDITABLE population (Line Item always; Preamble only when
    qty-bearing), and get_priced_rows surfaces the count + a categories_complete boolean.
    ADDITIVE -- no gate ships here.

    Fixture (one committed sheet, blank categories unless noted):
      20 Preamble qty-bearing (scalar qty 10)         -> rate-editable, blank -> COUNTED
      21 Preamble qty-LESS (qty 0)                    -> eligible NOT rate-editable -> NOT counted
      22 Line Item zero-qty                           -> rate-editable, blank -> COUNTED
      23 Line Item qty-bearing WITH a real category   -> rate-editable, categorised -> NOT counted
      24 Line Item zero-qty, NEVER classified         -> rate-editable, blank (fail-open) -> COUNTED
      25 Other (note)                                 -> neither population -> NOT counted
      26 Preamble qty-bearing VIA AREA child          -> rate-editable, blank -> COUNTED
    => rate_editable blank = {20, 22, 24, 26} (4); eligible blank = {20, 21, 22, 24, 26} (5).
    The two populations differ by row 21 (the qty-less Preamble) -- owner ruling, legitimately.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.test_project = _make_project()
        boq = frappe.new_doc("BOQs")
        boq.project = cls.test_project.name
        boq.boq_name = "G2a Rate-Editable Blank Count BoQ"
        boq.insert(set_name=fixture_boq_name("PRICING"), ignore_permissions=True)
        frappe.db.commit()
        cls.boq = boq.name
        cls.sheet = "G2a Count "  # VERBATIM trailing space (#152)
        cls.cv = 1
        fx = build_committed_sheet_fixture(cls.boq, cls.sheet, commit_version=cls.cv)
        cls.bqsh = fx["bqsh"]
        # Replace the fixture's default nodes with exactly our 7 labelled rows.
        purge_docs("BOQ Nodes", {"boq": cls.boq})
        frappe.db.commit()
        now = frappe.utils.now()

        def _node(node_type, row_class, er, order, qty=None, area_qty=None, level=None):
            n = frappe.new_doc("BOQ Nodes")
            n.boq = cls.boq
            n.sheet = cls.bqsh
            n.node_type = node_type
            n.row_class = row_class
            n.description = node_type + " @ " + str(er)
            n.sort_order = order
            n.source_row_number = er
            if qty is not None:
                n.qty = qty
            if level is not None:
                n.level = level
            n.commit_version = cls.cv
            n.is_current = 1
            n.committed_at = now
            if area_qty:
                for a, q in area_qty.items():
                    n.append("qty_by_area", {"area_name": a, "qty": q})
            n.insert(ignore_permissions=True)
            return n.name

        cls.node_names = {}
        cls.node_names[20] = _node("Preamble", "preamble", 20, 1, qty=10.0, level=1)
        cls.node_names[21] = _node("Preamble", "preamble", 21, 2, qty=0.0, level=1)
        cls.node_names[22] = _node("Line Item", "line_item", 22, 3, qty=0.0)
        cls.node_names[23] = _node("Line Item", "line_item", 23, 4, qty=25.0,
                                   area_qty={"Phase 1": 25.0, "Phase 2": 0.0})
        cls.node_names[24] = _node("Line Item", "line_item", 24, 5, qty=0.0)
        cls.node_names[25] = _node("Other", "note", 25, 6)
        cls.node_names[26] = _node("Preamble", "preamble", 26, 7, qty=0.0, level=1,
                                   area_qty={"Phase 1": 0.0, "Phase 2": 7.0})
        frappe.db.commit()

        def _cat(er, final="", routing="Needs review"):
            return {"excel_row": er, "rule_category_id": "", "ai_category_id": "",
                    "final_category_id": final, "routing": routing}

        # 20/21/22/26 blank (Needs review); 23 categorised (Auto-accepted). 24 gets NO record.
        persist.write_row_categories(cls.boq, cls.sheet, cls.cv, "Electrical", [
            _cat(20), _cat(21), _cat(22), _cat(26),
            _cat(23, final="db_switchgear", routing="Auto-accepted"),
        ])
        _declare_fixture_amount_formulas(cls.boq, cls.sheet, cls.cv)

    @classmethod
    def tearDownClass(cls):
        frappe.db.delete("BoQ Row Category", {"boq": cls.boq})
        cleanup_committed_fixture(cls.boq)
        purge_boq(cls.boq)
        _cleanup_project(cls.test_project.name)
        super().tearDownClass()

    def _rate_editable_rows(self):
        return persist.blank_category_eligible_rows(
            self.boq, self.sheet, self.cv, population="rate_editable")

    def _eligible_rows(self):
        return persist.blank_category_eligible_rows(self.boq, self.sheet, self.cv)  # default

    def test_a_qty_bearing_preamble_blank_counted(self):
        """(a) POSITIVE -- a qty-bearing Preamble with a blank category IS counted."""
        rows = {r["excel_row"] for r in self._rate_editable_rows()}
        self.assertIn(20, rows)
        self.assertIn(26, rows)  # qty-bearing via the per-area child

    def test_b_qtyless_preamble_blank_not_counted(self):
        """(b) NEGATIVE -- a qty-LESS Preamble with a blank category is NOT counted."""
        rows = {r["excel_row"] for r in self._rate_editable_rows()}
        self.assertNotIn(21, rows)

    def test_c_zero_qty_line_item_blank_counted(self):
        """(c) a zero-qty Line Item with a blank category IS counted (Line Items always count)."""
        rows = {r["excel_row"] for r in self._rate_editable_rows()}
        self.assertIn(22, rows)

    def test_d_never_classified_rate_editable_counted(self):
        """(d) a never-classified rate-editable row IS counted (Slice 1a fail-open guard survives)."""
        rows = {r["excel_row"] for r in self._rate_editable_rows()}
        self.assertIn(24, rows)

    def test_e_other_never_counted(self):
        """(e) an 'Other' row is never counted in EITHER population."""
        self.assertNotIn(25, {r["excel_row"] for r in self._rate_editable_rows()})
        self.assertNotIn(25, {r["excel_row"] for r in self._eligible_rows()})

    def test_f_eligible_population_byte_identical(self):
        """(f) BYTE-IDENTITY -- the default 'eligible' population is unchanged by this slice: it
        INCLUDES the qty-less Preamble (21) that rate_editable excludes."""
        eligible = {r["excel_row"] for r in self._eligible_rows()}
        self.assertEqual(eligible, {20, 21, 22, 24, 26})

    def test_populations_differ_by_qtyless_preamble(self):
        """The two populations visibly differ: rate_editable = 4, eligible = 5 (row 21)."""
        rate = {r["excel_row"] for r in self._rate_editable_rows()}
        eligible = {r["excel_row"] for r in self._eligible_rows()}
        self.assertEqual(rate, {20, 22, 24, 26})
        self.assertEqual(eligible, {20, 21, 22, 24, 26})
        self.assertEqual(eligible - rate, {21})

    def test_g_batched_qty_matches_node_is_qty_bearing(self):
        """(g) CONSISTENCY PIN -- the batched _qty_bearing_node_names agrees with the single-row
        node_is_qty_bearing on the SAME nodes, both directions. If they diverge, the gate and the
        rate-edit guard would disagree."""
        nodes = frappe.get_all("BOQ Nodes",
            filters={"boq": self.boq, "sheet": self.bqsh, "is_current": 1},
            fields=["name", "qty"])
        batched = persist._qty_bearing_node_names(nodes)
        for n in nodes:
            single = persist.node_is_qty_bearing(n["name"], n.get("qty"))
            self.assertEqual(n["name"] in batched, single,
                             "batched vs single disagree on " + n["name"])

    def test_invalid_population_raises(self):
        """An unknown population is a programming error -> ValueError (no silent default)."""
        with self.assertRaises(ValueError):
            persist.blank_category_eligible_rows(self.boq, self.sheet, self.cv, population="bogus")

    def test_get_priced_rows_surfaces_count(self):
        """G2e: get_priced_rows surfaces eligible_blank_category_count (5 -- the ELIGIBLE/master set
        {20,21,22,24,26}, RENAMED from rate_editable_blank_category_count) + categories_complete
        (False), and existing keys stay present + same-typed. The old rate_editable count was 4; the
        eligible count adds the qty-less Preamble (21)."""
        msg = get_priced_rows(boq_name=self.boq, sheet_name=self.sheet)
        self.assertEqual(msg["eligible_blank_category_count"], 5)
        self.assertIs(msg["categories_complete"], False)
        # existing keys still present + typed as before (regression on the additive change)
        self.assertIsInstance(msg["is_locked"], bool)
        self.assertIsInstance(msg["classification_frozen"], bool)

    def test_categories_complete_flips_true_when_all_categorised(self):
        """G2e: give every remaining blank ELIGIBLE row (incl. the qty-less Preamble 21) a category
        -> eligible_blank_category_count 0, boolean True."""
        persist.write_row_categories(self.boq, self.sheet, self.cv, "Electrical", [
            {"excel_row": er, "rule_category_id": "", "ai_category_id": "",
             "final_category_id": "db_switchgear", "routing": "Auto-accepted"}
            for er in (20, 21, 22, 24, 26)
        ])
        try:
            msg = get_priced_rows(boq_name=self.boq, sheet_name=self.sheet)
            self.assertEqual(msg["eligible_blank_category_count"], 0)
            self.assertIs(msg["categories_complete"], True)
        finally:
            # restore the fixture's blank state for other tests (order-independence)
            persist.write_row_categories(self.boq, self.sheet, self.cv, "Electrical", [
                {"excel_row": er, "rule_category_id": "", "ai_category_id": "",
                 "final_category_id": "", "routing": "Needs review"}
                for er in (20, 21, 22, 26)
            ])
            frappe.db.delete("BoQ Row Category", {"boq": self.boq, "excel_row": 24})
            frappe.db.commit()


class TestCategoryGate(FrappeTestCase):
    """Slice G2b (widened G2e): save_cell_price REJECTS a rate write while any ELIGIBLE row (the
    MASTER SET: node_type in {Line Item, Preamble}) has a blank category, UNLESS the admin category
    override is set. The 'Price any row' override does NOT bypass it (owner ruling); the formula gate
    still wins precedence.

    Fixture (one formula-complete committed sheet; blank = Needs-review unless noted):
      40 Line Item qty-bearing (25)     -> eligible, blank  -> GATES
      41 Line Item zero-qty             -> eligible, blank  -> GATES
      42 Preamble qty-LESS              -> eligible, blank  -> GATES (G2e "empty is empty": a qty-less
                                           Preamble is in the master set; priceability no longer gates)
      43 Line Item qty-bearing (5)      -> eligible, categorised (db_switchgear)
      44 Other (note)                   -> NOT in the master set (never gates)
    Baseline blanks-that-gate = {40, 41, 42}. sheet_name carries a trailing space (#152).
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.test_project = _make_project()
        boq = frappe.new_doc("BOQs")
        boq.project = cls.test_project.name
        boq.boq_name = "G2b Category Gate BoQ"
        boq.insert(set_name=fixture_boq_name("PRICING"), ignore_permissions=True)
        frappe.db.commit()
        cls.boq = boq.name
        cls.sheet = "G2b Gate "  # VERBATIM trailing space (#152)
        cls.cv = 1
        fx = build_committed_sheet_fixture(cls.boq, cls.sheet, commit_version=cls.cv)
        cls.bqsh = fx["bqsh"]
        purge_docs("BOQ Nodes", {"boq": cls.boq})
        frappe.db.commit()
        now = frappe.utils.now()

        def _node(node_type, row_class, er, order, qty=None, area_qty=None, level=None):
            n = frappe.new_doc("BOQ Nodes")
            n.boq = cls.boq
            n.sheet = cls.bqsh
            n.node_type = node_type
            n.row_class = row_class
            n.description = node_type + " @ " + str(er)
            n.sort_order = order
            n.source_row_number = er
            if qty is not None:
                n.qty = qty
            if level is not None:
                n.level = level
            n.commit_version = cls.cv
            n.is_current = 1
            n.committed_at = now
            if area_qty:
                for a, q in area_qty.items():
                    n.append("qty_by_area", {"area_name": a, "qty": q})
            n.insert(ignore_permissions=True)
            return n.name

        _node("Line Item", "line_item", 40, 1, qty=25.0, area_qty={"Phase 1": 25.0, "Phase 2": 0.0})
        _node("Line Item", "line_item", 41, 2, qty=0.0)
        _node("Preamble", "preamble", 42, 3, qty=0.0, level=1)
        _node("Line Item", "line_item", 43, 4, qty=5.0, area_qty={"Phase 1": 5.0, "Phase 2": 0.0})
        _node("Other", "note", 44, 5)
        frappe.db.commit()
        _declare_fixture_amount_formulas(cls.boq, cls.sheet, cls.cv)

    @classmethod
    def tearDownClass(cls):
        frappe.db.delete("BoQ Row Category", {"boq": cls.boq})
        cleanup_committed_fixture(cls.boq)
        purge_boq(cls.boq)
        _cleanup_project(cls.test_project.name)
        super().tearDownClass()

    def _write_baseline_categories(self):
        # 40/41/42 blank (Needs review); 43 categorised (Auto-accepted).
        def blank(er):
            return {"excel_row": er, "rule_category_id": "", "ai_category_id": "",
                    "final_category_id": "", "routing": "Needs review"}
        persist.write_row_categories(self.boq, self.sheet, self.cv, "Electrical", [
            blank(40), blank(41), blank(42),
            {"excel_row": 43, "rule_category_id": "", "ai_category_id": "",
             "final_category_id": "db_switchgear", "routing": "Auto-accepted"},
        ])

    def _categorise(self, *excel_rows):
        persist.write_row_categories(self.boq, self.sheet, self.cv, "Electrical", [
            {"excel_row": er, "rule_category_id": "", "ai_category_id": "",
             "final_category_id": "db_switchgear", "routing": "Auto-accepted"}
            for er in excel_rows
        ])

    def setUp(self):
        # Per-test isolation: no prices/locks, override OFF, categories at baseline (gate ACTIVE).
        frappe.db.delete(_PRICING, {"boq": self.boq})
        frappe.db.delete(_LOCK_DT, {"boq": self.boq})
        bs = pricing._current_sheet_name(self.boq, self.sheet, self.cv)
        frappe.db.set_value("BoQ Sheet", bs, {
            "category_gate_override": 0, "category_override_by": None,
            "category_override_at": None, "category_override_reason": None,
        }, update_modified=False)
        frappe.db.commit()
        self._write_baseline_categories()

    def _save(self, excel_row, **kw):
        return save_cell_price(
            boq_name=self.boq, sheet_name=self.sheet, excel_row=excel_row,
            col_letter="E", committed_version=self.cv, rate=99.0, area="Phase 1", **kw,
        )

    def _price_count(self, excel_row):
        return frappe.db.count(_PRICING, {"boq": self.boq, "excel_row": excel_row})

    # (a) NEGATIVE -----------------------------------------------------------------------
    def test_a_rejected_when_blank(self):
        with self.assertRaises(frappe.ValidationError) as ctx:
            self._save(40)
        self.assertIn("categor", str(ctx.exception).lower())
        self.assertEqual(self._price_count(40), 0, "a gated save wrote nothing")

    # (b) POSITIVE -----------------------------------------------------------------------
    def test_b_succeeds_when_all_categorised(self):
        # G2e: the MASTER SET is {40, 41, 42, 43}; 42 (qty-less Preamble) is now IN it, so it must be
        # categorised too or it gates. 43 is already categorised in the baseline.
        self._categorise(40, 41, 42)
        res = self._save(40)
        self.assertTrue(res["ok"])
        self.assertEqual(self._price_count(40), 1)

    # (c) ABSOLUTE against 'Price any row' ----------------------------------------------
    def test_c_price_any_row_does_not_bypass(self):
        with self.assertRaises(frappe.ValidationError) as ctx:
            self._save(40, allow_non_priceable=True)
        self.assertIn("categor", str(ctx.exception).lower())
        self.assertEqual(self._price_count(40), 0)

    # (d) OVERRIDE unlocks ---------------------------------------------------------------
    def test_d_override_unlocks(self):
        pricing.set_category_override(
            boq_name=self.boq, sheet_name=self.sheet, committed_version=self.cv,
            reason="pricing ahead of classification",
        )
        res = self._save(40)  # blanks still present, but override is set
        self.assertTrue(res["ok"])
        self.assertEqual(self._price_count(40), 1)

    # (e) RE-LOCK on clear ---------------------------------------------------------------
    def test_e_clear_relocks(self):
        pricing.set_category_override(
            boq_name=self.boq, sheet_name=self.sheet, committed_version=self.cv)
        pricing.clear_category_override(
            boq_name=self.boq, sheet_name=self.sheet, committed_version=self.cv)
        with self.assertRaises(frappe.ValidationError):
            self._save(40)
        self.assertEqual(self._price_count(40), 0)

    # (f) ADMIN --------------------------------------------------------------------------
    def test_f_admin_predicate_and_endpoint(self):
        # Predicate tested by passing a user EXPLICITLY (no frappe.set_user hazard).
        self.assertFalse(pricing._is_nirmaan_admin("ghost-nonadmin-g2b@example.com"))
        self.assertTrue(pricing._is_nirmaan_admin("Administrator"))
        # Endpoint: a non-admin session is rejected (mock the predicate; avoid set_user).
        from unittest import mock
        with mock.patch.object(pricing, "_is_nirmaan_admin", return_value=False):
            with self.assertRaises(frappe.PermissionError):
                pricing.set_category_override(
                    boq_name=self.boq, sheet_name=self.sheet, committed_version=self.cv)
        # Admin (default Administrator session) succeeds.
        res = pricing.set_category_override(
            boq_name=self.boq, sheet_name=self.sheet, committed_version=self.cv)
        self.assertEqual(res["category_gate_override"], 1)

    # (g) qty-LESS Preamble blank DOES gate (OWNER-DIRECTED REVERSAL) -------------------
    def test_g_qtyless_preamble_blank_gates(self):
        # OWNER-DIRECTED REVERSAL (2026-07-25, "empty is empty"): under G2b this qty-less Preamble
        # did NOT gate (it was outside the rate-editable population); G2e widens the gate to the
        # ELIGIBLE master set, so a blank qty-less Preamble now DOES gate. This is a deliberate
        # widening, NOT a weakening. Every rate-editable row is categorised; only 42 stays blank.
        self._categorise(40, 41)  # 43 already categorised in the baseline; 42 (qty-less Preamble) BLANK
        # sanity: 42 is still blank
        eff = frappe.db.get_value("BoQ Row Category",
            {"boq": self.boq, "sheet_name": self.sheet, "excel_row": 42, "is_current": 1},
            "final_category_id")
        self.assertEqual((eff or "").strip(), "", "row 42 is still blank")
        with self.assertRaises(frappe.ValidationError) as ctx:
            self._save(40)  # REFUSED -> the blank qty-less Preamble now gates
        self.assertIn("categor", str(ctx.exception).lower())
        self.assertEqual(self._price_count(40), 0, "a gated save wrote nothing")

    # (h) ORDER -- formula gate wins over the category gate ------------------------------
    def test_h_formula_gate_wins_over_category(self):
        # Both formulas missing AND categories blank -> the FORMULA message must win (guard order
        # unchanged: formula gate is BEFORE the category gate).
        frappe.db.delete("BoQ Cell Amount Formula", {"boq": self.boq})
        frappe.db.commit()
        try:
            with self.assertRaises(frappe.ValidationError) as ctx:
                self._save(40)
            msg = str(ctx.exception).lower()
            self.assertIn("formula", msg)
            self.assertNotIn("categor", msg)
        finally:
            _declare_fixture_amount_formulas(self.boq, self.sheet, self.cv)

    # (i) REASON -------------------------------------------------------------------------
    def test_i_reason_cap_null_and_clear(self):
        # over-long reason rejected
        with self.assertRaises(frappe.ValidationError) as ctx:
            pricing.set_category_override(
                boq_name=self.boq, sheet_name=self.sheet, committed_version=self.cv,
                reason="x" * (pricing._CATEGORY_OVERRIDE_REASON_MAX_LEN + 1))
        self.assertIn("too long", str(ctx.exception).lower())
        bs = pricing._current_sheet_name(self.boq, self.sheet, self.cv)
        # absent reason stores NULL
        pricing.set_category_override(
            boq_name=self.boq, sheet_name=self.sheet, committed_version=self.cv)
        self.assertIsNone(frappe.db.get_value("BoQ Sheet", bs, "category_override_reason"))
        # a supplied reason is stored
        pricing.set_category_override(
            boq_name=self.boq, sheet_name=self.sheet, committed_version=self.cv, reason="valid note")
        self.assertEqual(frappe.db.get_value("BoQ Sheet", bs, "category_override_reason"), "valid note")
        # clearing clears the reason (and the flag)
        pricing.clear_category_override(
            boq_name=self.boq, sheet_name=self.sheet, committed_version=self.cv)
        self.assertEqual(frappe.db.get_value("BoQ Sheet", bs, "category_gate_override"), 0)
        self.assertIsNone(frappe.db.get_value("BoQ Sheet", bs, "category_override_reason"))

    # SURFACING in get_priced_rows -------------------------------------------------------
    def test_get_priced_rows_surfaces_override(self):
        msg = get_priced_rows(boq_name=self.boq, sheet_name=self.sheet)
        self.assertIs(msg["category_gate_override"], False)
        self.assertIsNone(msg["category_override_by"])
        self.assertIsNone(msg["category_override_at"])
        self.assertIsNone(msg["category_override_reason"])
        pricing.set_category_override(
            boq_name=self.boq, sheet_name=self.sheet, committed_version=self.cv, reason="why")
        msg2 = get_priced_rows(boq_name=self.boq, sheet_name=self.sheet)
        self.assertIs(msg2["category_gate_override"], True)
        self.assertEqual(msg2["category_override_by"], "Administrator")
        self.assertIsNotNone(msg2["category_override_at"])
        self.assertEqual(msg2["category_override_reason"], "why")


class TestEligibleGateWidened(FrappeTestCase):
    """Slice G2e "empty is empty": the save-path category gate covers the ELIGIBLE MASTER SET
    (node_type in {Line Item, Preamble}); PRICEABILITY is no longer part of it, and a blank cell
    gates regardless of the PATH to empty (never-classified, classified-blank, whitespace, a record
    that carries a final but is routed to review). An 'Other' row is outside the set. Also pins the
    gate<->freeze-count parity that the widening creates.

    Fixture (formula-complete committed sheet; custom nodes):
      60 Line Item qty 25   -> eligible (the save target; kept categorised)
      61 Line Item qty 0    -> eligible
      62 Preamble qty 8     -> eligible (qty-BEARING Preamble)
      63 Preamble qty 0     -> eligible (qty-LESS Preamble)
      64 Line Item qty 5    -> eligible
      65 Other (note)       -> NOT in the master set
      66 Line Item qty 5    -> eligible
    sheet_name carries a trailing space (#152)."""

    MASTER = (60, 61, 62, 63, 64, 66)  # the eligible set (65 is Other)

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.test_project = _make_project()
        boq = frappe.new_doc("BOQs")
        boq.project = cls.test_project.name
        boq.boq_name = "G2e Eligible Gate BoQ"
        boq.insert(set_name=fixture_boq_name("PRICING"), ignore_permissions=True)
        frappe.db.commit()
        cls.boq = boq.name
        cls.sheet = "G2e Gate "  # VERBATIM trailing space (#152)
        cls.cv = 1
        fx = build_committed_sheet_fixture(cls.boq, cls.sheet, commit_version=cls.cv)
        cls.bqsh = fx["bqsh"]
        purge_docs("BOQ Nodes", {"boq": cls.boq})
        frappe.db.commit()
        now = frappe.utils.now()

        def _node(node_type, row_class, er, order, qty=None, area_qty=None, level=None):
            n = frappe.new_doc("BOQ Nodes")
            n.boq = cls.boq
            n.sheet = cls.bqsh
            n.node_type = node_type
            n.row_class = row_class
            n.description = node_type + " @ " + str(er)
            n.sort_order = order
            n.source_row_number = er
            if qty is not None:
                n.qty = qty
            if level is not None:
                n.level = level
            n.commit_version = cls.cv
            n.is_current = 1
            n.committed_at = now
            if area_qty:
                for a, q in area_qty.items():
                    n.append("qty_by_area", {"area_name": a, "qty": q})
            n.insert(ignore_permissions=True)
            return n.name

        _node("Line Item", "line_item", 60, 1, qty=25.0, area_qty={"Phase 1": 25.0, "Phase 2": 0.0})
        _node("Line Item", "line_item", 61, 2, qty=0.0)
        _node("Preamble", "preamble", 62, 3, qty=8.0, level=1)
        _node("Preamble", "preamble", 63, 4, qty=0.0, level=1)
        _node("Line Item", "line_item", 64, 5, qty=5.0)
        _node("Other", "note", 65, 6)
        _node("Line Item", "line_item", 66, 7, qty=5.0)
        frappe.db.commit()
        _declare_fixture_amount_formulas(cls.boq, cls.sheet, cls.cv)

    @classmethod
    def tearDownClass(cls):
        frappe.db.delete("BoQ Row Category", {"boq": cls.boq})
        cleanup_committed_fixture(cls.boq)
        purge_boq(cls.boq)
        _cleanup_project(cls.test_project.name)
        super().tearDownClass()

    def _write(self, excel_row, routing, final):
        persist.write_row_categories(self.boq, self.sheet, self.cv, "Electrical", [
            {"excel_row": excel_row, "rule_category_id": "", "ai_category_id": "",
             "final_category_id": final, "routing": routing}])

    def _categorise_all(self):
        # Every MASTER-SET row auto-accepted with a real category -> gate CLEAR baseline.
        for er in self.MASTER:
            self._write(er, "Auto-accepted", "db_switchgear")

    def _never_classify(self, excel_row):
        frappe.db.delete("BoQ Row Category",
                         {"boq": self.boq, "sheet_name": self.sheet, "excel_row": excel_row})
        frappe.db.commit()

    def setUp(self):
        frappe.db.delete(_PRICING, {"boq": self.boq})
        frappe.db.delete(_LOCK_DT, {"boq": self.boq})
        frappe.db.delete("BoQ Row Category", {"boq": self.boq})
        bs = pricing._current_sheet_name(self.boq, self.sheet, self.cv)
        frappe.db.set_value("BoQ Sheet", bs, {"category_gate_override": 0}, update_modified=False)
        frappe.db.commit()
        self._categorise_all()  # gate CLEAR; each test blanks ONE target

    def _save(self, excel_row=60, **kw):
        return save_cell_price(
            boq_name=self.boq, sheet_name=self.sheet, excel_row=excel_row,
            col_letter="E", committed_version=self.cv, rate=99.0, area="Phase 1", **kw)

    def _price_count(self, excel_row=60):
        return frappe.db.count(_PRICING, {"boq": self.boq, "excel_row": excel_row})

    # (b) qty-BEARING Preamble blank gates ---------------------------------------------
    def test_b_qty_bearing_preamble_blank_gates(self):
        self._write(62, "Needs review", "")  # a qty-bearing Preamble, now blank
        with self.assertRaises(frappe.ValidationError) as ctx:
            self._save()
        self.assertIn("categor", str(ctx.exception).lower())
        self.assertEqual(self._price_count(), 0)

    # (d) an 'Other' row is OUTSIDE the master set -> never gates -----------------------
    def test_d_other_row_does_not_gate(self):
        # 65 (Other) has no category record at all, yet the gate is clear -> save SUCCEEDS.
        self._never_classify(65)  # defensive: ensure 65 truly has no record
        res = self._save()
        self.assertTrue(res["ok"])
        self.assertEqual(self._price_count(), 1)

    # (e) judged by the DISPLAYED (resolved) cell, not the raw record: a row carrying a final but
    #     ROUTED TO REVIEW shows EMPTY (AI-never-ran shape) -> gates. (A row DISPLAYING a category --
    #     the baseline auto-accepts -- does NOT gate, which is why the baseline save is clear.) -----
    def test_e_review_row_with_final_still_gates(self):
        self._write(66, "Needs review", "db_switchgear")  # record HAS a final, but routed review
        with self.assertRaises(frappe.ValidationError) as ctx:
            self._save()
        self.assertIn("categor", str(ctx.exception).lower())
        self.assertEqual(self._price_count(), 0)

    # (f) a WHITESPACE-only category id counts as blank (server strips) -> gates --------
    def test_f_whitespace_category_gates(self):
        self._write(61, "Auto-accepted", "   ")  # non-blank record, but whitespace id
        with self.assertRaises(frappe.ValidationError) as ctx:
            self._save()
        self.assertIn("categor", str(ctx.exception).lower())
        self.assertEqual(self._price_count(), 0)

    # (g) a NEVER-CLASSIFIED eligible row (no record at all) gates (fail-open survives) -
    def test_g_never_classified_gates(self):
        self._never_classify(64)  # remove 64's record entirely
        with self.assertRaises(frappe.ValidationError) as ctx:
            self._save()
        self.assertIn("categor", str(ctx.exception).lower())
        self.assertEqual(self._price_count(), 0)

    # (h) PARITY -- the gate count == get_freeze_summary's count == the surfaced payload count ------
    def test_h_gate_count_equals_freeze_summary(self):
        self._write(62, "Needs review", "")     # blank a Preamble
        self._never_classify(64)                 # and a Line Item (never-classified)
        gate_blanks = len(persist.blank_category_eligible_rows(
            self.boq, self.sheet, self.cv, population="eligible"))
        fs = get_freeze_summary(boq_name=self.boq, sheet_name=self.sheet)
        freeze_count = fs["uncategorised_preambles"] + fs["uncategorised_line_items"]
        surfaced = get_priced_rows(
            boq_name=self.boq, sheet_name=self.sheet)["eligible_blank_category_count"]
        self.assertEqual(gate_blanks, 2)
        self.assertEqual(freeze_count, gate_blanks, "freeze count must equal the gate count")
        self.assertEqual(surfaced, gate_blanks, "surfaced payload count must equal the gate count")

    # (message) the SAVE-refusal message threads the blank COUNT + uses the G3a wording -----
    def test_i_save_message_reports_the_blank_count(self):
        self._write(62, "Needs review", "")     # blank two master-set rows -> count 2
        self._never_classify(64)
        with self.assertRaises(frappe.ValidationError) as ctx:
            self._save()  # save on the categorised row 60 -> refused by the 2 blanks
        msg = str(ctx.exception)
        self.assertIn("Rate editing is locked on this sheet", msg)
        self.assertIn("Every line item and preamble needs a category", msg)
        self.assertIn("2 still don't have one", msg)     # the threaded count (len of the blank list)
        self.assertIn("Check Category filter", msg)
        self.assertIn("admin can override", msg.lower())
        # the pre-G2e "priceable" / "rate-editable" wording is gone (the message family fix)
        self.assertNotIn("priceable", msg.lower())
        self.assertNotIn("rate-editable", msg.lower())
