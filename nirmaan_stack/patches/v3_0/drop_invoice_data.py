# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""Drop the `invoice_data` column from `tabProcurement Orders` and `tabService Requests` (#1811, L1).

It held a PO's or WO's invoices as JSON before v3.0 moved them to `Vendor Invoices`
(`v3_0.migrate_invoices_to_vendor_invoices`). No doctype has had the field since, and its last writer, the
invoice approval Task endpoint of `api/tasks/update_task_status.py`, is removed in the same change; the column was left behind because a model
sync never drops one.

This patch is **destructive**: the entries the v3.0 migration did not match to a Vendor Invoice go with the column.
The owner accepted that loss (#1811, 2026-12-03). Every older patch that reads the column is earlier in
`patches.txt`, so a site that has not yet run them runs them first. No backup: the owner's sign-off is for losing
them.

It also disables the custom Desk Query Reports that read the column (owner, #1811 L1 addition, 2026-12-03): they
showed only pre-migration invoices and would fail on the missing column. Invoice lists come from Vendor Invoices.
A site without one of them skips it.

DDL, no `doc_events`: nothing is derived from the column. The reports' `disabled` flag is set raw: no doc_events
on Report, and nothing is derived from it. Idempotent: `DROP COLUMN IF EXISTS`, and disabling twice is a no-op.
"""

import frappe

TABLES = ("tabProcurement Orders", "tabService Requests")

REPORTS = ("All SR Invoices", "VENDOR/PO/INVOICES", "Updated all invoices", "Paid Payments")


def execute():
    for report in REPORTS:
        if frappe.db.exists("Report", report):
            frappe.db.set_value("Report", report, "disabled", 1, update_modified=False)
    for table in TABLES:
        frappe.db.sql_ddl(f'ALTER TABLE "{table}" DROP COLUMN IF EXISTS invoice_data')
        frappe.cache.hdel("table_columns", table)
