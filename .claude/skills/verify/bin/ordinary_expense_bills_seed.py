"""Seed the ordinary expense bills walk (`walk_ordinary_expense_bills.py`, #1818, spec #1812) on an env DB.

    devenv.sh script <task> .claude/skills/verify/bin/ordinary_expense_bills_seed.py <stamp>

Makes one made-up Approved Project Expense paid by bank (no Cashbook batch, no card statement, no Porter order):
₹1,180 on the first project and the first project Expense Type, paid by "WalkOE <stamp> Payer", described
"WalkOE <stamp> office supplies", with no invoice and no Expense bill. Saved through the document layer.
Prints one line `ORDINARY_EXPENSE_BILLS_SEED {json}`. Writes to the env DB only (its own commit).
"""

import json
import sys

import frappe

stamp = sys.argv[1]
project = frappe.get_all("Projects", pluck="name", order_by="creation asc", limit=1)[0]
project_type = frappe.db.get_value("Expense Type", {"project": 1}, "name")
payer = f"WalkOE {stamp} Payer"
description = f"WalkOE {stamp} office supplies"
name = frappe.get_doc({
    "doctype": "Project Expenses", "status": "Approved", "amount": 1180, "projects": project, "type": project_type,
    "payment_by": payer, "description": description,
}).insert(ignore_permissions=True).name
frappe.db.commit()
print("ORDINARY_EXPENSE_BILLS_SEED " + json.dumps(
    {"name": name, "project": project, "payer": payer, "description": description}))
