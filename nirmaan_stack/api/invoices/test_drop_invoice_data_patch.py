# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# See license.txt

"""The patch `v3_0.drop_invoice_data` (#1811, L1).

`invoice_data` was the JSON of a PO's or WO's invoices before v3.0 moved them to `Vendor Invoices`
(`v3_0.migrate_invoices_to_vendor_invoices`). No doctype has the field and no code reads it; the column was left on
`tabProcurement Orders` and `tabService Requests`. The owner accepted losing the entries that migration did not
match (#1811, 2026-12-03). Every older patch that reads the column runs before this one in `patches.txt`.

Each test puts the column back as an older site has it, runs the patch, and checks it is gone and a second run
is safe. A site that never had the column is the second run's case.

Run:  DEVENV test --module nirmaan_stack.api.invoices.test_drop_invoice_data_patch

⚠️ RUNS AGAINST THE SITE DATABASE: it adds and drops `invoice_data` on the two tables (the patch drops it anyway).
"""

import frappe
from frappe.tests.utils import FrappeTestCase

from nirmaan_stack.patches.v3_0 import drop_invoice_data as patch

TABLES = ("tabProcurement Orders", "tabService Requests")


def _has_column(table):
    return bool(frappe.db.sql(
        "SELECT 1 FROM information_schema.columns WHERE table_name = %s AND column_name = 'invoice_data'", (table,)))


class TestDropInvoiceDataPatch(FrappeTestCase):
    def setUp(self):
        super().setUp()
        for table in TABLES:
            frappe.db.sql_ddl(f'ALTER TABLE "{table}" ADD COLUMN IF NOT EXISTS invoice_data json')
        frappe.db.commit()
        self.addCleanup(self._drop)

    @staticmethod
    def _drop():
        """Leave the tables as the patch does, whatever a failed test left."""
        frappe.db.rollback()
        for table in TABLES:
            frappe.db.sql_ddl(f'ALTER TABLE "{table}" DROP COLUMN IF EXISTS invoice_data')
        frappe.db.commit()  # sql_ddl commits before its statement, not after
        for table in TABLES:
            frappe.cache.hdel("table_columns", table)

    def test_the_column_goes_from_both_tables(self):
        patch.execute()
        self.assertEqual([t for t in TABLES if _has_column(t)], [])
        self.assertFalse(frappe.db.has_column("Procurement Orders", "invoice_data"))
        self.assertFalse(frappe.db.has_column("Service Requests", "invoice_data"))

    def test_a_second_run_is_safe(self):
        patch.execute()
        patch.execute()
        self.assertEqual([t for t in TABLES if _has_column(t)], [])
