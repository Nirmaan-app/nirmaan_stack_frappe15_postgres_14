# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# See license.txt

"""The patch `v3_0.rename_work_order_legacy_print_invoice_fields` (#1811, L3).

A Work Order's `invoice_no` / `invoice_date` were saved by the retired "Generate Tax Invoice" dialog for the
"SR Invoice" print format. They are renamed `legacy_print_invoice_no` / `legacy_print_invoice_date`, so the
coming shared invoice template does not read them as a live invoice number. The one live reader is the next
*RA number* (an "RA-n" written in the saved number counts), so the rename must keep each Work Order's next RA
number as it was.

Each test puts the old columns back as an older site still has them, runs the patch, and checks the values moved,
the next RA number held, and a second run changes nothing.

Run:  DEVENV test --module nirmaan_stack.api.service_requests.test_legacy_print_invoice_fields_patch

⚠️ RUNS AGAINST THE SITE DATABASE: it adds and drops the two old columns on `tabService Requests` (the patch
drops them anyway) and plants the GST Hold fixture's `TEST-GSTH-*` rows, purged after each test.
"""

import frappe
from frappe.utils import getdate

from nirmaan_stack.api.service_requests.generated_invoices import get_generated_invoices
from nirmaan_stack.api.service_requests.test_generated_invoices import SR, GeneratedInvoiceTestCase
from nirmaan_stack.patches.v3_0 import rename_work_order_legacy_print_invoice_fields as patch

OLD_NO = "INV-25-26-TESTX-RA-3"


class TestLegacyPrintInvoiceFieldsPatch(GeneratedInvoiceTestCase):
    def setUp(self):
        super().setUp()
        self.wo = self._wo()
        frappe.db.commit()
        self._put_back_old_columns()
        self.addCleanup(self._drop_old_columns)
        frappe.db.sql('UPDATE "tabService Requests" SET invoice_no = %s, invoice_date = %s WHERE name = %s',
                      (OLD_NO, "2025-04-30", self.wo))
        frappe.db.commit()

    @staticmethod
    def _put_back_old_columns():
        frappe.db.sql_ddl('ALTER TABLE "tabService Requests" ADD COLUMN IF NOT EXISTS invoice_no varchar(140)')
        frappe.db.sql_ddl('ALTER TABLE "tabService Requests" ADD COLUMN IF NOT EXISTS invoice_date date')
        frappe.cache.hdel("table_columns", "tabService Requests")

    @staticmethod
    def _drop_old_columns():
        """Leave the table as the patch does, whatever a failed test left."""
        frappe.db.rollback()
        frappe.db.sql_ddl('ALTER TABLE "tabService Requests" DROP COLUMN IF EXISTS invoice_no')
        frappe.db.sql_ddl('ALTER TABLE "tabService Requests" DROP COLUMN IF EXISTS invoice_date')
        frappe.db.commit()  # sql_ddl commits before its statement, not after: the purge's rollback would undo it
        frappe.cache.hdel("table_columns", "tabService Requests")

    def test_the_saved_number_and_date_move_to_the_legacy_fields(self):
        patch.execute()
        moved = frappe.db.get_value(SR, self.wo, ["legacy_print_invoice_no", "legacy_print_invoice_date"],
                                    as_dict=True)
        self.assertEqual((moved.legacy_print_invoice_no, getdate(moved.legacy_print_invoice_date)),
                         (OLD_NO, getdate("2025-04-30")))
        self.assertFalse(frappe.db.has_column(SR, "invoice_no"))
        self.assertFalse(frappe.db.has_column(SR, "invoice_date"))

    def test_the_next_ra_number_holds_across_the_rename(self):
        self.assertEqual(frappe.db.get_value(SR, self.wo, "invoice_no"), OLD_NO)
        patch.execute()
        self.assertEqual(get_generated_invoices(self.wo)["next_ra_number"], 4)

    def test_a_second_run_changes_nothing(self):
        patch.execute()
        frappe.db.set_value(SR, self.wo, "legacy_print_invoice_no", "INV-EDITED-RA-7", update_modified=False)
        frappe.db.commit()
        patch.execute()
        self.assertEqual(frappe.db.get_value(SR, self.wo, "legacy_print_invoice_no"), "INV-EDITED-RA-7")
