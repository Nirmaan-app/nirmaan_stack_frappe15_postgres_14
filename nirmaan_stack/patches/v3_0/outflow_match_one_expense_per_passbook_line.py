# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# See license.txt

"""Key the one-Expense index on the LINE for a bank passbook, so two lines that share a Txn Id each take an Expense.

WHAT CHANGES. `ofm_match_import_created_expense_unique` held one Settled Expense match row per Txn Id on every
source. An ICICI statement prints one Tran. Id on two different lines, and the upload keeps both
(`duplicates.WIDE_IDENTITY_SOURCES`), so a hand Create on the second line was refused as "Already imported".
On such a source the index now holds one row per line (`import_row`): each line takes its own created Expense,
and one line still never takes two. The rows the index covers, and every other source's key (the Txn Id), are
as before.

WHY DROP AND REBUILD. The controller builds the index with `CREATE UNIQUE INDEX IF NOT EXISTS`, which matches by
NAME: on a database that already has the index keyed on the Txn Id it is a no-op. So this patch drops it and
builds it again from the controller (`ensure_one_import_created_expense_per_transfer`, the one owner of its
shape). The name is kept: a refusal is recognised by it.

REFUSE, NEVER HEAL, as `v3_0.outflow_match_one_expense_per_cashbook_txn` does. A key already Settled to two
Expenses is money booked twice, and which one to keep is an accountant's decision (Unreconcile the wrong one).
The check runs first, so a refusal leaves the old index standing. Measured on dev data 2026-11-27 (backup of
2026-11-17): 0 such keys.

NO ROW IS WRITTEN, so no hook is skipped. No commit: the patch runner commits after `execute`.
"""

import frappe

from nirmaan_stack.nirmaan_stack.doctype.outflow_row_match.outflow_row_match import (
    IMPORT_CREATED_EXPENSE_INDEX,
    ensure_one_import_created_expense_per_transfer,
    transfers_with_two_import_created_expenses,
)


def execute():
    duplicated = transfers_with_two_import_created_expenses()
    if duplicated:
        frappe.throw(
            f"Cannot rebuild the one-Expense index: {len(duplicated)} key(s) are already Settled to two or more "
            f"Expenses (a Txn Id, or a bank statement line): {', '.join(duplicated)}. Unreconcile the wrong "
            "Expense of each, then run the migration again.",
            title="Duplicate expenses for one Txn Id",
        )
    frappe.db.sql(f'DROP INDEX IF EXISTS "{IMPORT_CREATED_EXPENSE_INDEX}"')
    ensure_one_import_created_expense_per_transfer()
