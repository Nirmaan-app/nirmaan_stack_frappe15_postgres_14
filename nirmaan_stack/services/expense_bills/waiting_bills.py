# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""A Vendor that comes to hold a GSTIN links the Expense bills waiting with it (#1820, spec #1812 story 36, ADR-0056).

A bill waits when it is its Expense's latest, not Rejected, has no Vendor, and the GSTIN its Vendor follows
(`bill_details.vendor_gstin_of`) is one no Vendor held: one not Matched (*Vendor not confirmed*), or one whose
Expense Vendor could not be made (a blank supplier name). Whenever a Vendor comes to hold a GSTIN (created, by a person or by `vendor_by_gstin.resolve_vendor`; its
GSTIN edited), the Vendors `on_update` hook (`integrations/controllers/vendors.py`) calls `link_waiting_bills`.

Each bill's Vendor is set as every other one is: `vendor_by_gstin.put_vendor` on the document, then a save, so
whatever a Vendor set on a bill runs (a Version, and any hook) runs for each.

⚠️ A BILL ANOTHER TRANSACTION HOLDS IS SKIPPED, NEVER WAITED FOR (`FOR UPDATE SKIP LOCKED`). An Expense Vendor is
created on a connection of its own while its caller holds the bill it is for (`vendor_by_gstin._on_own_connection`):
waiting for that bill would wait on the caller, which waits for the create. Whoever holds a bill sets its Vendor
itself (Approve and Confirm through `bill_details.put_details`, a reading through `reading.link_vendor`). The
Expense is locked before its bill (THE ONE LOCK ORDER, the package docstring); a bill whose Expense is gone (a retired
orphan, which no list shows) is skipped too.
"""

from __future__ import annotations

import frappe

from nirmaan_stack.services.expense_bills import BILL_DOCTYPE, REJECTED
from nirmaan_stack.services.expense_bills.bill_details import vendor_gstin_of
from nirmaan_stack.services.vendor_by_gstin import accepted_gstin, put_vendor


def link_waiting_bills(vendor: str, gstin) -> list[str]:
    """Link every Expense bill waiting with `gstin` (any case or spacing) and no Vendor to Vendor `vendor`, which now
    holds it; the names of the bills linked. Only a bill that still counts waits: its Expense's latest, not Rejected
    (a replaced or rejected bill is a record and keeps no Vendor). A GSTIN no Vendor may be found by
    (`vendor_by_gstin.accepted_gstin`) links none. A bill that fails to save is left as it was and logged, so the
    Vendor's own save never fails for it. Does not commit."""
    from nirmaan_stack.nirmaan_stack.doctype.vendors.vendors import normalized_gstin_sql

    normal = accepted_gstin(gstin)
    if not normal:
        return []
    candidates = frappe.db.sql(
        f"""SELECT name, expense_doctype, expense FROM "tab{BILL_DOCTYPE}"
            WHERE COALESCE(vendor, '') = '' AND is_latest = 1 AND status <> %(rejected)s
              AND ({normalized_gstin_sql("supplier_gstin")} = %(gstin)s
                   OR {normalized_gstin_sql("read_supplier_gstin")} = %(gstin)s)
            ORDER BY creation""",
        {"gstin": normal, "rejected": REJECTED},
        as_dict=True,
    )
    return [row.name for row in candidates if _link_one(row, vendor, normal)]


def _link_one(row, vendor: str, gstin: str) -> bool:
    """Bill `row` onto `vendor` when it still waits with `gstin` and nobody else holds it or its Expense."""
    savepoint = f"link_bill_{frappe.generate_hash(length=8)}"
    messages = len(frappe.local.message_log or [])
    frappe.db.savepoint(savepoint)
    try:
        if not (_lock_or_skip(row.expense_doctype, row.expense) and _lock_or_skip(BILL_DOCTYPE, row.name)):
            frappe.db.rollback(save_point=savepoint)
            return False
        # Both rows are held now; these reads take nothing new and keep the one lock order visible.
        frappe.get_doc(row.expense_doctype, row.expense, for_update=True)
        bill = frappe.get_doc(BILL_DOCTYPE, row.name, for_update=True)
        still_waits = bill.is_latest and bill.status != REJECTED and not bill.vendor
        if not still_waits or accepted_gstin(vendor_gstin_of(bill)) != gstin:
            frappe.db.rollback(save_point=savepoint)
            return False
        put_vendor(bill, vendor)
        bill.save(ignore_permissions=True)
    except Exception:
        frappe.db.rollback(save_point=savepoint)
        del frappe.local.message_log[messages:]
        frappe.log_error(title=f"Expense bill {row.name} not linked to Vendor {vendor}")
        return False
    frappe.db.release_savepoint(savepoint)
    return True


def _lock_or_skip(doctype: str, name: str) -> bool:
    """Lock record `name` of `doctype` unless another transaction holds it (or it is gone): True when locked."""
    return bool(frappe.db.sql(f'SELECT 1 FROM "tab{doctype}" WHERE name = %s FOR UPDATE SKIP LOCKED', name))
