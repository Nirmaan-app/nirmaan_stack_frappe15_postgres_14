# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# See license.txt
"""Import TDS from Other Project: the datasheet copy (`import_rows.copy_row_datasheet`).

A New Make or Project Custom row imported from another project brings a COPY of its datasheet: a new private
File owned by the importing user and attached to nothing, so the send's `_claim_upload` accepts it and the
source row keeps its own. A dev env keeps uploads on local disk, so the copy's bytes are read back from disk.

Run: DEVENV test --module nirmaan_stack.api.tds.test_import_rows
"""

import io
import json
import traceback
from pathlib import Path

import frappe
from frappe.tests.utils import FrappeTestCase
from pypdf import PdfWriter

from nirmaan_stack.api.tds.import_rows import copy_row_datasheet, get_import_rows
from nirmaan_stack.api.tds.submit import submit_tds_request
from nirmaan_stack.api.tds.test_submit import PM_USER, PMO_USER, _create_project, _make_user, _raw
from nirmaan_stack.services.role_profiles import PMO_EXECUTIVE_PROFILE
from nirmaan_stack.services.stored_files import read_stored_bytes, store_file

ROW = "Project TDS Item List"


def made_up_pdf(text: str) -> bytes:
	"""A one-page PDF the File hook can read; `text` goes into its metadata so each one's bytes differ."""
	writer = PdfWriter()
	writer.add_blank_page(width=72, height=72)
	writer.add_metadata({"/Title": text})
	buffer = io.BytesIO()
	writer.write(buffer)
	return buffer.getvalue()


def purge_scopes(*scopes):
	"""The TDS test family's clean-up: roll back first (a DB error aborts the transaction), then run each scope (a
	callable doing its own deletes) in its own try with its own commit, so one failing scope never leaves the rest
	behind (`CODING_STANDARDS.md` § Writing tests). Imported by `test_stakeholders` and `test_seed_tds_stakeholders`."""
	frappe.set_user("Administrator")
	frappe.db.rollback()
	for scope in scopes:
		try:
			scope()
			frappe.db.commit()
		except Exception:
			frappe.db.rollback()
			traceback.print_exc()


class NewStoredFiles:
	"""The private files a test writes: listed when it starts, and purged with their File rows when it ends. Raw
	deletes for the rows: the storage app's `on_trash` would look in a bucket."""

	def __init__(self):
		self.dir = Path(frappe.get_site_path("private", "files"))
		self.before = {path.name for path in self.dir.iterdir()}

	def purge(self, *scopes):
		"""`purge_scopes(*scopes)`, then the File rows of every file the test wrote, then those files on disk."""
		new = {path.name for path in self.dir.iterdir()} - self.before
		purge_scopes(*scopes, lambda: frappe.db.delete(
			"File", {"file_url": ["in", [f"/private/files/{name}" for name in new] or ["-"]]}))
		for name in new:
			(self.dir / name).unlink(missing_ok=True)


