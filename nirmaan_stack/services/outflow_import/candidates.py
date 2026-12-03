# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""Candidate retrieval for the outflow matcher (Bulk Import Outflow, slice S2).

THE ONLY MODULE IN THIS PACKAGE THAT TOUCHES THE DATABASE, and it READS ONLY. It exists so that
`matcher.py` can stay pure: this file turns rows into the plain value objects the matcher consumes,
and the matcher never learns where they came from. Nothing here may write, and nothing here may
import from `api/` -- api -> service is the one legal direction.

WHY THE LOOKUPS ARE SHAPED THIS WAY

Pass A cannot be a Python-side scan. The strong key is a NORMALISED reference comparison, and 226
live `Project Payments.utr` values are whitespace-padded, so `utr = %s` misses them. The comparison
is therefore pushed into SQL as `upper(btrim(utr))`, which matches exactly what
`normalize_reference` computes on the other side. Loading all 7,421 Paid payments to filter in
Python would work but would scale with the ledger rather than with the batch.

⚠️ THE TWO REFERENCE QUERIES ARE SEPARATE ON PURPOSE, AND MUST STAY SEPARATE (owner, slice V1).
They look almost identical and they mean opposite things:

    load_payments_by_reference        -> APPROVED payments. These are SETTLE CANDIDATES. A row that
                                         matches one is offered to a reviewer to confirm.
    load_paid_payments_by_reference   -> PAID payments. These are a DUPLICATE GUARD. A row that
                                         matches one is SKIPPED, never offered.

