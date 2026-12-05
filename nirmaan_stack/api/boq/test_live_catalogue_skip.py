"""#1785, LIVE: the skip a live-catalogue version test takes, on the env's own HVAC catalogue. Read-only."""
import unittest

from frappe.tests.utils import FrappeTestCase

from nirmaan_stack.api.boq.test_live_catalogue_version import (_hvac_assets, live_hvac_version,
                                                               skip_unless_live_hvac_at_least)


class TestLiveSkip(FrappeTestCase):
    """LIVE: the skip as a version test takes it, on the env's own catalogue."""

    def test_a_test_needing_v1_runs_on_any_env(self):
        skip_unless_live_hvac_at_least(self, 1)

    def test_a_test_needing_a_version_past_every_asset_skips_naming_the_version_held(self):
        past = _hvac_assets()[0][0] + 1
        held = live_hvac_version()
        if held is None:   # a catalogue equal to no asset never skips: the version test runs and shows what is wrong
            skip_unless_live_hvac_at_least(self, past)
            return
        with self.assertRaises(unittest.SkipTest) as cm:
            skip_unless_live_hvac_at_least(self, past)
        self.assertEqual(str(cm.exception), "needs the live HVAC catalogue at v%d or newer; this env holds v%d" % (past, held))
