# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""Unit tests for `services/hod/zones`. No site, no database.

Run: bench --site localhost run-tests --module nirmaan_stack.services.hod.test_zones
"""

import json
import unittest

from nirmaan_stack.services.hod import index, zones

# Sample entries, made up.
INVENTORY = {
	"date": "2026-11-20",
	"materials": ["Detector", "MCP", "Hooter"],
	"locations": [{"name": "Lobby", "qty": ["6", "2", "1"]}],
}


class TestZoneDocuments(unittest.TestCase):
	def test_the_six_zone_documents_exist_in_the_index(self):
		for key in zones.ZONE_DOCUMENTS:
			self.assertIsNotNone(index.get(key), key)
		self.assertEqual(
			sorted(zones.ZONE_DOCUMENTS),
			[
				"attic_stock_list",
				"completion_certificate",
				"equipment_warranty",
				"inventory_list",
				"key_list",
				"maintenance_checklist",
			],
		)

	def test_a_from_nirmaan_document_never_takes_zones(self):
		for key in zones.ZONE_DOCUMENTS:
			self.assertNotEqual(index.get(key)["kind"], index.FROM_APP, key)


class TestOldShape(unittest.TestCase):
	"""A document saved before zones existed reads as ONE zone, its data handed over untouched."""

	def test_todays_shape_is_one_zone_with_the_same_data(self):
		out = zones.zone_forms(INVENTORY)
		self.assertEqual(out, [{"id": "", "label": "", "form": INVENTORY}])
		self.assertFalse(zones.is_zone_wise(INVENTORY))

	def test_the_stored_data_is_not_changed(self):
		stored = json.loads(json.dumps(INVENTORY))
		zones.zone_forms(stored)
		self.assertEqual(stored, INVENTORY)

	def test_a_json_string_reads_the_same_as_the_dict(self):
		self.assertEqual(zones.zone_forms(json.dumps(INVENTORY)), zones.zone_forms(INVENTORY))

	def test_empty_or_unreadable_form_data_is_one_empty_zone(self):
		for value in (None, "", "   ", "not json", [], {}, 42):
			with self.subTest(value=value):
				self.assertEqual(zones.zone_forms(value), [{"id": "", "label": "", "form": {}}])
				self.assertFalse(zones.is_zone_wise(value))

	def test_zones_without_the_flag_are_not_read_as_zones(self):
		data = {**INVENTORY, "zones": [{"id": "z1", "label": "Ground Floor"}]}
		self.assertFalse(zones.is_zone_wise(data))
		self.assertEqual(zones.zone_forms(data), [{"id": "", "label": "", "form": INVENTORY}])


class TestZoneWiseShape(unittest.TestCase):
	def _data(self) -> dict:
		return {
			"zoneWise": True,
			"zones": [
				{"id": "z1", "label": "Ground Floor", **INVENTORY},
				{"id": "z2", "label": " First Floor ", "materials": ["Detector"], "locations": []},
			],
		}

	def test_each_zone_gets_its_own_form_in_order(self):
		out = zones.zone_forms(self._data())
		self.assertTrue(zones.is_zone_wise(self._data()))
		self.assertEqual([z["id"] for z in out], ["z1", "z2"])
		self.assertEqual([z["label"] for z in out], ["Ground Floor", "First Floor"])
		self.assertEqual(out[0]["form"], INVENTORY)
		self.assertEqual(out[1]["form"], {"materials": ["Detector"], "locations": []})

	def test_a_zone_form_has_the_same_keys_as_a_document_without_zones(self):
		for zone in zones.zone_forms(self._data()):
			self.assertNotIn("id", zone["form"])
			self.assertNotIn("label", zone["form"])
			self.assertNotIn("zoneWise", zone["form"])

	def test_shared_keys_reach_every_zone(self):
		data = {**self._data(), "included": ["Fire Alarm Panel"]}
		for zone in zones.zone_forms(data):
			self.assertEqual(zone["form"]["included"], ["Fire Alarm Panel"])

	def test_the_shared_value_wins_over_a_zone_copy(self):
		data = self._data()
		data["included"] = ["Panel"]
		data["zones"][0]["included"] = ["Something else"]
		self.assertEqual(zones.zone_forms(data)[0]["form"]["included"], ["Panel"])

	def test_one_stored_zone_is_still_read(self):
		data = {"zoneWise": True, "zones": [{"id": "z1", "label": "Ground Floor", **INVENTORY}]}
		self.assertEqual(zones.zone_forms(data), [{"id": "z1", "label": "Ground Floor", "form": INVENTORY}])

	def test_broken_zone_entries_are_skipped(self):
		data = self._data()
		data["zones"].insert(1, "not a zone")
		data["zones"].append(None)
		self.assertEqual([z["id"] for z in zones.zone_forms(data)], ["z1", "z2"])

	def test_the_flag_with_no_usable_zone_falls_back_to_the_top_level(self):
		data = {"zoneWise": True, "zones": ["x"], **INVENTORY}
		self.assertFalse(zones.is_zone_wise(data))
		self.assertEqual(zones.zone_forms(data), [{"id": "", "label": "", "form": INVENTORY}])

	def test_missing_id_and_label_read_as_empty_text(self):
		data = {"zoneWise": True, "zones": [{"locations": []}]}
		self.assertEqual(zones.zone_forms(data), [{"id": "", "label": "", "form": {"locations": []}}])


class TestZoneLocation(unittest.TestCase):
	PROJECT = "MG Road, Bengaluru-Karnataka-560001"

	def test_a_document_saved_before_locations_prints_the_project_address(self):
		self.assertEqual(zones.zone_location(INVENTORY, self.PROJECT), self.PROJECT)

	def test_a_typed_location_wins_trimmed(self):
		form = {**INVENTORY, "location": "  Plot 12, SIPCOT, Hosur  "}
		self.assertEqual(zones.zone_location(form, self.PROJECT), "Plot 12, SIPCOT, Hosur")

	def test_an_empty_or_blank_location_falls_back_to_the_project(self):
		for typed in ("", "   ", None, 12, ["x"]):
			self.assertEqual(zones.zone_location({"location": typed}, self.PROJECT), self.PROJECT, typed)

	def test_no_project_address_and_nothing_typed_is_empty_text(self):
		self.assertEqual(zones.zone_location({}, ""), "")
		self.assertEqual(zones.zone_location({}, None), "")

	def test_each_zone_keeps_its_own_location(self):
		data = {
			"zoneWise": True,
			"zones": [
				{"id": "z1", "label": "Tower A", **INVENTORY},
				{"id": "z2", "label": "Warehouse", "location": "Plot 12, SIPCOT, Hosur", **INVENTORY},
			],
		}
		printed = [zones.zone_location(z["form"], self.PROJECT) for z in zones.zone_forms(data)]
		self.assertEqual(printed, [self.PROJECT, "Plot 12, SIPCOT, Hosur"])


if __name__ == "__main__":
	unittest.main()
