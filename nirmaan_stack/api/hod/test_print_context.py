# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""What one zone of an HOD document prints (`print_context._zone_parts`), and the "HOD Document" print
format the fixture ships. No site data is read or written.

  * The LOCATION row (owner 2026-12-05): a zone prints its own typed `location`, else the project's
    address -- so a document saved before the Location box prints exactly as it did.
  * The Completion Certificate's Defects Liability Period dates print in bold (owner 2026-12-05), and the
    fixture's html is the repo's source copy `hod-document.html` (both are what Desk prints).

Run: bench --site localhost run-tests --module nirmaan_stack.api.hod.test_print_context
"""

import json
import re
import unittest
from pathlib import Path
from types import SimpleNamespace

from nirmaan_stack.api.hod.print_context import _zone_parts
from nirmaan_stack.services.hod import zones

APP = Path(__file__).resolve().parents[3]
FIXTURE = APP / "nirmaan_stack" / "fixtures" / "print_format.json"
SOURCE = APP / "frontend" / "src" / "pages" / "HandoverDocuments" / "print-formats" / "hod-document.html"

# Made-up project and package.
PROJECT_ADDRESS = "Maithreyi, Kurubarakunte, Bengaluru, Karnataka-562107"
INFO = {"project_name": "Test Tower", "location": PROJECT_ADDRESS, "customer_name": "Test Client"}
SYSTEM = SimpleNamespace(display_name="ELECTRICAL SYSTEM", warranty_equipment="")
TYPED = "Plot 12, SIPCOT, Hosur"

# The located documents `_zone_parts` can build without a library (the Maintenance Checklist's sheets
# come from its system's library; its header is built the same way, first).
LOCATED = ("inventory_list", "attic_stock_list", "key_list", "equipment_warranty")


def header(key: str, form: dict) -> dict:
	return _zone_parts(key, form, INFO, SYSTEM, None)["header"]


class TestZoneLocationPrinted(unittest.TestCase):
	def test_a_form_without_a_location_prints_the_project_address(self):
		for key in LOCATED:
			self.assertEqual(header(key, {})["location"], PROJECT_ADDRESS, key)

	def test_a_typed_location_prints_instead_trimmed(self):
		for key in LOCATED:
			self.assertEqual(header(key, {"location": f"  {TYPED}\n"})["location"], TYPED, key)

	def test_an_emptied_location_prints_the_project_address(self):
		for key in LOCATED:
			for typed in ("", "   ", None):
				self.assertEqual(header(key, {"location": typed})["location"], PROJECT_ADDRESS, (key, typed))

	def test_each_zone_prints_its_own_location(self):
		data = {
			zones.ZONE_WISE_KEY: True,
			zones.ZONES_KEY: [
				{"id": "z1", "label": "Main Block", "materials": ["Detector"]},
				{"id": "z2", "label": "Warehouse", "location": TYPED, "materials": ["Detector"]},
			],
		}
		printed = [header("inventory_list", z["form"])["location"] for z in zones.zone_forms(data)]
		self.assertEqual(printed, [PROJECT_ADDRESS, TYPED])

	def test_the_rest_of_the_header_is_unchanged(self):
		h = header("key_list", {"location": TYPED, "date": "2026-11-20"})
		self.assertEqual(
			(h["project"], h["package"], h["date"]), ("TEST TOWER", "ELECTRICAL SYSTEM", "20-Nov-2026")
		)


class TestHodDocumentPrintFormat(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		rows = json.loads(FIXTURE.read_text())
		cls.fixture = next(r["html"] for r in rows if r.get("name") == "HOD Document")
		cls.source = SOURCE.read_text()

	def test_the_fixture_is_the_source_copy(self):
		self.assertEqual(self.fixture, self.source)

	def test_the_dlp_dates_print_in_bold(self):
		para = re.search(r"The Defects Liability Period commences.*?</p>", self.fixture, re.S)
		self.assertIsNotNone(para)
		self.assertIn("from <b>{{ fill(ctx.dlp_from) }}</b> to <b>{{ fill(ctx.dlp_to) }}</b>.", para.group(0))

	def test_the_print_format_reads_the_header_location(self):
		# The print format itself is unchanged by the Location box: it prints `h.location` as before.
		self.assertIn("h.location", self.fixture)
