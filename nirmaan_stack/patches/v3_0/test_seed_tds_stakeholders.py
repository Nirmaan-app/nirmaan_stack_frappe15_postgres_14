# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""The TDS Stakeholders seed (`patches/v3_0/seed_tds_stakeholders.seed`), run on two made-up projects only.

Run: DEVENV test --module nirmaan_stack.patches.v3_0.test_seed_tds_stakeholders
"""

import tempfile
from pathlib import Path

import frappe
from frappe.tests.utils import FrappeTestCase

from nirmaan_stack.api.tds.test_import_rows import NewStoredFiles, purge_scopes
from nirmaan_stack.api.tds.test_submit import _create_project
from nirmaan_stack.patches.v3_0.seed_tds_stakeholders import seed
from nirmaan_stack.services.stored_files import read_stored_bytes, store_file

STAKEHOLDER = "TDS Stakeholders"
SETTING = "Project TDS Setting"


class TestSeedTdsStakeholders(FrappeTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.older = _create_project()
		cls.newer = _create_project()
		frappe.db.commit()

	@classmethod
	def tearDownClass(cls):
		purge_scopes(*(lambda p=project: frappe.delete_doc("Projects", p, force=True, ignore_permissions=True)
					   for project in (cls.older, cls.newer)))
		super().tearDownClass()

	def setUp(self):
		frappe.set_user("Administrator")
		self.stored = NewStoredFiles()
		self.files_dir = self.stored.dir
		self.addCleanup(self._remove)
		self.s = frappe.generate_hash(length=5)
		self.logo_bytes = b"\x89PNG made-up builders logo " + self.s.encode()
		older = frappe.get_doc({
			"doctype": SETTING, "tds_project_id": self.older,
			"client_name": f"Made-up Builders {self.s}", "architect_name": "NA",
			"gc_contractor_name": f"Made-up Builders {self.s}",
			"mep_contractor_name": f"Made-up Services {self.s}",
		}).insert()
		self._logo(older.name, "client_logo", self.logo_bytes)
		newer = frappe.get_doc({
			"doctype": SETTING, "tds_project_id": self.newer,
			"client_name": f"made-up  BUILDERS {self.s}", "data_tjxu": "",
			"mep_contractor_name": f"Made-up Services {self.s}",
		}).insert()
		# A logo whose bytes are gone: the company is seeded without one, and the report says so.
		self._logo(newer.name, "mep_contractorlogo", b"\x89PNG gone " + self.s.encode(), remove_bytes=True)
		self.projects = (self.older, self.newer)

	def _logo(self, setting, field, content, remove_bytes=False):
		logo = store_file(f"made-up-{field}-{self.s}.png", content, SETTING, setting, df=field)
		frappe.db.set_value(SETTING, setting, field, logo.file_url)
		if remove_bytes:
			(self.files_dir / logo.file_url.rsplit("/", 1)[-1]).unlink()

	def _remove(self):
		self.stored.purge(
			lambda: frappe.db.delete("TDS Stakeholder Type", {"parent": ["in", frappe.get_all(
				STAKEHOLDER, filters={"stakeholder_name": ["like", f"%{self.s}%"]}, pluck="name") or ["-"]]}),
			lambda: frappe.db.delete(STAKEHOLDER, {"stakeholder_name": ["like", f"%{self.s}%"]}),
			lambda: frappe.db.delete(SETTING, {"tds_project_id": ["in", (self.older, self.newer)]}),
		)

	def _seeded(self):
		return {
			r.stakeholder_name: r
			for r in frappe.get_all(STAKEHOLDER, filters={"stakeholder_name": ["like", f"%{self.s}%"]},
									fields=["name", "stakeholder_name", "stakeholder_type", "logo", "customer"])
		}

	def test_a_dry_run_writes_nothing_and_reports_every_company(self):
		files_before = frappe.db.count("File")

		report = seed(dry_run=True, projects=self.projects)

		self.assertEqual(self._seeded(), {})
		self.assertEqual(frappe.db.count("File"), files_before)
		self.assertIn("DRY RUN", report)
		# Typed twice on the older project, once (other case and spaces) on the newer: one company, as typed most.
		self.assertIn(f"Made-up Builders {self.s} | Client, GC Contractor | logo from {self.older}", report)
		self.assertNotIn(f"made-up  BUILDERS {self.s} |", report)
		self.assertIn(f"{self.newer} (Client)", report)
		self.assertIn(f"{self.older} (GC Contractor)", report)
		self.assertIn(f"Made-up Services {self.s} | MEP Contractor | logo from {self.newer}", report)
		self.assertIn("NA", report)
		# Seed rule 5: the dry run already names the logo the real run could not read.
		self.assertIn(f"Logo could not be read: Made-up Services {self.s} (added without a logo)", report)
		self.assertNotIn(f"Logo could not be read: Made-up Builders {self.s}", report)

	def test_the_real_run_adds_each_company_once_with_a_copy_of_its_logo(self):
		report = seed(dry_run=False, projects=self.projects)

		seeded = self._seeded()
		self.assertEqual(sorted(seeded), [f"Made-up Builders {self.s}", f"Made-up Services {self.s}"])
		builders = seeded[f"Made-up Builders {self.s}"]
		self.assertEqual((builders.stakeholder_type, builders.customer), ("Client", None))
		[logo_file] = frappe.get_all("File", filters={"attached_to_doctype": STAKEHOLDER,
													  "attached_to_name": builders.name}, pluck="name")
		self.assertEqual(read_stored_bytes(logo_file), self.logo_bytes)
		self.assertEqual(frappe.db.get_value("File", logo_file, "file_url"), builders.logo)
		services = seeded[f"Made-up Services {self.s}"]
		self.assertIsNone(services.logo)
		self.assertIn(f"Logo could not be read: Made-up Services {self.s}", report)

	def test_project_settings_are_not_changed(self):
		before = frappe.get_all(SETTING, filters={"tds_project_id": ["in", self.projects]}, fields=["*"], order_by="name")

		seed(dry_run=False, projects=self.projects)

		after = frappe.get_all(SETTING, filters={"tds_project_id": ["in", self.projects]}, fields=["*"], order_by="name")
		self.assertEqual(after, before)

	def test_a_rerun_skips_names_already_in_the_list(self):
		seed(dry_run=False, projects=self.projects)
		first = self._seeded()

		report = seed(dry_run=False, projects=self.projects)

		self.assertEqual(self._seeded(), first)
		self.assertIn(f"Already in the list: Made-up Builders {self.s}", report)

	# Our own company (Nirmaan on a real site): when no project gives it a logo, it gets the app's own logo, the mark
	# the TDS report and Handover Documents already print for it. A made-up company and a temporary file stand in, so
	# the real Nirmaan record is never touched.

	def _app_logo(self):
		folder = Path(tempfile.mkdtemp())
		self.addCleanup(lambda: [f.unlink() for f in folder.iterdir()] and folder.rmdir())
		path = folder / "made-up-own-logo.svg"
		path.write_bytes(f"<svg>made-up own logo {self.s}</svg>".encode())
		return path

	def test_our_own_company_with_no_readable_project_logo_gets_the_apps_logo(self):
		own, app_logo = f"Made-up Services {self.s}", self._app_logo()

		report = seed(dry_run=False, projects=self.projects, own_company=own, own_logo=app_logo)

		services = self._seeded()[own]
		[logo_file] = frappe.get_all("File", filters={"attached_to_doctype": STAKEHOLDER,
													  "attached_to_name": services.name}, pluck="name")
		self.assertEqual(frappe.db.get_value("File", logo_file, "file_url"), services.logo)
		self.assertEqual(read_stored_bytes(logo_file), app_logo.read_bytes())
		self.assertIn(f"{own} | MEP Contractor | logo from the app's own logo", report)
		self.assertNotIn(f"Logo could not be read: {own}", report)

	def test_a_dry_run_names_the_apps_logo_and_writes_nothing(self):
		own = f"Made-up Services {self.s}"
		files_before = frappe.db.count("File")

		report = seed(dry_run=True, projects=self.projects, own_company=own, own_logo=self._app_logo())

		self.assertEqual(self._seeded(), {})
		self.assertEqual(frappe.db.count("File"), files_before)
		self.assertIn(f"{own} | MEP Contractor | logo from the app's own logo", report)

	def test_a_rerun_gives_our_own_company_the_apps_logo_when_it_still_has_none(self):
		own = f"Made-up Services {self.s}"
		seed(dry_run=False, projects=self.projects, own_company=own, own_logo=Path("/nonexistent/made-up.svg"))
		self.assertIsNone(self._seeded()[own].logo)

		report = seed(dry_run=False, projects=self.projects, own_company=own, own_logo=self._app_logo())

		self.assertTrue(self._seeded()[own].logo)
		self.assertIn(f"Logo from the app's own logo: {own}", report)
		# Every other company already in the list is left exactly as it is.
		self.assertIn(f"Already in the list: Made-up Builders {self.s}", report)

	def test_a_missing_app_logo_is_reported_and_the_company_still_added(self):
		own = f"Made-up Services {self.s}"

		report = seed(dry_run=False, projects=self.projects, own_company=own, own_logo=Path("/nonexistent/made-up.svg"))

		self.assertIsNone(self._seeded()[own].logo)
		self.assertIn("App logo not found: /nonexistent/made-up.svg", report)

	# Several Types per company (owner, 2026-12-04): every box a name was typed in. Made-up Builders is the Client on
	# both projects and the GC Contractor on the older one.

	def _types(self, name):
		return frappe.get_all("TDS Stakeholder Type", filters={"parent": name, "parenttype": STAKEHOLDER},
							  pluck="stakeholder_type", order_by="idx asc")

	def test_a_new_company_gets_every_type_it_was_used_as(self):
		report = seed(dry_run=False, projects=self.projects)

		builders = self._seeded()[f"Made-up Builders {self.s}"]
		self.assertEqual(self._types(builders.name), ["Client", "GC Contractor"])
		self.assertIn(f"Made-up Builders {self.s} | Client, GC Contractor | logo from {self.older}", report)

	def test_a_rerun_adds_the_missing_types_of_a_company_already_in_the_list(self):
		# As a site seeded before Types: the company has only its old single Type.
		old = frappe.get_doc({"doctype": STAKEHOLDER, "stakeholder_name": f"Made-up Builders {self.s}",
							  "stakeholder_type": "Client"}).insert(ignore_permissions=True)
		self.assertEqual(self._types(old.name), ["Client"])

		dry = seed(dry_run=True, projects=self.projects)
		self.assertEqual(self._types(old.name), ["Client"])
		self.assertIn(f"Types added: Made-up Builders {self.s}: GC Contractor", dry)

		report = seed(dry_run=False, projects=self.projects)

		self.assertEqual(self._types(old.name), ["Client", "GC Contractor"])
		self.assertIn(f"Types added: Made-up Builders {self.s}: GC Contractor", report)
		self.assertEqual(frappe.db.get_value(STAKEHOLDER, old.name, "stakeholder_name"), f"Made-up Builders {self.s}")

	def test_a_company_with_no_types_gets_its_old_type(self):
		# A company no project names (added by hand) and saved before the Types table existed: no Type rows at all.
		hand = frappe.get_doc({"doctype": STAKEHOLDER, "stakeholder_name": f"Made-up Hand Added {self.s}",
							   "stakeholder_type": "Architect"}).insert(ignore_permissions=True)
		frappe.db.delete("TDS Stakeholder Type", {"parent": hand.name})

		# `stakeholders` keeps the sweep to this test's records (a real run looks at the whole list).
		report = seed(dry_run=False, projects=self.projects, stakeholders=[hand.name])

		self.assertEqual(self._types(hand.name), ["Architect"])
		self.assertIn(f"Type from its old single Type: Made-up Hand Added {self.s}: Architect", report)
