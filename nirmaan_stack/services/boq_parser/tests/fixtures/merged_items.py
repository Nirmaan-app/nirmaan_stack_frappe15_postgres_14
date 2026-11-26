"""The shared fixture workbook of spec #1773 (merged rate cells): `synthetic_merged_items.xlsx`.

An HVAC-shaped sheet with made-up items only. Every test of the spec loads it, so its layout is
fixed; change it only with every test that reads it.

Sheet "HVAC BOQ", header on row 4:
  A Sl No | B Description | C Unit | D Qty | E Rate | F Amount | G Qty Block A (a per-area qty)

  1-3  title merges A1:G1, A2:G2, A3:G3
  5    section "AIR HANDLING EQUIPMENT"
  6    item 1, no merge
  7-8  item 2: C, D, E and F each merged down rows 7-8 (a two-row item); row 8 is description only
  9-11 item 3: C, D, E and F each merged down rows 9-11 (a three-row item); rows 10, 11 description only
  12-13 a Description-only merge B12:B13 over items 4 and 5, which carry their own unit, qty, rate, amount
  14   item 6: Rate and Amount merged across E14:F14 (one row)
  15-16 item 7: the per-area qty column merged down G15:G16; row 16 is description only
  17   item 8, no merge

The merged rows are therefore 8 (top 7), 10 and 11 (top 9), and 16 (top 15).

Run `python merged_items.py` to write it; an existing file is left alone (see generate_synthetic._save).
"""
from __future__ import annotations

from pathlib import Path

import openpyxl

from nirmaan_stack.services.boq_parser.tests.fixtures.generate_synthetic import _save

FIXTURE_PATH: Path = Path(__file__).parent / "synthetic_merged_items.xlsx"
SHEET_NAME = "HVAC BOQ"
HEADER_ROW = 4
AREA = "Block A"

# Excel row -> the top row it is merged into, read off the merges below (not from a parse).
MERGED_ROWS: dict[int, int] = {8: 7, 10: 9, 11: 9, 16: 15}

# The sheet's column role map, in the stored sheet-config shape (BoQ Sheet Draft.sheet_config).
SHEET_CONFIG: dict = {
    "area_dimensions": [AREA],
    "column_role_map": {
        "A": {"role": "sl_no", "area": None},
        "B": {"role": "description", "area": None},
        "C": {"role": "unit", "area": None},
        "D": {"role": "qty_total", "area": None},
        "E": {"role": "rate_combined", "area": None},
        "F": {"role": "amount_total", "area": None},
        "G": {"role": "qty", "area": AREA},
    },
    "header_row": HEADER_ROW,
    "header_row_count": 1,
    "skip_top_rows_after_header": [],
    "top_header_rows_override": None,
}


def build(path: Path = FIXTURE_PATH) -> Path:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = SHEET_NAME

    for row, title in ((1, "SAMPLE TOWER - HVAC WORKS"), (2, "BILL OF QUANTITIES"),
                       (3, "PACKAGE 1 - AIR DISTRIBUTION")):
        ws.cell(row, 1, title)
        ws.merge_cells(f"A{row}:G{row}")

    rows = {
        4: ["Sl No", "Description", "Unit", "Qty", "Rate", "Amount", "Qty Block A"],
        5: ["A", "AIR HANDLING EQUIPMENT"],
        6: [1, "Galvanised sheet metal ducting, 24 gauge", "sqm", 120, 850, 102000, 120],
        7: [2, "Air handling unit 5000 CFM, double skin", "nos", 1, 100000, 100000, 1],
        8: [None, "complete with vibration isolators and canvas connection"],
        9: [3, "Fan coil unit 600 CFM, ceiling suspended", "nos", 3, 25000, 75000, 3],
        10: [None, "with three-way valve"],
        11: [None, "and condensate drain tray"],
        12: [4, "Supply air grille 600x600, powder coated", "nos", 10, 1500, 15000, 10],
        13: [5, None, "nos", 4, 1200, 4800, 4],
        14: [6, "Four-way ceiling diffuser", "nos", 8, 2000, None, 8],
        15: [7, "Volume control damper", "nos", 6, 900, 5400, 6],
        16: [None, "motorised, with actuator"],
        17: [8, "Room thermostat", "nos", 5, 400, 2000, 5],
    }
    for row, values in rows.items():
        for col, value in enumerate(values, start=1):
            if value is not None:
                ws.cell(row, col, value)

    for col in "CDEF":
        ws.merge_cells(f"{col}7:{col}8")
        ws.merge_cells(f"{col}9:{col}11")
    ws.merge_cells("B12:B13")
    ws.merge_cells("E14:F14")
    ws.merge_cells("G15:G16")

    _save(wb, path)
    return path


if __name__ == "__main__":
    print(build())
