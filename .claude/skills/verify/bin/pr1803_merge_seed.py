"""Seed the Electrical sheet of the PR #1803 merge walk on the env DB: switch BCS on for one Electrical committed sheet.

    devenv.sh script <task> .claude/skills/verify/bin/pr1803_merge_seed.py

Picks the current committed sheet on a project the Projects list shows (a status set) whose categorised rows are most
often Electrical (at least 20, all of them when any such sheet exists), and turns BCS on through the same two endpoints the
pricing page's BCS switch and its column dialog call (`set_bcs_enabled`, `confirm_bcs_columns`), with the sheet's own
Total Quantity column and its Amount column(s) (Total, else Supply + Installation). A sheet that already has BCS on is
left as it is. Idempotent. Commits to the env DB only. Prints `ELECTRICAL <json>` (boq, BoQ title, project name, sheet).
"""

import json

import frappe

from nirmaan_stack.api.boq.wizard.bcs import confirm_bcs_columns, set_bcs_enabled

frappe.set_user("Administrator")
best, pick = (0.0, 0), None
for s in frappe.db.sql(
    """select s.boq, s.sheet_name, s.commit_version, s.column_role_map, coalesce(s.bcs_enabled, 0) as bcs_enabled,
              b.boq_name, b.project
       from "tabBoQ Sheet" s join "tabBOQs" b on b.name = s.boq join "tabProjects" p on p.name = b.project
       where s.is_current = 1 and coalesce(p.status, '') <> ''
       order by s.boq desc, s.sheet_name""",
    as_dict=True,
):
    elec, total = frappe.db.sql(
        """select count(*) filter (where lower(coalesce(discipline, '')) = 'electrical'), count(*)
           from "tabBoQ Row Category" where boq = %s and sheet_name = %s and committed_version = %s and is_current = 1""",
        (s.boq, s.sheet_name, s.commit_version),
    )[0]
    score = ((elec / total) if total else 0.0, elec)
    if elec >= 20 and score > best:
        best, pick = score, s
if not pick:
    raise SystemExit("no Electrical committed sheet with 20+ categorised rows on a listed project")

if not pick.bcs_enabled:
    roles = json.loads(pick.column_role_map) if isinstance(pick.column_role_map, str) else (pick.column_role_map or {})
    by_role = {}
    for col, role in roles.items():
        by_role.setdefault(role if isinstance(role, str) else (role or {}).get("role"), []).append(col)
    qty = by_role.get("qty_total") or []
    amount = by_role.get("amount_total") or (by_role.get("amount_supply", []) + by_role.get("amount_install", []))
    common = dict(boq_name=pick.boq, sheet_name=pick.sheet_name, committed_version=pick.commit_version)
    set_bcs_enabled(**common, enabled=1)
    print("CONFIRM", confirm_bcs_columns(**common, qty_cols=json.dumps(qty[:1]), amount_cols=json.dumps(amount)))
    frappe.db.commit()

print("ELECTRICAL", json.dumps({
    "boq": pick.boq, "boq_name": pick.boq_name, "sheet_name": pick.sheet_name, "electrical_share": round(best[0], 3),
    "project_name": (frappe.db.get_value("Projects", pick.project, "project_name") or "").strip(),
}))
