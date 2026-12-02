# BoQ pricing lock: the holder's heartbeat beside their own saves

On the BoQ pricing editor the first rate a user types takes the sheet's single-editor lock. While they hold it, the
open screen sends a heartbeat about every 30 seconds to keep the lock fresh. A heartbeat and a rate save that the
holder sends at the same moment both answer 200, the save lands, and the lock stays theirs (#1652). A heartbeat that
fails shows nothing on screen.

## Sub-features

`failed-heartbeat`: the walk answers the next heartbeat with the 500 that production sent for #1652 (`exc_type`
`SerializationFailure`), waits past it, and records every toast, alert and error line on screen in
`failed-heartbeat.txt`. It reports what it saw. It does not judge it.

`overlap`: each rate save the screen sends also sends two heartbeats at that moment, through a wrapper on the page's
own XHR that carries its CSRF token. Row 7's rate is retyped `--rounds` times (10 by default). Every save and every
heartbeat must answer 200 (`overlap.json`), no error may show on screen, and the DB (`db.txt`) must hold the last rate
typed as row 7's current price, the lock held by the user, and no `SerializationFailure` in the Error Log since the
walk started. Whether a given round hits the race depends on timing. The two-connection tests in
`api/boq/wizard/test_pricing.py` pin the race itself, as well as a release or takeover that waits for a holder's save
in flight and a save that overlaps the lock's release (it fails and writes nothing).

## How to get to it (user POV)

As an Estimates Executive: sidebar `Projects` -> search the project -> its `BoQ` tab -> `Edit BoQ` on `Merged rows
pricing walk` -> the hub's `Tendering` button. Type a rate on row 7.

## Driving it with drive.py

Seed once: `devenv.sh script <task> BIN/boq_merged_rows_pricing_seed.py` (prints `BOQ` and `PROJECT`; idempotent, and
it frees the lock its own formula save took). Set a test password on the env only:
`devenv.sh run <task> set-password <email> <pw>`. Then:

`python3 BIN/walk_boq_pricing_lock_refresh.py --task <task> --user <email> --password <pw> --boq <BOQ> --project
"<PROJECT>" [--part failed-heartbeat|overlap|all] [--rounds 10]`

DB read: `BIN/boq_pricing_lock_db.py` (`LOCKS`, `PRICES`, `ERRORS` lines, saved as `db.txt`). Evidence goes to
`~/claude-artifacts/verify/<task>/<UTC stamp>/`. It exits 1 on any miss.

## Gotchas

- The overlap wrapper is installed before the first rate is typed. On a free sheet, the first save therefore races
  the screen's own edit-intent `acquire_pricing_lock` and the two injected heartbeats at the lock row's insert. On
  2026-12-02 at 872c37a5f the save lost that race (417, `BOQ_PRICING_LOCKED: This sheet was just locked by another
  editing session`), the screen showed `This sheet was taken over by another user`, and the walk timed out on the
  read-only rate box. A rerun with the lock already held by the user passed. #1652 covers only a lock already held.
- Realtime (Socket.IO) is not served on an env, so the walk never sees `boq:lock_changed`; the heartbeat and save
  responses are what it asserts.
- The failed-heartbeat part waits 34 seconds for the next heartbeat, so a full run takes about a minute.
