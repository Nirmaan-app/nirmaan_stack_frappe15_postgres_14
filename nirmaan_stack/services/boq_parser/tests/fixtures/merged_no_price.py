"""Vertical merges over no rate or amount column (spec #1773, owner decision Q1, corrected 2026-11-28): a row under
one is a merged row unless it holds a qty or rate of its own in a cell no merge covers. Each sheet is built in a temp
file per test (no committed .xlsx); made-up items only. The first two shapes come from real client sheets.

UNIT_ONLY, sheet "Electrical", header on row 4:
  A Sl No | B Description | C Unit | D Qty | E Rate | F Amount
  5-7  three cables, each with its own qty, rate and amount; only Unit is merged down C5:C7. No row is marked.

PER_AREA_QTY, sheet "Task Light", header on row 4:
  A Sl No | B Description | C Make/Model | D Unit | E Qty Block A (a per-area qty) | F Qty | G Rate | H Amount
  5-8  four fittings, each with its own unit, qty, rate and amount; Make/Model C5:C8 and the per-area qty E5:E8
       are merged down, row 5 holding a per-area qty of 59. No row is marked, and rows 6-8 have no per-area qty: never
       row 5's 59, which would count it four times in that area.

QTY_UNIT_NOTHING_OWN, sheet "Wiring", header on row 4:
  A Sl No | B Description | C Unit | D Qty | E Rate | F Amount
  5-7  one item: Unit and Qty merged down C5:C7 and D5:D7, its rate and amount on row 5; rows 6 and 7 carry a
       description only. Rows 6 and 7 are merged rows of row 5, with no qty (never row 5's copied).
"""
from __future__ import annotations

from pathlib import Path

import openpyxl

HEADER_ROW = 4
AREA = "Block A"

_PLAIN_ROLES = {
    "A": {"role": "sl_no", "area": None},
    "B": {"role": "description", "area": None},
    "C": {"role": "unit", "area": None},
    "D": {"role": "qty_total", "area": None},
    "E": {"role": "rate_combined", "area": None},
    "F": {"role": "amount_total", "area": None},
}


def _sheet(title, header, rows, merges, path: Path) -> Path:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = title
    for _ in range(HEADER_ROW - 1):
        ws.append([])
    ws.append(header)
    for values in rows:
        ws.append(values)
    for rng in merges:
        ws.merge_cells(rng)
    wb.save(path)
    wb.close()
    return path


# Each shape: its data rows, {covered row: merged_into (None = not a merged row)}, and
# {row: (qty, rate)} of the rows that carry their own (None where the row has none).
UNIT_ONLY = {
    "sheet_name": "Electrical",
    "rows": range(5, 8),
    "covered": {6: None, 7: None},
    "figures": {5: (40, 120), 6: (25, 180), 7: (60, 95)},
    "column_role_map": _PLAIN_ROLES,
}


def build_unit_only(path: Path) -> Path:
    descs = ("Copper cable 4 sq mm, two core", "Copper cable 6 sq mm, two core", "Earthing strip 25x3 mm")
    rows = [[n, desc, "rm" if n == 1 else None, qty, rate, qty * rate]
            for n, (desc, (qty, rate)) in enumerate(zip(descs, UNIT_ONLY["figures"].values()), start=1)]
    return _sheet(UNIT_ONLY["sheet_name"], ["Sl No", "Description", "Unit", "Qty", "Rate", "Amount"], rows,
                  ["C5:C7"], path)


PER_AREA_QTY = {
    "sheet_name": "Task Light",
    "rows": range(5, 9),
    "covered": {6: None, 7: None, 8: None},
    "figures": {5: (6, 1450), 6: (4, 2100), 7: (8, 980), 8: (2, 3300)},
    "column_role_map": {
        "A": {"role": "sl_no", "area": None},
        "B": {"role": "description", "area": None},
        "C": {"role": "make_model", "area": None},
        "D": {"role": "unit", "area": None},
        "E": {"role": "qty", "area": AREA},
        "F": {"role": "qty_total", "area": None},
        "G": {"role": "rate_combined", "area": None},
        "H": {"role": "amount_total", "area": None},
    },
}


def build_per_area_qty(path: Path) -> Path:
    descs = ("Desk lamp, LED 7 W", "Under-shelf light, LED 10 W", "Clip-on reading light, LED 5 W",
             "Wall-mounted task light, LED 12 W")
    rows = [[n, desc, "Sample Make LX" if n == 1 else None, "nos", 59 if n == 1 else None, qty, rate, qty * rate]
            for n, (desc, (qty, rate)) in enumerate(zip(descs, PER_AREA_QTY["figures"].values()), start=1)]
    return _sheet(PER_AREA_QTY["sheet_name"],
                  ["Sl No", "Description", "Make/Model", "Unit", "Qty Block A", "Qty", "Rate", "Amount"], rows,
                  ["C5:C8", "E5:E8"], path)


QTY_UNIT_NOTHING_OWN = {
    "sheet_name": "Wiring",
    "rows": range(5, 8),
    "covered": {6: 5, 7: 5},
    "figures": {5: (12, 450), 6: (None, None), 7: (None, None)},
    "column_role_map": _PLAIN_ROLES,
}


def build_qty_unit_nothing_own(path: Path) -> Path:
    rows = [[1, "Point wiring for light, 1.5 sq mm", "pts", 12, 450, 5400],
            [None, "in concealed conduit"],
            [None, "including switch box"]]
    return _sheet(QTY_UNIT_NOTHING_OWN["sheet_name"], ["Sl No", "Description", "Unit", "Qty", "Rate", "Amount"],
                  rows, ["C5:C7", "D5:D7"], path)


SHAPES = (
    (UNIT_ONLY, build_unit_only),
    (PER_AREA_QTY, build_per_area_qty),
    (QTY_UNIT_NOTHING_OWN, build_qty_unit_nothing_own),
)
