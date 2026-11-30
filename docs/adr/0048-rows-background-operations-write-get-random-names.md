# ADR 0048 — Rows that background operations write get random names, not counted numbers

**Status:** Accepted · 2026-11-08 (grill with the owner, Q12 and Q19) · Spec #1654

Every connection runs at REPEATABLE READ (`frappe/database/postgres/database.py:186`), and a counted name such as
`BRCT-.YY.-.#####` is taken from one row of `tabSeries` under `SELECT ... FOR UPDATE` (`frappe/model/naming.py:396`).
When two transactions overlap and both take a number from the same series, the later one fails with
`SerializationFailure` once the first commits, however late it asks, and Frappe does not retry it. On prod this failed
11 classify operations in the 3 hours two `long` workers ran (2026-10-17), and with one worker it already fails
action-item reconciles (#1651) and pricing saves (#1652).

We decided that the high-volume rows background operations write, whose names no user sees or types, are named by
`hash` (random, from `frappe.generate_hash`, no shared table): BoQ Review Row, BoQ Row Category, BoQ Rate Suggestion
Run, BoQ Rate Match Run, and BoQ Cell Pricing and Project Action Item once their readers are checked the same way.
Existing rows keep their counted names. Rows whose number users see (BOQs, `BOQ-.YY.-`) keep the counter and take a
session-level advisory lock per series around the operation instead.

We measured four fixes on a dev env, 10 runs each of two concurrent clones at 2 workers (today: 0 of 10 both
succeed): an advisory lock inside the transaction (0/10, the snapshot is already stale), a session advisory lock
(10/10), retry via `RetryBackgroundJobError` (10/10, but RQ then records every retried success as failed), one lock per
kind (10/10, but it serializes operations that do not clash), and random names (10/10, and the only one that also
covers web requests). On the owner's incident, two classify engines from one click at 2 workers: 0/5 today, 10/10
with random names, the click finishing in 24.9 s against 48.2 s with one worker.

The cost: these names are no longer in creation order and carry no year; nothing reads them that way today (no
`order_by name`, no Link field, no screen shows them; the only stored copy, `BoQ Nodes.review_row_name`, is written
and never read). The change goes through Frappe's doctype tooling, never a hand edit of the doctype JSON. The investigation's evidence is summarised in spec #1654.

The clash needs only two overlapping transactions, so random names remove it for any number of `long` workers. The
session lock serializes BoQ creation across all workers, so with N workers up to N-1 BoQ-creating operations may
wait, each holding a worker (2026-11-18 re-triage).

## Amendment (2026-11-19): three more doctypes, and how long a template create waits

#1719 named three more doctypes by `hash` the same way, after the same reader search: Outflow Row Match, Expense Bill
and Nirmaan Attachments. Their rows are written by background operations and by many web requests, which a lock
held only by the operations would not cover. Nirmaan Attachments had been named in its controller
(`ATT-<project>-` through `getseries`); that `autoname()` is gone, and the BoQ upload no longer takes the
attachment-series lock #1659 had added. Nine doctypes are now named by `hash` in all; residence check N1 lists them.

Creating a BoQ from a template takes the BoQ series lock in the web request, to insert the counted BoQ and start its
clone operation (`api/boq/wizard/create_from_template`, `_BOQ_LOCK_WAIT_SEC`). An upload holds that lock for its
whole run, so the request waits at most 15 seconds for it, then refuses with "Another BoQ is being created right
now. Try again in a minute." A worker waits without limit.

## Amendment (2026-11-30): the session lock also keeps action-item reconciles of one project apart

Random names did not end the action-item clash (#1651). On prod, from the 2026-11-26 deploy with 3 `long` workers,
the reconcile failed 20 times in about 4.3 days, and none of the failures was on a name. Sixteen were
`UniqueValidationError` on the `dedup_key` index: after its insert hit the other reconcile's row, the duplicate
fallback could not see that row at REPEATABLE READ and inserted again. Four were `SerializationFailure` on the
update that resolves a row both reconciles changed. Both need two reconciles of one project at once. The queued
job's dedupe does not prevent that: the nightly sweep (`reconcile.py`) and the CEO Hold recheck
(`tasks/ceo_hold_recheck.py`) call the reconcile directly, beside it.

We decided that one reconcile runs per project at a time. `reconcile_project_action_items` holds
`session_lock("project_action_items:<project>")`, the same session-level advisory lock taken between two commits, so
the second reconcile waits and then reads a fresh snapshot that holds the first one's rows. `session_lock` in
`services/series_lock.py` takes the lock for any key; `series_lock(series)` is `session_lock` on
`naming_series:<series>` and behaves as before for its BoQ callers. Only series locks record their waits in
`recent_waits()`.

We measured two fixes with a two-connection test (`test_reconcile`) that fails both ways on the old code: this lock,
and rerunning the whole reconcile in a fresh transaction on either error. Both passed. The lock was kept because it
removes the overlap instead of retrying through it, so sustained overlap cannot use up a retry budget and no work is
repeated, and a retry would also swallow a duplicate raised by a future bug.

The cost: a second reconcile of the same project now holds its worker while it waits for the first. None is dropped:
a test commits a change while the first reconcile is paused and checks the second one applies it.
