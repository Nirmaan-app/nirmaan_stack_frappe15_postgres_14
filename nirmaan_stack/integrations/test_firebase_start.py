"""Firebase starts on the first push, with the machine's Google login, and never when the app loads.

MOCKED THROUGHOUT: `firebase_admin.messaging.send` is patched for every push, so no real push is sent
and Google is never asked for a login. Each push test starts and ends with no default Firebase app,
the state of a process that has only loaded the app.
"""
import json
import os
import subprocess
import sys
import unittest
from unittest.mock import MagicMock, patch

import firebase_admin
from firebase_admin import credentials
import frappe
from frappe.tests.utils import FrappeTestCase

import nirmaan_stack
from nirmaan_stack.integrations.Notifications import pr_notifications

TOKEN = "TEST_FAKE_TOKEN_never_sent"

LOAD_THE_APP = """
import json, sys
sys.path.insert(0, sys.argv[1])
import firebase_admin, nirmaan_stack
print(json.dumps({"code": nirmaan_stack.__file__, "apps": sorted(firebase_admin._apps)}))
"""


def _default_app():
    """The default Firebase app, or None when none is started."""
    try:
        return firebase_admin.get_app()
    except ValueError:
        return None


def _stop_default_app():
    app = _default_app()
    if app:
        firebase_admin.delete_app(app)


class TestLoadingTheApp(unittest.TestCase):

    def test_loading_the_app_starts_no_firebase_app(self):
        # A fresh interpreter, because this one loaded the app long ago and may have pushed since.
        # -I drops PYTHONPATH, so the folder this checkout's code was loaded from goes first by hand.
        app_folder = os.path.dirname(os.path.dirname(nirmaan_stack.__file__))
        run = subprocess.run([sys.executable, "-I", "-c", LOAD_THE_APP, app_folder],
                             capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        loaded = json.loads(run.stdout.splitlines()[-1])
        self.assertEqual(loaded["code"], nirmaan_stack.__file__, "the fresh interpreter loaded another checkout")
        self.assertEqual(loaded["apps"], [])


class TestTheFirstPush(FrappeTestCase):

    def setUp(self):
        sender = patch.object(pr_notifications.messaging, "send", return_value="mock-id")
        self.send = sender.start()
        self.addCleanup(sender.stop)
        push_on = patch.dict(frappe.conf, {"disable_push": 0})
        push_on.start()
        self.addCleanup(push_on.stop)
        _stop_default_app()
        self.addCleanup(_stop_default_app)

    def _push(self):
        pr_notifications.send_firebase_notification(TOKEN, "Title", "Body", "/x")

    def _started_app(self):
        app = _default_app()
        self.assertIsNotNone(app, "the push started no Firebase app")
        return app

    def test_the_first_push_starts_firebase_with_the_machines_google_login(self):
        self._push()
        self.send.assert_called_once()
        self.assertIsInstance(self._started_app().credential, credentials.ApplicationDefault)

    def test_a_second_push_reuses_the_started_app(self):
        self._push()
        app = self._started_app()
        self._push()
        self.assertIs(self._started_app(), app)
        self.assertEqual(self.send.call_count, 2)

    def test_two_first_pushes_at_once_share_one_app(self):
        start = firebase_admin.initialize_app

        def start_after_the_other_thread(*args, **kwargs):
            start()  # the other thread's first push starts the default app in between
            return start(*args, **kwargs)

        with patch.object(firebase_admin, "initialize_app", side_effect=start_after_the_other_thread):
            self._push()
        self.send.assert_called_once()
        self.assertIsInstance(self._started_app().credential, credentials.ApplicationDefault)

    def test_a_push_whose_firebase_start_fails_is_logged_and_never_raises(self):
        logger = MagicMock()
        with patch.object(firebase_admin, "initialize_app", side_effect=ValueError("no start")), \
                patch.object(pr_notifications.frappe, "logger", return_value=logger):
            self._push()  # the caller's transaction must survive this
        self.send.assert_not_called()
        logger.error.assert_called_once()
