"""Eight bill fields were REMOVED from `Outflow Import Row` (#1811, L4).

They held a Collect payment's own bill and its Bill check while a person decided the line (#1642). Since #1708 a
Collect payment is created like any wallet spend, so its bill becomes its Expense's `Expense Bill` and is read
there; nothing writes these fields on a line any more. The bill links and the "bill not copied" note stay: the
Cashbook job still writes them on every line.

The columns stay in the database: the already-run patch `v3_0.create_open_collect_payment_expenses` reads
`stored_bill` (through `cashbook_open_lines.open_lines`) on a site that has not run it yet.

Run: DEVENV test --module nirmaan_stack.api.outflow_import.test_row_bill_fields_removed
"""

import frappe
from frappe.tests.utils import FrappeTestCase

from nirmaan_stack.api.outflow_import.cashbook_open_lines import open_lines

ROW = "Outflow Import Row"
REMOVED = (
    "stored_bill",
    "bill_check",
    "bill_check_reason",
    "read_claimed_at",
    "read_total",
    "read_invoice_no",
    "read_invoice_date",
    "reader_output",
)
KEPT = ("bill_links", "bill_problem")


class TestRowBillFieldsStayRemoved(FrappeTestCase):
    def test_the_row_has_none_of_the_removed_bill_fields(self):
        meta = frappe.get_meta(ROW)
        self.assertEqual([f for f in REMOVED if meta.get_field(f)], [], "removed by #1811: no line holds a bill")

    def test_the_row_keeps_its_bill_links_and_not_copied_note(self):
        meta = frappe.get_meta(ROW)
        self.assertEqual([f for f in KEPT if not meta.get_field(f)], [], "the Cashbook job writes these")

    def test_a_site_that_never_had_the_columns_still_lists_open_lines(self):
        """A site set up after #1811 (CI's) never gets `stored_bill`, and the patches' `open_lines` must still run
        there. The column is hidden inside this test's transaction (PostgreSQL DDL is transactional) and the rollback
        brings it back with its data."""
        frappe.db.rollback()
        try:
            if frappe.db.has_column(ROW, "stored_bill"):
                frappe.db.sql(f'ALTER TABLE "tab{ROW}" RENAME COLUMN stored_bill TO stored_bill_hidden_by_test')
            frappe.cache.hdel("table_columns", f"tab{ROW}")
            self.assertEqual(open_lines(["Collect Payment"], lines=[]), [])
        finally:
            frappe.db.rollback()
            frappe.cache.hdel("table_columns", f"tab{ROW}")
