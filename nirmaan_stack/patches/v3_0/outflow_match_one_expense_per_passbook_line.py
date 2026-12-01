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

THE BACKFILL. `line_identity` is new; every match row written before it is blank. Each row of a bank passbook
line is filled from its line (`import_created_expense.line_identity_of`, the function the match record's
`validate` calls on insert). ROW BY ROW IN PYTHON, because the value is a digest of five fields that
`duplicates.identity_key` defines, and a second copy of that in SQL could drift from it. RAW SQL, and no hook is
skipped that matters: the value is a snapshot of what the line already says, so there is nothing to recompute;
nothing reads it but the index; and the controller's freeze (`validate`) would refuse a document save that set
it. A row whose line no longer exists has nothing to be filled from, and stays blank.

WHY DROP AND REBUILD. The controller builds the index with `CREATE UNIQUE INDEX IF NOT EXISTS`, which matches by
NAME: on a database that already has the index keyed on the Txn Id it is a no-op. So this patch drops it and
builds it again from the controller (`ensure_one_import_created_expense_per_transfer`, the one owner of its
shape). The name is kept: a refusal is recognised by it.

REFUSE, NEVER HEAL, as `v3_0.outflow_match_one_expense_per_cashbook_txn` does. A row the index covers that has no
`source`, or is a bank passbook's and still has no `line_identity`, would be keyed on its Txn Id, and a copy of
the same bank line keyed on its identity would pass it. The match record's `validate` inserts no such row, so on
a database this patch has passed the index alone is the rule. A key already Settled to two Expenses is money
booked twice, and which one to keep is an accountant's decision (Unreconcile the wrong one). Both checks run
after the backfill and before the drop, so a refusal leaves the old index standing, and the patch runner rolls
the backfill back. The new key only splits a Txn Id's rows further, so a database whose index was keyed on the
Txn Id cannot hold one twice. Measured on dev data 2026-11-28 (backup of 2026-11-17): 0 such rows, 0 such keys.
Read on production 2026-11-28: 0 match rows with no source, 0 ICICI match rows whose line is gone.

SAFE TO RUN AGAIN: a row that has its identity is left alone, and the index is built from the same text.
No commit: the patch runner commits after `execute`.
"""

import frappe

from nirmaan_stack.nirmaan_stack.doctype.outflow_row_match.outflow_row_match import (
    IMPORT_CREATED_EXPENSE_INDEX,
    IMPORT_CREATED_EXPENSE_PREDICATE,
    ensure_one_import_created_expense_per_transfer,
    transfers_with_two_import_created_expenses,
)
from nirmaan_stack.services.outflow_import.duplicates import WIDE_IDENTITY_SOURCES
from nirmaan_stack.services.outflow_import.import_created_expense import line_identity_of

_PASSBOOKS = {"sources": tuple(sorted(WIDE_IDENTITY_SOURCES))}


def execute():
    # `[post_model_sync]`: the schema sync has already added `Outflow Row Match.line_identity`.
    # RAW SQL, NO HOOK SKIPPED THAT MATTERS: a snapshot worked out from the line, nothing to recompute (THE BACKFILL).
    _backfill_line_identity()
    unkeyed = _rows_the_index_cannot_key()
    if unkeyed:
        frappe.throw(
            f"Cannot rebuild the one-Expense index: {len(unkeyed)} match record(s) hold a created Expense and "
            f"cannot be keyed: {'; '.join(unkeyed)}. Set a missing source from the record's line or batch. "
            "Restore a line that is gone, or stamp its record Reversed once an accountant has decided whether "
            "its Expense stays. Then run the migration again.",
            title="Match records the index cannot key",
        )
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
    is left alone, and so is a row whose line no longer exists."""
    blank = frappe.db.sql(
        """SELECT m.name, m.source, m.import_row FROM "tabOutflow Row Match" AS m
           JOIN "tabOutflow Import Row" AS r ON r.name = m.import_row
           WHERE m.source IN %(sources)s AND COALESCE(m.line_identity, '') = ''""",
        _PASSBOOKS,
    )
    for name, source, import_row in blank:
        frappe.db.sql(
            """UPDATE "tabOutflow Row Match" SET line_identity = %s WHERE name = %s""",
            (line_identity_of(source, import_row), name),
        )


def _rows_the_index_cannot_key() -> list[str]:
    """The rows the index covers that have no `source`, or are a bank passbook's and have no `line_identity`
    after the backfill. Each is told as a person can find it, with what it lacks."""
    rows = frappe.db.sql(
        f"""SELECT name, transfer_id, import_row, target_doctype, target_name,
                  CASE WHEN COALESCE(source, '') = '' THEN 'no source' ELSE 'its line is gone' END
           FROM "tabOutflow Row Match"
           WHERE {IMPORT_CREATED_EXPENSE_PREDICATE}
             AND (COALESCE(source, '') = '' OR (source IN %(sources)s AND COALESCE(line_identity, '') = ''))
           ORDER BY name""",
        _PASSBOOKS,
    )
    return [
        f"{name} ({lacks}: Txn Id {transfer_id}, line {line}, {doctype} {expense})"
        for name, transfer_id, line, doctype, expense, lacks in rows
    ]
