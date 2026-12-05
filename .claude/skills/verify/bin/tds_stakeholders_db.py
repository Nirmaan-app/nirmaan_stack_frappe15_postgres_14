"""DB side of `walk_tds_stakeholders.py`. Read-only: it commits nothing.

    devenv.sh script <task> .claude/skills/verify/bin/tds_stakeholders_db.py pick <user>
    devenv.sh script <task> .claude/skills/verify/bin/tds_stakeholders_db.py find <role profile>
    devenv.sh script <task> .claude/skills/verify/bin/tds_stakeholders_db.py unset <user>
    devenv.sh script <task> .claude/skills/verify/bin/tds_stakeholders_db.py after <project> <stakeholder name>

`pick` prints one line `PICK {...}`: for `<user>`, a readable project whose TDS list holds a New Make or Project
Custom row with its own datasheet (the source: the rows a non-PMO role sees greyed "Admin/PMO only"), and another
readable project with a TDS setup (the target). Newest first; never a fixed id. `find` does the same for the first
unlocked user of a role profile that has such a pair (`PICK null` when none).

`after` prints the stakeholder named, its logo's File, and the target's Client box with its newest logo File.
"""

import json
import sys

import frappe

from nirmaan_stack.api.tds.import_rows import get_import_rows

PCUS = "PCUS"  # = PROJECT_CUSTOM_ID_PREFIX in frontend/src/utils/tdsRequestRules.ts


def readable_projects(user):
    frappe.set_user(user)
    try:
        return frappe.get_list("Projects", fields=["name", "project_name"], order_by="creation desc", limit_page_length=0)
    finally:
        frappe.set_user("Administrator")


def admin_only_rows(project):
    """Rows of `project` the Import dialog greys "Admin/PMO only" for other roles (`importVerdict`): not legacy,
    a Project Custom or New Make (not in the Repository), with its own datasheet. As (item name, make)."""
    found = []
    for r in get_import_rows(project):
        item_id = r.tds_item_id or ""
        custom = item_id.startswith(PCUS)
        if not custom and (not item_id or item_id.startswith(("ITEM-", "CUS-"))):
            continue
        new = custom or (not r.in_repository and (r.tds_status == "New" or r.own_datasheet))
        if new and r.own_datasheet:
            found.append({"item": r.tds_item_name, "make": r.tds_make})
    return found


def plan(user):
    projects = readable_projects(user)
    with_setup = set(frappe.get_all("Project TDS Setting", pluck="tds_project_id"))
    for source in projects:
        rows = admin_only_rows(source.name)
        if not rows:
            continue
        target = next((p for p in projects if p.name in with_setup and p.name != source.name), None)
        if target:
            return {"user": user, "target": dict(target), "source": {**source, "admin_only": rows}}
    return None


def pick(user):
    print("PICK " + json.dumps(plan(user)))


def unset(user):
    """The newest project `user` can read that has no TDS setup yet."""
    with_setup = set(frappe.get_all("Project TDS Setting", pluck="tds_project_id"))
    found = next((p for p in readable_projects(user) if p.name not in with_setup), None)
    print("UNSET " + json.dumps(found and dict(found)))


def unlocked(profile):
    """Enabled users of `profile` the access gate will not lock (as `free_users.py` decides)."""
    held = {r[0] for r in frappe.db.sql('SELECT DISTINCT asset_assigned_to FROM "tabAsset Management"')}
    return [
        u for u, has_project in frappe.db.sql(
            """SELECT nu.name, nu.has_project FROM "tabNirmaan Users" nu JOIN "tabUser" u ON u.name = nu.name
               WHERE u.enabled = 1 AND nu.role_profile = %s ORDER BY nu.name""", (profile,))
        if u not in held and str(has_project) == "true"
    ]


def find(profile):
    for user in unlocked(profile):
        found = plan(user)
        if found:
            print("PICK " + json.dumps(found))
            return
    print("PICK null")


def after(project, stakeholder):
    s = frappe.db.get_value("TDS Stakeholders", {"stakeholder_name": stakeholder},
                            ["name", "stakeholder_name", "stakeholder_type", "logo", "owner"], as_dict=True)
    print("stakeholder:", dict(s) if s else None)
    if s:
        print("stakeholder logo files:", frappe.get_all(
            "File", filters={"attached_to_doctype": "TDS Stakeholders", "attached_to_name": s.name},
            fields=["name", "file_url"]))
    setting = frappe.db.get_value("Project TDS Setting", {"tds_project_id": project},
                                  ["name", "client_name", "client_logo"], as_dict=True)
    print("setting client:", dict(setting) if setting else None)
    if setting:
        print("setting client logo file:", frappe.get_all(
            "File", filters={"attached_to_doctype": "Project TDS Setting", "attached_to_name": setting.name,
                             "file_url": setting.client_logo or "-"},
            fields=["name", "file_url", "creation"]))


cmd, *args = sys.argv[1:]
{"pick": pick, "find": find, "unset": unset, "after": after}[cmd](*args)
