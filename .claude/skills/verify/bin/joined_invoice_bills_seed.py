"""Seed the joined invoice walk (`walk_joined_invoice_bills.py`) on an env DB.

    devenv.sh script <task> .claude/skills/verify/bin/joined_invoice_bills_seed.py <stamp>

Makes three made-up ordinary expenses of ₹1,180 (paid by bank: no Cashbook batch, no card statement, no Porter order),
with no invoice and no Expense bill:

* an Approved Project Expense "WalkJI <stamp> project", on the first project and the first project Expense Type;
* an Approved Non Project Expense "WalkJI <stamp> non-project", on the first non-project Expense Type;
* a Paid Non Project Expense "WalkJI <stamp> paid", paid today (raw: a hand insert at Paid is refused).

Also the made-up Accountant Lead `walk-accountant-lead@example.com` (the app access gate leaves them open) and
Frappe's Home file folder if the env lacks it (every upload needs it). The Accountant comes from `office_rent_seed.py`.
Prints one line `JOINED_INVOICE_BILLS_SEED {json}`. Writes to the env DB only (its own commit).
"""

import json
import sys

import frappe
from frappe.utils import nowdate

stamp = sys.argv[1]
LEAD = "walk-accountant-lead@example.com"

if not frappe.db.exists("User", LEAD):
    user = frappe.new_doc("User")
    user.update({"email": LEAD, "first_name": "Walk Accountant Lead", "send_welcome_email": 0})
    user.flags.no_welcome_mail = True
    user.insert(ignore_permissions=True)
frappe.get_doc("User", LEAD).add_roles("Nirmaan Accountant Lead")
frappe.db.set_value("Nirmaan Users", LEAD, "role_profile", "Nirmaan Accountant Lead Profile", update_modified=False)

if not frappe.db.exists("File", "Home"):
    from frappe.core.doctype.file.utils import make_home_folder

    make_home_folder()

project = frappe.get_all("Projects", pluck="name", order_by="creation asc", limit=1)[0]
project_type = frappe.db.get_value("Expense Type", {"project": 1}, "name")
office_type = frappe.db.get_value("Expense Type", {"non_project": 1}, "name")

seeded = {"stamp": stamp, "lead": LEAD}
seeded["project"] = frappe.get_doc({
    "doctype": "Project Expenses", "status": "Approved", "amount": 1180, "projects": project, "type": project_type,
    "payment_by": f"WalkJI {stamp} Payer", "description": f"WalkJI {stamp} project",
}).insert(ignore_permissions=True).name
seeded["non_project"] = frappe.get_doc({
    "doctype": "Non Project Expenses", "status": "Approved", "amount": 1180, "type": office_type,
    "description": f"WalkJI {stamp} non-project",
}).insert(ignore_permissions=True).name

paid = f"WALK-JI-{stamp}"
cols = {"name": paid, "owner": LEAD, "modified_by": LEAD, "docstatus": 0, "idx": 0, "status": "Paid",
        "amount": 1180.0, "description": f"WalkJI {stamp} paid", "type": office_type, "payment_date": nowdate()}
frappe.db.sql(
    f'INSERT INTO "tabNon Project Expenses" (creation, modified, {", ".join(cols)}) '
    f'VALUES (NOW(), NOW(), {", ".join(["%s"] * len(cols))})',
    tuple(cols.values()),
)
seeded["paid"] = paid
frappe.db.commit()
print("JOINED_INVOICE_BILLS_SEED " + json.dumps(seeded))
