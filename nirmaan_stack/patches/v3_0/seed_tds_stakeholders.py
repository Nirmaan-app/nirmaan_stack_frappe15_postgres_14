# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""Seed the TDS Stakeholders list from every project's TDS setup (owner, 2026-12-03).

The six setup boxes used to take a typed name and an uploaded logo per project. This fills the shared list once
from what projects already hold, so the boxes have companies to pick:

1. Read the six name boxes and their logos from every Project TDS Setting, newest project first.
2. Skip "NA" (any case), blanks, and every name on the internal test project.
3. Names stay exactly as typed. The only collapse is names equal after ignoring capitals and extra spaces; the
   record keeps the spelling typed most often (a tie: the newest project's).
4. Types: every role the name was used in, once each, in the setup dialog's order (owner, 2026-12-04). The old
   single Type, kept until that field is removed, is the role used most often (a tie: the newest project's).
5. Logo: a real copy of the newest project's logo for that name, in any role. A logo that can't be read leaves the
   record without one, listed in the report; the dry run reads each logo too (writing nothing), so it lists them.
6. Customer is left empty. Project TDS Settings are not changed.
7. Safe to rerun: a name already in the list is not added again. It only gets the Types it is missing (Types are
   added, never removed; its name, logo and Customer are not touched). A company in the list with no Types at all
   (saved before the Types table existed and named on no project) gets its old single Type as its one Type.
8. Our own company, Nirmaan, which no project has given a logo: when it would have none (no project logo, or one
   that can't be read), it gets a copy of the app's own logo, `frontend/src/assets/logo-svg.svg`, the mark the TDS
   report and Handover Documents already print for it (`services/hod/header_logos.BUNDLED_LOGO`). A Nirmaan already
   in the list without a logo gets it on a rerun; nothing else already in the list is changed. (Owner, 2026-12-04.)

The planning is `services/tds_stakeholders.plan_stakeholders` (pure). `seed(dry_run=True)` writes nothing and
returns the report; `execute()` runs it for real.

The list has no doc_events. The logo is set with `set_value` after its copy exists (the copy needs the record to
attach to); nothing derives from it.
"""

from pathlib import Path

import frappe

from nirmaan_stack.services.stored_files import StoredFileMissing, copy_file, read_stored_bytes, store_file
from nirmaan_stack.services.tds_stakeholders import Usage, fold_stakeholder_name, plan_stakeholders

STAKEHOLDER = "TDS Stakeholders"
TEST_PROJECT = "TestCity-PROJ-00001"
# Our own company, which gets the app's own logo when no project gives it one (rule 8).
OWN_COMPANY = "Nirmaan"

# Each setup box: its role (the stakeholder Type), and its name and logo fields (spellings as stored).
BOXES = (
	("Client", "client_name", "client_logo"),
	("Project Manager", "manager_name", "mananger_logo"),
	("Architect", "architect_name", "architect_logo"),
	("Consultant", "data_tjxu", "consultant_logo"),
	("GC Contractor", "gc_contractor_name", "gc_contractor_logo"),
	("MEP Contractor", "mep_contractor_name", "mep_contractorlogo"),
)


def execute():
	print(seed(dry_run=False))
	frappe.db.commit()


def seed(dry_run=True, projects=None, own_company=OWN_COMPANY, own_logo=None, stakeholders=None):
	"""Plan the list from the Project TDS Settings (only `projects`' when given) and, unless `dry_run`, add each
	company not already in it, and the missing Types of those that are (rule 7). `own_company` gets the bytes of the
	file `own_logo` (default: the app's own logo) when it would have no logo (rule 8). The sweep for companies with no
	Types looks at the whole list, or only at `stakeholders` (names) when given. Returns the report. Commits nothing
	itself."""
	own_logo = Path(own_logo) if own_logo else _app_logo()
	own_key = fold_stakeholder_name(own_company)
	plan = plan_stakeholders(_usages(projects), skip_projects=(TEST_PROJECT,))
	existing = {
		fold_stakeholder_name(r.stakeholder_name): r
		for r in frappe.get_all(STAKEHOLDER, fields=["name", "stakeholder_name", "stakeholder_type", "logo"])
	}
	types_of = _types_of([r.name for r in existing.values()])
	already, unreadable, from_app, app_logo_missing, types_added = [], [], [], [], []
	for company in plan.companies:
		key = fold_stakeholder_name(company.name)
		own = key == own_key
		if key in existing:
			already.append(company.name)
			record = existing[key]
			missing = [t for t in company.types if t not in types_of.get(record.name, [])]
			if missing:
				if not dry_run:
					_add_types(record.name, missing)
				types_added.append((company.name, missing))
				types_of.setdefault(record.name, []).extend(missing)
			if own and not record.logo:
				_give_app_logo(company, record.name, own_logo, dry_run, from_app, app_logo_missing)
			continue
		record, copied = (None, _logo_readable(company)) if dry_run else _add(company)
		if own and not (company.logo and copied):
			_give_app_logo(company, record, own_logo, dry_run, from_app, app_logo_missing)
		elif not copied:
			unreadable.append(company.name)
	typeless = _fill_typeless(existing.values(), types_of, stakeholders, dry_run)
	return _report(plan, already, unreadable, from_app, app_logo_missing, own_logo, dry_run, types_added, typeless)


def _types_of(names):
	"""Each stakeholder's Types, by name, in row order."""
	types = {}
	for row in frappe.get_all("TDS Stakeholder Type", filters={"parent": ["in", list(names) or ["-"]],
															   "parenttype": STAKEHOLDER},
							  fields=["parent", "stakeholder_type"], order_by="idx asc"):
		types.setdefault(row.parent, []).append(row.stakeholder_type)
	return types


def _add_types(record, types):
	"""Rule 7: add `types` to a stakeholder already in the list, as Types rows after its own."""
	doc = frappe.get_doc(STAKEHOLDER, record)
	for t in types:
		doc.append("types", {"stakeholder_type": t})
	doc.save(ignore_permissions=True)


def _fill_typeless(records, types_of, only, dry_run):
	"""Rule 7: every company in the list with no Types (or only those named in `only`) gets its old single Type."""
	filled = []
	for record in records:
		if (only is not None and record.name not in only) or types_of.get(record.name) or not record.stakeholder_type:
			continue
		if not dry_run:
			_add_types(record.name, [record.stakeholder_type])
		filled.append((record.stakeholder_name, record.stakeholder_type))
	return filled


def _app_logo():
	"""The app's own Nirmaan logo, as shipped in the app (rule 8)."""
	return Path(frappe.get_app_path("nirmaan_stack")).parent / "frontend" / "src" / "assets" / "logo-svg.svg"


def _give_app_logo(company, record, own_logo, dry_run, from_app, app_logo_missing):
	"""Rule 8: give our own company a copy of the app's logo (the dry run only checks the file is there)."""
	if not own_logo.is_file():
		app_logo_missing.append(company.name)
		return
	if not dry_run:
		logo = store_file(own_logo.name, own_logo.read_bytes(), STAKEHOLDER, record, df="logo")
		frappe.db.set_value(STAKEHOLDER, record, "logo", logo.file_url, update_modified=False)
	from_app.append(company.name)


def _usages(projects):
	"""Every setup box of every Project TDS Setting, newest project first."""
	fields = ", ".join(f's."{name}", s."{logo}"' for _, name, logo in BOXES)
	condition = 'WHERE s.tds_project_id IN %(projects)s' if projects else ""
	rows = frappe.db.sql(
		f"""SELECT s.tds_project_id, {fields}
			FROM "tabProject TDS Setting" s LEFT JOIN "tabProjects" p ON p.name = s.tds_project_id
			{condition}
			ORDER BY p.creation DESC NULLS LAST, s.creation DESC""",
		{"projects": tuple(projects or ())},
		as_dict=True,
	)
	return [
		Usage(project=row.tds_project_id, role=role, name=row[name], logo=row[logo] or None)
		for row in rows
		for role, name, logo in BOXES
	]


def _logo_file(company):
	"""The File behind the company's logo URL (the newest, when several share it), or None."""
	return frappe.db.get_value("File", {"file_url": company.logo}, "name", order_by="creation desc")


def _logo_readable(company):
	"""Dry run: whether the real run could copy the company's logo. Reads the bytes; writes nothing."""
	if not company.logo:
		return True
	try:
		source = _logo_file(company)
		if not source:
			return False
		read_stored_bytes(source)
	except StoredFileMissing:
		return False
	return True


def _add(company):
	"""Insert one company, with a copy of its logo. Returns (the new record's name, False when the logo could not be
	read, so the company was added without one)."""
	doc = frappe.get_doc({
		"doctype": STAKEHOLDER,
		"stakeholder_name": company.name,
		"stakeholder_type": company.type,
		"types": [{"stakeholder_type": t} for t in company.types],
	})
	doc.insert(ignore_permissions=True)
	if not company.logo:
		return doc.name, True
	source = _logo_file(company)
	try:
		if not source:
			raise StoredFileMissing(company.logo)
		copy = copy_file(source, STAKEHOLDER, doc.name, df="logo")
	except StoredFileMissing:
		return doc.name, False
	frappe.db.set_value(STAKEHOLDER, doc.name, "logo", copy.file_url, update_modified=False)
	return doc.name, True


def _report(plan, already, unreadable, from_app, app_logo_missing, own_logo, dry_run, types_added, typeless):
	companies = sorted(plan.companies, key=lambda c: c.name.lower())
	by_type = {}
	for c in companies:
		for t in c.types:
			by_type[t] = by_type.get(t, 0) + 1
	several = [c for c in companies if len(c.types) > 1]
	no_logo = [c.name for c in companies if not c.logo and c.name not in from_app]
	lines = [
		f"TDS Stakeholders seed: {'DRY RUN, nothing written' if dry_run else 'REAL RUN'}",
		f"Companies planned: {len(companies)}; without a logo in any project: {len(no_logo)}",
		"By Type (a company with several Types counts in each): "
		+ ", ".join(f"{t} {n}" for t, n in sorted(by_type.items())),
		f"Companies with several Types: {len(several)}",
		f"Already in the list (not added again): {len(already)}",
		"",
		"Name | Types | Logo | Source projects (role)",
	]
	for c in companies:
		if c.name in from_app:
			logo = f"logo from the app's own logo ({own_logo.name})"
		else:
			logo = f"logo from {c.logo_project}" if c.logo else "no logo"
		sources = ", ".join(f"{project} ({role})" for project, role in c.sources)
		lines.append(f"{c.name} | {', '.join(c.types)} | {logo} | {sources}")
	lines += ["", "Without a logo:"] + [f"  {n}" for n in no_logo]
	lines += ["", "Skipped uses:"] + [f"  {s.project} ({s.role}): {s.name or '(blank)'} [{s.reason}]" for s in plan.skipped]
	lines += [f"Already in the list: {n}" for n in already]
	lines += [f"Logo could not be read: {n} (added without a logo)" for n in unreadable]
	lines += [f"Logo from the app's own logo: {n}" for n in from_app]
	lines += [f"App logo not found: {own_logo} ({n} has no logo)" for n in app_logo_missing]
	lines += [f"Types added: {n}: {', '.join(t)}" for n, t in types_added]
	lines += [f"Type from its old single Type: {n}: {t}" for n, t in typeless]
	return "\n".join(lines)
