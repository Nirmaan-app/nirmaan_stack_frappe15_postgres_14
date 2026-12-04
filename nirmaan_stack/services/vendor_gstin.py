# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""A Vendor's GSTIN, compared the one way every reader compares it (#1815, spec #1812).

One GSTIN names one Vendor. Two GSTINs are the same when they match after `normalize_gstin`: upper
case, every space removed. The database's unique rule (`Vendors.GSTIN_UNIQUE_INDEX`) indexes the
same normal form in SQL (`Vendors.NORMALIZED_GSTIN_SQL`): change both together. A GSTIN a Vendor may
be found or created by (`has_check_digit`, #1819) is 15 characters whose last is the check digit of
the first 14. Pure: no `frappe`.
"""

import re

_WHITESPACE = re.compile(r"\s+")
_ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
_MOD = len(_ALPHABET)  # 36


def normalize_gstin(value) -> str:
    """`" 27abcde 1234f1z5 "` -> `"27ABCDE1234F1Z5"`; blank or `None` -> `""`. No format check."""
    if not value:
        return ""
    return _WHITESPACE.sub("", str(value)).upper()


def gstin_check_digit(base14: str) -> str:
    """The GSTIN check digit (mod 36) of a GSTIN's first 14 characters, upper case. A character outside
    0-9 and A-Z raises `ValueError`."""
    factor, total = 2, 0
    for ch in reversed(base14):  # rightmost character first; the factor alternates 2, 1, 2, 1...
        prod = _ALPHABET.index(ch) * factor
        total += prod // _MOD + prod % _MOD
        factor = 1 if factor == 2 else 2
    return _ALPHABET[(_MOD - (total % _MOD)) % _MOD]


def has_check_digit(gstin: str) -> bool:
    """Is `gstin` (normal form) 15 characters whose last is the check digit of the first 14? A misread
    GSTIN almost always fails it. No other format check: the rule spec #1812 sets for finding or
    creating a Vendor by GSTIN."""
    if len(gstin) != 15:
        return False
    try:
        return gstin[14] == gstin_check_digit(gstin[:14])
    except ValueError:
        return False
