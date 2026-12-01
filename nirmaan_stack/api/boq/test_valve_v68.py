"""VP-4 (2026-11-14) -- HVAC v68 = v67 + THE VP-3 RE-REVIEW RULINGS' CONFIG CHANGES on the Valve Package and the borrow-only Misc
configs (owner 2026-11-13 23:35 "1 yes / 2 yes / 3 yes / 4 yes"; QR-1 "a a a"): the model guidance for R1 / R2 / R3 / R4 / W1 / W2 in
the question notes, the T3 insulation pattern and the T2 flange `unless` key. Minted by `scripts/_instruments/mint_hvac_v68_vp4.py`; the
prices and the screen are proved through the panel's entry point by `frontend/.../vp4ReviewFixes.test.ts`. Here, the asset:

  01  every item and every config byte-identical to v67 except hvac_valve_package and hvac_misc, which equal the mint's own
      transformation of v67's (`valve_config` / `misc_config`); a one-character change is not v68.
  02  the guidance reaches the model: the valve question (`build_items_spec`) carries every ruling's sentence; every other item-list
      request identical to v67's; second opinion OFF on both.
  03  the T2 / T3 keys: the flange note carries `unless` {flanged = No, own words}; the insulation pattern reads "insualtion" and
      still "insulation" / "insulaion" (NEGATIVE: "insolation" is not insulation).
  04  VALIDATES: the validator, the cross-category checks; Valve Package eligible, Misc NOT (borrow-only); the eligible set = v67's.
  05  v68 is the newest HVAC asset; the series is 1..68 with no gap; v67 stays on disk.
  06  LIVE (after the load): the active valve / Misc configs equal v68's; 722 active HVAC items.
Run: bench --site localhost run-tests --module nirmaan_stack.api.boq.test_valve_v68
"""
import copy
import importlib.util
import json
import os
import re

import frappe
from frappe.tests.utils import FrappeTestCase

from nirmaan_stack.services.boq_rate_master import config_validation, extraction, loader
from nirmaan_stack.services.boq_rate_master.vav2c1_undo_support import as_v81
from nirmaan_stack.api.boq.test_live_catalogue_version import skip_unless_live_hvac_at_least

V67 = "rate_master_hvac_all_v67.json"
V68 = "rate_master_hvac_all_v68.json"
VALVE, MISC = "hvac_valve_package", "hvac_misc"


def _asset_path(name):
    return os.path.join(os.path.dirname(loader.__file__), "data", name)


def _read(name):
    with open(name if os.path.isabs(name) else _asset_path(name), "r", encoding="utf-8") as fh:
        return json.load(fh)


