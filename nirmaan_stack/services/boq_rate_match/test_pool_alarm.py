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
import time
from datetime import timedelta
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from nirmaan_stack.services.boq_rate_match import pool as P
from nirmaan_stack.services.boq_rate_match import pool_alarm as A
from nirmaan_stack.services.boq_rate_match import pool_autobuild as AB


class TestPoolAlarm(FrappeTestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="pool_alarm_test_")
        self.path = os.path.join(self.dir, "boq_rate_match", f"match_pool_v{P.POOL_FORMAT}.pkl")
        os.makedirs(os.path.dirname(self.path))
        self.now = frappe.utils.now_datetime()     # Frappe's clock, stopped here for every check
        clock = patch.object(frappe.utils, "now_datetime", return_value=self.now)
        clock.start()
        self.addCleanup(clock.stop)

    def tearDown(self):
        frappe.db.rollback()
        shutil.rmtree(self.dir, ignore_errors=True)

    def _mark(self, minutes_ago, migrating=True):
        at = self.now - timedelta(minutes=minutes_ago)
        mark = {"migrating": True} if migrating else {"oid": 1}
        with open(self._mark_path(), "w", encoding="utf-8") as f:
            json.dump({**mark, "at": str(at)}, f)
        return str(at)

    def _mark_path(self):
        return os.path.join(os.path.dirname(self.path), AB.MARK_NAME)

    def _check(self, env="production"):
        with patch.object(P, "pool_path", return_value=self.path), patch.dict(frappe.conf, {"nirmaan_env": env}):
            return A.check_pool_alarms()

    def _rows(self):
        return frappe.get_all("Error Log", filters={"creation": [">=", self.now],"method": ["like", "Match pool%"]},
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

    def _pool_file(self, hours_ago):
        with open(self.path, "wb") as f:
            f.write(b"x")
        when = time.time() - hours_ago * 3600
        os.utime(self.path, (when, when))

    def test_a_pool_file_more_than_a_day_old_writes_one_row_per_file(self):
        self._mark(0, migrating=False)
        self._pool_file(25)
        self._check()
        self._check()
        rows = self._rows()
        self.assertEqual(len(rows), 1)
        self.assertIn("more than 1 day old", rows[0].method)
        self._pool_file(1)                          # a build lands
        self._check()
        self._pool_file(30)                         # that file too goes stale (a different build)
        self._check()
        self.assertEqual(len(self._rows()), 2)

    def test_a_pool_file_younger_than_a_day_writes_nothing(self):
        self._mark(0, migrating=False)
        self._pool_file(23)
        self._check()
        self.assertEqual(self._rows(), [])

    def test_a_dev_site_writes_nothing(self):
        self._mark(120)
        self._pool_file(48)
        self.assertEqual(self._check(env="dev"), [])
        self.assertEqual(self._rows(), [])

    def test_the_check_never_raises(self):
        self.assertEqual(self._check(), [])         # no mark and no pool file (a fresh deploy)
        with open(self._mark_path(), "w", encoding="utf-8") as f:
            f.write("{not json")
        self._pool_file(48)
        titles = self._check()                      # an unreadable mark still lets the pool-age alarm run
        self.assertEqual(len(titles), 1)
        self.assertIn("more than 1 day old", titles[0])
        with patch.object(frappe.db, "exists", side_effect=RuntimeError("db down")):
            self.assertEqual(self._check(), [])

    def test_a_mark_that_is_no_object_or_has_no_time_is_no_held_gate_and_no_failure(self):
        for body in ("[1, 2]", json.dumps({"migrating": True})):
            with open(self._mark_path(), "w", encoding="utf-8") as f:
                f.write(body)
            with patch.object(A, "_log_failure") as failed:
                self.assertEqual(self._check(), [])
            failed.assert_not_called()


class TestHealerRunsTheAlarm(FrappeTestCase):
    """tasks/match_run_healer.heal_stale_match_runs: the scheduler's call runs the alarm beside the auto-build check;
    a failure of either never stops the other or the healing."""

    def _heal(self, autobuild=None, alarm=None, boqs=None):
        from nirmaan_stack.tasks import match_run_healer as H
        with patch.object(AB, "autobuild_pool", side_effect=autobuild, return_value={}) as ab, \
                patch.object(A, "check_pool_alarms", side_effect=alarm, return_value=[]) as al, \
                patch.object(H.frappe, "get_all", return_value=[]), patch.object(H.frappe, "log_error") as le:
            healed = H.heal_stale_match_runs(boqs=boqs)
        return healed, ab, al, le

    def test_the_schedulers_call_runs_the_alarm_once_and_a_narrowed_call_does_not(self):
        healed, ab, al, _le = self._heal()
        self.assertEqual(healed, [])
        ab.assert_called_once_with()
        al.assert_called_once_with()
        _h, _ab, al, _le = self._heal(boqs=["NONE"])
        al.assert_not_called()

    def test_a_failing_auto_build_check_still_runs_the_alarm_and_the_reverse(self):
        healed, _ab, al, le = self._heal(autobuild=RuntimeError("boom"))
        self.assertEqual(healed, [])
        al.assert_called_once_with()
        le.assert_called_once()
        healed, ab, _al, le = self._heal(alarm=RuntimeError("boom"))
        self.assertEqual(healed, [])
        ab.assert_called_once_with()
        le.assert_called_once()

    def test_a_failing_healing_still_runs_the_alarm(self):
        from nirmaan_stack.tasks import match_run_healer as H
        with patch.object(H, "_heal", side_effect=RuntimeError("db gone")), \
                patch.object(H, "_pool_autobuild_check"), \
                patch.object(A, "check_pool_alarms", return_value=[]) as al:
            with self.assertRaises(RuntimeError):
                H.heal_stale_match_runs()
        al.assert_called_once_with()


class TestTheAlarmRowOutlivesAFailedHealing(FrappeTestCase):
    """#1794 leftover: the scheduler rolls back a job that raised, and a DB error aborts the transaction. The alarm's
    row and the auto-build check's own failure row are each committed in a transaction of their own, so a healing
    that raised (after aborting the transaction) loses neither. Real commits: the rows a test writes are deleted, by
    name, in its cleanup."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="pool_alarm_heal_test_")
        self.path = os.path.join(self.dir, "boq_rate_match", f"match_pool_v{P.POOL_FORMAT}.pkl")
        os.makedirs(os.path.dirname(self.path))
        since = frappe.utils.now_datetime() - timedelta(minutes=61)
        with open(os.path.join(os.path.dirname(self.path), AB.MARK_NAME), "w", encoding="utf-8") as f:
            json.dump({"migrating": True, "at": str(since)}, f)
        self.gate_title = f"Match pool: a migrate has held the pool gate closed since {str(since)[:19]}"
        self.start = frappe.utils.now_datetime()

    def tearDown(self):
        # Roll back first (a failed test may have left the transaction aborted), then delete exactly this test's
        # rows -- the gate row by its title (it names this test's mark time to the second), the auto-build row by
        # the error this test raised -- each in its own try and commit, and report any that stayed.
        frappe.db.rollback()
        mine = [*frappe.get_all("Error Log", filters={"creation": [">=", self.start], "method": self.gate_title},
                                pluck="name"),
                *frappe.get_all("Error Log", filters={"creation": [">=", self.start],
                                                      "method": "Match pool auto-build check failed",
                                                      "error": ["like", "%failed after a DB error%"]}, pluck="name")]
        left = []
        for name in mine:
            try:
                frappe.delete_doc("Error Log", name, ignore_permissions=True, force=True)
                frappe.db.commit()
            except Exception as e:  # noqa: BLE001 -- report it, and still try the rest
                frappe.db.rollback()
                left.append(f"{name}: {e}")
        shutil.rmtree(self.dir, ignore_errors=True)
        if left:
            print(f"pool alarm test: Error Log rows not cleaned up: {left}")

    @staticmethod
    def _abort_then_raise(*_a, **_k):
        try:
            frappe.db.sql('select no_such_column from "tabError Log"')
        except Exception:  # noqa: BLE001 -- the point is the aborted transaction it leaves
            pass
        raise RuntimeError("failed after a DB error")

    def _run_as_the_scheduler(self, heal=None, autobuild=None):
        from nirmaan_stack.tasks import match_run_healer as H
        with patch.object(P, "pool_path", return_value=self.path), \
                patch.dict(frappe.conf, {"nirmaan_env": "production"}), \
                patch.object(H, "_heal", side_effect=heal, return_value=[]), \
                patch.object(AB, "autobuild_pool", side_effect=autobuild, return_value={}):
            with self.assertRaises(RuntimeError):
                H.heal_stale_match_runs()
        frappe.db.rollback()                        # what the scheduler does to a job that raised

    def _titles(self):
        return set(frappe.get_all("Error Log", filters={"creation": [">=", self.start]}, pluck="method"))

    def test_a_healing_that_aborted_the_transaction_and_raised_keeps_the_alarm_row(self):
        self._run_as_the_scheduler(heal=self._abort_then_raise)
        self.assertIn(self.gate_title, self._titles())

    def test_an_auto_build_check_that_aborted_the_transaction_keeps_its_failure_row_and_the_alarm_row(self):
        self._run_as_the_scheduler(heal=self._abort_then_raise, autobuild=self._abort_then_raise)
        titles = self._titles()
        self.assertIn("Match pool auto-build check failed", titles)
        self.assertIn(self.gate_title, titles)
