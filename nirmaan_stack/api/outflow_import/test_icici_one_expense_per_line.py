# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""A bank passbook line gets one created Expense of its own, even where it shares its Txn Id with another line.

    DEVENV test --module nirmaan_stack.api.outflow_import.test_icici_one_expense_per_line

An ICICI statement can print one Tran. Id on two different lines: same id, amount, date and direction, different
remarks. The upload keeps both (`duplicates.WIDE_IDENTITY_SOURCES`), and a person Creates an Expense from each.
One line still never takes two: a hand Create does not lock its line, so the one-Expense index is what refuses
the second of two Creates that started together. Nor does one bank line staged twice, by two statements that
overlap: its two copies are one payment, and the second Create is refused whichever copy it is made on. Every
other source keeps one created Expense per Txn Id.

HOW THE RACE IS FORCED, as `test_cashbook_one_expense_race` does: the late connection makes one read (its
snapshot), waits while the early Create commits, then runs the same Create.

⚠️ RUNS AGAINST THE ENV'S DATABASE AND COMMITS. Every line is staged directly (`passbook_line_fixture`), and each
batch is purged with the expenses created from it (`RecordedMoneyFixture`). The index and patch cases write raw
match rows, and stage their lines, inside their own transaction and roll it back.
"""

import threading

import frappe
from frappe.tests.utils import FrappeTestCase

from nirmaan_stack.api.outflow_import.expenses import AlreadyImportedError, create_expense
from nirmaan_stack.api.outflow_import.passbook_line_fixture import stage_batch, stage_line
from nirmaan_stack.api.outflow_import.test_cashbook_one_expense_per_txn import _index_exists
from nirmaan_stack.api.outflow_import.test_cashbook_one_expense_race import _on_own_connection
from nirmaan_stack.api.outflow_import.test_recorded_money_guard import (
    MATCH_DOCTYPE,
    ROW_DOCTYPE,
    RecordedMoneyFixture,
)
from nirmaan_stack.patches.v3_0 import outflow_match_one_expense_per_passbook_line as patch_module
from nirmaan_stack.services.outflow_import.duplicates import WIDE_IDENTITY_SOURCES
from nirmaan_stack.services.outflow_import.import_created_expense import (
    IMPORT_CREATED_EXPENSE_INDEX,
    IMPORT_CREATED_EXPENSE_PREDICATE,
    is_import_created_expense_refusal,
)
from nirmaan_stack.services.outflow_import.parser import SUPPORTED_SOURCES
from nirmaan_stack.services.outflow_import.settle import NON_PROJECT_EXPENSE
from nirmaan_stack.services.outflow_import.sources import CASHFREE_SOURCE
from nirmaan_stack.services.outflow_import.sources import ICICI_STATEMENT_SOURCE as ICICI
from nirmaan_stack.services.outflow_import.status import ROW_SETTLED


class PassbookLinesCase(RecordedMoneyFixture):
    """Open ICICI lines of one Txn Id, amount, date and direction, staged directly."""

    def setUp(self):
        super().setUp()
        self.token = frappe.generate_hash(length=10).upper()

    def tearDown(self):
        frappe.db.rollback()
        self.non_project_expenses += frappe.get_all(
            MATCH_DOCTYPE,
            filters={"import_batch": ["in", self.batches], "target_doctype": NON_PROJECT_EXPENSE},
            pluck="target_name",
        )
        super().tearDown()

    def _batch(self) -> str:
        batch = stage_batch()
        self.batches.append(batch)
        return batch

    def _line_in(self, batch: str, remarks: str) -> str:
        """One open line of `batch`, committed. Two lines differ only by their batch and `remarks`."""
        line = stage_line(batch, f"TESTS{self.token}", remarks)
        frappe.db.commit()
        return line

    def _remarks(self, leg: str) -> str:
        return f"TestInsuranceRenewal{self.token}{leg}"

    def _create(self, line: str, **confirm) -> str:
        return create_expense(
            row=line, doctype=NON_PROJECT_EXPENSE, expense_type=self.non_project_type, **confirm
        )["settled"]["name"]

    def _create_from_an_older_snapshot(self, line: str):
        """Start a Create of `line` on its own connection and hold it after its first read. Returns `finish`,
        which lets it run to its end and returns the error it raised (`""` when it raised none)."""
        out, snapshot_taken, release = {}, threading.Event(), threading.Event()
        late = threading.Thread(
            target=_on_own_connection,
            args=(
                frappe.local.site,
                frappe.local.sites_path,
                lambda: self._create(line),
                out,
                snapshot_taken,
                release,
            ),
        )
        late.start()

        def finish() -> str:
            release.set()
            late.join(300)
            frappe.db.commit()  # a fresh snapshot for this connection, after the late one ended
            return out.get("error", "").split("\n", 1)[0]

        if not snapshot_taken.wait(60):
            self.fail(finish() or "the late connection never took its snapshot")
        return finish

    def _expenses_of(self, line: str) -> list:
        """Every Non Project Expense that carries this line's payment reference."""
        reference = frappe.db.get_value(ROW_DOCTYPE, line, "settlement_reference")
        return frappe.get_all(NON_PROJECT_EXPENSE, filters={"payment_ref": reference}, pluck="name")

    def _settled_to(self, line: str) -> list:
        return frappe.get_all(
            MATCH_DOCTYPE, filters={"import_row": line, "match_kind": "Settled"}, pluck="target_name"
        )


