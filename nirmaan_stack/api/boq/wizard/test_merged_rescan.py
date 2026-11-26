"""Re-scan merges (spec #1773, ticket #1778): a committed sheet seeded the old way.

The shared fixture workbook `synthetic_merged_items.xlsx` (layout in
services/boq_parser/tests/fixtures/merged_items.py) is parsed with the merged-row rule switched
off, as every BoQ committed before #1774 was, and committed: its merged rows are unmarked and
carry the qty, rate and amount copied down from their merge's top. Each class then stores values
on some rows through the layers' own writes, and drives the plan and the write. Expected values
are read off the workbook's layout and the values the test stored, never from a run of the code.
"""
import json
from unittest.mock import patch

import frappe

from nirmaan_stack.api.boq.wizard import bcs, commit_pipeline, pricing
from nirmaan_stack.api.boq.wizard.merged_rescan import apply_merged_rescan, get_merged_rescan_plan
from nirmaan_stack.api.boq.wizard.parse_run import _fetch_boq_file_to_tempfile
from nirmaan_stack.api.boq.wizard.pricing_lock import _LOCK_HELD_MARKER, acquire_or_refresh
from nirmaan_stack.api.boq.wizard.test_merged_rows import _ParsedFixture
from nirmaan_stack.services.boq_category import persist
from nirmaan_stack.services.boq_parser import reader
from nirmaan_stack.services.boq_parser.tests.fixtures import merged_items as fx

_MERGED = fx.MERGED_ROWS
_SHEET = fx.SHEET_NAME


def _as_the_browser_sends(rows) -> str:
    """The plan's rows as the dialog posts them back: JavaScript has one number type, so
    JSON.stringify writes a whole float (1.0) as 1."""
    def js(v):
        if isinstance(v, float) and v.is_integer():
            return int(v)
        if isinstance(v, dict):
            return {k: js(x) for k, x in v.items()}
        if isinstance(v, list):
            return [js(x) for x in v]
        return v
    return json.dumps(js(rows))


class _CommittedTheOldWay(_ParsedFixture):
    """The fixture parsed and committed with the merged-row rule off, then values stored on it."""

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
        cls.stored = cls._store_values()
        frappe.db.commit()

    @classmethod
    def _node_name(cls, excel_row):
        return frappe.db.get_value(
            "BOQ Nodes", {"boq": cls.boq_name, "source_row_number": excel_row, "is_current": 1}, "name"
        )

    @classmethod
    def _store_values(cls) -> dict:
        """Values on merged rows 8 and 16, and on top row 7 and plain row 12 (which must survive).
        Returns {(excel_row, layer): record name} for what was stored."""
        b, s, cv = cls.boq_name, _SHEET, cls.cv
        stored = {}
        for row, rate in ((8, 95000.0), (7, 98000.0)):
            stored[(row, "rate")] = pricing._write_cell_price_record(
                cls._node_name(row), b, s, row, "E", cv, rate, None, "combined", "seeded"
            )["name"]
        bcs.set_bcs_enabled(boq_name=b, sheet_name=s, committed_version=cv, enabled=1)
        stored[(8, "bcs")] = bcs.save_row_bcs_rates(
            boq_name=b, sheet_name=s, excel_row=8, committed_version=cv, supply_rate=500, install_rate=0
        )["name"]
        persist.write_row_categories(b, s, cv, "HVAC", [{"excel_row": 8, "final_category_id": "AHU"}])
        stored[(8, "category")] = persist._current_names(b, s, 8, cv, "HVAC")[0]
        for row in (8, 7, 12):
            stored[(row, "remark")] = pricing.save_row_remark(
                boq_name=b, sheet_name=s, excel_row=row, committed_version=cv, remark=f"remark on {row}"
            )["name"]
        for row in (8, 16):
            stored[(row, "color")] = pricing.save_cell_color(
                boq_name=b, sheet_name=s, excel_row=row, col_letter="E", committed_version=cv, color="yellow"
            )["name"]
        stored[(8, "dismissal")] = pricing.save_cell_dismissal(
            boq_name=b, sheet_name=s, excel_row=8, committed_version=cv, flag_kind="needs_rate", dismissed=1
        )["name"]
        stored[(8, "choice")] = pricing.save_cell_reconciliation_choice(
            boq_name=b, sheet_name=s, excel_row=8, col_letter="F", committed_version=cv,
            choice="keep_document",
        )["name"]
        return stored

    def _plan(self):
        return get_merged_rescan_plan(boq_name=self.boq_name, sheet_name=_SHEET)

    @staticmethod
    def _values(plan, excel_row):
        row = next(r for r in plan["rows"] if r["excel_row"] == excel_row)
        return {(v["layer"], v["field"]): v["value"] for v in row["values"]}

    def _nodes(self):
        return {
            n.source_row_number: n for n in frappe.get_all(
                "BOQ Nodes", filters={"boq": self.boq_name, "is_current": 1},
                fields=["name", "source_row_number", "merged_into_row", "qty", "combined_rate",
                        "total_amount"],
            )
        }

    def _current(self, doctype, excel_row):
        return frappe.get_all(doctype, filters={"boq": self.boq_name, "excel_row": excel_row,
                                                "committed_version": self.cv, "is_current": 1},
                              pluck="name")


