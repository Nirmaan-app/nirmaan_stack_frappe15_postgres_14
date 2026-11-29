"""Merged rows are Notes under their top row (spec #1773, ticket #1788), through the wizard's API.

The parse worker on the shared fixture workbook (`merged_items.py`): the review rows it writes, the
review edits that refuse to change a merged row's type or parent, the revision's review carry, and
old committed BoQs. Expected values are read off the workbook's layout, never from a run of the code.
"""
import json

import frappe

from nirmaan_stack.api.boq.wizard import ai_assist, gemini_assist, review_screen
from nirmaan_stack.api.boq.wizard.parse_run import _run_parse_worker
from nirmaan_stack.api.boq.wizard.test_merged_rows import _ParsedFixture
from nirmaan_stack.api.boq.wizard.test_merged_rows_job import _CommittedTheOldWay
from nirmaan_stack.services.boq_fixture_teardown import fixture_boq_name, purge_boq
from nirmaan_stack.services.boq_parser.tests.fixtures import merged_items as fx

_MERGED = fx.MERGED_ROWS
_REVIEW_ROW = "BoQ Review Row"
_STRUCTURE = ("classification", "parent_index", "human_classification", "human_parent", "human_is_root")


def _review_rows(boq_name):
    return {
        r.source_row_number: r for r in frappe.get_all(
            _REVIEW_ROW, filters={"boq": boq_name, "sheet_name": fx.SHEET_NAME},
            fields=["name", "row_index", "source_row_number", "merged_into_row",
                    "revision_carry_status", "revision_review_reason", *_STRUCTURE],
        )
    }


def _parent_excel_row(rows, row):
    by_index = {r.row_index: n for n, r in rows.items()}
    return by_index.get(row.parent_index)


class TestMergedRowsReviewAsNotes(_ParsedFixture):

    def test_each_merged_review_row_is_a_note_under_its_top_row(self):
        rows = _review_rows(self.boq_name)
        for excel_row, top in _MERGED.items():
            with self.subTest(row=excel_row):
                self.assertEqual(rows[excel_row].classification, "note")
                self.assertEqual(_parent_excel_row(rows, rows[excel_row]), top)


