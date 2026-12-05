"""Import TDS from Other Project: the server side of copying rows from another project's TDS list into the
Create New Request cart.

Nothing here saves a Project TDS row. Imported rows go into the cart and are sent through
`submit.submit_tds_request` like any other, with its checks (duplicates, project lock, Request ID) unchanged.
A New Make or Project Custom row brings its datasheet as a copy made when it is added to the cart
(`copy_row_datasheet`): a new File, owned by the importer and attached to nothing, which the send's
`_claim_upload` then claims. A copy, not the source's File: deleting either File deletes its stored object.
"""

import frappe
from frappe import _

from nirmaan_stack.api.tds.submit import REQUEST_NEW_PROFILES, ROW_DOCTYPE
from nirmaan_stack.services.role_profiles import has_role_profile
from nirmaan_stack.services.stored_files import StoredFileMissing, copy_file

DATASHEET_MISSING = "Datasheet missing"


@frappe.whitelist(methods=["POST"])
def copy_row_datasheet(row):
	"""Copy the datasheet Project TDS row `row` owns into a new private File for the caller.

	Admin, Developer or PMO Executive only (who may request New Makes and Project Custom items). Refuses with
	"Datasheet missing" when the row owns no datasheet File (a pick borrows its Repository Entry's) or its bytes
	can't be read.

	Returns: {"file_url": <the copy's URL>, "file_name": <its name>}
	"""
	if not has_role_profile(frappe.session.user, REQUEST_NEW_PROFILES):
		frappe.throw(_("Only Admin or PMO can import a New Make or Project Custom item."), frappe.PermissionError)
	# The caller must be able to read the source row, as the Import dialog's list (`get_import_rows`) requires.
	frappe.has_permission(ROW_DOCTYPE, "read", row, throw=True)

	file_url = frappe.db.get_value(ROW_DOCTYPE, row, "tds_attachment")
	source = file_url and frappe.db.get_value(
		"File", {"attached_to_doctype": ROW_DOCTYPE, "attached_to_name": row, "file_url": file_url}, "name"
	)
	if not source:
		frappe.throw(_("{0}: this row has no datasheet of its own to copy.").format(DATASHEET_MISSING))
	try:
		copy = copy_file(source)
	except StoredFileMissing:
		frappe.throw(_("{0}: the datasheet of this row can't be read.").format(DATASHEET_MISSING))
	frappe.db.commit()
	return {"file_url": copy.file_url, "file_name": copy.file_name}


SOURCE_FIELDS = [
	"name", "tds_item_id", "tds_item_name", "tds_make", "tds_status", "client_status", "tds_request_id",
	"tds_work_package", "tds_category", "tds_description", "tds_attachment",
]


@frappe.whitelist()
def get_import_rows(source_project):
	"""Every row of `source_project`'s TDS list the caller can read, with the facts the Import dialog's rules
	read (`frontend/src/utils/tdsRequestRules.ts` `importVerdict`):

	- `in_repository`: the TDS Item + make has a Repository Entry today;
	- `own_datasheet`: the row owns its datasheet File (a New Make or Project Custom upload);
	- `item_name`, `item_work_package`, `entry_attachment`: the TDS Item's name and Work Package today, and the
	  entry's datasheet, which a pick takes instead of the source row's frozen copy.
	"""
	if not frappe.db.exists("Projects", source_project):
		raise frappe.DoesNotExistError(_("Project {0} not found.").format(source_project))
	rows = frappe.get_list(
		ROW_DOCTYPE,
		filters={"tdsi_project_id": source_project},
		fields=SOURCE_FIELDS,
		order_by="creation desc",
		limit_page_length=0,
	)
	item_ids = sorted({r.tds_item_id for r in rows if r.tds_item_id})
	items = {
		g.name: g
		for g in frappe.get_all("TDS Items", filters={"name": ["in", item_ids or [""]]},
								fields=["name", "tds_item_name", "work_package"])
	}
	entries = {
		(e.tds_item, e.make): e.tds_attachment
		for e in frappe.get_all("TDS Repository", filters={"tds_item": ["in", item_ids or [""]]},
								fields=["tds_item", "make", "tds_attachment"])
	}
	owned = {
		(f.attached_to_name, f.file_url)
		for f in frappe.get_all(
			"File",
			filters={"attached_to_doctype": ROW_DOCTYPE, "attached_to_name": ["in", [r.name for r in rows] or [""]]},
			fields=["attached_to_name", "file_url"],
		)
	}
	for r in rows:
		item = items.get(r.tds_item_id)
		entry_key = (r.tds_item_id, r.tds_make)
		r.update(
			in_repository=entry_key in entries,
			own_datasheet=bool(r.tds_attachment) and (r.name, r.tds_attachment) in owned,
			item_name=item.tds_item_name if item else None,
			item_work_package=item.work_package if item else None,
			entry_attachment=entries.get(entry_key),
		)
	return rows