class TestTheRescanPlan(_CommittedTheOldWay):
    """The plan, and every refusal: none of these tests may change a stored value."""

    def test_the_plan_lists_exactly_the_merged_rows_and_their_tops(self):
        plan = self._plan()
        self.assertEqual(plan["committed_version"], self.cv)
        self.assertEqual({r["excel_row"]: r["merged_into_row"] for r in plan["rows"]}, _MERGED)
        self.assertEqual(plan["row_count"], len(_MERGED))

    def test_the_plan_lists_the_copied_cells_and_every_stored_value_on_a_merged_row(self):
        values = self._values(self._plan(), 8)
        self.assertEqual(values, {
            # Copied down from top row 7 by the old parse: Qty 1, Rate 100000, Amount 100000.
            ("node", "qty"): 1,
            ("node", "combined_rate"): 100000,
            ("node", "total_amount"): 100000,
            # Stored by this test through each layer's own write.
            ("rate", "E"): 95000,
            ("bcs", "rates"): {"supply_rate": 500},
            ("category", "HVAC"): "AHU",
            ("remark", "remark"): "remark on 8",
            ("color", "E"): "yellow",
            ("dismissal", "needs_rate"): "dismissed",
            ("choice", "F"): "keep_document",
        })

    def test_each_listed_value_names_the_record_it_will_supersede(self):
        row = next(r for r in self._plan()["rows"] if r["excel_row"] == 8)
        by_layer = {v["layer"]: v["record"] for v in row["values"] if v["layer"] not in ("node", "node_area")}
        self.assertEqual(by_layer, {layer: self.stored[(8, layer)] for layer in
                                    ("rate", "bcs", "category", "remark", "color", "dismissal", "choice")})

    def test_the_count_is_every_value_on_every_listed_row(self):
        plan = self._plan()
        # Row 8: 3 copied cells + 7 stored. Rows 10 and 11: 3 copied cells each (from top row 9).
        # Row 16: the per-area Qty copied from row 15, plus the stored colour.
        self.assertEqual(len(self._values(plan, 10)), 3)
        self.assertEqual(len(self._values(plan, 11)), 3)
        self.assertEqual(self._values(plan, 16)[("color", "E")], "yellow")
        self.assertEqual(self._values(plan, 16)[("node_area", "qty")], 6)
        self.assertEqual(plan["value_count"], sum(len(r["values"]) for r in plan["rows"]))

    def test_a_top_row_and_a_plain_row_are_not_listed(self):
        listed = {r["excel_row"] for r in self._plan()["rows"]}
        self.assertFalse({7, 9, 12, 13, 14, 15} & listed)

    def test_nothing_changes_until_the_user_confirms(self):
        self._plan()
        frappe.db.rollback()  # read what is committed, not this transaction's view
        nodes = self._nodes()
        self.assertEqual({r: nodes[r].merged_into_row for r in _MERGED}, {r: 0 for r in _MERGED})
        self.assertEqual(nodes[8].combined_rate, 100000)
        for layer, doctype in (("rate", "BoQ Cell Pricing"), ("remark", "BoQ Cell Remark"),
                               ("color", "BoQ Cell Color"), ("bcs", "BoQ Row BCS Rate")):
            self.assertEqual(self._current(doctype, 8), [self.stored[(8, layer)]])


