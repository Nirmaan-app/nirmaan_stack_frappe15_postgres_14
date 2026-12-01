"""Three made-up open ICICI Bank Statement lines for `walk_icici_one_expense.py`, all with one Tran. Id, amount, date
and direction (`passbook_line_fixture`, the lines the tests stage): `first` and `twin` in one import, with a remark
each (two different lines that share a Tran. Id), and `copy` in a second import, with `first`'s remark (the same bank
line staged again by a statement that overlaps).

    devenv.sh script <task> .claude/skills/verify/bin/icici_one_expense_seed.py <stamp>

Prints `tran_id:`, each line's name (`first:`, `twin:`, `copy:`) and remark (`first_remark:`, `twin_remark:`), each
import (`batch_one:`, `batch_two:`), `type:` (a Non Project expense type) and the made-up Accountant Lead the walk
drives (`walk-accountant-lead@example.com`, made once). Writes only to the env DB.
"""

import sys

import frappe

from nirmaan_stack.api.outflow_import.passbook_line_fixture import stage_batch, stage_line

STAMP = sys.argv[1]
EMAIL, ROLE = "walk-accountant-lead@example.com", "Nirmaan Accountant Lead"

if not frappe.db.exists("User", EMAIL):
    user = frappe.new_doc("User")
    user.update({"email": EMAIL, "first_name": "Walk Accountant Lead", "send_welcome_email": 0})
    user.flags.no_welcome_mail = True
    user.insert(ignore_permissions=True)
frappe.get_doc("User", EMAIL).add_roles(ROLE)
# Raw: `Nirmaan Users` is the app's user mirror; the walk only needs its profile, which feeds no recompute.
frappe.db.set_value("Nirmaan Users", EMAIL, "role_profile", f"{ROLE} Profile", update_modified=False)
print(f"user_lead: {EMAIL}")

tran_id = f"WALKTRAN{STAMP}"
remarks = {"first": f"WalkInsuranceRenewal{STAMP}1", "twin": f"WalkInsuranceRenewal{STAMP}2"}
batch_one, batch_two = stage_batch(), stage_batch()
lines = {
    "first": stage_line(batch_one, tran_id, remarks["first"]),
    "twin": stage_line(batch_one, tran_id, remarks["twin"]),
    "copy": stage_line(batch_two, tran_id, remarks["first"]),
}
frappe.db.commit()

print(f"tran_id: {tran_id}")
for key, line in lines.items():
    print(f"{key}: {line}")
print(f"first_remark: {remarks['first']}")
print(f"twin_remark: {remarks['twin']}")
print(f"batch_one: {batch_one}")
print(f"batch_two: {batch_two}")
print(f"type: {frappe.db.get_value('Expense Type', {'non_project': 1, 'project': 0}, 'name')}")
