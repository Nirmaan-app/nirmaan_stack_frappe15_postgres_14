# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""Merged items in a priced workbook download (spec #1773, tickets #1776 and #1789; ADR-0052).

A client sheet can merge a Unit, Qty, Rate or Amount cell down over several rows: one item whose
description runs on. The rows below the merge's top are merged rows (#1774); their figures belong
to the top row. A priced download keeps every merge of the client's file, and before rates are
stamped it leaves out, and counts, any rate still stored on a merged row and any rate aimed at a
covered cell of a merge, which a BoQ whose merged rows are not yet marked can still hold
(`leave_out_merged`), and any remark or colour stored on a merged row (`leave_out_merged_values`).

A merge it leaves past the mapped columns still takes its columns: every column the download adds
(Nirmaan Remarks, and the internal download's cost block) goes in the first column that
`column_is_free` passes (#1786).

Both priced downloads use them: the client download (export_writeback) and the internal one
with BCS (export_bcs_writeback, #1782), which also leaves out a BCS cost stored on a merged row.
They live here because export_writeback may never name BCS.
"""
from __future__ import annotations

import frappe
from openpyxl.cell.cell import MergedCell

from nirmaan_stack.services.boq_category.persist import merged_into_row_by_node


def merged_excel_rows(boq_sheet: str) -> set[int]:
    """The Excel rows of a committed BoQ Sheet that are merged rows, read through the one batched
    rule `merged_into_row_by_node` over the sheet's committed nodes."""
    row_by_node = dict(frappe.get_all(
        "BOQ Nodes", filters={"sheet": boq_sheet}, fields=["name", "source_row_number"],
        as_list=True,
    ))
    return {row_by_node[name] for name in merged_into_row_by_node(row_by_node)}


def drop_merged_row_records(records: list[dict], boq_sheet: str) -> tuple[list[dict], int]:
    """Split the stored records of a committed BoQ Sheet (rates, BCS cost rows, remarks, colours: any
    record carrying `excel_row`) into those to write and the count left out because their row is a
    merged row: a dormant value never reaches a download. Decided by the record's Excel row, so a
    record stored without its node is left out too."""
    merged = merged_excel_rows(boq_sheet)
    kept = [p for p in records if int(p["excel_row"]) not in merged]
    return kept, len(records) - len(kept)


def leave_out_merged_values(ws, pricing: list[dict], colors: list[dict], remarks: list[dict],
                            boq_sheet: str) -> tuple[list[dict], list[dict], list[dict], int]:
    """The rates, colours and remarks of `boq_sheet` both priced downloads may write on `ws`, and
    the count of values left out (the response's `merged_row_values_skipped`): rates through
    `leave_out_merged`, colours and remarks stored on a merged row through
    `drop_merged_row_records`. -> (pricing, colors, remarks, count left out)"""
    pricing, rates_left = leave_out_merged(ws, pricing, boq_sheet)
    colors, colors_left = drop_merged_row_records(colors, boq_sheet)
    remarks, remarks_left = drop_merged_row_records(remarks, boq_sheet)
    return pricing, colors, remarks, rates_left + colors_left + remarks_left


def leave_out_merged(ws, pricing_rows: list[dict], boq_sheet: str) -> tuple[list[dict], int]:
    """The rates of `boq_sheet` both priced downloads may write on `ws` (ADR-0052), and the count
    left out: those stored on a merged row (`drop_merged_row_records`) and those aimed at a covered
    cell of a merge, any cell of it but its top-left, which openpyxl refuses a value. The merge
    stays whole; its top-left cell is where its figure goes."""
    kept, _ = drop_merged_row_records(pricing_rows, boq_sheet)
    writable = [p for p in kept
                if not isinstance(ws[f"{p['col_letter']}{int(p['excel_row'])}"], MergedCell)]
    return writable, len(pricing_rows) - len(writable)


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
