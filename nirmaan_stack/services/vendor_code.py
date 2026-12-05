# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""A Vendor's Vendor Code, read from its GSTIN (owner, 2026-12-05).

Four parts of the GSTIN, joined with "-": the 6th character (the PAN's holder type: C Company, F Firm,
P Individual…), the 1st-2nd (state code), the 8th-11th (the PAN's 4 digits) and the 13th (the PAN's
registration number in that state). `29AARCA4819R2ZN` -> `C-29-4819-2`.

Blank when the Vendor has no GSTIN; no PAN fallback. Not unique: two Vendors may share a code (owner
ruling); the Vendor ID stays the key. Set on every Vendor save by `Vendors.validate`, and once for the
Vendors from before it by `patches/v3_0/backfill_vendor_code.py`. Pure: no `frappe`.
"""

from nirmaan_stack.services.vendor_gstin import normalize_gstin

GSTIN_LENGTH = 15


def vendor_code_from_gstin(gstin) -> str:
	"""`"29AARCA4819R2ZN"` -> `"C-29-4819-2"`, read in normal form (upper case, spaces removed). `""` when
	`gstin` is blank or not 15 characters. No other format check: the Vendor forms check the format."""
	g = normalize_gstin(gstin)
	if len(g) != GSTIN_LENGTH:
		return ""
	return f"{g[5]}-{g[0:2]}-{g[7:11]}-{g[12]}"
