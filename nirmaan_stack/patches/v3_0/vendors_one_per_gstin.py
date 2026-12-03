# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# See license.txt

"""One GSTIN, one Vendor: put on the database's unique rule (#1815, spec #1812).

A partial unique index on each Vendor's normal-form GSTIN (upper case, spaces removed), built by the
controller (`Vendors.ensure_one_vendor_per_gstin`, the one owner of its shape). Blank GSTINs stay allowed
many times.

REFUSE, NEVER HEAL. Vendors that already share a GSTIN are named and the patch fails; which one keeps the
GSTIN is a person's decision. The patch runner rolls back and runs it again on the next migrate. Measured on
dev data before writing (backup of 2026-11-28): no shared GSTIN.

DDL only; no row is written, so no hook is skipped. No commit: the patch runner commits after `execute`.
"""

from nirmaan_stack.nirmaan_stack.doctype.vendors.vendors import ensure_one_vendor_per_gstin


def execute():
	ensure_one_vendor_per_gstin()
