# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""Merged items in a priced workbook download (spec #1773, ticket #1776; ADR-0051).

A client sheet can merge a Unit, Qty, Rate or Amount cell down over several rows: one item whose
description runs on. The rows below the merge's top are merged rows (#1774); their figures belong
to the top row. Before rates are stamped, a priced download:

  - leaves out any rate still stored on a merged row (`drop_merged_row_rates`), and counts it;
  - splits exactly the vertical merges over a unit / qty / rate / amount column of each sheet it
    exports (`split_role_column_merges`), keeping each split cell's look, and leaves every other
    merge. The fidelity check then expects exactly that many fewer merged ranges.

Both downloads (the client one in export_writeback and the internal one) import these helpers, so
the one exception to "never change the client's structure" is made in one place.
"""
from __future__ import annotations

import copy

from openpyxl.utils import column_index_from_string

from nirmaan_stack.services.boq_category.persist import merged_into_row_by_node
from nirmaan_stack.services.boq_parser.orchestrator import MERGE_ROLE_ROLES

# The look a split cell keeps, copied off the covered cell before the unmerge replaces it with a
# fresh unstyled cell. openpyxl holds a covered cell's border (the merge's edges) and no fill.
_LOOK = ("border", "number_format", "alignment", "font")


def drop_merged_row_rates(pricing_rows: list[dict]) -> tuple[list[dict], int]:
    """Split the stored rates (each with its committed `node`) into those to write and the count
    left out because their row is a merged row. Which rows are merged is read through the one
    batched rule, `merged_into_row_by_node`."""
    merged = merged_into_row_by_node({p["node"] for p in pricing_rows if p.get("node")})
    kept = [p for p in pricing_rows if p.get("node") not in merged]
    return kept, len(pricing_rows) - len(kept)


def _merge_role_column_indexes(column_role_map: dict) -> set[int]:
    """The 1-based column indexes the committed column_role_map gives a merge role."""
    cols = set()
    for col, entry in (column_role_map or {}).items():
        role = entry.get("role") if isinstance(entry, dict) else entry
        if role in MERGE_ROLE_ROLES:
            try:
                cols.add(column_index_from_string(str(col)))
            except ValueError:
                continue
    return cols


def split_role_column_merges(ws, column_role_map: dict) -> int:
    """Unmerge every vertical merge on `ws` whose columns overlap a unit / qty / rate / amount
    column of the committed `column_role_map`, keeping each covered cell's border, number format,
    alignment and font. Every other merge (single-row, or over other columns only) is left.
    Returns the number of ranges split, which the fidelity check subtracts from its merge count."""
    role_cols = _merge_role_column_indexes(column_role_map)
    targets = [
        mcr for mcr in ws.merged_cells.ranges
        if mcr.max_row > mcr.min_row and any(mcr.min_col <= c <= mcr.max_col for c in role_cols)
    ]
    for mcr in targets:
        covered = [
            (row, col, {a: copy.copy(getattr(ws.cell(row, col), a)) for a in _LOOK})
            for row, col in mcr.cells
            if (row, col) != (mcr.min_row, mcr.min_col)
        ]
        ws.unmerge_cells(mcr.coord)
        for row, col, look in covered:
            cell = ws.cell(row, col)
            for attr, value in look.items():
                setattr(cell, attr, value)
    return len(targets)
