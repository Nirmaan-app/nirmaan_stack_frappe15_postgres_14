# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""Merged items in a priced workbook download (spec #1773, ticket #1776; ADR-0051).

A client sheet can merge a Unit, Qty, Rate or Amount cell down over several rows: one item whose
description runs on. The rows below the merge's top are merged rows (#1774); their figures belong
to the top row. Before rates are stamped, a priced download:

  - leaves out any rate still stored on a merged row (`drop_merged_row_rates`), and counts it;
  - splits exactly the vertical merges over a unit / qty / rate / amount column below the header
    row of each sheet it exports (`split_role_column_merges`), keeping each split cell's look,
    and leaves every other merge. The fidelity check then expects exactly that many fewer merged
    ranges.

A merge it leaves past the mapped columns still takes its columns: every column the download adds
(Nirmaan Remarks, and the internal download's cost block) goes in the first column that
`column_is_free` passes (#1786).

Both priced downloads use them: the client download (export_writeback) and the internal one
with BCS (export_bcs_writeback, #1782), which also leaves out a BCS cost stored on a merged row.
They live here because export_writeback may never name BCS.
"""
from __future__ import annotations

import frappe

from nirmaan_stack.services.boq_category.persist import merged_into_row_by_node

def merged_excel_rows(boq_sheet: str) -> set[int]:
    """The Excel rows of a committed BoQ Sheet that are merged rows, read through the one batched
    rule `merged_into_row_by_node` over the sheet's committed nodes."""
    row_by_node = dict(frappe.get_all(
        "BOQ Nodes", filters={"sheet": boq_sheet}, fields=["name", "source_row_number"],
        as_list=True,
    ))
    return {row_by_node[name] for name in merged_into_row_by_node(row_by_node)}


def drop_merged_row_rates(pricing_rows: list[dict], boq_sheet: str) -> tuple[list[dict], int]:
    """Split the stored rates of a committed BoQ Sheet into those to write and the count left out
    because their row is a merged row. Decided by the rate's Excel row, so a rate stored without
    its node is left out too. Any stored records carrying `excel_row` work the same way: the
    internal download passes its BCS cost rows through it too."""
    merged = merged_excel_rows(boq_sheet)
    kept = [p for p in pricing_rows if int(p["excel_row"]) not in merged]
    return kept, len(pricing_rows) - len(kept)


def column_is_free(ws, col_idx: int, header_row: int) -> bool:
    """True iff a download may add a column at `col_idx` (#1786): no cell of it holds a value (a
    formula cell's .value is its formula string, so it counts) and no merge reaching `header_row`
    or below covers it. A covered cell reads as empty but cannot be written, and a merge whose
    top-left cell is in the column counts too, so the ranges are checked, not the cell types. A
    title merge wholly above the header row is never written into, so it leaves the column free.
    Both placers call it: the Nirmaan Remarks column and the internal download's added columns."""
    for mcr in ws.merged_cells.ranges:
        if mcr.min_col <= col_idx <= mcr.max_col and mcr.max_row >= header_row:
            return False
    for r in range(1, (ws.max_row or 0) + 1):
        if ws.cell(row=r, column=col_idx).value not in (None, ""):
            return False
    return True