class TwoLinesOneTxnIdCase(PassbookLinesCase):
    """Two open ICICI lines of one batch: one Txn Id, amount, date and direction, a remark each."""

    def setUp(self):
        super().setUp()
        batch = self._batch()
        self.first, self.second = (self._line_in(batch, self._remarks(leg)) for leg in ("1", "2"))


class OneLineInTwoBatchesCase(PassbookLinesCase):
    """One bank line staged by two statements that overlap: a copy in each batch, alike down to the remarks."""

    def setUp(self):
        super().setUp()
        self.first, self.second = (self._line_in(self._batch(), self._remarks("1")) for _ in range(2))


class TestTwoLinesOfOneTxnIdEachGetAnExpense(TwoLinesOneTxnIdCase):
    def test_a_create_on_each_line_records_two_expenses(self):
        first_expense = self._create(self.first)
        second_expense = self._create(self.second)

        self.assertNotEqual(first_expense, second_expense)
        for line, expense in ((self.first, first_expense), (self.second, second_expense)):
            self.assertEqual(self._expenses_of(line), [expense])
            self.assertEqual(self._settled_to(line), [expense])
            self.assertEqual(frappe.db.get_value(ROW_DOCTYPE, line, "row_status"), ROW_SETTLED)


class TestOneLineNeverGetsTwoExpenses(TwoLinesOneTxnIdCase):
    def test_a_second_create_of_one_line_that_started_with_the_first_is_refused(self):
        finish = self._create_from_an_older_snapshot(self.first)
        try:
            expense = self._create(self.first)
        finally:
            refusal = finish()

        self.assertRegex(refusal, r"^AlreadyImportedError\(")
        self.assertIn(expense, refusal)
        self.assertEqual(self._expenses_of(self.first), [expense])
        self.assertEqual(self._settled_to(self.first), [expense])

    def test_the_refusal_names_the_lines_own_expense_never_its_twins(self):
        finish_first = self._create_from_an_older_snapshot(self.first)
        finish_second = self._create_from_an_older_snapshot(self.second)
        try:
            first_expense = self._create(self.first)
            second_expense = self._create(self.second)
        finally:
            first_refusal, second_refusal = finish_first(), finish_second()

        for refusal, own, twins in (
            (first_refusal, first_expense, second_expense),
            (second_refusal, second_expense, first_expense),
        ):
            self.assertRegex(refusal, r"^AlreadyImportedError\(")
            self.assertIn(own, refusal)
            self.assertNotIn(twins, refusal)
        self.assertEqual(self._expenses_of(self.first), [first_expense])
        self.assertEqual(self._expenses_of(self.second), [second_expense])