class TestTheRescanWrite(_CommittedTheOldWay):
    """The user confirms the plan once, in setUpClass; each test reads what the write left."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        plan = get_merged_rescan_plan(boq_name=cls.boq_name, sheet_name=_SHEET)
        cls.result = apply_merged_rescan(boq_name=cls.boq_name, sheet_name=_SHEET,
                                         committed_version=plan["committed_version"],
                                         rows=_as_the_browser_sends(plan["rows"]))

    def test_the_rows_are_marked_with_their_top_row(self):
        self.assertEqual(self.result["rows_marked"], len(_MERGED))
        for excel_row, top in _MERGED.items():
            self.assertEqual(persist.node_merged_into_row(self._node_name(excel_row)), top)

    def test_their_copied_qty_rate_and_amount_are_blank(self):
        nodes = self._nodes()
        for excel_row in _MERGED:
            with self.subTest(row=excel_row):
                n = nodes[excel_row]
                self.assertFalse(n.qty)
                self.assertFalse(n.combined_rate)
                self.assertFalse(n.total_amount)
        area_qty = frappe.get_all("BOQ Node Qty By Area", filters={"parent": nodes[16].name}, pluck="qty")
        self.assertFalse(any(area_qty), "row 16's per-area qty copied from row 15")

    def test_the_listed_values_are_superseded_and_kept_as_history(self):
        for (excel_row, layer), name in self.stored.items():
            if excel_row not in _MERGED:
                continue
            doctype = {"rate": "BoQ Cell Pricing", "bcs": "BoQ Row BCS Rate",
                       "category": "BoQ Row Category", "remark": "BoQ Cell Remark",
                       "color": "BoQ Cell Color", "dismissal": "BoQ Cell Dismissal",
                       "choice": "BoQ Cell Reconciliation Choice"}[layer]
            with self.subTest(row=excel_row, layer=layer):
                self.assertEqual(self._current(doctype, excel_row), [], "still read as current")
                self.assertEqual(frappe.db.get_value(doctype, name, "is_current"), 0, "deleted, not superseded")
        self.assertEqual(pricing.get_sheet_remarks(boq_name=self.boq_name, sheet_name=_SHEET,
                                                   committed_version=self.cv)["remarks"].__len__(), 2)

    def test_the_top_rows_and_plain_rows_keep_everything(self):
        nodes = self._nodes()
        self.assertEqual((nodes[7].qty, nodes[7].combined_rate, nodes[7].total_amount), (1, 100000, 100000))
        self.assertEqual(self._current("BoQ Cell Pricing", 7), [self.stored[(7, "rate")]])
        self.assertEqual(self._current("BoQ Cell Remark", 7), [self.stored[(7, "remark")]])
        self.assertEqual(self._current("BoQ Cell Remark", 12), [self.stored[(12, "remark")]])
        for excel_row in (7, 9, 12, 13, 14, 15, 17):
            self.assertFalse(nodes[excel_row].merged_into_row)

    def test_a_second_run_finds_nothing_and_changes_nothing(self):
        plan = get_merged_rescan_plan(boq_name=self.boq_name, sheet_name=_SHEET)
        self.assertEqual((plan["rows"], plan["row_count"], plan["value_count"]), ([], 0, 0))
        modified_before = frappe.db.get_value("BOQ Nodes", self._node_name(8), "modified")
        again = apply_merged_rescan(boq_name=self.boq_name, sheet_name=_SHEET,
                                    committed_version=plan["committed_version"], rows="[]")
        self.assertEqual((again["rows_marked"], again["values_superseded"]), (0, 0))
        self.assertEqual(frappe.db.get_value("BOQ Nodes", self._node_name(8), "modified"), modified_before)


class TestTheRescanRefuses(_CommittedTheOldWay):
    """Every refusal leaves the sheet exactly as it was: rows unmarked, every value current."""

    def _apply(self, plan):
        return apply_merged_rescan(boq_name=self.boq_name, sheet_name=_SHEET,
                                   committed_version=plan["committed_version"],
                                   rows=frappe.as_json(plan["rows"]))

    def _assert_nothing_changed(self):
        frappe.db.rollback()
        nodes = self._nodes()
        self.assertEqual({r: nodes[r].merged_into_row for r in _MERGED}, {r: 0 for r in _MERGED})
        self.assertEqual(nodes[8].combined_rate, 100000)
        for layer, doctype in (("rate", "BoQ Cell Pricing"), ("bcs", "BoQ Row BCS Rate"),
                               ("category", "BoQ Row Category"), ("color", "BoQ Cell Color"),
                               ("dismissal", "BoQ Cell Dismissal"),
                               ("choice", "BoQ Cell Reconciliation Choice")):
            self.assertEqual(self._current(doctype, 8), [self.stored[(8, layer)]], layer)

    def test_a_value_changed_after_the_plan_makes_the_write_refuse(self):
        plan = self._plan()
        pricing.save_cell_color(boq_name=self.boq_name, sheet_name=_SHEET, excel_row=16, col_letter="E",
                                committed_version=self.cv, color="red")
        with self.assertRaisesRegex(frappe.ValidationError, "changed after the list was made"):
            self._apply(plan)
        self._assert_nothing_changed()

    def test_a_value_saved_again_unchanged_also_refuses(self):
        # Same text, new record: the comparison is on what the plan listed, not on a timestamp.
        plan = self._plan()
        pricing.save_row_remark(boq_name=self.boq_name, sheet_name=_SHEET, excel_row=8,
                                committed_version=self.cv, remark="remark on 8")
        self.stored[(8, "remark")] = self._current("BoQ Cell Remark", 8)[0]
        with self.assertRaisesRegex(frappe.ValidationError, "changed after the list was made"):
            self._apply(plan)
        self._assert_nothing_changed()

    def test_a_list_missing_a_value_refuses(self):
        plan = self._plan()
        plan["rows"][0]["values"].pop()
        with self.assertRaisesRegex(frappe.ValidationError, "changed after the list was made"):
            self._apply(plan)
        self._assert_nothing_changed()

    def test_a_pricing_lock_held_by_another_user_refuses(self):
        other = frappe.db.get_value("User", {"name": ["not in", [frappe.session.user, "Guest"]],
                                             "enabled": 1}, "name")
        self._release_lock()  # the values above were stored under this session's lock
        acquire_or_refresh(self.boq_name, _SHEET, self.cv, other, frappe.utils.now_datetime())
        frappe.db.commit()
        self.addCleanup(self._release_lock)
        with self.assertRaisesRegex(frappe.ValidationError, _LOCK_HELD_MARKER):
            self._apply(self._plan())
        self._assert_nothing_changed()

    def _release_lock(self):
        frappe.db.rollback()
        frappe.db.delete("BoQ Sheet Pricing Lock", {"boq": self.boq_name})
        frappe.db.commit()

    def test_frozen_categories_refuse_a_write_that_would_clear_one(self):
        sheet = frappe.db.get_value("BoQ Sheet", {"boq": self.boq_name, "is_current": 1}, "name")
        frappe.db.set_value("BoQ Sheet", sheet, "classification_frozen", 1, update_modified=False)
        frappe.db.commit()
        self.addCleanup(self._unfreeze, sheet)
        with self.assertRaisesRegex(frappe.ValidationError, "Unfreeze classification first"):
            self._apply(self._plan())
        self._assert_nothing_changed()

    def _unfreeze(self, sheet):
        frappe.db.rollback()
        frappe.db.set_value("BoQ Sheet", sheet, "classification_frozen", 0, update_modified=False)
        frappe.db.commit()

    def test_a_deliberately_locked_sheet_refuses(self):
        pricing.lock_sheet(boq_name=self.boq_name, sheet_name=_SHEET, committed_version=self.cv)
        self.addCleanup(self._unlock_sheet)
        with self.assertRaisesRegex(frappe.ValidationError, "locked"):
            self._apply(self._plan())
        self._assert_nothing_changed()

    def _unlock_sheet(self):
        frappe.db.rollback()
        pricing.unlock_sheet(boq_name=self.boq_name, sheet_name=_SHEET, committed_version=self.cv)

    def test_a_template_boq_has_no_workbook_and_is_refused_by_name(self):
        before = frappe.db.get_value("BOQs", self.boq_name, ["origin", "source_file_url"], as_dict=True)
        frappe.db.set_value("BOQs", self.boq_name, {"origin": "template", "source_file_url": None},
                            update_modified=False)
        frappe.db.commit()
        self.addCleanup(self._restore_origin, before)
        with self.assertRaisesRegex(frappe.ValidationError, "built from a template"):
            self._plan()

    def _restore_origin(self, before):
        frappe.db.rollback()
        frappe.db.set_value("BOQs", self.boq_name, dict(before), update_modified=False)
        frappe.db.commit()
