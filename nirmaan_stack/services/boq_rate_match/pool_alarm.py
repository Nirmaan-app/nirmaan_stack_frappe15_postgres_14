# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt
"""THE POOL ALARM (#1794; owner 2026-11-28).

    check_pool_alarms() -> [the Error Log titles this call wrote]

A failed migrate leaves the migrate gate (pool_autobuild.site_ready) closed, and a closed gate or a build that keeps
failing leaves users on a stale pool; nothing said so. The 5-minute match healer runs this check, which writes ONE
Error Log row (no notification) per EPISODE of:

  the gate held     the migrate mark says "migrating" with an `at` more than 60 minutes ago (a migrate that died, or
                    one still running): the title names the cause and the mark's `at`.
  a stale pool      the pool file's mtime (the age pool.is_fresh already trusts) is more than POOL_MAX_AGE_SEC (1 day)
                    old: the title names that build time. A missing file is the auto-build check's case, not this one.

ONE ROW PER EPISODE, with nothing written but that row: the episode is in the title (the mark's `at`, which
before_migrate stamps anew on every migrate; the file's mtime, which every build changes), and a row with that title
already in Error Log means no new one. So the gate opening and closing again past 60 minutes, or a new build going
stale, is a new title and a new row. (Log Settings' Error Log clean-up, 30 days by default, lets a longer episode
write again once its row is cleared.)

Never on a dev site (`nirmaan_env == "dev"`): a dev env's scheduler is paused and no build follows its migrate, so
its pool is built by hand if at all, and its age says nothing. Each alarm is guarded on its own: one that
fails is logged to the `boq_rate_match` log and the other still runs; the call never raises.
"""
import datetime
import os
import time

import frappe

GATE_ALARM_AFTER_SEC = 3600


def check_pool_alarms():
    """Write the Error Log row of each alarm whose episode has none yet (above). -> the titles written. Never raises."""
    if frappe.conf.get("nirmaan_env") == "dev":
        return []
    written = []
    for alarm in (_gate_alarm, _pool_age_alarm):
        try:
            title = alarm()
            if title and _log_once(title):
                written.append(title)
        except Exception:  # noqa: BLE001 -- an alarm check never stops the healer or the other alarm
            _log_failure(alarm.__name__)
    return written


def _log_failure(name):
    from nirmaan_stack.services.boq_rate_match.pool_autobuild import logger
    logger().exception("match pool alarm: %s failed", name)


def _pool_age_alarm():
    from nirmaan_stack.services.boq_rate_match import pool as P

    try:
        mtime = os.stat(P.pool_path()).st_mtime
    except FileNotFoundError:
        return None
    if time.time() - mtime <= P.POOL_MAX_AGE_SEC:
        return None
    built = frappe.utils.convert_utc_to_system_timezone(
        datetime.datetime.fromtimestamp(mtime, tz=datetime.timezone.utc)).strftime("%Y-%m-%d %H:%M:%S")
    return f"Match pool: the pool file is more than 1 day old (built {built})"


def _gate_alarm():
    from nirmaan_stack.services.boq_rate_match import pool_autobuild as AB

    try:
        mark = AB.read_mark()
    except FileNotFoundError:
        return None             # no migrate has run on this folder yet: the gate's own refusal, not a held gate
    at = mark.get("at")
    if not mark.get("migrating") or not at:
        return None             # no "since" to name: no episode to tell apart
    if (frappe.utils.now_datetime() - frappe.utils.get_datetime(at)).total_seconds() <= GATE_ALARM_AFTER_SEC:
        return None
    return f"Match pool: a migrate has held the pool gate closed since {at[:19]}"


def _log_once(title):
    if frappe.db.exists("Error Log", {"method": title}):
        return False
    frappe.log_error(title=title, message=title)
    return True
