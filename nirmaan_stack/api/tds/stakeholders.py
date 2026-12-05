"""TDS Stakeholders: adding a company to the shared list, and copying its logo into a project's TDS setup.

A pick in TDS setup copies the stakeholder's name and a NEW copy of its logo into the project's own Project TDS
Setting fields; the project owns that copy from then on. Editing or deleting a stakeholder therefore never changes
a project already set up, and deleting either File (each deletes its own stored object) never reaches the other.
"""

import frappe
from frappe import _

from nirmaan_stack.services.stored_files import StoredFileMissing, copy_file
from nirmaan_stack.services.tds_stakeholders import STAKEHOLDER_TYPES

STAKEHOLDER_DOCTYPE = "TDS Stakeholders"
SETTING_DOCTYPE = "Project TDS Setting"

# The six setup boxes' logo fields on Project TDS Setting (spellings as stored).
LOGO_FIELDS = (
	"client_logo",
	"mananger_logo",
	"architect_logo",
	"consultant_logo",
	"gc_contractor_logo",
	"mep_contractorlogo",
)


@frappe.whitelist()
def get_stakeholders():
	"""Every TDS Stakeholder, A to Z, each with its Types (in the setup dialog's order): what the six TDS setup boxes and
	the manager list. Types are child rows (`TDS Stakeholder Type`), and a child doctype has no permission rows of
	its own, so a plain list load of them is refused to all but Administrator: this reads them after checking the
	caller may read the list."""
	frappe.has_permission(STAKEHOLDER_DOCTYPE, "read", throw=True)
	rows = frappe.get_list(
		STAKEHOLDER_DOCTYPE,
		fields=["name", "stakeholder_name", "stakeholder_type", "logo", "customer"],
		order_by="stakeholder_name asc",
		limit_page_length=0,
	)
	types = {}
	for t in frappe.get_all(
		"TDS Stakeholder Type",
		filters={"parenttype": STAKEHOLDER_DOCTYPE, "parent": ["in", [r.name for r in rows] or ["-"]]},
		fields=["parent", "stakeholder_type"],
	):
		types.setdefault(t.parent, set()).add(t.stakeholder_type)
	for r in rows:
		found = types.get(r.name) or {r.stakeholder_type}
		r["types"] = [t for t in STAKEHOLDER_TYPES if t in found]
	return rows


@frappe.whitelist(methods=["POST"])
def add_stakeholder(stakeholder_types, stakeholder_name, logo=None):
	"""Add a company to the list with its Types (a list, or its JSON) and its logo when given, and return
	{"name", "stakeholder_name"}.

	`logo`: the URL of the caller's own unattached upload, which becomes the stakeholder's. Every role that can
	open TDS setup may add (the doctype's create permission); none but Admin may edit, so the logo is set here,
	on insert. Refuses a name already in the list (`TDSStakeholders.validate`) and an upload that is not the
	caller's own unattached one.
	"""
	upload = None
	if logo:
		upload = frappe.db.get_value(
			"File",
			{"file_url": logo, "owner": frappe.session.user, "attached_to_doctype": ["is", "not set"]},
			"name",
			order_by="creation desc",
		)
		if not upload:
			frappe.throw(_("Upload the logo again, then add the stakeholder."))
	types = _types_in_dialog_order(stakeholder_types)
	doc = frappe.get_doc(
		{
			"doctype": STAKEHOLDER_DOCTYPE,
			# The old single Type, kept until that field is removed: the first Type.
			"stakeholder_type": types[0],
			"types": [{"stakeholder_type": t} for t in types],
			"stakeholder_name": stakeholder_name,
			"logo": logo or None,
		}
	)
	doc.insert()
	if upload:
		# Only the link moves (as `submit.attach_upload` does): no bytes are copied, no storage hook fires.
		frappe.db.set_value(
			"File",
			upload,
			{"attached_to_doctype": STAKEHOLDER_DOCTYPE, "attached_to_name": doc.name, "attached_to_field": "logo"},
			update_modified=False,
		)
	frappe.db.commit()
	return {"name": doc.name, "stakeholder_name": doc.stakeholder_name}


@frappe.whitelist(methods=["POST"])
def copy_stakeholder_logo(stakeholder, setting, fieldname):
	"""Copy `stakeholder`'s logo into a new File attached to Project TDS Setting `setting`'s logo field
	`fieldname`, and return {"file_url": <the copy's URL>}, or {"file_url": None} when it has no logo.

	The caller writes the URL into the field with the rest of the setup, as it does an uploaded logo. Refuses a
	field that is not one of the six logo fields, a caller who can't edit the setting, and a logo whose bytes
	can't be read.
	"""
	if fieldname not in LOGO_FIELDS:
		frappe.throw(_("{0} is not a TDS setup logo field.").format(fieldname))
	frappe.get_doc(SETTING_DOCTYPE, setting).check_permission("write")
	source = frappe.db.get_value(STAKEHOLDER_DOCTYPE, stakeholder, ["stakeholder_name", "logo"], as_dict=True)
	if not source:
		frappe.throw(_("TDS Stakeholder {0} not found.").format(stakeholder), frappe.DoesNotExistError)
	if not source.logo:
		return {"file_url": None}
	logo_file = frappe.db.get_value(
		"File", {"file_url": source.logo, "attached_to_doctype": STAKEHOLDER_DOCTYPE, "attached_to_name": stakeholder},
		"name",
	) or frappe.db.get_value("File", {"file_url": source.logo}, "name")
	try:
		if not logo_file:
			raise StoredFileMissing(source.logo)
		copy = copy_file(logo_file, SETTING_DOCTYPE, setting, df=fieldname)
	except StoredFileMissing:
		frappe.throw(
			_("The logo of {0} can't be read. Upload a logo for this project instead.").format(source.stakeholder_name)
		)
	frappe.db.commit()
	return {"file_url": copy.file_url}


def _types_in_dialog_order(stakeholder_types):
	"""`stakeholder_types` (a list, or its JSON) as known Types, each once, in the setup dialog's order. Refuses an
	empty list and an unknown Type."""
	given = stakeholder_types
	if isinstance(given, str):
		given = frappe.parse_json(given) if given.strip().startswith("[") else [given]
	given = set(given or [])
	unknown = given - set(STAKEHOLDER_TYPES)
	if unknown:
		frappe.throw(_("{0} is not a TDS Stakeholder Type.").format(", ".join(sorted(unknown))))
	if not given:
		frappe.throw(_("Pick at least one Type."))
	return [t for t in STAKEHOLDER_TYPES if t in given]
