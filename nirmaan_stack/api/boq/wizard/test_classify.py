# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and Contributors
# See license.txt

"""Tests for the classifier endpoints + orchestrator + job plumbing (Classifier CL-1b).

Coverage matrix:
  ENGINES
    POS  Electrical + HVAC available (HV-9 flip, owner GO 2026-07-22); exactly two available;
         HVAC catalog returns its 17 categories.
    NEG  ELV present-but-unavailable; its catalog throws; start_classify on it throws.
  ORCHESTRATOR (DB seeded tree; STUBBED AI voter via ai_voter's injectable client -- no live API)
    POS  whole sheet classifies every eligible row; rows persist as current with routing filled.
    POS  a range spanning an ineligible spacer + a superseded row classifies only the eligible
         subset and reports honest N-of-M + a skipped_by_reason rollup (SILENT, no throw).
    POS  consensus (rule==AI, conf outside the weak window) -> Auto-accepted, final=consensus.
    NEG  AI disabled -> voter fails closed (no call) -> every row Needs review, blank final.
  START_CLASSIFY (mock frappe.enqueue -- no real queue)
    NEG  unavailable engine / bad range / uncommitted sheet -> throw.
    POS  happy path starts one background operation (kind boq_classify, timeout 600) and claims the marker.
  ENGINE OPERATIONS (#1666)  one background operation per engine, each ending in its own status record; an
          engine that fails first ends failed while the other finishes; progress in the engine's own record.
  WORKER  success -> returns the engine's summary + marker released; failure -> raises + marker released
          (never left stuck); a marker another operation holds is left alone.
  GET_SHEET_CATEGORIES  effective = human when set else final; only current-version rows.
  SET_ROW_CATEGORY  valid id writes + returns effective; unknown id -> throw; "" clears to machine.

AI settings are toggled per test via set_single_value; TestOrchestrator CAPTURES the site's original
enabled value in setUpClass and restores THAT in tearDownClass, because persist.write_row_categories
commits (so the toggle would otherwise leak). It must never restore a hardcoded constant: these tests
run against the live localhost site, so a hardcoded 0 silently turns the owner's AI toggle off -- and
set_single_value bypasses the doc lifecycle, so that flip is invisible in the Version log.
"""

import json
import uuid
from unittest import mock

import unittest

import frappe
from frappe.tests.utils import FrappeTestCase

from nirmaan_stack.api.background_ops import get_status
from nirmaan_stack.api.boq.wizard import classify
from nirmaan_stack.api.boq.wizard.classify import (
    _classify_worker,
    get_sheet_categories,
    get_sheet_categories_resolved,
    list_engines,
    set_row_category,
    start_classify,
)
from nirmaan_stack.api.boq.wizard import pricing  # G2d: re-classify clears the category-gate override
from nirmaan_stack.services import background_ops, operation_marker
from nirmaan_stack.services.boq_category import engines, orchestrator, persist
# Slice 1a: the resolution ladder was relocated classify -> persist (service layer). Import it
# under its former name so the existing TestResolveRowLadder cases exercise the SAME function.
from nirmaan_stack.services.boq_category.persist import resolve_row_ladder as _resolve_row_ladder
from nirmaan_stack.services.boq_category.runner import classify_line
from nirmaan_stack.api.boq.wizard.test_review_screen import _cleanup_project, _make_project
from nirmaan_stack.services.boq_fixture_teardown import fixture_boq_name, purge_boq, purge_docs
from nirmaan_stack.services.test_operation_marker import (
    held_in_queue, later, leave_stale_marker, never_queued, new_request, queue_call_fails,
)

_ROW_CATEGORY = "BoQ Row Category"
_AI_SETTINGS = "BOQ Upload Review AI Settings"


# ── Fake Anthropic client (mirrors the CL-1a AI voter test) ──────────────────────
class _Block:
    def __init__(self, text):
        self.text = text


class _Resp:
    def __init__(self, text):
        self.content = [_Block(text)]


class _FakeMessages:
    def __init__(self, responder):
        self._responder = responder
        self.calls = 0

    def create(self, **kwargs):
        self.calls += 1
        return self._responder(self.calls, kwargs)


class _FakeClient:
    def __init__(self, responder):
        self.messages = _FakeMessages(responder)


def _fake_ai(answers):
    """answers: {excel_row: (category_id, confidence)} -> a fake client returning them."""
    def responder(call, kwargs):
        arr = [
            {"id": rid, "category_id": cat, "confidence": conf, "brief_reason": "t"}
            for rid, (cat, conf) in answers.items()
        ]
        return _Resp(json.dumps(arr))

    return _FakeClient(responder)


# ── Seeding helpers ──────────────────────────────────────────────────────────────
def _new_boq(project_name, name):
    boq = frappe.new_doc("BOQs")
    boq.project = project_name
    boq.boq_name = name
    boq.tax_treatment = "Pre-tax"
    boq.insert(set_name=fixture_boq_name("CLASSIFY"), ignore_permissions=True)
    frappe.db.commit()
    return boq.name


def _new_sheet(boq, sheet_name, commit_version=1):
    bs = frappe.new_doc("BoQ Sheet")
    bs.boq = boq
    bs.sheet_name = sheet_name
    bs.sheet_order = 1
    bs.commit_version = commit_version
    bs.is_current = 1
    bs.insert(ignore_permissions=True)
    frappe.db.commit()
    return bs.name


def _node(boq, sheet_doc, node_type, src, parent, desc, sort,
          is_current=1, level=None, row_class=None, qty=None):
    n = frappe.new_doc("BOQ Nodes")
    n.boq = boq
    n.sheet = sheet_doc
    n.node_type = node_type
    n.source_row_number = src
    n.parent_node = parent
    n.description = desc
    n.sort_order = sort
    n.commit_version = 1
    n.is_current = is_current
    if level is not None:
        n.level = level
    elif node_type == "Preamble":
        n.level = 0
    if node_type == "Line Item":
        n.qty = 0 if qty is None else qty
    if row_class is not None:
        n.row_class = row_class
    n.insert(ignore_permissions=True)
    return n.name


def _cat_row(excel_row, **kw):
    base = {
        "excel_row": excel_row,
        "rule_category_id": "earthing",
        "rule_band": "HIGH",
        "rule_score": 0.9,
        "ai_category_id": "earthing",
        "ai_confidence": 0.9,
        "final_category_id": "earthing",
        "routing": "Auto-accepted",
        "routing_reason": "consensus -- earthing",
        "description": "committed line",
        "rules_version": "",
        "prompt_version": "v1.3",
        "model": "claude-opus-4-8",
    }
    base.update(kw)
    return base


# ── ENGINES ──────────────────────────────────────────────────────────────────────
class TestEngines(FrappeTestCase):
    def test_registry_shape_and_availability(self):
        listed = list_engines()
        for e in listed:
            for k in ("id", "label", "discipline", "available"):
                self.assertIn(k, e)
        by_disc = {e["discipline"]: e for e in listed}
        # HV-9 (owner GO 2026-07-22): HVAC is LIVE. Electrical + HVAC available; ELV still not.
        self.assertTrue(by_disc["Electrical"]["available"])
        self.assertTrue(by_disc["HVAC"]["available"])
        self.assertFalse(by_disc["ELV"]["available"])

    def test_exactly_two_engines_available(self):
        """HV-9 guard: the flip enables HVAC and NOTHING else -- ELV must stay disabled."""
        listed = list_engines()
        avail = sorted(e["discipline"] for e in listed if e["available"])
        self.assertEqual(avail, ["Electrical", "HVAC"])
        self.assertEqual(len(listed), 3)  # ELV still LISTED, just unavailable

    def test_elv_remains_present_but_unavailable(self):
        """THE NEGATIVE: an engine listed without a shipped ruleset stays gated."""
        elv = engines.get_engine_by_discipline("ELV")
        self.assertIsNotNone(elv)
        self.assertFalse(elv["available"])
        self.assertFalse(engines.is_discipline_available("ELV"))

    def test_is_discipline_available(self):
        self.assertTrue(engines.is_discipline_available("Electrical"))
        self.assertTrue(engines.is_discipline_available("HVAC"))
        self.assertFalse(engines.is_discipline_available("ELV"))
        self.assertFalse(engines.is_discipline_available("Nonexistent"))

    def test_category_catalog(self):
        from nirmaan_stack.api.boq.wizard.classify import get_category_catalog

        cat = get_category_catalog("Electrical")
        self.assertEqual(cat["discipline"], "Electrical")
        ids = {c["id"] for c in cat["categories"]}
        self.assertIn("db_switchgear", ids)
        # every category carries a non-empty display label (id fallback ensures this)
        self.assertTrue(cat["categories"] and all(c["label"] for c in cat["categories"]))
        # HV-9: HVAC is live, so it now HAS a catalog -- the picker's 17 categories.
        hv = get_category_catalog("HVAC")
        self.assertEqual(hv["discipline"], "HVAC")
        self.assertEqual(len(hv["categories"]), 17)
        self.assertIn("hvac_raceway", {c["id"] for c in hv["categories"]})
        self.assertTrue(all(c["label"] for c in hv["categories"]))
        # an unavailable engine still has no catalog -> throws (ELV is now the exemplar)
        with self.assertRaises(frappe.ValidationError):
            get_category_catalog("ELV")


