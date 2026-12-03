# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""Text from outside (a reader's output, a statement) made fit for a Frappe Data field (spec #1812 review).

PostgreSQL refuses a string holding a NUL character, and a Data field is `varchar(140)`: either makes the whole
save fail. `fit_data_field` is applied once, where such text becomes a field's value. Pure: no `frappe`.
"""

import unicodedata

#: A Data field's length when its doctype gives none (`varchar(140)`).
DATA_LENGTH = 140

_LINE_BREAKS = "\t\n\r"


def fit_data_field(value, length: int = DATA_LENGTH) -> str:
    """`value` as a Data field may hold it: tabs and line breaks become spaces, NUL and every other control
    character is dropped, the ends are trimmed, and it is cut to `length` characters. Blank or `None` -> `""`.

    `"Neelgiri\\x00 Paints\\n"` -> `"Neelgiri Paints"`."""
    if not value:
        return ""
    kept = (
        " " if ch in _LINE_BREAKS else ch
        for ch in str(value)
        if ch in _LINE_BREAKS or unicodedata.category(ch) != "Cc"
    )
    return "".join(kept).strip()[:length].strip()
