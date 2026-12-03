# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""The Vendor types (`Vendors.vendor_type`), and what an Expense Vendor's type decides.

An Expense Vendor (spec #1812, #1817) is a Vendor the app creates from a bill's supplier GSTIN. It
is never offered for an order (the frontend's `utils/orderVendorTypes.ts`), the daily credit job
skips it (`tasks/vendor_credit_update.py`), and bank-line vendor suggestions leave it out
(`services/outflow_import/candidates.load_vendor_index`). The Select's options are pinned to
`VENDOR_TYPES` by `test_vendor_types`.
"""

from nirmaan_stack.services.vendor_gstin import normalize_gstin

EXPENSE_VENDOR = "Expense Vendor"
VENDOR_TYPES = ("Material", "Service", "Material & Service", EXPENSE_VENDOR)

#: THE ONE DEFINITION OF AN ORDINARY VENDOR (not an Expense Vendor), as SQL on `"tabVendors"`: a Vendor with a blank
#: type is ordinary (`IS DISTINCT FROM`, where `!=` would drop it). The credit job, bank-line suggestions and a
#: fixture's pick (`an_ordinary_vendor`) all read it.
NOT_EXPENSE_VENDOR_SQL = f"vendor_type IS DISTINCT FROM '{EXPENSE_VENDOR}'"

# The ID prefix of a type whose name is not its prefix: `VEN-Expense-0001`, not `VEN-Expense Vendor-0001`.
_ID_PREFIX = {EXPENSE_VENDOR: "Expense"}


def id_prefix(vendor_type: str | None) -> str:
    """The naming series a Vendor of `vendor_type` is numbered in: `VEN-<type>-`."""
    return f"VEN-{_ID_PREFIX.get(vendor_type, vendor_type)}-"


def pan_from_gstin(gstin: str | None) -> str | None:
    """The PAN inside a GSTIN: its characters 3 to 12. None when the GSTIN is not 15 characters."""
    clean = normalize_gstin(gstin)
    return clean[2:12] if len(clean) == 15 else None


def an_ordinary_vendor(*, named: bool = False, order_by: str = "modified DESC"):
    """For a test fixture: the first ordinary Vendor (`NOT_EXPENSE_VENDOR_SQL`) by `order_by`, with a vendor name when
    `named`, as `{name, vendor_name}`; None when there is none. Reads the database (`frappe` is imported here, so the
    module stays pure when loaded)."""
    import frappe

    named_sql = "AND COALESCE(vendor_name, '') <> ''" if named else ""
    rows = frappe.db.sql(
        f"""SELECT name, vendor_name FROM "tabVendors" WHERE {NOT_EXPENSE_VENDOR_SQL} {named_sql}
            ORDER BY {order_by} LIMIT 1""",
        as_dict=True,
    )
    return rows[0] if rows else None
