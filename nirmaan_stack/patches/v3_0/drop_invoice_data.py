# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""Drop the `invoice_data` column from `tabProcurement Orders` and `tabService Requests` (#1811, L1).

It held a PO's or WO's invoices as JSON before v3.0 moved them to `Vendor Invoices`
(`v3_0.migrate_invoices_to_vendor_invoices`). No doctype has had the field since, and its last writer, the
`update_invoice_task_status` endpoint, is removed in the same change; the column was left behind because a model
sync never drops one.

This patch is **destructive**: the entries the v3.0 migration did not match to a Vendor Invoice go with the column.
The owner accepted that loss (#1811, 2026-12-03). Every older patch that reads the column is earlier in
`patches.txt`, so a site that has not yet run them runs them first. No backup: the owner's sign-off is for losing
them.

DDL, no `doc_events`: nothing is derived from the column. Idempotent: `DROP COLUMN IF EXISTS`.
"""

import frappe

TABLES = ("tabProcurement Orders", "tabService Requests")


def execute():
    for table in TABLES:
        frappe.db.sql_ddl(f'ALTER TABLE "{table}" DROP COLUMN IF EXISTS invoice_data')
        frappe.cache.hdel("table_columns", table)