class TestReviewEditsRefuseMergedRows(_ParsedFixture):

    def setUp(self):
        self.rows = _review_rows(self.boq_name)
        self.before = self._structure()

    def tearDown(self):
        frappe.db.rollback()
        self.assertEqual(self._structure(), self.before, "a refused edit changed a row")

    def _structure(self):
        return {n: tuple(r[f] for f in _STRUCTURE) for n, r in _review_rows(self.boq_name).items()}

    def _idx(self, excel_row):
        return self.rows[excel_row].row_index

    def _refused(self, call):
        with self.assertRaises(frappe.ValidationError) as ctx:
            call()
        return str(ctx.exception)

    def test_save_review_edit_refuses_a_merged_rows_type_naming_its_top_row(self):
        msg = self._refused(lambda: review_screen.save_review_edit(
            self.boq_name, fx.SHEET_NAME, self._idx(10), "human_classification", "line_item"))
        self.assertIn("row 9", msg)

    def test_save_review_edit_refuses_a_merged_rows_parent_naming_its_top_row(self):
        msg = self._refused(lambda: review_screen.save_review_edit(
            self.boq_name, fx.SHEET_NAME, self._idx(16), "human_parent", self._idx(6)))
        self.assertIn("row 15", msg)

    def test_save_review_edit_refuses_any_cell_value_on_a_merged_row(self):
        # Spec #1773 amendment 2: the review edit endpoints refuse to change a merged row at all, so a
        # qty or rate the parse left blank cannot be typed back in (Q2: a covered Qty cell stays blank).
        fields = ("qty_total", "rate_combined", "unit", "make_model", "qty_by_area", "rate_by_area", "edit_log")
        before = frappe.db.get_value(_REVIEW_ROW, self.rows[10].name, list(fields), as_dict=True)
        for field, value, kwargs in (
            ("qty_total", 7, {}), ("rate_combined", 5000, {}), ("unit", "nos", {}), ("make_model", "X", {}),
            ("qty_by_area", 3, {"area": fx.AREA}),
            ("rate_by_area", 900, {"area": fx.AREA, "rate_subkey": "combined_rate"}),
        ):
            with self.subTest(field=field):
                msg = self._refused(lambda: review_screen.save_review_edit(
                    self.boq_name, fx.SHEET_NAME, self._idx(10), field, value, **kwargs))
                self.assertIn("row 9", msg)
                frappe.db.rollback()
        self.assertEqual(frappe.db.get_value(_REVIEW_ROW, self.rows[10].name, list(fields), as_dict=True), before)

    def test_save_review_restructure_refuses_a_merged_row(self):
        msg = self._refused(lambda: review_screen.save_review_restructure(
            self.boq_name, fx.SHEET_NAME, self._idx(8), "line_item", child_moves={}))
        self.assertIn("row 7", msg)

    def test_save_review_restructure_refuses_to_move_a_merged_child(self):
        msg = self._refused(lambda: review_screen.save_review_restructure(
            self.boq_name, fx.SHEET_NAME, self._idx(9), "note",
            child_moves=json.dumps({self._idx(10): self._idx(6)})))
        self.assertIn("row 9", msg)

    def test_save_review_remark_refuses_a_merged_row_naming_its_top_row(self):
        # Owner (#1773): no review remark on a merged row; it belongs on the top row.
        msg = self._refused(lambda: review_screen.save_review_remark(
            self.boq_name, fx.SHEET_NAME, self._idx(11), "a remark"))
        self.assertIn("row 9", msg)
        self.assertFalse(frappe.db.get_value("BoQ Review Row", self.rows[11].name, "remarks"))

    def test_the_ai_accepts_refuse_a_merged_row(self):
        for accept in (ai_assist.accept_ai_suggestion, gemini_assist.accept_gemini_suggestion):
            with self.subTest(accept=accept.__name__):
                msg = self._refused(lambda: accept(
                    self.boq_name, fx.SHEET_NAME, self._idx(11), accept_classification=True))
                self.assertIn("row 9", msg)
                frappe.db.rollback()

    def test_a_row_that_is_not_merged_still_takes_a_type_and_its_merged_rows_stay(self):
        # Row 9 (the top of rows 10-11) becomes a Note; its merged rows stay Notes under it.
        try:
            review_screen.save_review_restructure(
                self.boq_name, fx.SHEET_NAME, self._idx(9), "note", child_moves={})
            rows = _review_rows(self.boq_name)
            self.assertEqual(rows[9].human_classification, "note")
            for excel_row in (10, 11):
                self.assertEqual(rows[excel_row].classification, "note")
                self.assertEqual(_parent_excel_row(rows, rows[excel_row]), 9)
        finally:
            # The endpoint committed an edit and its Version row (review rows track changes). Remove
            # the Version, then parse again so every row is back to the parse's answer.
            frappe.db.rollback()
            frappe.db.delete("Version", {"ref_doctype": _REVIEW_ROW, "docname": self.rows[9].name})
            frappe.db.commit()
            _run_parse_worker(self.boq_name)


class _RetypedBeforeTheRule(_CommittedTheOldWay):
    """The fixture committed before #1788, where a reviewer had made merged row 8 a Preamble with item 9
    under it, and merged row 16 a Line Item, both under the section (row 5), as the screen allowed then."""

    #: Excel row -> (row_class, node_type, the parent's Excel row) the reviewer gave it.
    RETYPED = {8: ("preamble", "Preamble", 5), 9: ("line_item", "Line Item", 8),
               16: ("line_item", "Line Item", 5)}

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        for excel_row, (row_class, node_type, parent) in cls.RETYPED.items():
            # A fixture write of a reviewer's old answer (CODING_STANDARDS § Writing raw SQL, rule 1):
            # the BOQ Nodes hooks would also recompute `path` and audit the change, but the code under
            # test reads neither (the carry reads row_class and parent_node; the merged-rows job reads no type).
            frappe.db.set_value("BOQ Nodes", cls._node_name(excel_row), {
                "row_class": row_class, "node_type": node_type, "parent_node": cls._node_name(parent),
            }, update_modified=False)
        frappe.db.commit()