class TestOneBankLineInTwoBatchesGetsOneExpense(OneLineInTwoBatchesCase):
    def test_a_create_on_the_second_copy_is_refused_and_names_the_first_expense(self):
        expense = self._create(self.first)

        with self.assertRaises(AlreadyImportedError) as refused:
            self._create(self.second, confirm_mismatch=True)

        self.assertIn(expense, str(refused.exception))
        self.assertEqual(self._expenses_of(self.first), [expense])
        self.assertEqual(self._settled_to(self.second), [])

    def test_the_refusal_names_the_payments_own_expense_never_a_twin_lines(self):
        twin = self._line_in(frappe.db.get_value(ROW_DOCTYPE, self.first, "import_batch"), self._remarks("2"))
        twins_expense = self._create(twin)
        expense = self._create(self.first)

        with self.assertRaises(AlreadyImportedError) as refused:
            self._create(self.second, confirm_mismatch=True)

        self.assertIn(expense, str(refused.exception))
        self.assertNotIn(twins_expense, str(refused.exception))
        self.assertEqual(self._expenses_of(self.first), [expense])
        self.assertEqual(self._expenses_of(twin), [twins_expense])

    def test_two_creates_at_once_on_the_two_copies_leave_one_expense(self):
        finish = self._create_from_an_older_snapshot(self.second)
        try:
            expense = self._create(self.first)
        finally:
            refusal = finish()

        self.assertRegex(refusal, r"^AlreadyImportedError\(")
        self.assertIn(expense, refusal)
        self.assertEqual(self._expenses_of(self.first), [expense])
        self.assertEqual(self._settled_to(self.second), [])


class TestAPaymentHeldByARowWithNoLineIdentityTakesNoSecondExpense(PassbookLinesCase):
    """A created-Expense row of a bank passbook with no `line_identity` -- its line was gone when the patch filled
    them -- is held by its Txn Id, the rule before line identities: a line of that Txn Id staged again by a later
    statement may be the same bank payment, so it takes no Expense of its own."""

    def setUp(self):
        super().setUp()
        self.held_by = self._non_project_expense(amount=4250.0, status="Paid")
        frappe.db.sql(
            """INSERT INTO "tabOutflow Row Match"
               (name, import_batch, import_row, transfer_id, line_identity, target_doctype, target_name,
                match_kind, created_by_import, source, creation, modified)
               VALUES (%s, %s, %s, %s, NULL, %s, %s, 'Settled', 1, %s, NOW(), NOW())""",
            (
                frappe.generate_hash(length=12),
                self._batch(),
                f"TESTGONE-{self.token}",
                f"TESTS{self.token}",
                NON_PROJECT_EXPENSE,
                self.held_by,
                ICICI,
            ),
        )
        frappe.db.commit()

    def test_a_create_on_a_line_of_its_txn_id_is_refused_and_names_its_expense(self):
        line = self._line_in(self._batch(), self._remarks("1"))

        with self.assertRaises(AlreadyImportedError) as refused:
            self._create(line, confirm_mismatch=True)

        self.assertIn(self.held_by, str(refused.exception))
        self.assertEqual(self._settled_to(line), [])
        self.assertEqual(self._expenses_of(line), [])


