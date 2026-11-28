# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""One Expense per wallet Txn Id: the index's name, its rows, its key, and how a refusal by it is recognised
(spec #1585 C, #1588; a Cashbook Link joined it at #1601).

The index itself is built by its owner, `outflow_row_match.ensure_one_import_created_expense_per_transfer`
(the controller's `on_doctype_update`, and the patches `v3_0.outflow_match_one_created_expense_per_transfer`,
`v3_0.outflow_match_one_expense_per_cashbook_txn`, which widened it, and
`v3_0.outflow_match_one_expense_per_passbook_line`, which keyed a bank passbook on the line's identity). This
module holds what the import's writers read about it: the Cashbook job (`cashbook._write_failed`) and a hand
Create (`expenses.create_expense`) turn a refusal into "Already imported", and a hand Link of a Cashbook line
(`expenses.refuse_link_of_a_held_txn_id`) into a sentence; each names the holder. It also works out the line
identity a match row stores (`line_identity_to_store`, called by the match record's `validate`).

⚠️ THE NAMES SAY "IMPORT-CREATED" AND PREDATE #1601. Since then the index also holds a Cashbook line's Link. The
index's name is how a refusal is recognised, and an append-only patch imports these functions from the controller,
so neither was renamed.
"""

from __future__ import annotations

import frappe
from frappe.utils import getdate

from nirmaan_stack.services.outflow_import.concurrency import is_unique_refusal_by_index
from nirmaan_stack.services.outflow_import.duplicates import WIDE_IDENTITY_SOURCES, identity_key, row_identity
from nirmaan_stack.services.outflow_import.normalize import normalize_amount

__all__ = [
    "IMPORT_CREATED_EXPENSE_INDEX",
    "IMPORT_CREATED_EXPENSE_KEY",
    "IMPORT_CREATED_EXPENSE_PREDICATE",
    "import_created_expense_holding",
    "import_created_expense_key",
    "is_import_created_expense_refusal",
    "line_identity_of",
    "line_identity_to_store",
    "transfers_with_two_import_created_expenses",
]

# ⚠️ THE NAME IS HOW A REFUSAL IS RECOGNISED (`is_import_created_expense_refusal`). Renaming the index
# without renaming this would turn every "Already imported" into a raw database error.
IMPORT_CREATED_EXPENSE_INDEX = "ofm_match_import_created_expense_unique"
# The rows that count as a Txn Id's one Expense: a Settled Expense match row that the import CREATED (any
# source, #1588), or ANY Settled Expense match row of a Cashbook line -- a Link too (#1601). A wallet Txn Id is one
# spend, so whatever records it -- the job, a hand Create, a hand Link -- is its Expense. Other sources keep
# #1588's reach exactly: a bank transfer may still be Linked to several existing Expenses.
# ⚠️ `source` IS `Outflow Row Match.source`, a snapshot every writer of a match row sets from its line.
IMPORT_CREATED_EXPENSE_PREDICATE = """match_kind = 'Settled'
           AND target_doctype IN ('Project Expenses', 'Non Project Expenses')
           AND (created_by_import = 1 OR source = 'Cashbook')"""
# What the index holds ONE of: the Txn Id, except on a source whose statement prints one Txn Id on several
# different lines (`duplicates.WIDE_IDENTITY_SOURCES`, a bank passbook). There the key is the LINE'S IDENTITY
# (`Outflow Row Match.line_identity`, from `line_identity_of`): what the bank printed, not the staged row. Two
# different lines of one Txn Id each take their own created Expense, and one bank line takes one however many
# batches staged a copy of it.
# ⚠️ A BLANK `line_identity` FALLS BACK TO THE TXN ID, the rule every other source has. A unique index never
# compares a NULL key, so without the fallback a match row with no identity would be held by nothing. The index
# alone holds such a row only against other rows keyed on the same Txn Id, never against an identity-keyed row of
# that Txn Id, which may be the same bank payment. So the match record's `validate` keeps the rule whole on every
# insert (`line_identity_to_store`): a passbook row on a line it cannot read is refused, and a line whose Txn Id
# an identity-less row already holds stores no identity either, so the index refuses its Expense on the Txn Id.
# The rows with none are the patch's rows whose line was gone; under the Txn Id key they were built from, each is
# its Txn Id's only row. A raw-SQL writer runs no `validate` and must apply this rule itself.
# ⚠️ THE INDEX IS BUILT FROM THIS TEXT, and `CREATE INDEX IF NOT EXISTS` matches by name. A source added to
# `WIDE_IDENTITY_SOURCES` changes the key only after a patch fills `line_identity` on that source's match rows
# and drops and rebuilds the index (`v3_0.outflow_match_one_expense_per_passbook_line` is the model).
_LINE_KEYED_SOURCES = ", ".join(f"'{source}'" for source in sorted(WIDE_IDENTITY_SOURCES))
IMPORT_CREATED_EXPENSE_KEY = (
    f"(CASE WHEN source IN ({_LINE_KEYED_SOURCES}) THEN COALESCE(NULLIF(line_identity, ''), transfer_id)"
    " ELSE transfer_id END)"
)

_ROW_DOCTYPE = "Outflow Import Row"


def line_identity_of(source: str | None, line: str) -> str | None:
    """`Outflow Row Match.line_identity` for a match row of `source` on stored line `line` (its name): the
    upload's own identity of that line (`duplicates.row_identity`: Txn Id, amount, date, direction, remarks) as
    `duplicates.identity_key`. Two copies of one bank line staged in two batches give the same value; two
    different lines that share a Txn Id do not. `None` for a source outside `WIDE_IDENTITY_SOURCES`, and for a
    line that does not exist.

    What the line says, nothing more: the value a match row stores is `line_identity_to_store`, which the match
    record's `validate` calls on insert; it is frozen after that. The patch
    `v3_0.outflow_match_one_expense_per_passbook_line` filled the rows written before the field from this."""
    if source not in WIDE_IDENTITY_SOURCES:
        return None
    stored = frappe.db.get_value(
        _ROW_DOCTYPE, line, ["transfer_id", "amount", "added_on", "direction", "remarks"], as_dict=True
    )
    if not stored:
        return None
    return identity_key(
        row_identity(
            stored.transfer_id or "",
            normalize_amount(stored.amount),
            getdate(stored.added_on) if stored.added_on else None,
            source=source,
            direction=stored.direction or "",
            remarks=stored.remarks or "",
        )
    )


def line_identity_to_store(source: str | None, line: str, transfer_id: str) -> str | None:
    """`Outflow Row Match.line_identity` for a new match row of `source` on line `line` (its name) with this Txn
    Id: the line's identity (`line_identity_of`) on a source in `WIDE_IDENTITY_SOURCES`, `None` elsewhere.

    ALSO `None` WHEN THE TXN ID IS HELD BY A ROW WITH NO IDENTITY (see `IMPORT_CREATED_EXPENSE_KEY`). That row
    holds the Txn Id itself, so this one is keyed on the Txn Id too, and the index refuses it a second created
    Expense of what may be the same bank payment. Every such row is old (nothing below writes one), so reading it
    here races with nothing.

    ⚠️ REFUSES A LINE OF SUCH A SOURCE THAT CANNOT BE READ. Stored with no identity, its row would hold its Txn Id
    against rows keyed on the Txn Id only, and an identity-keyed row of the same payment would pass it."""
    if source not in WIDE_IDENTITY_SOURCES:
        return None
    identity = line_identity_of(source, line)
    if not identity:
        frappe.throw(
            f"Line {line} cannot be read, so its match record cannot hold its bank payment. "
            "Nothing was written.",
            title="Line not found",
        )
    return None if _txn_id_held_with_no_line_identity(transfer_id) else identity


def _txn_id_held_with_no_line_identity(transfer_id: str) -> bool:
    """True when a row the index covers, of a `WIDE_IDENTITY_SOURCES` source, holds this Txn Id with no
    `line_identity`."""
    return bool(
        frappe.db.sql(
            f"""SELECT 1 FROM "tabOutflow Row Match"
               WHERE transfer_id = %s AND source IN ({_LINE_KEYED_SOURCES})
                 AND COALESCE(line_identity, '') = '' AND {IMPORT_CREATED_EXPENSE_PREDICATE}
               LIMIT 1""",
            (transfer_id,),
        )
    )


def import_created_expense_key(source: str | None, line: str, transfer_id: str) -> str:
    """`IMPORT_CREATED_EXPENSE_KEY` of the match row a line of `source` writes: the `line_identity` it stores
    (`line_identity_to_store`), else its Txn Id. `line` is the line's name."""
    return line_identity_to_store(source, line, transfer_id) or transfer_id


def transfers_with_two_import_created_expenses() -> list[str]:
    """What already holds more than one row the index would cover -- what stops it being built. Each is told as
    a person can find it: `<Txn Id> (lines <line>, <line>)`, the lines being the ones Settled under one key
    (every row of a key carries one Txn Id). On a `WIDE_IDENTITY_SOURCES` source those lines are the copies of
    ONE bank line."""
    held_twice = frappe.db.sql(
        f"""SELECT MIN(transfer_id), STRING_AGG(import_row, ', ' ORDER BY import_row)
           FROM "tabOutflow Row Match"
           WHERE {IMPORT_CREATED_EXPENSE_PREDICATE}
           GROUP BY {IMPORT_CREATED_EXPENSE_KEY} HAVING COUNT(*) > 1
           ORDER BY 1, 2"""
    )
    return [f"{transfer_id} (lines {lines})" if lines else transfer_id for transfer_id, lines in held_twice]


def import_created_expense_holding(key: str):
    """The Expense that holds this key -- created by the import, or a Cashbook line's Link (#1601) -- and its
    batch (`target_doctype`, `target_name`, `import_batch`), or `None`. `key` is the refused line's
    `import_created_expense_key`: its Txn Id on every source that keys on one (the Cashbook job and a Cashbook
    line's Link pass theirs as it is), its line identity on a bank passbook. So the Expense named is the one
    that holds THIS bank payment -- created from another batch's copy of the line, or by a Create of the same
    line that got in first -- never one of a different line that shares the Txn Id.

    ⚠️ READ IT AFTER A FULL ROLLBACK of the refused write. Inside that transaction's snapshot the other
    Expense is invisible -- the refusal itself is the only sign of it."""
    rows = frappe.db.sql(
        f"""SELECT target_doctype, target_name, import_batch FROM "tabOutflow Row Match"
           WHERE {IMPORT_CREATED_EXPENSE_KEY} = %s AND {IMPORT_CREATED_EXPENSE_PREDICATE}
           LIMIT 1""",
        (key,),
        as_dict=True,
    )
    return rows[0] if rows else None


def is_import_created_expense_refusal(exc: BaseException) -> bool:
    """True only for a write refused by `IMPORT_CREATED_EXPENSE_INDEX` -- recognised by the index's NAME, so
    no other database error (another unique key, a deadlock, a lost race) is ever relabelled "Already
    imported"."""
    return is_unique_refusal_by_index(exc, IMPORT_CREATED_EXPENSE_INDEX)
