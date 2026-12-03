# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""Vendors lifecycle: a Vendor that comes to hold a GSTIN links the Expense bills waiting with it (#1820, spec #1812
story 36; `services/expense_bills/waiting_bills`).

`on_update` runs on every write path of a Vendor through the document layer: Add Vendor, Edit Vendor, Desk, the
Expense Vendor `vendor_by_gstin` creates, and on insert as on save. Only a save that gives the Vendor a GSTIN or
changes it does anything, so the nightly credit job's save of every Vendor costs nothing here.
"""

from nirmaan_stack.services.expense_bills.waiting_bills import link_waiting_bills


def on_update(doc, method=None):
    """Link the Expense bills waiting with Vendor `doc`'s GSTIN, when this save gave it one or changed it."""
    if doc.vendor_gst and doc.has_value_changed("vendor_gst"):
        link_waiting_bills(doc.name, doc.vendor_gst)
