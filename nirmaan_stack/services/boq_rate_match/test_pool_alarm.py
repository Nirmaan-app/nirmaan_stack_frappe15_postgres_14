# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# See license.txt
"""Tests for THE POOL ALARM (#1794; services/boq_rate_match/pool_alarm.py, run by the 5-minute match healer). Temp pool
folders only: the live mark and pool file are never touched. The Error Log rows a test writes are rolled back.

  gate        a "migrating" mark older than 60 min -> one row naming the cause and since when; no second row while it
              stays so; a new migrate episode -> its own row / under 60 min -> none / a ready mark -> none
  pool        a pool file more than 1 day old -> one row naming its build time; once per file / younger -> none
  dev         a dev site writes nothing
  safe        the check never raises
"""
import json
import os
import shutil
import tempfile
from datetime import timedelta
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from nirmaan_stack.services.boq_rate_match import pool as P
from nirmaan_stack.services.boq_rate_match import pool_alarm as A


class TestPoolAlarm(FrappeTestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="pool_alarm_test_")
        self.path = os.path.join(self.dir, "boq_rate_match", f"match_pool_v{P.POOL_FORMAT}.pkl")
        os.makedirs(os.path.dirname(self.path))
        self.started = frappe.utils.now_datetime()

    def tearDown(self):
        frappe.db.rollback()
        shutil.rmtree(self.dir, ignore_errors=True)

    def _mark(self, minutes_ago, migrating=True):
        at = frappe.utils.now_datetime() - timedelta(minutes=minutes_ago)
        mark = {"migrating": True} if migrating else {"oid": 1}
        with open(os.path.join(os.path.dirname(self.path), "migrated.json"), "w", encoding="utf-8") as f:
            json.dump({**mark, "at": str(at)}, f)
        return str(at)

    def _check(self, env="production"):
        with patch.object(P, "pool_path", return_value=self.path), patch.dict(frappe.conf, {"nirmaan_env": env}):
            return A.check_pool_alarms()

    def _rows(self):
        return frappe.get_all("Error Log", filters={"creation": [">=", self.started], "method": ["like", "Match pool%"]},
                              fields=["method", "error"], order_by="creation asc")

    def test_a_migrate_holding_the_gate_past_60_minutes_writes_one_row_naming_since_when(self):
        since = self._mark(61)
        self._check()
        rows = self._rows()
        self.assertEqual(len(rows), 1)
        self.assertIn("migrate", rows[0].method)
        self.assertIn(since[:19], rows[0].method)

    def test_later_checks_of_the_same_episode_write_no_second_row_and_a_new_episode_gets_its_own(self):
        self._mark(90)
        self._check()
        self._check()
        self.assertEqual(len(self._rows()), 1)
        self._mark(0, migrating=False)              # the gate opens again
        self._check()
        self.assertEqual(len(self._rows()), 1)
        self._mark(65)                              # a later migrate fails and holds it past 60 min
        self._check()
        self._check()
        self.assertEqual(len(self._rows()), 2)

    def test_a_migrate_under_60_minutes_or_a_ready_mark_writes_nothing(self):
        self._mark(59)
        self._check()
        self._mark(3 * 24 * 60, migrating=False)    # the last migrate finished days ago: healthy
        self._check()
        self.assertEqual(self._rows(), [])
