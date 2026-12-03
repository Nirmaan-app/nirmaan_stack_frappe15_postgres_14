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

#: A `Vendors` filter for an ordinary Vendor (any type but Expense Vendor): what a fixture picks when it needs a
#: Vendor that orders, credit and bank-line suggestions read.
ORDINARY_VENDOR = {"vendor_type": ["!=", EXPENSE_VENDOR]}

# The ID prefix of a type whose name is not its prefix: `VEN-Expense-0001`, not `VEN-Expense Vendor-0001`.
_ID_PREFIX = {EXPENSE_VENDOR: "Expense"}


def id_prefix(vendor_type: str | None) -> str:
    """The naming series a Vendor of `vendor_type` is numbered in: `VEN-<type>-`."""
    return f"VEN-{_ID_PREFIX.get(vendor_type, vendor_type)}-"


def pan_from_gstin(gstin: str | None) -> str | None:
    """The PAN inside a GSTIN: its characters 3 to 12. None when the GSTIN is not 15 characters."""
    clean = normalize_gstin(gstin)
    return clean[2:12] if len(clean) == 15 else None
