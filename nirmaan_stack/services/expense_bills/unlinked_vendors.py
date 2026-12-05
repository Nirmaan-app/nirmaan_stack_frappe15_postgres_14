# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""Expense Vendors listed for cleanup (spec #1812 story 39, #1824, GLOSSARY *Expense Vendor*): an Expense Vendor
that no Expense bill and no Porter Invoice links, as a re-match leaves one behind (#1820). A person removes it; the
app deletes no Vendor.

Membership is the one predicate `UNLINKED_EXPENSE_VENDOR_SQL`, on the Vendors row `v`. A bill of any status or
history links its Vendor: a rejected or replaced bill that still names it keeps it off the list.
"""

from __future__ import annotations

from nirmaan_stack.services.expense_bills import BILL_DOCTYPE
from nirmaan_stack.services.vendor_types import EXPENSE_VENDOR

PORTER_INVOICE = "Porter Invoice"

UNLINKED_EXPENSE_VENDOR_SQL = f"""(
    v.vendor_type = '{EXPENSE_VENDOR}'
    AND NOT EXISTS (SELECT 1 FROM "tab{BILL_DOCTYPE}" b WHERE b.vendor = v.name)
    AND NOT EXISTS (SELECT 1 FROM "tab{PORTER_INVOICE}" p WHERE p.vendor = v.name)
)"""

#: Every Expense Vendor on the cleanup list: `name`, `vendor_name`, `vendor_gst`, `creation`.
UNLINKED_EXPENSE_VENDORS_SQL = f"""
    SELECT v.name, v.vendor_name, v.vendor_gst, v.creation
    FROM "tabVendors" v
    WHERE {UNLINKED_EXPENSE_VENDOR_SQL}
"""
