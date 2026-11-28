# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt
"""THE POOL ALARM (#1794; owner 2026-11-28).

    check_pool_alarms() -> [the Error Log titles this call wrote]

A failed migrate leaves the migrate gate (pool_autobuild.site_ready) closed, and a closed gate or a build that keeps
failing leaves users on a stale pool; nothing said so. The 5-minute match healer runs this check, which writes ONE
Error Log row (no notification) per EPISODE of:

  the gate held     the migrate mark says "migrating" with an `at` more than 60 minutes ago (a migrate that died, or
                    one still running): the title names the cause and the mark's `at`.
"""
import datetime
import json

import frappe

GATE_ALARM_AFTER_SEC = 3600


def check_pool_alarms():
    return [title for title in (_gate_alarm(),) if title and _log_once(title)]


def _gate_alarm():
    from nirmaan_stack.services.boq_rate_match import pool_autobuild as AB

    with open(AB.mark_path(), encoding="utf-8") as f:
        mark = json.load(f)
    if not mark.get("migrating"):
        return None
    since = frappe.utils.get_datetime(mark["at"])
    if (frappe.utils.now_datetime() - since).total_seconds() <= GATE_ALARM_AFTER_SEC:
        return None
    return f"Match pool: a migrate has held the pool gate closed since {mark['at'][:19]}"


def _log_once(title):
    if frappe.db.exists("Error Log", {"method": title}):
        return False
    frappe.log_error(title=title, message=title)
    return True
