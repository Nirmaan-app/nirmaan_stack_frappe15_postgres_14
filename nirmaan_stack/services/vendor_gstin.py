# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""A Vendor's GSTIN, compared the one way every reader compares it (#1815, spec #1812).

One GSTIN names one Vendor. Two GSTINs are the same when they match after `normalize_gstin`: upper
case, every space removed. The database's unique rule (`Vendors.GSTIN_UNIQUE_INDEX`) indexes the
same normal form in SQL (`Vendors.NORMALIZED_GSTIN_SQL`): change both together. Pure: no `frappe`.
"""

import re

_WHITESPACE = re.compile(r"\s+")


def normalize_gstin(value) -> str:
	"""`" 27abcde 1234f1z5 "` -> `"27ABCDE1234F1Z5"`; blank or `None` -> `""`. No format check."""
	if not value:
		return ""
	return _WHITESPACE.sub("", str(value)).upper()
