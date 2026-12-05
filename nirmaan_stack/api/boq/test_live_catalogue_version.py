"""Live-catalogue version tests (#1785): the version of the HVAC catalogue an env holds, read by content, and the skip a
test that asserts the live catalogue takes on an env older than the load it asserts. Shared: import it, never copy it.
The pure tests below run under `devenv.sh unit`; the live skip is tested in `test_live_catalogue_skip`."""
import functools
import json
import os
import re
import unittest

_HVAC_ASSET = re.compile(r"^rate_master_hvac_all_v(\d+)\.json$")


def _canon(value):
    return json.dumps(value, sort_keys=True)


def _catalogue_is_asset(live, asset):
    """The live catalogue is this asset: its active configs equal the asset's whole, and its active items are the asset's
    items, each equal on every field the asset states."""
    if {c["category_id"]: _canon(c) for c in live["category_configs"]} != {c["category_id"]: _canon(c) for c in asset["category_configs"]}:
        return False
    held = {i["item_uid"]: i for i in live["items"]}
    if set(held) != {i["item_uid"] for i in asset["items"]}:
        return False
    return all(_canon(held[i["item_uid"]].get(k)) == _canon(v) for i in asset["items"] for k, v in i.items())


def version_held(live, assets):
    """The version of the newest asset in `assets` ((version, asset) pairs, newest first) the live catalogue is, or None."""
    return next((n for n, asset in assets if _catalogue_is_asset(live, asset)), None)


def skip_reason(needed, held):
    """Why a test that needs the live catalogue at v`needed` skips on an env holding v`held`; None when it must run.
    Only an older catalogue skips: an equal or newer one, or one equal to no asset (`held` None), runs the assertion."""
    if held is None or held >= needed:
        return None
    return "needs the live HVAC catalogue at v%d or newer; this env holds v%d" % (needed, held)


@functools.lru_cache(maxsize=1)
def _hvac_assets():
    """Every committed HVAC asset as (version, asset), newest first. The files never change while a run lasts."""
    data = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "services", "boq_rate_master", "data")
    found = [(int(m.group(1)), f) for f in os.listdir(data) for m in [_HVAC_ASSET.match(f)] if m]
    out = []
    for n, f in sorted(found, reverse=True):
        with open(os.path.join(data, f), encoding="utf-8") as fh:
            out.append((n, json.load(fh)))
    return out


def live_hvac_version():
    """The version of the newest committed HVAC asset the env's live HVAC catalogue is (see `_catalogue_is_asset`), or None."""
    from nirmaan_stack.services.boq_rate_master import exporter

    return version_held(exporter.build_asset("HVAC"), _hvac_assets())


def skip_unless_live_hvac_at_least(test, needed):
    """#1785: skip `test` when the env's live HVAC catalogue is older than v`needed`, the newest load its assertion
    reads. Equal, newer, or a catalogue equal to no asset: the test runs, so a skip never hides a wrong catalogue."""
    reason = skip_reason(needed, live_hvac_version())
    if reason:
        test.skipTest(reason)


def _cfg(cid, **kw):
    return {"category_id": cid, "list_spec": kw}


def _item(uid, **kw):
    return {"item_uid": uid, "kind": "hvac_x_item", **kw}


class TestVersionHeld(unittest.TestCase):
    """Which catalogue asset a live catalogue is."""

    def test_the_newest_asset_the_live_catalogue_equals_is_the_version_held(self):
        v1 = {"category_configs": [_cfg("a", n=1)], "items": [_item("i1", rates={"r": 1})]}
        v2 = {"category_configs": [_cfg("a", n=2)], "items": [_item("i1", rates={"r": 1})]}
        v3 = {"category_configs": [_cfg("a", n=2)], "items": [_item("i1", rates={"r": 1}), _item("i2")]}
        live = {"category_configs": [_cfg("a", n=2)], "items": [_item("i1", rates={"r": 1})]}
        self.assertEqual(version_held(live, [(3, v3), (2, v2), (1, v1)]), 2)

    def test_a_field_the_asset_does_not_state_is_not_compared_but_one_it_states_is(self):
        v1 = {"category_configs": [_cfg("a")], "items": [_item("i1", unit="Nos")]}
        v2 = {"category_configs": [_cfg("a")], "items": [_item("i1", unit="Nos", item_notes="one price")]}
        live = {"category_configs": [_cfg("a")], "items": [_item("i1", unit="Nos", labels={"x": "y"})]}
        self.assertEqual(version_held(live, [(2, v2), (1, v1)]), 1)

    def test_a_catalogue_equal_to_no_asset_holds_no_version(self):
        v1 = {"category_configs": [_cfg("a", n=1)], "items": []}
        live = {"category_configs": [_cfg("a", n=9)], "items": []}
        self.assertIsNone(version_held(live, [(1, v1)]))


class TestSkipReason(unittest.TestCase):
    """Only an older catalogue skips."""

    def test_an_older_catalogue_skips_naming_both_versions(self):
        self.assertEqual(skip_reason(79, 76), "needs the live HVAC catalogue at v79 or newer; this env holds v76")

    def test_an_equal_newer_or_unknown_catalogue_runs_the_assertion(self):
        self.assertIsNone(skip_reason(79, 79))
        self.assertIsNone(skip_reason(79, 88))
        self.assertIsNone(skip_reason(79, None))