`load_paid_expenses_by_reference` (#1256) is the expense half of the second one: a DUPLICATE GUARD
over Paid Project / Non Project Expenses, whole-string exact on `payment_ref`, read by the GATEWAY
path only (`review._paid_duplicate_pools`).

`load_recorded_by_contains` (#1257) is the THIRD duplicate guard and the only one that is not
whole-string exact: the ICICI contains-guard's pool, across all four ledgers by direction. Its rules
live in the pure `contains_guard`; this module only fetches what could hit.

Merging them into one status-agnostic query -- which is exactly what v2 did, deliberately, to
report money that left before approval completed -- would make an already-Paid payment look like a
settle candidate and let the same money be recorded twice. v3 removed the finding that justified
the merge (`Control exception` is retired; a `Requested` or `CEO Pending` payment is now simply
`Unmatched`, owner ruling), so nothing is lost by keeping them apart and a great deal is risked by
joining them.

WHAT ELSE CHANGED AT V1: every pool here is now `Approved` only, on all three ledgers, sourced from
`ledgers.SETTLEABLE_STATUSES` rather than from a local copy. `settle.py` reads the same map, so the
screen can never offer a record the write path would refuse, or the reverse.

⚠️ POSTGRES: table names are double-quoted, and Frappe converts a list parameter to a tuple, so an
`IN` clause is built with explicit placeholders rather than `= ANY(%s)` (which fails with
"op ANY/ALL (array) requires array on right side").
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Sequence

import frappe
from frappe.utils import getdate

from nirmaan_stack.services.outflow_import.allocation import MATCH_SETTLED
from nirmaan_stack.services.outflow_import.amounts import tolerance_bounds
from nirmaan_stack.services.outflow_import.contains_guard import (
    BASIS_DOCTYPE_KEY,
    BASIS_NAME_KEY,
    MIN_TOKEN_LENGTH,
    RecordClaim,
    ledgers_for_direction,
    line_surface,
)
from nirmaan_stack.services.outflow_import.expense_links import linked_totals_join
from nirmaan_stack.services.outflow_import.duplicates import (
    RowIdentity,
    PriorSighting,
    find_prior_sightings,
    identity_wide_fields,
    index_prior_sightings,
    row_identity,
    row_identity_of,
)
from nirmaan_stack.services.outflow_import.ledgers import (
    INFLOW_DOCTYPE,
    NON_PROJECT_EXPENSE_DOCTYPE,
    NON_PROJECT_INFLOW_DOCTYPE,
    PAID,
    PAYMENT_DOCTYPE,
    PROJECT_EXPENSE_DOCTYPE,
    RECONCILIATION_PENDING,
    VENDOR_REFUND_DOCTYPE,
    decided_on_sql,
    settleable_statuses,
)
from nirmaan_stack.services.outflow_import.matcher import TargetRef, VendorIndex, VendorRef, build_vendor_index
from nirmaan_stack.services.outflow_import.normalize import normalize_amount, normalize_reference
# ⚠️ THE BANK'S OWN VOCABULARY FOR "this transfer's story is over", bound into the duplicate lookup
# rather than spelled a second time. See `find_earlier_sightings_for_rows`. `parser` imports only
# `duplicates` and `normalize`, so this direction adds no cycle.
from nirmaan_stack.services.outflow_import.parser import BANK_TERMINAL_STATUSES, is_terminal_status
from nirmaan_stack.services.outflow_import.project_match import ProjectIndex, build_project_index
from nirmaan_stack.services.outflow_import.status import ROW_SKIPPED
from nirmaan_stack.services.payees.vendor_account import vendor_accounts
from nirmaan_stack.services.vendor_refunds import RECEIVED as VENDOR_REFUND_RECEIVED
from nirmaan_stack.services.vendor_types import EXPENSE_VENDOR

__all__ = [
    "load_vendor_index",
    "load_project_index",
    "load_payments_by_reference",
    "load_paid_payments_by_reference",
    "load_paid_expenses_by_reference",
    "load_recorded_by_contains",
    "load_record_claims",
    "ContainsLedger",
    "CONTAINS_LEDGERS",
    "load_payments_by_amount",
    "load_expense_targets",
    # ⚠️ RENAMED FROM `find_earlier_batches_for_transfers` AT SLICE D3. It takes ROWS now, because
    # duplicate identity is `(transfer_id, amount, date)` and a list of ids can no longer express
    # the question. The old name is deliberately not kept as an alias -- see the function.
    "find_earlier_sightings_for_rows",
    "prior_import_sightings",
    "amount_window_sql",
    "PAYMENT_DOCTYPE",
    "PROJECT_EXPENSE_DOCTYPE",
    "NON_PROJECT_EXPENSE_DOCTYPE",
]

# Re-exported so existing callers keep importing the doctype names from here; `ledgers.py` owns
# them now. The settleable-status lists that used to sit beside them are GONE from this module --
# there is one map, in `ledgers.SETTLEABLE_STATUSES`, and both this file and `settle.py` read it.
_PAYMENT_STATUSES = settleable_statuses(PAYMENT_DOCTYPE)
_PROJECT_EXPENSE_STATUSES = settleable_statuses(PROJECT_EXPENSE_DOCTYPE)
_NON_PROJECT_EXPENSE_STATUSES = settleable_statuses(NON_PROJECT_EXPENSE_DOCTYPE)

# The M4 nearest-date input, selected under one alias on every ledger so the target builders read
# one key. The EXPRESSIONS live in `ledgers.DECIDED_ON_SQL` -- see the warning there about why this
# value may be matched on but must never be displayed as an approval.
_PAYMENT_DECIDED_ON = f"{decided_on_sql(PAYMENT_DOCTYPE)} AS decided_on"
_PROJECT_EXPENSE_DECIDED_ON = f"{decided_on_sql(PROJECT_EXPENSE_DOCTYPE)} AS decided_on"
_NON_PROJECT_EXPENSE_DECIDED_ON = f"{decided_on_sql(NON_PROJECT_EXPENSE_DOCTYPE)} AS decided_on"

# What `_payment_target` reads, for both payment pools. `pay_to_account_number` and `pay_to_ifsc` are
# the payment's own copy of the account it was raised to, which tier 1 compares with the line (#1440).
_PAYMENT_COLUMNS = (
    "name, amount, status, vendor, utr, payment_date, project, document_type, document_name, "
    f"pay_to_account_number, pay_to_ifsc, {_PAYMENT_DECIDED_ON}"
)


def amount_window_sql(column: str, amounts: Sequence[Decimal]) -> tuple[str, list]:
    """A SQL predicate matching `column` against any of `amounts` WITHIN THE TOLERANCE.

    Replaces `column IN (...)`, which was exact and therefore matched almost nothing: 31.4% of
    payments carry paise while the bank sends whole rupees. The bounds come from
    `amounts.tolerance_bounds`, so the number lives in one place even though the comparison happens
    in the database and cannot call `amounts_match`.

    Returns `("(col BETWEEN %s AND %s OR col BETWEEN %s AND %s ...)", params)`. OR-ed BETWEENs
    rather than one wide `MIN(lows) .. MAX(highs)` span: a batch spanning Rs 5,000 to Rs 5,00,000
    would otherwise sweep the entire ledger into the pool and let the in-memory pass do the real
    work, which is the shape that scales with the ledger instead of the batch.
    """
    if not amounts:
        return "1=0", []
    clauses, params = [], []
    for amount in amounts:
        low, high = tolerance_bounds(amount)
        clauses.append(f"{column} BETWEEN %s AND %s")
        params.extend([float(low), float(high)])
    return "(" + " OR ".join(clauses) + ")", params


def load_vendor_index() -> VendorIndex:
    """Build the vendor index once per batch. ~1,077 rows; normalising per row would be 50x this.

    A vendor's account, IFSC and holder name are its CURRENT Payee's
    (`payees.vendor_account.vendor_accounts`, #1427, ADR-0033). Tier 1 reads them only for a payment
    with no pay-to copy of its own (#1440): there a Payee shared by several vendors admits a payment
    of any of them. A payment with a copy is matched on that copy, so a line paid to a vendor's
    previous account still reaches the payment raised to it. Refund suggestions read this index too.
    No vendor bank field is read. A vendor with no Payee is still indexed, by name only.

    Expense Vendors are left out (spec #1812): a wallet or card shop is never suggested for a bank
    line. A promoted one (its type changed) is indexed again from the next batch.
    """
    rows = frappe.db.sql(
        'SELECT name, vendor_name FROM "tabVendors" WHERE vendor_type IS DISTINCT FROM %s',
        (EXPENSE_VENDOR,),
        as_dict=True,
    )
    accounts = vendor_accounts()
    vendors = []
    for r in rows:
        account = accounts.get(r["name"], {})
        vendors.append(
            VendorRef(
                name=r["name"],
                vendor_name=r.get("vendor_name") or "",
                account_name=account.get("account_name") or "",
                account_number=account.get("account_number") or "",
                ifsc=account.get("ifsc") or "",
            )
        )
    return build_vendor_index(vendors)


def load_project_index() -> ProjectIndex:
    """Build the tier 2 project index once per batch. ~194 rows.

    Same shape and the same reason as `load_vendor_index`: tokenising every project name for each of
    ~50 rows would be redundant work, and the index is a derived value rather than a cache.

    ⚠️ EVERY PROJECT IS LOADED, not just active or Won ones. The index's whole job is to decide which
    tokens are DISTINCTIVE, and that is a property of the full set of names -- filtering the list
    would make a word look unique that is not, which is the one way this rule produces a wrong
    answer rather than no answer.
    """
    rows = frappe.db.sql(
        """
        SELECT name, project_name
        FROM "tabProjects"
        """,
        as_dict=True,
    )
    return build_project_index([(r["name"], r.get("project_name") or "") for r in rows])


def load_project_aliases() -> tuple[tuple[str, str], ...]:
    """Active `(phrase, project_id)` pairs for `build_project_index(..., aliases=...)`.

    ⚠️ NOT WIRED INTO `load_project_index`, AND THAT IS THE POINT. Cashfree's tier 2 settles money
    against an approved record, and its remarks are system-generated and name a project in full --
    it has never needed an alias and must not silently acquire one, because widening what tier 2
    recognises widens what settles unattended. The Cashbook path passes these in explicitly.
    """
    rows = frappe.db.sql(
        """
        SELECT keyword, project
        FROM "tabOutflow Import Project Alias"
        WHERE active = 1 AND keyword IS NOT NULL AND project IS NOT NULL
        """,
        as_dict=True,
    )
    return tuple((r["keyword"], r["project"]) for r in rows)


def load_expense_rules() -> dict[str, tuple[tuple[str, str], ...]]:
    """Active keyword -> expense type rules, grouped by ledger and LONGEST KEYWORD FIRST.

    Returned as `{"Project": ((keyword, expense_type), ...), "Non Project": (...)}`. Both keys are
    always present, so a caller never has to guard on a ledger having no rules at all.

    ⚠️ THE ORDER IS THE RULE, not a presentation choice. "print" and "printout charges" can both
    sit in the table, and the more specific phrase has to be tried first or it can never win. The
    sort happens HERE rather than at the call site so there is one answer to "which rule applies",
    and the caller cannot accidentally iterate a dict in insertion order and get a different one.

    ⚠️ Keywords are lowercased here because that is the form they are matched in. The stored value
    keeps whatever case its author typed, which is what the editing screen shows back to them.
    """
    rows = frappe.db.sql(
        """
        SELECT keyword, ledger, expense_type
        FROM "tabOutflow Import Expense Rule"
        WHERE active = 1 AND keyword IS NOT NULL AND expense_type IS NOT NULL
        """,
        as_dict=True,
    )
    grouped: dict[str, list[tuple[str, str]]] = {"Project": [], "Non Project": []}
    for row in rows:
        if row["ledger"] in grouped:
            grouped[row["ledger"]].append(
                ((row["keyword"] or "").strip().lower(), row["expense_type"])
            )
    return {
        ledger: tuple(sorted(pairs, key=lambda pair: (-len(pair[0]), pair[0])))
        for ledger, pairs in grouped.items()
    }


def load_payments_by_reference(references: Sequence[str]) -> tuple[TargetRef, ...]:
    """Pass A, SETTLE CANDIDATES: APPROVED payments whose normalised UTR is one of these.

    ⚠️ v3 narrowed this to `Approved`. v2 returned every status on purpose, so that a transfer
    against a payment nobody had approved could be reported as a `Control exception`. That status
    is retired -- such a row is now simply `Unmatched`, and nothing that cannot be settled is
    offered (owner ruling). Widening this back re-opens the door to settling an unapproved payment.

    For the already-Paid duplicate guard, use `load_paid_payments_by_reference`. It is a separate
    function for a reason; see the module docstring.
    """
    return _payments_by_reference(references, _PAYMENT_STATUSES)


def load_paid_payments_by_reference(references: Sequence[str]) -> tuple[TargetRef, ...]:
    """DUPLICATE GUARD, not a candidate pool: PAID payments already carrying one of these
    references.

    A hit means the transfer was recorded by hand before this statement was uploaded, which under
    owner ruling Q12 (mixed usage is normal) is the COMMON case, not an edge case. The row is
    Skipped with the record named, or -- if the amounts disagree -- Mismatched. Neither is a settle.

    ⚠️ Only PAID payments carry a reference at all: `utr` is written at fulfilment, so every
    non-Paid payment in the database has a blank one (measured: 0 of 133 across Approved, CEO
    Pending and Requested). The status filter is therefore belt-and-braces over a key that already
    cannot match anything unpaid -- and it stays, because it is the line that says out loud what
    this query is for.
    """
    return _payments_by_reference(references, (PAID,))


def _payments_by_reference(
    references: Sequence[str], statuses: Sequence[str]
) -> tuple[TargetRef, ...]:
    """Shared body for the two reference lookups. The STATUS FILTER is the whole difference, so it
    is a parameter rather than a branch -- a branch invites a third caller to pass no filter."""
    wanted = sorted({normalize_reference(r) for r in references if normalize_reference(r)})
    if not wanted or not statuses:
        return ()

    reference_ph = ", ".join(["%s"] * len(wanted))
    status_ph = ", ".join(["%s"] * len(statuses))
    rows = frappe.db.sql(
        f"""
        SELECT {_PAYMENT_COLUMNS}
        FROM "tabProject Payments"
        WHERE utr IS NOT NULL AND utr <> ''
          AND upper(btrim(utr)) IN ({reference_ph})
          AND status IN ({status_ph})
        """,
        (*wanted, *statuses),
        as_dict=True,
    )
    return tuple(_payment_target(r) for r in rows)


def load_paid_expenses_by_reference(references: Sequence[str]) -> tuple[TargetRef, ...]:
    """DUPLICATE GUARD, not a candidate pool: PAID Project / Non Project Expenses already carrying
    one of these references (#1256).

    The expense half of `load_paid_payments_by_reference`, for the same question: somebody booked
    this transfer as a Paid expense before the statement was uploaded. The row is Skipped with the
    expense named, or Mismatched when the amounts disagree -- decided by `status`, never here.

    ⚠️ WHOLE-STRING EXACT, owner ruling on #1252: the stored `payment_ref`, trimmed and upper-cased,
    must EQUAL a normalised bank reference -- the same `upper(btrim(...)) IN` shape as the payment
    guard. A reference with words around the UTR (`610415565123 ICICI`) does NOT match. Tokenising,
    containment and a date window belong to the ICICI contains-guard only; widening THIS query to
    any of them would hand the gateway path a heuristic skip, which a duplicate guard may never make.

    ⚠️ `Paid` ONLY. An `Approved` expense is waiting to be paid -- it is a settle CANDIDATE
    (`load_expense_targets`), and treating it as a duplicate would skip the very row that pays it.

    ⚠️ NO AMOUNT PREDICATE, ON PURPOSE. A reference hit whose amount is off must still come back, so
    `status._failed_or_already_paid` can land the row `Mismatched` naming the expense rather than
    reporting found-nothing. The amount window is applied there, in pure code.

    `txn_date` carries `payment_date` and `description` the expense text: `status._described_record`
    names an expense by both, because its random-hash name means nothing to a person.
    """
    wanted = sorted({normalize_reference(r) for r in references if normalize_reference(r)})
    if not wanted:
        return ()

    reference_ph = ", ".join(["%s"] * len(wanted))
    out: list[TargetRef] = []
    for doctype in (PROJECT_EXPENSE_DOCTYPE, NON_PROJECT_EXPENSE_DOCTYPE):
        rows = frappe.db.sql(
            f"""
            SELECT name, amount, status, description, payment_ref, payment_date
            FROM "tab{doctype}"
            WHERE payment_ref IS NOT NULL AND payment_ref <> ''
              AND upper(btrim(payment_ref)) IN ({reference_ph})
              AND status = %s
            """,
            (*wanted, PAID),
            as_dict=True,
        )
        out.extend(
            TargetRef(
                doctype=doctype,
                name=r["name"],
                amount=normalize_amount(r.get("amount")),
                status=r.get("status") or "",
                reference=r.get("payment_ref") or "",
                txn_date=r.get("payment_date"),
                description=r.get("description") or "",
            )
            for r in rows
        )
    return tuple(out)


@dataclass(frozen=True)
class ContainsLedger:
    """Where one ledger's already-recorded references live, for `load_recorded_by_contains`.

    A value rather than four hand-written SELECTs, so the union is built one way for every ledger
    and a test can point one ledger at a scratch table (`table`) -- which is how the text-amount
    shape of `Project Inflows.amount` stays tested after the real column became numeric (#1255).
    """

    doctype: str
    table: str
    reference: str
    status: str | None
    """The ONE status a record must have to count as recorded money, or None for a book with no status
    (the two inflow books). `Paid` on the three settle ledgers; `Received` on Vendor Refunds (#1401)."""
    description: str | None = None
    part_linked: bool = False
    """Does this ledger also enter the guard PER LIVE SLIP while Reconciliation Pending? (ADR-0027 R3)

    True on the two expense ledgers, which a salary or reimbursement run settles with many bank
    lines. Such an expense contributes one candidate per live `Settled` slip -- that slip's own
    money, under that line's own narration -- instead of one candidate for the whole run. False
    everywhere else: a payment is settled by one line, and an inflow has no slips to read.
    """
    still_waiting: str | None = None
    """A SQL predicate on the ledger's own columns for a record that has the counting `status` yet is
    NOT recorded money: it is still waiting for its bank line. Only Vendor Refunds has one (#1403): a
    Received refund marked `no_bank_line`, which a late credit line is matched to, not skipped for."""


CONTAINS_LEDGERS: tuple[ContainsLedger, ...] = (
    ContainsLedger(PAYMENT_DOCTYPE, "tabProject Payments", "utr", status=PAID),
    ContainsLedger(
        PROJECT_EXPENSE_DOCTYPE, "tabProject Expenses", "payment_ref", status=PAID,
        description="description", part_linked=True,
    ),
    ContainsLedger(
        NON_PROJECT_EXPENSE_DOCTYPE, "tabNon Project Expenses", "payment_ref", status=PAID,
        description="description", part_linked=True,
    ),
    # Inflows have no status: every one counts (owner ruling on #1252).
    ContainsLedger(INFLOW_DOCTYPE, "tabProject Inflows", "utr", status=None),
    # #1268 (ADR-0016 A-D2): a credit's other book. Without it a receipt recorded as a Non Project
    # Inflow -- by hand, or by an earlier import -- is invisible, and the same money is recorded twice.
    ContainsLedger(NON_PROJECT_INFLOW_DOCTYPE, "tabNon Project Inflows", "utr", status=None),
    # The third credit book: a credit recorded as a Vendor Refund is recorded, whichever card did it.
    # ⚠️ ONLY A RECEIVED ONE (#1401, ADR-0032). A waiting refund (Reconciliation Pending) is money the
    # vendor SAYS it sent, with a UTR typed by hand: it is what the line should be MATCHED to, and
    # counting it here would skip the very line that proves it. A Cancelled one never arrived.
    # ⚠️ #1403: neither is a Received refund an Admin marked "no bank line" (`no_bank_line = 1`): it
    # counts on the PO, but its bank line has not been matched, so that line is what it waits for. The
    # match clears the mark, and from then on its reference counts here like any Received refund's.
    ContainsLedger(
        VENDOR_REFUND_DOCTYPE, "tabVendor Refunds", "utr", status=VENDOR_REFUND_RECEIVED,
        still_waiting="COALESCE(no_bank_line, 0) = 1",
    ),
)


def load_recorded_by_contains(
    rows, ledgers: Sequence[ContainsLedger] = CONTAINS_LEDGERS
) -> tuple[TargetRef, ...]:
    """DUPLICATE GUARD, not a candidate pool: records whose stored reference an ICICI line HITS (#1257).

    The pool for `contains_guard.find_hits`, which re-applies the token, direction and date rules
    in pure code (the `Paid` filter lives here only). This query narrows the ledger to what could
    possibly hit, and it may never be NARROWER than the guard:

      * HIT -- an eligible token of the stored reference equals a line's transfer id or is contained
        in its match surface. The tokenising in SQL mirrors `contains_guard.reference_tokens`
        (whole string without whitespace + pieces split on non-alphanumerics; 6+ characters, a digit,
        not a `BULD` batch id, not a bank branch code, no `DUMMY-` reference). `test_review.TestTheContainsQueryMirrorsThe
        PureTokens` pins the two together. ⚠️ KNOWN LIMIT: for a reference holding NON-ASCII
        whitespace or digits (a non-breaking space, a Devanagari numeral) PostgreSQL's `\s` / `[0-9]`
        see less than Python's, so the WHOLE-STRING token can be missed; the ASCII pieces still hit;
      * LEDGER BY DIRECTION -- `contains_guard.ledgers_for_direction`, so the direction map has one
        home. A line with no direction contributes nothing;
      * STATUS -- `Paid` on the three settle ledgers; `Received` Vendor Refunds not marked `no_bank_line`
        (#1403, `ContainsLedger.still_waiting`) (#1401: a waiting one is
        matched, not a duplicate); every Project Inflow and Non Project Inflow;
        and (ADR-0027 R3) `Reconciliation Pending` expenses that already carry live `Settled` slips,
        which enter ONCE PER SLIP -- see the comment on that branch below.

    ⚠️ NO AMOUNT AND NO DATE PREDICATE, ON PURPOSE. An amount-off hit must still come back so the row
    lands `Mismatched` naming the record, and the date window is the guard's to apply, in one place.

    ⚠️ `amount::text`, ON EVERY LEDGER. `Project Expenses.amount` is a varchar and `Project
    Inflows.amount` was one until #1255; casting to text reads a numeric and a text column the same
    way, and `normalize_amount` parses it -- so the query neither fails on a junk value nor depends
    on which side of that migration a site is on.

    ⚠️ THE `gram` PRE-FILTER IS AN INDEX, NOT A RULE. A token can only be inside a surface (or equal a
    transfer id) if its first `MIN_TOKEN_LENGTH` characters appear there, so tokens whose opening
    characters appear in no line are dropped before the containment test. It removes nothing the
    guard could hit, and it is what makes the query fast: comparing every token of every Paid
    record against every line took 37 s on the real 869-line statement.

    ⚠️ `tok` AND `near` ARE `MATERIALIZED`, AND THE KEYWORD IS LOAD-BEARING. Left to inline them,
    PostgreSQL crossed every record with every line FIRST and re-tokenised each reference inside
    that loop -- 1.2 million regex splits for a 170-line batch, 8.4 s. Materialised, the ledger is
    tokenised once per call.

    The lines travel as a `VALUES` list with explicit placeholders (see the module docstring on
    `= ANY(%s)`), already normalised by `normalize_reference`, so the SQL compares like with like.
    """
    lines = []
    for row in rows:
        direction = (getattr(row, "direction", "") or "").strip()
        if not ledgers_for_direction(direction):
            continue
        lines.append(
            (
                normalize_reference(getattr(row, "transfer_id", "")),
                line_surface(row),
                direction,
            )
        )
    by_doctype = {ledger.doctype: ledger for ledger in ledgers}
    selects, select_params = [], []
    for direction in sorted({line[2] for line in lines}):
        for doctype in ledgers_for_direction(direction):
            ledger = by_doctype.get(doctype)
            if ledger is None:
                continue
            ref = f'"{ledger.reference}"'
            description = f'"{ledger.description}"' if ledger.description else "NULL"
            status = ' AND status = %s' if ledger.status else ""
            if ledger.still_waiting:
                status += f" AND NOT ({ledger.still_waiting})"
            selects.append(
                f"""
                SELECT %s AS doctype, %s AS direction, name, amount::text AS amount,
                       {ref} AS reference, payment_date, {description} AS description,
                       '' AS import_row
                FROM "{ledger.table}"
                WHERE {ref} IS NOT NULL AND btrim({ref}) <> ''{status}
                """
            )
            select_params += [doctype, direction] + ([ledger.status] if ledger.status else [])
            if not ledger.part_linked:
                continue
            slip_description = f"e.{description}" if ledger.description else "NULL"
            # ⚠️ ONE CANDIDATE PER LIVE SLIP, NOT ONE PER EXPENSE (ADR-0027 R3). A Reconciliation
            # Pending expense is a run the bank paid out over many lines, so the question this guard
            # asks -- "has THIS line's money already been recorded?" -- is answered by the line's own
            # slip, never by the run's total. Each slip therefore enters as its own record: the
            # expense's identity (so a note, a link and a claim all name the expense), that slip's
            # own `target_amount`, and the SETTLED LINE'S MATCH SURFACE as the reference.
            #
            # ⚠️ THE MATCH SURFACE IS THE POINT, AND IT IS THE SAME TEXT A 1:1 SETTLE STORES. A single
            # line that settles a whole expense writes its narration onto `payment_ref`, which is
            # exactly what lets this guard recognise the money if it is imported again. A run's lines
            # have nowhere to write theirs -- one expense, one reference field -- so the slip stands in
            # for it and the narration is read from the line itself. The `CASE` mirrors
            # `contains_guard.match_surface` (the cheque column is appended only when the narration
            # carries no run of 6+ digits); the pure module re-applies every rule over the result.
            #
            # ⚠️ THE EXPENSE'S OWN `payment_ref` IS DELIBERATELY NOT READ WHILE IT IS PART-LINKED. On a
            # run it is the shared bulk id, which is not an eligible token -- and if it were, it would
            # make every line of the run a duplicate of every other.
            selects.append(
                f"""
                SELECT %s AS doctype, %s AS direction, e.name, m.target_amount::text AS amount,
                       CASE WHEN coalesce(r.remarks, '') ~ '[0-9]{{6,}}' THEN btrim(r.remarks)
                            ELSE btrim(btrim(coalesce(r.remarks, ''))
                                       || ' ' || btrim(coalesce(r.reference_id, '')))
                       END AS reference,
                       r.added_on::date AS payment_date,
                       {slip_description} AS description, m.import_row AS import_row
                FROM "{ledger.table}" e
                JOIN "tabOutflow Row Match" m
                  ON m.target_doctype = %s AND m.target_name = e.name AND m.match_kind = %s
                JOIN "tabOutflow Import Row" r ON r.name = m.import_row
                WHERE e.status = %s
                """
            )
            select_params += [doctype, direction, doctype, MATCH_SETTLED, RECONCILIATION_PENDING]
    if not lines or not selects:
        return ()

    line_values = ", ".join(["(%s, %s, %s)"] * len(lines))
    found = frappe.db.sql(
        f"""
        WITH line (transfer_id, surface, direction) AS (VALUES {line_values}),
        rec AS ({" UNION ALL ".join(selects)}),
        tok AS MATERIALIZED (
            -- ⚠️ `import_row` TRAVELS ALL THE WAY TO THE FINAL JOIN (ADR-0027 R3). It is '' for a
            -- whole-record candidate, so those group exactly as they always did; for a part-linked
            -- expense it is what keeps ONE hitting slip from fanning its whole run's slips back out
            -- as candidates, which would put several rows of one expense in front of `_pick`.
            SELECT rec.doctype, rec.name, rec.direction, rec.import_row, piece.token
            FROM rec
            CROSS JOIN LATERAL (
                SELECT upper(regexp_replace(rec.reference, '\\s', '', 'g')) AS token
                UNION
                SELECT upper(p) FROM regexp_split_to_table(rec.reference, '[^A-Za-z0-9]+') AS p
            ) AS piece
            WHERE left(upper(regexp_replace(rec.reference, '\\s', '', 'g')), 6) <> 'DUMMY-'
              AND length(piece.token) >= {MIN_TOKEN_LENGTH}
              AND piece.token ~ '[0-9]'
              AND piece.token !~ '^BULD[0-9]+$'
              -- A bank branch code (IFSC), or one cut short -- `contains_guard._BANK_BRANCH_CODE`.
              AND piece.token !~ '^[A-Z]{{4}}0[A-Z0-9]{{0,6}}$'
        ),
        gram AS (
            SELECT line.direction, substr(line.surface, i, {MIN_TOKEN_LENGTH}) AS g
            FROM line, generate_series(1, length(line.surface) - {MIN_TOKEN_LENGTH} + 1) AS i
            UNION
            SELECT line.direction, left(line.transfer_id, {MIN_TOKEN_LENGTH}) FROM line
        ),
        near AS MATERIALIZED (
            SELECT tok.* FROM tok
            JOIN gram ON gram.direction = tok.direction AND gram.g = left(tok.token, {MIN_TOKEN_LENGTH})
        ),
        hit AS (
            SELECT DISTINCT near.doctype, near.name, near.direction, near.import_row
            FROM near
            JOIN line ON line.direction = near.direction
             AND (line.transfer_id = near.token OR strpos(line.surface, near.token) > 0)
        )
        SELECT rec.doctype, rec.name, rec.amount, rec.reference, rec.payment_date, rec.description,
               rec.import_row
        FROM rec
        JOIN hit ON hit.doctype = rec.doctype AND hit.name = rec.name
                AND hit.direction = rec.direction AND hit.import_row = rec.import_row
        """,
        (*[value for line in lines for value in line], *select_params),
        as_dict=True,
    )
    return tuple(
        TargetRef(
            doctype=r["doctype"],
            name=r["name"],
            amount=normalize_amount(r.get("amount")),
            status=_contains_status(by_doctype[r["doctype"]], r.get("import_row")),
            reference=r.get("reference") or "",
            txn_date=r.get("payment_date"),
            description=r.get("description") or "",
            import_row=r.get("import_row") or "",
        )
        for r in found
    )


def _contains_status(ledger: ContainsLedger, import_row) -> str:
    """The status a contains-guard candidate carries: the one its branch of the union selected for.

    A per-slip candidate is a `Reconciliation Pending` expense by construction (R3); a whole-record
    candidate is `Paid` on the three settle ledgers, `Received` on Vendor Refunds, and blank on the two
    inflow books, which have no status.
    """
    if import_row:
        return RECONCILIATION_PENDING
    return ledger.status or ""


def load_record_claims(records) -> tuple[RecordClaim, ...]:
    """Which of these records ALREADY ACCOUNT FOR a statement line, in ANY import (#1258).

    The claims `contains_guard.pick_recorded_group` reads, from two places:

      * the BASIS OF A DUPLICATE SKIP -- `Outflow Import Row.duplicate_basis` on a row that is still
        `Skipped` (so an unskip, `review.unskip_row` #1274, releases its records by re-opening the line);
      * a SETTLEMENT -- a `Settled` `Outflow Row Match`, which every settle and every create-from-
        import writes. A `Reversed` leg claims nothing: that settlement was undone.

    It filters on the RECORD only, never on the asking row or batch: a line's own claim is dropped
    by the pure pick, by `import_row`, so this one query serves a first run and a re-run alike.

    `records` is anything with `doctype` and `name` -- in practice the contains-guard pool. The pairs
    travel as a `VALUES` list with explicit placeholders (see the module docstring on `= ANY(%s)`).

    Each claim carries how much of the record its line accounts for (2026-10-15): a settled leg's
    `target_amount`, or none for a skip basis, which accounts for the whole record. `::text` and
    `normalize_amount`, as `load_recorded_by_contains` reads amounts, so a junk value reads as 0.
    """
    pairs = sorted({(r.doctype, r.name) for r in records})
    if not pairs:
        return ()
    values = ", ".join(["(%s, %s)"] * len(pairs))
    found = frappe.db.sql(
        f"""
        WITH rec(doctype, name) AS (VALUES {values})
        SELECT rec.doctype, rec.name, r.name AS import_row, r.import_batch, 0 AS settled,
               NULL::text AS amount
        FROM "tabOutflow Import Row" r
        -- The CASE, not a WHERE on json_typeof: a WHERE may be applied after the set-returning call,
        -- and one non-array value would then fail the whole match run.
        CROSS JOIN LATERAL json_array_elements(
            CASE WHEN json_typeof(r.duplicate_basis) = 'array' THEN r.duplicate_basis ELSE '[]'::json END
        ) AS basis
        JOIN rec ON rec.doctype = basis->>'{BASIS_DOCTYPE_KEY}' AND rec.name = basis->>'{BASIS_NAME_KEY}'
        WHERE r.duplicate_basis IS NOT NULL
          AND r.row_status = %s
        UNION
        SELECT rec.doctype, rec.name, m.import_row, m.import_batch, 1 AS settled,
               m.target_amount::text AS amount
        FROM "tabOutflow Row Match" m
        JOIN rec ON rec.doctype = m.target_doctype AND rec.name = m.target_name
        WHERE m.match_kind = %s
        """,
        (*[v for pair in pairs for v in pair], ROW_SKIPPED, MATCH_SETTLED),
        as_dict=True,
    )
    return tuple(
        RecordClaim(
            doctype=r["doctype"],
            name=r["name"],
            import_row=r.get("import_row") or "",
            import_batch=r.get("import_batch") or "",
            settled=bool(r.get("settled")),
            # A skip basis claims the whole record (None); a settled leg claims its own part.
            amount=None if r.get("amount") is None else normalize_amount(r.get("amount")),
        )
        for r in found
    )


def load_payments_by_amount(amounts: Sequence[Decimal]) -> tuple[TargetRef, ...]:
    """TIERS 1 AND 2, SETTLE CANDIDATES: APPROVED payments inside these amount windows.

    ⚠️ ONE POOL SERVES BOTH TIERS, AND THE AMOUNT IS THE ONLY AXIS IT SCOPES BY. Tier 1 then filters
    it in memory by the payment's pay-to account (else its vendor's Payee) and the strict Re 1
    window; tier 2 filters it by project. Pushing either
    of those into SQL would build a pool that is narrower than one of the tiers -- and a pool
    narrower than a tier hides matches without leaving a trace, which is worse than a pool that is
    slightly too wide.

    ⚠️ IT REPLACED A VENDOR-SCOPED, DATE-SCOPED QUERY, AND LOSING BOTH AXES IS DELIBERATE. The old
    "Pass B" needed them because it matched on a NAME-scored vendor and had no other strong signal,
    so a wide pool became a haystack. Tier 1 matches on the bank account, which is an identity form,
    and consults no date at all (owner ruling 2026-08-07: the money either went to that account or
    it did not). The amount windows still bound this to the batch rather than to the ledger, which
    is the property that actually mattered.

    `Approved` only, from `ledgers.SETTLEABLE_STATUSES`: without it this returns Paid payments, which
    are duplicates rather than candidates, and CEO Pending ones, which cannot be settled at all.
    """
    values = sorted({normalize_amount(a) for a in amounts})
    if not values:
        return ()

    status_ph = ", ".join(["%s"] * len(_PAYMENT_STATUSES))
    amount_clause, amount_params = amount_window_sql("amount", values)

    rows = frappe.db.sql(
        f"""
        SELECT {_PAYMENT_COLUMNS}
        FROM "tabProject Payments"
        WHERE {amount_clause}
          AND status IN ({status_ph})
        """,
        tuple([*amount_params, *_PAYMENT_STATUSES]),
        as_dict=True,
    )
    return tuple(_payment_target(r) for r in rows)


def load_expense_targets(amounts: Sequence[Decimal]) -> tuple[TargetRef, ...]:
    """APPROVED expenses at these exact amounts, from BOTH expense doctypes.

    ⚠️ v3 TIGHTENED THE NON-PROJECT SIDE. v2 also accepted `Requested` there, reasoning that the
    doctype has no separate approval step in practice so an Approved-only pool would be empty. The
    owner overruled it (Q3): the import pays what is already approved, and an empty pool is the
    correct answer when nothing is approved. Both lists now come from `ledgers.SETTLEABLE_STATUSES`.

    ⚠️ The two doctypes disagree about storage and the query has to as well:
    `Project Expenses.amount` is a Data field -- PG `varchar(140)` holding bare numeric strings like
    '2935' -- while `Non Project Expenses.amount` is a real `Currency` column. The project side is
    therefore cast, not compared as text; a text compare would miss '2935.0' against 2935.
    """
    values = sorted({normalize_amount(a) for a in amounts})
    if not values:
        return ()

    # ⚠️ WHAT IS LEFT, NOT THE WHOLE AMOUNT (#1299, ADR-0027). The window is applied to
    # `amount - linked total`, the linked total being the SUM of the expense's live Settled slips,
    # so a part-linked expense is proposed for the line that completes it and never for its whole
    # figure. An expense with no slips has a linked total of 0: the window is the old one exactly.
    # `TargetRef.amount` carries that remainder, because it is what the in-memory pass compares.
    #
    # ONE tolerance, ONE expression: both columns are Currency since 16 Sep 2026. The two
    # queries below stay separate for the reasons that did not change -- different status
    # vocabularies and different column sets -- not because the amounts are stored differently.
    remaining = "(e.amount - COALESCE(l.linked_total, 0))"
    project_amount_clause, project_amount_params = amount_window_sql(remaining, values)
    non_project_amount_clause, non_project_amount_params = amount_window_sql(remaining, values)

    out: list[TargetRef] = []

    project_ph = ", ".join(["%s"] * len(_PROJECT_EXPENSE_STATUSES))
    project_rows = frappe.db.sql(
        f"""
        SELECT e.name, {remaining} AS amount, e.status, e.projects, e.description, e.payment_ref,
               e.payment_date, e.type, e.vendor, {_PROJECT_EXPENSE_DECIDED_ON}
        FROM "tabProject Expenses" e
        {linked_totals_join(PROJECT_EXPENSE_DOCTYPE, "e")}
        WHERE e.status IN ({project_ph})
          AND e.amount IS NOT NULL
          AND {project_amount_clause}
        """,
        (*_PROJECT_EXPENSE_STATUSES, *project_amount_params),
        as_dict=True,
    )
    for r in project_rows:
        out.append(
            TargetRef(
                doctype=PROJECT_EXPENSE_DOCTYPE,
                name=r["name"],
                amount=normalize_amount(r.get("amount")),
                status=r.get("status") or "",
                vendor=r.get("vendor") or None,
                reference=r.get("payment_ref") or "",
                txn_date=r.get("payment_date"),
                project=r.get("projects") or None,
                description=r.get("description") or "",
                decided_on=_decided_on(r),
            )
        )

    non_project_ph = ", ".join(["%s"] * len(_NON_PROJECT_EXPENSE_STATUSES))
    non_project_rows = frappe.db.sql(
        f"""
        SELECT e.name, {remaining} AS amount, e.status, e.description, e.payment_ref,
               e.payment_date, e.type, {_NON_PROJECT_EXPENSE_DECIDED_ON}
        FROM "tabNon Project Expenses" e
        {linked_totals_join(NON_PROJECT_EXPENSE_DOCTYPE, "e")}
        WHERE e.status IN ({non_project_ph})
          AND {non_project_amount_clause}
        """,
        (*_NON_PROJECT_EXPENSE_STATUSES, *non_project_amount_params),
        as_dict=True,
    )
    for r in non_project_rows:
        out.append(
            TargetRef(
                doctype=NON_PROJECT_EXPENSE_DOCTYPE,
                name=r["name"],
                amount=normalize_amount(r.get("amount")),
                status=r.get("status") or "",
                vendor=None,
                reference=r.get("payment_ref") or "",
                txn_date=r.get("payment_date"),
                project=None,
                description=r.get("description") or "",
                decided_on=_decided_on(r),
            )
        )

    return tuple(out)


def find_earlier_sightings_for_rows(
    rows: Sequence,
    exclude_batch: str | None = None,
    period_from: date | None = None,
    period_to: date | None = None,
    source: str = "",
) -> dict[RowIdentity, tuple[PriorSighting, ...]]:
    """Map each row's `RowIdentity` -> every earlier sighting of that transfer, earliest first.

    Each sighting's `label` is the OTHER batch that staged it, and its `bank_status` is what that
    stored row says (ADR-0031). All of them are returned, not just the earliest, because whether a
    line is an EXACT repeat depends on whether ANY of them carries its bank status --
    `duplicates.match_repeat` decides that, and names the batch.

    This is the precise duplicate guard. The batch-level Added-On overlap only warns; two exports
    can carry the same transfer without their periods overlapping at all, and can carry different
    transfers with periods that do.

    ⚠️ IT TAKES ROWS, NOT TRANSFER IDS (slice D3), AND THE RENAME IS THE POINT. Identity is now
    `(transfer_id, amount, date)` -- see `duplicates.row_identity` -- so a caller handing over a
    list of ids can no longer ask this question at all. Leaving the old name and signature in place
    would have let a caller keep passing ids and quietly get the OLD, looser answer.

    ⚠️ `source` SELECTS THE IDENTITY (slice B3) AND OMITTING IT IS NOT A STYLE CHOICE. A bank
    passbook keys on five fields, a payout export on the proven three. THIS FUNCTION'S RETURNED
    dict IS KEYED BY THAT IDENTITY and the caller looks results up by computing it again, so the two
    have to agree exactly: pass the source here and not at the call site (or the reverse) and every
    lookup misses, which does not fail -- it reports a statement as entirely new and re-stages it in
    full. `upload._already_imported` is the one caller that threads it. Omit it and you get the
    triple, which is correct for Cashfree and Cashbook and is why the parameter has a default.

    ⚠️ A STORED ROW ANSWERS ONLY ON THE SOURCE'S FULL IDENTITY (#1358, reversing the B3 note that
    stood here). The bucket is `(transfer_id, amount)` plus `dates_agree`, and on a bank passbook the
    stored row's direction and remarks must ALSO equal the line's (`find_prior_sightings`'
    `wide_fields`). Before, the other leg of an SGST/CGST pair or a GL transfer -- same id, amount and
    date -- answered for a line it is not. That was a visible skip once; since ADR-0031 a matched line
    is dropped silently, so it lost a real line. A genuine re-upload still finds both legs: each
    stored leg answers for its own. A triple source is unchanged (no wide fields on either side).

    ⚠️ THE SQL STILL NARROWS ON `transfer_id` ONLY, AND THE TRIPLE IS APPLIED IN PYTHON. That is
    deliberate twice over: `transfer_id` is the indexed column and remains the cheap first cut, and
    `amount` is a **Currency** column -- a float in Postgres -- so an `=` against it in SQL is the
    binary-floating-point comparison that `normalize_amount` returning `Decimal` exists to avoid.
    Both sides go through `normalize_amount` here, so the comparison is exact and symmetric.

    ⚠️ PERIOD NARROWING IS OPT-IN AND IS ERGONOMICS, NOT SAFETY (owner-directed, slice V3). Supply
    both dates and the search is restricted to batches whose recorded period overlaps this sheet's,
    instead of every import row ever recorded. Omit them and it behaves exactly as before.

    It CAN in principle miss a duplicate living in a batch with an odd recorded period, and that is
    accepted: the missed copy is stored again, and the database then stops its money being written
    twice. The same transfer cannot settle the same record twice (the unique index on
    `Outflow Row Match (transfer_id, target_doctype, target_name)`), and the copy cannot take a second
    created Expense (the one-Expense index). `duplicates`' module docstring, WHY THIS IS NOT THE SAFETY
    NET, says what neither index stops. What a miss costs is a clearer message, which is what this
    lookup is for.

    ⚠️ A BATCH WITH NO RECORDED PERIOD IS ALWAYS SEARCHED. It cannot be excluded on evidence we do
    not have, and dropping it would turn "we could not date this batch" into "this batch contains
    nothing".

    ⚠️ #1359 NARROWS THE NOTES BELOW: EVERY STORED ROW IS RETURNED, AND ONLY A TERMINAL ONE IS
    `final`. An in-flight stored row (QUEUED, PENDING, RECEIVED) answers for an IDENTICAL line only --
    `duplicates.match_repeat` never makes a different status a repeat of it. Without this, each
    overlapping statement stored the same QUEUED line again (110 rows over 66 lines on the
    2026-10-01 backup). The D4 rule below still holds in full: a QUEUED row never makes its later
    SUCCESS a repeat, and is never the basis of a status change.

    ⚠️ ONLY A **TERMINAL** STORED ROW CAN BE A DUPLICATE, AND THIS IS THE ONE CLAUSE THAT SAYS SO.
    A transfer still QUEUED when yesterday's sheet was exported stages with no bank reference and
    settles nothing -- it is a placeholder, not an import. When the next export carries that same
    transfer id, now SUCCESS and with a UTR, the triple matches exactly (the id, the amount and the
    Added On date are all unchanged by the transfer completing) and the row was skipped as "Already
    imported". The money then never reached a record, and could not: `Skipped` is in
    `review._FROZEN_ROW_STATUSES`, so re-matching never revisits it, there is no unskip endpoint,
    and every later export repeats the same collision forever. Measured live: 2 transfers stranded,
    Rs 8,142 and Rs 7,500, both against payments still sitting at Approved.

    ⚠️ TERMINAL, **NOT** SUCCESSFUL, AND THE DIFFERENCE IS NOT PEDANTRY -- IT IS THE WHOLE RULE.
    The first cut of this filter said `= SUCCESS`, which is the intuitive reading of "did this
    really get imported?" and is wrong: a FAILED transfer is equally final (a retry gets a NEW
    transfer id, so that row will never say anything else), so excluding it stops a re-uploaded
    statement being recognised as fully imported. `assess_duplicates` then finds one "new" row that
    is skipped anyway, declines to refuse, and stages a batch with nothing in it to action -- which
    is precisely the outcome the refusal exists to prevent. Nine tests in `test_upload` caught it;
    they are the reason the negative half of a guard is worth writing.

    ⚠️ WHAT NARROWED IS **ELIGIBILITY**, NOT IDENTITY. `duplicates.row_identity` is untouched by
    THIS clause -- a QUEUED row and its later SUCCESS are the SAME transfer,
    and saying otherwise would be a lie that happened to produce the right outcome. The question
    this clause answers is the other one: is the row we found the FINAL account of that transfer?

    ⚠️ THE VOCABULARY IS BOUND, NEVER SPELLED. `parser.BANK_TERMINAL_STATUSES` is the single source,
    exactly as `review.get_import_summary` and `review._row_filters` bind `BANK_SUCCESS_STATUS`
    rather than writing 'SUCCESS' a second time -- two spellings of the bank's words is how one side
    later learns about `REVERSED` and the other does not. `UPPER(BTRIM(...))` mirrors
    `parser.is_terminal_status`'s `.strip().upper()` exactly, so the SQL and the Python predicate
    cannot disagree about the same cell.

    THIS CAN ONLY EVER MAKE THE GUARD LOOSER -- more rows import, never fewer -- and that direction
    is safe for the same reason the period narrowing above is: the real backstop against paying
    twice is the two unique indexes on `Outflow Row Match`, which this does not touch.
    """
    index = prior_import_sightings(
        [row.transfer_id for row in rows],
        exclude_batch=exclude_batch,
        period_from=period_from,
        period_to=period_to,
        source=source,
        in_flight=True,
    )
    if not index:
        return {}

    seen: dict[RowIdentity, tuple[PriorSighting, ...]] = {}
    for row in rows:
        if not row.transfer_id:
            continue
        identity = row_identity_of(row, source)
        if identity in seen:
            continue
        sightings = find_prior_sightings(
            index, row.transfer_id, row.amount, row.added_on_date, identity_wide_fields(identity)
        )
        if sightings:
            seen[identity] = sightings
    return seen


def prior_import_sightings(
    transfer_ids: Sequence[str],
    exclude_batch: str | None = None,
    period_from: date | None = None,
    period_to: date | None = None,
    source: str = "",
    in_flight: bool = False,
) -> dict:
    """Every TERMINAL stored import row for these transfer ids, as a `duplicates` sightings index.

    `in_flight=True` returns the in-flight rows too, each with `final=False` (#1359). The two upload
    plans ask for them -- an identical copy of an in-flight line is an exact repeat -- and so does the
    cleanup patch that replays them. The Skipped popup does not: it names the original a STATUS
    CHANGE was judged against, which is always a final row.

    `source` is the source ASKING: each stored row carries its `identity_wide_fields` under it, so a
    bank passbook's lookup can require the full identity (#1358). Omit it and every sighting carries
    `()` -- the triple, right for Cashfree and Cashbook.

    THE ONE QUERY BEHIND BOTH SOURCES' "have we imported this before?" CHECK (slice CB-DUP-2).
    `find_earlier_sightings_for_rows` (Cashfree) is a thin adapter over it, and
    `api.outflow_import.cashbook._already_imported` calls it directly. Before this, the two were
    hand-written copies of one question -- same identity, same terminal-status clause, same
    earliest-first ordering -- which is how one gets corrected and the other does not. Both write to
    the ONE `Outflow Import Row` table, so a divergence here is a divergence about the same data.

    ⚠️ THE PERIOD NARROWING IS THE **ONE** DIFFERENCE BETWEEN THE TWO CALLERS, AND IT IS DELIBERATE
    -- DO NOT "FINISH THE JOB" BY DEFAULTING IT ON. Cashfree passes the statement's period;
    Cashbook passes nothing and searches every batch. The narrowing is ergonomics, not safety, and
    its whole licence is the sentence in `find_earlier_sightings_for_rows`: a miss cannot cause double
    payment because the `Outflow Row Match` unique constraint is the real backstop. **That licence
    does not exist on the Cashbook path** -- a wallet row CREATES its target, so `target_name` is
    new every time and the constraint can never fire. A missed duplicate costs Cashfree a worse
    message; it costs Cashbook a SECOND EXPENSE. Same reason the two callers must keep differing on
    this one argument, and only on this one.

    ⚠️ A BATCH WITH NO RECORDED PERIOD IS ALWAYS SEARCHED -- it cannot be excluded on evidence we do
    not have, and dropping it would turn "we could not date this batch" into "this batch is empty".

    ⚠️ ONLY A **TERMINAL** STORED ROW COUNTS. A transfer still QUEUED when yesterday's sheet was
    exported staged with no bank reference and settled nothing; when the next export carries it
    completed, the identity matches exactly and the row would be skipped as already imported --
    money never reaching a record and unable to, since `Skipped` is frozen against re-matching.
    TERMINAL, not SUCCESSFUL: a definitively failed transfer is final too (a retry gets a NEW id),
    and excluding it stops a re-uploaded statement reading as fully imported.

    ⚠️ THE VOCABULARY IS BOUND, NEVER SPELLED -- `parser.BANK_TERMINAL_STATUSES`, with
    `UPPER(BTRIM(...))` mirroring `parser.is_terminal_status` exactly, so the SQL and the Python
    predicate cannot disagree about the same cell.

    ⚠️ THE SQL NARROWS ON `transfer_id` ONLY; the amount and the date are settled in Python. The id
    is the indexed column and the cheap first cut, and `amount` is a **Currency** column -- a float
    in Postgres -- so an `=` against it in SQL is exactly the binary-floating-point comparison that
    `normalize_amount` returning `Decimal` exists to avoid.

    ⚠️ `ORDER BY creation ASC` IS LOAD-BEARING. `find_prior_sighting` returns the FIRST agreeing
    sighting, so earliest-first is what makes a message name the batch a transfer actually came from
    rather than a later one that merely also holds it.
    """
    wanted = sorted({tid for tid in transfer_ids if tid})
    if not wanted:
        return {}

    placeholders = ", ".join(["%s"] * len(wanted))
    # Sorted so the parameter order is deterministic; the set is small and fixed.
    terminal = sorted(BANK_TERMINAL_STATUSES)
    terminal_placeholders = ", ".join(["%s"] * len(terminal))
    # Order matters: every param is appended in the order its clause appears in the SQL below, and
    # the status ones sit directly after the id list because their clause does too.
    params: list = [*wanted]
    terminal_clause = ""
    if not in_flight:
        terminal_clause = f" AND UPPER(BTRIM(COALESCE(status_raw, ''))) IN ({terminal_placeholders})"
        params.extend(terminal)
    exclude_clause = ""
    if exclude_batch:
        exclude_clause = " AND import_batch <> %s"
        params.append(exclude_batch)

    period_clause = ""
    if period_from and period_to:
        period_clause = """
          AND import_batch IN (
                SELECT name FROM "tabOutflow Import Batch"
                 WHERE period_from IS NULL OR period_to IS NULL
                    OR (period_from <= %s AND period_to >= %s)
              )
        """
        params.extend([period_to, period_from])

    stored = frappe.db.sql(
        f"""
        SELECT transfer_id, amount, added_on, import_batch, status_raw, direction, remarks, creation
        FROM "tabOutflow Import Row"
        WHERE transfer_id IN ({placeholders})
          {terminal_clause}
          {exclude_clause}
          {period_clause}
        ORDER BY creation ASC
        """,
        tuple(params),
        as_dict=True,
    )

    entries = []
    for r in stored:
        amount, added_on_date = normalize_amount(r.get("amount")), _stored_date(r.get("added_on"))
        identity = row_identity(
            r["transfer_id"], amount, added_on_date, source=source,
            direction=r.get("direction") or "", remarks=r.get("remarks") or "",
        )
        entries.append(
            (r["transfer_id"], amount, added_on_date, r["import_batch"], r.get("status_raw") or "",
             identity_wide_fields(identity), is_terminal_status(r.get("status_raw")))
        )
    return index_prior_sightings(entries)


def _stored_date(value) -> date | None:
    """The DATE of a stored `added_on`, tolerating the shapes the DB layer hands back.

    Frappe returns a Datetime column as `datetime`, but a raw SQL read can hand back a `date` or a
    string depending on driver and column, and this comparison must not depend on which. A value it
    cannot read becomes `None`, which `dates_agree` then treats as "cannot compare on this axis" --
    the same fallback an unreadable Added On gets at parse time, and for the same reason.
    """
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    parsed = getdate(value) if value else None
    return parsed or None


def _decided_on(row: dict) -> date | None:
    """The `decided_on` column as a plain `date`.

    ⚠️ THE COERCION IS NOT COSMETIC. On a payment this is a `Date` column and arrives as a `date`;
    on either expense it is `modified`, a `Datetime`, and arrives as a `datetime`. M4 subtracts this
    from the transfer's date, and `date - datetime` raises `TypeError` -- so without this the rule
    would work on payments and blow up on the first expense candidate it ever saw.
    """
    value = row.get("decided_on")
    if value is None:
        return None
    return value.date() if hasattr(value, "date") else value


def _payment_target(row: dict) -> TargetRef:
    return TargetRef(
        doctype=PAYMENT_DOCTYPE,
        name=row["name"],
        amount=normalize_amount(row.get("amount")),
        status=row.get("status") or "",
        vendor=row.get("vendor") or None,
        reference=row.get("utr") or "",
        txn_date=row.get("payment_date"),
        project=row.get("project") or None,
        description="",
        decided_on=_decided_on(row),
        pay_to_account_number=row.get("pay_to_account_number") or "",
        pay_to_ifsc=row.get("pay_to_ifsc") or "",
    )
