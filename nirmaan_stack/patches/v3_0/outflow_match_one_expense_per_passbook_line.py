# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# See license.txt

"""Key the one-Expense index on the LINE'S IDENTITY for a bank passbook, so two lines that share a Txn Id each
take an Expense and one bank line staged in two batches still takes one.

WHAT CHANGES. `ofm_match_import_created_expense_unique` held one Settled Expense match row per Txn Id on every
source. An ICICI statement prints one Tran. Id on two different lines, and the upload keeps both
(`duplicates.WIDE_IDENTITY_SOURCES`), so a hand Create on the second line was refused as "Already imported".
On such a source the index now holds one row per line identity (`Outflow Row Match.line_identity`: Txn Id,
amount, date, direction and remarks, what the upload tells lines apart by). Each different line takes its own
created Expense. Two copies of one bank line, staged by two statements that overlap, share an identity and so
take one between them. The rows the index covers, and every other source's key (the Txn Id), are as before.

THE BACKFILL. `line_identity` is new; every match row written before it is blank, and a blank one is held by
its Txn Id. Each row of a bank passbook line is filled from its line (`import_created_expense.line_identity_of`,
the function the match record's `validate` calls on insert). ROW BY ROW IN PYTHON, because the value is a
digest of five fields that `duplicates.identity_key` defines, and a second copy of that in SQL could drift from
it. RAW SQL, and no hook is skipped that matters: the value is a snapshot of what the line already says, so
there is nothing to recompute; nothing reads it but the index; and the controller's freeze (`validate`) would
refuse a document save that set it. A row whose line no longer exists stays blank, on the Txn Id rule, and holds its whole Txn Id: under the
old key it was its Txn Id's only row, and a later line of that Txn Id stores no identity either
(`import_created_expense.line_identity_to_store`).

WHY DROP AND REBUILD. The controller builds the index with `CREATE UNIQUE INDEX IF NOT EXISTS`, which matches by
NAME: on a database that already has the index keyed on the Txn Id it is a no-op. So this patch drops it and
builds it again from the controller (`ensure_one_import_created_expense_per_transfer`, the one owner of its
shape). The name is kept: a refusal is recognised by it.

REFUSE, NEVER HEAL, as `v3_0.outflow_match_one_expense_per_cashbook_txn` does. A key already Settled to two
Expenses is money booked twice, and which one to keep is an accountant's decision (Unreconcile the wrong one).
The check runs after the backfill and before the drop, so a refusal leaves the old index standing, and the
patch runner rolls the backfill back. The new key only splits a Txn Id's rows further, so a database whose
index was keyed on the Txn Id cannot hold one twice. Measured on dev data 2026-11-28 (backup of 2026-11-17):
0 such keys.

SAFE TO RUN AGAIN: a row that has its identity is left alone, and the index is built from the same text.
No commit: the patch runner commits after `execute`.
"""

import frappe

from nirmaan_stack.nirmaan_stack.doctype.outflow_row_match.outflow_row_match import (
    IMPORT_CREATED_EXPENSE_INDEX,
    ensure_one_import_created_expense_per_transfer,
    transfers_with_two_import_created_expenses,
)
from nirmaan_stack.services.outflow_import.duplicates import WIDE_IDENTITY_SOURCES
from nirmaan_stack.services.outflow_import.import_created_expense import line_identity_of


def execute():
    # `[post_model_sync]`: the schema sync has already added `Outflow Row Match.line_identity`.
    # RAW SQL, NO HOOK SKIPPED THAT MATTERS: a snapshot worked out from the line, nothing to recompute (THE BACKFILL).
    _backfill_line_identity()
    duplicated = transfers_with_two_import_created_expenses()
    if duplicated:
        frappe.throw(
            f"Cannot rebuild the one-Expense index: {len(duplicated)} Txn Id(s) are already Settled to two or "
            f"more Expenses (on a bank statement: one bank line, staged more than once): "
            f"{'; '.join(duplicated)}. Unreconcile the wrong Expense of each, then run the migration again.",
            title="Duplicate expenses for one Txn Id",
        )
    frappe.db.sql(f'DROP INDEX IF EXISTS "{IMPORT_CREATED_EXPENSE_INDEX}"')
    ensure_one_import_created_expense_per_transfer()


def _backfill_line_identity():
    """Every match row of a bank passbook line that has no `line_identity` gets its line's. A row that has one
    is left alone."""
    blank = frappe.db.sql(
        """SELECT name, source, import_row FROM "tabOutflow Row Match"
           WHERE source IN %(sources)s AND COALESCE(line_identity, '') = ''""",
        {"sources": tuple(sorted(WIDE_IDENTITY_SOURCES))},
    )
    for name, source, import_row in blank:
        identity = line_identity_of(source, import_row)
        if identity:
            frappe.db.sql(
                """UPDATE "tabOutflow Row Match" SET line_identity = %s WHERE name = %s""", (identity, name)
            )