# ── ORCHESTRATOR ─────────────────────────────────────────────────────────────────
class TestOrchestrator(FrappeTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # The SITE's real AI toggle, captured so tearDownClass restores THIS value (never a constant).
        cls._orig_ai_enabled = frappe.db.get_single_value(_AI_SETTINGS, "enabled")
        cls.project = _make_project()
        cls.boq = _new_boq(cls.project.name, "Orchestrator BoQ")
        cls.sheet = "OrchFix "  # VERBATIM trailing space (#152)
        sd = _new_sheet(cls.boq, cls.sheet)
        p = _node(cls.boq, sd, "Preamble", 10, None, "SECTION", 1, level=0)
        _node(cls.boq, sd, "Line Item", 11, p, "zzz nonsense qqq", 2)  # rule abstains
        _node(cls.boq, sd, "Line Item", 12, p, "supply and fixing of 25x3mm gi earth strip", 3)
        _node(cls.boq, sd, "Other", 13, p, "", 4, row_class="spacer")  # skipped: layout
        _node(cls.boq, sd, "Line Item", 14, p, "stale item", 5, is_current=0)  # skipped: superseded
        frappe.db.commit()

    @classmethod
    def tearDownClass(cls):
        # Restore the ORIGINAL captured value -- never a hardcoded constant (persist commits leak it).
        frappe.db.set_single_value(_AI_SETTINGS, "enabled", cls._orig_ai_enabled)
        frappe.db.delete(_ROW_CATEGORY, {"boq": cls.boq})
        purge_docs("BOQ Nodes", {"boq": cls.boq})
        purge_docs("BoQ Sheet", {"boq": cls.boq})
        frappe.db.commit()
        purge_boq(cls.boq)
        _cleanup_project(cls.project.name)
        super().tearDownClass()

    def test_whole_sheet_all_ai_blank_needs_review(self):
        frappe.db.set_single_value(_AI_SETTINGS, "enabled", 1)
        client = _fake_ai({10: ("", 0.0), 11: ("", 0.0), 12: ("", 0.0)})
        summary = orchestrator.classify_sheet_rows(self.boq, self.sheet, "Electrical", ai_client=client)
        # eligible = Preamble(10) + LI1(11) + LI2(12) = 3
        self.assertEqual(summary["eligible_classified"], 3)
        self.assertEqual(summary["needs_review"], 3)  # AI blank -> never consensus
        self.assertEqual(summary["auto_accepted"], 0)
        self.assertEqual(summary["ai_status"], "ran")  # enabled + client -> the voter ran
        cats = frappe.get_all(
            _ROW_CATEGORY, filters={"boq": self.boq, "is_current": 1},
            fields=["routing", "final_category_id"],
        )
        self.assertEqual(len(cats), 3)
        self.assertTrue(all(c["routing"] == "Needs review" for c in cats))
        self.assertTrue(all((c["final_category_id"] or "") == "" for c in cats))

    def test_range_skip_rollup(self):
        frappe.db.set_single_value(_AI_SETTINGS, "enabled", 1)
        client = _fake_ai({11: ("", 0.0), 12: ("", 0.0)})
        summary = orchestrator.classify_sheet_rows(
            self.boq, self.sheet, "Electrical", row_filter=(11, 14), ai_client=client
        )
        self.assertEqual(summary["eligible_classified"], 2)  # LI1 + LI2
        self.assertEqual(summary["total_in_range"], 4)  # 11,12,13,14 (honest M)
        self.assertEqual(summary["skipped_total"], 2)
        self.assertEqual(summary["skipped_by_reason"], {"layout": 1, "superseded": 1})

    def test_consensus_auto_accepts(self):
        frappe.db.set_single_value(_AI_SETTINGS, "enabled", 1)
        # Discover the rule verdict for LI2 with the SAME feed the orchestrator builds (ancestor P).
        rule = classify_line(
            "supply and fixing of 25x3mm gi earth strip",
            ["OrchFix ", "SECTION"], [], discipline="Electrical",
            ancestor_headers=["OrchFix ", "SECTION"],
        )
        self.assertTrue(rule["category_id"], "precondition: LI2 must classify to a non-blank category")
        # Echo the rule category at 0.99 (outside the weak window even if LOW band) -> Auto-accepted.
        client = _fake_ai({11: ("", 0.0), 12: (rule["category_id"], 0.99)})
        summary = orchestrator.classify_sheet_rows(
            self.boq, self.sheet, "Electrical", row_filter=(11, 12), ai_client=client
        )
        self.assertEqual(summary["eligible_classified"], 2)
        self.assertEqual(summary["auto_accepted"], 1)
        self.assertEqual(summary["needs_review"], 1)
        li2 = frappe.get_all(
            _ROW_CATEGORY, filters={"boq": self.boq, "excel_row": 12, "is_current": 1},
            fields=["routing", "final_category_id"],
        )[0]
        self.assertEqual(li2["routing"], "Auto-accepted")
        self.assertEqual(li2["final_category_id"], rule["category_id"])

    def test_ai_disabled_fails_closed(self):
        frappe.db.set_single_value(_AI_SETTINGS, "enabled", 0)
        client = _fake_ai({11: ("panels", 0.9), 12: ("panels", 0.9)})  # used only if enabled
        summary = orchestrator.classify_sheet_rows(
            self.boq, self.sheet, "Electrical", row_filter=(11, 12), ai_client=client
        )
        self.assertEqual(summary["eligible_classified"], 2)
        self.assertEqual(summary["needs_review"], 2)
        self.assertEqual(summary["auto_accepted"], 0)
        self.assertEqual(client.messages.calls, 0, "disabled -> no AI call attempted")
        self.assertEqual(summary["ai_status"], "disabled")  # surfaced so the UI can say "AI was off"

    def test_ai_off_falls_back_to_rule_category_all_review(self):
        # AI-off fail-safe (Option A): with AI DISABLED, the voter fails closed (blank vote per
        # row). Instead of route_r3d blanking the rule category as a one-sided disagreement, the
        # orchestrator adopts the RULE category as the effective category and flags EVERY row for
        # review. Row 12 has a real rule category (earth strip); row 11 abstains -> stays blank.
        frappe.db.set_single_value(_AI_SETTINGS, "enabled", 0)
        client = _fake_ai({11: ("panels", 0.9), 12: ("panels", 0.9)})  # ignored -- AI off, no call
        summary = orchestrator.classify_sheet_rows(
            self.boq, self.sheet, "Electrical", row_filter=(11, 12), ai_client=client
        )
        self.assertEqual(summary["ai_status"], "disabled")
        self.assertEqual(summary["eligible_classified"], 2)  # LI1(11) + LI2(12)
        self.assertEqual(summary["needs_review"], 2)  # EVERY row flagged
        self.assertEqual(summary["auto_accepted"], 0)
        self.assertEqual(client.messages.calls, 0, "disabled -> no AI call attempted")
        rows = {
            c["excel_row"]: c
            for c in frappe.get_all(
                _ROW_CATEGORY, filters={"boq": self.boq, "is_current": 1},
                fields=["excel_row", "routing", "final_category_id", "rule_category_id"],
            )
        }
        # POS: rule produced a category (row 12) -> effective final == that rule category, review.
        self.assertTrue(rows[12]["rule_category_id"], "precondition: LI2 must classify non-blank")
        self.assertEqual(rows[12]["final_category_id"], rows[12]["rule_category_id"])
        self.assertEqual(rows[12]["routing"], "Needs review")
        # NEG/edge: rule abstained (row 11) -> effective final stays honestly BLANK, still review.
        self.assertEqual((rows[11]["rule_category_id"] or ""), "", "precondition: LI1 rule abstains")
        self.assertEqual((rows[11]["final_category_id"] or ""), "")
        self.assertEqual(rows[11]["routing"], "Needs review")

    def test_ai_on_consensus_unaffected_by_ai_off_override(self):
        # Regression: the AI-off override must NOT leak into the AI-on path. A real consensus
        # (rule==AI, conf 0.99) still Auto-accepts with route_r3d's final category.
        frappe.db.set_single_value(_AI_SETTINGS, "enabled", 1)
        rule = classify_line(
            "supply and fixing of 25x3mm gi earth strip",
            ["OrchFix ", "SECTION"], [], discipline="Electrical",
            ancestor_headers=["OrchFix ", "SECTION"],
        )
        self.assertTrue(rule["category_id"], "precondition: LI2 must classify to a non-blank category")
        client = _fake_ai({11: ("", 0.0), 12: (rule["category_id"], 0.99)})
        summary = orchestrator.classify_sheet_rows(
            self.boq, self.sheet, "Electrical", row_filter=(11, 12), ai_client=client
        )
        self.assertEqual(summary["ai_status"], "ran")
        self.assertEqual(summary["auto_accepted"], 1)  # consensus row still auto-accepts
        self.assertEqual(summary["needs_review"], 1)
        li2 = frappe.get_all(
            _ROW_CATEGORY, filters={"boq": self.boq, "excel_row": 12, "is_current": 1},
            fields=["routing", "final_category_id"],
        )[0]
        self.assertEqual(li2["routing"], "Auto-accepted")
        self.assertEqual(li2["final_category_id"], rule["category_id"])

    def test_ai_on_one_blank_disagreement_still_blanks_final(self):
        # Regression: with AI ON, a rule=category / AI=blank row is route_r3d's one-sided
        # disagreement -> Needs review with a BLANK final (the pre-fix behaviour that is CORRECT
        # when AI actually ran). Proves the override fires ONLY when the voter did not run.
        frappe.db.set_single_value(_AI_SETTINGS, "enabled", 1)
        client = _fake_ai({11: ("", 0.0), 12: ("", 0.0)})  # AI runs but abstains on every row
        summary = orchestrator.classify_sheet_rows(
            self.boq, self.sheet, "Electrical", row_filter=(11, 12), ai_client=client
        )
        self.assertEqual(summary["ai_status"], "ran")
        self.assertEqual(summary["needs_review"], 2)
        self.assertEqual(summary["auto_accepted"], 0)
        li2 = frappe.get_all(
            _ROW_CATEGORY, filters={"boq": self.boq, "excel_row": 12, "is_current": 1},
            fields=["routing", "final_category_id", "rule_category_id"],
        )[0]
        self.assertEqual(li2["routing"], "Needs review")
        # AI ran -> route_r3d blanks the disagreement; the rule category is NOT adopted as final.
        self.assertTrue(li2["rule_category_id"], "precondition: LI2 rule non-blank")
        self.assertEqual((li2["final_category_id"] or ""), "")

    def test_progress_cb_monotonic_per_batch(self):
        # Force multiple 20-row slices on the 3-eligible-row fixture by patching the batch size
        # to 2 (test-only; production stays 20). progress_cb must receive a monotonic
        # non-decreasing `done`, capped at total, ending exactly at (total, total).
        frappe.db.set_single_value(_AI_SETTINGS, "enabled", 1)
        client = _fake_ai({10: ("", 0.0), 11: ("", 0.0), 12: ("", 0.0)})
        calls = []
        with mock.patch("nirmaan_stack.services.boq_category.orchestrator._AI_BATCH", 2):
            summary = orchestrator.classify_sheet_rows(
                self.boq, self.sheet, "Electrical",
                progress_cb=lambda done, total: calls.append((done, total)),
                ai_client=client,
            )
        self.assertEqual(summary["eligible_classified"], 3)
        self.assertTrue(calls, "progress_cb fired")
        dones = [d for d, _ in calls]
        self.assertEqual(dones, sorted(dones), "done is monotonic non-decreasing")
        self.assertTrue(all(t == 3 for _, t in calls), "total == eligible count")
        self.assertLessEqual(max(dones), 3, "done never exceeds total")
        self.assertEqual(calls[-1], (3, 3), "final progress is total-of-total")


# ── START_CLASSIFY ───────────────────────────────────────────────────────────────
class TestStartClassify(FrappeTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.project = _make_project()
        cls.boq = _new_boq(cls.project.name, "Start Classify BoQ")
        cls.sheet = "StartFix "
        _new_sheet(cls.boq, cls.sheet)

    @classmethod
    def tearDownClass(cls):
        frappe.cache().delete_value(classify._marker_key(cls.boq, cls.sheet, "Electrical"))
        purge_docs("BoQ Sheet", {"boq": cls.boq})
        frappe.db.commit()
        purge_boq(cls.boq)
        _cleanup_project(cls.project.name)
        super().tearDownClass()

    def test_unavailable_engine_throws(self):
        """HV-9: HVAC is live, so ELV is now the unavailable exemplar for this gate."""
        with self.assertRaises(frappe.ValidationError):
            start_classify(boq=self.boq, sheet_name=self.sheet, discipline="ELV", scope={"mode": "sheet"})

    def test_bad_range_throws(self):
        with self.assertRaises(frappe.ValidationError):
            start_classify(
                boq=self.boq, sheet_name=self.sheet, discipline="Electrical",
                scope={"mode": "range", "start": 20, "end": 10},
            )

    def test_uncommitted_sheet_throws(self):
        with self.assertRaises(frappe.ValidationError):
            start_classify(
                boq=self.boq, sheet_name="No Such Sheet", discipline="Electrical", scope={"mode": "sheet"}
            )

    def test_happy_path_starts_an_operation_and_marks(self):
        op_id = str(uuid.uuid4())
        with mock.patch("frappe.enqueue") as enq:
            res = start_classify(
                boq=self.boq, sheet_name=self.sheet, discipline="Electrical", scope={"mode": "sheet"}, op_id=op_id
            )
            frappe.db.commit()  # the request's own commit, which queues the operation
        self.assertEqual((res["op_id"], res["kind"], res["state"]), (op_id, "boq_classify", "queued"))
        enq.assert_called_once()
        kwargs = enq.call_args.kwargs
        self.assertTrue(kwargs["work"].endswith("classify._classify_worker"))
        self.assertEqual((kwargs["queue"], kwargs["timeout"], kwargs["job_id"]), ("long", 600, op_id))
        self.assertEqual(kwargs["work_kwargs"]["discipline"], "Electrical")
        new_request()
        self.assertEqual(classify._get_marker(self.boq, self.sheet, "Electrical")["job_id"], op_id)
        frappe.cache().delete_value(classify._marker_key(self.boq, self.sheet, "Electrical"))


# ── EACH ENGINE IS ITS OWN BACKGROUND OPERATION (#1666) ──────────────────────────
class TestClassifyEnginesAsBackgroundOperations(FrappeTestCase):
    """A Classify click starts one background operation per engine (ADR 0047). Each engine ends in its own status
    record, which its owner reads with `api/background_ops.get_status`, so an engine that fails never hides behind
    another that finishes. The queue is faked (`frappe.enqueue` records each operation) and the test runs the
    queued wrapper itself, as a worker would; the orchestrator is the other edge faked."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.project = _make_project()
        cls.boq = _new_boq(cls.project.name, "Engine Operations BoQ")
        cls.sheet = "EngineOpsFix "  # VERBATIM trailing space (#152)
        _new_sheet(cls.boq, cls.sheet)

    @classmethod
    def tearDownClass(cls):
        # Roll back first (a test that ended on a database error leaves the transaction aborted), then each scope in
        # its own try, committed on its own, a failure reported and the other scopes still cleaned (CODING_STANDARDS
        # § Writing tests).
        frappe.db.rollback()
        for label, purge in (
            ("BoQ Sheet", lambda: purge_docs("BoQ Sheet", {"boq": cls.boq})),
            ("BOQs", lambda: purge_boq(cls.boq)),
            ("Projects", lambda: _cleanup_project(cls.project.name)),
        ):
            try:
                purge()
                frappe.db.commit()
            except Exception as e:  # noqa: BLE001 -- report, keep cleaning the other scopes
                frappe.db.rollback()
                print(f"cleanup of {label} failed: {e}")
        super().tearDownClass()

    def setUp(self):
        frappe.set_user("Administrator")

    def tearDown(self):
        frappe.set_user("Administrator")
        for engine in ("Electrical", "HVAC"):
            frappe.cache().delete_value(classify._marker_key(self.boq, self.sheet, engine))
        new_request()

    def _click(self, engines=("Electrical", "HVAC")):
        """One Classify click: `start_classify` once per engine, each with its own browser-made id, as the page
        does. Returns ({engine: op_id}, the operations queued)."""
        op_ids, queued = {}, []
        with mock.patch.object(frappe, "enqueue", side_effect=lambda method, **kw: queued.append(kw)):
            for engine in engines:
                new_request()
                op_ids[engine] = str(uuid.uuid4())
                start_classify(boq=self.boq, sheet_name=self.sheet, discipline=engine,
                               scope={"mode": "sheet"}, op_id=op_ids[engine])
                frappe.db.commit()  # the request's own commit, which queues the operation
        return op_ids, queued

    def _work_off(self, queued, summaries):
        """Run each queued operation as a worker does. `summaries[engine]` is what the orchestrator returns for
        that engine, or an exception it raises."""

        def orchestrate(boq, sheet_name, discipline, **kwargs):
            outcome = summaries[discipline]
            if isinstance(outcome, Exception):
                raise outcome
            return outcome

        with mock.patch.object(orchestrator, "classify_sheet_rows", side_effect=orchestrate), \
                mock.patch("frappe.log_error"):
            for job in queued:
                frappe.set_user("Guest")
                background_ops.run(op_id=job["op_id"], work=job["work"], work_kwargs=job["work_kwargs"])
        frappe.set_user("Administrator")

    _SUMMARY = {
        "total_in_range": 4, "eligible_classified": 3, "needs_review": 1, "auto_accepted": 3,
        "skipped_total": 0, "skipped_by_reason": {}, "committed_version": 1, "sheet_warnings": [],
        "ai_status": "ran",
    }

    def test_a_click_with_two_engines_starts_one_operation_per_engine(self):
        op_ids, queued = self._click()
        self.assertEqual(len(queued), 2, "a two-engine click queues one operation per engine")
        for engine, op_id in op_ids.items():
            status = get_status(op_id=op_id)
            self.assertEqual((status["kind"], status["state"]), ("boq_classify", "queued"), engine)

    def test_an_engine_that_fails_first_ends_failed_in_its_own_record(self):
        op_ids, queued = self._click()
        electrical_first = sorted(queued, key=lambda job: job["work_kwargs"]["discipline"] != "Electrical")
        self._work_off(electrical_first, {"Electrical": RuntimeError("boom"), "HVAC": self._SUMMARY})

        electrical, hvac = get_status(op_id=op_ids["Electrical"]), get_status(op_id=op_ids["HVAC"])
        self.assertEqual(electrical["state"], "failed")
        self.assertTrue(electrical["error"])
        self.assertEqual(hvac["state"], "finished", hvac.get("error"))
        self.assertEqual((hvac["result"]["status"], hvac["result"]["discipline"]), ("success", "HVAC"))
        self.assertEqual(hvac["result"]["eligible_classified"], 3)

    def test_a_finished_engine_frees_its_sheet_for_the_next_click(self):
        op_ids, queued = self._click(engines=("Electrical",))
        self._work_off(queued, {"Electrical": self._SUMMARY})
        self.assertEqual(get_status(op_id=op_ids["Electrical"])["state"], "finished")

        again, _ = self._click(engines=("Electrical",))
        self.assertEqual(get_status(op_id=again["Electrical"])["state"], "queued")

    def test_a_second_start_while_the_first_waits_in_the_queue_is_refused(self):
        self._click(engines=("Electrical",))
        with self.assertRaises(frappe.ValidationError):
            self._click(engines=("Electrical",))

    def test_the_same_users_repeat_of_one_id_returns_the_existing_operation(self):
        op_ids, queued = self._click(engines=("Electrical",))
        new_request()
        with mock.patch.object(frappe, "enqueue") as enqueue:
            again = start_classify(boq=self.boq, sheet_name=self.sheet, discipline="Electrical",
                                   scope={"mode": "sheet"}, op_id=op_ids["Electrical"])
            frappe.db.commit()
        self.assertEqual((again["op_id"], again["state"]), (op_ids["Electrical"], "queued"))
        enqueue.assert_not_called()

    def test_progress_is_in_the_engines_own_record(self):
        op_ids, queued = self._click(engines=("Electrical",))
        seen = []

        def orchestrate(boq, sheet_name, discipline, progress_cb=None, **kwargs):
            progress_cb(20, 57)
            seen.append(background_ops.status(op_ids["Electrical"])["progress"])
            return self._SUMMARY

        with mock.patch.object(orchestrator, "classify_sheet_rows", side_effect=orchestrate):
            job = queued[0]
            background_ops.run(op_id=job["op_id"], work=job["work"], work_kwargs=job["work_kwargs"])
        self.assertEqual(seen[0]["detail"], {"done": 20, "total": 57})


# ── "ALREADY RUNNING?" COUNTS FROM THE START OF RUNNING (#1660) ──────────────────
class TestClassifyAlreadyRunning(FrappeTestCase):
    """The marker is claimed (set only when absent) before the run is queued; a run waiting in the queue is never
    judged stale; a run whose worker never starts is still healed."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.project = _make_project()
        cls.boq = _new_boq(cls.project.name, "Already Running Classify BoQ")
        cls.sheet = "RunFix "
        _new_sheet(cls.boq, cls.sheet)

    @classmethod
    def tearDownClass(cls):
        purge_docs("BoQ Sheet", {"boq": cls.boq})
        frappe.db.commit()
        purge_boq(cls.boq)
        _cleanup_project(cls.project.name)
        super().tearDownClass()

    def tearDown(self):
        frappe.cache().delete_value(classify._marker_key(self.boq, self.sheet, "Electrical"))
        new_request()

    def _start(self):
        """One start request: start_classify, then the request's own commit (which queues the operation)."""
        new_request()
        reply = start_classify(boq=self.boq, sheet_name=self.sheet, discipline="Electrical",
                               scope={"mode": "sheet"}, op_id=str(uuid.uuid4()))
        frappe.db.commit()
        return reply

    def _refused(self):
        """Is a further start refused as already running?"""
        try:
            self._start()
        except frappe.ValidationError:
            return True
        return False

    def test_a_second_start_that_also_read_no_marker_is_refused(self):
        second = []
        real_get = classify._get_marker

        def first_reads_then_second_runs(*args):
            seen = real_get(*args)
            if not second:
                second.append(None)
                saved = frappe.local.cache
                second[0] = self._start()
                frappe.local.cache = saved
            return seen

        with held_in_queue() as jobs, \
                mock.patch.object(classify, "_get_marker", side_effect=first_reads_then_second_runs):
            with self.assertRaises(frappe.ValidationError):
                start_classify(boq=self.boq, sheet_name=self.sheet, discipline="Electrical",
                               scope={"mode": "sheet"}, op_id=str(uuid.uuid4()))
        self.assertEqual(second[0]["state"], "queued")
        self.assertEqual(len(jobs), 1, "two starts that both read no marker must not both queue")

    def test_a_run_held_in_the_queue_past_the_stale_window_blocks_a_second_start(self):
        with held_in_queue() as jobs, mock.patch.object(classify, "_STALE_CLASSIFY_SECONDS", 0):
            first = self._start()
            with later(60):
                self.assertEqual(background_ops.status(first["op_id"])["state"], "queued")
                self.assertTrue(self._refused())
        self.assertEqual(len(jobs), 1)

    def test_two_starts_that_both_heal_one_stale_marker_queue_once(self):
        """B reads stale marker M; A heals M, claims M' and queues; B then heals what it read (M), not A's M'."""
        leave_stale_marker(classify._marker_key(self.boq, self.sheet, "Electrical"))
        first = []
        real_get = classify._get_marker

        def b_reads_then_a_runs(*args):
            seen = real_get(*args)
            if not first:
                first.append(None)
                saved = frappe.local.cache
                first[0] = self._start()
                frappe.local.cache = saved
            return seen

        with held_in_queue() as jobs, mock.patch.object(classify, "_get_marker", side_effect=b_reads_then_a_runs):
            with self.assertRaises(frappe.ValidationError):
                start_classify(boq=self.boq, sheet_name=self.sheet, discipline="Electrical",
                               scope={"mode": "sheet"}, op_id=str(uuid.uuid4()))
        self.assertEqual(first[0]["state"], "queued")
        self.assertEqual(len(jobs), 1, "two starts that healed one stale marker must not both queue")

    def test_a_run_whose_worker_never_starts_is_healed(self):
        with never_queued():
            self._start()
            with later(classify._STALE_CLASSIFY_SECONDS + 1):
                self.assertEqual(self._start()["state"], "queued")

    def test_a_failed_queue_call_fails_the_operation_and_frees_the_sheet_after_the_grace(self):
        with queue_call_fails(), mock.patch("frappe.log_error"):
            first = self._start()
        self.assertEqual(background_ops.status(first["op_id"])["state"], "failed")
        with never_queued(), later(operation_marker.ENQUEUE_GRACE_SEC + 1):
            self.assertEqual(self._start()["state"], "queued")


# ── WORKER ───────────────────────────────────────────────────────────────────────
class TestClassifyWorker(FrappeTestCase):
    """The engine's work as `background_ops.run` calls it: it returns the summary (the operation's result) or
    raises, and releases its own marker either way."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.boq = "WORKER-TEST-BOQ"
        cls.sheet = "WorkerFix "
        cls.disc = "Electrical"

    def setUp(self):
        self.op_id = str(uuid.uuid4())
        frappe.local.background_op_id = self.op_id

    def tearDown(self):
        frappe.local.background_op_id = None
        frappe.cache().delete_value(classify._marker_key(self.boq, self.sheet, self.disc))
        new_request()

    _SUMMARY = {
        "total_in_range": 4, "eligible_classified": 2, "needs_review": 1, "auto_accepted": 1,
        "skipped_total": 2, "skipped_by_reason": {"layout": 1, "superseded": 1},
        "committed_version": 1, "sheet_warnings": [],
    }

    def _work(self, **orchestrate):
        with mock.patch("nirmaan_stack.api.boq.wizard.classify.orchestrator.classify_sheet_rows", **orchestrate), \
                mock.patch("frappe.db.commit"):
            return _classify_worker(boq=self.boq, sheet_name=self.sheet, discipline=self.disc,
                                    scope={"mode": "sheet"})

    def test_success_returns_the_summary_and_releases_the_marker(self):
        classify._set_marker(self.boq, self.sheet, self.disc, self.op_id, "Administrator")
        result = self._work(return_value=self._SUMMARY)
        self.assertEqual((result["status"], result["discipline"]), ("success", self.disc))
        self.assertEqual(result["eligible_classified"], 2)
        new_request()
        self.assertIsNone(classify._get_marker(self.boq, self.sheet, self.disc))

    def test_failure_raises_and_releases_the_marker(self):
        classify._set_marker(self.boq, self.sheet, self.disc, self.op_id, "Administrator")
        with self.assertRaises(RuntimeError):
            self._work(side_effect=RuntimeError("boom"))
        new_request()
        self.assertIsNone(classify._get_marker(self.boq, self.sheet, self.disc))

    def test_a_marker_another_operation_holds_is_left_alone(self):
        """A duplicate that ends late must not free the sheet for the operation that now holds it."""
        classify._set_marker(self.boq, self.sheet, self.disc, "another-operation", "Administrator")
        self._work(return_value=self._SUMMARY)
        new_request()
        self.assertEqual(classify._get_marker(self.boq, self.sheet, self.disc)["job_id"], "another-operation")


# ── G2d: RE-CLASSIFY CLEARS THE CATEGORY-GATE OVERRIDE ─────────────────────────────
class TestReclassifyClearsOverride(FrappeTestCase):
    """G2d: a SUCCESSFUL WHOLE-SHEET re-classify clears the category-gate override on that sheet's
    current committed version. A range/partial run, a failed run, and set_row_category do NOT clear;
    the clear is idempotent, sheet-isolated, and never fails the classification run. The orchestrator
    is mocked so the tests exercise the worker's clear wiring, not real classification.

    PER-ENGINE EDGE (test_multi_engine_each_engine_clears_independently): a re-classify is fired once
    per selected engine (ClassifySheetDialog loops start_classify), each spawning its own worker with
    no all-engines completion barrier -- so an override re-set between two engines' completions is
    wiped by the later engine. This test asserts that real behaviour."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.project = _make_project()
        cls.boq = _new_boq(cls.project.name, "Reclassify Clear BoQ")
        cls.sheetA = "ClearFixA "  # VERBATIM trailing space (#152)
        cls.sheetB = "ClearFixB "
        sheet_a = _new_sheet(cls.boq, cls.sheetA)
        _new_sheet(cls.boq, cls.sheetB)
        # set_row_category resolves the committed row first (#1780), so row 11 needs its node.
        _node(cls.boq, sheet_a, "Line Item", 11, None, "LI row 11", 1)
        cls.disc = "Electrical"
        frappe.db.commit()

    @classmethod
    def tearDownClass(cls):
        frappe.db.delete(_ROW_CATEGORY, {"boq": cls.boq})
        purge_docs("BOQ Nodes", {"boq": cls.boq})
        purge_docs("BoQ Sheet", {"boq": cls.boq})
        frappe.db.commit()
        purge_boq(cls.boq)
        _cleanup_project(cls.project.name)
        super().tearDownClass()

    def tearDown(self):
        for s in (self.sheetA, self.sheetB):
            self._reset_override(s)
            for d in (self.disc, "HVAC"):  # the multi-engine test also runs the HVAC worker
                frappe.cache().delete_value(classify._marker_key(self.boq, s, d))
        frappe.db.delete(_ROW_CATEGORY, {"boq": self.boq})
        frappe.db.commit()

    # ── override fixture helpers ──
    def _set_override(self, sheet_name, reason="G2d cert"):
        name = classify._current_sheet_name(self.boq, sheet_name, 1)
        frappe.db.set_value(
            "BoQ Sheet", name,
            {
                "category_gate_override": 1,
                "category_override_by": "Administrator",
                "category_override_at": frappe.utils.now_datetime(),
                "category_override_reason": reason,
            },
            update_modified=False,
        )
        frappe.db.commit()

    def _reset_override(self, sheet_name):
        name = classify._current_sheet_name(self.boq, sheet_name, 1)
        frappe.db.set_value(
            "BoQ Sheet", name,
            {
                "category_gate_override": 0, "category_override_by": None,
                "category_override_at": None, "category_override_reason": None,
            },
            update_modified=False,
        )
        frappe.db.commit()

    def _override(self, sheet_name):
        name = classify._current_sheet_name(self.boq, sheet_name, 1)
        return frappe.db.get_value(
            "BoQ Sheet", name,
            ["category_gate_override", "category_override_by",
             "category_override_at", "category_override_reason"],
            as_dict=True,
        )

    def _assert_cleared(self, sheet_name):
        row = self._override(sheet_name)
        self.assertEqual(row["category_gate_override"], 0)
        self.assertIsNone(row["category_override_by"])
        self.assertIsNone(row["category_override_at"])
        self.assertIsNone(row["category_override_reason"])

    def _assert_set(self, sheet_name):
        row = self._override(sheet_name)
        self.assertEqual(row["category_gate_override"], 1)
        self.assertEqual(row["category_override_by"], "Administrator")

    _FAKE_SUMMARY = {
        "total_in_range": 1, "eligible_classified": 1, "needs_review": 0, "auto_accepted": 1,
        "skipped_total": 0, "skipped_by_reason": {}, "committed_version": 1, "sheet_warnings": [],
    }

    def _run_worker(self, sheet_name, scope, *, fail=False, discipline=None):
        orch = mock.patch(
            "nirmaan_stack.api.boq.wizard.classify.orchestrator.classify_sheet_rows",
            side_effect=RuntimeError("boom") if fail else None,
            return_value=None if fail else self._FAKE_SUMMARY,
        )
        disc = discipline or self.disc
        with orch, mock.patch("frappe.log_error"):
            try:
                return _classify_worker(boq=self.boq, sheet_name=sheet_name, discipline=disc, scope=scope)
            except RuntimeError:
                frappe.db.rollback()  # what background_ops.run does before it ends the operation failed
                return None

    # ── (a) POSITIVE: whole-sheet success clears a set override ──
    def test_whole_sheet_success_clears_override(self):
        self._set_override(self.sheetA)
        term = self._run_worker(self.sheetA, {"mode": "sheet"})
        self.assertEqual(term["status"], "success")
        self.assertTrue(term["category_override_cleared"])
        self._assert_cleared(self.sheetA)

    # ── (b) NEGATIVE: a failed run leaves the override intact ──
    def test_failed_run_leaves_override_intact(self):
        self._set_override(self.sheetA)
        term = self._run_worker(self.sheetA, {"mode": "sheet"}, fail=True)
        self.assertIsNone(term, "a failed run returns no result: its operation ends failed")
        self._assert_set(self.sheetA)

    # ── (b2) NEGATIVE: a partial row-range run does NOT clear ──
    def test_range_run_does_not_clear(self):
        self._set_override(self.sheetA)
        term = self._run_worker(self.sheetA, {"mode": "range", "start": 1, "end": 2})
        self.assertEqual(term["status"], "success")
        self.assertFalse(term["category_override_cleared"])
        self._assert_set(self.sheetA)

    # ── (c) NEGATIVE: set_row_category does NOT clear an active override ──
    def test_set_row_category_does_not_clear(self):
        self._set_override(self.sheetA)
        set_row_category(
            boq=self.boq, sheet_name=self.sheetA, excel_row=11,
            human_category_id="earthing", discipline=self.disc,
        )
        self._assert_set(self.sheetA)

    # ── (d) IDEMPOTENT: whole-sheet success with no override is a clean no-op ──
    def test_no_override_whole_sheet_is_clean_noop(self):
        self._reset_override(self.sheetA)  # ensure absent
        term = self._run_worker(self.sheetA, {"mode": "sheet"})
        self.assertEqual(term["status"], "success")
        self.assertFalse(term["category_override_cleared"])
        self._assert_cleared(self.sheetA)  # still clear, no crash

    # ── (e) ISOLATION: clearing sheet A does not touch sheet B ──
    def test_clear_is_sheet_isolated(self):
        self._set_override(self.sheetA)
        self._set_override(self.sheetB)
        self._run_worker(self.sheetA, {"mode": "sheet"})
        self._assert_cleared(self.sheetA)
        self._assert_set(self.sheetB)

    # ── (f) RESILIENCE: a clear failure never fails the classification run ──
    def test_clear_failure_never_fails_classification(self):
        self._set_override(self.sheetA)
        with mock.patch(
            "nirmaan_stack.api.boq.wizard.pricing.reset_category_gate_override_on_reclassify",
            side_effect=RuntimeError("clear blew up"),
        ):
            term = self._run_worker(self.sheetA, {"mode": "sheet"})
        self.assertEqual(term["status"], "success")  # classify stands despite the clear failing
        self.assertFalse(term["category_override_cleared"])  # the except returned False
        self._assert_set(self.sheetA)  # override untouched because the clear raised

    # ── PER-ENGINE EDGE: each engine's worker clears independently (owner-requested) ──
    def test_multi_engine_each_engine_clears_independently(self):
        # Engine A (Electrical) completes -> clears.
        self._set_override(self.sheetA)
        term_a = self._run_worker(self.sheetA, {"mode": "sheet"}, discipline="Electrical")
        self.assertTrue(term_a["category_override_cleared"])
        self._assert_cleared(self.sheetA)
        # An admin re-SETS the override in the gap before the second engine finishes.
        self._set_override(self.sheetA)
        # Engine B (HVAC) completes -> clears the just-re-set override AGAIN. This is the real,
        # reported behaviour: with no all-engines barrier, the later engine wipes it.
        term_b = self._run_worker(self.sheetA, {"mode": "sheet"}, discipline="HVAC")
        self.assertTrue(term_b["category_override_cleared"])
        self._assert_cleared(self.sheetA)


# ── GET_SHEET_CATEGORIES ─────────────────────────────────────────────────────────
class TestGetSheetCategories(FrappeTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.project = _make_project()
        cls.boq = _new_boq(cls.project.name, "Get Categories BoQ")
        cls.sheet = "CatsFix "
        _new_sheet(cls.boq, cls.sheet)
        persist.write_row_categories(cls.boq, cls.sheet, 1, "Electrical", [
            _cat_row(11),
            _cat_row(12, rule_category_id="panels", rule_band="LOW", ai_category_id="",
                     ai_confidence=0.0, final_category_id="", routing="Needs review",
                     routing_reason="disagreement"),
        ])

    @classmethod
    def tearDownClass(cls):
        frappe.db.delete(_ROW_CATEGORY, {"boq": cls.boq})
        purge_docs("BoQ Sheet", {"boq": cls.boq})
        frappe.db.commit()
        purge_boq(cls.boq)
        _cleanup_project(cls.project.name)
        super().tearDownClass()

    def test_effective_is_final_when_no_human(self):
        res = get_sheet_categories(boq=self.boq, sheet_name=self.sheet)
        self.assertEqual(res["committed_version"], 1)
        by = {c["excel_row"]: c for c in res["categories"]}
        self.assertEqual(by[11]["effective_category_id"], "earthing")
        self.assertEqual(by[12]["effective_category_id"], "")

    def test_effective_is_human_when_set(self):
        persist.set_human_verdict(self.boq, self.sheet, 12, 1, "Electrical", "panels")
        res = get_sheet_categories(boq=self.boq, sheet_name=self.sheet)
        by = {c["excel_row"]: c for c in res["categories"]}
        self.assertEqual(by[12]["human_category_id"], "panels")
        self.assertEqual(by[12]["effective_category_id"], "panels")

    def test_only_current_version_rows(self):
        persist.write_row_categories(self.boq, self.sheet, 1, "Electrical", [_cat_row(11)])
        res = get_sheet_categories(boq=self.boq, sheet_name=self.sheet)
        elevens = [c for c in res["categories"] if c["excel_row"] == 11]
        self.assertEqual(len(elevens), 1)

    def test_write_persists_rules_version_stamp(self):
        """HV-11 part 1b: the STAMP END stays faithful -- write_row_categories persists the
        rules_version it is handed. The HV-9 empty stamp was UPSTREAM (the loader dropped the key,
        so orchestrator fed ''); the writer was always correct. Pin it so a future regression here
        is caught now that the loader surfaces a real version."""
        persist.write_row_categories(self.boq, self.sheet, 1, "Electrical",
                                     [_cat_row(21, rules_version="4.2-hv7")])
        stamped = frappe.db.get_value(
            _ROW_CATEGORY,
            {"boq": self.boq, "sheet_name": self.sheet, "excel_row": 21, "is_current": 1},
            "rules_version",
        )
        self.assertEqual(stamped, "4.2-hv7")

    def test_freeze_reader_shape_unchanged(self):
        """HV-10 regression guard: get_sheet_categories stays single-discipline (freeze +
        get_freeze_summary depend on this exact shape). No `disciplines`, no `votes`."""
        res = get_sheet_categories(boq=self.boq, sheet_name=self.sheet, discipline="Electrical")
        self.assertNotIn("disciplines", res)
        self.assertIn("committed_version", res)
        c = res["categories"][0]
        self.assertNotIn("votes", c)
        self.assertNotIn("cross_engine_conflict", c)
        self.assertIn("effective_category_id", c)


# ── HV-10 PER-ROW RESOLUTION LADDER (pure) ───────────────────────────────────────
def _vote(routing="Needs review", ai_confidence=0.0, final_category_id="",
          human_category_id="", human_verdict_at="", rule_category_id="x", ai_category_id=""):
    return {
        "rule_category_id": rule_category_id, "ai_category_id": ai_category_id,
        "ai_confidence": ai_confidence, "final_category_id": final_category_id,
        "routing": routing, "review_priority": 0,
        "human_category_id": human_category_id, "human_verdict_at": human_verdict_at,
    }


class TestResolveRowLadder(unittest.TestCase):
    """The owner-locked ladder, tested PURELY (no DB). N-engine generic: disciplines are just
    dict keys; a synthetic 'Plumbing' proves nothing is hardcoded."""

    def test_single_discipline_auto(self):
        eff, src, disc, conflict, hc, hd = _resolve_row_ladder(
            {"HVAC": _vote(routing="Auto-accepted", final_category_id="hvac_piping", ai_confidence=0.95)})
        self.assertEqual((eff, src, disc, conflict), ("hvac_piping", "auto", "HVAC", False))

    def test_single_discipline_review_blank(self):
        eff, src, disc, conflict, hc, hd = _resolve_row_ladder({"HVAC": _vote(routing="Needs review")})
        self.assertEqual((eff, src, disc, conflict), ("", "blank", None, False))

    def test_single_discipline_review_with_human(self):
        eff, src, disc, conflict, hc, hd = _resolve_row_ladder(
            {"HVAC": _vote(routing="Needs review", human_category_id="hvac_adp",
                           human_verdict_at="2026-07-22 10:00:00")})
        self.assertEqual((eff, src, disc), ("hvac_adp", "human", "HVAC"))
        self.assertFalse(conflict)

    def test_human_beats_auto_across_disciplines(self):
        eff, src, disc, conflict, hc, hd = _resolve_row_ladder({
            "Electrical": _vote(routing="Auto-accepted", final_category_id="panels", ai_confidence=0.99),
            "HVAC": _vote(routing="Needs review", human_category_id="hvac_adp",
                          human_verdict_at="2026-07-22 09:00:00"),
        })
        self.assertEqual((eff, src, disc), ("hvac_adp", "human", "HVAC"))

    def test_most_recent_human_wins(self):
        eff, src, disc, conflict, hc, hd = _resolve_row_ladder({
            "Electrical": _vote(human_category_id="panels", human_verdict_at="2026-07-22 08:00:00"),
            "HVAC": _vote(human_category_id="hvac_adp", human_verdict_at="2026-07-22 11:30:00"),
        })
        self.assertEqual((eff, disc, hd), ("hvac_adp", "HVAC", "HVAC"))

    def test_two_autos_higher_confidence_wins_and_conflict(self):
        eff, src, disc, conflict, hc, hd = _resolve_row_ladder({
            "Electrical": _vote(routing="Auto-accepted", final_category_id="panels", ai_confidence=0.90),
            "HVAC": _vote(routing="Auto-accepted", final_category_id="hvac_ahu", ai_confidence=0.97),
        })
        self.assertEqual((eff, src, disc), ("hvac_ahu", "auto", "HVAC"))
        self.assertTrue(conflict)

    def test_two_autos_equal_confidence_deterministic_and_conflict(self):
        a = _resolve_row_ladder({
            "Electrical": _vote(routing="Auto-accepted", final_category_id="panels", ai_confidence=0.9),
            "HVAC": _vote(routing="Auto-accepted", final_category_id="hvac_ahu", ai_confidence=0.9),
        })
        b = _resolve_row_ladder({
            "HVAC": _vote(routing="Auto-accepted", final_category_id="hvac_ahu", ai_confidence=0.9),
            "Electrical": _vote(routing="Auto-accepted", final_category_id="panels", ai_confidence=0.9),
        })
        self.assertEqual(a, b)          # order-independent (deterministic tiebreak)
        self.assertTrue(a[3])           # conflict flagged

    def test_all_review_multi_is_blank_no_conflict(self):
        eff, src, disc, conflict, hc, hd = _resolve_row_ladder({
            "Electrical": _vote(routing="Needs review"),
            "HVAC": _vote(routing="Needs review"),
        })
        self.assertEqual((eff, src, disc, conflict), ("", "blank", None, False))

    def test_synthetic_third_discipline_flows_through(self):
        """N-GENERIC GUARD: a discipline the code has never heard of resolves with ZERO special
        casing -- it is just another key."""
        eff, src, disc, conflict, hc, hd = _resolve_row_ladder({
            "Electrical": _vote(routing="Needs review"),
            "HVAC": _vote(routing="Auto-accepted", final_category_id="hvac_ahu", ai_confidence=0.88),
            "Plumbing": _vote(routing="Auto-accepted", final_category_id="plumbing_pipe",
                              ai_confidence=0.94),
        })
        self.assertEqual((eff, src, disc), ("plumbing_pipe", "auto", "Plumbing"))
        self.assertTrue(conflict)


# ── HV-10 get_sheet_categories_resolved (endpoint, DB) ───────────────────────────
class TestGetSheetCategoriesResolved(FrappeTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.project = _make_project()
        cls.boq = _new_boq(cls.project.name, "Resolved BoQ")
        cls.sheet = "ResFix "  # VERBATIM trailing space (#152)
        _new_sheet(cls.boq, cls.sheet)
        # HVAC: r10 auto, r11 review-blank
        persist.write_row_categories(cls.boq, cls.sheet, 1, "HVAC", [
            _cat_row(10, rule_category_id="hvac_piping", ai_category_id="hvac_piping",
                     final_category_id="hvac_piping", routing="Auto-accepted", ai_confidence=0.95),
            _cat_row(11, rule_category_id="hvac_piping", ai_category_id="hvac_adp",
                     final_category_id="", routing="Needs review", ai_confidence=0.9),
        ])

    @classmethod
    def tearDownClass(cls):
        frappe.db.delete(_ROW_CATEGORY, {"boq": cls.boq})
        purge_docs("BoQ Sheet", {"boq": cls.boq})
        frappe.db.commit()
        purge_boq(cls.boq)
        _cleanup_project(cls.project.name)
        super().tearDownClass()

    def test_single_engine_resolves_like_effective(self):
        res = get_sheet_categories_resolved(boq=self.boq, sheet_name=self.sheet)
        self.assertEqual(res["disciplines"], ["HVAC"])
        by = {c["excel_row"]: c for c in res["categories"]}
        self.assertEqual(by[10]["effective_category_id"], "hvac_piping")
        self.assertEqual(by[10]["effective_source"], "auto")
        self.assertEqual(by[11]["effective_category_id"], "")
        self.assertEqual(by[11]["effective_source"], "blank")

    def test_votes_map_carries_per_discipline_detail(self):
        res = get_sheet_categories_resolved(boq=self.boq, sheet_name=self.sheet)
        by = {c["excel_row"]: c for c in res["categories"]}
        self.assertIn("HVAC", by[10]["votes"])
        self.assertEqual(by[10]["votes"]["HVAC"]["final_category_id"], "hvac_piping")
        self.assertEqual(by[10]["votes"]["HVAC"]["routing"], "Auto-accepted")

    def test_multi_engine_human_wins_and_lists_both(self):
        """Self-contained on its own sheet -- persist.* commits defeat the per-test rollback, so
        this test must not pollute the shared fixture's discipline set."""
        sheet = "ResMulti "  # VERBATIM trailing space (#152)
        _new_sheet(self.boq, sheet)
        try:
            # r11: Electrical auto-accept + an HVAC human verdict; the human must win the ladder.
            persist.write_row_categories(self.boq, sheet, 1, "Electrical", [
                _cat_row(11, rule_category_id="panels", ai_category_id="panels",
                         final_category_id="panels", routing="Auto-accepted", ai_confidence=0.99),
            ])
            persist.set_human_verdict(self.boq, sheet, 11, 1, "HVAC", "hvac_adp")
            res = get_sheet_categories_resolved(boq=self.boq, sheet_name=sheet)
            self.assertEqual(sorted(res["disciplines"]), ["Electrical", "HVAC"])
            by = {c["excel_row"]: c for c in res["categories"]}
            self.assertEqual(by[11]["effective_category_id"], "hvac_adp")
            self.assertEqual(by[11]["effective_source"], "human")
            self.assertEqual(by[11]["human_discipline"], "HVAC")
            self.assertEqual(sorted(by[11]["votes"].keys()), ["Electrical", "HVAC"])
        finally:
            frappe.db.delete(_ROW_CATEGORY, {"boq": self.boq, "sheet_name": sheet})
            purge_docs("BoQ Sheet", {"boq": self.boq, "sheet_name": sheet})
            frappe.db.commit()

    def test_uncommitted_sheet_returns_empty(self):
        res = get_sheet_categories_resolved(boq=self.boq, sheet_name="NoSuchSheet ")
        self.assertEqual(res["committed_version"], None)
        self.assertEqual(res["disciplines"], [])
        self.assertEqual(res["categories"], [])


# ── R3: carry provenance on the resolved read (WBC-S3b) ──────────────────────────
class TestResolvedCarryProvenance(FrappeTestCase):
    """`carried_from_version` must reach the resolved read beside `carried_from_boq`.

    Owner ruling R3 (ADR-0014 Amendment F): within ONE BoQ, provenance is expressed by VERSION,
    not by BoQ -- "carried from BOQ-26-00099" while sitting in BOQ-26-00099 names the thing the
    reader is already looking at. `persist.carry_row_categories` has always STAMPED the version;
    it was simply never read back, so the informative half of the pair was unreachable.

    Both halves are read off the RESOLVING discipline (`rdisc`), never "any vote is carried": a
    row can be carried in one engine and classified locally in another, and only the verdict the
    user is actually looking at should read as carried.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.project = _make_project()
        cls.source_boq = _new_boq(cls.project.name, "Carry Source BoQ")
        cls.boq = _new_boq(cls.project.name, "Carry Dest BoQ")
        cls.sheet = "ResCarry "  # VERBATIM trailing space (#152)
        _new_sheet(cls.boq, cls.sheet)
        cls.source_version = 3

        # r10 -- carried Electrical auto-accept, nothing else on the row: Electrical resolves.
        persist.carry_row_categories(
            cls.boq, cls.sheet, 1,
            [_cat_row(10, discipline="Electrical", rule_category_id="panels",
                      ai_category_id="panels", final_category_id="panels",
                      routing="Auto-accepted", ai_confidence=0.95)],
            source_boq=cls.source_boq, source_version=cls.source_version,
        )
        # r11 -- classified HERE, never carried.
        persist.write_row_categories(cls.boq, cls.sheet, 1, "Electrical", [
            _cat_row(11, rule_category_id="panels", ai_category_id="panels",
                     final_category_id="panels", routing="Auto-accepted", ai_confidence=0.95),
        ])
        # r12 -- carried in Electrical (low confidence) AND classified here in HVAC (high): the
        # ladder resolves HVAC, so the row must NOT report Electrical's carried provenance.
        persist.carry_row_categories(
            cls.boq, cls.sheet, 1,
            [_cat_row(12, discipline="Electrical", rule_category_id="panels",
                      ai_category_id="panels", final_category_id="panels",
                      routing="Auto-accepted", ai_confidence=0.50)],
            source_boq=cls.source_boq, source_version=cls.source_version,
        )
        persist.write_row_categories(cls.boq, cls.sheet, 1, "HVAC", [
            _cat_row(12, rule_category_id="hvac_piping", ai_category_id="hvac_piping",
                     final_category_id="hvac_piping", routing="Auto-accepted", ai_confidence=0.99),
        ])
        # r13 -- carried but routed to review: the ladder resolves nothing, so there is no
        # resolving discipline to read provenance off.
        persist.carry_row_categories(
            cls.boq, cls.sheet, 1,
            [_cat_row(13, discipline="Electrical", rule_category_id="panels",
                      ai_category_id="earthing", final_category_id="",
                      routing="Needs review", ai_confidence=0.60)],
            source_boq=cls.source_boq, source_version=cls.source_version,
        )
        # r14 -- carried from an earlier version of THIS SAME BoQ (the within-BoQ version carry,
        # pricing.apply_copy_forward). This is the case R3/R16 exist for.
        persist.carry_row_categories(
            cls.boq, cls.sheet, 1,
            [_cat_row(14, discipline="Electrical", rule_category_id="panels",
                      ai_category_id="panels", final_category_id="panels",
                      routing="Auto-accepted", ai_confidence=0.95)],
            source_boq=cls.boq, source_version=2,
        )
        # r15 -- a cross-BoQ carry whose stamped VERSION is 0. Degenerate on purpose: it is the
        # input that separates "carried" answered from carried_from_boq (correct) from "carried"
        # answered from version truthiness (wrong).
        persist.carry_row_categories(
            cls.boq, cls.sheet, 1,
            [_cat_row(15, discipline="Electrical", rule_category_id="panels",
                      ai_category_id="panels", final_category_id="panels",
                      routing="Auto-accepted", ai_confidence=0.95)],
            source_boq=cls.source_boq, source_version=0,
        )
        frappe.db.commit()

    @classmethod
    def tearDownClass(cls):
        frappe.db.delete(_ROW_CATEGORY, {"boq": cls.boq})
        purge_docs("BoQ Sheet", {"boq": cls.boq})
        frappe.db.commit()
        purge_boq(cls.boq)
        _cleanup_project(cls.project.name)
        super().tearDownClass()

    def _rows(self):
        res = get_sheet_categories_resolved(boq=self.boq, sheet_name=self.sheet)
        return {c["excel_row"]: c for c in res["categories"]}

    def test_carried_row_surfaces_the_source_version(self):
        row = self._rows()[10]
        self.assertEqual(row["resolved_discipline"], "Electrical")
        self.assertEqual(row["carried_from_boq"], self.source_boq)
        self.assertEqual(row["carried_from_version"], self.source_version)
        self.assertIs(row["carried_from_other_boq"], True)

    def test_locally_classified_row_carries_no_version(self):
        """The pair must agree: no source BoQ means no source version to report.

        The column is `bigint NOT NULL DEFAULT 0` (verified against the live schema), so an
        uncarried row reads 0, NOT None -- pinned exactly so the two never quietly swap."""
        row = self._rows()[11]
        self.assertIsNone(row["carried_from_boq"])
        self.assertEqual(row["carried_from_version"], 0)
        self.assertIs(row["carried_from_other_boq"], False)

    def test_version_is_read_off_the_resolving_discipline(self):
        """The load-bearing half of R3: a row carried in a LOSING engine must not report that
        engine's version. Reading "any vote is carried" would show the reader a version that had
        nothing to do with the verdict in front of them."""
        row = self._rows()[12]
        self.assertEqual(row["resolved_discipline"], "HVAC")
        self.assertIsNone(row["carried_from_boq"])
        self.assertNotEqual(row["carried_from_version"], self.source_version)
        self.assertEqual(row["carried_from_version"], 0)
        self.assertIs(row["carried_from_other_boq"], False)

    def test_blank_resolved_row_reports_neither_half(self):
        row = self._rows()[13]
        self.assertEqual(row["effective_source"], "blank")
        self.assertIsNone(row["resolved_discipline"])
        self.assertIsNone(row["carried_from_boq"])
        self.assertIsNone(row["carried_from_version"])
        self.assertIsNone(row["carried_from_other_boq"])

    # ── R16: the cross-BoQ-ness of the carry, decided server-side ─────────────────
    def test_within_boq_carry_is_not_from_another_boq(self):
        """A carry from an earlier version of the SAME BoQ. Both raw halves stay emitted (a
        consumer that wants the source BoQ id on a same-BoQ carry still has it); the derived
        signal is what says the source is not somewhere else."""
        row = self._rows()[14]
        self.assertEqual(row["carried_from_boq"], self.boq)
        self.assertEqual(row["carried_from_version"], 2)
        self.assertIs(row["carried_from_other_boq"], False)

    def test_carry_stamped_at_version_zero_is_still_a_carry(self):
        """`carried_from_version` is a NOT-NULL Int, so 0 is what an UNCARRIED row reads. The
        derived signal must therefore ask carried_from_boq whether the row was carried at all --
        asking the version would call this cross-BoQ carry 'not carried' and silently downgrade
        it to the within-BoQ wording."""
        row = self._rows()[15]
        self.assertEqual(row["carried_from_boq"], self.source_boq)
        self.assertEqual(row["carried_from_version"], 0)
        self.assertIs(row["carried_from_other_boq"], True)


# ── WBC-S8: the VERSION-SCOPED resolved read (get_version_sheet_categories) ──────
class TestVersionScopedSheetCategories(FrappeTestCase):
    """Browsing an OLDER committed version must show THAT version's categories.

    THE DEFECT: get_sheet_categories_resolved has no version parameter -- it resolves
    is_current=1 and always answers for the CURRENT version. The pricing editor's history
    mode therefore rendered the current version's verdicts against an older version's rows.
    Measured on production before this slice (BOQ-26-00133 | 'B- BOQ- Elec.', viewing v1 while
    v2 is current): 106 rows disagreed and 181 more were wrongly blank; row 91 displayed
    'miscellaneous' where v1's truth is 'panels'.

    R20 (owner): a separate version twin, NOT a parameter on the live reader -- the shape
    pricing.get_priced_rows / pricing.get_version_priced_rows already established for the ROWS
    at this same seam. One shared private body, so the two readers cannot drift.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.project = _make_project()
        cls.source_boq = _new_boq(cls.project.name, "Ver Source BoQ")
        cls.boq = _new_boq(cls.project.name, "Versioned Cats BoQ")
        cls.sheet = "VerFix "  # VERBATIM trailing space (#152)

        # ── v1: the version that will become history ──
        _new_sheet(cls.boq, cls.sheet, commit_version=1)
        persist.write_row_categories(cls.boq, cls.sheet, 1, "Electrical", [
            _cat_row(11, rule_category_id="panels", ai_category_id="panels",
                     final_category_id="panels", routing="Auto-accepted", ai_confidence=0.95),
            _cat_row(12, rule_category_id="earthing", ai_category_id="earthing",
                     final_category_id="earthing", routing="Auto-accepted", ai_confidence=0.95),
        ])
        # A CARRIED row at v1 only -- proves the twin derives the R16/R3 provenance keys at a
        # version that is NOT current, rather than re-implementing a thinner payload.
        persist.carry_row_categories(
            cls.boq, cls.sheet, 1,
            [_cat_row(14, discipline="Electrical", rule_category_id="panels",
                      ai_category_id="panels", final_category_id="panels",
                      routing="Auto-accepted", ai_confidence=0.95)],
            source_boq=cls.source_boq, source_version=7,
        )

        # ── the re-commit: freeze v1's sheet, mint v2 as current (test_recommit_resets_flag
        # establishes this exact simulation of commit_pipeline's freeze-and-supersede) ──
        old = classify._current_sheet_name(cls.boq, cls.sheet, 1)
        frappe.db.set_value("BoQ Sheet", old, "is_current", 0)
        _new_sheet(cls.boq, cls.sheet, commit_version=2)

        # ── v2: r11 gets a DIFFERENT verdict; r13 exists ONLY here; r12 is not re-classified ──
        persist.write_row_categories(cls.boq, cls.sheet, 2, "Electrical", [
            _cat_row(11, rule_category_id="earthing", ai_category_id="earthing",
                     final_category_id="earthing", routing="Auto-accepted", ai_confidence=0.95),
            _cat_row(13, rule_category_id="panels", ai_category_id="panels",
                     final_category_id="panels", routing="Auto-accepted", ai_confidence=0.95),
        ])
        frappe.db.commit()

    @classmethod
    def tearDownClass(cls):
        frappe.db.delete(_ROW_CATEGORY, {"boq": cls.boq})
        purge_docs("BoQ Sheet", {"boq": cls.boq})
        frappe.db.commit()
        purge_boq(cls.boq)
        _cleanup_project(cls.project.name)
        super().tearDownClass()

    def _at(self, version):
        res = classify.get_version_sheet_categories(
            boq=self.boq, sheet_name=self.sheet, committed_version=version
        )
        return res, {c["excel_row"]: c for c in res["categories"]}

    # ── the fix itself ────────────────────────────────────────────────────────────
    def test_v1_read_returns_v1_verdicts(self):
        res, by = self._at(1)
        self.assertEqual(res["committed_version"], 1)
        self.assertEqual(by[11]["effective_category_id"], "panels")
        self.assertEqual(by[12]["effective_category_id"], "earthing")

    def test_v2_read_returns_v2_verdicts(self):
        res, by = self._at(2)
        self.assertEqual(res["committed_version"], 2)
        self.assertEqual(by[11]["effective_category_id"], "earthing")

    def test_the_same_row_reads_differently_per_version(self):
        """The production symptom in one assertion: row 11's v1 truth is NOT what the current
        version says, so a version-blind reader necessarily shows the wrong one."""
        _, v1 = self._at(1)
        _, v2 = self._at(2)
        self.assertNotEqual(v1[11]["effective_category_id"], v2[11]["effective_category_id"])

    def test_row_classified_only_at_v2_is_absent_from_the_v1_read(self):
        """BOQ-26-00131 | 'ESTIMATE ' row 11: the grid showed 'hvac_vrf' on a v1 row that has NO
        category record at v1 at all. A version-scoped read must simply not carry it."""
        _, v1 = self._at(1)
        _, v2 = self._at(2)
        self.assertNotIn(13, v1)
        self.assertIn(13, v2)

    def test_carry_provenance_survives_at_a_historical_version(self):
        _, v1 = self._at(1)
        self.assertEqual(v1[14]["carried_from_boq"], self.source_boq)
        self.assertEqual(v1[14]["carried_from_version"], 7)
        self.assertIs(v1[14]["carried_from_other_boq"], True)

    # ── the live reader is UNCHANGED ──────────────────────────────────────────────
    def test_live_reader_still_resolves_the_current_version(self):
        """get_sheet_categories_resolved keeps NO version parameter and keeps answering for
        is_current=1. The gate and the blank count read it; they must never follow the view."""
        res = get_sheet_categories_resolved(boq=self.boq, sheet_name=self.sheet)
        by = {c["excel_row"]: c for c in res["categories"]}
        self.assertEqual(res["committed_version"], 2)
        self.assertEqual(by[11]["effective_category_id"], "earthing")
        self.assertNotIn(14, by)  # the v1-only carried row is not in the current version

    def test_twin_at_the_current_version_equals_the_live_reader(self):
        """The anti-drift pin: ONE shared body means the twin, asked for the current version,
        must return a byte-equal payload. A future edit to either reader breaks this."""
        live = get_sheet_categories_resolved(boq=self.boq, sheet_name=self.sheet)
        twin, _ = self._at(2)
        self.assertEqual(twin, live)

    # ── argument handling, mirroring pricing.get_version_priced_rows ──────────────
    def test_string_version_is_coerced(self):
        """Frappe delivers whitelisted params as STRINGS over HTTP -- the frontend sends
        committed_version in the query, so the twin must accept "1" exactly as 1."""
        res_str = classify.get_version_sheet_categories(
            boq=self.boq, sheet_name=self.sheet, committed_version="1"
        )
        res_int, _ = self._at(1)
        self.assertEqual(res_str, res_int)

    def test_missing_version_throws(self):
        with self.assertRaises(frappe.ValidationError):
            classify.get_version_sheet_categories(boq=self.boq, sheet_name=self.sheet)

    def test_non_integer_version_throws(self):
        with self.assertRaises(frappe.ValidationError):
            classify.get_version_sheet_categories(
                boq=self.boq, sheet_name=self.sheet, committed_version="v2"
            )

    def test_unknown_version_returns_graceful_empty(self):
        """A version with no category rows is empty, not an error -- the same graceful-empty
        posture get_version_priced_rows takes for a version the node tier lacks."""
        res, by = self._at(99)
        self.assertEqual(res["committed_version"], 99)
        self.assertEqual(res["disciplines"], [])
        self.assertEqual(by, {})


# ── SET_ROW_CATEGORY ─────────────────────────────────────────────────────────────
class TestSetRowCategory(FrappeTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.project = _make_project()
        cls.boq = _new_boq(cls.project.name, "Set Category BoQ")
        cls.sheet = "SetFix "
        sheet_doc = _new_sheet(cls.boq, cls.sheet)
        # set_row_category resolves the committed row first (#1780), so row 11 needs its node.
        _node(cls.boq, sheet_doc, "Line Item", 11, None, "LI row 11", 1)
        persist.write_row_categories(cls.boq, cls.sheet, 1, "Electrical", [
            _cat_row(11, rule_category_id="panels", rule_band="LOW", ai_category_id="",
                     ai_confidence=0.0, final_category_id="", routing="Needs review",
                     routing_reason="disagreement"),
        ])

    @classmethod
    def tearDownClass(cls):
        frappe.db.delete(_ROW_CATEGORY, {"boq": cls.boq})
        purge_docs("BOQ Nodes", {"boq": cls.boq})
        purge_docs("BoQ Sheet", {"boq": cls.boq})
        frappe.db.commit()
        purge_boq(cls.boq)
        _cleanup_project(cls.project.name)
        super().tearDownClass()

    def test_valid_id_sets_and_returns_effective(self):
        res = set_row_category(
            boq=self.boq, sheet_name=self.sheet, excel_row=11, human_category_id="earthing"
        )
        self.assertEqual(res["effective_category_id"], "earthing")

    def test_unknown_id_throws(self):
        with self.assertRaises(frappe.ValidationError):
            set_row_category(
                boq=self.boq, sheet_name=self.sheet, excel_row=11, human_category_id="NOT_A_CATEGORY"
            )

    def test_blank_clears_to_machine_verdict(self):
        set_row_category(boq=self.boq, sheet_name=self.sheet, excel_row=11, human_category_id="earthing")
        res = set_row_category(boq=self.boq, sheet_name=self.sheet, excel_row=11, human_category_id="")
        self.assertEqual(res["effective_category_id"], "")  # final was "" (needs review)


# ── FREEZE / UNFREEZE CLASSIFICATION ─────────────────────────────────────────────
class TestFreezeClassification(FrappeTestCase):
    """Freeze = stamp effective categories into human_category_id (in place) + bank one
    BoQ Category Truth Snapshot batch (source 'Frozen in product') + set classification_frozen
    on the committed BoQ Sheet, atomically. While frozen, verdict writes + re-classify are
    rejected; pricing is untouched. Unfreeze clears the flag only (snapshots + stamps stay)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.project = _make_project()
        cls.boq = _new_boq(cls.project.name, "Freeze BoQ")

    @classmethod
    def tearDownClass(cls):
        frappe.db.delete(classify._TRUTH_SNAPSHOT, {"boq": cls.boq})
        frappe.db.delete(_ROW_CATEGORY, {"boq": cls.boq})
        purge_docs("BOQ Nodes", {"boq": cls.boq})
        purge_docs("BoQ Sheet", {"boq": cls.boq})
        frappe.db.commit()
        purge_boq(cls.boq)
        _cleanup_project(cls.project.name)
        super().tearDownClass()

    def _seed(self):
        """A fresh committed sheet (unique name so each test is isolated) with:
        eligible + categorised: 10 Preamble, 11 Line Item (final=earthing), 12 Line Item
        (human override db_switchgear so effective=human); eligible + UNcategorised: 13 Line
        Item, 14 Preamble; ineligible: 15 spacer. Returns the sheet_name."""
        sheet = "FZ " + frappe.generate_hash(length=6)
        sd = _new_sheet(self.boq, sheet)
        p = _node(self.boq, sd, "Preamble", 10, None, "SECTION", 1, level=0)
        _node(self.boq, sd, "Line Item", 11, p, "earth strip", 2)
        _node(self.boq, sd, "Line Item", 12, p, "gi earth strip", 3)
        _node(self.boq, sd, "Line Item", 13, p, "uncategorised li", 4)
        _node(self.boq, sd, "Preamble", 14, None, "UNCAT SECTION", 5, level=0)
        _node(self.boq, sd, "Other", 15, p, "", 6, row_class="spacer")
        frappe.db.commit()
        persist.write_row_categories(
            self.boq, sheet, 1, "Electrical", [_cat_row(10), _cat_row(11), _cat_row(12)]
        )
        # Row 12 gets a human override -> effective(12) = human (db_switchgear), not final.
        persist.set_human_verdict(self.boq, sheet, 12, 1, "Electrical", "db_switchgear")
        return sheet

    def _human_by_row(self, sheet):
        return {
            r["excel_row"]: (r.get("human_category_id") or "")
            for r in frappe.get_all(
                _ROW_CATEGORY,
                filters={"boq": self.boq, "sheet_name": sheet, "is_current": 1},
                fields=["excel_row", "human_category_id"],
            )
        }

    def test_freeze_sets_flag_stamps_and_banks(self):
        sheet = self._seed()
        res = classify.freeze_classification(self.boq, sheet, "Electrical")
        self.assertEqual(res["rows_stamped"], 3)
        self.assertEqual(res["snapshots_banked"], 3)
        self.assertTrue(res["snapshot_batch"].startswith("gtfreeze-"))
        self.assertEqual(res["committed_version"], 1)
        # (3) flag set on the committed BoQ Sheet.
        self.assertTrue(persist.is_sheet_classification_frozen(self.boq, sheet, 1))
        # (1) human_category_id == effective category on every categorised eligible row.
        human = self._human_by_row(sheet)
        self.assertEqual(human[10], "earthing")   # final adopted as human
        self.assertEqual(human[11], "earthing")
        self.assertEqual(human[12], "db_switchgear")  # human override preserved
        # (2) one snapshot per categorised row, correct source/batch/address/label.
        snaps = frappe.get_all(
            classify._TRUTH_SNAPSHOT,
            filters={"boq": self.boq, "sheet_name": sheet},
            fields=["excel_row", "label_category_id", "source", "snapshot_batch",
                    "discipline", "committed_version"],
        )
        self.assertEqual(len(snaps), 3)
        self.assertTrue(all(s["source"] == "Frozen in product" for s in snaps))
        self.assertEqual(len({s["snapshot_batch"] for s in snaps}), 1)  # ONE shared batch
        self.assertTrue(all(s["discipline"] == "Electrical" for s in snaps))
        self.assertTrue(all(s["committed_version"] == 1 for s in snaps))
        by = {s["excel_row"]: s for s in snaps}
        self.assertEqual(by[10]["label_category_id"], "earthing")
        self.assertEqual(by[12]["label_category_id"], "db_switchgear")  # effective (human) banked
        self.assertEqual(set(by), {10, 11, 12})  # 13/14 uncategorised -> NOT banked

    def test_double_freeze_rejected(self):
        sheet = self._seed()
        classify.freeze_classification(self.boq, sheet, "Electrical")
        with self.assertRaises(frappe.ValidationError):
            classify.freeze_classification(self.boq, sheet, "Electrical")

    def test_unfreeze_clears_flag_only(self):
        sheet = self._seed()
        classify.freeze_classification(self.boq, sheet, "Electrical")
        classify.unfreeze_classification(self.boq, sheet)
        self.assertFalse(persist.is_sheet_classification_frozen(self.boq, sheet, 1))
        # Snapshots are permanent -- unfreeze does NOT delete them.
        self.assertEqual(
            frappe.db.count(classify._TRUTH_SNAPSHOT, {"boq": self.boq, "sheet_name": sheet}), 3
        )
        # Human stamps stay (unfreeze does NOT revert them).
        human = self._human_by_row(sheet)
        self.assertEqual(human[11], "earthing")
        self.assertEqual(human[12], "db_switchgear")

    def test_verdict_write_rejected_while_frozen_mutates_nothing(self):
        sheet = self._seed()
        classify.freeze_classification(self.boq, sheet, "Electrical")
        before = frappe.get_all(
            _ROW_CATEGORY,
            filters={"boq": self.boq, "sheet_name": sheet, "excel_row": 11, "is_current": 1},
            fields=["name", "human_category_id", "category_version"],
        )[0]
        with self.assertRaises(frappe.ValidationError):
            set_row_category(
                boq=self.boq, sheet_name=sheet, excel_row=11,
                human_category_id="db_switchgear", discipline="Electrical",
            )
        after = frappe.get_all(
            _ROW_CATEGORY,
            filters={"boq": self.boq, "sheet_name": sheet, "excel_row": 11, "is_current": 1},
            fields=["name", "human_category_id", "category_version"],
        )[0]
        self.assertEqual(before, after)  # reject-mutates-nothing

    def test_start_classify_rejected_while_frozen(self):
        sheet = self._seed()
        classify.freeze_classification(self.boq, sheet, "Electrical")
        with mock.patch("frappe.enqueue") as enq:
            with self.assertRaises(frappe.ValidationError):
                start_classify(boq=self.boq, sheet_name=sheet, discipline="Electrical",
                               scope={"mode": "sheet"})
            enq.assert_not_called()  # rejected BEFORE the enqueue

    def test_uncategorised_skipped_but_counted(self):
        sheet = self._seed()
        summ = classify.get_freeze_summary(self.boq, sheet, "Electrical")
        self.assertEqual(summ["uncategorised_preambles"], 1)   # row 14
        self.assertEqual(summ["uncategorised_line_items"], 1)  # row 13
        self.assertFalse(summ["frozen"])
        res = classify.freeze_classification(self.boq, sheet, "Electrical")
        self.assertEqual(res["snapshots_banked"], 3)  # 13/14 excluded from banking
        summ2 = classify.get_freeze_summary(self.boq, sheet, "Electrical")
        self.assertTrue(summ2["frozen"])
        self.assertTrue(summ2["frozen_by"])
        self.assertEqual(summ2["uncategorised_preambles"], 1)
        self.assertEqual(summ2["uncategorised_line_items"], 1)

    def test_recommit_resets_flag(self):
        sheet = self._seed()
        classify.freeze_classification(self.boq, sheet, "Electrical")
        self.assertTrue(persist.is_sheet_classification_frozen(self.boq, sheet, 1))
        # Simulate a re-commit: freeze the prior v1 sheet (is_current=0), insert a fresh v2 current
        # row (defaults classification_frozen=0). The freeze must NOT carry forward.
        old = classify._current_sheet_name(self.boq, sheet, 1)
        frappe.db.set_value("BoQ Sheet", old, "is_current", 0)
        _new_sheet(self.boq, sheet, commit_version=2)
        frappe.db.commit()
        self.assertFalse(persist.is_sheet_classification_frozen(self.boq, sheet, 2))

    def test_atomic_rollback_on_midbatch_failure(self):
        sheet = self._seed()
        real_new_doc = frappe.new_doc
        state = {"n": 0}

        def boom(doctype, *a, **k):
            if doctype == classify._TRUTH_SNAPSHOT:
                state["n"] += 1
                if state["n"] == 2:  # blow up mid-batch (after the 1st snapshot inserted)
                    raise RuntimeError("induced mid-batch failure")
            return real_new_doc(doctype, *a, **k)

        with mock.patch.object(frappe, "new_doc", side_effect=boom):
            with self.assertRaises(RuntimeError):
                classify.freeze_classification(self.boq, sheet, "Electrical")
        # Nothing landed: flag unset, zero snapshots, and the stamp on row 11 (which had no
        # committed human before) rolled back to blank.
        self.assertFalse(persist.is_sheet_classification_frozen(self.boq, sheet, 1))
        self.assertEqual(
            frappe.db.count(classify._TRUTH_SNAPSHOT, {"boq": self.boq, "sheet_name": sheet}), 0
        )
        self.assertFalse((self._human_by_row(sheet).get(11) or "").strip())

    # ── Slice ST-1: freeze stamps the MULTI-ENGINE resolved read (owner Option A, 2026-07-26) ──
    def _seed_multitrade(self):
        """A fresh committed sheet classified under TWO disciplines:
          10 Preamble  -- Electrical auto (earthing)          -> stamped Electrical
          11 Line Item -- Electrical auto (earthing)          -> stamped Electrical
          12 Line Item -- HVAC auto (hvac_ducting)            -> stamped HVAC
          13 Line Item -- Electrical HUMAN (db_switchgear)    -> stamped Electrical (human wins)
          14 Line Item -- HVAC HUMAN (hvac_vrf)               -> stamped HVAC (human wins)
          15 Line Item -- NO category record (blank)          -> skipped
          16 Preamble  -- NO category record (blank)          -> skipped
          17 Other     -- spacer (ineligible)
        Resolved non-blank eligible = {10,11,12,13,14} (5), across BOTH vocabularies. Returns sheet."""
        sheet = "FZMT " + frappe.generate_hash(length=6)
        sd = _new_sheet(self.boq, sheet)
        p = _node(self.boq, sd, "Preamble", 10, None, "SECTION", 1, level=0)
        _node(self.boq, sd, "Line Item", 11, p, "earth strip", 2)
        _node(self.boq, sd, "Line Item", 12, p, "supply air duct", 3)
        _node(self.boq, sd, "Line Item", 13, p, "lt panel", 4)
        _node(self.boq, sd, "Line Item", 14, p, "vrf outdoor unit", 5)
        _node(self.boq, sd, "Line Item", 15, p, "uncategorised li", 6)
        _node(self.boq, sd, "Preamble", 16, None, "UNCAT SECTION", 7, level=0)
        _node(self.boq, sd, "Other", 17, p, "", 8, row_class="spacer")
        frappe.db.commit()
        # Electrical auto rows (10, 11) + HVAC auto row (12, hvac vocabulary).
        persist.write_row_categories(
            self.boq, sheet, 1, "Electrical", [_cat_row(10), _cat_row(11)]
        )
        persist.write_row_categories(
            self.boq, sheet, 1, "HVAC",
            [_cat_row(12, rule_category_id="hvac_ducting", ai_category_id="hvac_ducting",
                      final_category_id="hvac_ducting", routing_reason="consensus -- hvac_ducting")],
        )
        # Human verdicts, one per discipline (UPSERT -- rows 13/14 have no prior classify record).
        persist.set_human_verdict(self.boq, sheet, 13, 1, "Electrical", "db_switchgear")
        persist.set_human_verdict(self.boq, sheet, 14, 1, "HVAC", "hvac_vrf")
        return sheet

    def _snaps(self, sheet):
        return frappe.get_all(
            classify._TRUTH_SNAPSHOT,
            filters={"boq": self.boq, "sheet_name": sheet},
            fields=["excel_row", "label_category_id", "discipline", "snapshot_batch", "source"],
        )

    def _current_human(self, sheet, excel_row, discipline):
        rows = frappe.get_all(
            _ROW_CATEGORY,
            filters={"boq": self.boq, "sheet_name": sheet, "excel_row": excel_row,
                     "discipline": discipline, "is_current": 1},
            fields=["human_category_id"],
        )
        return (rows[0]["human_category_id"] or "").strip() if rows else None

    def test_freeze_multitrade_stamps_both_vocabularies(self):
        """The fix itself: ONE freeze stamps rows from BOTH disciplines' vocabularies, each on its
        RESOLVING discipline's row, banked in ONE snapshot batch. Called with discipline='Electrical'
        (the frontend default) yet HVAC rows are stamped too -- the param no longer gates the set."""
        sheet = self._seed_multitrade()
        res = classify.freeze_classification(self.boq, sheet, "Electrical")
        self.assertEqual(res["rows_stamped"], 5)
        self.assertEqual(res["snapshots_banked"], 5)
        snaps = self._snaps(sheet)
        self.assertEqual(len(snaps), 5)
        self.assertEqual(len({s["snapshot_batch"] for s in snaps}), 1)  # ONE shared batch
        by = {s["excel_row"]: s for s in snaps}
        self.assertEqual(set(by), {10, 11, 12, 13, 14})  # 15/16 blank -> not banked
        # Both vocabularies present, each on the resolving discipline.
        self.assertEqual(by[11]["label_category_id"], "earthing")
        self.assertEqual(by[11]["discipline"], "Electrical")
        self.assertEqual(by[12]["label_category_id"], "hvac_ducting")
        self.assertEqual(by[12]["discipline"], "HVAC")
        self.assertEqual({s["discipline"] for s in snaps}, {"Electrical", "HVAC"})

    def test_freeze_multitrade_human_precedence_and_placement(self):
        """Each human-verdict row is stamped with its HUMAN category, annotated on the RESOLVING
        discipline's is_current row identity (not the freeze-call discipline)."""
        sheet = self._seed_multitrade()
        classify.freeze_classification(self.boq, sheet, "Electrical")
        # Human categories survive as the stamped effective, on their own discipline's row.
        self.assertEqual(self._current_human(sheet, 13, "Electrical"), "db_switchgear")
        self.assertEqual(self._current_human(sheet, 14, "HVAC"), "hvac_vrf")
        # Auto HVAC row 12 stamped on the HVAC row; there is NO Electrical row for 12 to stamp.
        self.assertEqual(self._current_human(sheet, 12, "HVAC"), "hvac_ducting")
        self.assertIsNone(self._current_human(sheet, 12, "Electrical"))
        by = {s["excel_row"]: s for s in self._snaps(sheet)}
        self.assertEqual(by[13]["label_category_id"], "db_switchgear")
        self.assertEqual(by[13]["discipline"], "Electrical")
        self.assertEqual(by[14]["label_category_id"], "hvac_vrf")
        self.assertEqual(by[14]["discipline"], "HVAC")

    def test_freeze_multitrade_blank_rows_skipped(self):
        """The deliberately-blank eligible rows (15 Line Item, 16 Preamble) get NO stamp and NO
        snapshot, and no Row Category record is minted for them."""
        sheet = self._seed_multitrade()
        classify.freeze_classification(self.boq, sheet, "Electrical")
        by = {s["excel_row"]: s for s in self._snaps(sheet)}
        self.assertNotIn(15, by)
        self.assertNotIn(16, by)
        # No record was minted for either blank row (any discipline).
        for r in (15, 16):
            self.assertEqual(
                frappe.db.count(_ROW_CATEGORY, {"boq": self.boq, "sheet_name": sheet, "excel_row": r}),
                0,
            )

    def test_freeze_multitrade_fifth_surface_one_number(self):
        """ONE number: snapshots_banked == the resolved non-blank stamp-target count, and it is the
        exact complement of get_freeze_summary's blank counts over the eligible set."""
        sheet = self._seed_multitrade()
        targets = persist.resolved_category_stamp_targets(self.boq, sheet, 1)
        summ = classify.get_freeze_summary(self.boq, sheet, "Electrical")
        blanks = summ["uncategorised_preambles"] + summ["uncategorised_line_items"]
        self.assertEqual(blanks, 2)  # row 15 (line item) + row 16 (preamble)
        res = classify.freeze_classification(self.boq, sheet, "Electrical")
        self.assertEqual(res["snapshots_banked"], len(targets))     # snapshot == resolved non-blank
        self.assertEqual(res["snapshots_banked"], 5)
        # eligible master set (10-16 = 7 rows) == non-blank (5) + blank (2): one consistent picture.
        self.assertEqual(res["snapshots_banked"] + blanks, 7)

    def test_freeze_single_trade_equivalence(self):
        """Spec item 5: on a one-discipline sheet the resolved stamp source is EQUIVALENT to the old
        single-discipline get_sheet_categories source (same excel_rows, same effective labels)."""
        sheet = self._seed()  # the original single-Electrical fixture
        # OLD source: non-blank rows of the single-discipline reader (still byte-untouched).
        old_cats = classify.get_sheet_categories(self.boq, sheet, "Electrical")["categories"]
        old_nonblank = {
            c["excel_row"]: (c["effective_category_id"] or "").strip()
            for c in old_cats if (c.get("effective_category_id") or "").strip()
        }
        # NEW source: the resolved stamp targets.
        new_targets = {
            t["excel_row"]: t["effective_category_id"]
            for t in persist.resolved_category_stamp_targets(self.boq, sheet, 1)
        }
        self.assertEqual(new_targets, old_nonblank)
        self.assertEqual(new_targets, {10: "earthing", 11: "earthing", 12: "db_switchgear"})
        # And every resolving discipline is the single trade.
        self.assertTrue(all(
            t["resolved_discipline"] == "Electrical"
            for t in persist.resolved_category_stamp_targets(self.boq, sheet, 1)
        ))

    def test_get_sheet_categories_stays_single_discipline(self):
        """Regression pin (the freeze trap): get_sheet_categories is byte-untouched -- asked for
        Electrical on a multi-trade sheet it returns ONLY Electrical rows, never HVAC's."""
        sheet = self._seed_multitrade()
        elec = classify.get_sheet_categories(self.boq, sheet, "Electrical")["categories"]
        rows = {c["excel_row"] for c in elec}
        self.assertIn(11, rows)          # Electrical auto row present
        self.assertNotIn(12, rows)       # HVAC-only row absent
        self.assertNotIn(14, rows)       # HVAC human row absent
        hvac = classify.get_sheet_categories(self.boq, sheet, "HVAC")["categories"]
        hrows = {c["excel_row"] for c in hvac}
        self.assertIn(12, hrows)
        self.assertNotIn(11, hrows)

    def test_freeze_multitrade_rollback_holds(self):
        """Negative: a mid-batch failure on a multi-trade freeze writes NOTHING -- zero snapshots,
        the flag stays unset, and the in-place stamps on the auto rows (blank before) roll back."""
        sheet = self._seed_multitrade()
        real_new_doc = frappe.new_doc
        state = {"n": 0}

        def boom(doctype, *a, **k):
            if doctype == classify._TRUTH_SNAPSHOT:
                state["n"] += 1
                if state["n"] == 3:  # blow up after the 2nd snapshot inserted
                    raise RuntimeError("induced mid-batch failure (multi-trade)")
            return real_new_doc(doctype, *a, **k)

        with mock.patch.object(frappe, "new_doc", side_effect=boom):
            with self.assertRaises(RuntimeError):
                classify.freeze_classification(self.boq, sheet, "Electrical")
        self.assertFalse(persist.is_sheet_classification_frozen(self.boq, sheet, 1))
        self.assertEqual(
            frappe.db.count(classify._TRUTH_SNAPSHOT, {"boq": self.boq, "sheet_name": sheet}), 0
        )
        # Rows 10/11 (Electrical auto) + 12 (HVAC auto) had blank human before freeze -> rolled back.
        self.assertFalse((self._current_human(sheet, 11, "Electrical") or ""))
        self.assertFalse((self._current_human(sheet, 12, "HVAC") or ""))


class TestFreezeSummaryResolved(FrappeTestCase):
    """Slice 1a: get_freeze_summary's blank counts read the MULTI-ENGINE resolved ladder
    (persist.blank_category_eligible_rows) instead of the single-discipline get_sheet_categories.

    Behaviours protected:
      (a) POSITIVE  -- a row categorised under discipline B only is NOT counted blank when the
          summary is asked with discipline A.
      (b) NEGATIVE/LOAD-BEARING -- an eligible row with NO BoQ Row Category record at all IS
          counted blank (the fail-open guard: never-classified rows are ABSENT from the resolved
          read, so the count must key on the eligible NODE set, not on returned rows).
      (c) an eligible row blank on EVERY discipline IS counted blank.
      (d) a SINGLE-discipline sheet's counts are UNCHANGED versus the old behaviour (compat pin;
          also pinned independently by TestFreezeClassification.test_uncategorised_skipped_but_counted).
      (e) the Preamble vs Line Item split is still reported correctly.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.project = _make_project()
        cls.boq = _new_boq(cls.project.name, "FreezeSummaryResolved BoQ")

    @classmethod
    def tearDownClass(cls):
        frappe.db.delete(_ROW_CATEGORY, {"boq": cls.boq})
        purge_docs("BOQ Nodes", {"boq": cls.boq})
        purge_docs("BoQ Sheet", {"boq": cls.boq})
        frappe.db.commit()
        purge_boq(cls.boq)
        _cleanup_project(cls.project.name)
        super().tearDownClass()

    def _seed_multi(self):
        """A committed sheet with eligible rows across TWO disciplines:
          20 Line Item -> HVAC only, auto-accepted (final=hvac_ducting)  -> NOT blank
          21 Preamble  -> Electrical only, auto-accepted (final=earthing) -> NOT blank
          22 Line Item -> NO BoQ Row Category record at all               -> blank (fail-open)
          23 Line Item -> BOTH disciplines, both Needs review (final="")  -> blank
          25 Preamble  -> NO record                                        -> blank
          24 Other spacer                                                  -> ineligible
        Expected blanks: {22, 23, 25} -> preambles=1 (25), line_items=2 (22, 23). Returns sheet_name."""
        sheet = "FZR " + frappe.generate_hash(length=6)
        sd = _new_sheet(self.boq, sheet)
        p = _node(self.boq, sd, "Preamble", 21, None, "SECTION", 1, level=0)
        _node(self.boq, sd, "Line Item", 20, p, "hvac duct", 2)
        _node(self.boq, sd, "Line Item", 22, p, "never classified li", 3)
        _node(self.boq, sd, "Line Item", 23, p, "review both", 4)
        _node(self.boq, sd, "Preamble", 25, None, "UNCAT SECTION", 5, level=0)
        _node(self.boq, sd, "Other", 24, p, "", 6, row_class="spacer")
        frappe.db.commit()
        # 20 categorised under HVAC only (auto-accepted, non-blank final).
        persist.write_row_categories(
            self.boq, sheet, 1, "HVAC",
            [_cat_row(20, rule_category_id="hvac_ducting", ai_category_id="hvac_ducting",
                      final_category_id="hvac_ducting", routing="Auto-accepted")],
        )
        # 21 categorised under Electrical only (default _cat_row: auto-accepted, final=earthing).
        persist.write_row_categories(self.boq, sheet, 1, "Electrical", [_cat_row(21)])
        # 23 present under BOTH disciplines, both Needs review (blank on each).
        persist.write_row_categories(
            self.boq, sheet, 1, "Electrical",
            [_cat_row(23, rule_category_id="", ai_category_id="", final_category_id="",
                      routing="Needs review")],
        )
        persist.write_row_categories(
            self.boq, sheet, 1, "HVAC",
            [_cat_row(23, rule_category_id="", ai_category_id="", final_category_id="",
                      routing="Needs review")],
        )
        # 22 and 25 -> intentionally NO BoQ Row Category record.
        return sheet

    def test_helper_blank_set_resolves_across_disciplines(self):
        """Direct helper contract: the blank eligible set is exactly {22, 23, 25} -- 20 (HVAC-only)
        and 21 (Electrical-only) are categorised and excluded; 22/25 (no record) and 23 (review on
        both) are blank. Covers (a), (b), (c) at the helper level."""
        sheet = self._seed_multi()
        blanks = persist.blank_category_eligible_rows(self.boq, sheet, 1)
        self.assertEqual({b["excel_row"] for b in blanks}, {22, 23, 25})
        # 20 (categorised under the OTHER discipline) and 21 are NOT blank.
        self.assertNotIn(20, {b["excel_row"] for b in blanks})
        self.assertNotIn(21, {b["excel_row"] for b in blanks})

    def test_summary_positive_other_discipline_not_blank(self):
        """(a) POSITIVE -- asked with discipline 'Electrical', the HVAC-only row 20 is NOT counted
        blank. Old single-discipline behaviour would have counted it (no Electrical record)."""
        sheet = self._seed_multi()
        summ = classify.get_freeze_summary(self.boq, sheet, "Electrical")
        # line_items blank = {22, 23} only (NOT 20). Old behaviour would have been 3.
        self.assertEqual(summ["uncategorised_line_items"], 2)
        self.assertEqual(summ["uncategorised_preambles"], 1)  # {25}; NOT 21 (Electrical-categorised)

    def test_discipline_param_ignored(self):
        """The `discipline` parameter is accepted but no longer restricts the count: asking with
        'Electrical' vs 'HVAC' yields identical blank counts (resolved across all disciplines)."""
        sheet = self._seed_multi()
        e = classify.get_freeze_summary(self.boq, sheet, "Electrical")
        h = classify.get_freeze_summary(self.boq, sheet, "HVAC")
        self.assertEqual(e["uncategorised_line_items"], h["uncategorised_line_items"])
        self.assertEqual(e["uncategorised_preambles"], h["uncategorised_preambles"])

    def test_never_classified_row_is_blank(self):
        """(b) NEGATIVE/LOAD-BEARING -- row 22 has NO BoQ Row Category record at all and MUST be
        counted blank (fail-open). A count scanning only returned category rows would miss it."""
        sheet = self._seed_multi()
        blanks = {b["excel_row"] for b in persist.blank_category_eligible_rows(self.boq, sheet, 1)}
        self.assertIn(22, blanks)

    def test_blank_on_every_discipline_is_blank(self):
        """(c) row 23 is Needs review on BOTH disciplines (blank on each) -> counted blank."""
        sheet = self._seed_multi()
        blanks = {b["excel_row"] for b in persist.blank_category_eligible_rows(self.boq, sheet, 1)}
        self.assertIn(23, blanks)

    def test_preamble_line_item_split(self):
        """(e) the blank split is by node_type: 1 Preamble (25) and 2 Line Items (22, 23)."""
        sheet = self._seed_multi()
        summ = classify.get_freeze_summary(self.boq, sheet, "Electrical")
        self.assertEqual(summ["uncategorised_preambles"], 1)
        self.assertEqual(summ["uncategorised_line_items"], 2)

    def test_single_discipline_counts_unchanged(self):
        """(d) COMPAT PIN -- a single-discipline (Electrical) sheet counts exactly as the old
        get_sheet_categories-emptiness behaviour: 30 categorised (not blank), 31 Needs review
        (blank line item), 32 no-record (blank preamble)."""
        sheet = "FZS " + frappe.generate_hash(length=6)
        sd = _new_sheet(self.boq, sheet)
        p = _node(self.boq, sd, "Preamble", 30, None, "SECTION", 1, level=0)
        _node(self.boq, sd, "Line Item", 31, p, "review li", 2)
        _node(self.boq, sd, "Preamble", 32, None, "UNCAT SECTION", 3, level=0)
        frappe.db.commit()
        persist.write_row_categories(self.boq, sheet, 1, "Electrical", [_cat_row(30)])  # auto-accepted
        persist.write_row_categories(
            self.boq, sheet, 1, "Electrical",
            [_cat_row(31, rule_category_id="", ai_category_id="", final_category_id="",
                      routing="Needs review")],
        )
        # 32 -> no record.
        summ = classify.get_freeze_summary(self.boq, sheet, "Electrical")
        self.assertEqual(summ["uncategorised_preambles"], 1)   # row 32 (no record)
        self.assertEqual(summ["uncategorised_line_items"], 1)  # row 31 (needs review)
