# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""Rename a Work Order's `invoice_no` / `invoice_date` to `legacy_print_invoice_no` / `legacy_print_invoice_date`
(#1811, L3).

The retired "Generate Tax Invoice" dialog saved them for the old "SR Invoice" print (turned off by #1546). Nothing
writes them now. The new names keep the coming shared invoice template from reading them as a live invoice number.
Their one reader, the next RA number of a generated invoice (`generated_invoices._billing_state`), reads the new
name, so each Work Order's next RA number is what it was.

WHY NOT `frappe.model.utils.rename_field`. Its last step, `update_user_settings`, writes a MariaDB string literal in
double quotes, which PostgreSQL reads as a column name, so it fails on every site here. This does what
`snag_remark_rename_and_drop_comments` does: the model sync (this runs after it) has already added the new, empty
column, so each row's value is copied where the new column is still empty, then the old column is dropped. A second
run finds no old column and changes nothing, so it cannot overwrite a value written after the first.

Raw copy, no `doc_events`: nothing on a Work Order is derived from these two fields, so no recompute is skipped.
"""

import frappe

DOCTYPE = "Service Requests"
TABLE = f"tab{DOCTYPE}"
RENAMES = (("invoice_no", "legacy_print_invoice_no"), ("invoice_date", "legacy_print_invoice_date"))


def execute():
    for old, new in RENAMES:
        if not _has_column(old):
            continue
        frappe.db.sql(f'UPDATE "{TABLE}" SET {new} = {old} WHERE {old} IS NOT NULL AND {new} IS NULL')
        frappe.db.sql_ddl(f'ALTER TABLE "{TABLE}" DROP COLUMN IF EXISTS {old}')
        frappe.cache.hdel("table_columns", TABLE)


def _has_column(column: str) -> bool:
    """Read from the database, not Frappe's cached column list, which a DDL in the same process leaves stale."""
    return bool(
        frappe.db.sql(
            "SELECT 1 FROM information_schema.columns WHERE table_name = %s AND column_name = %s",
            (TABLE, column),
        )
    )
