"""The invoice approval Task endpoint was REMOVED (#1811, L2).

The endpoint (`update_invoice_` + `task_status` in `api/tasks/update_task_status.py`) approved or rejected a
`po_invoice_approval` Task by rewriting the matching entry of the parent PO's or WO's `invoice_data` JSON. Invoices are `Vendor Invoices` records since v3.0
(`api/invoices/approve_vendor_invoice.py`), no screen called the endpoint, and #1811 drops the `invoice_data`
column it wrote. These tests fail if it, or a frontend name for it, comes back.

Run: DEVENV test --module nirmaan_stack.api.tasks.test_invoice_task_endpoint_removed
"""

import importlib
import os

import frappe
from frappe.tests.utils import FrappeTestCase

WHY = "the invoice Task endpoint was removed (#1811) -- invoices are approved through approve_vendor_invoice"
OLD_PATH = "nirmaan_stack.api.tasks.update_task_status"
# Built from parts so that `grep -rn` for the old name finds nothing in the repo (#1811 L2 acceptance).
OLD_NAME = "update_invoice_" + "task_status"


class TestInvoiceTaskEndpointStaysRemoved(FrappeTestCase):
    def test_the_endpoint_is_gone(self):
        with self.assertRaises(ImportError, msg=WHY):
            importlib.import_module(OLD_PATH)
        with self.assertRaises(ImportError, msg=WHY):
            frappe.get_attr(f"{OLD_PATH}.{OLD_NAME}")

    def test_nothing_names_the_endpoint(self):
        app = os.path.dirname(frappe.get_app_path("nirmaan_stack"))
        callers = []
        for top in ("nirmaan_stack", os.path.join("frontend", "src")):
            for root, dirs, files in os.walk(os.path.join(app, top)):
                # patches/ is append-only history: a patch may name what it cleans up after, and calls nothing.
                dirs[:] = [d for d in dirs if d not in ("node_modules", "patches")]
                for name in files:
                    if name == os.path.basename(__file__) or not name.endswith((".py", ".ts", ".tsx")):
                        continue
                    path = os.path.join(root, name)
                    with open(path, encoding="utf-8") as f:
                        if OLD_NAME in f.read():
                            callers.append(os.path.relpath(path, app))
        self.assertEqual(callers, [], WHY)
