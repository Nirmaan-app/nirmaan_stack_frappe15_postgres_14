# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""Single-editor pricing lock -- atomic acquire-on-first-edit (Phase 5, lock slice A).

The lock is taken when a user FIRST saves a rate (save_cell_price) for a committed
(boq, sheet_name [VERBATIM #152], committed_version). Reading a sheet acquires nothing.

EXACTLY-ONE-WINNER (the load-bearing guarantee): the lock store ("BoQ Sheet Pricing
Lock") names each row by a DETERMINISTIC hash of the identity, so two near-simultaneous
first-edits both try to INSERT the SAME primary key. Postgres rejects the second with a
unique/PK violation that Frappe surfaces as `frappe.exceptions.DuplicateEntryError`;
exactly one INSERT wins and the LOSER IS REJECTED (marker-prefixed throw, writes nothing).
This is the app's idiomatic atomicity primitive (a unique identity enforced at the DB,
mirroring the invariant-by-write-path convention).

⚠️ The loser CANNOT read the winning row. Frappe runs Postgres at REPEATABLE READ, so the
loser's snapshot predates the winner's commit and no in-transaction re-read or retry can
ever observe it -- see the long note in `acquire_or_refresh`'s DuplicateEntryError handler
before changing that path. Losing the race is itself proof the lock is held AND fresh, so
rejecting is the correct routing, not a degraded fallback.

EXPIRY (A2 / ADR-0011): the lock is STALE when now - last_edit_at exceeds
LOCK_STALE_SECONDS (~2 min). A holder save OR a periodic client heartbeat
(acquire_pricing_lock, ~30s) refreshes last_edit_at; a DIFFERENT user may take over a
STALE lock. Once the lock is held, two overlapping requests of the holder (a heartbeat
beside a save) both succeed: a refresh that loses the row race goes on when the row, as
committed, still names the holder, and holds off any release or takeover until it
commits (#1652, Branch 2's note). A save that overlaps the release of its holder's lock
still fails and writes nothing. A clean leave releases immediately (release_pricing_lock
via sendBeacon); a crash frees within the TTL.

REALTIME (A2 / ADR-0011): acquire / takeover / release broadcast `boq:lock_changed`
(broadcast_lock_changed) so every OPEN pricing screen flips read-only / free live -- the
server throw stays the durable enforcement, the event is the UX accelerator.

The reject (held-by-another, fresh) raises a decodable error prefixed with the stable
marker _LOCK_HELD_MARKER so the frontend can switch on it. The reject path WRITES NOTHING
-- save_cell_price gates on this BEFORE any freeze/insert, so a rejected save mutates no
pricing state.
"""
from __future__ import annotations

import hashlib

from psycopg2.errors import SerializationFailure

import frappe
from frappe.database import get_db
from frappe.utils import get_datetime, now_datetime

# Holder-name resolution reused verbatim from the PR editing lock (handles the
# "Administrator" literal + the Nirmaan Users fallback). DO NOT reimplement.
from nirmaan_stack.api.pr_editing_lock import _get_user_full_name

_LOCK = "BoQ Sheet Pricing Lock"

# Expiry: STALE when (now - last_edit_at) > this. A holder save OR a client heartbeat
# (~30s) refreshes last_edit_at; a DIFFERENT user may take over a STALE lock. ~2 min so a
# crashed holder (no sendBeacon release) frees the sheet fast while an active editor's
# ~30s heartbeat keeps it alive (~4x margin). (D4 / ADR-0011)
LOCK_STALE_SECONDS = 120  # 2 minutes (heartbeat-driven)

# Stable token at the START of the reject message so the frontend (slice B) can detect a
# lock-rejection distinctly from any other save error.
_LOCK_HELD_MARKER = "BOQ_PRICING_LOCKED"

# Savepoint name for the atomic acquire insert -- a PK collision aborts only this
# savepoint (Postgres aborts the in-flight statement), so the request transaction stays
# usable for the re-read after we roll back to it.
_ACQUIRE_SAVEPOINT = "boq_pricing_lock_acquire"
# Savepoint for the holder's refresh: a lost refresh race aborts only this savepoint (#1652).
_REFRESH_SAVEPOINT = "boq_pricing_lock_refresh"
# First key of the transaction advisory lock that orders a release or takeover after a holder's request whose
# refresh lost the row race (#1652); the second key is the identity. Two-key advisory locks never meet the
# one-key ones used elsewhere in the app.
_HOLDER_ADVISORY_NAMESPACE = 1652


def _locks_enabled() -> bool:
    """Break-glass off-switch (D13 / ADR-0011). Lock ENFORCEMENT is ON unless a server-side
    flag disables it (site_config "boq_locks_disabled": 1) -- lets an admin kill all BoQ
    lock enforcement in one place during a prod incident, no deploy. Default = enforcing."""
    return not frappe.conf.get("boq_locks_disabled")


def broadcast_lock_changed(boq: str, sheet_name: str, version, action: str, locked_by) -> None:
    """Broadcast a `boq:lock_changed` event so every open pricing screen updates live.

    COMMIT-BEFORE-PUBLISH: the CALLING endpoint must frappe.db.commit() BEFORE calling this
    (so a re-reading client sees the committed lock state). BROADCAST -- no user/doctype/
    docname targeting (like commission editing_lock): the set of other users viewing this
    sheet is unknown, so screen-scoped listeners filter on (boq, sheet_name,
    committed_version) and suppress their own events (locked_by === currentUser). sheet_name
    rides VERBATIM (#152)."""
    frappe.publish_realtime(
        event="boq:lock_changed",
        message={
            "boq": boq,
            "sheet_name": sheet_name,
            "committed_version": int(version),
            "action": action,  # "acquired" | "released" | "taken_over"
            "locked_by": locked_by,
            "locked_by_name": _get_user_full_name(locked_by) if locked_by else None,
            "timestamp": now_datetime().isoformat(),
        },
    )


def _lock_identity(boq: str, sheet_name: str, version) -> str:
    """The deterministic primary-key name for one lock identity.

    A SHA-1 hex of (boq, sheet_name VERBATIM, committed_version) joined by NUL bytes --
    so "Elec " and "Elec" (trailing space, #152) are DISTINCT identities, and arbitrary
    sheet-name characters / length never break the primary key. This is the atomic key:
    a duplicate insert on the same identity collides on the PK."""
    raw = f"{boq}\x00{sheet_name}\x00{int(version)}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


def _read_lock(boq: str, sheet_name: str, version) -> dict | None:
    """The current lock row for one identity, or None if no lock exists."""
    name = _lock_identity(boq, sheet_name, version)
    row = frappe.db.get_value(
        _LOCK,
        name,
        ["name", "boq", "sheet_name", "committed_version", "locked_by", "last_edit_at"],
        as_dict=True,
    )
    return row or None


def _hold_until_commit(name: str) -> None:
    """Take this identity's transaction advisory lock, held until the calling transaction ends.

    Every request that takes the row from its holder (a release, a takeover) takes it before writing, and so
    does a holder's request whose own refresh lost the row race. That request holds no row lock after
    ROLLBACK TO SAVEPOINT, so without this a release and another user's first edit could commit between its
    `_committed_holder` read and its commit, and its save would land on the other user's lock (#1652)."""
    frappe.db.sql("SELECT pg_advisory_xact_lock(%s, hashtext(%s))", (_HOLDER_ADVISORY_NAMESPACE, name))


def _committed_holder(name: str) -> str | None:
    """Who holds this lock row as committed right now, or None when there is no row. Read on a short-lived second
    connection: the calling transaction's REPEATABLE READ snapshot predates the change it lost a race to."""
    conf = frappe.local.conf
    db = get_db(
        socket=conf.db_socket, host=conf.db_host, port=conf.db_port,
        user=conf.db_name, password=conf.db_password, cur_db_name=conf.db_name,
    )
    try:
        rows = db.sql(f'select locked_by from "tab{_LOCK}" where name = %s', (name,))
        return rows[0][0] if rows else None
    finally:
        db.close()


def _is_stale(lock: dict | None, now) -> bool:
    """True when the lock is absent or older than LOCK_STALE_SECONDS (edit-driven)."""
    if not lock or not lock.get("last_edit_at"):
        return True
    return (now - get_datetime(lock["last_edit_at"])).total_seconds() > LOCK_STALE_SECONDS


def acquire_or_refresh(
    boq: str, sheet_name: str, version, user: str, now,
    marker: str = _LOCK_HELD_MARKER, activity: str = "priced",
) -> str:
    """Acquire / refresh / reject / takeover -- the CORE single-editor decision.

    `marker` / `activity` let the DRAFT tier (draft_lock.py, version=0) reuse this exact
    engine but reject with its own BOQ_DRAFT_LOCKED marker + "edited" wording. Pricing
    callers keep the defaults (BOQ_PRICING_LOCKED / "priced") -- behaviour unchanged.

    Returns the ACTION taken (existing save-path callers may ignore it; the realtime
    endpoints use it to decide whether to broadcast boq:lock_changed):
      "disabled"  -- break-glass off-switch engaged; enforcement skipped, nothing written.
      "acquired"  -- FREE -> we won the atomic insert and now hold the lock.
      "refreshed" -- MINE -> last_edit_at bumped (idempotent keep-alive / heartbeat).
      "took_over" -- OTHER + STALE -> we reclaimed a stale lock.
    OTHER + FRESH throws (marker + holder name) and WRITES NOTHING.

    Four branches (writes go through the CALLER's transaction; the caller owns the commit):
      1. FREE (no lock row)  -> INSERT (atomic; a concurrent first-edit collides on the
                                deterministic PK -> caught, re-read, fall through).
      2. MINE                -> refresh last_edit_at = now.
      3. OTHER, NOT stale     -> REJECT (frappe.throw). No write.
      4. OTHER, STALE         -> TAKEOVER (locked_by = user, last_edit_at = now)."""
    # Break-glass: skip ALL enforcement when disabled server-side (D13). Nothing is
    # written, so the caller's save proceeds unguarded (pre-lock last-write-wins fallback).
    if not _locks_enabled():
        return "disabled"

    name = _lock_identity(boq, sheet_name, version)
    lock = _read_lock(boq, sheet_name, version)

    # -- Branch 1: FREE -> attempt the atomic insert -----------------------------------
    if lock is None:
        try:
            frappe.db.savepoint(_ACQUIRE_SAVEPOINT)
            doc = frappe.new_doc(_LOCK)
            doc.boq = boq
            doc.sheet_name = sheet_name  # VERBATIM (#152)
            doc.committed_version = int(version)
            doc.locked_by = user
            doc.last_edit_at = now
            doc.insert(ignore_permissions=True)
            return "acquired"  # we won the insert -> we are the holder
        except frappe.exceptions.DuplicateEntryError:
            # LOST THE PK RACE -> the loser REJECTS. It cannot re-read the winner.
            #
            # Frappe runs PostgreSQL at REPEATABLE READ (verified: `SHOW
            # transaction_isolation` -> "repeatable read"; psycopg2 isolation_level 2), so this
            # transaction's snapshot was fixed at its FIRST statement -- necessarily BEFORE the
            # winner committed, because we read the identity as FREE. Our INSERT then blocked on
            # the winner's uncommitted row and failed only once they committed. ROLLBACK TO
            # SAVEPOINT makes the transaction usable again but does NOT advance the snapshot, so
            # the winning row is INVISIBLE to us for the rest of this transaction.
            #
            # An earlier version re-read here and re-raised when it saw None, calling that
            # "genuinely unexpected". It is the opposite: under REPEATABLE READ the re-read
            # returns None *every* time (measured 12/12 with two concurrent connections), so the
            # recovery branch was unreachable and every race loser leaked a raw
            # DuplicateEntryError -- surfacing as an HTTP 409 that failed the caller's write
            # instead of the lock rejection the caller knows how to handle.
            # Do NOT "fix" this back into a re-read, and do NOT retry in-transaction: the
            # snapshot cannot advance, so both are guaranteed to fail the same way.
            #
            # Rejecting is CORRECT, not a fallback: losing the insert race is itself proof that
            # another session acquired the lock moments ago, so it is held AND fresh (the winner
            # just stamped last_edit_at = now) -- exactly branch 3. The holder's NAME is the only
            # thing we lose, so the message names the session rather than guessing a person.
            frappe.db.rollback(save_point=_ACQUIRE_SAVEPOINT)  # keep the caller's txn usable
            frappe.throw(
                f"{marker}: This sheet was just locked by another editing session. "
                f"Your change was not saved. Reload to continue.",
                title="Sheet locked",
            )

    # -- Branch 2: MINE -> refresh expiry ----------------------------------------------
    if lock["locked_by"] == user:
        frappe.db.savepoint(_REFRESH_SAVEPOINT)
        try:
            frappe.db.set_value(_LOCK, name, "last_edit_at", now, update_modified=False)
        except SerializationFailure:
            # Another request changed the lock row after this transaction's snapshot (REPEATABLE READ). Most
            # often it is this holder's own refresh: the ~30 s heartbeat beside a save (production's #1652
            # failure). But a release followed by another user's first edit, or another user's takeover at the
            # 120 s boundary, fails the same way, and this snapshot cannot tell them apart (as in Branch 1). So
            # the row as committed is read on a second connection: only when it still names this user does the
            # request go on, its refresh already done by that other request. Anything else (another holder, or
            # no row after a release) still fails the request, as before. ROLLBACK TO SAVEPOINT keeps the
            # caller's transaction usable either way. The advisory lock, taken before that read, holds off any
            # release or takeover until this request commits, as the refresh's row lock would have.
            frappe.db.rollback(save_point=_REFRESH_SAVEPOINT)
            _hold_until_commit(name)
            if _committed_holder(name) != user:
                raise
        return "refreshed"

    # -- Branch 4: OTHER + STALE -> takeover -------------------------------------------
    if _is_stale(lock, now):
        _hold_until_commit(name)
        frappe.db.set_value(
            _LOCK, name, {"locked_by": user, "last_edit_at": now}, update_modified=False
        )
        return "took_over"

    # -- Branch 3: OTHER + FRESH -> reject (writes nothing) ----------------------------
    holder_name = _get_user_full_name(lock["locked_by"])
    frappe.throw(
        f"{marker}: This sheet is being {activity} by {holder_name}. "
        f"Your change was not saved. Reload once they finish to continue.",
        title="Sheet locked",
    )


def release(boq: str, sheet_name: str, version, user: str, is_admin: bool = False) -> str | None:
    """Release the single-editor lock (A2 / ADR-0011). Returns:
      "released"          -- the holder released their own lock,
      "released_by_admin" -- an admin force-released another user's lock (D5),
      None                -- no lock, or held by another non-admin (no-op).
    Idempotent + tolerant (safe for a sendBeacon on tab close): deletes the lock row so
    the identity is free again. Enforcement-gated: a no-op when the break-glass is off."""
    if not _locks_enabled():
        return None
    lock = _read_lock(boq, sheet_name, version)
    if lock is None:
        return None
    if lock["locked_by"] != user and not is_admin:
        return None
    name = _lock_identity(boq, sheet_name, version)
    _hold_until_commit(name)
    frappe.db.delete(_LOCK, {"name": name})
    return "released" if lock["locked_by"] == user else "released_by_admin"


def fresh_locks_for_boqs(boq_names, now=None) -> list[dict]:
    """Every lock on these BoQs that is still FRESH -- someone is editing a sheet right now.

    PURE READ (never acquires/mutates). Used to refuse a Merge / Undo while a BoQ is being edited
    (ADR-0038). Draft tier (`committed_version` 0) = the Configure / Review screens; 1 and up =
    the Pricing screen. A stale row (no edit or heartbeat for LOCK_STALE_SECONDS) is someone who
    left or crashed, so it is skipped. Each row: boq, sheet_name (VERBATIM), committed_version,
    locked_by, holder_name, seconds_ago.
    """
    if not boq_names:
        return []
    now = now or now_datetime()
    rows = frappe.get_all(
        _LOCK,
        filters={"boq": ["in", list(boq_names)]},
        fields=["boq", "sheet_name", "committed_version", "locked_by", "last_edit_at"],
        order_by="boq asc, sheet_name asc",
    )
    return [
        {
            **row,
            "holder_name": _get_user_full_name(row["locked_by"]),
            "seconds_ago": int((now - get_datetime(row["last_edit_at"])).total_seconds()),
        }
        for row in rows
        if not _is_stale(row, now)
    ]


def read_lock_info(boq: str, sheet_name: str, version, user: str, now) -> dict | None:
    """The structured lock_info for get_priced_rows -- PURE READ (never acquires/mutates).

    Returns None when the sheet+version is FREE (no lock row), else:
      {locked_by_user, locked_by_name, is_locked_by_me, last_edit_at (iso), is_stale}."""
    lock = _read_lock(boq, sheet_name, version)
    if lock is None:
        return None
    last_edit = lock.get("last_edit_at")
    return {
        "locked_by_user": lock["locked_by"],
        "locked_by_name": _get_user_full_name(lock["locked_by"]),
        "is_locked_by_me": lock["locked_by"] == user,
        "last_edit_at": last_edit.isoformat() if hasattr(last_edit, "isoformat") else (last_edit or None),
        "is_stale": _is_stale(lock, now),
    }
