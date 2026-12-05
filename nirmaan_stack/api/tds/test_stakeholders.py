# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# See license.txt
"""TDS Stakeholders: the shared list of companies the six TDS setup boxes pick from.

Names are compared ignoring capitals and extra spaces, so a name already in the list is refused with "<Name> is
already in the list. Pick it." Every role that can open TDS setup may read and add; only the Admin profile may
edit or delete. Fixture names are made up.

Run: DEVENV test --module nirmaan_stack.api.tds.test_stakeholders
"""


import frappe
from frappe.tests.utils import FrappeTestCase

from nirmaan_stack.api.tds.stakeholders import add_stakeholder, copy_stakeholder_logo, get_stakeholders
from nirmaan_stack.api.tds.test_import_rows import NewStoredFiles, purge_scopes
from nirmaan_stack.api.tds.test_submit import PM_USER, PMO_USER, _create_project, _make_user
from nirmaan_stack.services.role_profiles import ADMIN_PROFILE, DEVELOPER_PROFILE, PMO_EXECUTIVE_PROFILE
from nirmaan_stack.services.stored_files import read_stored_bytes, store_file
from nirmaan_stack.services.tds_stakeholders import STAKEHOLDER_TYPES

STAKEHOLDER = "TDS Stakeholders"
ADMIN_USER = "tds-stakeholder-admin@example.com"
DEVELOPER_USER = "tds-stakeholder-developer@example.com"
NO_ROLE_USER = "tds-stakeholder-no-role@example.com"
TYPES = ["Client", "Project Manager", "Architect", "Consultant", "GC Contractor", "MEP Contractor"]


def _stakeholder(name, stakeholder_type="Client", **extra):
	return frappe.get_doc({"doctype": STAKEHOLDER, "stakeholder_name": name, "stakeholder_type": stakeholder_type, **extra})


def _types_of(name):
	"""The Types of stakeholder `name`, in row order."""
	return frappe.get_all("TDS Stakeholder Type", filters={"parent": name, "parenttype": STAKEHOLDER},
						  pluck="stakeholder_type", order_by="idx asc")


