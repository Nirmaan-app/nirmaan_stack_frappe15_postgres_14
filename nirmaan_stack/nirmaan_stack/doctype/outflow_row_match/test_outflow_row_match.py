# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and Contributors
# See license.txt

"""The match record sets its own `line_identity`, on every insert, and a record that created its target names
its `source`.

    DEVENV test --module nirmaan_stack.nirmaan_stack.doctype.outflow_row_match.test_outflow_row_match

The one-Expense index keys a bank passbook line on `line_identity`, so no writer of a match record may leave it
out or choose it, and it picks that key by `source`. The record's other rules (the one-way Reversed stamp, the freeze) are pinned in
`api/outflow_import/test_match_record`.

Every line and match record is written inside the test's transaction and rolled back.
"""

import frappe
from frappe.tests.utils import FrappeTestCase

from nirmaan_stack.api.outflow_import.passbook_line_fixture import stage_batch, stage_line
from nirmaan_stack.services.outflow_import.duplicates import WIDE_IDENTITY_SOURCES
from nirmaan_stack.services.outflow_import.parser import SUPPORTED_SOURCES
from nirmaan_stack.services.outflow_import.sources import ICICI_STATEMENT_SOURCE as ICICI

MATCH_DOCTYPE = "Outflow Row Match"


class TestLineIdentity(FrappeTestCase):
    def setUp(self):
        super().setUp()
        self.token = frappe.generate_hash(length=10).upper()

    def tearDown(self):
        frappe.db.rollback()
        super().tearDown()

    def _line(self, remarks: str, source: str = ICICI) -> str:
        """A line in a batch of its own: one Txn Id for the whole test, these remarks."""
        return stage_line(stage_batch(source), f"TESTS{self.token}", f"Test narration {self.token} {remarks}", source)

    def _match_on(self, line: str, **passed):
        """The match record a settle of `line` inserts, to a payment: outside the one-Expense index, so any
        number of them may share a key."""
        staged = frappe.db.get_value(
            "Outflow Import Row", line, ["import_batch", "transfer_id", "source"], as_dict=True
        )
        match = frappe.new_doc(MATCH_DOCTYPE)
        match.update(
            {
                "import_row": line,
                "import_batch": staged.import_batch,
                "transfer_id": staged.transfer_id,
                "source": staged.source,
                "target_doctype": "Project Payments",
                "target_name": f"TEST-PAY-{frappe.generate_hash(length=10)}",
                "target_amount": 4250.0,
                "match_kind": "Settled",
                "match_basis": "Manual",
                **passed,
            }
        )
        match.flags.ignore_links = True  # the payment is made up; the line is real
        match.insert(ignore_permissions=True)
        return match

    def _stored_identity(self, match) -> str | None:
        return frappe.db.get_value(MATCH_DOCTYPE, match.name, "line_identity")

    def test_two_copies_of_one_bank_line_get_one_identity_and_a_different_line_another(self):
        copy_one, copy_two, other_line = self._line("A"), self._line("A"), self._line("B")

        identity = self._stored_identity(self._match_on(copy_one))

        self.assertTrue(identity)
        self.assertEqual(self._stored_identity(self._match_on(copy_two)), identity)
        self.assertNotEqual(self._stored_identity(self._match_on(other_line)), identity)

    def test_a_source_that_keys_on_the_txn_id_gets_none(self):
        others = [source for source in SUPPORTED_SOURCES if source not in WIDE_IDENTITY_SOURCES]
        self.assertTrue(others)
        for source in others:
            with self.subTest(source):
                self.assertFalse(self._stored_identity(self._match_on(self._line("A", source))))

    def test_a_writer_cannot_choose_it(self):
        own = self._stored_identity(self._match_on(self._line("A")))

        self.assertEqual(self._stored_identity(self._match_on(self._line("A"), line_identity="CHOSEN")), own)
        self.assertFalse(
            self._stored_identity(self._match_on(self._line("A", "Cashfree"), line_identity="CHOSEN"))
        )

    def test_a_passbook_row_on_a_line_that_cannot_be_read_is_refused(self):
        """With no identity it would be held by its Txn Id alone, and an identity-keyed row of the same bank
        payment would not meet it in the index."""
        match = frappe.new_doc(MATCH_DOCTYPE)
        match.update(
            {
                "import_row": f"TESTGONE-{self.token}",
                "import_batch": stage_batch(),
                "transfer_id": f"TESTS{self.token}",
                "source": ICICI,
                "target_doctype": "Project Payments",
                "target_name": f"TEST-PAY-{frappe.generate_hash(length=10)}",
                "target_amount": 4250.0,
                "match_kind": "Settled",
                "match_basis": "Manual",
            }
        )
        match.flags.ignore_links = True

        with self.assertRaisesRegex(frappe.ValidationError, f"TESTGONE-{self.token}"):
            match.insert(ignore_permissions=True)

    def test_a_line_whose_txn_id_is_held_by_a_row_with_no_identity_is_held_by_its_txn_id_too(self):
        line = self._line("A")
        frappe.db.sql(
            """INSERT INTO "tabOutflow Row Match"
               (name, import_row, transfer_id, line_identity, target_doctype, target_name, match_kind,
                created_by_import, source, creation, modified)
               VALUES (%s, %s, %s, NULL, 'Non Project Expenses', %s, 'Settled', 1, %s, NOW(), NOW())""",
            (
                frappe.generate_hash(length=12),
                f"TESTGONE-{self.token}",
                f"TESTS{self.token}",
                f"TESTNPE-{frappe.generate_hash(length=10)}",
                ICICI,
            ),
        )

        self.assertFalse(self._stored_identity(self._match_on(line)))

    def test_a_record_that_created_its_target_must_name_its_source(self):
        """The one-Expense index picks a record's key by its source. With none, a passbook line's record would
        store no identity and be keyed on its Txn Id."""
        created = {"created_by_import": 1, "target_doctype": "Non Project Expenses"}
        self.assertTrue(self._stored_identity(self._match_on(self._line("A"), **created)))

        with self.assertRaises(frappe.ValidationError):
            self._match_on(self._line("B"), source=None, **created)

    def test_it_is_frozen_after_insert(self):
        match = self._match_on(self._line("A"))

        match.line_identity = "CHANGED"

        with self.assertRaises(frappe.ValidationError):
            match.save(ignore_permissions=True)