def _mint():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "scripts", "_instruments", "mint_hvac_v68_vp4.py")
    spec = importlib.util.spec_from_file_location("mint_hvac_v68_vp4", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _norm(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str)


def _stored(payload):
    return {(payload["discipline"], c["category_id"]): dict(c, discipline=payload["discipline"]) for c in payload["category_configs"]}


class TestValveAssetV68(FrappeTestCase):
    ASSET = V68   # the asset under test (a vacuity run in scratch points this at a scratch copy)

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.prev = _read(V67)
        cls.cur = _read(cls.ASSET)
        cls.mint = _mint()
        cls.cfg_prev = {c["category_id"]: c for c in cls.prev["category_configs"]}
        cls.cfg = {c["category_id"]: c for c in cls.cur["category_configs"]}

    def test_01_only_the_declared_changes(self):
        self.assertEqual(_norm(self.cur["items"]), _norm(self.prev["items"]))
        self.assertEqual([c["category_id"] for c in self.cur["category_configs"]], [c["category_id"] for c in self.prev["category_configs"]])
        for cid, a in self.cfg_prev.items():
            if cid not in (VALVE, MISC):
                self.assertEqual(_norm(a), _norm(self.cfg[cid]), cid)
        self.assertEqual(_norm(self.cfg[VALVE]), _norm(self.mint.valve_config(self.cfg_prev[VALVE])))
        self.assertEqual(_norm(self.cfg[MISC]), _norm(self.mint.misc_config(self.cfg_prev[MISC])))
        bad = copy.deepcopy(self.cfg[VALVE])          # NEGATIVE: one changed character in one note is not v68
        bad["list_spec"]["attribute_definitions"][0]["note"] += "x"
        self.assertNotEqual(_norm(bad), _norm(self.mint.valve_config(self.cfg_prev[VALVE])))

    def test_02_the_guidance_reaches_the_model(self):
        cfgs, cfgs_prev = _stored(self.cur), _stored(self.prev)
        q = json.dumps(extraction.build_items_spec(cfgs[("HVAC", VALVE)], cfgs, "HVAC"), ensure_ascii=False)
        q_prev = json.dumps(extraction.build_items_spec(cfgs_prev[("HVAC", VALVE)], cfgs_prev, "HVAC"), ensure_ascii=False)
        for k, words in list(self.mint.GUIDANCE.items()) + [("misc " + k, w) for k, w in self.mint.MISC_GUIDANCE.items()]:
            self.assertIn(json.dumps(words.strip(), ensure_ascii=False)[1:-1], q, k)
            self.assertNotIn(json.dumps(words.strip(), ensure_ascii=False)[1:-1], q_prev, k)
        for phrase in ("PART of the strainer", "is a PIBCV", "'high rangeability control valve' is a 2-Way Valve with operation Modulating",
                       "copy the count with the item's own words", "the row's own size wins", "is a Test Plug / Thermowell"):
            self.assertIn(phrase, q, phrase)
        for k, c in cfgs_prev.items():
            if c.get("list_spec") and k[1] not in (VALVE, MISC):
                self.assertEqual(json.dumps(extraction.build_items_spec(cfgs[k], cfgs, "HVAC"), sort_keys=True),
                                 json.dumps(extraction.build_items_spec(c, cfgs_prev, "HVAC"), sort_keys=True), k)
        self.assertIs(self.cfg[VALVE]["list_spec"]["second_opinion"], False)
        self.assertIs(self.cfg[MISC]["list_spec"]["second_opinion"], False)

    def test_03_the_t2_and_t3_keys(self):
        tn = self.cfg[VALVE]["list_spec"]["pricing"]["text_notes"]
        flange = [t for t in tn if t.get("pattern") == "flang"]
        self.assertEqual(len(flange), 1)
        self.assertEqual(flange[0].get("unless"), {"attr": "flanged", "equals": "No", "own_words": True})
        for cid in (VALVE, MISC):
            ins = [t for t in self.cfg[cid]["list_spec"]["pricing"]["text_notes"] if "insu" in t.get("pattern", "")]
            self.assertEqual(len(ins), 1, cid)
            rx = re.compile(ins[0]["pattern"], re.I)
            for word in ("insulation", "insualtion", "insulaion", "INSULATED"):
                self.assertTrue(rx.search(word), (cid, word))
            self.assertFalse(rx.search("insolation"), cid)   # NEGATIVE
        self.assertNotIn("unless", json.dumps(self.cfg_prev[VALVE]["list_spec"]["pricing"]["text_notes"]))   # v67 had no unless

    def test_04_validates_eligible_borrow_only(self):
        stored = list(_stored(self.cur).values())
        for c in stored:
            config_validation._validate_config(c)
        self.assertEqual(config_validation.delegated_section_problems(stored, self.cur["items"]), [])
        self.assertEqual(config_validation.extras_problems(stored, self.cur["items"]), [])
        self.assertEqual(config_validation.scope_problems(stored, self.cur["items"]), [])
        cfgs, cfgs_prev = _stored(self.cur), _stored(self.prev)
        self.assertTrue(extraction.config_is_eligible(cfgs[("HVAC", VALVE)], cfgs))
        self.assertFalse(extraction.config_is_eligible(cfgs[("HVAC", MISC)], cfgs))
        self.assertEqual(sorted(k[1] for k, c in cfgs.items() if extraction.config_is_eligible(c, cfgs)),
                         sorted(k[1] for k, c in cfgs_prev.items() if extraction.config_is_eligible(c, cfgs_prev)))

    def test_05_v68_is_the_newest_and_the_series_has_no_gap(self):
        data = os.path.dirname(_asset_path(V68))
        nums = sorted(int(m.group(1)) for f in os.listdir(data) for m in [re.match(r"^rate_master_hvac_all_v(\d+)\.json$", f)] if m)
        self.assertEqual(nums[-1], 92)  # CAT-3 (HVAC v92 minted + loaded - two item notes + labels; mechanical authority; PIN CAT3 P-A92): BEFORE nums[-1] 91; CAT-2 (HVAC v91 minted + loaded - the code_targets references; mechanical authority; PIN CAT2 P-A91): BEFORE nums[-1] 90; CAT-1b (HVAC v90 minted + loaded - the wording as placeholders; mechanical authority; PIN CAT1B P-A): BEFORE nums[-1] 89; CAT-1 (HVAC v89 minted + loaded - the catalogue link; mechanical authority; PIN CAT1 P-A): BEFORE nums[-1] 88; VAV-FIX (HVAC v88 minted + loaded - the Calculator starts blank; mechanical authority; PIN VAVFIX F-A): BEFORE nums[-1] == 87; VAV-2c3 FIX-2 (HVAC v87 minted + loaded - the A2 correction; mechanical authority; PIN FIX2-F): BEFORE nums[-1] == 86; VAV-2c3 FIX-2 (HVAC v86 minted + loaded; mechanical authority; PIN FIX2-A): BEFORE nums[-1] == 85; VAV-2c3 FIX (HVAC v85 minted + loaded; mechanical authority; PIN FIX-A): BEFORE nums[-1] == 84; VAV-2c3 K2 (HVAC v84 minted + loaded; mechanical authority; PIN K2-A): BEFORE nums[-1] == 83; VAV-2c2 K2 (HVAC v83 minted + loaded; mechanical authority; PIN K2-A, ANSWER 24): BEFORE nums[-1] == 82; VAV-2c1 K2 (HVAC v82 minted + loaded; mechanical authority; PIN K2-C, ANSWER 29): BEFORE nums[-1] == 81; VAV-2b2 K2 (HVAC v81 minted + loaded; mechanical authority): BEFORE nums[-1] == 80; VAV-2b1 K2 (HVAC v80 minted + loaded; mechanical authority): BEFORE nums[-1] == 79; VAV-2b1 K2 (HVAC v79 minted + loaded; mechanical authority): BEFORE nums[-1] == 78; VAV-2a2 K2 (HVAC v78 minted + loaded; mechanical authority): BEFORE nums[-1] == 77; VAV-2a K2 (HVAC v77 minted + loaded; mechanical authority): BEFORE nums[-1] == 76; VAV-1 K2 (HVAC v76 minted + loaded; mechanical authority): BEFORE nums[-1] == 75; DU-3 K2 (HVAC v75 minted + loaded; mechanical authority): BEFORE nums[-1] == 74; DU-2 K2c (HVAC v74 minted + loaded; mechanical authority): BEFORE nums[-1] == 73; DU-2 K2b (HVAC v73 minted + loaded; mechanical authority): BEFORE nums[-1] == 72; DU-2 K2 (HVAC v72 minted + loaded; mechanical authority): BEFORE nums[-1] == 71; DU-1 Part B (HVAC v71 minted + loaded; mechanical authority): BEFORE nums[-1] == 70; DU-1 (HVAC v70 minted + loaded; mechanical authority): BEFORE nums[-1] == 69; VP-5 (HVAC v69 minted + loaded; mechanical authority): BEFORE nums[-1] == 68
        self.assertEqual(nums, list(range(1, 93)))  # CAT-3 (HVAC v92 minted + loaded - two item notes + labels; mechanical authority; PIN CAT3 P-A92): BEFORE range(1, 92); CAT-2 (HVAC v91 minted + loaded - the code_targets references; mechanical authority; PIN CAT2 P-A91): BEFORE range(1, 91); CAT-1b (HVAC v90 minted + loaded - the wording as placeholders; mechanical authority; PIN CAT1B P-A): BEFORE range(1, 90); CAT-1 (HVAC v89 minted + loaded - the catalogue link; mechanical authority; PIN CAT1 P-A): BEFORE range(1, 89); VAV-FIX (HVAC v88 minted + loaded - the Calculator starts blank; mechanical authority; PIN VAVFIX F-A): BEFORE list(range(1, 88)); VAV-2c3 FIX-2 (HVAC v87 minted + loaded - the A2 correction; mechanical authority; PIN FIX2-F): BEFORE list(range(1, 87)); VAV-2c3 FIX-2 (HVAC v86 minted + loaded; mechanical authority; PIN FIX2-A): BEFORE list(range(1, 86)); VAV-2c3 FIX (HVAC v85 minted + loaded; mechanical authority; PIN FIX-A): BEFORE list(range(1, 85)); VAV-2c3 K2 (HVAC v84 minted + loaded; mechanical authority; PIN K2-A): BEFORE list(range(1, 84)); VAV-2c2 K2 (HVAC v83 minted + loaded; mechanical authority; PIN K2-A, ANSWER 24): BEFORE list(range(1, 83)); VAV-2c1 K2 (HVAC v82 minted + loaded; mechanical authority; PIN K2-C, ANSWER 29): BEFORE list(range(1, 82)); VAV-2b2 K2 (HVAC v81 minted + loaded; mechanical authority): BEFORE list(range(1, 81)); VAV-2b1 K2 (HVAC v80 minted + loaded; mechanical authority): BEFORE list(range(1, 80)); VAV-2b1 K2 (HVAC v79 minted + loaded; mechanical authority): BEFORE list(range(1, 79)); VAV-2a2 K2 (HVAC v78 minted + loaded; mechanical authority): BEFORE list(range(1, 78)); VAV-2a K2 (HVAC v77 minted + loaded; mechanical authority): BEFORE list(range(1, 77)); VAV-1 K2 (HVAC v76 minted + loaded; mechanical authority): BEFORE list(range(1, 76)); DU-3 K2 (HVAC v75 minted + loaded; mechanical authority): BEFORE list(range(1, 75)); DU-2 K2c (HVAC v74 minted + loaded; mechanical authority): BEFORE list(range(1, 74)); DU-2 K2b (HVAC v73 minted + loaded; mechanical authority): BEFORE list(range(1, 73)); DU-2 K2 (HVAC v72 minted + loaded; mechanical authority): BEFORE list(range(1, 72)); DU-1 Part B (HVAC v71 minted + loaded; mechanical authority): BEFORE list(range(1, 71)); DU-1 (HVAC v70 minted + loaded; mechanical authority): BEFORE list(range(1, 70)); VP-5 (HVAC v69 minted + loaded; mechanical authority): BEFORE list(range(1, 69))
        self.assertTrue(os.path.exists(_asset_path(V67)))

    def test_06_live_catalogue_is_v68(self):
        # INVERTED at VP-5 (HVAC v69 LOADED; mechanical authority): the live Valve Package / Misc configs are v69's (the VP-4 all-rows
        # review rulings' guidance + the Misc scope question; proved by test_valve_v69) and no longer v68's. BEFORE: live == v68's
        # DU-1 (HVAC v70 LOADED; mechanical authority): v70's now (the declared Derivation lines; proved by test_hvac_v70_du1). BEFORE: live == v69's
        # DU-1 Part B (HVAC v71 LOADED; mechanical authority): v71's now (Misc gains the Ducting Misc-tab families + borrowers_ask_offered_only;
        # the Valve Package is unchanged; proved by test_hvac_v71_du1). BEFORE: live == v70's
        # DU-2 K2c (HVAC v74 LOADED; mechanical authority): the live Misc config is v74's (its unit-refusal wording); Valve = v71's = v74's. BEFORE: v71's
        skip_unless_live_hvac_at_least(self, 79)   # #1785: the newest load this assertion reads is v79 (the 853 active HVAC items)
        v69 = {c["category_id"]: c for c in _read("rate_master_hvac_all_v78.json")["category_configs"]}  # VAV-2a2 K2 (HVAC v78 LOADED; mechanical authority): the live Valve Package config is v78's (the E13 thermowell line, the two VR9 tags out; owner QR-V (a)); Misc = v76's = v78's. BEFORE v76's; VAV-1 K2 (HVAC v76 LOADED; mechanical authority): the live configs are v76's (Misc + 2 families; Valve / Ducting byte-equal to v75). BEFORE v75's; DU-3 K2 (HVAC v75 LOADED; mechanical authority): Valve gains pair_note (R3), Misc = v74's. BEFORE: v74's
        for cid in (VALVE, MISC):
            row = frappe.db.sql('select config from "tabBoQ Rate Category Config" where active=1 and discipline=%s and category_id=%s', ("HVAC", cid))
            self.assertTrue(row, cid)
            live = as_v81(json.loads(row[0][0]) if isinstance(row[0][0], str) else row[0][0], cid)   # VAV-2c1 K2 (HVAC v82 LOADED; PIN K2-C C2, ANSWER 29): this slice's text edits undone. BEFORE: as read
            self.assertEqual(_norm(live), _norm(v69[cid]), cid)
            self.assertNotEqual(_norm(live), _norm(self.cfg[cid]), cid)
        n = frappe.db.sql('select count(*) from "tabBoQ Rate Master Item" where active=1 and discipline=%s', ("HVAC",))[0][0]
        self.assertEqual(n, 853)   # VAV-2b1 K2 (HVAC v79 LOADED; mechanical authority): BEFORE 848 (+ the DDC Panel/ Controller, the Duct Static Pressure Sensor, 3 VAV-2b1 Pricing Inputs); VAV-2a K2 (HVAC v77 LOADED; mechanical authority): BEFORE 840 (+ 8 VAV-2a Pricing Inputs); VAV-1 K2 (HVAC v76 LOADED; mechanical authority): BEFORE 744 (+ 91 VAV, 2 Misc, 2 Sensors, 1 Pricing Input); DU-3 K2 (HVAC v75 minted + loaded; mechanical authority): + 1 Ducting input (insulation coverage threshold). BEFORE 743; DU-1 Part B (HVAC v71 LOADED; mechanical authority): + 15 duct, 5 Misc-tab items, 1 input. BEFORE 722