class RawMatchRowsCase(FrappeTestCase):
    """Raw created-Expense match rows inside this test's transaction: the rollback removes them and the lines
    staged for them, and puts back an index the test dropped."""

    def setUp(self):
        super().setUp()
        self.token = frappe.generate_hash(length=10).upper()

    def tearDown(self):
        frappe.db.rollback()
        self.assertTrue(_index_exists(), "the index did not come back after the test's rollback")
        super().tearDown()

    def _txn_id(self, txn_id: str) -> str:
        return f"TESTTXN-{self.token}-{txn_id}"

    def _identity(self, identity: str) -> str:
        return f"TESTIDENTITY-{self.token}-{identity}"

    def _insert(self, source, transfer_id: str, identity: str | None = None, line: str | None = None) -> str:
        """One Settled match row of `source` that created an Expense of its own, with this `line_identity`
        (raw SQL runs no `validate`, so nothing else sets it), on `line` (a made-up line when left out).
        Returns the row's name."""
        name = frappe.generate_hash(length=12)
        frappe.db.sql(
            """INSERT INTO "tabOutflow Row Match"
               (name, import_row, transfer_id, line_identity, target_doctype, target_name, match_kind,
                created_by_import, source, creation, modified)
               VALUES (%s, %s, %s, %s, 'Non Project Expenses', %s, 'Settled', 1, %s, NOW(), NOW())""",
            (
                name,
                line or f"TESTLINE-{frappe.generate_hash(length=10)}",
                transfer_id,
                identity,
                f"TESTNPE-{frappe.generate_hash(length=10)}",
                source,
            ),
        )
        return name

    def _is_refused(self, source, transfer_id: str, identity: str | None = None) -> bool:
        """`_insert`, and whether the one-Expense index refused it."""
        savepoint = f"ofm_key_{frappe.generate_hash(length=10)}"
        frappe.db.savepoint(savepoint)
        try:
            self._insert(source, transfer_id, identity)
        except Exception as exc:
            frappe.db.rollback(save_point=savepoint)
            if not is_import_created_expense_refusal(exc):
                raise
            return True
        return False

    def _assert_keyed_on_the_line_identity(self, source, txn_id: str) -> None:
        transfer_id = self._txn_id(txn_id)
        self.assertFalse(self._is_refused(source, transfer_id, self._identity("A")))
        self.assertFalse(
            self._is_refused(source, transfer_id, self._identity("B")),
            f"a second line of one Txn Id was refused its own Expense. If {source!r} is new in "
            "WIDE_IDENTITY_SOURCES, add a patch that fills line_identity and rebuilds the index.",
        )
        self.assertTrue(
            self._is_refused(source, transfer_id, self._identity("A")),
            "a second copy of one bank line took an Expense of its own",
        )


class TestTheIndexKeyOfEachSource(RawMatchRowsCase):
    def test_a_source_that_repeats_a_txn_id_across_lines_holds_one_expense_per_line_identity(self):
        self.assertIn(ICICI, WIDE_IDENTITY_SOURCES)
        for source in sorted(WIDE_IDENTITY_SOURCES):
            with self.subTest(source):
                self._assert_keyed_on_the_line_identity(source, source)

    def test_a_row_of_such_a_source_with_no_line_identity_is_held_by_its_txn_id(self):
        """A unique index never compares a NULL key: without the fallback such a row would be held by nothing,
        and a blank text would hold every such row to one key."""
        for source in sorted(WIDE_IDENTITY_SOURCES):
            for blank in (None, ""):
                with self.subTest(source=source, blank=blank):
                    transfer_id = self._txn_id(f"{source}-{blank!r}")
                    self.assertFalse(self._is_refused(source, transfer_id, blank))
                    self.assertTrue(self._is_refused(source, transfer_id, blank))
                    self.assertFalse(self._is_refused(source, f"{transfer_id}-OTHER", blank))

    def test_every_other_source_holds_one_expense_per_txn_id(self):
        others = [source for source in SUPPORTED_SOURCES if source not in WIDE_IDENTITY_SOURCES]
        self.assertTrue(others)
        for source in (*others, None):
            with self.subTest(source):
                transfer_id = self._txn_id(str(source))
                self.assertFalse(self._is_refused(source, transfer_id, self._identity("A")))
                self.assertTrue(self._is_refused(source, transfer_id, self._identity("B")))