class TestCopyRowDatasheet(FrappeTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		_make_user(PMO_USER, PMO_EXECUTIVE_PROFILE, ("Nirmaan PMO Executive",))
		_make_user(PM_USER, "Nirmaan Project Manager Profile", ("Nirmaan Project Manager",))
		cls.source = _create_project()
		cls.target = _create_project()
		frappe.db.commit()

	@classmethod
	def tearDownClass(cls):
		purge_scopes(*(
			step
			for project in (cls.source, cls.target)
			for step in (
				lambda p=project: frappe.db.sql(f'DELETE FROM "tab{ROW}" WHERE tdsi_project_id = %s', (p,)),
				lambda p=project: frappe.delete_doc("Projects", p, force=True, ignore_permissions=True),
			)
		))
		super().tearDownClass()

	def setUp(self):
		frappe.set_user("Administrator")
		self.stored = NewStoredFiles()
		self.files_dir = self.stored.dir
		self.addCleanup(self._remove)
		self.wp = f"TEST WP {frappe.generate_hash(length=4)}"
		self.item = _raw("TDS Items", tds_item_name="Made-up Damper", work_package=self.wp)
		self.row = None
		self.content = made_up_pdf(f"made-up datasheet {frappe.generate_hash(length=8)}")
		self.row = self._request_row(self.content)
		frappe.db.commit()

	def _request_row(self, content):
		"""A waiting New Make row on the source project that owns its uploaded datasheet."""
		row = _raw(ROW, tdsi_project_id=self.source, tds_item_id=self.item, tds_item_name="Made-up Damper",
				   tds_make="MadeUpMake", tds_status="New", tds_request_id="RQ-X-01")
		sheet = store_file(f"made-up-sheet-{frappe.generate_hash(length=6)}.pdf", content, ROW, row,
						   df="tds_attachment")
		frappe.db.set_value(ROW, row, "tds_attachment", sheet.file_url, update_modified=False)
		return row

	def _remove(self):
		"""The test's rows, Files and bytes on disk."""
		self.stored.purge(
			lambda: self.row and frappe.db.delete("File", {"attached_to_doctype": ROW, "attached_to_name": self.row}),
			lambda: frappe.db.sql(f'DELETE FROM "tab{ROW}" WHERE tdsi_project_id IN %s', ((self.source, self.target),)),
			lambda: frappe.db.delete("TDS Items", {"name": self.item}),
		)

	def test_a_pmo_executive_gets_a_new_unattached_file_of_their_own_with_the_same_bytes(self):
		frappe.set_user(PMO_USER)

		copy = copy_row_datasheet(self.row)

		# A dev env stores identical bytes under one local path, so the copy is told apart by its File row; in
		# production the storage app gives every File its own object and URL.
		stored = frappe.get_all("File", filters={"file_url": copy["file_url"], "attached_to_doctype": ["is", "not set"]},
								fields=["name", "owner", "is_private"])
		self.assertEqual([(f.owner, f.is_private) for f in stored], [(PMO_USER, 1)])
		self.assertEqual(read_stored_bytes(stored[0].name), self.content)

	def test_the_source_row_keeps_its_own_datasheet(self):
		before = frappe.db.get_value("File", {"attached_to_name": self.row}, ["name", "file_url"], as_dict=True)

		copy_row_datasheet(self.row)

		after = frappe.db.get_value("File", {"attached_to_name": self.row}, ["name", "file_url"], as_dict=True)
		self.assertEqual(after, before)
		self.assertEqual(frappe.db.get_value(ROW, self.row, "tds_attachment"), before.file_url)

	def test_the_copy_is_accepted_by_the_send_as_the_importers_upload(self):
		frappe.set_user(PMO_USER)
		copy = copy_row_datasheet(self.row)

		result = submit_tds_request(self.target, json.dumps([{
			"tds_item_id": self.item, "make": "MadeUpMake", "is_new_request": True,
			"description": "imported", "tds_attachment": copy["file_url"],
		}]))

		frappe.set_user("Administrator")
		[name] = result["names"]
		self.assertEqual(frappe.db.get_value(ROW, name, ["tds_attachment", "tds_status"]), (copy["file_url"], "New"))
		self.assertEqual(frappe.db.get_value("File", {"file_url": copy["file_url"]}, "attached_to_name"), name)

	def test_a_role_that_cannot_request_new_items_is_refused(self):
		frappe.set_user(PM_USER)

		with self.assertRaises(frappe.PermissionError):
			copy_row_datasheet(self.row)

	def test_a_row_the_importer_cannot_read_is_refused(self):
		# A PMO Executive held to the target project by a User Permission cannot read the source project's rows.
		permission = frappe.get_doc({"doctype": "User Permission", "user": PMO_USER, "allow": "Projects",
									 "for_value": self.target, "apply_to_all_doctypes": 1}).insert(ignore_permissions=True)
		frappe.db.commit()
		# Through the document layer: its hook clears the user's cached permissions, which a raw delete would leave.
		self.addCleanup(lambda: (frappe.set_user("Administrator"),
								 frappe.delete_doc("User Permission", permission.name, ignore_permissions=True),
								 frappe.db.commit()))
		frappe.set_user(PMO_USER)

		with self.assertRaises(frappe.PermissionError):
			copy_row_datasheet(self.row)

	def test_a_row_whose_datasheet_file_is_gone_is_refused_as_datasheet_missing(self):
		frappe.db.delete("File", {"attached_to_doctype": ROW, "attached_to_name": self.row})
		frappe.db.commit()

		with self.assertRaisesRegex(frappe.ValidationError, "Datasheet missing"):
			copy_row_datasheet(self.row)

	def test_a_row_whose_bytes_are_gone_from_storage_is_refused_as_datasheet_missing(self):
		url = frappe.db.get_value(ROW, self.row, "tds_attachment")
		(self.files_dir / url.rsplit("/", 1)[-1]).unlink()

		with self.assertRaisesRegex(frappe.ValidationError, "Datasheet missing"):
			copy_row_datasheet(self.row)

	def test_a_pick_has_no_datasheet_of_its_own_to_copy(self):
		pick = _raw(ROW, tdsi_project_id=self.source, tds_item_id=self.item, tds_item_name="Made-up Damper",
					tds_make="OtherMake", tds_status="Approved", tds_attachment="/private/files/entry-sheet.pdf")
		frappe.db.commit()

		with self.assertRaisesRegex(frappe.ValidationError, "Datasheet missing"):
			copy_row_datasheet(pick)


class TestGetImportRows(FrappeTestCase):
	"""What the Import dialog lists for a source project: each row with the facts its rules read."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.source = _create_project()
		frappe.db.commit()

	@classmethod
	def tearDownClass(cls):
		purge_scopes(lambda: frappe.delete_doc("Projects", cls.source, force=True, ignore_permissions=True))
		super().tearDownClass()

	def setUp(self):
		self._real_commit = frappe.db.commit
		frappe.db.commit = lambda *a, **k: None
		frappe.set_user("Administrator")
		self.item = _raw("TDS Items", tds_item_name="Made-up Fan", work_package="Made-up WP")
		_raw("TDS Repository", tds_item=self.item, make="InRepo", status="Verified", tds_attachment="/files/entry-fan.pdf")

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.commit = self._real_commit
		frappe.db.rollback()

	def _row(self, **fields):
		return _raw(ROW, tdsi_project_id=self.source, tds_item_id=self.item, tds_item_name="Old Fan Name", **fields)

	def test_each_row_says_whether_it_is_in_the_repository_and_owns_its_sheet(self):
		pick = self._row(tds_make="InRepo", tds_status="Approved", tds_attachment="/files/entry-fan.pdf")
		request = self._row(tds_make="NewOne", tds_status="New", tds_attachment="/private/files/own-fan.pdf",
							tds_description="needs a sheet")
		_raw("File", file_name="own-fan.pdf", file_url="/private/files/own-fan.pdf", is_private=1,
			 attached_to_doctype=ROW, attached_to_name=request)
		gone = self._row(tds_make="Gone", tds_status="Approved", tds_attachment="/files/old.pdf")

		rows = {r["name"]: r for r in get_import_rows(self.source)}

		self.assertEqual(set(rows), {pick, request, gone})
		self.assertEqual(
			{k: rows[pick][k] for k in ("in_repository", "own_datasheet", "item_name", "item_work_package", "entry_attachment")},
			{"in_repository": True, "own_datasheet": False, "item_name": "Made-up Fan",
			 "item_work_package": "Made-up WP", "entry_attachment": "/files/entry-fan.pdf"},
		)
		self.assertEqual((rows[request]["in_repository"], rows[request]["own_datasheet"]), (False, True))
		self.assertEqual(rows[request]["tds_description"], "needs a sheet")
		self.assertEqual((rows[gone]["in_repository"], rows[gone]["own_datasheet"]), (False, False))

	def test_an_unknown_project_is_refused(self):
		with self.assertRaises(frappe.DoesNotExistError):
			get_import_rows("no-such-project-xyz")
