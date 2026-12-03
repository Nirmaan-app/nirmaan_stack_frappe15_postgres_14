# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# See license.txt

"""The patch `v3_0.drop_invoice_data` (#1811, L1).

`invoice_data` was the JSON of a PO's or WO's invoices before v3.0 moved them to `Vendor Invoices`
(`v3_0.migrate_invoices_to_vendor_invoices`). No doctype has the field and no code reads it; the column was left on
`tabProcurement Orders` and `tabService Requests`. The owner accepted losing the entries that migration did not
match (#1811, 2026-12-03). Every older patch that reads the column runs before this one in `patches.txt`.

Each test puts the column back as an older site has it, runs the patch, and checks it is gone and a second run
is safe. A site that never had the column is the second run's case.

`put_back_columns` is also the #1811 rename patch's test helper (`api/service_requests/
test_legacy_print_invoice_fields_patch`).

Run:  DEVENV test --module nirmaan_stack.api.invoices.test_drop_invoice_data_patch

⚠️ RUNS AGAINST THE SITE DATABASE: it adds and drops `invoice_data` on the two tables (the patch drops it anyway).
"""

import frappe
from frappe.tests.utils import FrappeTestCase

from nirmaan_stack.patches.v3_0 import drop_invoice_data as patch


def has_column(table: str, column: str) -> bool:
    """Read from the database, not Frappe's cached column list, which the patches' DDL leaves stale."""
    return bool(frappe.db.sql(
        "SELECT 1 FROM information_schema.columns WHERE table_name = %s AND column_name = %s", (table, column)))


def put_back_columns(case, columns, *, keep_existing=False):
    """Add each `(table, column, sql type)` the site lacks, as an older site has it, and drop it when `case` ends.

    With `keep_existing`, a column the site already has is left alone, data and all, and only the ones added here
    are dropped (a fresh site never had it; an older one still does). Without it, every listed column is dropped
    at the end, as the patch under test drops it.

    The drop is registered first, so a failed add leaves nothing behind. Each drop runs and commits on its own
    after a rollback, so one failure (reported, not swallowed) never strands the others on the shared DB."""
    added = [c for c in columns if not keep_existing or not has_column(c[0], c[1])]
    case.addCleanup(_drop_columns, added)
    for table, column, sql_type in added:
        frappe.db.sql_ddl(f'ALTER TABLE "{table}" ADD COLUMN IF NOT EXISTS {column} {sql_type}')
        frappe.cache.hdel("table_columns", table)
    frappe.db.commit()


def _drop_columns(columns):
    frappe.db.rollback()
    failed = []
    for table, column, _ in columns:
        try:
            frappe.db.sql_ddl(f'ALTER TABLE "{table}" DROP COLUMN IF EXISTS {column}')
            frappe.db.commit()  # sql_ddl commits before its statement, not after
        except Exception as e:
            frappe.db.rollback()
            failed.append(f"{table}.{column}: {e}")
        frappe.cache.hdel("table_columns", table)
    if failed:
        raise AssertionError(f"left on the site DB: {failed}")


class TestDropInvoiceDataPatch(FrappeTestCase):
    def setUp(self):
        super().setUp()
        put_back_columns(self, [(table, "invoice_data", "json") for table in patch.TABLES])

    def test_the_column_goes_from_both_tables(self):
        patch.execute()
        self.assertEqual([t for t in patch.TABLES if has_column(t, "invoice_data")], [])
        self.assertFalse(frappe.db.has_column("Procurement Orders", "invoice_data"))
        self.assertFalse(frappe.db.has_column("Service Requests", "invoice_data"))

    def test_a_second_run_is_safe(self):
        patch.execute()
        patch.execute()
        self.assertEqual([t for t in patch.TABLES if has_column(t, "invoice_data")], [])
