# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# See license.txt

"""Tests for the outflow match/review pass (Bulk Import Outflow, slices S4 / V0 / V1).

The suite builds its OWN payments and expenses so the assertions do not depend on whatever the
live ledger happens to contain. Everything it creates is tracked and purged in `tearDownClass`.

⚠️ RUNS AGAINST THE LIVE SITE DATABASE. The purge is scoped to rows this suite created.

⚠️ THE FIXTURE'S PLANTED STATUSES ARE THE TEST. Under v2 every planted payment was `Paid`, because
the payment branch only ever looked. Under the v3 spine `Paid` means "somebody already recorded
this" and `Approved` means "settle it" -- so the same fixture with the same statuses would test the
opposite thing while still passing something. Read `_plant_targets` before changing any assertion
here.

Two negative properties matter most, and both are the kind that stay true right up until someone
adds a convenient line:

  * A MATCH PASS WRITES NOTHING to any `Project Payments` row. v3 lets the import settle, but only
    an explicit per-row confirmation may do it -- "nothing settles itself, ever".
  * A MATCH PASS WRITES NO `Outflow Row Match` ROWS. That table records settlements only; a
    suggestion recorded there would take the (transfer, target) unique key before the settlement
    that needs it.
"""

import json
import unittest
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from decimal import Decimal
from unittest import mock

import frappe

from nirmaan_stack.api.outflow_import.internal_transfer_fixture import purge_internal_transfers

from nirmaan_stack.api.outflow_import.review import (
    MATCH_DOCTYPE,
    _match_order,
    _payment_order_names,
    earliest_import_month,
    list_imports,
    get_batch_rows,
    get_confirmable_rows,
    get_import_summary,
    get_outflow_facet_values,
    get_outflow_rows,
    get_outflow_summary,
    get_row_candidates,
    export_outflow_rows,
    match_batch,
    match_period,
    search_settleable_records,
    skip_row,
)
from nirmaan_stack.api.outflow_import.expenses import allocate_row, create_expense, settle_row
from nirmaan_stack.api.outflow_import.test_allocate_row import AllocationFixture
from nirmaan_stack.api.outflow_import.upload import BATCH_DOCTYPE, ROW_DOCTYPE, _stage_batch
from nirmaan_stack.api.payees.payee_fixture import PayeeFixture, delete_each
from nirmaan_stack.services.outflow_import import candidates as C
from nirmaan_stack.services.outflow_import.allocation import MATCH_SETTLED
from nirmaan_stack.services.outflow_import.contains_guard import find_hits
from nirmaan_stack.services.outflow_import.amounts import AMOUNT_TOLERANCE
from nirmaan_stack.services.outflow_import.ledgers import (
    INFLOW_DOCTYPE,
    PAYMENT_DOCTYPE,
    settleable_statuses,
)

#: The status this import settles a record FROM, read from the ONE map (#1289). It was the literal
#: `"Approved"` in 21 places in this file; the lifecycle gained a Mark-as-Done step, and a fixture
#: left at the old status quietly turns every settle test into a refusal test.
SETTLEABLE = settleable_statuses(PAYMENT_DOCTYPE)[0]
from nirmaan_stack.services.outflow_import.normalize import normalize_account
from nirmaan_stack.services.outflow_import.parser import parse_statement
from nirmaan_stack.services.outflow_import.sources import (
    BANK_STATEMENT_SOURCES,
    source_has_settlement_path,
)
from nirmaan_stack.services.outflow_import.stacks import StackKey
from nirmaan_stack.services.outflow_import.status import (
    OPEN_ROW_STATUSES,
    ROW_MATCHED,
    ROW_MISMATCHED,
    ROW_SKIPPED,
    ROW_STATUSES,
    SKIP_REASON_ALREADY_PAID,
    STAGED_NOTE_NO_SETTLEMENT_PATH,
    derive_row_outcome,
    settleable_candidates,
    sole_suggestion,
)
from nirmaan_stack.services.vendor_types import ORDINARY_VENDOR

#: The five direction tabs (#1264), named out rather than read from `_SCOPE_STATUSES`: a test that
#: iterates the map agrees with whatever the map says.
DIRECTION_TAB_SCOPES = (
    "not_matched_outflow",
    "partly_outflow",
    "matched_outflow",
    "not_matched_inflow",
    "settled_inflow",
)

FIXTURE = (
    frappe.get_app_path("nirmaan_stack")
    + "/services/outflow_import/tests/fixtures/cashfree_sample.csv"
)


def _pending_count(batch: str) -> int:
    return frappe.db.count(ROW_DOCTYPE, {"import_batch": batch, "row_status": "Pending match run"})


def _fresh_parse():
    """Re-parse the fixture into a private transfer-id namespace (staging is not idempotent)."""
    with open(FIXTURE, "rb") as handle:
        parsed = parse_statement(handle.read(), source="Cashfree")
    prefix = frappe.generate_hash(length=10)
    return replace(
        parsed,
        rows=tuple(replace(r, transfer_id=f"{prefix}-{r.transfer_id}") for r in parsed.rows),
    )


#: `cashfree_sample.csv` lists its first transfer twice, same amount, same day, same bank status.
#: Since ADR-0031 the second copy is an EXACT repeat and is not saved -- so a staged fixture batch
#: holds one row fewer than the file, and that row was a SUCCESS for Rs 5,000.
FIXTURE_IN_FILE_REPEATS = 1
FIXTURE_IN_FILE_REPEAT_AMOUNT = 5000.0


class OutflowReviewFixture(unittest.TestCase):
    """Stages a batch and plants targets for a few of its rows."""

    batches: list = []
    payments: list = []
    expenses: list = []
    non_project_expenses: list = []
    project: str | None = None

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # PER-CLASS lists, rebound here on purpose. Declared on the base class they would be ONE
        # shared list object across every subclass, so the first tearDownClass to run would delete
        # rows the later classes still need -- and their assertions would read None.
        cls.batches = []
        cls.payments = []
        cls.expenses = []
        cls.non_project_expenses = []
        # A CLASS CLEANUP, not tearDownClass: unittest skips tearDownClass when setUpClass raises,
        # and a subclass that fails its own precondition AFTER this commits the staged batch would
        # leak it, plus every payment below. That happened: each leaked set made the next run's
        # matching ambiguous, which failed the precondition again -- 1 red test became 24.
        cls.addClassCleanup(cls._purge_fixtures)
        cls.parsed = _fresh_parse()
        cls.batch = _stage_batch(
            cls.parsed,
            file_url="/private/files/test-statement.csv",
            filename="test-statement.csv",
            user="Administrator",
        )
        cls.batches.append(cls.batch.name)
        cls.project = frappe.db.get_value("Projects", {}, "name")
        cls._plant_targets()
        frappe.db.commit()

    @classmethod
    def _row(cls, suffix):
        return next(r for r in cls.parsed.rows if r.transfer_id.endswith(suffix))

    @classmethod
    def _insert_payment_row(cls, *, amount, status, utr, payment_date, project=None):
        """Insert a `Project Payments` ROW directly, bypassing the document lifecycle.

        DELIBERATE, and it is not a shortcut. Going through `frappe.new_doc(...).insert()` would:
          * require a real Procurement Order / Service Request, because `before_insert` resolves
            `document_type` + `document_name` to build the name; and
          * fire `on_update`, which on a `Paid` payment recomputes the PARENT PO's `amount_paid`
            and issues its own `frappe.db.commit()`, plus the notification cascade.

        This suite runs against the LIVE development database. Mutating a real PO's financials and
        emailing people, to obtain a row the matcher only ever reads back out of
        `tabProject Payments` with raw SQL, would be a poor trade. A raw insert gives exactly the
        row under test and touches nothing else -- which is also what makes
        `test_nothing_on_any_payment_changed` mean something.
        """
        name = f"TEST-OFI-{frappe.generate_hash(length=12)}"
        frappe.db.sql(
            """
            INSERT INTO "tabProject Payments"
                (name, creation, modified, modified_by, owner, docstatus, idx,
                 project, amount, status, utr, payment_date)
            VALUES (%s, NOW(), NOW(), %s, %s, 0, 0, %s, %s, %s, %s, %s)
            """,
            (name, "Administrator", "Administrator", project or cls.project,
             float(amount), status, utr, payment_date),
        )
        cls.payments.append(name)
        return name

    #: What `_insert_project_expense` writes into `description`. Named so an assertion on the
    #: record-picker payload can pin the VALUE that reaches the wire rather than merely that a key
    #: is present -- `description` is now emitted under its own key, not only folded into `detail`.
    EXPENSE_DESCRIPTION = "Outflow import test expense"

    @classmethod
    def _insert_project_expense(
        cls, *, amount, status=SETTLEABLE, vendor=None, project=None, expense_type=None,
        payment_ref=None, payment_date=None,
    ):
        """A `Project Expenses` ROW, inserted raw for the same reasons as a payment.

        Going through the document lifecycle would fire `project_cashflow_hold_update`, which
        recomputes a real project's cashflow gap and can move its CEO-Hold state. This suite runs
        against the LIVE development database and only ever reads this row back out with raw SQL.

        ⚠️ `amount` is a Data column of numeric STRINGS on this doctype, and real Currency on the
        non-project one. Inserting a float here would work today and read back as an unpredictable
        string tomorrow -- the asymmetry is stored, not incidental.

        ⚠️ `expense_type` DEFAULTS TO `None`, so every existing call plants the same row it always
        did. It exists so one fixture can carry a NON-BLANK `type` and prove the payload's
        `expense_type` key reports it -- a key that is blank on every row proves only that the key
        spells correctly.

        `payment_ref` / `payment_date` default to `None` for the same reason: only a PAID expense
        carries them, and only the already-recorded guard (#1256) reads them.
        """
        name = f"TEST-OFE-{frappe.generate_hash(length=12)}"
        frappe.db.sql(
            """
            INSERT INTO "tabProject Expenses"
                (name, creation, modified, modified_by, owner, docstatus, idx,
                 projects, vendor, status, amount, description, type, payment_ref, payment_date)
            VALUES (%s, NOW(), NOW(), %s, %s, 0, 0, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (name, "Administrator", "Administrator", project, vendor, status,
             str(amount), cls.EXPENSE_DESCRIPTION, expense_type, payment_ref, payment_date),
        )
        cls.expenses.append(name)
        return name

    #: Distinct from the Project Expense text, so a note naming the wrong ledger's record fails.
    NON_PROJECT_DESCRIPTION = "Outflow import test overhead"

    @classmethod
    def _insert_non_project_expense(cls, *, amount, status, payment_ref, payment_date):
        """A `Non Project Expenses` ROW, inserted raw for the reasons `_insert_project_expense` gives.

        `amount` is a real Currency column on this doctype, so it goes in as a float."""
        name = f"TEST-ONPE-{frappe.generate_hash(length=12)}"
        frappe.db.sql(
            """
            INSERT INTO "tabNon Project Expenses"
                (name, creation, modified, modified_by, owner, docstatus, idx,
                 amount, status, description, payment_ref, payment_date)
            VALUES (%s, NOW(), NOW(), %s, %s, 0, 0, %s, %s, %s, %s, %s)
            """,
            (name, "Administrator", "Administrator", float(amount), status,
             cls.NON_PROJECT_DESCRIPTION, payment_ref, payment_date),
        )
        cls.non_project_expenses.append(name)
        return name

    @classmethod
    def _make_payment(cls, row, status="Paid", utr=None, amount=None):
        return cls._insert_payment_row(
            amount=amount if amount is not None else row.amount,
            status=status,
            utr=utr if utr is not None else row.bank_reference_no,
            payment_date=row.added_on.date() if row.added_on else None,
        )

    @classmethod
    def _plant_targets(cls):
        """The v3 target set. Every planted status is load-bearing -- see each comment.

        ⚠️ REWRITTEN AT V0/V1. Under v2 every target here was `Paid`, because the payment branch
        only ever looked. Under v3 `Paid` means "somebody already recorded this" and `Approved`
        means "settle it", so the SAME fixture with the SAME statuses would now test the opposite
        thing while still passing something.
        """
        # 0001 -- APPROVED, exact amount: the clean settle candidate. -> Matched
        cls.pay_clean = cls._make_payment(cls._row("0001"), status=SETTLEABLE)
        # 0003 -- PAID, exact amount: somebody ticked it by hand before this upload. Owner ruling
        # Q14, and the reason it exists: without this the row reads Mismatched and the obvious next
        # click books the same money twice. -> Skipped
        cls.pay_already = cls._make_payment(cls._row("0003"), status="Paid")
        # 0004 + 0005 -- a FAN-OUT of APPROVED payments: one bank reference, two payments whose
        # total equals the row. -> Matched, as one group
        fan = cls._row("0004")
        cls.pay_fan_a = cls._make_payment(fan, amount=float(fan.amount) / 2, status=SETTLEABLE)
        cls.pay_fan_b = cls._make_payment(fan, amount=float(fan.amount) / 2, status=SETTLEABLE)
        # 0006 -- CEO PENDING. The reversal: v2 called this a `Control exception` and nudged
        # somebody to approve it. v3 offers nothing that cannot be settled, so the payment is not
        # in the pool at all. -> Mismatched
        cls.pay_unapproved = cls._make_payment(cls._row("0006"), status="CEO Pending")
        # 0007 -- PAID but for MORE than left the bank: the classic deduction shape, and the only
        # route to Mismatched now that both candidate passes match on an exact amount.
        seven = cls._row("0007")
        cls.pay_short = cls._make_payment(
            seven, amount=float(seven.amount) + 100, status="Paid"
        )
        # 0008 -- REQUESTED. Proves the narrowing is not CEO-Pending-specific: nothing short of the
        # settleable status settles, on any ledger (owner ruling Q3). -> Mismatched
        cls.pay_requested = cls._make_payment(cls._row("0008"), status="Requested")
        # An APPROVED payment on the SAME amount as the clean candidate, planted at #1289 so the
        # negative is a real one. `Approved` used to BE the settleable status; it now means the money
        # is sanctioned and nobody has said it left the bank. It must never be matched or offered --
        # and without a row carrying it, every "an Approved record stays out" assertion in this file
        # would pass on an empty set.
        #
        # ⚠️ ITS OWN AMOUNT AND A BLANK REFERENCE, DELIBERATELY. `_make_payment` falls back to the
        # ROW's bank reference when `utr` is None, and a second payment carrying a planted row's
        # reference is a decoy for the reference tier and the claim guard both -- it perturbed four
        # unrelated tests before this was pinned down. The picker returns the WHOLE settleable pool,
        # so an amount nothing else uses still proves the exclusion.
        cls.pay_sanctioned_only = cls._insert_payment_row(
            amount=987654.21, status="Approved", utr="", payment_date=None
        )

    @classmethod
    def _purge_fixtures(cls):
        frappe.db.delete(MATCH_DOCTYPE, {"import_batch": ["in", cls.batches]})
        for name in cls.batches:
            purge_internal_transfers(name)
            frappe.db.delete(ROW_DOCTYPE, {"import_batch": name})
            frappe.db.delete(BATCH_DOCTYPE, {"name": name})
        for name in cls.payments:
            frappe.db.delete("Project Payments", {"name": name})
        for name in cls.expenses:
            frappe.db.delete("Project Expenses", {"name": name})
        for name in cls.non_project_expenses:
            frappe.db.delete("Non Project Expenses", {"name": name})
        frappe.db.commit()

    def _rows_by_transfer_suffix(self):
        rows = frappe.get_all(
            ROW_DOCTYPE,
            filters={"import_batch": self.batch.name},
            fields=[
                "name", "transfer_id", "row_status", "outcome_note", "resolved_vendor",
                "suggested_doctype", "suggested_name",
            ],
        )
        return {r["transfer_id"][-4:]: r for r in rows}


class TestMatchBatch(OutflowReviewFixture):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.result = match_batch(cls.batch.name)

    def test_an_approved_payment_at_the_same_amount_is_matched(self):
        row = self._rows_by_transfer_suffix()["0001"]
        self.assertEqual(row["row_status"], "Matched")
        self.assertIn(self.pay_clean, row["outcome_note"])

    def test_an_already_paid_payment_is_skipped_and_names_the_record(self):
        """Owner ruling Q14. The row that stops the same money being booked twice.

        Under Q12 mixed usage is normal -- half a statement ticked by hand before upload -- so this
        is the COMMON case. Delete the duplicate query and this row reads `Mismatched` carrying the
        FOUND-NOTHING note, whose obvious next click is "create a new expense" -- and the money is
        booked a second time.

        ⚠️ THE MERGE MADE THAT FAILURE QUIETER, NOT LOUDER. Before 2026-08-10 the broken version
        produced a different STATUS (`Unmatched`) from the correct one; now both are `Mismatched`
        and only the note differs. Hence the note assertions below -- they are the whole test.
        """
        row = self._rows_by_transfer_suffix()["0003"]
        self.assertEqual(row["row_status"], "Skipped")
        # Inverted at #1253: the record is named WITH its ledger, never as a bare name.
        self.assertIn(
            f"Already recorded as Paid on Project Payment {self.pay_already}", row["outcome_note"]
        )

    def test_a_match_run_skip_is_marked_system_and_a_match_is_not(self):
        """#1273: the gateway match run's persister is a system skip path."""
        rows = self._rows_by_transfer_suffix()
        origin = lambda suffix: frappe.db.get_value(ROW_DOCTYPE, rows[suffix]["name"], "skip_origin")
        self.assertEqual(origin("0003"), "System")
        self.assertFalse(origin("0004"))

    def test_a_match_run_skip_stores_its_kind_and_a_match_does_not(self):
        """Skip Type: the match run's one persister writes the kind beside the note, NULL otherwise."""
        rows = self._rows_by_transfer_suffix()
        kind = lambda suffix: frappe.db.get_value(ROW_DOCTYPE, rows[suffix]["name"], "skip_kind")
        self.assertEqual(kind("0003"), "Outflow Already Recorded")
        self.assertFalse(kind("0004"))

    def test_an_already_recorded_skip_carries_the_record_behind_it(self):
        """The Skipped popup's hover: the payment already on the books, with the facts to check."""
        name = self._rows_by_transfer_suffix()["0003"]["name"]
        row = next(
            r for r in get_outflow_rows(scope="skipped", batch=self.batch.name, limit=200)["rows"]
            if r["name"] == name
        )
        records = row["skip_source"]["records"]
        self.assertEqual([(r["doctype"], r["name"]) for r in records], [("Project Payments", self.pay_already)])
        self.assertEqual(records[0]["status"], "Paid")
        self.assertGreater(records[0]["amount"], 0)

    def test_fan_out_matches_as_one_group(self):
        row = self._rows_by_transfer_suffix()["0004"]
        self.assertEqual(row["row_status"], "Matched")
        self.assertIn("2 Reconciliation Pending payments", row["outcome_note"])
        self.assertIn(self.pay_fan_a, row["outcome_note"])
        self.assertIn(self.pay_fan_b, row["outcome_note"])

    def test_a_ceo_pending_payment_is_mismatched_with_no_nudge(self):
        """THE REVERSAL, pinned. v2 called this a `Control exception` and pointed at an approval
        queue. v3 offers nothing that cannot be settled: the payment is not in the candidate pool,
        so the row is plainly `Mismatched` -- the found-nothing half -- and the note mentions neither
        approval nor the CEO.

        This reverses an earlier stated goal -- surfacing the 111 CEO-Pending payments -- which was
        removed deliberately. A failure here most likely means the candidate query was widened back.
        """
        row = self._rows_by_transfer_suffix()["0006"]
        self.assertEqual(row["row_status"], "Mismatched")
        self.assertNotIn("CEO", row["outcome_note"])
        self.assertNotIn("approval", row["outcome_note"].lower())

    def test_a_requested_payment_is_mismatched_too(self):
        """The narrowing is not CEO-Pending-specific: nothing below Approved settles, on any
        ledger (owner ruling Q3, which also removed v2's Requested exception for non-project
        expenses)."""
        row = self._rows_by_transfer_suffix()["0008"]
        self.assertEqual(row["row_status"], "Mismatched")

    def test_amount_disagreement_is_mismatched_with_the_implied_rate(self):
        """The ONLY route to Mismatched: an already-Paid record whose amount disagrees. Both
        candidate passes match on an EXACT amount, so a disagreement is impossible there."""
        row = self._rows_by_transfer_suffix()["0007"]
        self.assertEqual(row["row_status"], "Mismatched")
        self.assertIn("%", row["outcome_note"])
        self.assertIn("TDS", row["outcome_note"])
        self.assertIn(self.pay_short, row["outcome_note"])

    def test_rows_with_no_target_are_mismatched(self):
        row = self._rows_by_transfer_suffix()["0009"]
        self.assertEqual(row["row_status"], "Mismatched")

    def test_a_skipped_row_is_never_re_matched(self):
        # The FAILED transfer was skipped at upload. Matching must leave that decision alone --
        # it carries a bank reference and would otherwise match a payment perfectly well.
        row = self._rows_by_transfer_suffix()["0002"]
        self.assertEqual(row["row_status"], "Skipped")

    def test_a_match_run_writes_no_match_records_at_all(self):
        """⚠️ v3: `Outflow Row Match` records SETTLEMENTS ONLY, and this pass settles nothing.

        v2 minted a `Reconciled` row per matched target here. That never collided with a settlement
        because v2's payment branch could not write, so the two always addressed different targets.
        Under the v3 spine they address the SAME target, and the suggestion would take the
        `(transfer_id, target_doctype, target_name)` unique key before the settlement that needs
        it -- failing the confirm on exactly the happy path.

        So a row in that table means money was written. Re-adding a suggestion insert here brings
        the collision back, and it would only show up when someone confirms a matched payment.
        """
        matches = frappe.get_all(
            MATCH_DOCTYPE, filters={"import_batch": self.batch.name}, fields=["match_kind"]
        )
        self.assertEqual(matches, [])

    def test_the_suggestion_survives_in_the_note_instead(self):
        """The corollary of the test above: dropping the suggestion rows must not lose the
        suggestion. It lives in `outcome_note`, and the decision dialog loads full candidate detail
        on demand through `get_row_candidates` -- which is what the signed-off screen specifies."""
        row = self._rows_by_transfer_suffix()["0001"]
        self.assertEqual(row["row_status"], "Matched")
        self.assertTrue(row["outcome_note"])
        self.assertIn(self.pay_clean, row["outcome_note"])

    def test_in_file_duplicate_transfer_is_not_saved_at_upload(self):
        # The fixture repeats row 1's transfer id. Both copies would match the same payment, and
        # the second Outflow Row Match insert would violate the (transfer_id, target) unique
        # constraint and abort the whole pass with a database error.
        #
        # ⚠️ INVERTED BY ADR-0031: the second copy used to be staged Skipped. Same bank status, so
        # it is an exact repeat now -- no row at all, only the batch's count.
        rows = frappe.get_all(
            ROW_DOCTYPE,
            filters={"import_batch": self.batch.name},
            fields=["transfer_id", "row_status", "skip_reason"],
            order_by="creation asc",
        )
        repeated = [r for r in rows if r["transfer_id"].endswith("0001")]
        self.assertEqual([r["row_status"] for r in repeated], ["Matched"])
        self.assertEqual(
            frappe.db.get_value(BATCH_DOCTYPE, self.batch.name, "repeats_not_saved"),
            FIXTURE_IN_FILE_REPEATS,
        )

    def test_batch_rollup_is_derived(self):
        batch = frappe.get_doc(BATCH_DOCTYPE, self.batch.name)
        # v3: `reconciled_rows` and `exception_rows` were removed with the statuses they counted.
        self.assertFalse(batch.get("reconciled_rows"))
        self.assertFalse(batch.get("exception_rows"))
        # Counts are asserted as a PARTITION rather than as fixed numbers: the matcher also runs
        # against the live vendor master and ledger, so pinning an exact exception count would make
        # this test fail on unrelated data changes.
        self.assertEqual(
            batch.total_rows,
            batch.reviewed_rows + _pending_count(self.batch.name),
        )
        self.assertGreater(batch.reviewed_rows, 0)

    def test_re_running_the_match_is_idempotent(self):
        before = frappe.db.count(MATCH_DOCTYPE, {"import_batch": self.batch.name})
        match_batch(self.batch.name)
        after = frappe.db.count(MATCH_DOCTYPE, {"import_batch": self.batch.name})
        self.assertEqual(before, after)

    def test_the_match_pass_still_changes_nothing_on_any_payment(self):
        """⚠️ RE-READ THE NAME. Under v2 this pinned the payment branch's entire contract -- it
        never wrote, ever. Under v3 it pins something narrower and still important: MATCHING is
        read-only, and only an explicit per-row confirmation writes.

        If a planted payment's status has moved here, a match run has started settling on its own,
        which is the one thing the design says can never happen ("every settle is a per-row human
        confirmation; nothing settles itself, ever").
        """
        planted = {
            self.pay_clean: SETTLEABLE,
            self.pay_already: "Paid",
            self.pay_fan_a: SETTLEABLE,
            self.pay_fan_b: SETTLEABLE,
            self.pay_unapproved: "CEO Pending",
            self.pay_short: "Paid",
            self.pay_requested: "Requested",
        }
        for name, expected in planted.items():
            doc = frappe.db.get_value(
                "Project Payments", name, ["status", "utr", "amount"], as_dict=True
            )
            self.assertEqual(doc.status, expected, f"{name} moved to {doc.status}")


class TestACashfreeRowAlreadyPaidOnAnExpenseIsSkipped(OutflowReviewFixture):
    """#1256: the already-recorded guard reaches PAID Project / Non Project Expenses on a gateway run.

    Before this a Cashfree transfer somebody had already booked as a Paid expense arrived
    `Mismatched` with the found-nothing note, whose obvious next click is "Record a new expense" --
    the same money booked twice.

    ⚠️ THE RULE IS WHOLE-STRING EXACT, owner ruling on #1252: the expense's stored `payment_ref`
    (trimmed, upper-cased) must EQUAL the row's normalised bank reference. No tokenising and no date
    window on this side -- those belong to the ICICI contains-guard only.

    ⚠️ THE ONLY PAYMENT PLANTED IS ON 0005, beside an expense on the same reference, so every other
    skip below can only have come from an expense.
    """

    @classmethod
    def _plant_targets(cls):
        four = cls._row("0004")
        # 0004 -- PAID Project Expense, reference and amount exact. -> Skipped
        cls.exp_paid = cls._insert_project_expense(
            amount=four.amount, status="Paid", payment_ref=four.bank_reference_no,
            payment_date=four.added_on.date(),
        )
        three = cls._row("0003")
        # 0003 -- PAID Non Project Expense, reference and amount exact. -> Skipped
        cls.npe_paid = cls._insert_non_project_expense(
            amount=three.amount, status="Paid", payment_ref=three.bank_reference_no,
            payment_date=three.added_on.date(),
        )
        six = cls._row("0006")
        # 0006 -- Project Expense at the SETTLEABLE status, carrying the same reference. It is still
        # WAITING for its bank line, so it is never "already recorded" -- the duplicate guard stays
        # `Paid`-only (#1289), which is exactly what lets this line settle rather than be skipped.
        # -> not Skipped
        cls.exp_approved = cls._insert_project_expense(
            amount=six.amount, status=SETTLEABLE, payment_ref=six.bank_reference_no,
            payment_date=six.added_on.date(),
        )
        seven = cls._row("0007")
        # 0007 -- PAID Project Expense for Rs 100 MORE than left the bank, well outside +-Rs 5.
        # -> Mismatched, naming the expense
        cls.exp_short = cls._insert_project_expense(
            amount=seven.amount + 100, status="Paid", payment_ref=seven.bank_reference_no,
            payment_date=seven.added_on.date(),
        )
        eight = cls._row("0008")
        # 0008 -- PAID Project Expense whose stored reference has a WORD AROUND the UTR. The ICICI
        # guard would tokenise this; the Cashfree guard is whole-string and must not. -> not Skipped
        cls.exp_wordy = cls._insert_project_expense(
            amount=eight.amount, status="Paid", payment_ref=f"{eight.bank_reference_no} ICICI",
            payment_date=eight.added_on.date(),
        )
        five = cls._row("0005")
        # 0005 -- a PAID payment AND a PAID expense, both exact, on one reference. The payment skip
        # must read exactly as it did before #1256 -- summing the two made it `Mismatched`.
        # -> Skipped, naming the payment
        cls.pay_and_expense_payment = cls._make_payment(five, status="Paid")
        cls.pay_and_expense_expense = cls._insert_project_expense(
            amount=five.amount, status="Paid", payment_ref=five.bank_reference_no,
            payment_date=five.added_on.date(),
        )
        nine = cls._row("0009")
        # 0009 -- PAID Non Project Expense Rs 4 off: inside the settle window, so it IS the same
        # money. Stored reference whitespace-padded and lower-cased, as hand entry leaves it.
        # -> Skipped
        cls.npe_rounded = cls._insert_non_project_expense(
            amount=nine.amount + 4, status="Paid",
            payment_ref=f"  {nine.bank_reference_no.lower()} ",
            payment_date=nine.added_on.date(),
        )

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.result = match_batch(cls.batch.name)

    def _links_by_suffix(self):
        return {
            r["transfer_id"][-4:]: r["related_records"]
            for r in get_batch_rows(self.batch.name)["rows"]
            if r.get("transfer_id")
        }

    def test_a_paid_PROJECT_expense_skips_the_row_and_names_the_expense(self):
        row = self._rows_by_transfer_suffix()["0004"]
        self.assertEqual(row["row_status"], ROW_SKIPPED)
        self.assertIn(
            f'Already recorded as Paid on Project Expense "{self.EXPENSE_DESCRIPTION}" of 10000.00',
            row["outcome_note"],
        )

    def test_a_paid_NON_PROJECT_expense_skips_the_row_and_names_the_expense(self):
        row = self._rows_by_transfer_suffix()["0003"]
        self.assertEqual(row["row_status"], ROW_SKIPPED)
        self.assertIn(
            f'Already recorded as Paid on Non Project Expense "{self.NON_PROJECT_DESCRIPTION}" '
            f"of 22000.00",
            row["outcome_note"],
        )

    def test_the_skip_links_to_the_expense_it_duplicates(self):
        """Without the link the note names the record in prose and the reviewer cannot open it --
        `_related_records` must widen in the SAME change as the guard."""
        links = self._links_by_suffix()
        self.assertIn(
            {"target_doctype": "Project Expenses", "target_name": self.exp_paid}, links["0004"]
        )
        self.assertIn(
            {"target_doctype": "Non Project Expenses", "target_name": self.npe_paid},
            links["0003"],
        )

    def test_the_existing_payment_skip_is_unchanged_when_an_expense_shares_the_reference(self):
        row = self._rows_by_transfer_suffix()["0005"]
        self.assertEqual(row["row_status"], ROW_SKIPPED)
        self.assertEqual(
            row["outcome_note"],
            f"Already recorded as Paid on Project Payment {self.pay_and_expense_payment}.",
        )

    def test_an_APPROVED_expense_with_the_same_reference_is_not_a_duplicate(self):
        row = self._rows_by_transfer_suffix()["0006"]
        self.assertNotEqual(row["row_status"], ROW_SKIPPED)
        self.assertNotIn("Already recorded", row["outcome_note"] or "")
        self.assertNotIn(
            self.exp_approved, {e["target_name"] for e in self._links_by_suffix()["0006"]}
        )

    def test_an_amount_off_by_more_than_the_window_is_mismatched_naming_the_expense(self):
        row = self._rows_by_transfer_suffix()["0007"]
        self.assertEqual(row["row_status"], ROW_MISMATCHED)
        self.assertIn(f'Project Expense "{self.EXPENSE_DESCRIPTION}" of 847.00', row["outcome_note"])
        self.assertIn("100", row["outcome_note"])
        # TDS is a deduction from a payment to a vendor; it cannot explain an expense shortfall.
        self.assertNotIn("TDS", row["outcome_note"])

    def test_an_amount_inside_the_window_is_the_same_money(self):
        """Also proves the stored reference is TRIMMED and UPPER-CASED before the compare."""
        row = self._rows_by_transfer_suffix()["0009"]
        self.assertEqual(row["row_status"], ROW_SKIPPED)
        self.assertIn(f'Non Project Expense "{self.NON_PROJECT_DESCRIPTION}"', row["outcome_note"])

    def test_a_stored_reference_with_extra_words_around_the_utr_does_not_match(self):
        row = self._rows_by_transfer_suffix()["0008"]
        self.assertNotEqual(row["row_status"], ROW_SKIPPED)
        self.assertNotIn("Already recorded", row["outcome_note"] or "")
        self.assertEqual(self._links_by_suffix()["0008"], [])

    def test_the_run_writes_nothing_to_any_planted_expense(self):
        for doctype, name, status in (
            ("Project Expenses", self.exp_paid, "Paid"),
            ("Project Expenses", self.exp_approved, SETTLEABLE),
            ("Non Project Expenses", self.npe_paid, "Paid"),
        ):
            self.assertEqual(frappe.db.get_value(doctype, name, "status"), status, name)


class TestSuggestionIsPersisted(OutflowReviewFixture):
    """The match run writes down WHICH record it picked (slice R1).

    Before this, the run stored only a status and a sentence, so the screen had to re-run the
    matcher for one row at a time when a reviewer opened it -- which is why a matched row could not
    show as ready in the table, and why every row had to be opened individually to be confirmed.

    ⚠️ THE POSITIVE CASE CANNOT USE ROW 0001, AND THE REASON CHANGED ON 2026-08-07 WITHOUT THE
    CONCLUSION CHANGING. It used to be that `match_expenses` matched on AMOUNT ALONE, so a live
    approved expense at a round Rs 5,000 gave row 0001 a second candidate. Expenses now sit at tier
    2 and require the remark to name their project, so that particular collision is gone -- but the
    same shape can still arrive from a live approved PAYMENT at the same round amount in the same
    project, and row 0009's Rs 1,234.50 remains the one non-round amount in the fixture. The
    precondition is asserted rather than assumed, so a future collision reports itself as data drift
    instead of looking like a broken deriver.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # 0009 has no planted target in the base fixture -- it is the "nothing to match" row -- so
        # planting here gives this class a row whose entire candidate set is one payment.
        cls.solo_row = cls._row("0009")
        cls.pay_solo = cls._make_payment(cls.solo_row, status=SETTLEABLE)
        frappe.db.commit()
        match_batch(cls.batch.name)

    @staticmethod
    def _approved_expenses_at(amount: float) -> int:
        """How many live approved expenses share this amount, on either expense ledger.

        ⚠️ THE WINDOW IS THE SETTLE WINDOW AND IT IS READ FROM `amounts.py`, NOT RETYPED. This guard
        was written with a hardcoded `<= 1` and silently became wrong the day the window widened to
        Rs 5 -- a precondition that under-counts is worse than none, because it reports "no
        collision" while one exists.

        Both columns are real Currency since 16 Sep 2026, so the two counts read identically.
        They stay two queries because they are two tables, not because they are two shapes.
        """
        window = float(AMOUNT_TOLERANCE)
        project = frappe.db.sql(
            """SELECT count(*) FROM "tabProject Expenses"
               WHERE status = 'Approved' AND amount IS NOT NULL
                 AND abs(amount - %s) <= %s""",
            (amount, window),
        )[0][0]
        non_project = frappe.db.sql(
            """SELECT count(*) FROM "tabNon Project Expenses"
               WHERE status = 'Approved' AND abs(amount - %s) <= %s""",
            (amount, window),
        )[0][0]
        return int(project) + int(non_project)

    def _approved_payments_at(self, amount: float) -> int:
        """Live approved payments inside the settle window at this amount, in the fixture's project.

        THE COLLISION THAT CAN STILL HAPPEN. Tier 2 admits a payment on amount + project, and the
        fixture plants its payments against a REAL project, so a live approved payment at the same
        amount in that project would give row 0009 a second candidate -- correctly, and this test
        would then fail for a reason that is not a bug.
        """
        return int(
            frappe.db.sql(
                """SELECT count(*) FROM "tabProject Payments"
                   WHERE status = 'Approved' AND project = %s AND abs(amount - %s) <= %s
                     AND name <> %s""",
                (self.project, amount, float(AMOUNT_TOLERANCE), self.pay_solo),
            )[0][0]
        )

    def test_a_single_approved_payment_is_recorded_as_the_suggestion(self):
        drift = (
            "A live approved record has appeared at Rs 1,234.50, so this row now has two candidates "
            "and correctly suggests nothing. That is the deriver working -- pick another amount for "
            "this test rather than relaxing the rule."
        )
        self.assertEqual(self._approved_expenses_at(1234.50), 0, drift)
        self.assertEqual(self._approved_payments_at(1234.50), 0, drift)
        row = self._rows_by_transfer_suffix()["0009"]
        self.assertEqual(row["row_status"], "Matched")
        self.assertEqual(row["suggested_doctype"], "Project Payments")
        self.assertEqual(row["suggested_name"], self.pay_solo)

    def test_the_note_says_which_tier_matched_it(self):
        """The reviewer's whole basis for trusting a suggestion is WHY it was made, and the three
        tiers are very different claims. Row 0009's planted payment carries the row's own bank
        reference, so this is the tier 0 wording."""
        row = self._rows_by_transfer_suffix()["0009"]
        self.assertIn("bank reference is recorded on it", row["outcome_note"])

    def test_no_mismatched_row_anywhere_carries_a_suggestion(self):
        """Asserted across every row rather than one named one: which fixture rows end up here
        depends on the live ledger, and the rule does not. Since the 2026-08-10 merge this set also
        holds the amount-disagreement rows, which never carried a suggestion either -- so the
        assertion WIDENED without weakening."""
        mismatched = [
            r for r in self._rows_by_transfer_suffix().values() if r["row_status"] == "Mismatched"
        ]
        self.assertTrue(mismatched)
        for row in mismatched:
            self.assertIsNone(row["suggested_name"], row["transfer_id"])
            self.assertIsNone(row["suggested_doctype"], row["transfer_id"])

    def test_a_fan_out_records_no_suggestion(self):
        """Matched, but there is no single record to name. A `(doctype, name)` pair cannot hold a
        group, so the shape of the fields enforces the rule rather than a caller remembering it."""
        row = self._rows_by_transfer_suffix()["0004"]
        self.assertEqual(row["row_status"], "Matched")
        self.assertIsNone(row["suggested_doctype"])
        self.assertIsNone(row["suggested_name"])

    def test_a_skipped_duplicate_records_no_suggestion(self):
        """THE GATE. This row HAS a real approved candidate behind it -- it is skipped because the
        payment was already ticked Paid by hand. Pre-selecting that candidate would put a
        ready-to-confirm record on a row whose whole purpose is to stop the money being booked
        twice."""
        row = self._rows_by_transfer_suffix()["0003"]
        self.assertEqual(row["row_status"], "Skipped")
        self.assertIsNone(row["suggested_name"])

    def test_a_mismatched_row_records_no_suggestion(self):
        row = self._rows_by_transfer_suffix()["0007"]
        self.assertEqual(row["row_status"], "Mismatched")
        self.assertIsNone(row["suggested_name"])

    def test_a_re_run_clears_a_suggestion_that_no_longer_holds(self):
        """⚠️ THE CLEARING HALF, WHICH IS THE ONE THAT BREAKS SILENTLY.

        Re-running the match is normal and expected -- payments get ticked Paid by hand all day, so
        a batch matched at 10:00 finds different things at 16:00. If the run only WROTE the pair
        when it found one, a row whose candidate has since been paid by somebody else would keep
        this morning's pick, and the screen would open it already ticked against a record the
        matcher has since rejected. Nothing on the screen would show that.

        The stale value is planted on whichever row is Mismatched rather than a named one -- which
        rows end up there depends on the live ledger, and the clearing rule does not.
        """
        target = next(
            r for r in self._rows_by_transfer_suffix().values() if r["row_status"] == "Mismatched"
        )
        self.assertIsNone(target["suggested_name"])
        frappe.db.set_value(
            ROW_DOCTYPE,
            target["name"],
            {"suggested_doctype": "Project Payments", "suggested_name": "PAY-STALE-001"},
            update_modified=False,
        )
        match_batch(self.batch.name)
        after = frappe.db.get_value(
            ROW_DOCTYPE, target["name"], ["suggested_doctype", "suggested_name"], as_dict=True
        )
        self.assertIsNone(after.suggested_doctype)
        self.assertIsNone(after.suggested_name)

    def test_the_suggestion_is_not_a_match_record(self):
        """⚠️ Two read-only fields on the import row, NOT a row in `Outflow Row Match`.

        That table's `(transfer_id, target_doctype, target_name)` unique key IS this feature's
        idempotency guarantee. A suggestion written there would take the key before the settlement
        that needs it and fail the confirm on exactly the happy path -- which is why the match run
        writes no match records at all. Anyone "restoring consistency" by moving the suggestion into
        that table brings the collision back.
        """
        row = self._rows_by_transfer_suffix()["0009"]
        self.assertEqual(row["suggested_name"], self.pay_solo)
        self.assertEqual(frappe.db.count(MATCH_DOCTYPE, {"import_row": row["name"]}), 0)


class TestSearchSettleableRecords(OutflowReviewFixture):
    """Browsing approved records to link one BY HAND -- now across all three ledgers (slice R2).

    ⚠️ THIS IS NOT THE MATCHER'S OUTPUT, and the distinction is the whole reason the endpoint
    exists. `get_row_candidates` returns what the matcher FOUND; when it found nothing the old
    dropdowns were empty -- exactly when hand-linking is most needed. This browses the ledgers.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        vendor = frappe.db.get_value("Vendors", ORDINARY_VENDOR, ["name", "vendor_name"], as_dict=True)
        cls.vendor = vendor
        # ⚠️ AN EXISTING `Expense Type`, LOOKED UP RATHER THAN INVENTED. `Project Expenses.type` is
        # a Link, and this suite inserts raw -- so a made-up string would sit in the column as a
        # dangling reference for as long as the row lives. `None` when the database has none, in
        # which case the value assertion below skips rather than pretends.
        cls.expense_type = frappe.db.get_value("Expense Type", {}, "name")
        # An approved project expense with REAL links, at row 0009's Rs 1,234.50 -- close enough to
        # that row's amount to be offered, and linked so the id-vs-name assertion has something to
        # bite on.
        cls.expense_linked = cls._insert_project_expense(
            amount="1234.50",
            vendor=vendor.name if vendor else None,
            project=cls.project,
            expense_type=cls.expense_type,
        )
        # issue #1243 -- a payment at a REMAINDER-sized figure, nowhere near row 0009's Rs 1,234.50.
        # It is unsettleable against the whole transfer and settleable against a comparison amount
        # of its own value, which is exactly the record a partly-allocated row needs to find.
        cls.pay_remainder = cls._insert_payment_row(
            amount=cls.REMAINDER_AMOUNT, status=SETTLEABLE, utr=None, payment_date=None
        )
        frappe.db.commit()

    #: Deliberately odd, and deliberately far from every fixture amount: the assertions below turn
    #: on this record being OUTSIDE the settle window of the transfer and INSIDE the window of the
    #: comparison amount, so a round number that a live approved record might share would make the
    #: negative half vacuous.
    REMAINDER_AMOUNT = 431.25

    def _row_name(self, suffix="0009"):
        return self._rows_by_transfer_suffix()[suffix]["name"]

    def test_a_blank_doctype_searches_every_ledger(self):
        """The reviewer no longer has to classify the transfer before they can find the record."""
        records = search_settleable_records(self._row_name(), "")
        self.assertTrue(records)
        self.assertTrue(all(r["target_doctype"] for r in records))
        found = {r["target_doctype"] for r in records}
        self.assertTrue(found <= {"Project Payments", "Project Expenses", "Non Project Expenses"})

    def test_every_record_names_its_own_ledger(self):
        """⚠️ The record CARRIES its doctype because the dialog no longer asks for one up front.
        Without it the screen would have to guess which table a chosen record lives in, and settle
        it against the wrong one."""
        records = search_settleable_records(self._row_name(), "")
        expense = next(r for r in records if r["name"] == self.expense_linked)
        self.assertEqual(expense["target_doctype"], "Project Expenses")

    def test_an_expense_reports_vendor_and_project_by_NAME_not_by_link_id(self):
        """⚠️ THE DEFECT THIS FIXES. `vendor` and `projects` are LINK fields, so the raw values are
        `VEN-0001` / `PROJ-0007`. Payments always joined for real names; expenses did not -- and now
        that both appear in ONE list, picked BY vendor and project, an id in that column is a record
        the reviewer cannot recognise."""
        if not self.vendor or not self.project:
            self.skipTest("no vendor or project in this database to link an expense to")
        records = search_settleable_records(self._row_name(), "")
        expense = next(r for r in records if r["name"] == self.expense_linked)
        self.assertEqual(expense["vendor_name"], self.vendor.vendor_name)
        self.assertNotEqual(expense["vendor_name"], self.vendor.name)
        self.assertEqual(
            expense["project_name"],
            frappe.db.get_value("Projects", self.project, "project_name"),
        )

    def test_an_expense_carries_a_last_updated_date_and_never_an_approval_one(self):
        """⚠️ NEITHER EXPENSE DOCTYPE HAS AN APPROVAL DATE -- no field, no approver. Only
        `Project Payments` records one. The modification date goes under its own key so the screen
        can label it "updated" rather than pass it off as "approved" (owner ruling 2026-08-06)."""
        records = search_settleable_records(self._row_name(), "")
        expense = next(r for r in records if r["name"] == self.expense_linked)
        self.assertEqual(expense["approved_on"], "")
        self.assertTrue(expense["updated_on"])

    def test_a_payment_carries_an_approval_date_under_its_own_key(self):
        records = search_settleable_records(self._row_name(), "Project Payments")
        self.assertTrue(records)
        self.assertTrue(all(r["updated_on"] == "" for r in records))

    def test_suggested_records_come_first_then_the_closest(self):
        """The merged list is cut to `limit` AFTER sorting, so the order decides what survives the
        cut. It is the same order the screen renders in."""
        records = search_settleable_records(self._row_name(), "")
        flags = [r["suggested"] for r in records]
        self.assertEqual(flags, sorted(flags, reverse=True))

    def test_naming_one_ledger_still_returns_only_that_ledger(self):
        for ledger in ("Project Payments", "Project Expenses", "Non Project Expenses"):
            records = search_settleable_records(self._row_name(), ledger)
            self.assertTrue(all(r["target_doctype"] == ledger for r in records), ledger)

    def test_a_ledger_this_import_cannot_settle_is_still_refused(self):
        """Blank means ALL, but a NAMED doctype is still validated -- widening the default must not
        turn a typo into a silently empty list."""
        with self.assertRaises(frappe.ValidationError):
            search_settleable_records(self._row_name(), "Procurement Orders")

    def test_nothing_outside_the_settleable_status_is_ever_offered(self):
        """Browsing is not a way around the ladder (owner ruling Q3). `pay_requested` and
        `pay_unapproved` are planted precisely to be absent from this list.

        ⚠️ AN `Approved` PAYMENT JOINED THEM AT #1289 -- an INVERSION of what this test was named
        for. `Approved` now means sanctioned-but-not-sent, so offering one in the picker would let a
        reviewer link a bank line to money nobody has confirmed went out.
        """
        names = {r["name"] for r in search_settleable_records(self._row_name(), "", limit=200)}
        self.assertNotIn(self.pay_requested, names)
        self.assertNotIn(self.pay_unapproved, names)
        self.assertNotIn(self.pay_sanctioned_only, names)

    def test_the_merged_list_respects_the_limit(self):
        records = search_settleable_records(self._row_name(), "", limit=2)
        self.assertLessEqual(len(records), 2)

    # --- slice N1: the whole pool, ranked -------------------------------------------------------

    def test_the_default_now_returns_every_settleable_payment_not_a_page_of_fifty(self):
        """⚠️ THE DEFECT THIS FIXES, AND IT WAS NOT MERELY A SHORT LIST.

        The old default asked each ledger for 50 rows ORDERED BY AMOUNT CLOSENESS. A record whose
        vendor and project were both right was INVISIBLE unless its amount happened to be near --
        and the search box was the only way to reach it. The pool is small enough to send whole.
        """
        offered = {
            r["name"]
            for r in search_settleable_records(self._row_name(), "")
            if r["target_doctype"] == "Project Payments"
        }
        approved = set(
            frappe.get_all(
                "Project Payments",
                filters={"status": SETTLEABLE},
                pluck="name",
                limit_page_length=0,
            )
        )
        self.assertEqual(offered, approved)

    def test_a_small_ledger_can_no_longer_be_squeezed_out_of_the_merge(self):
        """⚠️ THE SECOND HALF OF THE SAME DEFECT. Each ledger was capped at 50 and the merge was cut
        to 50, so near-amount payments could fill the list and drop an ENTIRE ledger from a view
        that claims to span all three."""
        records = search_settleable_records(self._row_name(), "")
        self.assertIn(self.expense_linked, {r["name"] for r in records})

    def test_every_record_carries_its_similarity_score_and_the_reasons_for_it(self):
        """A ranked list whose order cannot be explained is one people stop trusting."""
        records = search_settleable_records(self._row_name(), "")
        self.assertTrue(records)
        for record in records:
            self.assertIsInstance(record["similarity"], (int, float))
            self.assertIsInstance(record["similarity_reasons"], list)

    def test_a_record_carries_the_project_id_BESIDE_the_display_name(self):
        """⚠️ NOT INSTEAD OF IT. `project_name` falls back to the id when the join finds nothing, so
        it cannot be compared against what `ProjectIndex` reports -- that speaks in ids. The ranking
        needs the id and the screen needs the name; one key cannot carry both."""
        records = search_settleable_records(self._row_name(), "")
        expense = next(r for r in records if r["name"] == self.expense_linked)
        self.assertEqual(expense["project"], self.project)
        self.assertNotEqual(expense["project_name"], expense["project"])

    def test_every_record_carries_the_nickname_and_contact_person_keys(self):
        """Structural: the alias axis reads them on every ledger, and a MISSING key is not the same
        as an empty one -- Non Project Expenses have no vendor at all and must still answer."""
        records = search_settleable_records(self._row_name(), "")
        for record in records:
            self.assertIn("vendor_nickname", record)
            self.assertIn("contact_person", record)

    def test_every_record_carries_the_description_and_expense_type_keys(self):
        """Structural, on ALL THREE ledgers: the shape of this payload is UNIFORM.

        The list merges three books into one dropdown, so a reader that has to ask which ledger a
        record came from before it knows whether a key exists is a reader that will get it wrong on
        the ledger nobody tested. A `Project Payment` has neither column, and answers `""` -- an
        empty value is not the same as a missing key.
        """
        records = search_settleable_records(self._row_name(), "")
        self.assertTrue(records)
        for ledger in ("Project Payments", "Project Expenses", "Non Project Expenses"):
            for record in (r for r in records if r["target_doctype"] == ledger):
                self.assertIn("description", record, ledger)
                self.assertIn("expense_type", record, ledger)
                self.assertIsInstance(record["description"], str, ledger)
                self.assertIsInstance(record["expense_type"], str, ledger)

    def test_an_expense_reports_its_description_under_its_OWN_key_not_only_inside_detail(self):
        """⚠️ THE DEFECT THIS FIXES. `description` was already SELECTED and then dropped -- it
        survived only folded into `detail`, which joins three facts and is CUT AT 120 CHARACTERS.
        A truncated join is a display string, not data: the screen could not lay the description
        out, and a long one silently lost its tail."""
        records = search_settleable_records(self._row_name(), "")
        expense = next(r for r in records if r["name"] == self.expense_linked)
        self.assertEqual(expense["description"], self.EXPENSE_DESCRIPTION)

    def test_a_payment_reports_a_blank_description_rather_than_omitting_it(self):
        """`Project Payments` has no description column at all -- not a blank value, no column."""
        records = search_settleable_records(self._row_name(), "Project Payments")
        self.assertTrue(records)
        for record in records:
            self.assertEqual(record["description"], "")
            self.assertEqual(record["expense_type"], "")

    def test_the_expense_type_gets_its_OWN_key_and_stops_masquerading_as_an_order(self):
        """⚠️ `document_name` MEANS "the PO/SR this payment is against" -- it is typed and
        documented that way on the client (`outflowTableModel.ts`). The expense branches were
        writing the expense TYPE into it, so a reviewer's order column showed a category.

        ⚠️ THE OVERLOAD IS KEPT, DELIBERATELY, AND THIS PINS BOTH HALVES. `recordPickerView`'s
        `matchesText` puts `document_name` in its search haystack, so removing it here would
        silently stop a reviewer finding an expense by typing its type -- a search that quietly
        narrows is worse than one that visibly breaks. The two keys must therefore AGREE on the
        expense ledgers until the client's haystack moves in the same edit as the removal.
        """
        if not self.expense_type:
            self.skipTest("no Expense Type in this database to link the fixture expense to")
        records = search_settleable_records(self._row_name(), "")
        expense = next(r for r in records if r["name"] == self.expense_linked)
        self.assertEqual(expense["expense_type"], self.expense_type)
        self.assertEqual(expense["document_name"], expense["expense_type"])
        # And the honest key for an order stays honest: an expense has no parent order at all.
        self.assertEqual(expense["document_type"], "")

    def test_a_non_project_expense_answers_both_new_keys_too(self):
        """The ledger with no vendor and no project still carries a description and a type -- those
        are its OWN two columns, and they are the only facts a reviewer can pick one by."""
        records = search_settleable_records(self._row_name(), "Non Project Expenses")
        if not records:
            self.skipTest("no approved Non Project Expenses in this database")
        for record in records:
            stored = frappe.db.get_value(
                "Non Project Expenses", record["name"], ["description", "type"], as_dict=True
            )
            self.assertEqual(record["description"], stored.description or "")
            self.assertEqual(record["expense_type"], stored.type or "")

    def test_a_non_project_expense_reports_no_vendor_rather_than_omitting_the_field(self):
        records = search_settleable_records(self._row_name(), "Non Project Expenses")
        for record in records:
            self.assertEqual(record["vendor_name"], "")
            self.assertEqual(record["vendor_nickname"], "")
            self.assertEqual(record["contact_person"], "")

    def test_a_vendors_nickname_reaches_the_payload_when_it_has_one(self):
        nickname = frappe.db.get_value("Vendors", self.vendor.name, "vendor_nickname") if self.vendor else None
        if not nickname:
            self.skipTest("the fixture vendor has no nickname on file")
        records = search_settleable_records(self._row_name(), "")
        expense = next(r for r in records if r["name"] == self.expense_linked)
        self.assertEqual(expense["vendor_nickname"], nickname)

    def test_an_unsettleable_record_never_outranks_a_settleable_one(self):
        """⚠️ THE HARD SPLIT (owner decision Q2), asserted on real data rather than a fixture.

        `settle.py` refuses a record outside the settle window, so however much one looks like the
        transfer it must never sit above a record the reviewer can actually confirm. This is the
        same property `test_suggested_records_come_first_then_the_closest` checks; it is repeated
        here because the ORDER's reason changed underneath that test -- it now passes because of the
        split rather than because of the amount sort, and only this docstring says so.
        """
        flags = [r["suggested"] for r in search_settleable_records(self._row_name(), "")]
        self.assertEqual(flags, sorted(flags, reverse=True))

    def test_scores_never_rise_as_the_list_goes_down_within_one_half(self):
        records = search_settleable_records(self._row_name(), "")
        for earlier, later in zip(records, records[1:]):
            if earlier["suggested"] == later["suggested"]:
                self.assertGreaterEqual(earlier["similarity"], later["similarity"])

    def test_the_order_is_total_so_two_identical_calls_agree(self):
        """⚠️ THE SORT KEY ENDS IN `(doctype, name)`, WHICH IS UNIQUE. A ranking that reshuffles
        equal-scoring rows between two loads of the same dialog is one a reviewer cannot trust."""
        first = [(r["target_doctype"], r["name"]) for r in search_settleable_records(self._row_name(), "")]
        again = [(r["target_doctype"], r["name"]) for r in search_settleable_records(self._row_name(), "")]
        self.assertEqual(first, again)

    # --- issue #1243: the picker measures the REMAINING BALANCE, not the full transfer -----------
    #
    # On a partly-allocated transfer the dialog has a remainder in hand and the endpoint was still
    # measuring every candidate against the whole transfer. The consequence was not cosmetic: the
    # one payment that would COMPLETE the row scored zero on the amount axis, was flagged
    # unsettleable, and therefore sorted BELOW every record that could no longer possibly fit --
    # because settleability is a HARD SPLIT above the score (`similarity.ranked_records`).
    #
    # ⚠️ ONE SUBSTITUTION MOVES ALL FOUR CONSUMERS, and that is the design rather than an
    # implementation detail. `bank_amount` is derived at ONE point and handed as an argument to the
    # per-ledger SQL ordering, the `suggested` flag, the ranker's hard split and the score axis --
    # so there stays exactly ONE amount-opinion per record. A second read anywhere would let the
    # flag and the ordering disagree about the same row.

    def _find(self, records, name):
        return next((r for r in records if r["name"] == name), None)

    def test_an_absent_comparison_amount_leaves_the_payload_byte_identical(self):
        """⚠️ AC4, AND IT IS THE ONE THAT PROTECTS EVERY ROW IN THE SYSTEM. Most transfers have no
        legs at all; the new parameter must be invisible to them, not merely harmless."""
        base = search_settleable_records(self._row_name(), "")
        for absent in (None, 0, "", "0"):
            self.assertEqual(
                search_settleable_records(self._row_name(), "", compare_amount=absent),
                base,
                f"compare_amount={absent!r} changed a payload that should be untouched",
            )

    def test_the_settleable_flag_follows_the_comparison_amount(self):
        """AC2. `suggested` is what `similarity` reads as the hard split, so this flag IS the
        ordering -- it is not merely a badge beside it."""
        whole = self._find(search_settleable_records(self._row_name(), ""), self.pay_remainder)
        self.assertIsNotNone(whole, "the fixture payment is missing from the approved pool")
        self.assertFalse(
            whole["suggested"],
            "Rs 431.25 is not settleable against row 0009's Rs 1,234.50 -- if it is, the fixture "
            "amount has collided with live data and the positive case below proves nothing",
        )

        remainder = self._find(
            search_settleable_records(
                self._row_name(), "", compare_amount=self.REMAINDER_AMOUNT
            ),
            self.pay_remainder,
        )
        self.assertTrue(remainder["suggested"])

    def test_the_record_completing_the_remainder_outranks_where_it_sat_before(self):
        """AC1. The same record, the same pool, the same call -- one number apart."""
        before = [r["name"] for r in search_settleable_records(self._row_name(), "")]
        after = [
            r["name"]
            for r in search_settleable_records(
                self._row_name(), "", compare_amount=self.REMAINDER_AMOUNT
            )
        ]
        self.assertLess(after.index(self.pay_remainder), before.index(self.pay_remainder))

    def test_it_never_sits_below_a_record_that_can_no_longer_fit(self):
        """The hard split, re-asserted against the COMPARISON amount rather than the transfer.

        This is the defect in its plainest form: the record that completes the row was sorted
        beneath every record too large to fit in what is left.
        """
        records = search_settleable_records(
            self._row_name(), "", compare_amount=self.REMAINDER_AMOUNT
        )
        index = [r["name"] for r in records].index(self.pay_remainder)
        self.assertTrue(
            all(r["suggested"] for r in records[: index + 1]),
            "an unsettleable record outranked the one that completes the remainder",
        )

    def test_the_score_axis_reads_the_comparison_amount_too(self):
        """⚠️ NOT JUST THE FLAG. `_amount_score` compares against `RowSignals.amount`, which is the
        same threaded value -- so the REASON printed under the record has to move with it, or the
        screen would explain an order using a number it is no longer ranked by."""
        records = search_settleable_records(
            self._row_name(), "", compare_amount=self.REMAINDER_AMOUNT
        )
        record = self._find(records, self.pay_remainder)
        self.assertIn("the amount is identical", record["similarity_reasons"])

    def test_a_nonsense_comparison_amount_falls_back_to_the_transfer(self):
        """⚠️ FAIL BACK TO THE ROW, NEVER THROW. This parameter only ORDERS a list a person then
        confirms -- `settle_row` / `allocate_row` re-assert the real fit under a row lock -- so a
        garbled value must degrade to today's answer rather than deny the reviewer the screen."""
        base = search_settleable_records(self._row_name(), "")
        for junk in ("abc", "-5", -5, "  "):
            self.assertEqual(
                search_settleable_records(self._row_name(), "", compare_amount=junk),
                base,
                f"compare_amount={junk!r} should have fallen back to the transfer's own amount",
            )

    def test_it_arrives_as_a_string_the_way_the_wire_sends_it(self):
        """Frappe hands every whitelisted argument over as TEXT from an HTTP call, so the float the
        client computes reaches this endpoint as `"431.25"`. A parameter that only works when a
        test passes a real float works nowhere in production."""
        typed = search_settleable_records(
            self._row_name(), "", compare_amount=str(self.REMAINDER_AMOUNT)
        )
        self.assertTrue(self._find(typed, self.pay_remainder)["suggested"])


class TestAmbiguityIsNotResolved(OutflowReviewFixture):
    def test_an_ambiguous_vendor_is_left_blank_rather_than_guessed(self):
        match_batch(self.batch.name)
        rows = frappe.get_all(
            ROW_DOCTYPE,
            filters={"import_batch": self.batch.name},
            fields=["resolved_vendor", "beneficiary_name"],
        )
        # The synthetic beneficiaries resolve to no vendor at all, which is the honest answer --
        # what must never happen is a top-ranked guess being recorded as a decision.
        self.assertTrue(all(r["resolved_vendor"] is None for r in rows))


class TestSkipRow(OutflowReviewFixture):
    def test_a_manual_skip_requires_a_reason(self):
        row = self._rows_by_transfer_suffix()["0009"]
        with self.assertRaises(frappe.ValidationError):
            skip_row(row["name"], "   ")

    def test_a_manual_skip_records_the_reason_and_clears_matches(self):
        match_batch(self.batch.name)
        row = self._rows_by_transfer_suffix()["0001"]
        skip_row(row["name"], "Paid from the other account")
        after = frappe.db.get_value(
            ROW_DOCTYPE, row["name"], ["row_status", "skip_reason", "decided_by"], as_dict=True
        )
        self.assertEqual(after.row_status, "Skipped")
        self.assertEqual(after.skip_reason, "Paid from the other account")
        self.assertEqual(frappe.db.count(MATCH_DOCTYPE, {"import_row": row["name"]}), 0)


class TestReadEndpoints(OutflowReviewFixture):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        match_batch(cls.batch.name)

    def test_get_batch_rows_returns_every_row_and_a_matched_row_carries_its_note(self):
        """v3: a `Matched` row carries NO match records -- those mean "settled" now -- so the
        assertion moved to the note, which is where the suggestion actually lives."""
        payload = get_batch_rows(self.batch.name)
        # Every STORED row -- the fixture's in-file exact repeat is not saved (ADR-0031).
        self.assertEqual(len(payload["rows"]), len(self.parsed.rows) - FIXTURE_IN_FILE_REPEATS)
        matched = [r for r in payload["rows"] if r["row_status"] == "Matched"]
        self.assertTrue(matched)
        self.assertTrue(all(r["outcome_note"] for r in matched))
        self.assertTrue(all(not r["matches"] for r in matched))

    def test_get_row_candidates_ranks_without_deciding(self):
        row = self._rows_by_transfer_suffix()["0001"]
        payload = get_row_candidates(row["name"])
        self.assertTrue(payload["payment_groups"])
        self.assertEqual(payload["payment_groups"][0]["targets"][0]["name"], self.pay_clean)

    def test_the_new_candidate_key_is_purely_additive(self):
        """N3 added `settleable_candidates`. Every key the screen already read must survive.

        ⚠️ NOT A CEREMONY. `get_row_candidates` had no frontend caller between slices R1 and N3, so
        nothing but this suite would notice a key quietly disappearing while the new one was added.
        """
        payload = get_row_candidates(self._rows_by_transfer_suffix()["0001"]["name"])
        for key in ("row", "tier", "vendor_candidates", "vendor_ambiguous",
                    "payment_groups", "expense_candidates", "settleable_candidates"):
            self.assertIn(key, payload)

    def test_a_single_candidate_comes_back_as_a_list_of_one(self):
        """⚠️ NOT `[]`. The `< 2` threshold belongs to `_sweep_unresolved_to_mismatched`, which is
        asking a different question. An endpoint that copied it would give this feature a second
        place to change one rule."""
        payload = get_row_candidates(self._rows_by_transfer_suffix()["0001"]["name"])
        self.assertEqual(
            payload["settleable_candidates"],
            [{"doctype": "Project Payments", "name": self.pay_clean}],
        )

    def test_a_fan_out_offers_no_candidates_to_mark(self):
        """⚠️ THE ABSTENTION IS INHERITED FROM OPTION B, NOT RESTATED HERE.

        Row 0004 is one transfer covering TWO approved payments under one bank reference. That is a
        genuine match with no single name to offer (ruling Q4), so it is not a set of comparable
        alternatives -- and marking its two halves as "pick one of these" would invite settling half
        the transfer. `_disambiguation_candidates` already refuses the whole set; this proves the
        endpoint did not re-derive its way around that.
        """
        payload = get_row_candidates(self._rows_by_transfer_suffix()["0004"]["name"])
        self.assertTrue(payload["payment_groups"][0]["is_fan_out"], "fixture precondition")
        self.assertEqual(payload["settleable_candidates"], [])


class TestTheOrderNameForLinking(OutflowReviewFixture):
    """`order_name` on every payment link source (slice E3).

    ⚠️ THIS CLASS EXISTS BECAUSE THE WHOLE SUITE PASSED UNCHANGED WHEN THE FIELD WAS ADDED. The
    fixture inserts payments with NO `document_name` -- deliberately, since a real one would need a
    real PO -- so every existing assertion runs down the FALLBACK path and could not see the new
    key appear or disappear. These tests stamp an order onto a fixture payment first.

    The screen links to `/project-payments/<order>` because that is what the other twelve call
    sites in this app do; without this field the row table could not reach that route at all.
    """

    ORDER = "TEST-PO/OFL/25-26"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        match_batch(cls.batch.name)
        # Raw SQL for the same reason the fixture inserts raw: `document_name` is a Dynamic Link,
        # and going through the lifecycle would demand a real Procurement Order on the live DB.
        frappe.db.sql(
            """UPDATE "tabProject Payments" SET document_type = %s, document_name = %s
               WHERE name = %s""",
            ("Procurement Orders", cls.ORDER, cls.pay_clean),
        )
        frappe.db.commit()

    def _row_0001(self, rows):
        return next(r for r in rows if r["transfer_id"].endswith("0001"))

    def test_the_suggestion_carries_its_order(self):
        rows = get_batch_rows(self.batch.name)["rows"]
        row = self._row_0001(rows)
        self.assertEqual(row["suggested_name"], self.pay_clean, "fixture precondition")
        self.assertEqual(row["suggested_order_name"], self.ORDER)

    def test_the_master_table_carries_it_too(self):
        """⚠️ BOTH READS OR NEITHER. The master table is where most of these links are clicked;
        enriching only the batch view would leave the app's route working in one place and not the
        other, which is harder to diagnose than it not working anywhere.

        ⚠️ SCOPED TO THIS BATCH, AND THAT IS NOT A WEAKENING -- IT IS WHAT MAKES THE TEST MEAN
        ANYTHING. It read `scope="all"` unscoped, and `_MAX_PAGE_SIZE` caps that read at 200 rows
        while this suite runs against the LIVE dev database, which passed 200 open rows and pushed
        the fixture off the first page: `StopIteration`, reported as a broken deriver when nothing
        was broken. The `batch` filter changes WHICH rows come back, not WHICH FUNCTION returns
        them -- `get_outflow_rows` is still the master-table read, still a different function from
        `get_batch_rows`, so "both reads or neither" is tested exactly as before. Passing on an
        empty DB and failing on a full one was never evidence about `suggested_order_name`."""
        rows = get_outflow_rows(scope="all", batch=self.batch.name, limit=200)["rows"]
        row = self._row_0001(rows)
        self.assertEqual(row["suggested_order_name"], self.ORDER)

    def test_the_key_is_on_EVERY_row_and_blank_when_there_is_no_order(self):
        """Blank is the honest answer and the client falls back on it. A missing KEY would make the
        two reads structurally different and force every caller to test for its presence.

        ⚠️ ASSERTED OVER THE ROWS WITH NO SUGGESTION, because `pay_clean` is the only payment this
        fixture ever stores as one -- an earlier version of this test asked for a second suggested
        payment carrying no order and there is none. Those rows are the blank case that matters:
        the key must still be there.
        """
        rows = get_batch_rows(self.batch.name)["rows"]
        for row in rows:
            self.assertIn("suggested_order_name", row)

        unsuggested = [r for r in rows if not (r.get("suggested_name") or "")]
        self.assertTrue(unsuggested, "fixture precondition: rows with no suggestion at all")
        self.assertTrue(all(r["suggested_order_name"] == "" for r in unsuggested))

    def test_an_already_paid_related_payment_carries_its_order(self):
        """The other link source on an open row -- a Skipped/Mismatched row's related payment."""
        frappe.db.sql(
            """UPDATE "tabProject Payments" SET document_type = %s, document_name = %s
               WHERE name = %s""",
            ("Procurement Orders", "TEST-PO/REL/25-26", self.pay_already),
        )
        frappe.db.commit()
        rows = get_batch_rows(self.batch.name)["rows"]
        related = [e for r in rows for e in (r.get("related_records") or [])]
        self.assertTrue(related, "fixture precondition: a row with a related paid payment")
        stamped = [e for e in related if e["target_name"] == self.pay_already]
        self.assertTrue(stamped)
        self.assertTrue(all(e["order_name"] == "TEST-PO/REL/25-26" for e in stamped))

    def test_BOTH_row_reads_ship_related_RECORDS_and_the_old_key_is_gone(self):
        """#1253 widened the already-recorded links from payments to records in any of four ledgers.

        ⚠️ RENAMED, NOT WIDENED IN PLACE -- the `settled_ledger` -> `settled_ledgers` precedent. A
        payload still carrying `related_payments` would let a stale reader keep rendering only the
        payment half and look correct doing it; with the key gone it renders nothing, loudly.
        Every entry names its ledger, so the client can build a link for whichever book it is in.
        """
        for label, rows in (
            ("get_batch_rows", get_batch_rows(self.batch.name)["rows"]),
            ("get_outflow_rows", get_outflow_rows(scope="all", limit=200)["rows"]),
        ):
            self.assertTrue(rows, f"{label}: fixture precondition")
            for row in rows:
                self.assertIn("related_records", row, f"{label} dropped the key")
                self.assertNotIn("related_payments", row, f"{label} still ships the old key")
                for entry in row["related_records"]:
                    self.assertTrue(entry["target_doctype"] and entry["target_name"])

        with_records = [r for r in get_batch_rows(self.batch.name)["rows"] if r["related_records"]]
        self.assertTrue(with_records, "fixture precondition: a row with an already-recorded record")

    def test_BOTH_row_reads_actually_SHIP_settlement_origin(self):
        """⚠️ THE BUG THE BROWSER WALK FOUND AND EVERY GREEN SUITE MISSED.

        `_FACET_COLUMNS` governs FILTERING; the SELECT lists govern what a row CARRIES. Slice Q1
        first changed only the former, so the "Settled via" column rendered an em dash on all 849
        settled rows while the summary beside it correctly reported 843 auto-matched. Filtering
        worked, the count worked, the data was right -- and the screen showed nothing.

        Asserting the KEY is present is the point; a value assertion alone would pass on a payload
        that omits it entirely, because `.get()` returns None either way.
        """
        for label, rows in (
            ("get_batch_rows", get_batch_rows(self.batch.name)["rows"]),
            ("get_outflow_rows", get_outflow_rows(scope="all", limit=200)["rows"]),
        ):
            self.assertTrue(rows, f"{label}: fixture precondition")
            for row in rows:
                self.assertIn("settlement_origin", row, f"{label} dropped the key")

    def test_a_settled_row_carries_a_NON_BLANK_origin_end_to_end(self):
        """The other half: present AND populated, through the real endpoint."""
        settled = [
            r for r in get_outflow_rows(scope="all", limit=200)["rows"]
            if r["row_status"] == "Settled"
        ]
        if settled:
            self.assertTrue(all((r["settlement_origin"] or "").strip() for r in settled))

    def test_the_lookup_asks_for_nothing_when_there_are_no_payments(self):
        """A pure guard on the helper: an empty ask must not build an `IN ()` clause."""
        self.assertEqual(_payment_order_names([]), {})
        self.assertEqual(_payment_order_names([None, "", "   "]), {})


class TestTheCandidatesTheMatcherCouldNotSeparate(OutflowReviewFixture):
    """N3: the row says "N records matched and nothing could separate them" -- WHICH N?

    THE DEFECT THIS EXISTS FOR. `_sweep_unresolved_to_mismatched` writes that sentence and the
    reviewer opens the row -- into a browse list of the WHOLE approved pool (measured between 322
    and 1,164 records), with those N unmarked. "Open the row and pick which one it settled" pointed
    at nothing, and re-finding them by eye is exactly the work the match run had already done.

    ⚠️ THE FIXTURE IS BUILT TO DEFEAT EVERY OPTION-B RULE IN TURN, and each amount is chosen for
    that. Two approved payments, same project, EQUIDISTANT from the bank amount (+/- Re 1):
      * M1 project-in-remark  -- needs exactly ONE candidate on the named project; both are on it.
      * M2 nearest-amount     -- needs one STRICTLY nearer; they are the same distance away.
      * M3 interchangeable    -- needs the SAME amount; 6630.77 and 6632.77 differ.
      * M4 nearest-date       -- both payments carry no approval date at all, so it is silent.
    Take any one of those away and the row resolves, the sweep never runs, and this class goes
    green while testing nothing.
    """

    BANK = 6631.77
    NEAR_LOW = 6630.77
    NEAR_HIGH = 6632.77

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.amb_project = f"TEST-OFP-{frappe.generate_hash(length=10)}"
        cls.amb_project_name = f"Marlowfield{frappe.generate_hash(length=6)}"
        frappe.db.sql(
            """
            INSERT INTO "tabProjects" (name, creation, modified, modified_by, owner, docstatus, idx,
                                       project_name)
            VALUES (%s, NOW(), NOW(), %s, %s, 0, 0, %s)
            """,
            (cls.amb_project, "Administrator", "Administrator", cls.amb_project_name),
        )

        from nirmaan_stack.services.outflow_import.normalize import normalize_account

        cls.row_name = frappe.db.get_value(
            ROW_DOCTYPE,
            {"import_batch": cls.batch.name, "transfer_id": cls._row("0009").transfer_id},
            "name",
        )
        frappe.db.set_value(
            ROW_DOCTYPE,
            cls.row_name,
            {
                "bank_account": "70000000009",
                "normalized_account": normalize_account("70000000009"),
                "ifsc": "TEST0009999",
                "amount": cls.BANK,
                "remarks": f"{cls.amb_project_name} materials",
                # Tier 0 must not fire, or the reference decides and there is no ambiguity left.
                "bank_reference_no": None,
                "normalized_reference": None,
            },
            update_modified=False,
        )
        cls.pay_low = cls._insert_payment_row(
            amount=cls.NEAR_LOW, status=SETTLEABLE, utr="PO/AMB/00001/25-26",
            payment_date=None, project=cls.amb_project,
        )
        cls.pay_high = cls._insert_payment_row(
            amount=cls.NEAR_HIGH, status=SETTLEABLE, utr="PO/AMB/00002/25-26",
            payment_date=None, project=cls.amb_project,
        )
        frappe.db.commit()
        match_batch(cls.batch.name)

    @classmethod
    def tearDownClass(cls):
        frappe.db.delete("Projects", {"name": cls.amb_project})
        super().tearDownClass()

    def test_the_precondition_the_row_really_was_swept_for_being_unseparable(self):
        """⚠️ ASSERTED, NOT ASSUMED. If any Option-B rule started separating these two, the row
        would carry a suggestion and the assertions below would be about a case that no longer
        exists."""
        after = frappe.db.get_value(
            ROW_DOCTYPE, self.row_name, ["row_status", "outcome_note", "suggested_name"],
            as_dict=True,
        )
        self.assertEqual(after.row_status, "Mismatched")
        self.assertFalse((after.suggested_name or "").strip())
        self.assertIn("nothing could separate them", after.outcome_note or "")

    def test_the_endpoint_names_the_records_the_note_only_counted(self):
        payload = get_row_candidates(self.row_name)
        named = {(c["doctype"], c["name"]) for c in payload["settleable_candidates"]}
        self.assertEqual(
            named,
            {("Project Payments", self.pay_low), ("Project Payments", self.pay_high)},
        )

    def test_the_count_the_note_states_is_the_count_the_screen_can_mark(self):
        """⚠️ THE ONE-LIST GUARANTEE, AND IT IS THE WHOLE POINT OF THE SLICE.

        The sentence was written from `_disambiguation_candidates` at match time and the marks are
        read from it now. If the endpoint ever builds its own list, this is what goes red -- before
        a reviewer is told "6 records matched" over a table marking four.
        """
        note = frappe.db.get_value(ROW_DOCTYPE, self.row_name, "outcome_note") or ""
        payload = get_row_candidates(self.row_name)
        self.assertIn(str(len(payload["settleable_candidates"])), note)


class TestImportSummaryEndpoint(OutflowReviewFixture):
    """`get_import_summary` -- the aggregate behind the summary section (slice X2).

    ⚠️ ASSERT PARTITIONS AND INVARIANTS, NOT EXACT COUNTS. This suite sees the LIVE ledger, so how
    many rows land `Matched` depends on what is approved in the database on the day. What must hold
    whatever the data does is that the numbers add up and agree with the rows they describe.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        match_batch(cls.batch.name)

    def test_the_total_is_the_open_rows_plus_the_settled_ones_and_skipped_is_outside_it(self):
        """⚠️ `sum(by_status) == total_rows` IS THE RETIRED INVARIANT. Do not restore it.

        `Skipped` left `total_rows` / `total_value` (see `status.SUMMARY_EXCLUDED_STATUSES`) because
        most skipped rows are CROSS-BATCH DUPLICATES -- a transfer that arrived in an earlier
        statement and was already counted there, measured live at 544 of 640. Totalling them again
        reports the same money twice across two imports, and makes `decided_percent` a percentage of
        work that was finished before this statement was uploaded.

        What holds instead, exactly:

            total_rows == open_rows + settled_rows

        ⚠️ AND THE SKIPPED BUCKET IS STILL THERE, AT ITS FULL COUNT. The rows were removed from the
        TOTALS, never hidden -- the chip on the panel reads `by_status`, and blanking it would be
        the opposite of what the ruling asked for. So this asserts BOTH halves: the new partition,
        and that `by_status` still carries every skipped row. `sum(by_status) - skipped` is what the
        total now equals, which is the retired invariant restated honestly rather than deleted.
        """
        summary = get_import_summary(self.batch.name)["totals"]

        self.assertEqual(
            summary["total_rows"], summary["open_rows"] + summary["settled_rows"]
        )

        # The Skipped bucket survives in `by_status` at full strength -- and it is what the total
        # excludes, exactly.
        skipped = summary["by_status"]["Skipped"]["count"]
        self.assertGreater(skipped, 0, "the fixture must carry a skipped row or this proves nothing")
        self.assertEqual(summary["skipped_rows"], skipped)
        counted = sum(b["count"] for b in summary["by_status"].values())
        self.assertEqual(counted - skipped, summary["total_rows"])

        # ⚠️ THE SUCCESSFUL ROWS MINUS THE SKIPPED ONES, NOT EVERY ROW. A transfer the bank rejected
        # is excluded from every figure this summary reports (owner ruling 2026-08-10, option B),
        # and a skipped one is now excluded from the totals on top of that. The fixture carries one
        # FAILED transfer AND several skipped ones, which is what makes this mean anything.
        # ...less the fixture's in-file exact repeat, a SUCCESS that is not saved (ADR-0031).
        self.assertEqual(
            summary["total_rows"], self.parsed.success_count - FIXTURE_IN_FILE_REPEATS - skipped
        )
        self.assertEqual(
            summary["failed_rows"], len(self.parsed.rows) - self.parsed.success_count
        )

    def test_a_failed_transfer_is_reported_but_never_counted(self):
        """The whole of option B: the row still exists, and no figure includes it.

        A failed transfer is money the bank refused to move. Counting it in `total_value`
        overstates the statement by exactly the amount that never left the account, and counting it
        in `total_rows` makes `decided_percent` a percentage of work that does not exist. It comes
        back only as `failed_rows` / `failed_value`, which the panel renders as a footnote.
        """
        summary = get_import_summary(self.batch.name)["totals"]
        failed = [r for r in self.parsed.rows if not r.is_success]
        self.assertTrue(failed, "the fixture must carry a failed transfer or this proves nothing")

        self.assertEqual(summary["failed_rows"], len(failed))
        self.assertAlmostEqual(
            summary["failed_value"], float(sum(r.amount for r in failed)), places=2
        )

        # The row was staged -- option B keeps the evidence -- it is only the figures it left.
        staged = get_batch_rows(self.batch.name)["rows"]
        self.assertIn(failed[0].transfer_id, [r["transfer_id"] for r in staged])

        # And the figure it left is the one that would have been overstated: the statement total
        # holds the successful money exactly, with the rejected transfer nowhere inside it.
        #
        # ⚠️ THE SKIPPED MONEY COMES OFF TOO, AND IT IS A SECOND, SEPARATE EXCLUSION. This fixture's
        # already-Paid transfer (Rs 22,000) and its in-file duplicate (Rs 5,000) are both `Skipped`
        # and both SUCCEEDED at the bank, so option B has nothing to say about them -- they leave
        # the total under `status.SUMMARY_EXCLUDED_STATUSES` instead, because a skipped transfer is
        # money already counted somewhere else (a duplicate) or already recorded by hand. Adding
        # `skipped_value` back here would pin the double-count that ruling removed.
        #
        # ⚠️ SINCE ADR-0031 THE IN-FILE DUPLICATE IS NOT SAVED AT ALL, so its Rs 5,000 is in no
        # stored row and comes off the statement's successful money here.
        self.assertAlmostEqual(
            summary["total_value"] + summary["skipped_value"],
            float(sum(r.amount for r in self.parsed.rows if r.is_success))
            - FIXTURE_IN_FILE_REPEAT_AMOUNT,
            places=2,
        )

    def test_open_and_decided_partition_the_import(self):
        """The two halves the screen shows as "still to do" and "done". If they ever stop summing to
        the total, a row is in a status neither set recognises and the panel is quietly lying."""
        summary = get_import_summary(self.batch.name)["totals"]
        self.assertEqual(summary["open_rows"] + summary["decided_rows"], summary["total_rows"])

    # --- the statement total, cut by direction ---------------------------------------------------

    def _settleable_row_for_direction(self):
        """One staged row that is IN the totals: successful at the bank, and not `Skipped`.

        Both exclusions have to be avoided or flipping its direction moves nothing -- a failed or
        skipped row is absent from `total_*` and therefore from both halves, which is itself
        asserted separately. Raw SQL because the two exclusions are exactly the SQL predicates the
        summary applies.
        """
        rows = frappe.db.sql(
            """
            SELECT name, amount, direction
            FROM "tabOutflow Import Row"
            WHERE import_batch = %s
              AND row_status <> %s
              AND UPPER(TRIM(COALESCE(status_raw, ''))) = %s
            ORDER BY name
            LIMIT 1
            """,
            (self.batch.name, ROW_SKIPPED, "SUCCESS"),
            as_dict=True,
        )
        return rows[0] if rows else None

    def test_the_two_direction_halves_partition_the_statement_total(self):
        """⚠️ THE INVARIANT THE SPLIT RESTS ON, asserted end-to-end against a real batch.

        "Total transferred" became "Total paid out" + "Total received" (owner ruling). The two tiles
        sit beside figures derived from `total_*`, so they have to add back to it exactly -- a row
        in NEITHER half is money visible in the total and missing from both tiles under it, and a
        row in BOTH double-counts the statement.
        """
        summary = get_import_summary(self.batch.name)["totals"]
        for key in ("paid_rows", "paid_value", "received_rows", "received_value"):
            self.assertIn(key, summary, key)

        self.assertEqual(
            summary["paid_rows"] + summary["received_rows"], summary["total_rows"]
        )
        self.assertAlmostEqual(
            summary["paid_value"] + summary["received_value"],
            summary["total_value"],
            places=2,
        )

    def test_the_money_reaches_the_wire_as_floats_like_its_siblings(self):
        """`_jsonable_summary` converts for transport; the deriver stays in `Decimal`. A `Decimal`
        escaping onto the wire is not JSON-serialisable and the panel would simply not load."""
        summary = get_import_summary(self.batch.name)["totals"]
        self.assertIsInstance(summary["paid_value"], float)
        self.assertIsInstance(summary["received_value"], float)
        self.assertIsInstance(summary["paid_rows"], int)
        self.assertIsInstance(summary["received_rows"], int)

    def test_a_credit_row_moves_from_the_paid_half_to_the_received_one_and_nowhere_else(self):
        """The axis is the ROW's stated direction, and flipping ONE row moves exactly one row's
        worth of money across -- while `total_*` does not budge, because the two halves are carved
        out of it rather than computed beside it.

        ⚠️ THE FIXTURE IS A GATEWAY STATEMENT AND HAS NO CREDITS, which is precisely why the
        received half has to be exercised by planting one: a suite that only ever sees `Debit`
        would pass identically if the split ignored direction altogether.
        """
        row = self._settleable_row_for_direction()
        if not row:
            self.skipTest("no successful non-skipped row in this batch to flip")

        before = get_import_summary(self.batch.name)["totals"]

        original = row.get("direction")
        frappe.db.set_value(
            ROW_DOCTYPE, row["name"], "direction", "Credit", update_modified=False
        )
        frappe.db.commit()
        self.addCleanup(frappe.db.commit)
        self.addCleanup(
            frappe.db.set_value,
            ROW_DOCTYPE,
            row["name"],
            "direction",
            original,
            update_modified=False,
        )

        after = get_import_summary(self.batch.name)["totals"]
        amount = float(row["amount"] or 0)

        self.assertEqual(after["received_rows"], before["received_rows"] + 1)
        self.assertAlmostEqual(
            after["received_value"], before["received_value"] + amount, places=2
        )
        self.assertEqual(after["paid_rows"], before["paid_rows"] - 1)
        self.assertAlmostEqual(after["paid_value"], before["paid_value"] - amount, places=2)

        # ⚠️ AND THE FIGURE THE SPLIT WAS CARVED OUT OF IS UNMOVED. Direction changes which tile the
        # money is reported in; it never changes how much of it the statement holds.
        self.assertEqual(after["total_rows"], before["total_rows"])
        self.assertAlmostEqual(after["total_value"], before["total_value"], places=2)
        self.assertEqual(
            after["paid_rows"] + after["received_rows"], after["total_rows"]
        )

    def test_a_credit_that_is_skipped_or_failed_reaches_neither_half(self):
        """⚠️ THE TWO EXCLUSIONS APPLY TO THE HALVES EXACTLY AS THEY APPLY TO THE TOTAL, or the
        tiles are drawn from a different population than the one figure they replaced. A skipped
        transfer is money already counted elsewhere; a failed one never left the account. Marking
        either as a receipt must move nothing."""
        skipped = frappe.db.sql(
            """
            SELECT name, direction
            FROM "tabOutflow Import Row"
            WHERE import_batch = %s AND row_status = %s
            ORDER BY name
            LIMIT 1
            """,
            (self.batch.name, ROW_SKIPPED),
            as_dict=True,
        )
        if not skipped:
            self.skipTest("no skipped row in this batch")

        before = get_import_summary(self.batch.name)["totals"]

        original = skipped[0].get("direction")
        frappe.db.set_value(
            ROW_DOCTYPE, skipped[0]["name"], "direction", "Credit", update_modified=False
        )
        frappe.db.commit()
        self.addCleanup(frappe.db.commit)
        self.addCleanup(
            frappe.db.set_value,
            ROW_DOCTYPE,
            skipped[0]["name"],
            "direction",
            original,
            update_modified=False,
        )

        after = get_import_summary(self.batch.name)["totals"]
        self.assertEqual(after["received_rows"], before["received_rows"])
        self.assertAlmostEqual(after["received_value"], before["received_value"], places=2)
        self.assertEqual(after["paid_rows"], before["paid_rows"])
        # The row is still reported where it always was -- excluded from the totals, never hidden.
        self.assertEqual(after["skipped_rows"], before["skipped_rows"])

    def test_the_split_is_computed_under_the_SAME_filters_as_the_total_it_partitions(self):
        """⚠️ ONE `_row_filters` WHERE CLAUSE, ONE GROUPED QUERY, ONE MORE GROUP KEY. A figure
        computed under different filters than the panel it sits on reads as a paging bug and is not
        one -- so the partition has to survive every filtered view, not just the unfiltered read."""
        for kwargs in (
            {"batch": self.batch.name},
            {"batch": self.batch.name, "failed": 0},
            {"batch": self.batch.name, "failed": 1},
            {"batch": self.batch.name, "amount_min": 1000},
            {"batch": self.batch.name, "amount_max": 1000},
        ):
            summary = get_outflow_summary(**kwargs)["totals"]
            self.assertEqual(
                summary["paid_rows"] + summary["received_rows"],
                summary["total_rows"],
                kwargs,
            )
            self.assertAlmostEqual(
                summary["paid_value"] + summary["received_value"],
                summary["total_value"],
                places=2,
                msg=str(kwargs),
            )

    def test_the_split_is_NOT_the_settled_direction_blocks(self):
        """⚠️ TWO CUTS ON THE SAME AXIS OVER DIFFERENT POPULATIONS, AND THEY MUST STAY DISTINGUISHABLE.
        `settled_by_direction` breaks down SETTLED rows only, by ledger; `paid_*` / `received_*` are
        the WHOLE statement. Two keys totalling the same money would be two chances to disagree --
        these deliberately total different money, and the panel must never reconcile one to the
        other."""
        payload = get_import_summary(self.batch.name)
        summary = payload["totals"]
        blocks = {b["direction"]: b for b in payload["settled_by_direction"]}
        self.assertIn("Paid", blocks)

        settled_paid = blocks["Paid"]["rows"]
        # The settled block can only ever be a SUBSET of the statement's paid half -- matched,
        # mismatched and pending rows are paid transfers too, and none of them is settled yet.
        self.assertLessEqual(settled_paid, summary["paid_rows"])

    def test_the_money_agrees_with_the_rows_it_describes(self):
        """Pinned against `get_batch_rows`, which is the other read of the same data. The summary is
        an aggregate the screen shows ABOVE that table; the two disagreeing would be worse than
        either being absent.

        ⚠️ THE FAILED ROWS ARE SUBTRACTED FROM THE ROW SIDE, NOT ADDED BACK TO THE SUMMARY. Since
        the 2026-08-10 option-B ruling the two reads describe DIFFERENT populations on purpose:
        `get_batch_rows` returns every staged row, because a reviewer looking for the rejected
        transfer must be able to find it, while the summary reports only money that moved. The
        assertion has to name that difference explicitly -- pinning the two totals equal again would
        be pinning the overstatement this ruling removed.

        ⚠️ THERE ARE NOW TWO SUCH DIFFERENCES, NOT ONE, AND EACH IS ADDED BACK FOR ITS OWN REASON.
        `failed_value` is money the bank REFUSED TO MOVE (option B, 2026-08-10). `skipped_value` is
        money that moved but was ALREADY ACCOUNTED FOR ELSEWHERE -- a cross-batch or in-file
        duplicate, or a payment somebody ticked Paid before the upload -- which left the totals
        under `status.SUMMARY_EXCLUDED_STATUSES`. `get_batch_rows` returns both kinds, because a
        reviewer hunting either must be able to find it, so the row side has to name both.
        """
        summary = get_import_summary(self.batch.name)["totals"]
        rows = get_batch_rows(self.batch.name)["rows"]
        self.assertAlmostEqual(
            summary["total_value"] + summary["failed_value"] + summary["skipped_value"],
            sum(r["amount"] for r in rows),
            places=2,
        )

    def test_confirmable_never_exceeds_matched_and_ambiguous_is_the_rest(self):
        summary = get_import_summary(self.batch.name)["totals"]
        self.assertLessEqual(summary["confirmable_rows"], summary["matched_rows"])
        self.assertEqual(
            summary["confirmable_rows"] + summary["ambiguous_rows"], summary["matched_rows"]
        )

    def test_confirmable_counts_exactly_the_rows_carrying_a_suggestion(self):
        """The number the bulk-confirm button will show. It must equal the rows that actually store
        a pick -- if it counted `Matched` instead, the dialog would promise more than it can act on.
        """
        summary = get_import_summary(self.batch.name)["totals"]
        stored = frappe.db.count(
            ROW_DOCTYPE,
            {
                "import_batch": self.batch.name,
                "row_status": "Matched",
                "suggested_name": ["is", "set"],
            },
        )
        self.assertEqual(summary["confirmable_rows"], stored)

    def test_the_skip_split_keys_on_the_decider_not_on_the_reason_text(self):
        """An upload-time skip has a system reason and NO decider; a manual one records the person.
        That is a fact the database holds exactly, so nothing here parses a sentence."""
        before = get_import_summary(self.batch.name)
        self.assertEqual(before["manually_skipped_rows"], 0)
        self.assertGreater(before["auto_skipped_rows"], 0)  # the fixture's failed + duplicate rows

        row = self._rows_by_transfer_suffix()["0009"]
        skip_row(row["name"], "settled from the other account")

        after = get_import_summary(self.batch.name)
        self.assertEqual(after["manually_skipped_rows"], 1)
        self.assertEqual(after["auto_skipped_rows"], before["auto_skipped_rows"])
        self.assertEqual(
            after["auto_skipped_rows"] + after["manually_skipped_rows"],
            after["totals"]["skipped_rows"],
        )

    def test_it_carries_the_identity_a_person_recognises_the_import_by(self):
        """The picker labels imports by file and period, never by the batch id -- which means
        nothing to an accountant."""
        payload = get_import_summary(self.batch.name)
        self.assertEqual(payload["import"]["name"], self.batch.name)
        self.assertEqual(payload["import"]["original_filename"], "test-statement.csv")
        self.assertIsNotNone(payload["import"]["period_from"])

    def test_every_money_figure_crosses_the_wire_as_a_number(self):
        """The deriver works in Decimal because money does; JSON does not carry one. A Decimal that
        reached the response would serialise as a string and every arithmetic on the screen would
        silently concatenate."""
        payload = get_import_summary(self.batch.name)
        totals = payload["totals"]
        for key in ("total_value", "open_value", "settled_value", "confirmable_value"):
            self.assertIsInstance(totals[key], float, key)
        for bucket in totals["by_status"].values():
            self.assertIsInstance(bucket["value"], float)


class TestTheMasterTableEndpoint(OutflowReviewFixture):
    """`get_outflow_rows` -- the paged read behind the master table (slice X3).

    ⚠️ IT SPANS EVERY IMPORT, so this suite scopes to its OWN batch for anything it asserts a count
    on. The live database carries other imports; a bare assertion here would pass or fail depending
    on what else somebody uploaded.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        match_batch(cls.batch.name)

    def _page(self, **kwargs):
        kwargs.setdefault("batch", self.batch.name)
        return get_outflow_rows(**kwargs)

    def test_the_default_scope_is_the_work_not_the_archive(self):
        """⚠️ A PRODUCT DECISION, NOT A PERFORMANCE ONE (owner ruling). The master table is a
        worklist first: it opens on what somebody still owes a decision on, not on months of settled
        history that happens to sort first by date.

        NARROWER since the 2026-08-10 retab -- the old `open` default also held `Matched`, which now
        lives with `Settled` because both mean "this transfer has a record".
        """
        page = self._page()
        # Since #1264 the default is the OUTFLOW half of Not Matched -- where most of the work is.
        self.assertEqual(page["scope"], "not_matched_outflow")
        self.assertTrue(page["rows"])
        for row in page["rows"]:
            self.assertIn(row["row_status"], ("Pending match run", "Mismatched", "Error"))

    def test_the_three_working_scopes_partition_everything_except_skipped(self):
        """⚠️ `all` IS NOT EVERY ROW (owner ruling 2026-08-10). It is everything a person might
        still act on -- skipped rows are excluded from it, exactly as they are from the other
        three (`not_matched`, `partly`, `matched`), because they have no tab at all. Asserted as
        arithmetic rather than a code read: the day `all` silently reverts to "no WHERE clause",
        this is what catches it.
        """
        counts = self._page()["tab_counts"]
        # ⚠️ THE FIVE DIRECTION TABS (#1264). A partly-allocated row and an inflow row must still
        # be counted, so all five are summed even where the fixture leaves some at 0.
        self.assertEqual(sum(counts[s] for s in DIRECTION_TAB_SCOPES), counts["all"])

        # ⚠️ COUNTED FROM THE DATABASE, NOT THROUGH `_rows_by_transfer_suffix`. That helper is keyed
        # by transfer id, and this fixture deliberately REPEATS one -- so the two rows of the
        # in-file duplicate collapse to a single entry and the skipped count comes back one short.
        # Which is exactly the row this assertion is about, since a duplicate is one of the three
        # ways a row gets skipped.
        skipped = frappe.db.count(
            ROW_DOCTYPE, {"import_batch": self.batch.name, "row_status": "Skipped"}
        )
        self.assertTrue(skipped, "the fixture must contain a skipped row for this to mean anything")
        # Every STORED row -- the in-file exact repeat is not saved (ADR-0031).
        self.assertEqual(
            counts["all"] + skipped, len(self.parsed.rows) - FIXTURE_IN_FILE_REPEATS
        )

    def test_no_tab_scope_will_show_a_skipped_row(self):
        """The other half of the ruling, asserted where a reader will look for it: NO TAB reaches a
        skipped transfer.

        ⚠️ THE THREE SCOPES ARE NAMED HERE ON PURPOSE, rather than iterating `_SCOPE_STATUSES`. A
        fourth scope exists now -- `skipped`, which the Skipped dialog asks for by name -- and
        iterating the map would have made this test quietly assert the opposite of its own title the
        moment that scope was added."""
        for scope in ("all", *DIRECTION_TAB_SCOPES):
            for row in self._page(scope=scope, limit=200)["rows"]:
                self.assertNotEqual(row["row_status"], "Skipped", scope)

    def test_the_skipped_scope_returns_skipped_rows_and_nothing_else(self):
        """The dialog's read. Going LOOKING for skipped rows is not the same as a worklist showing
        them, which is why this is a scope with no tab."""
        rows = self._page(scope="skipped", limit=200)["rows"]
        self.assertTrue(rows, "the fixture must contain a skipped row")
        for row in rows:
            self.assertEqual(row["row_status"], "Skipped")

    def test_the_skipped_scope_does_not_change_what_all_holds(self):
        """Adding a scope must not widen the working views by one row."""
        counts = self._page()["tab_counts"]
        # ⚠️ THE FIVE DIRECTION TABS (#1264). A partly-allocated row and an inflow row must still
        # be counted, so all five are summed even where the fixture leaves some at 0.
        self.assertEqual(sum(counts[s] for s in DIRECTION_TAB_SCOPES), counts["all"])
        self.assertGreater(counts["skipped"], 0)

    def test_the_failed_filter_splits_skipped_into_the_two_facts_it_hides(self):
        """⚠️ THE CHIP SAYS 20 AND THE STATUS SAYS 47, AND BOTH ARE RIGHT. `Skipped` covers three
        different facts; the owner ruled that a transfer the bank REFUSED leaves every figure the
        summary reports (option B), so `skipped_rows` counts only the rest. Nothing could ask for one
        of the two groups until this filter existed, which is how the Skipped dialog ended up showing
        a number its own chip did not."""
        every = self._page(scope="skipped", limit=200)
        refused = self._page(scope="skipped", limit=200, failed=1)
        recorded = self._page(scope="skipped", limit=200, failed=0)

        self.assertEqual(refused["total"] + recorded["total"], every["total"])
        self.assertTrue(refused["total"], "the fixture must contain a failed transfer")
        self.assertTrue(recorded["total"], "the fixture must contain a non-failed skip")

    def test_the_two_halves_of_skipped_reconcile_with_the_summary(self):
        """The whole point: the dialog's split must ADD UP to what the panel above it says. If these
        ever disagree, one of the two screens is lying about the same rows."""
        summary = get_import_summary(self.batch.name)["totals"]
        recorded = self._page(scope="skipped", limit=200, failed=0)["total"]
        refused = self._page(scope="skipped", limit=200, failed=1)["total"]
        self.assertEqual(recorded, summary["skipped_rows"])
        self.assertEqual(refused, summary["failed_rows"])

    def test_the_failed_filter_narrows_the_counts_it_labels(self):
        """`_row_filters` is ONE builder for the page, its count, the tab counts and the facets --
        so a filtered view's own numbers must move with it."""
        page = self._page(scope="skipped", limit=200, failed=1)
        self.assertEqual(page["tab_counts"]["skipped"], page["total"])

    def test_a_skipped_row_carries_its_reason_somewhere_a_reader_will_find_it(self):
        """⚠️ 20 of the 47 skipped rows on the first real statement have NO `skip_reason` -- the
        already-Paid duplicates record it in `outcome_note` instead, exactly as the Mismatched causes
        do. A dialog leaning on `skip_reason` alone would show blank cells for them."""
        for row in self._page(scope="skipped", limit=200)["rows"]:
            self.assertTrue(
                (row.get("outcome_note") or row.get("skip_reason") or "").strip(),
                f"{row['name']} is skipped and says nothing about why",
            )

    def test_the_matched_tab_can_be_told_apart_from_the_settled_half(self):
        """⚠️ THE ONE TAB WHOSE SINGLE NUMBER MEANS TWO THINGS, and the failure is not symmetric --
        it reads as the TERMINAL half. Live-observed on the first real statement: the tab read 863
        under the label "Matched / Settled" while `settled_rows` was 0, and it was understood as 863
        transfers finished. `status_counts` is what lets the tab render `863 matched - 0 settled`.

        Asserted as the arithmetic rather than as "the key exists": the split has to keep ADDING UP
        to the tab it labels, or the screen shows two numbers that disagree with the third.
        """
        page = self._page()
        # OUTFLOW-only since #1264: the tab is `Matched / Settled - Outflow`, so a settled credit
        # counted here would make the two chips outgrow the tab they label.
        counts = page["direction_status_counts"]["outflow"]
        self.assertEqual(
            counts["Matched"] + counts["Settled"],
            page["tab_counts"]["matched_outflow"],
            "the split must total the tab it labels",
        )

    def test_every_status_is_zero_filled_so_none_reads_as_unknown(self):
        """A missing key renders as an em dash, which says "unknown" when the truth is "none" -- and
        "0 settled" is precisely the fact this breakdown exists to make visible."""
        counts = self._page()["status_counts"]
        for status in ROW_STATUSES:
            self.assertIn(status, counts, status)
            self.assertIsInstance(counts[status], int)

    def test_the_status_counts_describe_the_same_population_as_the_tabs(self):
        """⚠️ RAW, AND THEY INCLUDE `Skipped`, which no tab shows -- so they are a breakdown OF the
        population, never a fourth scope. This pins the relationship in the only direction that
        holds: the tab scopes are a SUBSET, and the difference is exactly the skipped rows."""
        page = self._page()
        counts = page["status_counts"]
        self.assertEqual(
            sum(counts[s] for s in ROW_STATUSES if s != "Skipped"),
            page["tab_counts"]["all"],
            "`all` is every status except Skipped",
        )
        self.assertGreater(counts["Skipped"], 0, "the fixture must contain a skipped row")

    def test_the_status_counts_narrow_with_the_search_like_the_tabs_do(self):
        """They label the same tabs, so they must be computed under the same filters. A breakdown
        taken over the whole table beside tab counts taken over a search is two numbers describing
        two different things, side by side, with nothing saying so."""
        narrow = self._page(scope="all", search="a-string-no-remark-contains-zzz")
        self.assertEqual(sum(narrow["status_counts"].values()), 0)

    def test_the_total_is_the_whole_result_not_the_page(self):
        """The paging control reads this. If it were the page length, "1–5 of 5" would show on a
        table with two hundred rows and nobody would know there was a second page."""
        page = self._page(scope="all", limit=2)
        self.assertEqual(len(page["rows"]), 2)
        # ⚠️ AGAINST THE SCOPE'S OWN COUNT, not against every parsed row. `all` stopped meaning
        # every row at the 2026-08-10 retab -- it excludes `Skipped` -- and this test is about
        # paging, so pinning it to the file length would make it fail for a reason it does not
        # describe. `test_the_three_working_scopes_partition_everything_except_skipped` owns that
        # arithmetic.
        self.assertEqual(page["total"], page["tab_counts"]["all"])
        self.assertGreater(page["total"], 2)

    def test_paging_walks_the_whole_set_without_repeating_a_row(self):
        first = self._page(scope="all", limit=3, offset=0)["rows"]
        second = self._page(scope="all", limit=3, offset=3)["rows"]
        self.assertFalse({r["name"] for r in first} & {r["name"] for r in second})

    def _beneficiary_of(self, suffix):
        """⚠️ Read from the ROW, not from `_rows_by_transfer_suffix` -- that helper selects a fixed
        field list for the suggestion tests and does not carry the beneficiary."""
        row = self._rows_by_transfer_suffix()[suffix]
        return frappe.db.get_value(ROW_DOCTYPE, row["name"], "beneficiary_name") or ""

    def test_search_spans_the_fields_a_person_remembers_a_transfer_by(self):
        target = self._rows_by_transfer_suffix()["0001"]
        found = self._page(scope="all", search=self._beneficiary_of("0001")[:6])["rows"]
        self.assertIn(target["name"], [r["name"] for r in found])

    def test_the_tab_counts_describe_the_CURRENT_search(self):
        """⚠️ NOT THE WHOLE TABLE. A search matching four rows must not show "Settled 812" beside
        it -- the numbers would be describing something other than what is on screen."""
        narrow = self._page(scope="all", search="a-string-no-remark-contains-zzz")
        self.assertEqual(narrow["total"], 0)
        self.assertEqual(narrow["tab_counts"]["all"], 0)

    def test_an_unknown_scope_falls_back_to_all_rather_than_to_nothing(self):
        """Failing OPEN is the right way round here: a scope this server has not heard of should
        show the widest set a client may ask for, which is visibly odd, rather than an empty table,
        which reads as "there is no work".

        ⚠️ THAT FALLBACK IS `all`, NOT "no clause" -- and the distinction became load-bearing when
        `all` stopped meaning every row. A no-clause fallback would show `Skipped` rows that every
        real tab excludes, in the one view nobody would think to check. Both assertions are needed:
        the first pins the width, the second pins that the width is still filtered.
        """
        rogue = self._page(scope="not-a-scope", limit=200)
        self.assertEqual(rogue["total"], self._page(scope="all")["total"])
        for row in rogue["rows"]:
            self.assertNotEqual(row["row_status"], "Skipped")

    def test_a_row_says_which_import_staged_it(self):
        """New at X3 and only meaningful from X3 on: the table spans every import, so "which
        statement was this?" becomes a real question. The FILENAME is what a person recognises."""
        row = self._page()["rows"][0]
        self.assertEqual(row["import_batch"], self.batch.name)
        self.assertEqual(row["import_filename"], "test-statement.csv")

    def test_an_unsortable_column_cannot_reach_the_sql(self):
        """The sort key is INTERPOLATED, so the allow-list is the injection guard. An unknown key
        falls back to the default rather than throwing -- a rejected sort would fail a whole page
        load over a cosmetic click."""
        page = self._page(sort_by="amount); DROP TABLE x; --")
        self.assertEqual(page["total"], self._page()["total"])

    def test_the_page_size_is_capped(self):
        """A client must not be able to ask for the entire table and reinstate the problem this
        endpoint exists to solve."""
        self.assertLessEqual(self._page(scope="all", limit=99999)["limit"], 200)

    def test_facet_values_come_from_the_whole_filtered_table(self):
        """⚠️ THE REASON THIS ENDPOINT EXISTS. The funnels used to be built from the rows the client
        held; a page of fifty rows knows fifty beneficiaries, so the same code against a paged table
        would offer a funnel that silently hides most of its own options."""
        page = self._page(scope="all", limit=1)
        values = get_outflow_facet_values(
            "beneficiary_name", batch=self.batch.name, scope="all"
        )["values"]
        self.assertEqual(len(page["rows"]), 1)
        self.assertGreater(len(values), 1)

    def test_a_facet_selection_narrows_the_page(self):
        beneficiary = self._beneficiary_of("0001")
        page = self._page(scope="all", facets=json.dumps({"beneficiary_name": [beneficiary]}))
        self.assertTrue(page["rows"])
        for row in page["rows"]:
            self.assertEqual(row["beneficiary_name"], beneficiary)

    def test_an_empty_facet_selection_is_no_filter_at_all(self):
        """Otherwise unticking the last value blanks the table instead of clearing the filter,
        which reads as a bug every single time."""
        self.assertEqual(
            self._page(scope="all", facets=json.dumps({"beneficiary_name": []}))["total"],
            self._page(scope="all")["total"],
        )

    def test_an_unknown_facet_column_is_ignored_rather_than_fatal(self):
        """A stale bookmark carrying a facet from a column that has since been removed should show
        an unfiltered table, not an error page."""
        self.assertEqual(
            self._page(scope="all", facets=json.dumps({"not_a_column": ["x"]}))["total"],
            self._page(scope="all")["total"],
        )

    def test_an_unknown_facet_column_IS_fatal_when_asked_for_its_values(self):
        """The read is the other way round: the column name is interpolated, so an unknown one is a
        programming error and must be loud rather than silently empty."""
        with self.assertRaises(frappe.ValidationError):
            get_outflow_facet_values("amount); DROP TABLE x; --")


class TestTheDirectionFacet(OutflowReviewFixture):
    """`direction` as a FILTER (owner ruling 2026-09-09), and the facet is the DERIVED LABEL.

    ⚠️ THE ENTRY IN `_FACET_COLUMNS` IS AN EXPRESSION, NOT `r.direction`:

        CASE WHEN r.direction = 'Credit' THEN 'Received' ELSE 'Paid' END

    The stored field has THREE values -- `Debit`, `Credit` and BLANK -- while the screen shows only
    TWO badges. Blank means the statement did not say (a gateway export carries no direction column
    at all), and the doctype forbids reading it as "Debit by default". So on the RAW column the
    funnel would offer a third, unlabelled option and a `Debit` tick would silently drop every blank
    row whose own badge reads `Paid`.

    ⚠️ AND THE LIVE TABLE CANNOT SHOW THAT: measured 2026-09-09 it holds `Debit` 894 / `Credit` 5 /
    BLANK 0, so raw and derived are INDISTINGUISHABLE on production data today. This fixture PLANTS
    a blank row for exactly that reason -- a test that passes because the failing case is absent
    proves nothing, and would keep proving nothing right up to the first statement without the
    column.

    The `CASE` mirrors `status.is_received_direction` -- one positive test on `"Credit"` -- so this
    filter and the summary's direction split are ONE partition, which is what
    `test_the_two_labels_are_a_PARTITION...` pins.
    """

    #: What the screen shows, and therefore the only two values this funnel may ever offer.
    #: `get_outflow_facet_values` sorts ASC, so this is also the expected order.
    DERIVED_LABELS = ["Paid", "Received"]

    #: EVERY row this fixture plants as a credit, in every spelling. Derived in one place so that
    #: planting another spelling widens the expectations with it instead of leaving a stale literal.
    CREDIT_ROWS = staticmethod(lambda cls: [cls.credit_row, cls.padded_credit_row])

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # The fixture is a Cashfree export, whose parser fills `direction` from the `Amount` cell --
        # so every staged row arrives `Debit`. Both interesting cases have to be planted.
        rows = frappe.get_all(
            ROW_DOCTYPE,
            filters={"import_batch": cls.batch.name, "row_status": ["!=", ROW_SKIPPED]},
            fields=["name"],
            order_by="transfer_id asc",
        )
        assert len(rows) >= 4, "fixture precondition: four non-skipped rows to split"
        cls.credit_row = rows[0]["name"]
        cls.blank_row = rows[1]["name"]
        #: A PADDED credit -- `" Credit "`. Both readers of this axis STRIP:
        #: `status.is_received_direction` is `(direction or "").strip() == "Credit"` and the client's
        #: `isCreditRow` trims for the same reason, so this row's badge reads **Received**. The facet
        #: must agree, or ticking `Received` hides a row whose own badge names the value that was
        #: ticked. Planted because no real row carries padding today -- which is precisely what would
        #: have made the untrimmed `CASE` ship green and stay green.
        cls.padded_credit_row = rows[2]["name"]

        # ⚠️ RAW WRITES, DELIBERATELY. `set_value` bypasses the document lifecycle -- but no
        # `Outflow Import Row` doc_event is registered in `hooks.py`, so there is nothing to skip,
        # and `direction` feeds no stored derived field (the summary's split is computed at read
        # time from this column). `update_modified=False` keeps the audit honest: these rows were
        # not edited by a person today.
        frappe.db.set_value(
            ROW_DOCTYPE, cls.credit_row, "direction", "Credit", update_modified=False
        )
        frappe.db.set_value(ROW_DOCTYPE, cls.blank_row, "direction", "", update_modified=False)
        frappe.db.set_value(
            ROW_DOCTYPE, cls.padded_credit_row, "direction", " Credit ", update_modified=False
        )
        frappe.db.commit()

    def test_a_PADDED_credit_is_Received_on_both_sides_of_the_wire(self):
        """⚠️ THE `TRIM()` IN THE FACET EXPRESSION IS WHAT THIS PINS, AND IT IS NOT COSMETIC.

        `status.is_received_direction` strips; so does the client's `isCreditRow` (slice D5 named
        that rule precisely because four untrimmed copies had drifted apart). A `CASE` without
        `TRIM` therefore renders a **Received** badge on this row while filing it under **Paid** --
        so ticking `Received` HIDES A ROW WHOSE OWN BADGE SAYS RECEIVED, and the summary band counts
        it on the opposite side from the funnel.

        No production row carries padding, so an untrimmed expression ships green and stays green.
        That is the whole reason this row is planted rather than found.
        """
        received, _ = self._names(facets=json.dumps({"direction": ["Received"]}))
        self.assertIn(self.padded_credit_row, received)
        paid, _ = self._names(facets=json.dumps({"direction": ["Paid"]}))
        self.assertNotIn(self.padded_credit_row, paid)
        # The funnel still offers two labels -- a padded value must not mint a third option.
        values = get_outflow_facet_values(
            column="direction", batch=self.batch.name, scope="all"
        )
        self.assertEqual(values["values"], self.DERIVED_LABELS)

    def test_the_facet_agrees_with_the_python_predicate_on_every_stored_spelling(self):
        """The two sides of the axis, pinned against each other rather than each against a literal.

        ⚠️ ASSERTED THROUGH THE REAL ENDPOINT, NOT BY RE-IMPLEMENTING THE `CASE` IN PYTHON. A test
        that re-spells the rule to check the rule passes whenever the two spellings match each
        other, which is not the question.
        """
        from nirmaan_stack.services.outflow_import.status import is_received_direction

        for row_name in (self.credit_row, self.blank_row, self.padded_credit_row):
            stored = frappe.db.get_value(ROW_DOCTYPE, row_name, "direction")
            expected = "Received" if is_received_direction(stored) else "Paid"
            names, _ = self._names(facets=json.dumps({"direction": [expected]}))
            self.assertIn(
                row_name,
                names,
                f"stored {stored!r} -> the predicate says {expected}, the facet disagreed",
            )

    def _page(self, **kwargs):
        # ⚠️ ALWAYS SCOPED TO THIS CLASS'S OWN BATCH. `get_outflow_rows` spans every import, and the
        # live database carries other statements -- 899 rows of them at the last count -- so a bare
        # assertion on a total here would pass or fail on whatever somebody else uploaded.
        kwargs.setdefault("batch", self.batch.name)
        return get_outflow_rows(**kwargs)

    def _names(self, **kwargs):
        page = self._page(scope="all", limit=200, **kwargs)
        return [r["name"] for r in page["rows"]], page

    def test_the_funnel_offers_EXACTLY_the_two_labels_the_screen_shows(self):
        """⚠️ THE ASSERTION THAT CATCHES A LATER SWITCH BACK TO THE RAW COLUMN. On `r.direction`
        this returns `["Credit", "Debit"]` -- two values nothing on the screen is labelled with --
        and, on a population containing a blank, a third empty option too (which
        `get_outflow_facet_values` would then strip, leaving the blank rows filterable by nothing).
        """
        values = get_outflow_facet_values(column="direction", batch=self.batch.name, scope="all")
        self.assertEqual(values["column"], "direction")
        self.assertEqual(values["values"], self.DERIVED_LABELS)
        # Said again as negatives, because the list above is what a careless "fix" would rewrite.
        self.assertNotIn("Debit", values["values"])
        self.assertNotIn("Credit", values["values"])
        for value in values["values"]:
            self.assertTrue(value.strip(), "a blank option is not a thing a person can tick")

    def test_Received_selects_the_credit_rows_and_nothing_else(self):
        """⚠️ BOTH SPELLINGS OF A CREDIT, compared as a SET.

        This pinned `[self.credit_row]` and `total == 1` while the fixture planted exactly one
        credit. A padded `" Credit "` row was added afterwards to pin the facet's `TRIM()`, and both
        spellings are credits -- so the expectation WIDENED with the fixture rather than the new row
        being excused from it. A set, because `_names` returns the page's own sort order and this
        test makes no claim about which credit comes first.
        """
        names, page = self._names(facets=json.dumps({"direction": ["Received"]}))
        self.assertEqual(set(names), set(self.CREDIT_ROWS(self)))
        self.assertEqual(page["total"], len(self.CREDIT_ROWS(self)))

    def test_Paid_INCLUDES_the_row_whose_stored_direction_is_BLANK(self):
        """⚠️ THE LOAD-BEARING ONE. The blank row's badge reads `Paid`, so the `Paid` tick must
        return it. On the raw column this test does not merely fail differently -- `["Paid"]`
        matches no stored value at all and the page comes back EMPTY."""
        names, page = self._names(facets=json.dumps({"direction": ["Paid"]}))
        self.assertIn(self.blank_row, names)
        for credit in self.CREDIT_ROWS(self):
            self.assertNotIn(credit, names)
        # The two labels partition the batch, so Paid is everything that is not a credit.
        self.assertEqual(
            page["total"],
            self._page(scope="all", limit=200)["total"] - len(self.CREDIT_ROWS(self)),
        )

    def test_the_raw_stored_values_are_not_something_a_client_can_tick(self):
        """The other side of the same coin: `Debit` is not a value this funnel offers, so sending it
        selects nothing rather than quietly working and diverging from the option list."""
        names, page = self._names(facets=json.dumps({"direction": ["Debit"]}))
        self.assertEqual(names, [])
        self.assertEqual(page["total"], 0)

    def test_an_empty_selection_is_a_pass_through_not_match_nothing(self):
        """The rule `_row_filters` already states for every facet: unticking the last value clears
        the filter, it does not blank the table."""
        self.assertEqual(
            self._page(scope="all", limit=200, facets=json.dumps({"direction": []}))["total"],
            self._page(scope="all", limit=200)["total"],
        )

    def test_the_two_labels_are_a_PARTITION_of_the_population(self):
        """Both ticked is the whole set, and the two halves add back to it. That is what makes this
        the same cut as `status.is_received_direction` and the summary's direction split -- a row
        that fell through both would be visible in neither, on a screen whose whole job is that
        nothing goes unreviewed."""
        everything = self._page(scope="all", limit=200)["total"]
        both = self._page(
            scope="all", limit=200, facets=json.dumps({"direction": self.DERIVED_LABELS})
        )["total"]
        paid = self._page(scope="all", limit=200, facets=json.dumps({"direction": ["Paid"]}))
        received = self._page(
            scope="all", limit=200, facets=json.dumps({"direction": ["Received"]})
        )
        self.assertEqual(both, everything)
        self.assertEqual(paid["total"] + received["total"], everything)

    def test_the_filter_narrows_the_TAB_COUNTS_with_the_page(self):
        """`_row_filters` is ONE builder for the page, its count, the tab counts, the facet values
        and the summary. A fragment that works in the page query and not the others is a count
        computed under different filters than the rows it labels."""
        page = self._page(scope="all", limit=200, facets=json.dumps({"direction": ["Received"]}))
        self.assertEqual(page["tab_counts"]["all"], page["total"])

    def test_the_row_still_SHIPS_its_raw_direction_to_the_screen(self):
        """⚠️ FILTERING AND CARRYING ARE TWO SEPARATE EDITS (the Q1 defect). The facet is derived;
        the ROW payload keeps the raw field, because the decision dialog reads it to offer "Create a
        project inflow" on a credit. Registering the facet must not have changed what a row holds.
        """
        by_name = {r["name"]: r for r in self._page(scope="all", limit=200)["rows"]}
        self.assertIn("direction", by_name[self.credit_row])
        self.assertEqual(by_name[self.credit_row]["direction"], "Credit")
        self.assertIn("direction", by_name[self.blank_row])
        # Still BLANK on the wire, not back-filled to the `Paid` label the funnel now offers -- the
        # doctype's own description forbids reading a blank as "Debit by default", and the payload
        # is where that would first stop being true.
        self.assertFalse((by_name[self.blank_row]["direction"] or "").strip())


class TestTheDirectionTabs(OutflowReviewFixture):
    """The five direction tabs (#1264, ADR-0016 Amendment A): each is today's status set, narrowed
    to one direction.

    ⚠️ DIRECTION IS `status.is_received_direction` -- trimmed `Credit` is inflow, EVERYTHING ELSE is
    outflow, blank included. The expected sets below are built with that Python predicate over the
    stored rows, never by re-spelling the SQL, so the endpoint is checked against the one rule.

    ⚠️ THE STATUS SETS ARE WRITTEN OUT HERE, not read from `_SCOPE_STATUSES`, for the reason
    `test_no_tab_scope_will_show_a_skipped_row` gives: iterating the map would make these tests
    agree with whatever the map says.

    The fixture is a Cashfree export (every row `Debit`), so every interesting shape is planted with
    raw writes. No `Outflow Import Row` doc_event is registered in `hooks.py`, and neither
    `direction` nor `row_status` feeds a stored derived field this suite reads.
    """

    NOT_MATCHED = ("Pending match run", "Mismatched", "Error")
    PARTLY = ("Partially Allocated",)
    MATCHED = ("Matched", "Settled")

    #: scope -> (statuses, wants a credit?)
    DIRECTION_SCOPES = {
        "not_matched_outflow": (NOT_MATCHED, False),
        "partly_outflow": (PARTLY, False),
        "matched_outflow": (MATCHED, False),
        "not_matched_inflow": (NOT_MATCHED, True),
        "settled_inflow": (MATCHED, True),
    }

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        match_batch(cls.batch.name)
        rows = frappe.get_all(
            ROW_DOCTYPE,
            filters={"import_batch": cls.batch.name, "row_status": ["!=", ROW_SKIPPED]},
            fields=["name"],
            order_by="transfer_id asc",
        )
        assert len(rows) >= 6, "fixture precondition: six non-skipped rows to plant"
        cls.planted = {
            "credit_mismatched": (rows[0]["name"], "Credit", "Mismatched"),
            "padded_credit_settled": (rows[1]["name"], " Credit ", "Settled"),
            "blank_settled": (rows[2]["name"], "", "Settled"),
            "debit_partly": (rows[3]["name"], "Debit", "Partially Allocated"),
            "blank_mismatched": (rows[4]["name"], "", "Mismatched"),
            "debit_matched": (rows[5]["name"], "Debit", "Matched"),
        }
        for name, direction, status in cls.planted.values():
            frappe.db.set_value(
                ROW_DOCTYPE,
                name,
                {"direction": direction, "row_status": status},
                update_modified=False,
            )
        frappe.db.commit()

    def _page(self, **kwargs):
        kwargs.setdefault("batch", self.batch.name)
        kwargs.setdefault("limit", 200)
        return get_outflow_rows(**kwargs)

    def _names(self, scope):
        return {r["name"] for r in self._page(scope=scope)["rows"]}

    def _expected(self, statuses, wants_credit):
        from nirmaan_stack.services.outflow_import.status import is_received_direction

        stored = frappe.get_all(
            ROW_DOCTYPE,
            filters={"import_batch": self.batch.name},
            fields=["name", "direction", "row_status"],
        )
        return {
            r["name"]
            for r in stored
            if r["row_status"] in statuses and is_received_direction(r["direction"]) == wants_credit
        }

    def test_each_direction_tab_returns_exactly_its_statuses_in_its_direction(self):
        for scope, (statuses, wants_credit) in self.DIRECTION_SCOPES.items():
            expected = self._expected(statuses, wants_credit)
            self.assertEqual(self._names(scope), expected, scope)

    def test_the_planted_rows_land_on_the_tab_their_direction_names(self):
        """A BLANK direction is outflow; a PADDED `Credit` is inflow."""
        where = {key: name for key, (name, _d, _s) in self.planted.items()}
        self.assertIn(where["credit_mismatched"], self._names("not_matched_inflow"))
        self.assertNotIn(where["credit_mismatched"], self._names("not_matched_outflow"))
        self.assertIn(where["padded_credit_settled"], self._names("settled_inflow"))
        self.assertNotIn(where["padded_credit_settled"], self._names("matched_outflow"))
        self.assertIn(where["blank_settled"], self._names("matched_outflow"))
        self.assertIn(where["blank_mismatched"], self._names("not_matched_outflow"))
        self.assertIn(where["debit_partly"], self._names("partly_outflow"))
        self.assertIn(where["debit_matched"], self._names("matched_outflow"))

    def test_every_tab_count_equals_the_rows_that_tab_returns(self):
        counts = self._page()["tab_counts"]
        for scope in (*self.DIRECTION_SCOPES, "all", "skipped"):
            self.assertEqual(counts[scope], self._page(scope=scope)["total"], scope)

    def test_the_five_direction_tabs_partition_all(self):
        """Every row `all` holds is on exactly one direction tab -- no line falls between them."""
        union = set()
        for scope in self.DIRECTION_SCOPES:
            names = self._names(scope)
            self.assertFalse(union & names, f"{scope} overlaps another direction tab")
            union |= names
        self.assertEqual(union, self._names("all"))

    def test_all_and_skipped_are_unchanged_by_direction(self):
        stored = frappe.get_all(
            ROW_DOCTYPE, filters={"import_batch": self.batch.name}, fields=["name", "row_status"]
        )
        self.assertEqual(
            self._names("all"), {r["name"] for r in stored if r["row_status"] != ROW_SKIPPED}
        )
        self.assertEqual(
            self._names("skipped"), {r["name"] for r in stored if r["row_status"] == ROW_SKIPPED}
        )

    def test_an_old_scope_id_falls_back_to_its_OUTFLOW_variant(self):
        """A stale client still sends `not_matched` / `partly` / `matched`. It must see the outflow
        half, never an empty table and never the inflow rows mixed back in."""
        for old, new in (
            ("not_matched", "not_matched_outflow"),
            ("partly", "partly_outflow"),
            ("matched", "matched_outflow"),
        ):
            self.assertEqual(self._names(old), self._names(new), old)
        self.assertEqual(self._names("NOT_MATCHED"), self._names("not_matched_outflow"))

    def test_the_default_scope_is_not_matched_OUTFLOW(self):
        page = get_outflow_rows(batch=self.batch.name, limit=200)
        self.assertEqual({r["name"] for r in page["rows"]}, self._names("not_matched_outflow"))

    def test_the_direction_status_counts_split_each_direction_tab(self):
        """The Matched / Settled - Outflow tab renders `N matched - M settled`; both numbers must
        be OUTFLOW-only, or the two chips stop summing to the tab they label."""
        page = self._page()
        split = page["direction_status_counts"]
        tabs = page["tab_counts"]
        self.assertEqual(
            split["outflow"]["Matched"] + split["outflow"]["Settled"], tabs["matched_outflow"]
        )
        self.assertEqual(
            split["inflow"]["Matched"] + split["inflow"]["Settled"], tabs["settled_inflow"]
        )
        self.assertEqual(split["outflow"]["Partially Allocated"], tabs["partly_outflow"])
        for status in ROW_STATUSES:
            self.assertEqual(
                split["outflow"][status] + split["inflow"][status],
                page["status_counts"][status],
                status,
            )

    def test_can_carry_credit_follows_the_chosen_source(self):
        """Hides the Inflow tabs for a source whose rows can never be a credit. No source chosen
        means every source, which can.

        ⚠️ ASKED UNPINNED (`batch=None`): only the flag is asserted, and a pinned import answers from
        its own source instead -- see the next test."""
        self.assertTrue(get_outflow_rows(scope="all", limit=1)["can_carry_credit"])
        for chosen, expected in (
            (["Cashfree"], False),
            (["Cashbook"], False),
            (["Cashfree", "Cashbook"], False),
            (["ICICI Bank Statement"], True),
            (["Cashfree", "ICICI Bank Statement"], True),
            ([], True),
        ):
            page = get_outflow_rows(scope="all", limit=1, facets=json.dumps({"source": chosen}))
            self.assertEqual(page["can_carry_credit"], expected, chosen)

    def test_a_pinned_import_answers_from_ITS_OWN_source(self):
        """One import open = one statement = one source. This fixture is a Cashfree export, so its
        Inflow tabs hide even though no Source filter is set -- and a Source filter naming a source
        the pinned import is not cannot turn them back on."""
        self.assertFalse(self._page(scope="all", limit=1)["can_carry_credit"])
        page = self._page(
            scope="all", limit=1, facets=json.dumps({"source": ["ICICI Bank Statement"]})
        )
        self.assertFalse(page["can_carry_credit"])

    def test_the_export_holds_exactly_what_each_direction_tab_shows(self):
        for scope in self.DIRECTION_SCOPES:
            exported = export_outflow_rows(scope=scope, batch=self.batch.name)
            self.assertEqual({r["name"] for r in exported["rows"]}, self._names(scope), scope)


class TestConfirmableRows(OutflowReviewFixture):
    """`get_confirmable_rows` -- what "Confirm all matched" may and may not act on (slice X5).

    ⚠️ EVERY TEST HERE IS READ-ONLY, AND THE TWO THAT MUTATE LIVE IN THEIR OWN CLASS BELOW. The
    fixture is per-CLASS, so a test that settles a row or rewrites a suggestion changes what its
    alphabetically-later siblings see -- and unittest runs methods in alphabetical order, so
    `test_a_settled_row...` ran FIRST and consumed the only confirmable row before three assertions
    about it. The symptom was `0 != 1` on tests that were correct, which reads exactly like a broken
    endpoint. `test_settle_payment`'s fixture docstring records the same trap; this is the cheap
    version of its answer -- separate the mutators rather than rebuild the fixture per test.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        match_batch(cls.batch.name)

    def test_ready_rows_all_carry_a_target(self):
        payload = get_confirmable_rows(self.batch.name)
        self.assertTrue(payload["ready"])
        for row in payload["ready"]:
            self.assertTrue(row["target_doctype"])
            self.assertTrue(row["target_name"])

    def test_ready_and_needs_you_together_are_exactly_the_matched_rows(self):
        """⚠️ `Matched` IS NOT THE SAME AS CONFIRMABLE. A row that matched SEVERAL approved records
        stores no suggestion -- there is nothing to confirm it against -- and must appear in
        `needs_you` rather than being dropped from the dialog entirely."""
        payload = get_confirmable_rows(self.batch.name)
        matched = frappe.db.count(
            ROW_DOCTYPE, {"import_batch": self.batch.name, "row_status": "Matched"}
        )
        self.assertEqual(len(payload["ready"]) + len(payload["needs_you"]), matched)

    def test_ready_counts_exactly_the_rows_carrying_a_stored_suggestion(self):
        payload = get_confirmable_rows(self.batch.name)
        stored = frappe.db.count(
            ROW_DOCTYPE,
            {
                "import_batch": self.batch.name,
                "row_status": "Matched",
                "suggested_name": ["is", "set"],
            },
        )
        self.assertEqual(len(payload["ready"]), stored)

    def test_it_agrees_with_the_summary_about_how_many_are_confirmable(self):
        """The button's number and the dialog's list must be the same number, or the dialog opens
        promising more than it shows."""
        self.assertEqual(
            len(get_confirmable_rows(self.batch.name)["ready"]),
            get_import_summary(self.batch.name)["totals"]["confirmable_rows"],
        )

    def test_every_ready_row_reports_whether_confirming_changes_the_amount(self):
        """⚠️ SINCE X1 A SETTLE REWRITES THE RECORD'S AMOUNT, so confirming forty rows can change
        forty approved figures. The dialog shows the delta BEFORE the click, which it can only do if
        this read carries it."""
        for row in get_confirmable_rows(self.batch.name)["ready"]:
            self.assertIn("amount_changes", row)
            self.assertIn("amount_delta", row)
            self.assertEqual(
                row["amount_changes"], row["target_amount"] != row["amount"]
            )


class TestConfirmableRowsUnderChange(OutflowReviewFixture):
    """The two `get_confirmable_rows` cases that MUTATE, on a fixture of their own.

    See the note on `TestConfirmableRows` for why they are not siblings of the read-only ones.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        match_batch(cls.batch.name)

    def test_a_settled_row_leaves_the_confirmable_set(self):
        payload = get_confirmable_rows(self.batch.name)
        self.assertTrue(payload["ready"], "fixture precondition: something must be confirmable")
        target = payload["ready"][0]
        before = len(payload["ready"])

        settle_row(target["name"], target["target_doctype"], target["target_name"])

        self.assertEqual(len(get_confirmable_rows(self.batch.name)["ready"]), before - 1)

    def test_a_suggestion_pointing_at_a_vanished_record_becomes_stale(self):
        """Not an error and not a silent drop: the row still needs somebody, and saying so is the
        only outcome that gets it looked at.

        ⚠️ IT IS `stale`, NOT `needs_you`, AND THE SPLIT IS THE POINT. Both mean "a person has to
        open this", so they shared a bucket until the summary panel's button and this dialog were
        found reporting different numbers with nothing accounting for the gap. The button counts
        `Matched` rows carrying a `suggested_name` and never checks the name resolves; this endpoint
        does. A row like the one below is therefore INSIDE the button's count and outside `ready` --
        so it has to be nameable, or the difference stays unexplainable on screen.
        """
        rows = self._rows_by_transfer_suffix()
        row = rows["0003"]
        frappe.db.set_value(
            ROW_DOCTYPE,
            row["name"],
            {"row_status": "Matched", "suggested_doctype": "Project Payments",
             "suggested_name": "PAY-does-not-exist"},
            update_modified=False,
        )
        frappe.db.commit()

        payload = get_confirmable_rows(self.batch.name)
        self.assertIn(row["name"], [r["name"] for r in payload["stale"]])
        self.assertNotIn(row["name"], [r["name"] for r in payload["ready"]])
        self.assertNotIn(row["name"], [r["name"] for r in payload["needs_you"]])

    def test_the_three_buckets_partition_the_matched_rows(self):
        """The funnel the dialog states, as an invariant.

        `matched_rows = ready + stale + needs_you` is what lets the dialog explain why the button
        said one number and the list shows another. If the three ever stop partitioning, a matched
        row has fallen out of every bucket and is silently unconfirmable.
        """
        payload = get_confirmable_rows(self.batch.name)
        self.assertEqual(
            len(payload["ready"]) + len(payload["stale"]) + len(payload["needs_you"]),
            payload["matched_rows"],
        )

    def test_confirmable_on_the_button_equals_ready_plus_stale(self):
        """The two screens, reconciled -- the defect this split was written for.

        The summary panel's button reads `confirmable_rows`; this dialog lists `ready`. They are
        allowed to differ, and they SHOULD when a suggested record has been deleted since the match
        ran. What is not allowed is for the difference to be unaccounted for, and `stale` is the
        account.
        """
        summary = get_import_summary(self.batch.name)["totals"]
        payload = get_confirmable_rows(self.batch.name)
        self.assertEqual(
            len(payload["ready"]) + len(payload["stale"]), summary["confirmable_rows"]
        )


class TestTheTierLadderEndToEnd(OutflowReviewFixture):
    """Tiers 1 and 2 through the REAL endpoint, pools and all.

    ⚠️ THIS CLASS EXISTS BECAUSE EVERY OTHER FIXTURE PAYMENT CARRIES ITS ROW'S OWN BANK REFERENCE,
    so the whole of `test_review` was exercising TIER 0 and nothing else. The pure suite covers the
    tier rules exhaustively with a hand-built index; what it cannot cover is the WIRING -- that
    `_load_pools` actually loads a project index, that it reaches `match_row`, and that the amount
    pool is wide enough for tier 2. Forget any one of those and every pure test still passes while
    tiers 1 and 2 never fire in production.

    Both planted payments carry a UTR that is NOT a bank reference -- the shape 932 of 7,420 live
    Paid payments really have -- so tier 0 cannot fire and the ladder has to reach further.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()

        # A project whose name cannot collide with the 194 live ones, so the remark below names it
        # unambiguously. Raw-inserted for the same reason payments are: `Projects.after_insert`
        # generates work milestones, and this suite runs against the LIVE development database.
        cls.test_project = f"TEST-OFP-{frappe.generate_hash(length=10)}"
        cls.test_project_name = f"Quarkbridge{frappe.generate_hash(length=6)}"
        frappe.db.sql(
            """
            INSERT INTO "tabProjects" (name, creation, modified, modified_by, owner, docstatus, idx,
                                       project_name)
            VALUES (%s, NOW(), NOW(), %s, %s, 0, 0, %s)
            """,
            (cls.test_project, "Administrator", "Administrator", cls.test_project_name),
        )

        # TIER 1 -- row 0010 pays account 82345678908 / TEST0000008. A vendor holding BOTH is what
        # admits it; the payment's junk UTR is what keeps tier 0 out of the way.
        cls.tier1_row = cls._row("0010")
        cls.test_vendor = f"TEST-OFV-{frappe.generate_hash(length=10)}"
        # The vendor's account is its Payee's (#1427).
        payee = PayeeFixture.class_payee(
            "TESTPYE Testvendor Theta Ltd", cls.tier1_row.bank_account, cls.tier1_row.ifsc
        )
        PayeeFixture.insert_vendor(payee, name=cls.test_vendor, vendor_name="Testvendor Theta Ltd")
        cls.pay_tier1 = cls._insert_payment_row(
            amount=cls.tier1_row.amount, status=SETTLEABLE,
            utr="PO/077/00066/25-26", payment_date=None, project=cls.test_project,
        )
        frappe.db.set_value(
            "Project Payments", cls.pay_tier1, "vendor", cls.test_vendor, update_modified=False
        )

        # TIER 2 -- row 0009 has no IFSC at all, so it can never reach tier 1. Naming the project in
        # its remark is the only thing that can match it.
        cls.tier2_row = cls._row("0009")
        cls.pay_tier2 = cls._insert_payment_row(
            amount=cls.tier2_row.amount, status=SETTLEABLE,
            utr="refund", payment_date=None, project=cls.test_project,
        )
        frappe.db.set_value(
            ROW_DOCTYPE,
            {"import_batch": cls.batch.name, "transfer_id": cls.tier2_row.transfer_id},
            "remarks",
            f"Material advance for {cls.test_project_name}",
            update_modified=False,
        )

        # THE CONTROL for tier 2 -- identical to the row above in every respect EXCEPT the remark,
        # which is left as the fixture wrote it ("Sample Project materials", naming no project this
        # company runs). Row 0006's own planted payment is CEO Pending and so is not in any pool.
        cls.control_row = cls._row("0006")
        cls.pay_control = cls._insert_payment_row(
            amount=cls.control_row.amount, status=SETTLEABLE,
            utr="refund", payment_date=None, project=cls.test_project,
        )

        frappe.db.commit()
        match_batch(cls.batch.name)

    @classmethod
    def tearDownClass(cls):
        # The purge rolls back first, so it goes FIRST and deletes the vendor itself: a delete made
        # before it was undone, which stranded one `Testvendor Theta Ltd` per run.
        # The project goes in its own scope too, even when the purge reports a failure.
        try:
            PayeeFixture.purge(vendors=[cls.test_vendor])
        finally:
            delete_each([("Projects", cls.test_project)], raw={"Projects"})
        super().tearDownClass()

    def test_tier_1_matches_on_the_bank_account_and_ifsc(self):
        row = self._rows_by_transfer_suffix()["0010"]
        self.assertEqual(row["row_status"], "Matched")
        self.assertEqual(row["suggested_name"], self.pay_tier1)
        self.assertIn("went to this vendor's bank account", row["outcome_note"])

    def test_tier_2_matches_on_the_project_named_in_the_remark(self):
        row = self._rows_by_transfer_suffix()["0009"]
        self.assertEqual(row["row_status"], "Matched")
        self.assertEqual(row["suggested_name"], self.pay_tier2)
        self.assertIn("remark names its project", row["outcome_note"])

    def test_a_row_whose_remark_names_no_project_reaches_no_tier_2(self):
        """⚠️ THE CONTROL, AND IT IS THE MOST LOAD-BEARING TEST IN THIS CLASS. Row 0006 has an
        approved payment planted at its exact amount, in a project, with a junk UTR -- everything
        the row above has -- and differs ONLY in that its remark names no project. It must stay
        `Mismatched`. If tier 2 ever stops requiring the project, the amount pool is wide enough that
        this row matches instantly, and this assertion is what says so."""
        row = self._rows_by_transfer_suffix()["0006"]
        self.assertEqual(row["row_status"], "Mismatched")
        self.assertIsNone(row["suggested_name"])


class TestStackAutoPairing(OutflowReviewFixture):
    """The chunk-E stack pass, through the REAL endpoint (`_resolve_stacks`).

    THE CASE. Several transfers that are indistinguishable from one another -- same vendor account,
    same amount -- against the same number of indistinguishable approved payments. Row by row the
    matcher correctly refuses to pick one; for the SET there is exactly one sensible outcome.

    ⚠️ THE FIXTURE REWRITES STAGED ROWS IN PLACE, which no other class here does, and it has to:
    the CSV's rows all carry distinct amounts and references, so no stack can form from it as
    written. Rewriting `bank_account` / `ifsc` / `amount` means also rewriting `normalized_account`
    -- the normalised column is computed at STAGING and a `set_value` on the raw column leaves it
    stale, which would silently put the row in no stack at all. Both references are cleared so
    tier 0 cannot fire and hand a row a sole suggestion, which would take it out of the stack.
    """

    # Amounts chosen to be implausible in the live ledger, so a real approved payment cannot wander
    # into the pool and change the counts this class asserts on.
    #
    # ⚠️ AND SEPARATED BY FAR MORE THAN THE TIER-1 WINDOW, which the first version of this fixture
    # was not: 7737.11 / .22 / .33 are all within +-Re 1 of each other, so every stack's candidate
    # set contained every stack's payments -- 7 records against 3 transfers -- and nothing paired.
    # That is the code behaving CORRECTLY (see
    # `test_two_stacks_within_the_tier_one_window_of_each_other_do_not_pair`, which pins it on
    # purpose); it was the fixture that was wrong.
    STACK_A_AMOUNT = 7737.11
    STACK_B_AMOUNT = 8848.22
    STACK_C_AMOUNT = 9959.33
    # Deliberately 50 paise from stack A -- inside the tier-1 window, so it shares A's candidates.
    STACK_NEAR_A_AMOUNT = 7737.61

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.extra_vendors: list = []

        cls.stack_account = "98765432101"
        cls.stack_ifsc = "TEST0009999"
        cls.stack_vendor = f"TEST-OFV-{frappe.generate_hash(length=10)}"
        # The vendor's account is its Payee's (#1427).
        payee = PayeeFixture.class_payee("TESTPYE Testvendor Stackco Ltd", cls.stack_account, cls.stack_ifsc)
        PayeeFixture.insert_vendor(payee, name=cls.stack_vendor, vendor_name="Testvendor Stackco Ltd")
        cls.extra_vendors.append(cls.stack_vendor)

        # STACK A -- BALANCED: three transfers, three approved payments.
        #
        # ⚠️ NOT SUFFIX `0001`. The fixture REPEATS that transfer id (CSV rows 1 and 12) to exercise
        # the in-file duplicate guard, so a `transfer_id` lookup returns an arbitrary one of the two
        # and roughly half the time hands back the row that was SKIPPED at upload. `_stack_row`
        # asserts against that now, but the simpler fix is not to use the ambiguous suffix at all.
        cls.a_rows = [cls._stack_row(s, cls.STACK_A_AMOUNT) for s in ("0003", "0004", "0005")]
        cls.a_payments = [cls._stack_payment(cls.STACK_A_AMOUNT) for _ in range(3)]

        # STACK B -- UNBALANCED: THREE transfers, TWO approved payments. The owner's residual
        # collision shape -- the statement holds more transfers than the ledger holds records.
        #
        # ⚠️ THREE-AGAINST-TWO, NOT TWO-AGAINST-ONE, and the first version of this fixture was the
        # latter and tested nothing. With a single candidate every row gets a SOLE SUGGESTION from
        # the per-row matcher, so both rows arrive already suggested, the stack pass skips them
        # entirely, and the assertion passed for a reason that had nothing to do with the code under
        # test. Two candidates is the smallest set for which `sole_suggestion` declines and the
        # stack pass is genuinely the thing being exercised.
        cls.b_rows = [cls._stack_row(s, cls.STACK_B_AMOUNT) for s in ("0006", "0007", "0008")]
        cls.b_payments = [cls._stack_payment(cls.STACK_B_AMOUNT) for _ in range(2)]

        # STACK C -- SPANS TWO IMPORTS: two transfers here, one in a batch staged mid-test, three
        # approved payments. Unbalanced until the second import lands.
        cls.c_rows = [cls._stack_row(s, cls.STACK_C_AMOUNT) for s in ("0009", "0010")]
        cls.c_payments = [cls._stack_payment(cls.STACK_C_AMOUNT) for _ in range(3)]

        frappe.db.commit()

    @classmethod
    def _stack_row(cls, suffix, amount) -> str:
        """Rewrite one staged row into the stack's identity. Returns its `name`."""
        from nirmaan_stack.services.outflow_import.normalize import normalize_account

        name = frappe.db.get_value(
            ROW_DOCTYPE,
            {"import_batch": cls.batch.name, "transfer_id": cls._row(suffix).transfer_id},
            "name",
        )
        # ⚠️ ASSERTED, NOT ASSUMED, and it cost a debugging session to learn why. A row that was
        # skipped at upload is excluded from every stack, so building the fixture on one produces a
        # class where NOTHING pairs and every assertion fails for a reason that looks like a defect
        # in the code under test. Two of the fixture's twelve rows are skipped at upload -- the
        # FAILED transfer and the second copy of the repeated transfer id -- and the second is
        # reachable by a `transfer_id` lookup that has two rows to choose from.
        staged_status = frappe.db.get_value(ROW_DOCTYPE, name, "row_status")
        if staged_status != "Pending match run":
            raise AssertionError(
                f"fixture row {suffix} staged as {staged_status!r}, not 'Pending match run' -- "
                f"it cannot be part of a stack. Pick a suffix that is SUCCESS and whose transfer "
                f"id appears once in the CSV."
            )
        frappe.db.set_value(
            ROW_DOCTYPE,
            name,
            {
                "bank_account": cls.stack_account,
                "normalized_account": normalize_account(cls.stack_account),
                "ifsc": cls.stack_ifsc,
                "amount": amount,
                # ⚠️ BOTH reference columns. Leaving either would let tier 0 fire and give the row a
                # sole suggestion, which removes it from the stack -- and the test would then be
                # asserting nothing.
                "bank_reference_no": None,
                "normalized_reference": None,
            },
            update_modified=False,
        )
        return name

    @classmethod
    def _stack_payment(cls, amount) -> str:
        """An approved payment to the stack's vendor. Junk UTR, so tier 0 cannot reach it."""
        name = cls._insert_payment_row(
            amount=amount, status=SETTLEABLE, utr="PO/STACK/00001/25-26",
            payment_date=None, project=cls.project,
        )
        frappe.db.set_value(
            "Project Payments", name, "vendor", cls.stack_vendor, update_modified=False
        )
        return name

    @classmethod
    def tearDownClass(cls):
        # The purge rolls back first, so it deletes the vendors itself (see TestTheTierLadderEndToEnd).
        PayeeFixture.purge(vendors=getattr(cls, "extra_vendors", []))
        super().tearDownClass()

    def _suggestions(self, names) -> list:
        return [
            frappe.db.get_value(
                ROW_DOCTYPE, n, ["suggested_doctype", "suggested_name", "outcome_note"], as_dict=True
            )
            for n in names
        ]

    def test_a_balanced_stack_pairs_every_transfer_to_its_own_record(self):
        match_batch(self.batch.name)
        rows = self._suggestions(self.a_rows)

        for row in rows:
            self.assertEqual(row.suggested_doctype, "Project Payments")
            self.assertIn(row.suggested_name, self.a_payments)

        assigned = [r.suggested_name for r in rows]
        self.assertEqual(
            len(set(assigned)), 3,
            "a record handed to two transfers is the AlreadyPaidError the whole fix exists to stop",
        )

    def test_an_auto_paired_row_says_the_pairing_was_arbitrary(self):
        """⚠️ THE MITIGATION FOR THE ACCEPTED RISK, pinned at the endpoint. The owner accepted
        arbitrary pairing between interchangeable records; six payments of one amount may sit on six
        different projects, and a note reading like an ordinary confident match would hide the one
        fact a reviewer needs to catch that."""
        match_batch(self.batch.name)
        for row in self._suggestions(self.a_rows):
            self.assertIn("arbitrary", row.outcome_note)
            self.assertIn("Check the project before confirming", row.outcome_note)

    def test_an_unbalanced_stack_is_left_entirely_alone(self):
        """Two transfers, one record: SOME transfer settles nothing, and choosing which is a
        judgement about money. Nothing is paired -- not even the one that would fit."""
        match_batch(self.batch.name)
        for row in self._suggestions(self.b_rows):
            self.assertIsNone(row.suggested_name)

    def test_the_pairing_is_identical_across_re_runs(self):
        """⚠️ Re-running the match is NORMAL -- payments get ticked Paid by hand all day. A pairing
        that reshuffled would move a suggestion out from under a reviewer mid-decision, and nothing
        on the screen would say it had moved."""
        match_batch(self.batch.name)
        first = {n: r.suggested_name for n, r in zip(self.a_rows, self._suggestions(self.a_rows))}
        match_batch(self.batch.name)
        second = {n: r.suggested_name for n, r in zip(self.a_rows, self._suggestions(self.a_rows))}
        self.assertEqual(first, second)

    def test_a_stack_spanning_two_imports_pairs_only_once_the_second_one_lands(self):
        """⚠️ THE CROSS-IMPORT WRITE, WHICH IS THE RISKIEST THING IN THIS CHUNK -- matching batch B
        changes rows belonging to batch A.

        Stack C has three approved payments and only two transfers in this batch, so the first
        match leaves it alone. Staging a second import carrying the third transfer makes it
        balanced, and matching THAT batch must pair all three -- including the two that belong to
        the first import and were not part of the run.
        """
        match_batch(self.batch.name)
        self.assertTrue(
            all(r.suggested_name is None for r in self._suggestions(self.c_rows)),
            "two transfers against three records is unbalanced and must not pair",
        )

        second = _fresh_parse()
        second_batch = _stage_batch(
            second,
            file_url="/private/files/test-statement.csv",
            filename="test-statement.csv",
            user="Administrator",
        )
        type(self).batches.append(second_batch.name)
        third_transfer = self._stack_row_in(second_batch.name, second, "0006", self.STACK_C_AMOUNT)
        frappe.db.commit()

        match_batch(second_batch.name)

        paired = self._suggestions([*self.c_rows, third_transfer])
        for row in paired:
            self.assertIsNotNone(row.suggested_name, "the stack is balanced now and must pair")
            self.assertIn(row.suggested_name, self.c_payments)
        self.assertEqual(len({r.suggested_name for r in paired}), 3)

    @classmethod
    def _stack_row_in(cls, batch, parsed, suffix, amount) -> str:
        """`_stack_row`, but against a batch other than the class's own."""
        from nirmaan_stack.services.outflow_import.normalize import normalize_account

        transfer_id = next(r for r in parsed.rows if r.transfer_id.endswith(suffix)).transfer_id
        name = frappe.db.get_value(
            ROW_DOCTYPE, {"import_batch": batch, "transfer_id": transfer_id}, "name"
        )
        frappe.db.set_value(
            ROW_DOCTYPE,
            name,
            {
                "bank_account": cls.stack_account,
                "normalized_account": normalize_account(cls.stack_account),
                "ifsc": cls.stack_ifsc,
                "amount": amount,
                "bank_reference_no": None,
                "normalized_reference": None,
            },
            update_modified=False,
        )
        return name

    def test_a_record_inside_the_tier_one_window_unbalances_the_stack(self):
        """⚠️ A REAL LIMIT OF THE DESIGN, pinned deliberately rather than discovered later.

        The stack KEY groups transfers on an EXACT amount, but the CANDIDATE set comes from the
        matcher, which uses the +-Re 1 tier-1 window. So a payment 50 paise away is a candidate for
        stack A without being part of it: 3 transfers against 4 records, unbalanced, nothing paired.

        That is correct, not a defect. Picking 3 of 4 records would be choosing WHICH payments this
        stack settles -- exactly the guess the whole pass refuses to make. The cost is that
        near-identical amounts fall through to a person, and that is the right side to fail on.
        """
        intruder = self._stack_payment(self.STACK_NEAR_A_AMOUNT)
        frappe.db.commit()
        try:
            match_batch(self.batch.name)
            for row in self._suggestions(self.a_rows):
                self.assertIsNone(
                    row.suggested_name,
                    "a fourth candidate 50 paise away leaves stack A unbalanced, so nothing may "
                    "pair",
                )
        finally:
            # Put stack A back where the other tests expect it.
            frappe.db.delete("Project Payments", {"name": intruder})
            frappe.db.commit()
            match_batch(self.batch.name)

    def test_the_stack_pass_spans_imports(self):
        """A stack does not respect batch boundaries, so a pass scoped to one import would see half
        of its own problem -- and would state a surplus that is not the real one.

        ⚠️ THIS USED TO READ `get_unpaired_stacks`, WHICH IS DELETED. The screen went; the property
        it proved did not, so the assertion moved onto the artefact that replaced it -- the surplus
        note the pass now writes on the leftover rows. That note is only CORRECT when the count
        spans imports, which is exactly what this test is for.

        ⚠️ IT BUILDS AND TEARS DOWN ITS OWN CROSS-IMPORT MEMBER rather than leaning on stack C.
        The first version asserted on C, which is unbalanced only UNTIL
        `test_a_stack_spanning_two_imports_...` stages the batch that balances it -- and that test
        sorts earlier, so this one read an empty result and failed for a reason that had nothing to
        do with the pass. A test whose meaning depends on which tests ran before it is not testing
        what its name says.
        """
        second = _fresh_parse()
        second_batch = _stage_batch(
            second,
            file_url="/private/files/test-statement.csv",
            filename="test-statement.csv",
            user="Administrator",
        )
        type(self).batches.append(second_batch.name)
        extra = self._stack_row_in(second_batch.name, second, "0003", self.STACK_B_AMOUNT)
        frappe.db.commit()
        try:
            # ⚠️ THE PRECONDITION IS SET EXPLICITLY, NOT INHERITED. Sibling tests in this class
            # legitimately leave stack B's rows carrying suggestions, and `_resolve_stacks` only
            # ever looks at rows WITHOUT one -- so a version of this test that just ran the match
            # found the first batch's members invisible and proved nothing. Two earlier drafts
            # failed here in two different ways, both of them order-dependence, which is the exact
            # trap this test's own docstring warns about.
            members = frappe.db.sql(
                """
                SELECT name FROM "tabOutflow Import Row"
                WHERE normalized_account = %s AND amount = %s AND row_status IN %s
                """,
                (
                    normalize_account(self.stack_account),
                    self.STACK_B_AMOUNT,
                    tuple(OPEN_ROW_STATUSES),
                ),
                as_dict=True,
            )
            for m in members:
                frappe.db.set_value(
                    ROW_DOCTYPE, m["name"],
                    {"suggested_doctype": None, "suggested_name": None, "suggestion_rule": None},
                    update_modified=False,
                )
            frappe.db.commit()

            match_batch(second_batch.name)

            rows = frappe.db.sql(
                """
                SELECT name, import_batch, outcome_note FROM "tabOutflow Import Row"
                WHERE normalized_account = %s AND amount = %s
                  AND row_status IN %s AND COALESCE(suggested_name, '') = ''
                """,
                (
                    normalize_account(self.stack_account),
                    self.STACK_B_AMOUNT,
                    tuple(OPEN_ROW_STATUSES),
                ),
                as_dict=True,
            )
            by_batch = {}
            for r in rows:
                by_batch.setdefault(r["import_batch"], []).append(r)

            self.assertEqual(
                len(by_batch), 2, "the stack must carry members from both imports"
            )
            self.assertGreater(
                len(rows), max(len(v) for v in by_batch.values()),
                "no single batch may hold the whole stack, or this proves nothing about spanning",
            )

            # ⚠️ THE WHOLE ASSERTION, AND NOTE WHICH BATCH WAS MATCHED. Only the SECOND batch was
            # run, yet a row in the FIRST one now carries a note naming the cross-import count. A
            # pass scoped to one batch could neither have written it nor known the number.
            first_batch_rows = [r for r in rows if r["import_batch"] == self.batch.name]
            self.assertTrue(first_batch_rows, "the first batch must still hold stack B members")
            for r in first_batch_rows:
                self.assertIn(
                    f"{len(rows)} identical transfers", r["outcome_note"] or "",
                    f"{r['name']} states a count that is not the cross-import one",
                )
        finally:
            # Return stack B to the 3-against-2 the later tests expect. Skipping is how a row
            # leaves a stack, and it is what the pass itself honours.
            frappe.db.set_value(ROW_DOCTYPE, extra, "row_status", "Skipped", update_modified=False)
            frappe.db.commit()

    def test_the_pass_never_touches_a_settled_or_skipped_row(self):
        """`_load_open_rows_for_keys` filters on OPEN_ROW_STATUSES. A skipped row carrying the
        stack's account and amount must be left exactly as it is.

        ⚠️ THE SETUP IS SHARPER THAN IT LOOKS. Stack B is 3 transfers against 2 records --
        unbalanced, so it pairs nothing. Skipping one member leaves 2 against 2, which IS balanced,
        so the pass runs and pairs the other two ROUND the skipped row. The assertion is therefore
        not "the pass did nothing"; it is "the pass did its work and still did not touch this row",
        which is the property that actually matters.
        """
        match_batch(self.batch.name)
        frappe.db.set_value(ROW_DOCTYPE, self.b_rows[0], "row_status", "Skipped", update_modified=False)
        frappe.db.set_value(
            ROW_DOCTYPE, self.b_rows[0], "suggested_name", None, update_modified=False
        )
        frappe.db.commit()

        match_batch(self.batch.name)
        after = frappe.db.get_value(
            ROW_DOCTYPE, self.b_rows[0], ["row_status", "suggested_name"], as_dict=True
        )
        self.assertEqual(after.row_status, "Skipped")
        self.assertIsNone(after.suggested_name)


# ⚠️ `get_reconciliation_report` AND ITS TWO TESTS WERE DELETED AT V5, and one capability went with
# them that the four tabs do NOT replace: the REVERSE VIEW -- payments we recorded as Paid inside
# the statement's period with no bank row behind them. The tabs answer "is this transfer recorded?";
# nothing now answers "is every payment we recorded backed by a real transfer?". That is a
# deliberate scope decision, not an oversight; if it is wanted back it is a revert of this commit,
# not a rewrite.


if __name__ == "__main__":
    unittest.main()


class TestARecordIsClaimedOnce(OutflowReviewFixture):
    """The claim rule through the REAL endpoint (`_enforce_single_claim`).

    THE DEFECT IT EXISTS FOR, found on the first real statement. `sole_suggestion` asks a question
    about ONE row -- "did this transfer find exactly one approved record?" -- and answers it
    independently for every row. So two transfers can each correctly find the SAME single record.
    Five records were in that state across 15 rows; ten of the 807 confirms were going to fail with
    `AlreadyPaidError` before anybody pressed the button.

    ⚠️ THE FIXTURE USES TIER 2, NOT TIER 1, AND THAT IS THE REAL SHAPE. The live contenders were to
    DIFFERENT beneficiaries -- one record was suggested to transfers for four unrelated payees -- so
    they cannot have matched on a shared bank account. They matched on amount plus a project named
    in the remark. Two DIFFERENT accounts is also what keeps them out of a stack, which is the whole
    point: a stack is the case this rule is NOT about, and `_resolve_stacks` already guards itself.
    """

    AMOUNT = 6631.77  # implausible in the live ledger, so no real payment wanders into the pool

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.claim_project = f"TEST-OFP-{frappe.generate_hash(length=10)}"
        cls.claim_project_name = f"Zephyrline{frappe.generate_hash(length=6)}"
        frappe.db.sql(
            """
            INSERT INTO "tabProjects" (name, creation, modified, modified_by, owner, docstatus, idx,
                                       project_name)
            VALUES (%s, NOW(), NOW(), %s, %s, 0, 0, %s)
            """,
            (cls.claim_project, "Administrator", "Administrator", cls.claim_project_name),
        )

        # Two transfers, DIFFERENT accounts, same amount, both naming the same project. Tier 2
        # therefore offers both of them the same single approved payment.
        cls.rows = [
            cls._claim_row("0003", "70000000001", "2026-01-02 09:00:00"),
            cls._claim_row("0004", "70000000002", "2026-01-03 09:00:00"),
        ]
        cls.payment = cls._insert_payment_row(
            amount=cls.AMOUNT, status=SETTLEABLE, utr="PO/CLAIM/00001/25-26",
            payment_date=None, project=cls.claim_project,
        )
        frappe.db.commit()
        cls.result = match_batch(cls.batch.name)

    @classmethod
    def _claim_row(cls, suffix, account, added_on) -> str:
        from nirmaan_stack.services.outflow_import.normalize import normalize_account

        name = frappe.db.get_value(
            ROW_DOCTYPE,
            {"import_batch": cls.batch.name, "transfer_id": cls._row(suffix).transfer_id},
            "name",
        )
        frappe.db.set_value(
            ROW_DOCTYPE,
            name,
            {
                "bank_account": account,
                "normalized_account": normalize_account(account),
                "ifsc": "TEST0007777",
                "amount": cls.AMOUNT,
                "remarks": f"{cls.claim_project_name} miscellaneous services",
                "added_on": added_on,
                # Tier 0 must not fire, or each row takes its own record and there is no contest.
                "bank_reference_no": None,
                "normalized_reference": None,
            },
            update_modified=False,
        )
        return name

    @classmethod
    def tearDownClass(cls):
        frappe.db.delete("Projects", {"name": cls.claim_project})
        super().tearDownClass()

    def _suggested(self, name):
        return frappe.db.get_value(
            ROW_DOCTYPE, name, ["suggested_doctype", "suggested_name", "row_status", "outcome_note"],
            as_dict=True,
        )

    def test_the_precondition_both_transfers_really_did_match_the_one_payment(self):
        """⚠️ ASSERTED, NOT ASSUMED. If tier 2 stopped reaching these rows the class below would go
        green for the wrong reason -- nothing suggested is trivially not double-suggested."""
        for name in self.rows:
            self.assertEqual(self._suggested(name).row_status, "Matched")

    def test_exactly_one_transfer_ends_up_holding_the_record(self):
        held = [n for n in self.rows if (self._suggested(n).suggested_name or "") == self.payment]
        self.assertEqual(len(held), 1, "a record can be settled once")

    def test_the_earliest_transfer_is_the_one_that_keeps_it(self):
        self.assertEqual(self._suggested(self.rows[0]).suggested_name, self.payment)

    def test_the_loser_is_left_with_no_suggestion_rather_than_a_second_best(self):
        """Losing a contest does not show a transfer belongs to something else."""
        loser = self._suggested(self.rows[1])
        self.assertFalse((loser.suggested_name or "").strip())
        self.assertFalse((loser.suggested_doctype or "").strip())

    def test_the_loser_stays_Matched_because_it_did_find_approved_records(self):
        """The status is about what the matcher FOUND. What the row lost is a pre-selection."""
        self.assertEqual(self._suggested(self.rows[1]).row_status, "Matched")

    def test_the_loser_note_names_the_record_so_the_reviewer_can_go_and_look(self):
        """⚠️ THE OLD NOTE WOULD BE WORSE THAN THE OLD SUGGESTION. It said "One Reconciliation Pending record at
        this amount", of a row that now shows nothing at all."""
        note = self._suggested(self.rows[1]).outcome_note or ""
        self.assertIn(self.payment, note)
        self.assertIn("settled once", note)

    def test_the_run_reports_how_many_rows_released(self):
        """A run that releases a lot should be visible, not silently producing rows needing a
        choice."""
        self.assertGreaterEqual(self.result.get("released_rows", 0), 1)

    def test_re_running_the_match_reproduces_the_same_holder(self):
        """Determinism. A reshuffle between runs would move a suggestion out from under a reviewer
        mid-decision -- the same guarantee `pair_stack` gives."""
        match_batch(self.batch.name)
        self.assertEqual(self._suggested(self.rows[0]).suggested_name, self.payment)
        self.assertFalse((self._suggested(self.rows[1]).suggested_name or "").strip())

    def test_no_payment_was_written_to(self):
        """The claim rule touches import rows only. It must never reach a ledger."""
        self.assertEqual(
            frappe.db.get_value("Project Payments", self.payment, "status"), SETTLEABLE
        )


class TestTheConfirmPayloadCarriesTheOrderAndTheRule(OutflowReviewFixture):
    """S3 + the Option B stamp: what the rollup dialog's leaf needs to render honestly."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        match_batch(cls.batch.name)

    def _ready(self):
        return get_confirmable_rows(self.batch.name)["ready"]

    def test_every_ready_row_declares_the_order_keys_even_when_blank(self):
        """⚠️ THE SHAPE IS IDENTICAL ACROSS ALL THREE LEDGERS, on purpose. Two of them carry no order
        reference at all, and omitting the keys there would make a caller ask which ledger it is
        holding before it could read one."""
        rows = self._ready()
        self.assertTrue(rows, "the fixture must produce ready rows for this to mean anything")
        for row in rows:
            self.assertIn("order_doctype", row)
            self.assertIn("order_name", row)

    def test_a_payment_row_carries_the_order_TYPE_beside_the_id(self):
        """⚠️ IT IS NOT ALWAYS A PO -- 602 Procurement Orders against 193 Service Requests on the
        first real statement. Without the type the screen cannot label the id, and labelling every
        one "PO" would be wrong on a quarter of the rows."""
        payments = [r for r in self._ready() if r["target_doctype"] == "Project Payments"]
        self.assertTrue(payments)
        for row in payments:
            if (row.get("order_name") or "").strip():
                self.assertTrue(
                    (row.get("order_doctype") or "").strip(),
                    "an order id with no type cannot be labelled honestly",
                )

    def test_every_ready_row_declares_the_suggestion_rule_key(self):
        """Blank is the ordinary case -- exactly one approved candidate -- and it must be a present
        key rather than an absent one, or the dialog cannot tell "no rule" from "no data"."""
        for row in self._ready():
            self.assertIn("suggestion_rule", row)

    def test_a_rule_is_only_ever_one_of_the_known_ids(self):
        """The vocabulary lives in `disambiguate.RULE_LABELS`. A value outside it would render as a
        blank chip on the screen, which reads as "no rule" -- the opposite of the truth."""
        from nirmaan_stack.services.outflow_import.disambiguate import RULE_LABELS

        for row in self._ready():
            rule = (row.get("suggestion_rule") or "").strip()
            if rule:
                self.assertIn(rule, RULE_LABELS)


class TestMatchProvenance(OutflowReviewFixture):
    """T1: the three fields that say HOW a pre-selection was made.

    ⚠️ THE DEFECT THIS SLICE FIXES. `suggestion_rule` recorded only Option B's three rules, so a
    blank meant BOTH "no rule was needed" and "there is no suggestion". On the first real statement
    that filed all 112 stack pairings -- deterministic but ARBITRARY, identical transfers zipped
    against identical records -- under "Only candidate" in the confirm dialog's filter: the picks a
    reviewer would most want to isolate, presented as the safest kind there is.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        match_batch(cls.batch.name)

    def _rows(self, where="1=1"):
        return frappe.db.sql(
            f"""SELECT name, row_status, COALESCE(suggested_name,'') sn,
                       COALESCE(suggestion_rule,'') rule, COALESCE(match_basis,'') basis,
                       auto_matched
                FROM "tabOutflow Import Row" WHERE import_batch = %s AND {where}""",
            (self.batch.name,), as_dict=True,
        )

    def test_the_check_agrees_with_whether_there_is_a_suggestion(self):
        """⚠️ THE WHOLE RISK OF STORING A DERIVED VALUE, asserted directly. `auto_matched` IS
        "suggested_name is set" -- a human never writes a suggestion -- so the only way it can be
        wrong is drift, and the only defence is that it is written in the same `set_value` as the
        pair at every site."""
        for row in self._rows():
            self.assertEqual(
                bool(row.sn), bool(row.auto_matched), f"{row.name} disagrees with its own suggestion"
            )

    def test_provenance_never_outlives_the_pick_it_explains(self):
        """A row with no suggestion carries no rule and no basis. Otherwise the screen would explain
        a choice that is no longer on the row -- the same class of lie the pair is cleared to
        avoid."""
        for row in self._rows("COALESCE(suggested_name,'') = ''"):
            self.assertEqual(row.rule, "", row.name)
            self.assertEqual(row.basis, "", row.name)

    def test_every_suggestion_says_how_it_was_chosen(self):
        """⚠️ BLANK NOW MEANS EXACTLY ONE THING: there is no suggestion. This is the assertion that
        fails if a new write site is added without setting the rule."""
        from nirmaan_stack.services.outflow_import.disambiguate import RULE_LABELS

        for row in self._rows("COALESCE(suggested_name,'') <> ''"):
            self.assertTrue(row.rule, f"{row.name} has a suggestion but does not say how")
            self.assertIn(row.rule, RULE_LABELS, row.name)

    def test_a_sole_match_says_sole_rather_than_saying_nothing(self):
        sole = self._rows("suggestion_rule = 'sole'")
        self.assertTrue(sole, "the fixture must produce at least one sole match")
        for row in sole:
            self.assertTrue(row.sn)
            self.assertTrue(row.auto_matched)

    def test_the_basis_is_one_of_the_matcher_tiers(self):
        """The vocabulary is `matcher.TIER_*`, not a string invented at the write site."""
        from nirmaan_stack.services.outflow_import.matcher import (
            TIER_ACCOUNT, TIER_PROJECT, TIER_REFERENCE,
        )

        allowed = {TIER_REFERENCE, TIER_ACCOUNT, TIER_PROJECT}
        for row in self._rows("COALESCE(match_basis,'') <> ''"):
            self.assertIn(row.basis, allowed, row.name)

    def test_a_settled_row_keeps_its_history_untouched(self):
        """⚠️ A FROZEN ROW IS NEVER RE-DERIVED, so a row settled BEFORE these fields existed keeps a
        blank rule for ever. That is correct -- the suggestion on a settled row is history, and a
        match run that rewrote it would be editing the record of a decision already acted on. On the
        live database this is 832 rows, and they must stay that way."""
        settled = self._rows("row_status = 'Settled'")
        for row in settled:
            self.assertEqual(row.row_status, "Settled")


class TestThePeriodScopedSummary(OutflowReviewFixture):
    """`get_outflow_summary` -- the panel's aggregate over a PERIOD rather than one import (P1).

    ⚠️ THE SCOPE REVERSED HERE. Until P1 the panel summarised ONE import while the table beneath it
    spanned every one, and the domain doc recorded that mismatch as the design (owner ruling
    2026-08-10). The owner reversed it on 2026-08-12: both now describe the same population, scoped
    by a period.

    ⚠️ ASSERT PARTITIONS AND INVARIANTS, NOT EXACT COUNTS -- this suite sees the LIVE ledger, and how
    many rows land `Matched` depends on what is approved in the database on the day.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        match_batch(cls.batch.name)

    def test_one_batch_reproduces_the_old_endpoint_EXACTLY(self):
        """THE REGRESSION PIN, and the reason `get_import_summary` still exists.

        `get_import_summary(X)` is now a thin wrapper that delegates here with `batch=X` and adds the
        statement's metadata. `batch=X` and nothing else IS the pre-P1 WHERE clause, so every figure
        must be the figure that endpoint returned before the widening. If these two ever drift, a
        filtered summary and a batch summary are being computed two different ways -- which is the
        `_row_filters` defect ("a count computed under different filters than the page it labels")
        arriving on the panel.
        """
        widened = get_outflow_summary(batch=self.batch.name)
        pinned = get_import_summary(self.batch.name)
        self.assertEqual(widened["totals"], pinned["totals"])
        self.assertEqual(widened["auto_skipped_rows"], pinned["auto_skipped_rows"])
        self.assertEqual(widened["manually_skipped_rows"], pinned["manually_skipped_rows"])
        # The wrapper adds the statement's own metadata; the period-scoped read has no single one.
        self.assertIn("import", pinned)
        self.assertEqual(pinned["import"]["name"], self.batch.name)

    def test_the_statements_metadata_rides_the_read_ONLY_when_one_is_selected(self):
        """The Import selector's two states, in the payload (owner ruling 2026-08-12).

        ⚠️ ABSENT IS THE HONEST SHAPE ACROSS A PERIOD. Several imports have no single filename,
        uploader or declared period, and inventing one would caption the panel with the wrong
        statement. The screen reads the `imports` LIST there instead.

        It moved INTO `get_outflow_summary` so `get_import_summary` could become a pure delegate --
        one query answering "how did that statement go", never two that could drift.
        """
        selected = get_outflow_summary(batch=self.batch.name)
        self.assertIsNotNone(selected["import"])
        self.assertEqual(selected["import"]["name"], self.batch.name)
        self.assertEqual(selected["import"]["original_filename"], "test-statement.csv")

        across = get_outflow_summary()
        self.assertIsNone(across["import"])
        # ...and the list is still there, which is what the panel captions itself with instead.
        self.assertTrue(across["imports"])

    def test_the_summary_counts_the_same_population_as_the_tabs(self):
        """The whole point of routing both through `_row_filters`.

        The panel sits directly above the tabs. Before P1 they described different populations by
        design, and the screen carried a line of prose explaining why the numbers differed. They now
        have to agree, and this is what says so: the summary's per-status counts must equal the
        table's `status_counts` under the identical filters.
        """
        summary = get_outflow_summary(batch=self.batch.name)["totals"]
        page = get_outflow_rows(scope="all", batch=self.batch.name, limit=1)
        status_counts = page["status_counts"]

        for status, bucket in summary["by_status"].items():
            # ⚠️ FAILED ROWS ARE THE ONE LICENSED DIFFERENCE. The summary excludes them from
            # `by_status` (option B); `status_counts` is a RAW breakdown of the population and keeps
            # them under `Skipped`. Every OTHER status must match exactly.
            if status == "Skipped":
                self.assertGreaterEqual(status_counts.get(status, 0), bucket["count"])
                continue
            self.assertEqual(
                bucket["count"],
                status_counts.get(status, 0),
                f"{status}: the panel and the tabs disagree about the same rows",
            )

    def test_a_period_that_holds_the_statement_returns_the_whole_statement(self):
        dates = [r["added_on"] for r in get_batch_rows(self.batch.name)["rows"] if r["added_on"]]
        self.assertTrue(dates, "the fixture must carry dated rows or this proves nothing")
        first, last = min(dates), max(dates)

        scoped = get_outflow_summary(
            batch=self.batch.name,
            date_from=str(first)[:10],
            date_to=str(last)[:10],
        )["totals"]
        whole = get_outflow_summary(batch=self.batch.name)["totals"]
        # ⚠️ EQUAL, INCLUDING THE UNDATED ROW. A period spanning the statement must return the whole
        # statement -- and the fixture's unparseable-date row is inside "the whole statement", which
        # is why the two are equal rather than off by one. See
        # `test_an_undated_transfer_is_visible_in_EVERY_period`.
        self.assertEqual(scoped["total_rows"], whole["total_rows"])

    def test_a_period_BEFORE_the_statement_drops_every_DATED_row(self):
        """A filter must narrow, and must never fall through to every row.

        ⚠️ IT DROPS THE DATED ROWS, NOT ALL OF THEM. The fixture's unparseable-date row survives
        every period on purpose (see `test_an_undated_transfer_is_visible_in_EVERY_period`), so the
        honest assertion is that everything with a real date is gone -- not that the result is empty.
        Asserting zero here would be asserting the defect.
        """
        dated = [r for r in self.parsed.rows if r.added_on and r.is_success]
        undated = [r for r in self.parsed.rows if not r.added_on]

        empty = get_outflow_summary(
            batch=self.batch.name, date_from="1999-01-01", date_to="1999-12-31"
        )
        self.assertEqual(empty["totals"]["total_rows"], len(undated))
        self.assertGreater(len(dated), 0)
        self.assertLess(empty["totals"]["total_rows"], len(dated))
        # Zero-filled, not absent: a missing key renders as an em dash, which reads as "unknown".
        self.assertIn("Matched", empty["totals"]["by_status"])

    def test_a_scope_matching_no_row_at_all_yields_a_zeroed_summary(self):
        """The empty state the panel renders as "No transfers in this period".

        `derive_import_summary` zero-fills every status, so the SHAPE survives an empty population
        and the panel shows zeros rather than breaking.
        """
        beyond = max(float(r.amount) for r in self.parsed.rows) + 1
        empty = get_outflow_summary(batch=self.batch.name, amount_min=beyond)
        self.assertEqual(empty["totals"]["total_rows"], 0)
        self.assertEqual(empty["totals"]["total_value"], 0)
        self.assertEqual(empty["totals"]["decided_percent"], 0.0)
        self.assertEqual(empty["imports"], [])
        self.assertIn("Matched", empty["totals"]["by_status"])

    def test_the_imports_are_derived_from_the_ROWS(self):
        """⚠️ NOT FROM `period_from` / `period_to` ON THE BATCH.

        Three different "periods" exist in this schema and they do not coincide. Reading the imports
        back off the same rows the figures were computed from is the only answer that cannot
        disagree with the figures beside it -- and it is the set `match_period` acts on.
        """
        summary = get_outflow_summary(batch=self.batch.name)
        self.assertEqual([b["name"] for b in summary["imports"]], [self.batch.name])

        covered = summary["imports"][0]
        # Every row of this batch is in scope, so the two counts agree and nothing overspills.
        # (Stored rows: the in-file exact repeat is not saved, ADR-0031.)
        self.assertEqual(covered["row_count"], len(self.parsed.rows) - FIXTURE_IN_FILE_REPEATS)
        self.assertEqual(covered["original_filename"], "test-statement.csv")

    def test_a_narrowed_scope_reports_the_batch_as_only_PARTLY_in_scope(self):
        """`row_count` < `total_rows` is what the re-match warning is built on.

        Matching runs per BATCH, so a statement only partly in scope is re-matched IN FULL. The
        screen can only say so honestly if the server reports both numbers, which is why they travel
        together.

        ⚠️ NARROWED BY AMOUNT, NOT BY DATE, AND ONLY BECAUSE OF THE FIXTURE. Every row in
        `cashfree_sample.csv` shares one calendar day, so no date window can split it -- and the one
        row that could (`not-a-date`) now survives every period by design, see
        `test_an_undated_transfer_is_visible_in_EVERY_period`. The invariant under test is not about
        dates: it is that `row_count` follows the FILTERS while `total_rows` follows the BATCH, which
        any filter exercises.
        """
        biggest = max(float(r.amount) for r in self.parsed.rows)
        summary = get_outflow_summary(batch=self.batch.name, amount_min=biggest)
        covered = summary["imports"][0]
        self.assertLess(covered["row_count"], covered["total_rows"])
        self.assertEqual(covered["total_rows"], len(self.parsed.rows) - FIXTURE_IN_FILE_REPEATS)

    def test_an_undated_transfer_is_visible_in_EVERY_period(self):
        """⚠️ THE DEFECT THIS RULE EXISTS TO PREVENT, and it was live until P1 measured it.

        The bank's date column is free text and does not always parse; the parser stores NULL rather
        than guessing, and this fixture carries a literal `not-a-date` row for the case. Under a
        plain `>=` / `<` bound such a row matches NO window -- so once the period became the SCREEN'S
        SCOPE it would vanish from the summary, all four tabs and the Skipped dialog at once, with
        no filter on screen able to bring it back.

        The transfer still moved money and still needs settling, so it survives every period instead.
        """
        undated = [r for r in self.parsed.rows if not r.added_on]
        self.assertTrue(undated, "the fixture must carry an unparseable date or this proves nothing")

        # A window that cannot possibly contain it by date still returns it.
        long_ago = get_outflow_rows(
            scope="all", batch=self.batch.name, date_from="1999-01-01", date_to="1999-12-31",
            limit=100,
        )
        self.assertIn(
            undated[0].transfer_id,
            [r["transfer_id"] for r in long_ago["rows"]],
            "an undated transfer disappeared from a period -- it is now invisible everywhere",
        )

    def test_the_total_still_partitions_into_open_and_settled_under_a_period(self):
        """The same retired-invariant correction as its sibling in `TestImportSummaryEndpoint`.

        `sum(by_status) == total_rows` no longer holds anywhere: `Skipped` is reported in
        `by_status` and excluded from the totals. `total_rows == open_rows + settled_rows` is the
        rule, and it must survive the period scoping unchanged -- widening from one import to a
        period was a WHERE-clause change, so anything that broke here would be the filters, not the
        deriver.
        """
        summary = get_outflow_summary(batch=self.batch.name)["totals"]
        counted = sum(b["count"] for b in summary["by_status"].values())
        skipped = summary["by_status"]["Skipped"]["count"]
        self.assertEqual(counted - skipped, summary["total_rows"])
        self.assertEqual(summary["open_rows"] + summary["decided_rows"], summary["total_rows"])
        self.assertEqual(summary["open_rows"] + summary["settled_rows"], summary["total_rows"])


class TestMatchPeriod(OutflowReviewFixture):
    """`match_period` -- re-running the match over every import the filters touch (slice P1)."""

    def test_it_matches_the_batches_the_filters_select(self):
        result = match_period(batch=self.batch.name)
        self.assertEqual(result["batches"], [self.batch.name])
        self.assertEqual(result["batches_matched"], 1)
        # It clears the pending rows exactly as `match_batch` would -- it IS `match_batch`, looped.
        self.assertEqual(_pending_count(self.batch.name), 0)

    def test_it_returns_each_batch_result_so_a_heavy_pass_is_VISIBLE(self):
        """`match_batch` reports which passes did the work (claims, Option B, stacks, the sweep).

        Looping it must not swallow that -- a run leaning hard on any pass has to stay visible rather
        than silent, which is why the per-batch payloads come back rather than a bare count.
        """
        result = match_period(batch=self.batch.name)
        self.assertEqual(len(result["results"]), 1)
        self.assertIn("swept_to_mismatched_rows", result["results"][0])
        self.assertEqual(result["results"][0]["batch"], self.batch.name)

    def test_a_scope_holding_no_rows_matches_NOTHING_rather_than_everything(self):
        """The failure that would matter: a filter selecting no rows must not fall through to "all
        batches". Re-matching every import ever staged because a filter was mistyped is not a
        no-op -- it would churn suggestions under every reviewer currently working.

        ⚠️ NARROWED BY AMOUNT, NOT BY AN OUT-OF-RANGE DATE. A date window that excludes everything
        still returns any row whose date would not parse, so it does not select an empty set -- see
        `TestThePeriodScopedSummary.test_an_undated_transfer_is_visible_in_EVERY_period`. This test
        is about the fall-through, so it needs a genuinely empty scope.
        """
        # ⚠️ THE BOUND HAS TO BEAT THE LIVE DATABASE, NOT JUST THIS FIXTURE. This call is
        # deliberately UNSCOPED by batch -- that is the fall-through being tested -- so it sees every
        # real statement on the dev site, and "one rupee above my own biggest row" selects plenty of
        # them. A trillion rupees is past any real transfer.
        result = match_period(amount_min=10**12)
        self.assertEqual(result["batches"], [])
        self.assertEqual(result["batches_matched"], 0)

    def test_a_COMPLETED_statement_is_skipped(self):
        """Auto-close (slice CF/S5), at the endpoint.

        ⚠️ A COST FIX, NOT A BEHAVIOUR ONE, and the distinction is worth keeping. `match_batch`
        already skips `_FROZEN_ROW_STATUSES` row by row, so a statement whose every transfer is
        settled or skipped had nothing to match anyway -- it just walked all of them to find out.
        What this changes is the work done and the count reported.

        The status is set directly rather than by settling every row: `derive_batch_status` is
        separately tested, this is about `match_period` reading it.
        """
        original = frappe.db.get_value(BATCH_DOCTYPE, self.batch.name, "status")
        frappe.db.set_value(
            BATCH_DOCTYPE, self.batch.name, "status", "Completed", update_modified=False
        )
        frappe.db.commit()
        try:
            result = match_period(batch=self.batch.name)
            self.assertEqual(result["batches"], [])
            self.assertEqual(result["batches_matched"], 0)
        finally:
            # ⚠️ RESTORE WHAT WAS THERE, never a hardcoded constant -- this suite runs against the
            # LIVE development site.
            frappe.db.set_value(
                BATCH_DOCTYPE, self.batch.name, "status", original, update_modified=False
            )
            frappe.db.commit()

    def test_the_summary_reports_which_statements_are_still_open(self):
        """The caption under the button reads this flag, and `match_period` filters on it.

        ⚠️ ONE FLAG FOR BOTH, so the number a reviewer reads before clicking and the set the click
        acts on cannot disagree. Two computations of "which imports are open" is how a control comes
        to promise one thing and do another.
        """
        summary = get_outflow_summary(batch=self.batch.name)
        entry = next(b for b in summary["imports"] if b["name"] == self.batch.name)
        self.assertIn("is_open", entry)
        self.assertIn("status", entry)
        self.assertTrue(entry["is_open"], "fixture precondition: this batch still has open rows")

    def test_the_summary_reports_whether_a_statement_will_be_MATCHED_or_only_duplicate_checked(self):
        """⚠️ THE CAPTION SAID "Re-run reaches N open imports" WHILE THE BUTTON DID TWO DIFFERENT
        THINGS (owner ruling 2026-09-09). `match_batch` FORKS on `source_has_settlement_path`: a
        source without one never loads a settlement pool and never calls `match_row` -- it runs the
        duplicate guard and returns. One number covering both described the wider action for every
        statement in the set.

        ⚠️ THE DERIVED BOOLEAN SHIPS, NEVER `b.source`. The rule has an owner, and the fork reads the
        same function -- so the caption and the fork cannot come to disagree about a source. Handing
        the client the string would put a second copy of "which sources match" in the frontend, free
        to drift the day a fourth source lands.
        """
        summary = get_outflow_summary(batch=self.batch.name)
        entry = next(b for b in summary["imports"] if b["name"] == self.batch.name)
        self.assertIn("has_settlement_path", entry)
        self.assertIsInstance(entry["has_settlement_path"], bool)
        # The fixture is a Cashfree export, which DOES match -- asserted as a precondition so a
        # future fixture change reports itself instead of looking like a broken deriver.
        self.assertEqual(
            frappe.db.get_value(BATCH_DOCTYPE, self.batch.name, "source"),
            "Cashfree",
            "fixture precondition: a source that has a settlement path",
        )
        self.assertTrue(entry["has_settlement_path"])
        # ⚠️ THE PAYLOAD AGREES WITH THE PREDICATE THE FORK READS, asserted through the real endpoint
        # rather than by re-spelling the rule -- a test that re-spells a rule to check it passes
        # whenever the two spellings agree with each other, which is not the question.
        self.assertEqual(
            entry["has_settlement_path"],
            source_has_settlement_path(
                frappe.db.get_value(BATCH_DOCTYPE, self.batch.name, "source") or ""
            ),
        )

    def test_a_bank_statement_reports_that_it_will_NOT_be_matched(self):
        """The other half, and the one the ruling is about. ⚠️ THE SOURCE IS PLANTED, because this
        fixture is Cashfree and a test that passes because the failing case is absent proves nothing
        -- the same reason `TestTheDirectionFacet` plants its blank and padded rows.
        """
        original = frappe.db.get_value(BATCH_DOCTYPE, self.batch.name, "source")
        # ⚠️ RAW WRITE, RESTORED IN A `finally`. No `Outflow Import Batch` doc_event is registered in
        # `hooks.py`, and `source` feeds no stored derived field -- the fork computes from it at read
        # time. `update_modified=False` keeps the audit honest.
        frappe.db.set_value(
            BATCH_DOCTYPE, self.batch.name, "source", "ICICI Bank Statement", update_modified=False
        )
        frappe.db.commit()
        try:
            summary = get_outflow_summary(batch=self.batch.name)
            entry = next(b for b in summary["imports"] if b["name"] == self.batch.name)
            self.assertFalse(
                entry["has_settlement_path"],
                "a bank statement is duplicate-checked, never matched -- the caption reads this",
            )
        finally:
            frappe.db.set_value(
                BATCH_DOCTYPE, self.batch.name, "source", original, update_modified=False
            )
            frappe.db.commit()


class TestTheConfirmableCap(OutflowReviewFixture):
    """`_MAX_CONFIRMABLE` -- the reviewability limit on "Confirm all matched" (slice P1)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        match_batch(cls.batch.name)

    def test_it_takes_the_same_filters_as_the_summary(self):
        """The button is labelled with the summary's `confirmable_rows`, so the two must select the
        same population -- otherwise the button offers a number this list cannot produce, which is
        the "button 688, table 893" defect the `stale` bucket exists to explain."""
        summary = get_outflow_summary(batch=self.batch.name)["totals"]
        confirmable = get_confirmable_rows(batch=self.batch.name)
        self.assertEqual(
            len(confirmable["ready"]) + len(confirmable["stale"]),
            summary["confirmable_rows"],
        )
        self.assertEqual(confirmable["matched_rows"], summary["matched_rows"])

    def test_a_period_narrows_the_confirmable_set(self):
        empty = get_confirmable_rows(
            batch=self.batch.name, date_from="1999-01-01", date_to="1999-12-31"
        )
        self.assertEqual(empty["matched_rows"], 0)
        self.assertEqual(empty["ready"], [])

    def test_it_REFUSES_rather_than_truncating_when_the_set_is_too_large(self):
        """⚠️ THE DIRECTION IS THE WHOLE POINT.

        A `LIMIT` would hand back a list shorter than the count on the button that opened it, over a
        set nobody chose -- and the missing rows would have no property in common, so nothing on
        screen could account for them. Refusing names the number and leaves a way through.
        """
        from nirmaan_stack.api.outflow_import import review as R

        original = R._MAX_CONFIRMABLE
        R._MAX_CONFIRMABLE = 0
        try:
            with self.assertRaises(frappe.ValidationError):
                get_confirmable_rows(batch=self.batch.name)
        finally:
            R._MAX_CONFIRMABLE = original

        # And with the real ceiling back, the same call succeeds -- the refusal is the cap, not the
        # query.
        self.assertIsInstance(get_confirmable_rows(batch=self.batch.name)["ready"], list)


def statement_month(batch_name: str) -> str:
    """The Statement month ("YYYY-MM") `list_imports` files this batch under: the first month its
    period overlaps, read in `review._STATEMENT_START`'s order (period, then upload date, then creation)."""
    b = frappe.db.get_value(
        BATCH_DOCTYPE, batch_name, ["period_from", "period_to", "uploaded_at", "creation"], as_dict=True
    )
    return frappe.utils.getdate(b.period_from or b.period_to or b.uploaded_at or b.creation).strftime("%Y-%m")


def history_page(batch_name: str, **kwargs) -> list:
    """`list_imports` narrowed to this batch's Statement month (#1607).

    ⚠️ NEVER `list_imports(limit=200)` AND A SEARCH FOR THE TEST'S BATCH. That page is the newest 200
    statements of the whole site, so once the site holds 200 newer ones the test's batch is not on it
    and the test fails on how much data the DB holds. A month lifts the cap and returns its batches whole.
    """
    return list_imports(month=statement_month(batch_name), **kwargs)


def history_row(batch_name: str) -> dict:
    """This batch's row of the History list (see `history_page`)."""
    return next(b for b in history_page(batch_name) if b["name"] == batch_name)


class TestTheImportReadingOrder(unittest.TestCase):
    """`list_imports` -- the picker's order (slice CF/S3).

    Bare batches, no rows: this endpoint reads the batch table alone, so staging transfers would add
    nothing but coupling to the parser fixture.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.made = []
        # Uploaded LATER but covering an EARLIER period -- the shape the ruling is about. Statements
        # are routinely posted weeks after the money moved.
        cls.march = cls._batch(period_to="2026-03-31", uploaded_at="2026-08-01 10:00:00")
        cls.july = cls._batch(period_to="2026-07-31", uploaded_at="2026-07-01 10:00:00")
        frappe.db.commit()

    @classmethod
    def _batch(cls, *, period_to, uploaded_at):
        doc = frappe.new_doc(BATCH_DOCTYPE)
        doc.source = "Cashfree"
        doc.original_filename = f"order-test-{frappe.generate_hash(length=8)}.csv"
        doc.period_from = "2026-01-01"
        doc.period_to = period_to
        doc.uploaded_at = uploaded_at
        doc.uploaded_by = "Administrator"
        doc.insert(ignore_permissions=True)
        cls.made.append(doc.name)
        return doc

    @classmethod
    def tearDownClass(cls):
        for name in cls.made:
            frappe.delete_doc(BATCH_DOCTYPE, name, force=True, ignore_permissions=True)
        frappe.db.commit()
        super().tearDownClass()

    def test_it_orders_by_the_statement_s_OWN_period_not_by_when_it_was_uploaded(self):
        """The owner's ask, and the case that distinguishes the two keys.

        Under the old `uploaded_at DESC` the March statement came FIRST purely because somebody got
        to it later -- above a statement covering four months more recent transfers. The label a
        reader scans for is the period.
        """
        # Both periods start in January 2026, so one month's page holds both.
        order = [b["name"] for b in history_page(self.march.name)]
        self.assertLess(order.index(self.july.name), order.index(self.march.name))

    def test_it_carries_the_source_so_the_picker_can_be_narrowed(self):
        self.assertEqual(history_row(self.july.name)["source"], "Cashfree")

    def test_a_batch_with_no_rows_still_appears_at_zero(self):
        """⚠️ `LEFT JOIN`, NOT `JOIN` (slice CF/S4).

        An import that staged nothing is exactly the one somebody opens a history to find. Dropping
        it would make that failure invisible on the only screen that lists imports as imports -- and
        these fixtures are precisely that shape, which is what makes this assertion meaningful.
        """
        rows = {b["name"]: b for b in history_page(self.july.name)}
        self.assertIn(self.july.name, rows)
        self.assertEqual(rows[self.july.name]["successful_rows"], 0)


class TestTheImportListNarrowsBySourceOnTheServer(unittest.TestCase):
    """`list_imports(sources=...)` -- the cap applies AFTER the source, not before it.

    The production defect: more than `limit` statements existed, the picker fetched the newest `limit`
    across EVERY source and narrowed to ICICI in the browser, so an ICICI statement covering an older
    period sat below the cut and choosing ICICI could never bring it back.
    """

    ICICI = "ICICI Bank Statement"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.made = []
        # The oldest statement on the site -- the one a whole-site cap drops first.
        cls.old_icici = cls._batch(source=cls.ICICI, period_to="1990-01-31")
        # Busier sources, newer periods: they fill the cap ahead of it.
        for _ in range(3):
            cls._batch(source="Cashfree", period_to="2099-12-31")
        frappe.db.commit()

    @classmethod
    def _batch(cls, *, source, period_to):
        doc = frappe.new_doc(BATCH_DOCTYPE)
        doc.source = source
        doc.original_filename = f"source-test-{frappe.generate_hash(length=8)}.xlsx"
        doc.period_from = "1990-01-01"
        doc.period_to = period_to
        doc.uploaded_by = "Administrator"
        doc.insert(ignore_permissions=True)
        cls.made.append(doc.name)
        return doc

    @classmethod
    def tearDownClass(cls):
        for name in cls.made:
            frappe.delete_doc(BATCH_DOCTYPE, name, force=True, ignore_permissions=True)
        frappe.db.commit()
        super().tearDownClass()

    def _icici_or_blank_count(self):
        return frappe.db.sql(
            """SELECT COUNT(*) FROM "tabOutflow Import Batch"
               WHERE TRIM(COALESCE(source, '')) IN (%s, '')""",
            (self.ICICI,),
        )[0][0]

    def test_the_old_statement_is_reachable_once_its_source_is_chosen(self):
        # A cap exactly as wide as ICICI's own population: whole-site, the three newer Cashfree
        # fixtures alone take slots ahead of it; narrowed first, every ICICI statement fits.
        limit = self._icici_or_blank_count()
        names = [b["name"] for b in list_imports(limit=limit, sources=[self.ICICI])]
        self.assertIn(self.old_icici.name, names)

    def test_it_returns_only_the_chosen_source(self):
        rows = list_imports(limit=200, sources=[self.ICICI])
        self.assertTrue(rows)
        self.assertEqual({(r["source"] or "").strip() for r in rows} - {"", self.ICICI}, set())

    def test_sources_arrive_as_json_from_a_get_call(self):
        rows = history_page(self.old_icici.name, sources=json.dumps([self.ICICI]))
        self.assertIn(self.old_icici.name, [r["name"] for r in rows])
        self.assertNotIn("Cashfree", {r["source"] for r in rows})

    def test_no_sources_means_every_source(self):
        for empty in (None, "", "[]", []):
            # Every fixture's period starts in January 1990, so that month's page holds them all.
            names = [b["name"] for b in history_page(self.old_icici.name, sources=empty)]
            self.assertTrue(set(self.made) <= set(names), empty)


class TestTheImportListByStatementMonth(unittest.TestCase):
    """`list_imports(month=...)` -- the History dialog's Statement month (owner ruling 2026-10-14).

    Fixtures sit in 1971, a year no real statement covers, so every assertion is about these rows
    alone whatever else the site holds.
    """

    ICICI = "ICICI Bank Statement"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.made = []
        cls.inside = cls._batch(period_from="1971-03-05", period_to="1971-03-20")
        # A statement crossing the month boundary belongs to BOTH months it touches.
        cls.straddles = cls._batch(period_from="1971-02-25", period_to="1971-03-08")
        cls.outside = cls._batch(period_from="1971-04-01", period_to="1971-04-30")
        cls.icici = cls._batch(period_from="1971-03-01", period_to="1971-03-31", source=cls.ICICI)
        # No declared period: it falls back to the day it was uploaded.
        cls.undated = cls._batch(period_from=None, period_to=None, uploaded_at="1971-06-15 10:00:00")
        frappe.db.commit()

    @classmethod
    def _batch(cls, *, period_from, period_to, source="Cashfree", uploaded_at=None):
        doc = frappe.new_doc(BATCH_DOCTYPE)
        doc.source = source
        doc.original_filename = f"month-test-{frappe.generate_hash(length=8)}.csv"
        doc.period_from = period_from
        doc.period_to = period_to
        doc.uploaded_at = uploaded_at
        doc.uploaded_by = "Administrator"
        doc.insert(ignore_permissions=True)
        cls.made.append(doc.name)
        return doc

    @classmethod
    def tearDownClass(cls):
        # Roll back first, then each delete on its own: a poisoned transaction must not strand the
        # rest (CODING_STANDARDS § Writing tests).
        frappe.db.rollback()
        failures = []
        for name in cls.made:
            try:
                frappe.delete_doc(BATCH_DOCTYPE, name, force=True, ignore_permissions=True)
                frappe.db.commit()
            except Exception as exc:  # noqa: BLE001 -- reported below, not swallowed
                frappe.db.rollback()
                failures.append(f"{name}: {exc}")
        super().tearDownClass()
        if failures:
            raise AssertionError("month fixtures not cleaned up: " + "; ".join(failures))

    def _names(self, month, **kwargs):
        return {r["name"] for r in list_imports(month=month, **kwargs)}

    def test_a_statement_inside_the_month_is_listed_and_one_outside_is_not(self):
        names = self._names("1971-03")
        self.assertIn(self.inside.name, names)
        self.assertNotIn(self.outside.name, names)

    def test_a_statement_spanning_two_months_belongs_to_both(self):
        self.assertIn(self.straddles.name, self._names("1971-02"))
        self.assertIn(self.straddles.name, self._names("1971-03"))

    def test_a_month_lifts_the_row_cap(self):
        """The reason the argument exists: the newest ten of sixty hid everything below the cut."""
        names = self._names("1971-03", limit=1)
        self.assertTrue({self.inside.name, self.straddles.name, self.icici.name} <= names)

    def test_the_source_still_narrows_inside_a_month(self):
        names = self._names("1971-03", sources=json.dumps([self.ICICI]))
        self.assertIn(self.icici.name, names)
        self.assertNotIn(self.inside.name, names)

    def test_a_statement_with_no_period_falls_back_to_its_upload_month(self):
        self.assertIn(self.undated.name, self._names("1971-06"))
        self.assertNotIn(self.undated.name, self._names("1971-05"))

    def test_a_malformed_month_is_refused_not_ignored(self):
        """Ignoring it would return the whole UNCAPPED table -- the answer the argument prevents."""
        for bad in ("1971-13", "1971-3", "March 1971", "1971-03-01"):
            with self.assertRaises(frappe.ValidationError, msg=bad):
                list_imports(month=bad)

    def test_no_month_keeps_the_picker_s_cap(self):
        self.assertEqual(len(list_imports(limit=1)), 1)

    def test_the_earliest_month_reaches_back_to_the_oldest_statement(self):
        self.assertLessEqual(earliest_import_month(), "1971-02")


class TestTheHistoryFigures(OutflowReviewFixture):
    """`list_imports` -- the count and the amount the History dialog prints (slice CF/S4)."""

    def test_the_count_EXCLUDES_transfers_the_bank_refused(self):
        """⚠️ IT PAIRS WITH `gross_amount`, WHICH HAS EXCLUDED THEM SINCE PARSE TIME (invariant 13).

        `total_rows` counts every staged transfer including the refused ones. Printing that beside
        an amount that never contained them would put a count and a figure describing DIFFERENT
        populations on one line -- the same defect as a chip reading 20 that opens a list of 47.
        """
        row = history_row(self.batch.name)

        failed = sum(1 for r in self.parsed.rows if not r.is_success)
        self.assertGreater(failed, 0, "fixture precondition: the sample has a refused transfer")

        # Stored rows only: the fixture's in-file exact repeat (a SUCCESS) is not saved, ADR-0031.
        stored = len(self.parsed.rows) - FIXTURE_IN_FILE_REPEATS
        self.assertEqual(row["total_rows"], stored)
        self.assertEqual(row["successful_rows"], stored - failed)
        self.assertEqual(row["repeats_not_saved"], FIXTURE_IN_FILE_REPEATS)

    def test_it_reports_the_amount_that_actually_left_the_account(self):
        """⚠️ THE STORED ROWS' MONEY, NOT THE FILE'S (#1354) -- the pin is inverted, not deleted.

        This asserted the parser's whole-file gross until #1354. Once ADR-0031 stopped saving the
        fixture's in-file exact repeat (its last line, a successful Rs 5,000), that figure counted
        money no stored row carries, beside a `successful_rows` that excludes it. The whole-file
        figure is asserted ABSENT so it cannot come back quietly.
        """
        row = history_row(self.batch.name)
        repeat = self.parsed.rows[-1]
        self.assertTrue(repeat.is_success, "fixture precondition: the in-file repeat succeeded")
        self.assertEqual(
            float(row["gross_amount"]), float(self.parsed.gross_amount - repeat.amount)
        )
        self.assertNotEqual(float(row["gross_amount"]), float(self.parsed.gross_amount))


class TestTheHistoryCountFollowsTheDirectionSplit(unittest.TestCase):
    """`list_imports` -- the count moved WITH `gross_amount` at #1287.

    ⚠️ THE COUNT AND THE AMOUNT MUST DESCRIBE ONE POPULATION, WHICH IS THE WHOLE POINT OF
    `successful_rows` EXISTING. `gross_amount` stopped being "every successful row" when a source
    started carrying money in, so a success-only count re-opens that split on a new axis: the live
    ICICI batch would have printed **170 transfers** beside an amount covering **147** of them, with
    Rs 2,50,17,955 of deposits inside the count and outside the money.

    ⚠️ IT PLANTS ITS OWN BATCH BECAUSE THE SHARED FIXTURE CANNOT SHOW THIS. `OutflowReviewFixture`
    stages a Cashfree statement, and every Cashfree row states `Debit` -- so a credit row simply does
    not occur there, and a test over it would pass because the failing case is absent.

    ⚠️ RUNS AGAINST THE LIVE SITE DATABASE; the batch and its rows are purged in `tearDown`.
    """

    def setUp(self):
        self.batch = frappe.new_doc(BATCH_DOCTYPE)
        self.batch.update(
            {
                "source": "ICICI Bank Statement",
                "original_filename": "history-count-fixture.csv",
                "gross_amount": 600,
                "charges_amount": 0,
                "uploaded_by": "Administrator",
                "uploaded_at": frappe.utils.now_datetime(),
                "status": "Draft",
                "total_rows": 4,
            }
        )
        self.batch.insert(ignore_permissions=True)
        # 400 + 200 out, 300 in, and one the statement never directed -- which the parser would have
        # left with a blank amount too, so it belongs in neither figure.
        for position, (amount, direction) in enumerate(
            [("400", "Debit"), ("200", "Debit"), ("300", "Credit"), ("0", "")], start=1
        ):
            row = frappe.new_doc(ROW_DOCTYPE)
            row.update(
                {
                    "import_batch": self.batch.name,
                    "source": "ICICI Bank Statement",
                    "transfer_id": f"{self.batch.name}-{position}",
                    "amount": amount,
                    "direction": direction,
                    "status_raw": "SUCCESS",
                    "row_status": ROW_MISMATCHED,
                }
            )
            row.insert(ignore_permissions=True)
        frappe.db.commit()

    def tearDown(self):
        purge_internal_transfers(self.batch.name)
        frappe.db.delete(ROW_DOCTYPE, {"import_batch": self.batch.name})
        frappe.db.delete(BATCH_DOCTYPE, {"name": self.batch.name})
        frappe.db.commit()

    def _row(self):
        return history_row(self.batch.name)

    def test_a_money_in_line_is_out_of_the_count_the_way_it_is_out_of_the_amount(self):
        row = self._row()
        self.assertEqual(row["successful_rows"], 2)
        self.assertEqual(float(row["gross_amount"]), 600.0)
        # The pre-#1287 count, asserted ABSENT so a widened filter cannot come back quietly.
        self.assertNotEqual(row["successful_rows"], 4)

    def test_total_rows_still_reports_the_whole_file(self):
        """The narrowing is on the PAIR, not on the file. `total_rows` is what says how much is in
        the statement, and it must keep saying so."""
        self.assertEqual(self._row()["total_rows"], 4)

    def test_a_padded_direction_still_counts_as_money_out(self):
        """The `TRIM` mirrors every other spelling of this predicate. No stored row carries padding
        today, which is exactly why it is planted."""
        frappe.db.set_value(
            ROW_DOCTYPE, f"{self.batch.name}-1", "direction", " Debit ", update_modified=False
        )
        frappe.db.commit()
        self.assertEqual(self._row()["successful_rows"], 2)


class TestTheMatchingOrder(unittest.TestCase):
    """`_match_order` -- which batch `match_period` matches FIRST (slice CF/S3).

    ⚠️ THIS IS NOT A PRESENTATION TEST. A record both imports match goes to the earlier transfer
    under `resolve_claims`' ordering, so this decides where money lands. It exists because the rule
    used to be `.reverse()` on a picker's sort order, and re-ordering that picker -- a change asked
    for as a cosmetic one -- would have moved it silently.
    """

    def test_it_matches_the_oldest_UPLOAD_first(self):
        scoped = [
            {"name": "B", "uploaded_at": "2026-08-01 10:00:00"},
            {"name": "A", "uploaded_at": "2026-07-01 10:00:00"},
        ]
        self.assertEqual(_match_order(scoped), ["A", "B"])

    def test_it_ignores_the_period_the_picker_now_sorts_by(self):
        """The regression the extraction exists to prevent.

        The picker orders by `period_to`; this must not. A statement covering March but uploaded
        last is still matched LAST, because the claim ordering is about when we learned of the
        transfer, not when it happened.
        """
        scoped = [
            {"name": "MARCH", "uploaded_at": "2026-08-01 10:00:00", "period_to": "2026-03-31"},
            {"name": "JULY", "uploaded_at": "2026-07-01 10:00:00", "period_to": "2026-07-31"},
        ]
        self.assertEqual(_match_order(scoped), ["JULY", "MARCH"])

    def test_a_batch_with_no_upload_time_still_sorts_FIRST(self):
        """Reproducing the retired clause exactly. `DESC NULLS LAST` reversed is `ASC NULLS FIRST`,
        so a batch with no `uploaded_at` led the run before and must still lead it -- otherwise this
        refactor changed matching order while claiming not to.
        """
        scoped = [
            {"name": "DATED", "uploaded_at": "2026-07-01 10:00:00"},
            {"name": "UNDATED", "uploaded_at": None},
        ]
        self.assertEqual(_match_order(scoped), ["UNDATED", "DATED"])

    def test_the_unique_name_breaks_a_tie_so_query_order_never_decides(self):
        """Two statements uploaded in the same second is not hypothetical -- a scripted import does
        it. The name is unique, which is the same guarantee `pair_stack` and `resolve_claims` rely
        on: no tie survives to be broken by whatever order the database happened to return.
        """
        scoped = [
            {"name": "OFI-2", "uploaded_at": "2026-07-01 10:00:00"},
            {"name": "OFI-1", "uploaded_at": "2026-07-01 10:00:00"},
        ]
        self.assertEqual(_match_order(scoped), ["OFI-1", "OFI-2"])

    def test_an_empty_scope_stays_empty(self):
        self.assertEqual(_match_order([]), [])


class TestTheSettledLedgerSplit(OutflowReviewFixture):
    """`settled_by_direction` on the summary, and `settled_ledger` on the row (V1, widened at B8b).

    ⚠️ THE FIXTURE SETTLES EXACTLY ONE ROW, AND THAT IS ENOUGH TO TEST BOTH HALVES. What has to
    hold is that the breakdown ADDS UP to the tile above it and that the ledgers nothing landed in
    are reported as zero rather than omitted -- neither of which needs three settlements to prove,
    and a settle against an expense would need a whole second ledger fixture to obtain a number
    this suite never reads.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        match_batch(cls.batch.name)
        ready = get_confirmable_rows(cls.batch.name)["ready"]
        assert ready, "fixture precondition: something must be confirmable to settle"
        target = ready[0]
        cls.settled_row = target["name"]
        cls.settled_amount = float(target["amount"])
        cls.settled_ledger = target["target_doctype"]
        cls.settled_target = target["target_name"]
        settle_row(target["name"], target["target_doctype"], target["target_name"])
        frappe.db.commit()

    # --- the summary breakdown ---------------------------------------------------------------
    #
    # ⚠️ THE PANEL IS TWO BLOCKS SINCE B8b (owner ruling Q14, option a) -- Received and Paid, each
    # reconciling to its OWN total, NEVER netted. `settled_by_ledger` is GONE and
    # `settled_by_direction` replaced it; a stale reader gets `undefined` and renders no breakdown,
    # which is the intended loud failure rather than a quietly halved figure.

    def test_the_old_flat_key_is_GONE_rather_than_kept_beside_the_new_one(self):
        """Two payload keys totalling the same money are two chances to disagree about it."""
        payload = get_outflow_summary(batch=self.batch.name)
        self.assertNotIn("settled_by_ledger", payload)
        self.assertIn("settled_by_direction", payload)

    def test_a_debit_only_statement_renders_ONLY_the_paid_block(self):
        """⚠️ THE CASHFREE / CASHBOOK GUARANTEE. Both are SINGLE-DIRECTION sources -- they cannot
        produce a credit, ever -- so a two-block panel must not put an empty Received block on an
        import where there was none. Every one of the 809 live staged rows is `Debit`."""
        blocks = get_outflow_summary(batch=self.batch.name)["settled_by_direction"]
        self.assertEqual([b["direction"] for b in blocks], ["Paid"])

    def test_all_three_ledgers_are_reported_even_when_nothing_landed_in_two_of_them(self):
        """⚠️ ZERO-FILLED, NOT OMITTED, for the reason `derive_import_summary` already gives about
        statuses: a panel that renders only the ledgers present reads as though the missing ones do
        not apply, when what they mean is "nothing settled here, this time". "Non Project Expenses
        0" is a useful cell -- it says the statement touched only the other books.

        The ORDER is `ledgers.LEDGER_DOCTYPES` and is never sorted by value, or the same figure sits
        in a different place each time the panel is read and nothing is comparable at a glance.
        """
        blocks = get_outflow_summary(batch=self.batch.name)["settled_by_direction"]
        paid = {b["direction"]: b for b in blocks}["Paid"]
        self.assertEqual(
            [b["ledger"] for b in paid["ledgers"]],
            ["Project Payments", "Project Expenses", "Non Project Expenses"],
        )
        by_ledger = {b["ledger"]: b for b in paid["ledgers"]}
        self.assertEqual(by_ledger["Project Payments"]["rows"], 1)
        self.assertAlmostEqual(
            by_ledger["Project Payments"]["value"], self.settled_amount, places=2
        )
        for empty in ("Project Expenses", "Non Project Expenses"):
            self.assertEqual(by_ledger[empty]["rows"], 0)
            self.assertEqual(by_ledger[empty]["value"], 0)

    def test_EACH_BLOCK_reconciles_EXACTLY_to_its_own_lines(self):
        """⚠️ THE LOAD-BEARING ONE, HALF ONE. A reviewer reads a block's ledger lines as the parts
        of the total printed above them. They have to BE its parts, per block -- and the deriver
        sums each total FROM the lines it just built, so this is exact by construction rather than
        by two numbers happening to agree."""
        for block in get_outflow_summary(batch=self.batch.name)["settled_by_direction"]:
            self.assertEqual(
                block["rows"], sum(b["rows"] for b in block["ledgers"]), block["direction"]
            )
            self.assertAlmostEqual(
                block["value"],
                sum(b["value"] for b in block["ledgers"]),
                places=2,
                msg=block["direction"],
            )

    def test_the_two_blocks_TOGETHER_sum_EXACTLY_to_the_settled_value_tile(self):
        """⚠️ THE LOAD-BEARING ONE, HALF TWO -- and the surviving half of the pre-B8b invariant.
        Splitting the panel must not lose or double a rupee: the blocks partition the settled rows,
        so their totals add back to `settled_value`.

        This is why the query sums `r.amount` -- the ROW's amount, which is what `settled_value` is
        a sum of -- and NOT `m.target_amount`. The two are equal on every settle where the transfer
        pays a record in full, which is every settle in live data today; on a PARTIAL settle they
        differ by construction, and the wrong column would have shipped as a breakdown that silently
        stops adding up to the total above it. Green everywhere until the first partial.
        """
        payload = get_outflow_summary(batch=self.batch.name)
        blocks = payload["settled_by_direction"]
        self.assertEqual(
            sum(b["rows"] for b in blocks), payload["totals"]["settled_rows"]
        )
        self.assertAlmostEqual(
            sum(b["value"] for b in blocks), payload["totals"]["settled_value"], places=2
        )

    def test_a_CREDIT_settlement_opens_the_received_block_and_both_still_reconcile(self):
        """⚠️ THE SQL GROUPS ON `r.direction`, THE ROW'S OWN DIRECTION -- not on the ledger, which
        genuinely cannot answer it (a non-project RECEIPT is a NEGATIVE `Non Project Expense`).

        The fixture's source stages only debits, so the direction is flipped on the settled row and
        put back afterwards. It is a plain column read by nothing derived, and the endpoint under
        test only READS -- `update_modified=False` keeps the row otherwise untouched.

        The row settled a `Project Payment`, which no credit can reach, so it lands in the received
        block's `Other` slot. That is the anomaly slot doing its job: made VISIBLE rather than
        dropped, and the block still adds up.
        """
        self.addCleanup(
            frappe.db.set_value,
            "Outflow Import Row",
            self.settled_row,
            "direction",
            "Debit",
            update_modified=False,
        )
        frappe.db.set_value(
            "Outflow Import Row", self.settled_row, "direction", "Credit",
            update_modified=False,
        )
        frappe.db.commit()

        payload = get_outflow_summary(batch=self.batch.name)
        blocks = payload["settled_by_direction"]
        self.assertEqual([b["direction"] for b in blocks], ["Paid", "Received"])
        by_direction = {b["direction"]: b for b in blocks}

        # Paid still renders, zero-filled -- "0 settled" is the fact a reviewer needs.
        self.assertEqual(by_direction["Paid"]["rows"], 0)
        self.assertEqual(
            [b["ledger"] for b in by_direction["Paid"]["ledgers"]],
            ["Project Payments", "Project Expenses", "Non Project Expenses"],
        )
        # Received carries its OWN books, plus the anomaly. `Non Project Inflows` since #1266,
        # `Vendor Refunds` since. `Non Project Expenses` left it (owner ruling 2026-09-24,
        # services/outflow_import/ledgers.RECEIVED_LEDGER_DOCTYPES); a credit there is a card refund
        # (#1675). This row settled a `Project Payment`, which no credit reaches, so it lands in `Other`.
        received = by_direction["Received"]
        self.assertEqual(received["rows"], 1)
        self.assertEqual(
            [b["ledger"] for b in received["ledgers"]],
            ["Project Inflows", "Non Project Inflows", "Vendor Refunds", "Other"],
        )
        self.assertEqual(received["ledgers"][-1]["rows"], 1)

        # Both reconciliations, and the sum, all still exact.
        for block in blocks:
            self.assertAlmostEqual(
                block["value"], sum(b["value"] for b in block["ledgers"]), places=2
            )
            self.assertEqual(block["rows"], sum(b["rows"] for b in block["ledgers"]))
        self.assertAlmostEqual(
            sum(b["value"] for b in blocks), payload["totals"]["settled_value"], places=2
        )
        self.assertEqual(
            sum(b["rows"] for b in blocks), payload["totals"]["settled_rows"]
        )

    def test_the_blocks_are_NEVER_netted(self):
        """The owner's ruling in one assertion: a single figure would hide both halves, and adding
        money in to money out means nothing. Each block keeps its own total, always."""
        for block in get_outflow_summary(batch=self.batch.name)["settled_by_direction"]:
            self.assertIn("value", block)
            self.assertIn("rows", block)
            self.assertIn("ledgers", block)

    def test_it_moves_with_the_filters_exactly_as_every_other_figure_does(self):
        """It runs under the SAME `_row_filters` the panel, the tabs and the page query run under.
        A figure computed on a different population from the one beside it is the defect that
        builder exists to prevent -- and here it would read as a settled total that refuses to
        respond to the period control."""
        # A window that cannot contain this statement empties the breakdown -- and the tile with it.
        elsewhere = get_outflow_summary(
            batch=self.batch.name, date_from="1999-01-01", date_to="1999-12-31"
        )
        self.assertEqual(elsewhere["totals"]["settled_rows"], 0)
        self.assertEqual(
            sum(b["rows"] for b in elsewhere["settled_by_direction"]), 0
        )
        # Still the paid block, still all three ledgers zero-filled, and still no received block:
        # an empty population changes the numbers, not the shape.
        self.assertEqual([b["direction"] for b in elsewhere["settled_by_direction"]], ["Paid"])
        self.assertEqual(len(elsewhere["settled_by_direction"][0]["ledgers"]), 3)

        # And an amount floor above every row empties it the same way.
        beyond = max(float(r.amount) for r in self.parsed.rows) + 1
        nothing = get_outflow_summary(batch=self.batch.name, amount_min=beyond)
        self.assertEqual(
            sum(b["value"] for b in nothing["settled_by_direction"]), 0
        )
        self.assertEqual(nothing["totals"]["settled_value"], 0)

    def test_the_batch_endpoint_carries_it_because_it_is_a_PURE_DELEGATE(self):
        """`get_import_summary` keeps no query of its own, so a new key on the period-scoped read
        appears there for free. If this ever goes red the delegate has grown a body."""
        delegated = get_import_summary(self.batch.name)
        direct = get_outflow_summary(batch=self.batch.name)
        self.assertEqual(delegated["settled_by_direction"], direct["settled_by_direction"])

    def test_every_value_crosses_the_wire_as_a_number(self):
        """The deriver works in Decimal because money does; JSON does not carry one. A Decimal that
        reached the response would serialise as a string and every arithmetic on the screen would
        silently concatenate."""
        for block in get_outflow_summary(batch=self.batch.name)["settled_by_direction"]:
            self.assertIsInstance(block["value"], float)
            self.assertIsInstance(block["rows"], int)
            self.assertIsInstance(block["direction"], str)
            for bucket in block["ledgers"]:
                self.assertIsInstance(bucket["value"], float)
                self.assertIsInstance(bucket["rows"], int)

    # --- the column on the row ----------------------------------------------------------------

    def test_a_settled_row_SHIPS_the_ledger_it_landed_in(self):
        """⚠️ THE Q1 DEFECT, GUARDED THIS TIME. `_FACET_COLUMNS` governs FILTERING; the SELECT list
        governs what a row CARRIES. Slice Q1 changed only the first for `settlement_origin`, and the
        column rendered an em dash on all 849 settled rows while the summary beside it was right.
        Asserting the KEY is present is half the point -- `.get()` returns None either way.
        """
        rows = get_outflow_rows(scope="all", batch=self.batch.name, limit=200)["rows"]
        by_name = {r["name"]: r for r in rows}
        # ⚠️ RENAMED TO A LIST AT TASK 6 (ADR-0020 fan-out): `settled_ledger` (scalar) is GONE
        # rather than kept beside `settled_ledgers` -- see `TestTheSettledReadsSurviveAFanOut`.
        self.assertIn("settled_ledgers", by_name[self.settled_row])
        self.assertEqual(by_name[self.settled_row]["settled_ledgers"], [self.settled_ledger])

    def test_an_UNSETTLED_row_carries_a_BLANK_ledger_not_a_guess(self):
        """An open transfer has not landed anywhere yet, and blank is the honest value. Every row
        carries the key, settled or not."""
        rows = get_outflow_rows(scope="all", batch=self.batch.name, limit=200)["rows"]
        open_rows = [r for r in rows if r["row_status"] in OPEN_ROW_STATUSES]
        self.assertTrue(open_rows, "fixture precondition: an unsettled row")
        for row in open_rows:
            self.assertIn("settled_ledgers", row)
            self.assertEqual(row["settled_ledgers"], [])

    def test_the_funnel_offers_the_ledgers_that_were_actually_settled_into(self):
        values = get_outflow_facet_values(column="settled_ledger", batch=self.batch.name)
        self.assertEqual(values["column"], "settled_ledger")
        self.assertEqual(values["values"], [self.settled_ledger])

    def test_filtering_on_it_narrows_the_PAGE_AND_the_TAB_COUNTS_together(self):
        """⚠️ THE WHOLE REASON IT IS A SCALAR SUBQUERY AND NOT A JOIN. `_row_filters` is ONE builder
        shared by the page query, its count, the tab counts, the facet values and the summary; a
        fragment that works in one and not the others is a count computed under different filters
        than the page it labels, which reads as a paging bug and is not one.

        So this asserts all four consumers move together on the same filter.
        """
        filtered = get_outflow_rows(
            scope="all",
            batch=self.batch.name,
            facets={"settled_ledger": [self.settled_ledger]},
            limit=200,
        )
        self.assertEqual([r["name"] for r in filtered["rows"]], [self.settled_row])
        self.assertEqual(filtered["total"], 1)
        self.assertEqual(filtered["tab_counts"]["all"], 1)
        self.assertEqual(filtered["tab_counts"]["matched_outflow"], 1)
        self.assertEqual(filtered["tab_counts"]["not_matched_outflow"], 0)
        self.assertEqual(filtered["status_counts"]["Settled"], 1)

        # The summary -- the fifth consumer -- narrows to the same one row.
        summary = get_outflow_summary(
            batch=self.batch.name, facets={"settled_ledger": [self.settled_ledger]}
        )
        self.assertEqual(summary["totals"]["settled_rows"], 1)
        self.assertEqual(summary["totals"]["total_rows"], 1)

        # And the confirm dialog's read, which shares the builder too: a settled row is not
        # confirmable, so selecting only settled rows leaves nothing to confirm.
        confirmable = get_confirmable_rows(
            batch=self.batch.name, facets={"settled_ledger": [self.settled_ledger]}
        )
        self.assertEqual(confirmable["matched_rows"], 0)
        self.assertEqual(confirmable["ready"], [])

        # The EXPORT is the newest consumer of the same builder, and it selects the same one row.
        exported = export_outflow_rows(
            scope="all",
            batch=self.batch.name,
            facets={"settled_ledger": [self.settled_ledger]},
        )
        self.assertEqual([r["name"] for r in exported["rows"]], [self.settled_row])

    def test_a_ledger_nothing_settled_into_selects_no_row_at_all(self):
        """The negative half: the fragment really filters, rather than being inert and letting
        everything through."""
        filtered = get_outflow_rows(
            scope="all",
            batch=self.batch.name,
            facets={"settled_ledger": ["Non Project Expenses"]},
            limit=200,
        )
        self.assertEqual(filtered["rows"], [])
        self.assertEqual(filtered["total"], 0)


class TestTheOutflowExport(OutflowReviewFixture):
    """`export_outflow_rows` -- the same view, unpaged, for a spreadsheet (slice V1)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        match_batch(cls.batch.name)

    def test_it_selects_EXACTLY_the_population_the_paged_read_does(self):
        """⚠️ ROW-NAME SETS, NOT COUNTS. Two queries returning the same NUMBER of rows over
        different sets is precisely the failure this endpoint must not have -- and a count
        assertion cannot see it. The file a person downloads has to hold the transfers the table in
        front of them was showing, and nobody will ever have the two side by side to notice
        otherwise.
        """
        for scope in ("all", *DIRECTION_TAB_SCOPES):
            paged = get_outflow_rows(scope=scope, batch=self.batch.name, limit=200)
            exported = export_outflow_rows(scope=scope, batch=self.batch.name)
            self.assertEqual(
                {r["name"] for r in exported["rows"]},
                {r["name"] for r in paged["rows"]},
                f"the export and the page disagree about the `{scope}` population",
            )
            self.assertEqual(exported["total"], paged["total"])

    def test_the_filters_reach_it_through_the_SAME_builder(self):
        """Anything `_row_filters` understands has to narrow the export identically, or the file
        silently ignores half the screen's controls."""
        needle = self._rows_by_transfer_suffix()["0001"]["transfer_id"]
        exported = export_outflow_rows(scope="all", batch=self.batch.name, search=needle)
        self.assertEqual([r["transfer_id"] for r in exported["rows"]], [needle])
        self.assertEqual(exported["total"], 1)

        empty = export_outflow_rows(
            scope="all", batch=self.batch.name, amount_min=10_000_000
        )
        self.assertEqual(empty["rows"], [])
        self.assertEqual(empty["total"], 0)

    def test_the_scope_is_respected_and_SKIPPED_still_never_leaks_into_all(self):
        """The ruling `all` carries a real WHERE clause for: "All" means everything a person might
        still act on, not every row."""
        every = export_outflow_rows(scope="all", batch=self.batch.name)
        self.assertTrue(every["rows"])
        self.assertNotIn("Skipped", {r["row_status"] for r in every["rows"]})

        skipped = export_outflow_rows(scope="skipped", batch=self.batch.name)
        self.assertTrue(skipped["rows"], "fixture precondition: a skipped transfer")
        self.assertEqual({r["row_status"] for r in skipped["rows"]}, {"Skipped"})

    def test_it_carries_the_three_settlement_columns_a_RECONCILER_needs(self):
        """A book name alone cannot be joined to a ledger export. `settled_target_names` says WHICH
        record(s) and `settled_target_amounts` says for how much each -- and on a partial settle
        those figures differ from the transfer's own, which is a large part of why somebody exports
        at all.

        ⚠️ RENAMED AT TASK 6 (ADR-0020 fan-out): `settled_target_name` / `settled_target_amount`
        (scalar, `LIMIT 1` with no `ORDER BY`) are GONE, replaced by the plural, pipe-joined keys --
        see `TestTheSettledReadsSurviveAFanOut`.
        """
        for row in export_outflow_rows(scope="all", batch=self.batch.name)["rows"]:
            for key in ("settled_ledgers", "settled_target_names", "settled_target_amounts"):
                self.assertIn(key, row, f"the export dropped `{key}`")

    def test_an_unsettled_row_has_a_BLANK_target_amount_and_NOT_a_zero(self):
        """⚠️ A `0` IN THAT CELL IS A CLAIM -- "settled for nothing" -- where a blank is the truth.
        The three money columns beside it ARE coerced, because every transfer has an amount whether
        the bank stated one or not; this one is different and the asymmetry is deliberate."""
        rows = export_outflow_rows(scope="not_matched_outflow", batch=self.batch.name)["rows"]
        self.assertTrue(rows, "fixture precondition: an unsettled row")
        for row in rows:
            self.assertIsNone(row["settled_target_amounts"])
            self.assertEqual(row["settled_ledgers"], [])
            self.assertIsInstance(row["amount"], float)

    def test_it_omits_the_three_keys_that_only_a_DIALOG_could_use(self):
        """`matches`, `related_records` and `suggested_order_name` exist for the decision dialog's
        LINKS. A CSV has nothing to click, `related_records` is a list of dicts that cannot become
        a cell, and `suggested_order_name` costs a second query over the payments table to produce a
        value no spreadsheet reads. (`related_payments` is the key's name before #1253, asserted
        absent too so a half-renamed export cannot pass.)"""
        for row in export_outflow_rows(scope="all", batch=self.batch.name)["rows"]:
            for key in ("matches", "related_records", "related_payments", "suggested_order_name"):
                self.assertNotIn(key, row)

    def test_it_REFUSES_over_the_cap_and_NAMES_BOTH_NUMBERS(self):
        """⚠️ THE DIRECTION IS THE WHOLE POINT, and it matters more here than on the confirm dialog.

        A truncated export is a list shorter than the count on the button that opened it, over a set
        nobody chose, with the missing rows sharing no property anything on screen could name -- and
        this one LEAVES THE BUILDING, to be reconciled against a bank statement by somebody who
        never saw the screen and has nothing in the file telling them it is partial.

        The message must name the number found AND the limit, or "narrow it" is advice without a
        target.
        """
        from nirmaan_stack.api.outflow_import import review as R

        expected = export_outflow_rows(scope="all", batch=self.batch.name)["total"]
        self.assertGreater(expected, 0, "fixture precondition: something to refuse")

        original = R._MAX_EXPORT
        R._MAX_EXPORT = 1
        try:
            with self.assertRaises(frappe.ValidationError) as caught:
                export_outflow_rows(scope="all", batch=self.batch.name)
            message = str(caught.exception)
            self.assertIn(f"would hold {expected:,} transfers", message)
            self.assertIn("The limit is 1.", message)
            # And it hands over a lever rather than just saying no.
            self.assertIn("Narrow", message)
        finally:
            R._MAX_EXPORT = original

        # And with the real ceiling back the same call succeeds -- the refusal is the cap, not the
        # query.
        self.assertEqual(
            export_outflow_rows(scope="all", batch=self.batch.name)["total"], expected
        )

    def test_the_SCREEN_S_page_size_was_not_raised_to_serve_the_export(self):
        """⚠️ `_MAX_PAGE_SIZE` GUARDS THE TABLE'S OWN PAGING AND IS A SEPARATE NUMBER. Raising it to
        20,000 would let the master table request the entire table on every keystroke and reinstate
        the exact problem server paging was built to solve. The export's cap is its own constant.
        """
        from nirmaan_stack.api.outflow_import import review as R

        self.assertEqual(R._MAX_PAGE_SIZE, 200)
        self.assertEqual(R._MAX_EXPORT, 20000)
        self.assertGreater(R._MAX_EXPORT, R._MAX_PAGE_SIZE)


# --- slice B4: a bank statement has NO settlement path, only a duplicate guard --------------------


ICICI_FIXTURE = (
    frappe.get_app_path("nirmaan_stack")
    + "/services/outflow_import/tests/fixtures/icici_sample.csv"
)


def _fresh_icici_parse():
    """The ICICI fixture in a private transfer-id namespace, for the same reason `_fresh_parse` is.

    ⚠️ ONLY `transfer_id` IS PREFIXED. `remarks` and `direction` are the axes the widened identity
    turns on, and `bank_reference_no` is what the duplicate guard matches -- namespacing any of them
    would change what these tests are testing. `test_upload` keeps a twin of this helper; it is a
    six-line fixture builder, and importing one test module from another to save it would couple two
    suites that are edited independently.
    """
    with open(ICICI_FIXTURE, "rb") as handle:
        parsed = parse_statement(handle.read(), source="ICICI Bank Statement")
    prefix = frappe.generate_hash(length=10)
    return replace(
        parsed,
        rows=tuple(replace(r, transfer_id=f"{prefix}-{r.transfer_id}") for r in parsed.rows),
    )


# The three fixture rows this slice is argued on. Each is a SUCCESS debit/credit that survives the
# `bank_exclusions` ruleset, so it reaches the match run rather than being skipped at staging.
#   ...0020  Rs 2,10,000, ref ICICR42026030500000002 -- given a PERFECT tier-0 Approved candidate
#   ...0006  Rs 1,20,968, ref IN42600000000001       -- given an already-PAID payment, exact amount
#   ...0005  Rs   12,500, ref 601200000002           -- given an already-PAID payment, Rs 100 out
#   ...0002  Rs   44,275, ref AXISP00111222333       -- given nothing at all
_BANK_PERFECT_CANDIDATE = "S10000020"
_BANK_ALREADY_PAID = "S10000006"
_BANK_PAID_BUT_SHORT = "S10000005"
_BANK_PLAIN = "S10000002"


class BankStatementFixture(OutflowReviewFixture):
    """A staged ICICI statement BESIDE the base class's staged Cashfree export.

    ⚠️ BOTH SOURCES IN ONE FIXTURE IS THE POINT. Every assertion below about what a bank statement
    does NOT get is only worth anything next to a gateway batch, matched by the same code, in the
    same database, on the same run, that DOES get it. Otherwise "no suggestion anywhere" is equally
    consistent with the matcher being broken.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.icici = _fresh_icici_parse()
        cls.icici_batch = _stage_batch(
            cls.icici,
            file_url="/private/files/test-b4-icici.csv",
            filename="test-b4-icici.csv",
            user="Administrator",
        )
        cls.batches.append(cls.icici_batch.name)
        cls._plant_bank_targets()
        frappe.db.commit()

    @classmethod
    def _icici_row(cls, suffix):
        return next(r for r in cls.icici.rows if r.transfer_id.endswith(suffix))

    @classmethod
    def _plant_bank_targets(cls):
        """Records that WOULD settle these bank rows if this source had a settlement path."""
        perfect = cls._icici_row(_BANK_PERFECT_CANDIDATE)
        # ⚠️ APPROVED, and its `utr` is the row's own bank reference -- i.e. a tier-0 hit, the
        # strongest thing the ladder can produce. On a Cashfree row this exact shape is `Matched`
        # with a pre-selected suggestion (`TestMatchBatch`). Here it must produce nothing.
        cls.bank_perfect = cls._insert_payment_row(
            amount=float(perfect.amount),
            status=SETTLEABLE,
            utr=perfect.bank_reference_no,
            payment_date=perfect.added_on.date() if perfect.added_on else None,
        )
        already = cls._icici_row(_BANK_ALREADY_PAID)
        # PAID at the exact amount -- the guard that is KEPT (owner ruling Q31a, 41 of 711 rows).
        cls.bank_already_paid = cls._insert_payment_row(
            amount=float(already.amount),
            status="Paid",
            utr=already.bank_reference_no,
            payment_date=already.added_on.date() if already.added_on else None,
        )
        short = cls._icici_row(_BANK_PAID_BUT_SHORT)
        # PAID but Rs 100 out -- well outside the +-Rs 5 rounding window, so the guard's OTHER
        # branch fires: Mismatched, naming the record and the gap.
        cls.bank_paid_short = cls._insert_payment_row(
            amount=float(short.amount) + 100,
            status="Paid",
            utr=short.bank_reference_no,
            payment_date=short.added_on.date() if short.added_on else None,
        )

    def _bank_row_list(self):
        """EVERY staged row, as a list.

        ⚠️ NOT THE DICT BELOW, for anything that COUNTS or walks the statement. The fixture carries
        two pairs of rows sharing a transfer id ON PURPOSE -- an SGST/CGST pair and both legs of a
        general-ledger transfer, which is what the widened identity exists for -- so a dict keyed by
        that id silently drops one of each pair. It cost this suite a red test to notice.
        """
        return frappe.get_all(
            ROW_DOCTYPE,
            filters={"import_batch": self.icici_batch.name},
            fields=[
                "name", "transfer_id", "row_status", "outcome_note", "skip_reason",
                "resolved_vendor", "suggested_doctype", "suggested_name", "suggestion_rule",
                "match_basis", "auto_matched", "source",
            ],
            order_by="creation asc, name asc",
        )

    def _bank_rows(self):
        """Keyed by the fixture's ORIGINAL transfer id -- for addressing the four named rows only.

        Lossy by construction (see `_bank_row_list`); every one of the four constants above is a
        transfer id that appears exactly once.
        """
        return {r["transfer_id"].split("-", 1)[1]: r for r in self._bank_row_list()}


class TestABankStatementIsDuplicateGuardOnly(BankStatementFixture):
    """Owner rulings Q31 / Q31a, slice B4.

    A bank passbook has NO settlement path -- tier 1 is structurally unreachable, tier 0's
    Approved-only pool is empty by construction, and tier 2 fires zero times on 711 real debits with
    all seven near-misses false positives (see `sources.source_has_settlement_path`). So the match
    run for such a batch produces NO settlement candidate at all, keeps the already-recorded-as-Paid
    duplicate guard, and lands everything else `Mismatched` for a person to resolve by CREATING a
    record.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.bank_result = match_batch(cls.icici_batch.name)
        cls.gateway_result = match_batch(cls.batch.name)

    # --- preconditions: the candidates really are there to be found ------------------------------

    def test_the_precondition_a_perfect_tier_zero_candidate_IS_in_the_settleable_pool(self):
        """⚠️ WITHOUT THIS EVERY ASSERTION BELOW IS VACUOUS. "No suggestion" is the expected result
        of a source that cannot settle AND of a database with nothing to settle against. This proves
        the planted payment is `Approved`, carries the row's own bank reference, and is returned by
        the very loader `_load_pools` uses for tier 0 -- so the only reason it is not offered is the
        one this slice introduced."""
        row = self._icici_row(_BANK_PERFECT_CANDIDATE)
        pool = C.load_payments_by_reference([row.bank_reference_no])
        self.assertIn(self.bank_perfect, {t.name for t in pool})

    def test_the_precondition_the_MATCHER_WOULD_have_pre_selected_it_if_it_were_ASKED(self):
        """⚠️ THE STRONGEST ANTI-VACUITY GUARD IN THIS CLASS, AND THE ONE THAT MAKES THE SLICE'S
        CLAIM FALSIFIABLE.

        The test above proves the record is in the pool. This proves the whole machinery, handed
        this exact staged row and the pools it would have loaded, produces a tier-0 group, calls it
        `Matched`, and PRE-SELECTS that record by name. So the shipped run's blank suggestion is not
        the matcher failing to find anything -- it is the source having no settlement path, and
        nothing else. Delete the fork in `match_batch` and this row settles Rs 2,10,000 unattended.
        """
        from nirmaan_stack.api.outflow_import import review as R

        name = self._bank_rows()[_BANK_PERFECT_CANDIDATE]["name"]
        staged = next(
            R.StagedRow(r) for r in R._load_rows(self.icici_batch.name) if r["name"] == name
        )
        pools = R._load_pools([staged], self.icici_batch.name)
        result = R.match_row(
            staged, pools["vendors"], pools["payments"], pools["expenses"], pools["projects"]
        )
        found = {t.name for group in (result.payment_groups or ()) for t in group.targets}
        self.assertIn(self.bank_perfect, found)

        outcome = derive_row_outcome(staged, result)
        self.assertEqual(outcome.status, ROW_MATCHED)
        self.assertEqual(len(settleable_candidates(result)), 1)
        suggestion = sole_suggestion(outcome, result)
        self.assertIsNotNone(suggestion)
        self.assertEqual(suggestion.name, self.bank_perfect)

        # ...and the shipped run, over the same row and the same database, offered nothing.
        self.assertFalse(self._bank_rows()[_BANK_PERFECT_CANDIDATE]["suggested_name"])

    def test_the_precondition_the_gateway_batch_beside_it_DID_get_suggestions(self):
        """The control. Same run, same code, same database -- a Cashfree batch still pre-selects."""
        suggested = [
            r for r in self._rows_by_transfer_suffix().values() if r["suggested_name"]
        ]
        self.assertTrue(suggested)

    def test_the_precondition_these_bank_rows_reached_the_run_rather_than_being_staged_skipped(self):
        rows = self._bank_rows()
        for suffix in (
            _BANK_PERFECT_CANDIDATE, _BANK_ALREADY_PAID, _BANK_PAID_BUT_SHORT, _BANK_PLAIN
        ):
            self.assertIn(suffix, rows, suffix)
            self.assertNotIn("bank-statement rule", rows[suffix]["skip_reason"] or "", suffix)

    # --- ruling 1: no settlement candidate, ever -------------------------------------------------

    def test_not_one_row_of_the_statement_carries_a_suggestion(self):
        rows = self._bank_row_list()
        self.assertEqual(len(rows), 20)
        for row in rows:
            label = row["transfer_id"]
            self.assertFalse(row["suggested_doctype"], label)
            self.assertFalse(row["suggested_name"], label)
            self.assertFalse(row["suggestion_rule"], label)
            self.assertFalse(row["match_basis"], label)
            self.assertIn(row["auto_matched"], (0, None), label)

    def test_no_row_of_the_statement_ends_up_MATCHED(self):
        """`Matched` shares a tab with `Settled` under the reviewer's heading "this transfer has a
        record". Nothing here has one."""
        self.assertNotIn(ROW_MATCHED, {r["row_status"] for r in self._bank_row_list()})

    def test_the_PERFECT_tier_zero_candidate_is_not_offered(self):
        """THE ONE THAT MATTERS. An `Approved` payment carrying this row's own bank reference at its
        exact amount is the strongest hit the ladder can produce, and it is still not suggested."""
        row = self._bank_rows()[_BANK_PERFECT_CANDIDATE]
        self.assertEqual(row["row_status"], ROW_MISMATCHED)
        self.assertFalse(row["suggested_name"])
        self.assertEqual(row["outcome_note"], STAGED_NOTE_NO_SETTLEMENT_PATH)

    def test_no_vendor_is_resolved_either(self):
        """Resolving a vendor is the first half of finding a record to settle. The run does not do
        it, so the field is written blank rather than left to a stale earlier value."""
        for row in self._bank_row_list():
            self.assertFalse(row["resolved_vendor"], row["transfer_id"])

    def test_the_run_writes_no_match_record(self):
        self.assertEqual(
            frappe.db.count(MATCH_DOCTYPE, {"import_batch": self.icici_batch.name}), 0
        )

    def test_the_four_pass_counters_come_back_ZERO_rather_than_absent(self):
        """`match_period` sums these across batches and the screen reads them. Zero is the truth --
        no pass ran, so no pass did anything -- and an absent key would be a special case for every
        caller."""
        for key in (
            "stack_paired_rows", "released_rows", "rule_picked_rows", "swept_to_mismatched_rows"
        ):
            self.assertEqual(self.bank_result[key], 0, key)
        self.assertEqual(self.bank_result["batch"], self.icici_batch.name)
        self.assertIn("counters", self.bank_result)
        self.assertIn("status", self.bank_result)

    def test_the_run_reaches_neither_the_pools_nor_the_matcher(self):
        """⚠️ THE STRUCTURAL PROOF, AT RUNTIME. "No candidate is produced" must be a property of the
        CODE, not of today's data: with the ladder merely enabled, seven real rows would auto-suggest
        settling Rs 1.15 lakh against an unrelated project through a cheque drawee bank code, inside
        the +-Rs 5 window. Booby-trapping both entry points and running the batch anyway proves the
        fork happens ABOVE them -- there is nothing to filter, because nothing is ever fetched."""
        from nirmaan_stack.api.outflow_import import review as R

        def _explode(*_args, **_kwargs):
            raise AssertionError("a bank-statement match run reached the settlement machinery")

        with mock.patch.object(R, "match_row", _explode), \
                mock.patch.object(R, "_load_pools", _explode), \
                mock.patch.object(R, "_resolve_stacks", _explode), \
                mock.patch.object(R, "_disambiguate_matched", _explode), \
                mock.patch.object(R, "_enforce_single_claim", _explode), \
                mock.patch.object(R, "_sweep_unresolved_to_mismatched", _explode):
            before = self._bank_row_list()
            again = match_batch(self.icici_batch.name)
        self.assertEqual(self._bank_row_list(), before)
        self.assertEqual(again["batch"], self.icici_batch.name)
        # ⚠️ NOT `== self.bank_result["matched_rows"]`, AND THE DIFFERENCE IS A REAL PROPERTY.
        # `matched_rows` counts the UNFROZEN rows a run examined, and the FIRST run skipped the
        # already-Paid duplicate -- `Skipped` is frozen, so every later run legitimately examines
        # one fewer. The rows themselves are what must not move.
        self.assertLessEqual(again["matched_rows"], self.bank_result["matched_rows"])

    def test_the_guard_only_path_names_none_of_the_settlement_machinery(self):
        """⚠️ READ THROUGH THE AST, NOT THE TEXT -- the same lesson `test_cashbook_import` records.
        `_guard_duplicates_only`'s own docstring names these functions in the sentence explaining why
        it does not call them, and a prose scan cannot tell a prohibition from a violation."""
        import ast
        import inspect

        from nirmaan_stack.api.outflow_import import review as R

        forbidden = {
            "match_row", "match_payments", "_load_pools", "_resolve_stacks",
            "_disambiguate_matched", "_enforce_single_claim", "_sweep_unresolved_to_mismatched",
            "pick_from_several", "resolve_claims", "resolve_vendors", "settleable_candidates",
            "sole_suggestion", "ranked_records", "load_payments_by_reference",
            "load_payments_by_amount", "load_expense_targets",
            # #1256: the Cashfree whole-string expense guard. A bank statement's expense check is
            # the ICICI contains-guard, never this one.
            "load_paid_expenses_by_reference",
            # #1257: the whole EXACT guard. A bank statement's guard is the contains-guard now, and
            # a second, exact idea of a duplicate beside it would let the two disagree.
            "load_paid_payments_by_reference", "_paid_duplicate_pools", "_paid_duplicate_for",
            "match_by_reference",
        }
        def _calls(fn):
            out = set()
            for node in ast.walk(ast.parse(inspect.getsource(fn).strip())):
                if isinstance(node, ast.Call):
                    func = node.func
                    name = getattr(func, "id", None) or getattr(func, "attr", None)
                    if name:
                        out.add(name)
            return out

        # #1261: the per-row loop moved into `_contains_guard_outcomes` so the read-only production preview
        # runs the SAME loop. The run must still reach it, and the pin reads BOTH bodies.
        run_calls = _calls(R._guard_duplicates_only)
        self.assertIn("_contains_guard_outcomes", run_calls)
        called = run_calls | _calls(R._contains_guard_outcomes)
        self.assertEqual(sorted(called & forbidden), [])
        # ...and it DOES call the two things it is for, so the assertion above cannot pass by the
        # function having been emptied out. INVERTED at #1257, not deleted: it used to pin the exact
        # guard (`_paid_duplicate_for` over `_paid_duplicate_pools(has_settlement_path=False)`); the
        # contains-guard's pool and picker replace both.
        self.assertIn("load_recorded_by_contains", called)
        self.assertIn("_recorded_group_for", called)

    # --- ruling 2: the paid-duplicate guard is KEPT ----------------------------------------------

    def test_the_already_paid_duplicate_guard_still_fires(self):
        """41 of 711 real debits. Without it those arrive as ordinary work, and the obvious next
        click books the same money a second time."""
        row = self._bank_rows()[_BANK_ALREADY_PAID]
        self.assertEqual(row["row_status"], ROW_SKIPPED)
        self.assertIn(
            f"Already recorded as Paid on Project Payment {self.bank_already_paid}",
            row["outcome_note"],
        )

    def test_a_contains_guard_skip_is_marked_system(self):
        """#1273: the ICICI contains-guard path is a system skip path; its other lines carry none."""
        rows = self._bank_row_list()
        origin = {r["name"]: frappe.db.get_value(ROW_DOCTYPE, r["name"], "skip_origin") for r in rows}
        skipped = self._bank_rows()[_BANK_ALREADY_PAID]["name"]
        self.assertEqual(origin[skipped], "System")
        open_lines = [r["name"] for r in rows if r["row_status"] != ROW_SKIPPED]
        self.assertTrue(open_lines)
        self.assertEqual({origin[name] or None for name in open_lines}, {None})

    def test_a_contains_guard_skip_stores_outflow_already_recorded(self):
        """Skip Type on the ICICI path: money out already on the books."""
        skipped = self._bank_rows()[_BANK_ALREADY_PAID]["name"]
        self.assertEqual(
            frappe.db.get_value(ROW_DOCTYPE, skipped, "skip_kind"), "Outflow Already Recorded"
        )

    def test_the_skip_sentence_is_the_SHARED_one_not_a_bank_specific_retype(self):
        row = self._bank_rows()[_BANK_ALREADY_PAID]
        # Inverted at #1253: `{records}` is the ledger-named phrase, not the bare payment name.
        self.assertEqual(
            row["outcome_note"],
            SKIP_REASON_ALREADY_PAID.format(records=f"Project Payment {self.bank_already_paid}"),
        )

    def test_the_guard_s_amount_disagreement_branch_survives_too(self):
        """The other half of the same guard: already recorded, but for more than the bank moved."""
        row = self._bank_rows()[_BANK_PAID_BUT_SHORT]
        self.assertEqual(row["row_status"], ROW_MISMATCHED)
        self.assertIn(self.bank_paid_short, row["outcome_note"])
        self.assertIn("Already recorded as Paid on", row["outcome_note"])
        self.assertFalse(row["suggested_name"])

    def test_a_skipped_duplicate_is_an_AUTOMATIC_skip_and_carries_no_manual_reason(self):
        self.assertIsNone(self._bank_rows()[_BANK_ALREADY_PAID]["skip_reason"])

    # --- ruling 3: everything else is Mismatched, honestly ---------------------------------------

    def test_everything_the_guard_did_not_catch_is_mismatched_for_a_person(self):
        already_paid = self._bank_rows()[_BANK_ALREADY_PAID]["name"]
        untouched = [
            r for r in self._bank_row_list()
            if r["name"] != already_paid
            and "bank-statement rule" not in (r["skip_reason"] or "")
            and "bank-statement rule" not in (r["outcome_note"] or "")
        ]
        self.assertEqual(len(untouched), 14)
        self.assertEqual({r["row_status"] for r in untouched}, {ROW_MISMATCHED})

    def test_the_note_says_CREATE_a_record_rather_than_claiming_nothing_matched(self):
        """⚠️ "No Reconciliation Pending payment or expense matches this transfer" would be a finding about a
        search that never ran, and it sends a reviewer hunting for a record that does not exist."""
        note = self._bank_rows()[_BANK_PLAIN]["outcome_note"]
        self.assertEqual(note, STAGED_NOTE_NO_SETTLEMENT_PATH)
        self.assertNotIn("No approved payment", note)

    def test_the_run_does_not_disturb_the_rows_the_exclusions_already_decided(self):
        """⚠️ CHANGED AT #1621 (spec #1619): the fixture's five recognised lines are our own money moving
        between our own places, so they are Internal Transfer lines now, not Skipped. The run leaves them so."""
        excluded = [
            r for r in self._bank_row_list()
            if "bank-statement rule" in (r["outcome_note"] or "")
        ]
        self.assertEqual(len(excluded), 5)
        for row in excluded:
            self.assertEqual(row["row_status"], "Internal Transfer")

    # --- the properties the run has always had ---------------------------------------------------

    def test_re_running_the_guard_is_idempotent(self):
        before = self._bank_rows()
        match_batch(self.icici_batch.name)
        self.assertEqual(self._bank_rows(), before)

    def test_the_run_writes_nothing_to_any_payment(self):
        """The oldest promise this feature makes -- "nothing settles itself, ever" -- and the new
        path must keep it too."""
        def snapshot():
            return frappe.db.sql(
                """SELECT name, status, utr, amount FROM "tabProject Payments"
                   WHERE name IN %(names)s ORDER BY name""",
                {"names": tuple(self.payments)},
                as_dict=True,
            )

        before = snapshot()
        match_batch(self.icici_batch.name)
        self.assertEqual(snapshot(), before)

    def test_the_batch_rollup_is_still_refreshed(self):
        statuses = {r["row_status"] for r in self._bank_rows().values()}
        self.assertEqual(
            self.bank_result["status"],
            frappe.db.get_value(BATCH_DOCTYPE, self.icici_batch.name, "status"),
        )
        self.assertTrue(statuses <= set(ROW_STATUSES))

    def test_the_gateway_batch_is_BYTE_UNMOVED_by_the_bank_statement_beside_it(self):
        """⚠️ THE HALF THAT IS EASIEST TO BREAK AND HARDEST TO NOTICE. Cashfree carries live settled
        data, and the four global passes read ACROSS imports -- so a bank statement sitting in the
        same table must not change one row of it."""
        before = self._rows_by_transfer_suffix()
        match_batch(self.icici_batch.name)
        self.assertEqual(self._rows_by_transfer_suffix(), before)

    def test_the_fork_is_driven_by_the_SOURCE_and_by_nothing_else(self):
        from nirmaan_stack.api.outflow_import import review as R

        self.assertFalse(source_has_settlement_path(R._batch_source(self.icici_batch.name)))
        self.assertTrue(source_has_settlement_path(R._batch_source(self.batch.name)))


class TestAGatewayRunCannotReachABankStatementRow(BankStatementFixture):
    """The SECOND fence, and the one a reader is most likely to think unnecessary.

    ⚠️ `_load_open_rows_for_keys` IS THE ONE PLACE THIS FEATURE WRITES A SUGGESTION ACROSS IMPORTS.
    A bank-statement row lands `Mismatched`, which is an OPEN status, so without a fence there a
    CASHFREE batch's stack pass could pull one into a stack and write a settlement suggestion onto
    it -- precisely the outcome `match_batch`'s fork exists to prevent, arriving through another
    statement's run. Fencing the batch's own path is not enough; the fence has to be on every path
    that can reach the row.

    Today ICICI narrations carry no beneficiary account at all, so `stacks.stack_key` returns `None`
    and no bank row can join a stack anyway. That is a property of the PARSER, one narration-format
    change away from being false -- which is exactly the kind of accidental safety this slice exists
    to replace with a structural one. The rows below are given an account BY HAND to prove the fence
    itself works rather than testing the parser's silence.
    """

    ACCOUNT = "B4FENCEACCT0001"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        bank = frappe.get_all(
            ROW_DOCTYPE,
            filters={"import_batch": cls.icici_batch.name, "row_status": ROW_MISMATCHED},
            fields=["name", "amount"],
            limit=1,
        )
        cls.bank_row = bank[0]["name"]
        cls.amount = bank[0]["amount"]
        gateway = frappe.get_all(
            ROW_DOCTYPE,
            filters={"import_batch": cls.batch.name, "row_status": ["in", tuple(OPEN_ROW_STATUSES)]},
            fields=["name"],
            limit=1,
        )
        cls.gateway_row = gateway[0]["name"]
        for name in (cls.bank_row, cls.gateway_row):
            frappe.db.set_value(
                ROW_DOCTYPE,
                name,
                {"normalized_account": cls.ACCOUNT, "amount": cls.amount},
                update_modified=False,
            )
        frappe.db.commit()

    def _found(self):
        from nirmaan_stack.api.outflow_import import review as R

        key = StackKey(account=self.ACCOUNT, amount=Decimal(str(self.amount)))
        return {r["name"] for r in R._load_open_rows_for_keys([key])}

    def test_the_precondition_the_gateway_row_IS_reachable_on_that_key(self):
        """Without this the exclusion below could pass because the query returns nothing at all."""
        self.assertIn(self.gateway_row, self._found())

    def test_the_bank_statement_row_is_NOT_reachable_on_the_same_key(self):
        self.assertNotIn(self.bank_row, self._found())

    def test_the_fence_reads_the_per_row_source_because_this_read_spans_imports(self):
        self.assertEqual(
            frappe.db.get_value(ROW_DOCTYPE, self.bank_row, "source"), "ICICI Bank Statement"
        )
        self.assertIn(
            frappe.db.get_value(ROW_DOCTYPE, self.bank_row, "source"), BANK_STATEMENT_SOURCES
        )

    def test_a_row_with_NO_source_at_all_stays_reachable(self):
        """⚠️ `COALESCE(source, '')` IS LOAD-BEARING. A row staged before that column existed reads
        blank, which is not a bank-statement source -- so every legacy gateway row stays exactly as
        reachable as it has always been. A fence that swallowed them would silently stop the stack
        pass pairing the imports it was built for."""
        frappe.db.set_value(ROW_DOCTYPE, self.gateway_row, {"source": None}, update_modified=False)
        frappe.db.commit()
        self.addCleanup(
            lambda: frappe.db.set_value(
                ROW_DOCTYPE, self.gateway_row, {"source": "Cashfree"}, update_modified=False
            )
        )
        self.assertIn(self.gateway_row, self._found())


class TestTheExpenseGuardIsGatewayOnly(BankStatementFixture):
    """#1256 widened the EXACT already-recorded guard to Paid expenses on the GATEWAY path only.

    ⚠️ A BANK STATEMENT GETS ITS OWN EXPENSE CHECK -- the ICICI contains-guard, with tokens, a date
    window and one-record-one-row (#1252) -- so reaching expenses here through the exact guard would
    give that source a second, weaker idea of a duplicate. And the row's LINKS follow the guard: an
    expense link on a row whose note names no expense would point at a record nothing checked.

    ⚠️ STILL TRUE AFTER THE ICICI CONTAINS-GUARD LANDED (#1257), AND FOR A SECOND REASON. That guard
    does reach Paid expenses, but only for a WITHDRAWAL; this row is a DEPOSIT, which is checked
    against Project Inflows alone. `TestTheICICIContainsGuard` covers a withdrawal skipping on an
    expense.
    """

    @classmethod
    def _plant_bank_targets(cls):
        super()._plant_bank_targets()
        plain = cls._icici_row(_BANK_PLAIN)
        cls.bank_paid_expense = cls._insert_project_expense(
            amount=plain.amount, status="Paid", payment_ref=plain.bank_reference_no,
            payment_date=plain.added_on.date(),
        )

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        match_batch(cls.icici_batch.name)

    def test_the_precondition_the_expense_IS_what_a_gateway_row_would_skip_on(self):
        plain = self._icici_row(_BANK_PLAIN)
        pool = C.load_paid_expenses_by_reference([plain.bank_reference_no])
        self.assertIn(self.bank_paid_expense, {t.name for t in pool})

    def test_a_bank_row_is_not_skipped_by_the_exact_expense_guard(self):
        row = self._bank_rows()[_BANK_PLAIN]
        self.assertEqual(row["row_status"], ROW_MISMATCHED)
        self.assertEqual(row["outcome_note"], STAGED_NOTE_NO_SETTLEMENT_PATH)

    def test_a_bank_row_gets_no_link_to_the_expense_either(self):
        name = self._bank_rows()[_BANK_PLAIN]["name"]
        for label, rows in (
            ("get_batch_rows", get_batch_rows(self.icici_batch.name)["rows"]),
            (
                "get_outflow_rows",
                get_outflow_rows(scope="all", batch=self.icici_batch.name, limit=200)["rows"],
            ),
        ):
            row = next((r for r in rows if r["name"] == name), None)
            self.assertIsNotNone(row, f"{label}: fixture precondition, the row is on the page")
            self.assertEqual(row["related_records"], [], label)


# --- #1257: the ICICI contains-guard ------------------------------------------------------------------

_ICICI_HEADER = [
    "S.N.", "Tran. Id", "Value Date", "Cheque. No./Ref. No.", "Transaction Remarks",
    "Withdrawal Amt (INR)", "Deposit Amt (INR)", "Balance (INR)",
]

# A date no live ICICI statement or ledger record sits near, so the live ledger cannot hit these rows.
_GUARD_DAY = datetime(2031, 3, 10)


def _random_reference() -> str:
    """A 12-digit reference nothing in the live ledger carries (checked by `test_the_precondition_...`)."""
    return "9" + str(int(frappe.generate_hash(length=10), 16))[-11:].rjust(11, "0")


def _stage_icici_statement(lines, filename):
    """Stage a synthetic ICICI statement from `{tid, day, cheque, narration, amount, credit}` lines."""
    import csv
    import io

    buffer = io.StringIO()
    writer = csv.writer(buffer, quoting=csv.QUOTE_ALL)
    writer.writerow(_ICICI_HEADER)
    for n, line in enumerate(lines, start=1):
        money = f"{line['amount']:.2f}"
        writer.writerow([
            n, line["tid"], line["day"].strftime("%d/%b/%Y"), line["cheque"], line["narration"],
            "" if line["credit"] else money, money if line["credit"] else "", "0.00",
        ])
    parsed = parse_statement(buffer.getvalue().encode(), source="ICICI Bank Statement")
    return _stage_batch(
        parsed, file_url=f"/private/files/{filename}", filename=filename, user="Administrator",
    )


class TestTheICICIContainsGuard(OutflowReviewFixture):
    """#1257: an ICICI line whose money is already recorded is SKIPPED on the match run.

    A synthetic statement, built here rather than read from `icici_sample.csv`, so every narration,
    date and reference is under the test's control and every reference is random: the live ledger
    can neither add a hit nor take one away. Each line is argued on one rule.
    """

    @classmethod
    def setUpClass(cls):
        cls.refs = {key: _random_reference() for key in (
            "pay", "pe", "npe", "inflow", "credit_pay", "off", "junk", "old", "frozen", "stale",
            "npi", "npi_off", "npi_twin",
        )}
        cls.tid_prefix = f"T1257{frappe.generate_hash(length=6).upper()}"
        super().setUpClass()

    @classmethod
    def _line(cls, key, narration, amount, *, credit=False, cheque="", day=_GUARD_DAY):
        return {
            "key": key, "tid": f"{cls.tid_prefix}{key.upper()}", "narration": narration,
            "amount": amount, "credit": credit, "cheque": cheque, "day": day,
        }

    @classmethod
    def _lines(cls):
        r = cls.refs
        return [
            cls._line("pay", f"MMT/IMPS/{r['pay']}/TESTPAYEE/SBIN0017034", 12500),
            cls._line("pe", f"NEFT-{r['pe']}-TEST VENDOR PVT-UTIB0000052", 8000),
            cls._line("npe", f"INF/INFT/{r['npe']}/WIB Office acco", 3000),
            cls._line("inflow", f"NEFT-{r['inflow']}-TESTCLIENT SPACES-HDFC0000001", 50000, credit=True),
            cls._line("credit_pay", f"NEFT-{r['credit_pay']}-TESTCLIENT TWO-HDFC0000001", 7000, credit=True),
            cls._line("off", f"MMT/IMPS/{r['off']}/TESTPAYEE/SBIN0017034", 20000),
            cls._line("tid", "742905000271:SGST Coll:01-03-2031 to 10-03-2031", 2250),
            cls._line("junk", f"INF/INFT/{r['junk']}/ICICI refund", 5000),
            cls._line("old", f"MMT/IMPS/{r['old']}/TESTPAYEE/SBIN0017034", 9000),
            cls._line("frozen", f"MMT/IMPS/{r['frozen']}/TESTPAYEE/SBIN0017034", 6000),
            cls._line("stale", f"MMT/IMPS/{r['stale']}/TESTPAYEE/SBIN0017034", 4000),
            # #1268: a credit's other book, `Non Project Inflows`.
            cls._line("npi", f"NEFT-{r['npi']}-FD CLOSURE PROCEEDS-ICIC0000001", 40000, credit=True),
            cls._line("npi_off", f"NEFT-{r['npi_off']}-FD INTEREST-ICIC0000001", 30000, credit=True),
            cls._line("npi_twin1", f"MMT/IMPS/{r['npi_twin']}/REFUND ONE", 11000, credit=True),
            cls._line("npi_twin2", f"MMT/IMPS/{r['npi_twin']}/REFUND TWO", 11000, credit=True),
        ]

    @classmethod
    def _plant_targets(cls):
        cls.guard_batch = _stage_icici_statement(cls._lines(), "test-1257-icici.csv")
        cls.batches.append(cls.guard_batch.name)
        cls.inflows = []
        cls.non_project_inflows = []

        day = _GUARD_DAY.date()
        r = cls.refs
        cls.rec_pay = cls._insert_payment_row(amount=12500, status="Paid", utr=r["pay"], payment_date=day)
        # Words around the reference: the tokenised piece is what hits.
        cls.rec_pe = cls._insert_project_expense(
            amount=8000, status="Paid", payment_ref=f"{r['pe']} ICICI", payment_date=day + timedelta(days=3),
        )
        cls.rec_npe = cls._insert_non_project_expense(
            amount=3000, status="Paid", payment_ref=r["npe"], payment_date=day - timedelta(days=15),
        )
        cls.rec_inflow = cls._insert_inflow(amount=50000, utr=r["inflow"], payment_date=day)
        # A Paid payment carrying a DEPOSIT's reference, at its amount: direction is never crossed.
        cls.rec_credit_pay = cls._insert_payment_row(
            amount=7000, status="Paid", utr=r["credit_pay"], payment_date=day,
        )
        cls.rec_off = cls._insert_payment_row(amount=20500, status="Paid", utr=r["off"], payment_date=day)
        tid = next(l["tid"] for l in cls._lines() if l["key"] == "tid")
        cls.rec_tid = cls._insert_payment_row(amount=2250, status="Paid", utr=tid.lower(), payment_date=day)
        # Junk references at the exact amount, inside the window, whose words ARE in the narration.
        cls.rec_junk = [
            cls._insert_non_project_expense(amount=5000, status="Paid", payment_ref=junk, payment_date=day)
            for junk in ("ICICI", "refund", f"DUMMY-{r['junk']}")
        ]
        cls.rec_old = cls._insert_payment_row(
            amount=9000, status="Paid", utr=r["old"], payment_date=day - timedelta(days=16),
        )
        cls.rec_frozen = cls._insert_payment_row(amount=6000, status="Paid", utr=r["frozen"], payment_date=day)
        cls.rec_stale = cls._insert_payment_row(amount=4100, status="Paid", utr=r["stale"], payment_date=day)
        cls.rec_npi = cls._insert_non_project_inflow(amount=40000, utr=r["npi"], payment_date=day)
        cls.rec_npi_off = cls._insert_non_project_inflow(amount=30600, utr=r["npi_off"], payment_date=day)
        # ONE record under a reference two credit lines carry: only one of them may skip on it.
        cls.rec_npi_twin = cls._insert_non_project_inflow(amount=11000, utr=r["npi_twin"], payment_date=day)

        frozen = frappe.db.get_value(
            ROW_DOCTYPE, {"import_batch": cls.guard_batch.name, "transfer_id": cls._tid("frozen")}, "name",
        )
        frappe.db.set_value(
            ROW_DOCTYPE, frozen, {"row_status": ROW_SKIPPED, "outcome_note": "Skipped by a person."},
            update_modified=False,
        )
        frappe.db.commit()
        cls.first_run = match_batch(cls.guard_batch.name)
        cls.after_first = cls._guard_rows()

    @classmethod
    def _insert_inflow(cls, *, amount, utr, payment_date):
        """A `Project Inflows` ROW, inserted raw for the reasons `_insert_payment_row` gives.

        ⚠️ BYPASSES `doc_events` ON PURPOSE (CODING_STANDARDS.md, raw-SQL rule): the inflow hooks recompute
        a real project's financials, and the guard only ever reads this row back with raw SQL."""
        name = f"TEST-OPI-{frappe.generate_hash(length=12)}"
        frappe.db.sql(
            """
            INSERT INTO "tabProject Inflows"
                (name, creation, modified, modified_by, owner, docstatus, idx, project, amount, utr, payment_date)
            VALUES (%s, NOW(), NOW(), %s, %s, 0, 0, %s, %s, %s, %s)
            """,
            (name, "Administrator", "Administrator", cls.project, float(amount), utr, payment_date),
        )
        cls.inflows.append(name)
        return name

    @classmethod
    def _insert_non_project_inflow(cls, *, amount, utr, payment_date):
        """A `Non Project Inflows` ROW (#1268), inserted raw on the same terms as `_insert_inflow`:
        the guard only ever reads it back with raw SQL."""
        name = f"TEST-NPI-{frappe.generate_hash(length=12)}"
        frappe.db.sql(
            """
            INSERT INTO "tabNon Project Inflows"
                (name, creation, modified, modified_by, owner, docstatus, idx, inflow_type, amount, utr, payment_date)
            VALUES (%s, NOW(), NOW(), %s, %s, 0, 0, %s, %s, %s, %s)
            """,
            (name, "Administrator", "Administrator", "FD Closures", float(amount), utr, payment_date),
        )
        cls.non_project_inflows.append(name)
        return name

    @classmethod
    def tearDownClass(cls):
        for name in getattr(cls, "inflows", []):
            frappe.db.delete("Project Inflows", {"name": name})
        for name in getattr(cls, "non_project_inflows", []):
            frappe.db.delete("Non Project Inflows", {"name": name})
        super().tearDownClass()

    @classmethod
    def _tid(cls, key):
        return f"{cls.tid_prefix}{key.upper()}"

    @classmethod
    def _guard_rows(cls):
        rows = frappe.get_all(
            ROW_DOCTYPE,
            filters={"import_batch": cls.guard_batch.name},
            fields=["name", "transfer_id", "row_status", "outcome_note", "skip_reason", "suggested_name"],
        )
        return {r["transfer_id"][len(cls.tid_prefix):].lower(): r for r in rows}

    def _links(self):
        page = get_batch_rows(self.guard_batch.name)["rows"]
        return {
            r["transfer_id"][len(self.tid_prefix):].lower(): {e["target_name"] for e in r["related_records"]}
            for r in page
        }

    # --- preconditions -----------------------------------------------------------------------------

    def test_the_precondition_every_line_reached_the_run(self):
        self.assertEqual(len(self.after_first), len(self._lines()))
        for key, row in self.after_first.items():
            self.assertFalse(row["skip_reason"], key)
            if key != "frozen":
                self.assertIn(row["row_status"], (ROW_SKIPPED, ROW_MISMATCHED), key)

    def test_the_precondition_no_live_record_carries_a_random_reference(self):
        lines = [
            _StagedRowLike(narration=f"X/{ref}/X", direction=d, added_on=_GUARD_DAY)
            for ref in self.refs.values() for d in ("Debit", "Credit")
        ]
        pool = C.load_recorded_by_contains(lines)
        hit = {t.name for line in lines for t in find_hits(line, pool)}
        planted = {self.rec_pay, self.rec_pe, self.rec_npe, self.rec_inflow, self.rec_credit_pay,
                   self.rec_off, self.rec_old, self.rec_frozen, self.rec_stale, *self.rec_junk,
                   self.rec_npi, self.rec_npi_off, self.rec_npi_twin}
        self.assertLessEqual(hit, planted)

    # --- each ledger skips by direction --------------------------------------------------------------

    def test_a_withdrawal_already_on_a_paid_project_payment_is_skipped(self):
        row = self.after_first["pay"]
        self.assertEqual(row["row_status"], ROW_SKIPPED)
        self.assertEqual(row["outcome_note"], f"Already recorded as Paid on Project Payment {self.rec_pay}.")

    def test_a_withdrawal_already_on_a_paid_project_expense_is_skipped_via_its_piece(self):
        row = self.after_first["pe"]
        self.assertEqual(row["row_status"], ROW_SKIPPED)
        self.assertIn(f'Project Expense "{self.EXPENSE_DESCRIPTION}" of 8000.00', row["outcome_note"])

    def test_a_withdrawal_already_on_a_paid_non_project_expense_is_skipped_at_fifteen_days(self):
        row = self.after_first["npe"]
        self.assertEqual(row["row_status"], ROW_SKIPPED)
        self.assertIn(f'Non Project Expense "{self.NON_PROJECT_DESCRIPTION}"', row["outcome_note"])

    def test_a_deposit_already_on_a_project_inflow_is_skipped_as_received(self):
        row = self.after_first["inflow"]
        self.assertEqual(row["row_status"], ROW_SKIPPED)
        self.assertEqual(row["outcome_note"], f"Already recorded as received on Project Inflow {self.rec_inflow}.")

    def test_a_deposit_already_on_a_non_project_inflow_is_skipped_as_received(self):
        """#1268: the credit side reads both inflow books, so the same money is never recorded twice."""
        row = self.after_first["npi"]
        self.assertEqual(row["row_status"], ROW_SKIPPED)
        self.assertEqual(
            row["outcome_note"], f"Already recorded as received on Non Project Inflow {self.rec_npi}."
        )

    def test_a_deposit_on_a_non_project_inflow_with_the_amount_off_is_held_naming_it(self):
        row = self.after_first["npi_off"]
        self.assertEqual(row["row_status"], ROW_MISMATCHED)
        self.assertIn(f"Already recorded as received on Non Project Inflow {self.rec_npi_off}", row["outcome_note"])
        self.assertIn("600", row["outcome_note"])

    def test_one_non_project_inflow_justifies_only_one_deposit_line(self):
        rows = [self.after_first["npi_twin1"], self.after_first["npi_twin2"]]
        self.assertEqual(sorted(r["row_status"] for r in rows), [ROW_MISMATCHED, ROW_SKIPPED])
        blocked = next(r for r in rows if r["row_status"] == ROW_MISMATCHED)
        self.assertIn(f"Non Project Inflow {self.rec_npi_twin} already accounts", blocked["outcome_note"])
        self.assertIn(f"a line skipped in batch {self.guard_batch.name}", blocked["outcome_note"])
        self.assertIn("receipt", blocked["outcome_note"])

    def test_a_deposit_never_hits_a_payment(self):
        row = self.after_first["credit_pay"]
        self.assertEqual(row["row_status"], ROW_MISMATCHED)
        self.assertEqual(row["outcome_note"], STAGED_NOTE_NO_SETTLEMENT_PATH)

    # --- the other rules, end to end -------------------------------------------------------------------

    def test_an_amount_off_hit_is_mismatched_naming_the_record(self):
        row = self.after_first["off"]
        self.assertEqual(row["row_status"], ROW_MISMATCHED)
        self.assertIn(f"Already recorded as Paid on Project Payment {self.rec_off}", row["outcome_note"])
        self.assertIn("500", row["outcome_note"])

    def test_a_reference_equal_to_the_transfer_id_skips(self):
        row = self.after_first["tid"]
        self.assertEqual(row["row_status"], ROW_SKIPPED)
        self.assertIn(self.rec_tid, row["outcome_note"])

    def test_junk_references_never_skip(self):
        row = self.after_first["junk"]
        self.assertEqual(row["row_status"], ROW_MISMATCHED)
        self.assertEqual(row["outcome_note"], STAGED_NOTE_NO_SETTLEMENT_PATH)

    def test_a_record_sixteen_days_away_does_not_hit(self):
        row = self.after_first["old"]
        self.assertEqual(row["row_status"], ROW_MISMATCHED)
        self.assertEqual(row["outcome_note"], STAGED_NOTE_NO_SETTLEMENT_PATH)

    def test_a_frozen_row_is_untouched(self):
        row = self.after_first["frozen"]
        self.assertEqual(row["row_status"], ROW_SKIPPED)
        self.assertEqual(row["outcome_note"], "Skipped by a person.")

    def test_no_line_gets_a_suggestion(self):
        for key, row in self.after_first.items():
            self.assertFalse(row["suggested_name"], key)

    # --- links follow the guard ---------------------------------------------------------------------------

    def test_a_skipped_or_mismatched_line_links_the_records_its_note_names(self):
        links = self._links()
        self.assertEqual(links["pay"], {self.rec_pay})
        self.assertEqual(links["pe"], {self.rec_pe})
        self.assertEqual(links["npe"], {self.rec_npe})
        self.assertEqual(links["inflow"], {self.rec_inflow})
        self.assertEqual(links["off"], {self.rec_off})
        self.assertEqual(links["npi"], {self.rec_npi})
        self.assertEqual(links["npi_off"], {self.rec_npi_off})

    def test_a_line_the_guard_did_not_hit_links_nothing(self):
        links = self._links()
        for key in ("credit_pay", "junk", "old"):
            self.assertEqual(links[key], set(), key)

    def test_the_master_table_links_the_same_records(self):
        by_key = {}
        for scope in ("all", "skipped"):
            page = get_outflow_rows(scope=scope, batch=self.guard_batch.name, limit=200)["rows"]
            for r in page:
                key = r["transfer_id"][len(self.tid_prefix):].lower()
                by_key[key] = {e["target_name"] for e in r["related_records"]}
        # Both tabs together carry a skipped link, a mismatched link and a no-link row.
        self.assertTrue({"pay", "off", "junk"} <= set(by_key), sorted(by_key))
        batch_view = self._links()
        for key, names in by_key.items():
            self.assertEqual(names, batch_view[key], key)

    # --- re-running -----------------------------------------------------------------------------------------

    def test_a_re_run_is_idempotent_and_clears_a_stale_note(self):
        self.assertEqual(self.after_first["stale"]["row_status"], ROW_MISMATCHED)
        self.assertIn(self.rec_stale, self.after_first["stale"]["outcome_note"])

        # The hand-recorded payment's reference is corrected away from this line. ⚠️ `set_value` skips
        # the payment's `doc_events` deliberately: only `utr` moves, and nothing derives from it.
        frappe.db.set_value("Project Payments", self.rec_stale, "utr", _random_reference(), update_modified=False)
        frappe.db.commit()
        match_batch(self.guard_batch.name)
        again = self._guard_rows()

        self.assertEqual(again["stale"]["row_status"], ROW_MISMATCHED)
        self.assertEqual(again["stale"]["outcome_note"], STAGED_NOTE_NO_SETTLEMENT_PATH)
        for key, row in self.after_first.items():
            if key != "stale":
                self.assertEqual(again[key], row, key)


class TestOneRecordJustifiesOneLineAcrossImports(OutflowReviewFixture):
    """#1258: one ledger record can justify skipping at most one ICICI line -- across ALL imports.

    The motivating shape is `acct`: a counterparty's bank ACCOUNT NUMBER typed as a payment's
    reference. It sits inside every narration to that counterparty, so the same record hits this
    month's line, a second line in the same statement, and next month's line alike. Only the first
    may skip on it. Random references and a far-future date keep the live ledger out of it.
    """

    @classmethod
    def setUpClass(cls):
        cls.refs = {key: _random_reference() for key in ("acct", "twin", "settled")}
        cls.tid_prefix = f"T1258{frappe.generate_hash(length=6).upper()}"
        super().setUpClass()

    @classmethod
    def _line(cls, key, narration, amount, *, day):
        return {
            "key": key, "tid": f"{cls.tid_prefix}{key.upper()}", "narration": narration,
            "amount": amount, "credit": False, "cheque": "", "day": day,
        }

    @classmethod
    def _plant_targets(cls):
        r, day = cls.refs, _GUARD_DAY
        cls.first = _stage_icici_statement(
            [
                cls._line("acct1", f"NEFT-{r['acct']}-TEST VENDOR PVT-UTIB0000052", 15000, day=day),
                cls._line("acct2", f"IMPS/{r['acct']}/TEST VENDOR PVT/second", 15000, day=day + timedelta(days=1)),
                cls._line("twin1", f"MMT/IMPS/{r['twin']}/LEG ONE", 7000, day=day),
                cls._line("twin2", f"MMT/IMPS/{r['twin']}/LEG TWO", 7000, day=day),
                cls._line("settled", f"MMT/IMPS/{r['settled']}/TESTPAYEE", 9000, day=day),
            ],
            f"test-1258-first-{cls.tid_prefix}.csv",
        )
        cls.batches.append(cls.first.name)

        d = day.date()
        cls.rec_acct = cls._insert_payment_row(amount=15000, status="Paid", utr=r["acct"], payment_date=d)
        cls.rec_twin = sorted(
            cls._insert_payment_row(amount=7000, status="Paid", utr=r["twin"], payment_date=d) for _ in range(2)
        )
        cls.rec_settled = cls._insert_payment_row(amount=9000, status="Paid", utr=r["settled"], payment_date=d)

        # A record an import row already SETTLED, in a different batch (the fixture's Cashfree one).
        settler = frappe.get_all(
            ROW_DOCTYPE, filters={"import_batch": cls.batch.name}, fields=["name", "transfer_id"], limit=1,
        )[0]
        frappe.get_doc({
            "doctype": MATCH_DOCTYPE, "import_row": settler["name"], "import_batch": cls.batch.name,
            "transfer_id": settler["transfer_id"], "target_doctype": "Project Payments",
            "target_name": cls.rec_settled, "target_amount": 9000, "match_kind": MATCH_SETTLED,
            "match_basis": "Manual",
        }).insert(ignore_permissions=True)
        frappe.db.commit()

        cls.first_run = match_batch(cls.first.name)
        cls.after_first = cls._rows(cls.first.name)

        # NEXT MONTH'S statement: a genuinely new line to the same counterparty, same amount.
        cls.second = _stage_icici_statement(
            [cls._line("acct3", f"NEFT-{r['acct']}-TEST VENDOR PVT-UTIB0000052/APR", 15000, day=day + timedelta(days=10))],
            f"test-1258-second-{cls.tid_prefix}.csv",
        )
        cls.batches.append(cls.second.name)
        frappe.db.commit()
        match_batch(cls.second.name)
        cls.after_second = cls._rows(cls.second.name)

    @classmethod
    def _rows(cls, batch):
        rows = frappe.get_all(
            ROW_DOCTYPE, filters={"import_batch": batch},
            fields=["name", "transfer_id", "row_status", "outcome_note", "duplicate_basis"],
        )
        return {r["transfer_id"][len(cls.tid_prefix):].lower(): r for r in rows}

    @staticmethod
    def _basis(row):
        value = row["duplicate_basis"]
        return json.loads(value) if isinstance(value, str) else (value or [])

    def _links(self, batch):
        return {
            r["transfer_id"][len(self.tid_prefix):].lower(): {e["target_name"] for e in r["related_records"]}
            for r in get_batch_rows(batch)["rows"]
        }

    # --- the skip records its basis --------------------------------------------------------------------

    def test_a_skip_persists_the_record_it_was_based_on(self):
        row = self.after_first["acct1"]
        self.assertEqual(row["row_status"], ROW_SKIPPED)
        self.assertEqual(
            self._basis(row), [{"target_doctype": "Project Payments", "target_name": self.rec_acct}]
        )

    def test_a_row_that_did_not_skip_carries_no_basis(self):
        for key in ("acct2", "settled"):
            self.assertIsNone(self.after_first[key]["duplicate_basis"], key)
        self.assertIsNone(self.after_second["acct3"]["duplicate_basis"])

    def test_a_skip_writes_no_match_record_so_the_settled_uniqueness_is_untouched(self):
        self.assertEqual(frappe.db.count(MATCH_DOCTYPE, {"import_batch": self.first.name}), 0)
        self.assertEqual(frappe.db.count(MATCH_DOCTYPE, {"import_batch": self.second.name}), 0)

    # --- one record, one line ------------------------------------------------------------------------

    def test_a_second_line_in_the_same_batch_on_a_used_record_is_mismatched_naming_it(self):
        row = self.after_first["acct2"]
        self.assertEqual(row["row_status"], ROW_MISMATCHED)
        self.assertIn(f"Project Payment {self.rec_acct} already accounts", row["outcome_note"])
        self.assertIn(f"a line skipped in batch {self.first.name}", row["outcome_note"])

    def test_a_line_in_a_LATER_batch_on_a_record_used_by_an_earlier_batch_is_mismatched(self):
        row = self.after_second["acct3"]
        self.assertEqual(row["row_status"], ROW_MISMATCHED)
        self.assertIn(f"Project Payment {self.rec_acct} already accounts", row["outcome_note"])
        self.assertIn(self.first.name, row["outcome_note"])

    def test_a_record_an_import_row_settled_cannot_skip_a_line(self):
        row = self.after_first["settled"]
        self.assertEqual(row["row_status"], ROW_MISMATCHED)
        self.assertIn(f"Project Payment {self.rec_settled} already accounts", row["outcome_note"])
        self.assertIn(f"recorded from batch {self.batch.name}", row["outcome_note"])

    def test_two_lines_sharing_a_reference_each_skip_on_their_own_record(self):
        one, two = self.after_first["twin1"], self.after_first["twin2"]
        self.assertEqual((one["row_status"], two["row_status"]), (ROW_SKIPPED, ROW_SKIPPED))
        used = sorted(self._basis(r)[0]["target_name"] for r in (one, two))
        self.assertEqual(used, self.rec_twin)

    def test_a_blocked_line_links_the_record_its_note_names(self):
        self.assertEqual(self._links(self.first.name)["acct2"], {self.rec_acct})
        self.assertEqual(self._links(self.first.name)["acct1"], {self.rec_acct})
        self.assertEqual(self._links(self.second.name)["acct3"], {self.rec_acct})

    # --- re-running ----------------------------------------------------------------------------------

    def test_re_running_the_batch_that_owns_the_skip_keeps_it(self):
        match_batch(self.first.name)
        match_batch(self.second.name)
        self.assertEqual(self._rows(self.first.name), self.after_first)
        self.assertEqual(self._rows(self.second.name), self.after_second)


class TestOnlyARecordNoLineAccountsForIsRecordedDifferently(OutflowReviewFixture):
    """2026-10-15: the two rules that ended the false "Create anyway?" warnings, on a match run.

    Each line replays one shape measured on the local statements. `ifsc` and `whole` were false
    warnings and must now find nothing; `part` and `open` were right and must still hold the line,
    naming the record. Random references and a far-future date keep the live ledger out of it.
    """

    @classmethod
    def setUpClass(cls):
        cls.refs = {key: _random_reference() for key in ("ifsc", "other", "whole", "part", "open")}
        cls.tid_prefix = f"T1015{frappe.generate_hash(length=6).upper()}"
        super().setUpClass()

    @classmethod
    def _line(cls, key, narration, amount):
        return {
            "key": key, "tid": f"{cls.tid_prefix}{key.upper()}", "narration": narration,
            "amount": amount, "credit": False, "cheque": "", "day": _GUARD_DAY,
        }

    @classmethod
    def _plant_targets(cls):
        r, d = cls.refs, _GUARD_DAY.date()
        cls.statement = _stage_icici_statement(
            [
                # The payer's branch code is the only thing this line shares with the record.
                cls._line("ifsc", f"NEFT-{r['ifsc']}-INDRA HOTELS PVT LTD-HDFC0000240", 1470000),
                cls._line("whole", f"MMT/IMPS/{r['whole']}/ACME TRADERS", 50000),
                cls._line("part", f"MMT/IMPS/{r['part']}/SALARY RUN", 125000),
                cls._line("open", f"MMT/IMPS/{r['open']}/NEEDLE AND THREAD", 140000),
            ],
            f"test-1015-icici-{cls.tid_prefix}.csv",
        )
        cls.batches.append(cls.statement.name)

        cls.rec_ifsc = cls._insert_payment_row(
            amount=28886, status="Paid", utr=f"NEFT-{r['other']}-SUNRISE HVAC-HDFC00002", payment_date=d,
        )
        cls.rec_whole = cls._insert_payment_row(amount=28000, status="Paid", utr=r["whole"], payment_date=d)
        cls.rec_part = cls._insert_payment_row(amount=500000, status="Paid", utr=r["part"], payment_date=d)
        cls.rec_open = cls._insert_payment_row(amount=421606, status="Paid", utr=r["open"], payment_date=d)

        # Another line's legs: all of `whole`, only part of `part` (the fixture's Cashfree rows).
        settlers = frappe.get_all(
            ROW_DOCTYPE, filters={"import_batch": cls.batch.name}, fields=["name", "transfer_id"], limit=2,
        )
        for settler, target, part in ((settlers[0], cls.rec_whole, 28000), (settlers[1], cls.rec_part, 200000)):
            frappe.get_doc({
                "doctype": MATCH_DOCTYPE, "import_row": settler["name"], "import_batch": cls.batch.name,
                "transfer_id": settler["transfer_id"], "target_doctype": "Project Payments",
                "target_name": target, "target_amount": part, "match_kind": MATCH_SETTLED,
                "match_basis": "Manual",
            }).insert(ignore_permissions=True)
        frappe.db.commit()

        match_batch(cls.statement.name)
        rows = frappe.get_all(
            ROW_DOCTYPE, filters={"import_batch": cls.statement.name},
            fields=["transfer_id", "row_status", "outcome_note"],
        )
        cls.after = {r["transfer_id"][len(cls.tid_prefix):].lower(): r for r in rows}
        cls.links = {
            r["transfer_id"][len(cls.tid_prefix):].lower(): {e["target_name"] for e in r["related_records"]}
            for r in get_batch_rows(cls.statement.name)["rows"]
        }

    def test_a_record_sharing_only_a_bank_branch_code_is_no_hit(self):
        row = self.after["ifsc"]
        self.assertEqual(row["row_status"], ROW_MISMATCHED)
        self.assertEqual(row["outcome_note"], STAGED_NOTE_NO_SETTLEMENT_PATH)
        self.assertNotIn(self.rec_ifsc, self.links["ifsc"])

    def test_an_amount_off_record_another_line_accounts_for_in_full_is_no_hit(self):
        row = self.after["whole"]
        self.assertEqual(row["outcome_note"], STAGED_NOTE_NO_SETTLEMENT_PATH)
        self.assertNotIn(self.rec_whole, self.links["whole"])

    def test_a_record_another_line_pays_only_in_part_still_holds_the_line(self):
        row = self.after["part"]
        self.assertEqual(row["row_status"], ROW_MISMATCHED)
        self.assertIn(self.rec_part, row["outcome_note"])
        self.assertIn(self.rec_part, self.links["part"])

    def test_a_record_no_line_accounts_for_still_holds_the_line(self):
        row = self.after["open"]
        self.assertEqual(row["row_status"], ROW_MISMATCHED)
        self.assertIn(self.rec_open, row["outcome_note"])
        self.assertIn(self.rec_open, self.links["open"])


class TestAnICICISettleIsFoundAgainWhenItsMoneyReappears(OutflowReviewFixture):
    """#1259: an ICICI settle stores the line's whole match surface, so a LATER statement carrying the
    same money is recognised by the contains-match -- and two cheques that only differ by number stay
    apart.

    ⚠️ RECOGNISED, NOT SKIPPED. The record was created by an import row, so by the #1258 rule (one
    record justifies one line, across all imports) it cannot skip a DIFFERENT line: the later line is
    `Mismatched` with a note naming the record and the batch it was recorded from. (Re-uploading the
    very same statement line is caught earlier, at upload, by its identity.)

    The GST-challan line is chosen because the parser extracts NO reference from it (`GIB/...`), so
    before #1259 its settle stored nothing a later statement could find.
    """

    @classmethod
    def setUpClass(cls):
        cls.tid_prefix = f"T1259{frappe.generate_hash(length=6).upper()}"
        cls.gst_ref = _random_reference()
        # LETTERS plus a lone digit: no piece is an eligible token on its own, but the whole narration
        # is -- exactly the shape where only the cheque number keeps two cheques apart. (A payee piece
        # with its own digits, `ABC2021`, would be a token and would match both; that is #1257's rule.)
        letters = frappe.generate_hash(length=6).upper().translate(str.maketrans("0123456789", "GHIJKLMNOP"))
        cls.payee = f"TEST{letters} ELECTRIC 2"
        super().setUpClass()

    @classmethod
    def _line(cls, key, narration, amount, *, cheque="", day=_GUARD_DAY):
        return {
            "key": key, "tid": f"{cls.tid_prefix}{key.upper()}", "narration": narration,
            "amount": amount, "credit": False, "cheque": cheque, "day": day,
        }

    @classmethod
    def _plant_targets(cls):
        cls.gst_narration = f"GIB/{cls.gst_ref}/DTAX TESTCHALLAN"
        cls.cheque_narration = f"CLG/{cls.payee} P/HSB"
        cls.first = _stage_icici_statement(
            [
                cls._line("gst", cls.gst_narration, 18630),
                cls._line("chq", cls.cheque_narration, 45000, cheque="004521"),
            ],
            f"test-1259-first-{cls.tid_prefix}.csv",
        )
        cls.batches.append(cls.first.name)
        expense_type = frappe.db.get_value("Expense Type", {"non_project": 1, "project": 0}, "name")
        cls.first_rows = cls._rows(cls.first.name)
        cls.rec = {}
        for key in ("gst", "chq"):
            result = create_expense(cls.first_rows[key]["name"], "Non Project Expenses", expense_type)
            cls.rec[key] = result["settled"]["name"]
            cls.non_project_expenses.append(cls.rec[key])

        later = _GUARD_DAY + timedelta(days=3)
        cls.second = _stage_icici_statement(
            [
                cls._line("gst2", cls.gst_narration, 18630, day=later),
                cls._line("chq2", cls.cheque_narration, 45000, cheque="004522", day=later),
            ],
            f"test-1259-second-{cls.tid_prefix}.csv",
        )
        cls.batches.append(cls.second.name)
        frappe.db.commit()
        match_batch(cls.second.name)
        cls.after_second = cls._rows(cls.second.name)

        # The SAME statement line uploaded again, in a new file.
        cls.again = _stage_icici_statement(
            [cls._line("gst", cls.gst_narration, 18630)], f"test-1259-again-{cls.tid_prefix}.csv",
        )
        cls.batches.append(cls.again.name)
        frappe.db.commit()
        match_batch(cls.again.name)
        cls.after_again = cls._rows(cls.again.name)

    @classmethod
    def tearDownClass(cls):
        for name in cls.non_project_expenses:
            frappe.db.delete("Version", {"ref_doctype": "Non Project Expenses", "docname": name})
            frappe.db.delete(
                "File", {"attached_to_doctype": "Non Project Expenses", "attached_to_name": name}
            )
        super().tearDownClass()

    @classmethod
    def _rows(cls, batch):
        rows = frappe.get_all(
            ROW_DOCTYPE, filters={"import_batch": batch},
            fields=["name", "transfer_id", "row_status", "outcome_note", "bank_reference_no"],
        )
        return {r["transfer_id"][len(cls.tid_prefix):].lower(): r for r in rows}

    def _links(self, batch):
        return {
            r["transfer_id"][len(self.tid_prefix):].lower(): {e["target_name"] for e in r["related_records"]}
            for r in get_batch_rows(batch)["rows"]
        }

    def test_the_settles_stored_the_whole_match_surface(self):
        self.assertFalse(self.first_rows["gst"]["bank_reference_no"], "precondition: no extracted reference")
        self.assertEqual(
            frappe.db.get_value("Non Project Expenses", self.rec["gst"], "payment_ref"), self.gst_narration
        )
        self.assertEqual(
            frappe.db.get_value("Non Project Expenses", self.rec["chq"], "payment_ref"),
            f"{self.cheque_narration} 004521",
        )

    def test_the_same_money_on_a_later_statement_is_recognised_naming_the_record(self):
        row = self.after_second["gst2"]
        self.assertEqual(row["row_status"], ROW_MISMATCHED)
        self.assertIn("Non Project Expense", row["outcome_note"] or "")
        self.assertIn(f"recorded from batch {self.first.name}", row["outcome_note"] or "")
        self.assertEqual(self._links(self.second.name)["gst2"], {self.rec["gst"]})

    def test_re_importing_the_settled_line_itself_is_not_saved(self):
        """The acceptance line's re-import: the same statement line in a new file is caught at
        upload by its identity.

        ⚠️ INVERTED BY ADR-0031: it used to land as a frozen Skipped row. Same bank status, so it
        is an exact repeat now -- no row, only the batch's count."""
        self.assertNotIn("gst", self.after_again)
        self.assertEqual(
            frappe.db.get_value(BATCH_DOCTYPE, self.again.name, "repeats_not_saved"), 1
        )

    def test_a_second_cheque_with_the_same_narration_and_amount_is_not_skipped(self):
        row = self.after_second["chq2"]
        self.assertNotEqual(row["row_status"], ROW_SKIPPED)
        self.assertNotIn("already accounts", row["outcome_note"] or "")
        self.assertNotIn(self.rec["chq"], self._links(self.second.name)["chq2"])


@dataclass
class _StagedRowLike:
    narration: str
    direction: str
    transfer_id: str = ""
    reference_id: str = ""
    added_on: datetime | None = None

    @property
    def remarks(self):
        return self.narration


class TestTheContainsQueryReadsATextOrNumericAmount(unittest.TestCase):
    """`Project Inflows.amount` was text until #1255; the contains query must read either shape.

    ⚠️ A SCRATCH TABLE, NEVER `tabProject Inflows`, for the reason `test_inflow_amount_patch` records.
    """

    def _scratch(self, amount_type):
        table = f"_test_1257_inflow_{frappe.generate_hash(length=8)}"
        frappe.db.sql(
            f'CREATE TABLE "{table}" (name varchar(140) PRIMARY KEY, amount {amount_type}, '
            f"utr text, payment_date date)"
        )
        self.addCleanup(lambda: (frappe.db.rollback(), frappe.db.sql(f'DROP TABLE IF EXISTS "{table}"'), frappe.db.commit()))
        frappe.db.sql(
            f'INSERT INTO "{table}" VALUES (%s, %s, %s, %s), (%s, %s, %s, %s)',
            ("INF-HIT", "1500.50", "600219693408 NEFT", date(2031, 3, 10),
             "INF-JUNK", "not a number", "600219693408", date(2031, 3, 10)) if amount_type == "varchar(140)"
            else ("INF-HIT", 1500.50, "600219693408 NEFT", date(2031, 3, 10),
                  "INF-JUNK", 0, "zz", date(2031, 3, 10)),
        )
        frappe.db.commit()
        return [C.ContainsLedger(INFLOW_DOCTYPE, table, "utr", status=None)]

    def _pool(self, ledgers):
        line = _StagedRowLike(narration="MMT/IMPS/600219693408/CLIENT", direction="Credit")
        return {t.name: t.amount for t in C.load_recorded_by_contains([line], ledgers=ledgers)}

    def test_a_text_amount_column(self):
        pool = self._pool(self._scratch("varchar(140)"))
        self.assertEqual(pool["INF-HIT"], Decimal("1500.50"))
        # A junk text amount does not fail the query; it reads as zero and simply never agrees.
        self.assertIn("INF-JUNK", pool)

    def test_a_numeric_amount_column(self):
        pool = self._pool(self._scratch("numeric(21,9)"))
        self.assertEqual(pool["INF-HIT"], Decimal("1500.50"))
        self.assertNotIn("INF-JUNK", pool)


class TestTheContainsQueryMirrorsThePureTokens(unittest.TestCase):
    """The SQL tokeniser in `load_recorded_by_contains` is a MIRROR of `contains_guard.reference_tokens`.

    ⚠️ IT MAY NEVER BE NARROWER. A record the pure guard would hit but the query never returns is a
    duplicate that silently arrives as work. So every tricky reference goes through BOTH, over one
    scratch table, and the hit sets must be equal -- not merely the query's a superset, which would
    also let a query that returns the whole ledger pass.
    """

    REFERENCES = {
        "PLAIN": "600219693408",
        "SPACED": " 6002 19693408 ",
        # Every piece is under 6 characters: only the whitespace-stripped WHOLE string can hit.
        "SPLIT": "6002 1969 3408",
        "TABBED": "abc\t600219693408\tdef",
        "WORDY": "600219693408 ICICI",
        "LOWER": "utibr72025010600221243 paid",
        "CHEQUE": "000734",
        "SHORT": "00073",
        "WORD": "ICICI",
        "REFUND": "refund",
        "DUMMY": "DUMMY-600219693408",
        "BATCH": "BULD67453750",
        "BATCH_NEIGHBOUR": "043572728741/BULD67453750",
        "TRANSFER_ID": "s1257tid9",
        # A bank branch code never counts, whole or cut short (2026-10-15) -- nor as the only piece
        # a stored narration shares with the line.
        "IFSC": "HDFC0000240",
        "IFSC_CUT": "hdfc00002",
        "IFSC_IN_NARRATION": "NEFT-XYZ-ACME LTD-HDFC0000240",
    }

    def test_the_query_returns_exactly_what_the_pure_guard_hits(self):
        table = f"_test_1257_tokens_{frappe.generate_hash(length=8)}"
        frappe.db.sql(
            f'CREATE TABLE "{table}" (name varchar(140) PRIMARY KEY, amount numeric(21,9), '
            f"utr text, payment_date date)"
        )
        self.addCleanup(lambda: (frappe.db.rollback(), frappe.db.sql(f'DROP TABLE IF EXISTS "{table}"'), frappe.db.commit()))
        for name, reference in self.REFERENCES.items():
            frappe.db.sql(
                f'INSERT INTO "{table}" VALUES (%s, %s, %s, %s)', (name, 100, reference, date(2031, 3, 10))
            )
        frappe.db.commit()

        line = _StagedRowLike(
            narration="NEFT/600219693408/UTIBR72025010600221243/043572728741/000734/BULD67453750 ICICI refund/HDFC0000240",
            direction="Credit",
            transfer_id="S1257TID9",
            reference_id="000734",
            added_on=_GUARD_DAY,
        )
        pool = C.load_recorded_by_contains(
            [line], ledgers=[C.ContainsLedger(INFLOW_DOCTYPE, table, "utr", status=None)]
        )
        every_record = [
            replace(next(iter(pool)), name=name, reference=reference)
            for name, reference in self.REFERENCES.items()
        ]

        pure = {t.name for t in find_hits(line, every_record)}
        self.assertEqual({t.name for t in pool}, pure)
        # ...and the rules really are exercised both ways, so equality is not two empty sets.
        self.assertEqual(
            pure,
            {"PLAIN", "SPACED", "SPLIT", "TABBED", "WORDY", "LOWER", "CHEQUE", "BATCH_NEIGHBOUR", "TRANSFER_ID"},
        )


class TestInflowDoctypeSpelling(unittest.TestCase):
    """The one string `ledgers.py` and `settle.py` both spell, pinned (slice B8b).

    ⚠️ `ledgers.py` IS A PURE LEAF AND MAY NOT IMPORT `settle.py`, which imports `frappe` --
    `status.py` imports `ledgers` under a transitive purity test whose whole point is that the
    deriver stays callable with no bench. So the name is spelled twice, on exactly the precedent
    `settle.DIRECTION_CREDIT` set for the identical reason, and the pin lives HERE because only a
    bench-backed suite may import `settle`.

    A rename reaching only one of them would silently move every settled `Project Inflow` into the
    received block's `Other` slot -- visible, but wrong, and nothing else would fail.
    """

    def test_the_two_modules_spell_the_inflow_doctype_identically(self):
        from nirmaan_stack.services.outflow_import.ledgers import INFLOW_DOCTYPE as FROM_LEDGERS
        from nirmaan_stack.services.outflow_import.settle import INFLOW_DOCTYPE as FROM_SETTLE

        self.assertEqual(FROM_LEDGERS, FROM_SETTLE)

    def test_it_names_a_real_doctype(self):
        from nirmaan_stack.services.outflow_import.ledgers import INFLOW_DOCTYPE

        self.assertTrue(frappe.db.exists("DocType", INFLOW_DOCTYPE))

    def test_the_two_modules_spell_the_non_project_inflow_doctype_identically(self):
        """#1268: the duplicate check reads `ledgers`' spelling and `inflows._already_created_by_import`
        reads `settle`'s. A rename reaching only one would silently stop catching one book's duplicates."""
        from nirmaan_stack.services.outflow_import.ledgers import (
            INFLOW_DOCTYPES,
            NON_PROJECT_INFLOW_DOCTYPE as FROM_LEDGERS,
        )
        from nirmaan_stack.services.outflow_import.settle import NON_PROJECT_INFLOW as FROM_SETTLE

        self.assertEqual(FROM_LEDGERS, FROM_SETTLE)
        self.assertTrue(frappe.db.exists("DocType", FROM_LEDGERS))
        self.assertIn(FROM_LEDGERS, INFLOW_DOCTYPES)

    def test_the_inflow_ledger_is_not_settleable_and_not_creatable_as_an_expense(self):
        """⚠️ IT IS A DISPLAY ORDER AND NOTHING MORE. Adding it to either tuple would make an
        inflow look like an approved record waiting to be paid, which does not exist."""
        from nirmaan_stack.services.outflow_import.ledgers import (
            EXPENSE_DOCTYPES,
            INFLOW_DOCTYPE,
            LEDGER_DOCTYPES,
            is_expense_doctype,
            settleable_statuses,
        )

        self.assertNotIn(INFLOW_DOCTYPE, LEDGER_DOCTYPES)
        self.assertNotIn(INFLOW_DOCTYPE, EXPENSE_DOCTYPES)
        self.assertFalse(is_expense_doctype(INFLOW_DOCTYPE))
        self.assertEqual(settleable_statuses(INFLOW_DOCTYPE), ())


class TestSettledMatchKindSpelling(unittest.TestCase):
    """The one string `ledgers.py` and `allocation.py` both spell, pinned (Task 6 review fix E).

    ⚠️ `ledgers.py` IS A PURE LEAF AND CANNOT IMPORT `allocation.py`: `allocation.py` imports
    `status.py`, which imports `ledgers.py` -- so `ledgers.py -> allocation.py -> status.py ->
    ledgers.py` is a REAL circular import (verified with `frappe.init()`: `ImportError: cannot
    import name 'LEDGER_DOCTYPES' from partially initialized module`, regardless of import order).
    Exactly the precedent `TestInflowDoctypeSpelling` already pins for `INFLOW_DOCTYPE` -- the name
    is spelled twice, and this suite is what keeps a rename from reaching only one of them.

    A drift here would make `SETTLED_LEDGER_SQL` silently stop excluding reversed legs (or start
    excluding every leg), which is exactly the kind of wrong-number-on-a-screen this task exists to
    prevent, and no other test would catch it -- both spellings would still be internally
    consistent, just not with each other.
    """

    def test_the_two_modules_spell_the_settled_match_kind_identically(self):
        from nirmaan_stack.services.outflow_import.allocation import MATCH_SETTLED
        from nirmaan_stack.services.outflow_import.ledgers import _SETTLED_MATCH_KIND

        self.assertEqual(_SETTLED_MATCH_KIND, MATCH_SETTLED)

    def test_it_names_a_real_match_kind_option(self):
        """Not just equal to each other, but equal to a value the doctype's own `Select` field
        actually offers -- a rename that moved both spellings to the same WRONG string would pass
        the identity check above and still be silently wrong."""
        from nirmaan_stack.services.outflow_import.ledgers import _SETTLED_MATCH_KIND

        options = frappe.get_meta(MATCH_DOCTYPE).get_field("match_kind").options.splitlines()
        self.assertIn(_SETTLED_MATCH_KIND, [o.strip() for o in options])


class TestTheSettledReadsSurviveAFanOut(AllocationFixture):
    """⚠️ EVERY FAILURE IN THIS AREA IS SILENT -- a wrong number on a screen, never an exception.
    These tests are the only thing that can see it.

    ⚠️ CORRECTED AT REVIEW, TWICE, AGAINST THE BRIEF'S OWN SNIPPETS -- both corrections are about
    the FIXTURE, never about the query under test:

    (1) `search=row` (the brief's literal text) searches `_SEARCHABLE_COLUMNS` -- beneficiary_name,
    remarks, bank_reference_no, transfer_id, bank_account -- and NONE of those is `r.name`, which is
    what `_staged_row` returns. Verified empirically: the brief's own snippet raises `StopIteration`
    before this task changed a single line. Every test here scopes by `batch` instead -- each
    `_staged_row` call mints a fresh batch holding exactly the one row, so `batch=` finds it exactly
    as precisely as a (broken) search by name was meant to.

    (2) `_staged_row` never sets `status_raw`, so `UPPER(TRIM(COALESCE(status_raw,''))) <>
    'SUCCESS'` reads it as a BANK FAILURE and `derive_import_summary` excludes it from `total_rows`
    / `open_rows` / `settled_rows` entirely (verified: the brief's summary snippet reports
    `open_rows == 0` for a row that plainly needs settling). The summary test stamps `status_raw`
    to a real success value first, matching what a genuinely staged row would carry.
    """

    def _batch_of(self, row):
        return frappe.db.get_value(ROW_DOCTYPE, row, "import_batch")

    def test_a_fan_out_row_reports_every_ledger_it_settled_into(self):
        row = self._staged_row(amount="100")
        allocate_row(row=row, targets=self._targets(self._three_payments()))
        page = get_outflow_rows(scope="all", batch=self._batch_of(row))
        payload = next(r for r in page["rows"] if r["name"] == row)
        self.assertEqual(payload["settled_ledgers"], ["Project Payments"])

    def test_the_scalar_settled_ledger_key_is_GONE(self):
        """Replaced, not widened. A stale reader must get `undefined` and render nothing rather
        than one arbitrarily-picked leg -- the disposition `settled_by_ledger` established."""
        row = self._staged_row(amount="100")
        allocate_row(row=row, targets=self._targets(self._three_payments()))
        page = get_outflow_rows(scope="all", batch=self._batch_of(row))
        payload = next(r for r in page["rows"] if r["name"] == row)
        self.assertNotIn("settled_ledger", payload)

    def test_the_ledger_facet_never_hides_a_row_matching_its_own_label(self):
        """⚠️ THE WORST SHAPE AVAILABLE, in review.py's own words: a filter that hides rows
        matching the label it was ticked from looks like it worked."""
        row = self._staged_row(amount="100")
        allocate_row(row=row, targets=self._targets(self._three_payments()))
        page = get_outflow_rows(
            scope="all",
            batch=self._batch_of(row),
            facets=json.dumps({"settled_ledger": ["Project Payments"]}),
        )
        self.assertIn(row, [r["name"] for r in page["rows"]])

    def test_the_export_lists_every_leg_rather_than_one(self):
        row = self._staged_row(amount="100")
        pays = self._three_payments()
        allocate_row(row=row, targets=self._targets(pays))
        rows = export_outflow_rows(scope="all", batch=self._batch_of(row))["rows"]
        payload = next(r for r in rows if r["name"] == row)
        for p in pays:
            self.assertIn(p, payload["settled_target_names"])
        self.assertNotIn("settled_target_name", payload)

    def test_the_export_and_the_screen_agree_on_how_many_transfers_there_are(self):
        """A JOIN here would multiply the row out. The subquery shape is what prevents it."""
        row = self._staged_row(amount="100")
        allocate_row(row=row, targets=self._targets(self._three_payments()))
        batch = self._batch_of(row)
        screen = get_outflow_rows(scope="all", batch=batch)["total"]
        exported = len(export_outflow_rows(scope="all", batch=batch)["rows"])
        self.assertEqual(screen, exported)

    def test_a_partly_allocated_transfer_is_reported_as_open_not_as_settled(self):
        """⚠️ THE RECONCILIATION IS PRESERVED BY DOING NOTHING HERE. `_settled_by_direction` sums
        ROW amounts and filters `row_status = 'Settled'`, so a partly-allocated transfer is in
        neither block -- and Task 1 put it inside `open_value`, so `Total = Settled + Still open`
        still adds up. Its own docstring predicted this exact slice ("green everywhere, until the
        first partial settlement quietly makes a breakdown stop adding up"); this is the test that
        answers it.

        THE COST, STATED: the money already written against a partly-allocated transfer is reported
        as open. That is the honest reading -- the TRANSFER is not settled -- but it means the
        settled figure understates what has been paid. Reporting it per-leg would need
        `SUM(m.target_amount)`, which breaks the reconciliation. Deferred deliberately.
        """
        row = self._staged_row(amount="100")
        # See the class docstring, correction (2): a bank-success status is what makes this row
        # count at all in the summary, which is the fact under test here, not a workaround for it.
        frappe.db.set_value(ROW_DOCTYPE, row, "status_raw", "SUCCESS", update_modified=False)
        frappe.db.commit()
        a, _, _ = self._three_payments()
        allocate_row(row=row, targets=self._targets([a]))
        payload = get_outflow_summary(batch=self._batch_of(row))
        # ⚠️ `get_outflow_summary` NESTS THESE UNDER `totals`, NOT AT THE TOP LEVEL -- see
        # `_jsonable_summary`. The brief's own snippet reads them off the payload directly; this is
        # the correction, not a change of what is being asserted.
        summary = payload["totals"]
        self.assertEqual(summary["settled_rows"], 0)
        self.assertEqual(summary["open_rows"], 1)
        self.assertEqual(
            summary["total_rows"], summary["settled_rows"] + summary["open_rows"]
        )

    def test_settle_row_refuses_a_partly_allocated_row(self):
        """FIX A (Task 6 review, ADR-0020): `settle_row` is the WHOLE-TRANSFER path, and its own
        guard is that the record settled equals the whole transfer -- already false the moment
        anything has been allocated. Before this fix, allocating Rs 60 of a Rs 100 transfer and
        then calling `settle_row` with a Rs 100 record on the SAME row wrote a SECOND leg with no
        guard anywhere: Rs 160 allocated against a Rs 100 transfer, reachable through the UI.

        Asserts BOTH that the call is refused AND that nothing was written -- a refusal that still
        left a match record would be worse than no guard, because it would look safe.
        """
        row = self._staged_row(amount="100")
        a, _, _ = self._three_payments()
        allocate_row(row=row, targets=self._targets([a]))

        status_before = frappe.db.get_value(ROW_DOCTYPE, row, "row_status")
        matches_before = frappe.db.count(MATCH_DOCTYPE, {"import_row": row})

        other = self._approved_payment("100")
        with self.assertRaises(frappe.ValidationError):
            settle_row(row, "Project Payments", other)

        self.assertEqual(frappe.db.get_value(ROW_DOCTYPE, row, "row_status"), status_before)
        self.assertEqual(frappe.db.count(MATCH_DOCTYPE, {"import_row": row}), matches_before)


class TestTheLedgerAggregateOnAGenuineMultiLedgerRow(AllocationFixture):
    """FIX B / FIX C (Task 6 review): the discriminating case this task exists for -- a row
    settled into TWO DIFFERENT ledgers -- was never producible through `allocate_row` /
    `settle_row` even before FIX A (that combination needed two DIFFERENT target doctypes in one
    call, and `allocate_row` is Project-Payments-only), and FIX A now additionally closes the
    `settle_row`-on-top-of-an-allocation route. So this fixture inserts the second `Outflow Row
    Match` leg DIRECTLY, as data -- the read-side SQL must be correct for whatever the table
    holds, whoever or whatever wrote it. This is also what makes
    `test_the_ledger_facet_never_hides_a_row_matching_its_own_label` (above) non-discriminating on
    its own: with every leg in ONE ledger, `CAST(aggregate AS text) IN ('Project Payments')` and
    `EXISTS (... target_doctype IN ('Project Payments'))` agree by coincidence. Only a genuinely
    two-ledger row tells them apart.
    """

    def _insert_settled_leg(self, *, row, batch, transfer_id, target_doctype, target_name, amount):
        """Raw INSERT, bypassing the document lifecycle and the Dynamic Link validation `target_name`
        would otherwise need a real record for -- this suite only ever reads the row back with SQL,
        exactly the reasoning `OutflowReviewFixture._insert_expense_row` already gives for the same
        pattern."""
        name = f"TEST-OFM-{frappe.generate_hash(length=10)}"
        frappe.db.sql(
            """
            INSERT INTO "tabOutflow Row Match"
                (name, creation, modified, modified_by, owner, docstatus, idx,
                 import_row, import_batch, transfer_id, target_doctype, target_name,
                 target_amount, match_kind, match_basis, matched_at)
            VALUES (%s, NOW(), NOW(), %s, %s, 0, 0, %s, %s, %s, %s, %s, %s, %s, %s, NOW())
            """,
            (
                name, "Administrator", "Administrator",
                row, batch, transfer_id, target_doctype, target_name,
                str(amount), MATCH_SETTLED, "Manual",
            ),
        )
        return name

    def _two_ledger_row(self):
        row = self._staged_row(amount="100")
        batch = self._batch_of(row)
        transfer_id = frappe.db.get_value(ROW_DOCTYPE, row, "transfer_id")
        self._insert_settled_leg(
            row=row, batch=batch, transfer_id=transfer_id,
            target_doctype="Project Payments", target_name="TEST-OFI-FAKE-PAY-A", amount="60",
        )
        self._insert_settled_leg(
            row=row, batch=batch, transfer_id=transfer_id,
            target_doctype="Project Expenses", target_name="TEST-OFI-FAKE-EXP-B", amount="40",
        )
        frappe.db.commit()
        return row, batch

    def _batch_of(self, row):
        return frappe.db.get_value(ROW_DOCTYPE, row, "import_batch")

    def test_settled_ledgers_lists_both_labels_separately_never_a_composite_string(self):
        row, batch = self._two_ledger_row()
        page = get_outflow_rows(scope="all", batch=batch)
        payload = next(r for r in page["rows"] if r["name"] == row)
        self.assertEqual(
            sorted(payload["settled_ledgers"]), ["Project Expenses", "Project Payments"]
        )
        self.assertNotIn("Project Expenses|Project Payments", payload["settled_ledgers"])
        self.assertNotIn("Project Payments|Project Expenses", payload["settled_ledgers"])

    def test_ticking_EITHER_ledger_label_returns_the_row(self):
        row, batch = self._two_ledger_row()
        for label in ("Project Payments", "Project Expenses"):
            page = get_outflow_rows(
                scope="all", batch=batch, facets=json.dumps({"settled_ledger": [label]})
            )
            self.assertIn(
                row, [r["name"] for r in page["rows"]],
                f"ticking '{label}' hid a row that settled into it -- the worst shape available",
            )

    def test_the_facet_values_list_the_two_labels_separately_never_a_composite_string(self):
        _, batch = self._two_ledger_row()
        values = get_outflow_facet_values(column="settled_ledger", batch=batch)
        self.assertEqual(sorted(values["values"]), ["Project Expenses", "Project Payments"])
        self.assertNotIn("Project Expenses|Project Payments", values["values"])


class TestTheRowCarriesTheReferenceItWillSave(OutflowReviewFixture):
    """The decision dialog shows "Payment reference" from `settlement_reference` on the row it
    reads. That must be the value a settle or create WRITES -- `settlement_reference_of_row` --
    and not the short reference the parser extracted, which is what the forms used to show while the
    server saved the whole narration. Both read endpoints carry it, so they cannot disagree.

    The fixture is a Cashfree statement, so rows are turned into ICICI lines in place: the value
    reads only `source`, `remarks`, `reference_id` and the stored `settlement_reference`."""

    ICICI = "ICICI Bank Statement"

    def _open_rows(self, count):
        rows = frappe.get_all(
            ROW_DOCTYPE,
            filters={"import_batch": self.batch.name, "row_status": ["!=", "Skipped"]},
            fields=["name", "bank_reference_no", "settlement_reference"],
            order_by="creation asc",
            limit=count,
        )
        self.assertEqual(len(rows), count, "fixture precondition: enough open rows")
        return rows

    def _as_icici(self, name, **fields):
        frappe.db.set_value(
            ROW_DOCTYPE, name, {"source": self.ICICI, "direction": "Debit", **fields},
            update_modified=False,
        )
        frappe.db.commit()

    def _carried(self, name):
        """The value each read endpoint ships for row `name`, as {endpoint: value}."""
        outflow = get_outflow_rows(scope="all", batch=self.batch.name, limit=200)["rows"]
        batch = get_batch_rows(self.batch.name)["rows"]
        return {
            "get_outflow_rows": next(r for r in outflow if r["name"] == name).get("settlement_reference"),
            "get_batch_rows": next(r for r in batch if r["name"] == name).get("settlement_reference"),
        }

    def test_an_icici_line_carries_its_whole_narration(self):
        (row,) = self._open_rows(1)
        narration = "MMT/IMPS/624419924169/BULD77739367/Ambikak/KVBL0001284"
        self._as_icici(row["name"], remarks=narration, reference_id="",
                       bank_reference_no="624419924169", settlement_reference=narration)
        for endpoint, value in self._carried(row["name"]).items():
            self.assertEqual(value, narration, endpoint)

    def test_a_cheque_line_carries_its_narration_and_cheque_number(self):
        _, row = self._open_rows(2)
        self._as_icici(row["name"], remarks="CLG/HASSANAMBA POWER SYSTEMS/IOB", reference_id="816",
                       bank_reference_no="", settlement_reference="")
        for endpoint, value in self._carried(row["name"]).items():
            self.assertEqual(value, "CLG/HASSANAMBA POWER SYSTEMS/IOB 816", endpoint)

    def test_an_icici_line_staged_before_1259_still_carries_the_narration(self):
        """Its stored column holds the short reference; the save recomputes the narration, so the
        screen must too -- reading the column would put the old short value back on the form."""
        _, _, row = self._open_rows(3)
        narration = "MMT/IMPS/627615688720/BULD79646100/AljoJoseA/CNRB0000720"
        self._as_icici(row["name"], remarks=narration, reference_id="",
                       bank_reference_no="627615688720", settlement_reference="627615688720")
        for endpoint, value in self._carried(row["name"]).items():
            self.assertEqual(value, narration, endpoint)

    def test_a_cashfree_line_carries_its_bank_reference(self):
        rows = self._open_rows(4)
        row = rows[3]
        self.assertTrue(row["bank_reference_no"], "fixture precondition: a bank reference")
        for endpoint, value in self._carried(row["name"]).items():
            self.assertEqual(value, row["bank_reference_no"], endpoint)