class TestRevisionCarryKeepsMergedNotes(_RetypedBeforeTheRule):
    """A revision parses the same workbook, so every row matches its twin in the original."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.original = {
            n.source_row_number: n for n in frappe.get_all(
                "BOQ Nodes", filters={"boq": cls.boq_name, "is_current": 1},
                fields=["name", "source_row_number", "row_class", "parent_node"])}
        rev = frappe.new_doc("BOQs")
        rev.project = cls.project
        rev.boq_name = f"Merged Notes Revision {frappe.generate_hash(length=6)}"
        rev.tax_treatment = "Pre-tax"
        rev.origin = "revision"
        rev.source_boq = cls.boq_name
        rev.source_file_url = str(fx.FIXTURE_PATH)
        rev.append("sheet_drafts", {
            "sheet_name": fx.SHEET_NAME, "sheet_order": 1, "source_sheet_name": fx.SHEET_NAME,
            "wizard_status": "Config Done", "sheet_config": json.dumps(fx.SHEET_CONFIG),
        })
        rev.insert(set_name=fixture_boq_name("MERGED_NOTE_REV"), ignore_permissions=True)
        cls.rev = rev.name
        frappe.db.commit()
        _run_parse_worker(cls.rev)

    @classmethod
    def tearDownClass(cls):
        frappe.db.rollback()
        failures = []
        for label, purge in (
            ("revision review rows", lambda: frappe.db.delete(_REVIEW_ROW, {"boq": cls.rev})),
            ("revision boq", lambda: purge_boq(cls.rev)),
        ):
            try:
                purge()
                frappe.db.commit()
            except Exception as exc:  # noqa: BLE001 -- reported below, never swallowed
                frappe.db.rollback()
                failures.append(f"{label}: {exc!r}")
        super().tearDownClass()
        if failures:
            raise AssertionError(f"clean-up of {cls.rev} left records: {failures}")

    def _original_parent_row(self, excel_row):
        parent = self.original[excel_row].parent_node
        return next((n for n, node in self.original.items() if node.name == parent), None)

    def test_the_original_placed_its_merged_rows_otherwise(self):
        for excel_row, (row_class, _, parent) in self.RETYPED.items():
            self.assertEqual((self.original[excel_row].row_class, self._original_parent_row(excel_row)),
                             (row_class, parent))

    def test_the_carry_leaves_each_merged_rows_note_and_top_row_parent(self):
        rows = _review_rows(self.rev)
        for excel_row, top in _MERGED.items():
            with self.subTest(row=excel_row):
                self.assertEqual(rows[excel_row].classification, "note")
                self.assertEqual(_parent_excel_row(rows, rows[excel_row]), top)

    def test_rows_that_are_not_merged_still_carry(self):
        rows = _review_rows(self.rev)
        self.assertEqual(rows[6].revision_carry_status, "Copied")
        self.assertEqual(rows[6].classification, self.original[6].row_class)

    def test_a_row_whose_original_parent_is_now_merged_is_not_hung_under_it(self):
        # Row 9 sat under row 8 in the original; row 8 is a merged Note in the revision, so row 9's
        # place is no longer the original's: the parse's answer stands and the row needs review.
        rows = _review_rows(self.rev)
        self.assertEqual(_parent_excel_row(rows, rows[9]), 5)
        self.assertEqual(rows[9].classification, "line_item")
        self.assertEqual((rows[9].revision_carry_status, rows[9].revision_review_reason),
                         ("Needs Review", "parent_not_carried"))


class TestOldCommittedBoqsKeepTheirTypes(_RetypedBeforeTheRule):
    """A BoQ committed before #1788, then marked by the merged-rows job (#1790)."""

    def _types(self):
        return {
            n.source_row_number: (n.row_class, n.node_type, n.parent_node) for n in frappe.get_all(
                "BOQ Nodes", filters={"boq": self.boq_name, "is_current": 1},
                fields=["source_row_number", "row_class", "node_type", "parent_node"])
        }

    def test_the_merged_rows_job_changes_no_row_type_or_parent(self):
        before = self._types()
        self.assertEqual(before[8][:2], ("preamble", "Preamble"))
        self._run()
        self.assertEqual(self._types(), before)