class TestTdsStakeholders(FrappeTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		_make_user(PMO_USER, PMO_EXECUTIVE_PROFILE, ("Nirmaan PMO Executive", "System Manager"))
		_make_user(PM_USER, "Nirmaan Project Manager Profile", ("Nirmaan Project Manager",))
		_make_user(ADMIN_USER, ADMIN_PROFILE, ("System Manager", "Nirmaan Project Lead"))
		_make_user(DEVELOPER_USER, DEVELOPER_PROFILE, ("System Manager", "Nirmaan Project Lead"))
		frappe.db.commit()

	def setUp(self):
		self._real_commit = frappe.db.commit
		frappe.db.commit = lambda *a, **k: None
		frappe.set_user("Administrator")
		self.suffix = frappe.generate_hash(length=6)
		self.existing = _stakeholder(f"Made-up Builders {self.suffix}").insert()

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.commit = self._real_commit
		frappe.db.rollback()

	def test_the_type_is_one_of_the_six_setup_roles(self):
		options = frappe.get_meta(STAKEHOLDER).get_field("stakeholder_type").options.split("\n")
		self.assertEqual([o for o in options if o], TYPES)
		self.assertEqual(list(STAKEHOLDER_TYPES), TYPES)
		with self.assertRaises(frappe.ValidationError):
			_stakeholder(f"Made-up Typeless {self.suffix}", stakeholder_type="Plumber").insert()

	def test_types_is_a_table_of_the_six_setup_roles(self):
		field = frappe.get_meta(STAKEHOLDER).get_field("types")
		self.assertEqual((field.fieldtype, field.options), ("Table", "TDS Stakeholder Type"))
		options = frappe.get_meta("TDS Stakeholder Type").get_field("stakeholder_type").options.split("\n")
		self.assertEqual([o for o in options if o], TYPES)

	def test_a_company_can_have_several_types(self):
		doc = _stakeholder(f"Made-up Twin Role {self.suffix}", stakeholder_type="Architect")
		doc.append("types", {"stakeholder_type": "Architect"})
		doc.append("types", {"stakeholder_type": "GC Contractor"})
		doc.insert()
		self.assertEqual(_types_of(doc.name), ["Architect", "GC Contractor"])

	def test_a_type_listed_twice_is_refused(self):
		doc = _stakeholder(f"Made-up Repeat {self.suffix}", stakeholder_type="Client")
		doc.append("types", {"stakeholder_type": "Client"})
		doc.append("types", {"stakeholder_type": "Client"})
		with self.assertRaisesRegex(frappe.ValidationError, "Client is listed twice in Types"):
			doc.insert()

	def test_a_company_saved_with_only_its_old_type_gets_it_as_its_types(self):
		# Until every writer sends Types (the add API, the seed, the app), a save with only the old single Type
		# fills Types with it, so every company has at least one Type.
		doc = _stakeholder(f"Made-up Old Style {self.suffix}", stakeholder_type="Consultant").insert()
		self.assertEqual(_types_of(doc.name), ["Consultant"])

	def test_a_name_already_in_the_list_is_refused_ignoring_capitals_and_extra_spaces(self):
		with self.assertRaisesRegex(
			frappe.ValidationError, f"Made-up Builders {self.suffix} is already in the list. Pick it."
		):
			_stakeholder(f"  made-up   BUILDERS {self.suffix.upper()} ", stakeholder_type="Architect").insert()

	def test_a_different_name_is_added_as_typed(self):
		doc = _stakeholder(f"Made-up Builders and Sons {self.suffix}", stakeholder_type="GC Contractor").insert()
		self.assertEqual(
			frappe.db.get_value(STAKEHOLDER, doc.name, "stakeholder_name"), f"Made-up Builders and Sons {self.suffix}"
		)

	def test_renaming_onto_another_stakeholders_name_is_refused(self):
		other = _stakeholder(f"Made-up Glazing {self.suffix}").insert()
		other.stakeholder_name = f"MADE-UP builders {self.suffix}"
		with self.assertRaisesRegex(frappe.ValidationError, "is already in the list"):
			other.save()

	def test_every_role_that_opens_tds_setup_can_read_and_add(self):
		frappe.set_user(PM_USER)
		self.assertTrue(frappe.has_permission(STAKEHOLDER, "read"))
		self.assertTrue(frappe.has_permission(STAKEHOLDER, "create"))
		doc = _stakeholder(f"Made-up Consultants {self.suffix}", stakeholder_type="Consultant").insert()
		self.assertTrue(frappe.db.exists(STAKEHOLDER, doc.name))

	def test_only_admin_and_the_software_developer_edit_or_delete(self):
		# ADR-0055: the Software Developer profile is allowed wherever Admin is.
		for user in (PM_USER, PMO_USER):
			frappe.set_user(user)
			self.assertFalse(frappe.has_permission(STAKEHOLDER, "write", doc=self.existing.name), user)
			self.assertFalse(frappe.has_permission(STAKEHOLDER, "delete", doc=self.existing.name), user)
		for user in (ADMIN_USER, DEVELOPER_USER):
			frappe.set_user(user)
			self.assertTrue(frappe.has_permission(STAKEHOLDER, "write", doc=self.existing.name), user)
			self.assertTrue(frappe.has_permission(STAKEHOLDER, "delete", doc=self.existing.name), user)

	def test_the_setup_roles_hold_only_read_and_create_on_the_doctype(self):
		# Spec: "read + create for every role that can open TDS setup; write + delete for Admin only". The Nirmaan
		# roles' rows grant no write or delete, so Desk offers neither; the hook above still guards each record.
		perms = frappe.get_all("DocPerm", filters={"parent": STAKEHOLDER, "role": ["like", "Nirmaan %"]},
							   fields=["role", "read", "create", "write", "delete"])
		self.assertTrue(perms)
		for p in perms:
			self.assertEqual((p.read, p.create, p.write, p.delete), (1, 1, 0, 0), p.role)


class TestStakeholderLogos(FrappeTestCase):
	"""Adding a stakeholder with its logo, and copying that logo into a project's TDS setup on a pick.

	Every copy is a new File: the project owns it from then on, and deleting the stakeholder (or its logo) never
	reaches the project. A dev env keeps uploads on local disk, so bytes are read back from there."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		_make_user(PM_USER, "Nirmaan Project Manager Profile", ("Nirmaan Project Manager",))
		if not frappe.db.exists("User", NO_ROLE_USER):
			user = frappe.new_doc("User")
			user.update({"email": NO_ROLE_USER, "first_name": "made-up-no-role", "send_welcome_email": 0})
			user.insert(ignore_permissions=True)
		cls.project = _create_project()
		frappe.db.commit()

	@classmethod
	def tearDownClass(cls):
		purge_scopes(lambda: frappe.delete_doc("Projects", cls.project, force=True, ignore_permissions=True))
		super().tearDownClass()

	def setUp(self):
		frappe.set_user("Administrator")
		self.stored = NewStoredFiles()
		self.files_dir = self.stored.dir
		self.stakeholders = []
		self.addCleanup(self._remove)
		self.setting = frappe.get_doc({"doctype": "Project TDS Setting", "tds_project_id": self.project}).insert().name
		self.logo_bytes = b"\x89PNG made-up logo " + frappe.generate_hash(length=32).encode()
		self.suffix = frappe.generate_hash(length=6)
		self.stakeholder = self._with_logo(f"Made-up Architects {self.suffix}")
		frappe.db.commit()

	def _with_logo(self, name, stakeholder_type="Architect"):
		doc = _stakeholder(name, stakeholder_type).insert()
		logo = store_file(f"made-up-logo-{frappe.generate_hash(length=6)}.png", self.logo_bytes, STAKEHOLDER, doc.name,
						  df="logo")
		frappe.db.set_value(STAKEHOLDER, doc.name, "logo", logo.file_url, update_modified=False)
		self.stakeholders.append(doc.name)
		return doc.name

	def _remove(self):
		self.stored.purge(
			lambda: frappe.db.delete(STAKEHOLDER, {"name": ["in", self.stakeholders or ["-"]]}),
			lambda: frappe.db.delete(STAKEHOLDER, {"stakeholder_name": ["like", f"%{self.suffix}%"]}),
			lambda: frappe.db.delete("Project TDS Setting", {"tds_project_id": self.project}),
		)

	def test_a_pick_copies_the_logo_into_a_new_file_of_the_projects_setting(self):
		frappe.set_user(PM_USER)

		copy = copy_stakeholder_logo(self.stakeholder, self.setting, "architect_logo")

		frappe.set_user("Administrator")
		files = frappe.get_all("File", filters={"file_url": copy["file_url"], "attached_to_doctype": "Project TDS Setting"},
							   fields=["name", "attached_to_name", "attached_to_field"])
		self.assertEqual([(f.attached_to_name, f.attached_to_field) for f in files], [(self.setting, "architect_logo")])
		self.assertEqual(read_stored_bytes(files[0].name), self.logo_bytes)

	def test_deleting_the_stakeholder_and_its_logo_leaves_the_projects_copy(self):
		copy = copy_stakeholder_logo(self.stakeholder, self.setting, "client_logo")
		frappe.db.set_value("Project TDS Setting", self.setting, "client_logo", copy["file_url"])
		frappe.db.commit()

		frappe.db.delete("File", {"attached_to_doctype": STAKEHOLDER, "attached_to_name": self.stakeholder})
		frappe.delete_doc(STAKEHOLDER, self.stakeholder)
		frappe.db.commit()

		[project_file] = frappe.get_all("File", filters={"attached_to_name": self.setting}, pluck="name")
		self.assertEqual(read_stored_bytes(project_file), self.logo_bytes)
		self.assertEqual(frappe.db.get_value("Project TDS Setting", self.setting, "client_logo"), copy["file_url"])

	def test_a_stakeholder_with_no_logo_copies_nothing(self):
		bare = _stakeholder(f"Made-up Bare {self.suffix}", "Consultant").insert().name
		frappe.db.commit()

		self.assertEqual(copy_stakeholder_logo(bare, self.setting, "consultant_logo"), {"file_url": None})

	def test_only_the_six_logo_fields_take_a_copy(self):
		with self.assertRaisesRegex(frappe.ValidationError, "not a TDS setup logo field"):
			copy_stakeholder_logo(self.stakeholder, self.setting, "tds_project_id")

	def test_a_user_who_cannot_edit_the_setting_is_refused(self):
		frappe.set_user(NO_ROLE_USER)

		with self.assertRaises(frappe.PermissionError):
			copy_stakeholder_logo(self.stakeholder, self.setting, "architect_logo")

	def test_a_logo_whose_bytes_are_gone_is_refused_by_name(self):
		url = frappe.db.get_value(STAKEHOLDER, self.stakeholder, "logo")
		(self.files_dir / url.rsplit("/", 1)[-1]).unlink()

		with self.assertRaisesRegex(frappe.ValidationError, f"Made-up Architects {self.suffix}"):
			copy_stakeholder_logo(self.stakeholder, self.setting, "architect_logo")

	def test_adding_a_stakeholder_claims_the_adders_own_logo_upload(self):
		frappe.set_user(PM_USER)
		upload = store_file(f"made-up-new-logo-{self.suffix}.png", self.logo_bytes)

		added = add_stakeholder(["MEP Contractor", "Consultant"], f"Made-up Services {self.suffix}", upload.file_url)

		frappe.set_user("Administrator")
		self.stakeholders.append(added["name"])
		stored = frappe.db.get_value(STAKEHOLDER, added["name"], ["stakeholder_name", "stakeholder_type", "logo"], as_dict=True)
		# The old single Type is the first Type in the setup dialog's order (Consultant comes before MEP Contractor),
		# not the first one sent: what `add_stakeholder` stores and `useAddTdsStakeholder` returns as `ordered[0]`.
		self.assertEqual((stored.stakeholder_name, stored.stakeholder_type, stored.logo),
						 (f"Made-up Services {self.suffix}", "Consultant", upload.file_url))
		# Several Types, in the setup dialog's order.
		self.assertEqual(_types_of(added["name"]), ["Consultant", "MEP Contractor"])
		self.assertEqual(frappe.db.get_value("File", upload.name, ["attached_to_doctype", "attached_to_name"]),
						 (STAKEHOLDER, added["name"]))

	def test_adding_with_someone_elses_upload_is_refused(self):
		upload = store_file(f"made-up-other-logo-{self.suffix}.png", self.logo_bytes)
		frappe.db.commit()
		frappe.set_user(PM_USER)

		with self.assertRaisesRegex(frappe.ValidationError, "Upload the logo again"):
			add_stakeholder(["Client"], f"Made-up Owners {self.suffix}", upload.file_url)
		self.assertFalse(frappe.db.exists(STAKEHOLDER, {"stakeholder_name": f"Made-up Owners {self.suffix}"}))

	def test_adding_a_name_already_in_the_list_is_refused(self):
		frappe.set_user(PM_USER)

		with self.assertRaisesRegex(frappe.ValidationError, "is already in the list. Pick it."):
			add_stakeholder(["Client"], f"made-up ARCHITECTS {self.suffix}")

	def test_adding_needs_at_least_one_known_type(self):
		frappe.set_user(PM_USER)

		with self.assertRaisesRegex(frappe.ValidationError, "Pick at least one Type"):
			add_stakeholder([], f"Made-up Typeless {self.suffix}")
		with self.assertRaises(frappe.ValidationError):
			add_stakeholder(["Plumber"], f"Made-up Plumbers {self.suffix}")

	def test_the_list_comes_with_each_companys_types(self):
		frappe.set_user(PM_USER)
		added = add_stakeholder('["Architect", "GC Contractor"]', f"Made-up Twin Firm {self.suffix}")

		[row] = [r for r in get_stakeholders() if r["name"] == added["name"]]
		self.assertEqual(row["types"], ["Architect", "GC Contractor"])
		self.assertEqual(row["stakeholder_name"], f"Made-up Twin Firm {self.suffix}")
		frappe.set_user("Administrator")
		self.stakeholders.append(added["name"])

	def test_the_list_is_refused_to_a_user_who_cannot_read_it(self):
		frappe.set_user(NO_ROLE_USER)

		with self.assertRaises(frappe.PermissionError):
			get_stakeholders()