class TestThePatch(RawMatchRowsCase):
    """The patch, inside this test's transaction. A match row written before `line_identity` is a raw row with
    none, on a line staged here."""

    def _drop_the_index(self):
        frappe.db.sql(f'DROP INDEX "{IMPORT_CREATED_EXPENSE_INDEX}"')

    def _staged(self, remarks: str, batch: str | None = None) -> str:
        """An ICICI line of the test's one Txn Id, in `batch` or a batch of its own."""
        return stage_line(batch or stage_batch(), self._txn_id("SHARED"), f"Test narration {self.token} {remarks}")

    def _old_row_on(self, line: str) -> None:
        self._insert(ICICI, self._txn_id("SHARED"), None, line)

    def _identity_on(self, line: str) -> str | None:
        return frappe.db.get_value(MATCH_DOCTYPE, {"import_row": line}, "line_identity")

    def test_it_replaces_an_index_keyed_on_the_txn_id(self):
        self._drop_the_index()
        # The earlier key under the index's name, over this test's rows only: the table may hold two lines of one
        # Txn Id with an Expense each, which that key cannot be built over.
        frappe.db.sql(
            f"""CREATE UNIQUE INDEX {IMPORT_CREATED_EXPENSE_INDEX}
               ON "tabOutflow Row Match" (transfer_id)
               WHERE {IMPORT_CREATED_EXPENSE_PREDICATE} AND transfer_id LIKE %s""",
            (self._txn_id("") + "%",),
        )
        self.assertFalse(self._is_refused(ICICI, self._txn_id("OLD"), self._identity("OLD-A")))
        self.assertTrue(self._is_refused(ICICI, self._txn_id("OLD"), self._identity("OLD-B")))

        patch_module.execute()

        self._assert_keyed_on_the_line_identity(ICICI, "NEW")

    def test_two_lines_of_one_txn_id_that_each_created_an_expense_do_not_block_it(self):
        self._drop_the_index()
        batch = stage_batch()
        first, second = self._staged("A", batch), self._staged("B", batch)
        self._old_row_on(first)
        self._old_row_on(second)

        patch_module.execute()

        self.assertTrue(_index_exists())
        self.assertTrue(self._identity_on(first))
        self.assertTrue(self._identity_on(second))
        self.assertNotEqual(self._identity_on(first), self._identity_on(second))

    def test_it_refuses_one_bank_line_already_settled_to_two_created_expenses_and_names_its_copies(self):
        self._drop_the_index()
        copy_one, copy_two, other_line = self._staged("A"), self._staged("A"), self._staged("B")
        for line in (copy_one, copy_two, other_line):
            self._old_row_on(line)

        with self.assertRaises(frappe.ValidationError) as caught:
            patch_module.execute()

        message = str(caught.exception)
        self.assertIn(self._txn_id("SHARED"), message)
        self.assertIn(copy_one, message)
        self.assertIn(copy_two, message)
        self.assertNotIn(other_line, message)
        self.assertFalse(_index_exists())

    def test_it_refuses_a_txn_id_of_another_source_settled_to_two_created_expenses_and_names_it(self):
        self._drop_the_index()
        self._insert(CASHFREE_SOURCE, self._txn_id("GATEWAY"))
        self._insert(CASHFREE_SOURCE, self._txn_id("GATEWAY"))

        with self.assertRaises(frappe.ValidationError) as caught:
            patch_module.execute()

        self.assertIn(self._txn_id("GATEWAY"), str(caught.exception))
        self.assertFalse(_index_exists())

    def test_it_refuses_a_passbook_row_whose_line_is_gone_and_names_it(self):
        """Nothing is left to read that row's line identity from. Keyed on its Txn Id, it would not meet a copy
        of its bank line keyed on the identity."""
        self._drop_the_index()
        kept_line, gone_line = self._staged("A"), f"TESTGONE-{self.token}"
        self._old_row_on(kept_line)
        row = self._insert(ICICI, self._txn_id("GONE"), line=gone_line)

        with self.assertRaises(frappe.ValidationError) as caught:
            patch_module.execute()

        message = str(caught.exception)
        for told in (row, self._txn_id("GONE"), gone_line):
            self.assertIn(told, message)
        self.assertNotIn(kept_line, message)
        self.assertFalse(_index_exists())

    def test_it_refuses_a_created_expense_row_with_no_source_and_names_it(self):
        """The index picks a row's key by its source, so a row with none may be a passbook line keyed on its
        Txn Id."""
        self._drop_the_index()
        rows = [self._insert(blank, self._txn_id(f"NOSOURCE-{blank!r}")) for blank in (None, "")]
        with_a_source = self._insert(CASHFREE_SOURCE, self._txn_id("GATEWAY"))

        with self.assertRaises(frappe.ValidationError) as caught:
            patch_module.execute()

        message = str(caught.exception)
        for row in rows:
            self.assertIn(row, message)
        self.assertNotIn(with_a_source, message)
        self.assertFalse(_index_exists())

    def test_a_second_run_leaves_each_identity_and_the_index_as_the_first_made_them(self):
        line = self._staged("A")
        self._old_row_on(line)
        patch_module.execute()
        identity = self._identity_on(line)

        patch_module.execute()

        self.assertTrue(identity)
        self.assertEqual(self._identity_on(line), identity)
        self._assert_keyed_on_the_line_identity(ICICI, "AGAIN")
