"""Which stored figures of a merged row are the parser's copies of its top row's (spec #1773, ticket #1790).

Before #1774 the reader copied a vertical merge's top cell into every cell below it, so a merged row committed then
carries its top row's qty, rate and amount, though those cells are empty in the client's workbook. This module
decides, without a parse, which of a committed node's figures are such copies. Pure: no frappe, no workbook.

A FIGURE is keyed (area, field): area None for the node's own field, else the area of its `BOQ Node Qty By Area`
child; field is one of NODE_FIGURES (a child carries the same names).

A COPY CANDIDATE is a figure that a covered cell of the row fed (`copy_candidates`) and no cell of the row's own
fed. The parse fills a figure from its column, and some from others when that is empty (qty from the per-area
qtys, total amount from supply + install or the per-area amounts, an area's amount from its qty and rate), so
FEEDS lists every column that can reach each figure; a candidate is one the fresh parse would leave empty.

A candidate is a COPY when its stored value equals the top row's (`split_copies`). One that differs was typed
over the copy by a person, and is kept.
"""

from __future__ import annotations

from nirmaan_stack.services.boq_parser.config import MERGE_ROLE_ROLES

NODE_FIGURES: tuple[str, ...] = (
    "qty", "supply_rate", "install_rate", "combined_rate", "supply_amount", "install_amount", "total_amount",
)

_KINDS = ("supply", "install", "combined")


def _feeds(role: str, area: str | None) -> set[tuple[str | None, str]]:
    """The figures a column of this role (and area) can feed, directly or through a derived figure."""
    if role not in MERGE_ROLE_ROLES:
        return set()  # a column no merge makes merged rows over feeds no copy
    total = (None, "total_amount")
    if role in ("qty", "qty_total") and area is None:
        return {(None, "qty")}
    if role == "qty":
        return {(None, "qty"), (area, "qty"), (area, "total_amount"), total}
    for kind in _KINDS:
        if role == f"rate_{kind}":
            return {(None, f"{kind}_rate")}
        if role == f"rate_{kind}_by_area":
            return {(area, f"{kind}_rate"), (area, "total_amount"), total}
    if role in ("amount_supply", "amount_install"):
        return {(None, role.replace("amount_", "") + "_amount"), total}
    if role == "amount_total":
        return {total}
    if role in ("amount_supply_by_area", "amount_install_by_area", "amount_total_by_area"):
        return {(area, role.removeprefix("amount_").removesuffix("_by_area") + "_amount"), total}
    return set()  # unit: a text role, the reader never copied it


def copy_candidates(role_map: dict, covered, own) -> set[tuple[str | None, str]]:
    """The figures of a merged row that a `covered` column fed and no `own` column fed. `role_map` is the
    committed `column_role_map` ({column letter: {"role", "area"}}); `covered` the row's merged-row cells'
    columns; `own` its columns that hold a value of their own."""
    def fed_by(columns):
        out = set()
        for col in columns:
            entry = role_map.get(col) or {}
            out |= _feeds(entry.get("role"), entry.get("area"))
        return out

    return fed_by(covered) - fed_by(own)


def split_copies(row: dict, top: dict, candidates) -> tuple[list, list]:
    """(copies, kept) among `candidates` (in their order): each non-empty figure of `row` equals its `top` row's
    figure (a copy) or not (kept: a person typed it). `row` and `top` map a figure key to its stored value; an
    empty figure (0 or None, how Frappe stores an empty number) is neither."""
    copies, kept = [], []
    for key in candidates:
        stored = row.get(key) or 0
        if stored:
            (copies if stored == (top.get(key) or 0) else kept).append(key)
    return copies, kept
