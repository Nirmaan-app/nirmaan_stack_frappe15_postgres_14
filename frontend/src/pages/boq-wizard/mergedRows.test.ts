import { describe, expect, it } from "vitest";

import {
  canOpenRowDetail,
  dropMergedRowEntries,
  isBlankMergedFigure,
  isMergedRow,
  mergedChildrenStayLine,
  mergedRowBadge,
  mergedRowInputLockText,
  mergedRowLeftOutLines,
  mergedRowLockText,
  placeableChildren,
  shownCellValue,
  withoutDormantValues,
} from "./mergedRows";

describe("mergedRowBadge", () => {
  it("names the top row a merged row sits below", () => {
    expect(mergedRowBadge({ merged_into_row: 25 })?.label).toBe("Merged into row 25");
    expect(mergedRowBadge({ merged_into_row: 25 })?.title).toContain("merged with row 25");
  });

  it("says nothing for a row that is not merged (0, null or absent)", () => {
    expect(mergedRowBadge({ merged_into_row: 0 })).toBeNull();
    expect(mergedRowBadge({ merged_into_row: null })).toBeNull();
    expect(mergedRowBadge({})).toBeNull();
  });
});

describe("shownCellValue", () => {
  const total = { value_field: "qty_total", value_key: null };
  const area = { value_field: "qty_by_area", value_key: "Block A" };
  const rate = { value_field: "rate_combined", value_key: null };

  it("shows a merged row's quantity blank, not 0", () => {
    expect(shownCellValue({ merged_into_row: 7 }, total, 0)).toBeUndefined();
    expect(shownCellValue({ merged_into_row: 15 }, area, 0)).toBeUndefined();
    expect(shownCellValue({ merged_into_row: 15 }, area, null)).toBeUndefined();
  });

  it("shows a merged row's own quantity, from a cell its merge does not cover (owner, Q2)", () => {
    // Rate and amount merged over rows 35-37, each row with its own qty: the stored qty is the client's.
    expect(shownCellValue({ merged_into_row: 35 }, total, 4)).toBe(4);
    expect(shownCellValue({ merged_into_row: 35 }, area, 2.5)).toBe(2.5);
  });

  it("keeps the top row's and any unmerged row's quantity, 0 included", () => {
    expect(shownCellValue({ merged_into_row: 0 }, total, 1)).toBe(1);
    expect(shownCellValue({}, total, 0)).toBe(0);
  });

  it("leaves a merged row's other columns as they are", () => {
    expect(shownCellValue({ merged_into_row: 7 }, rate, 0)).toBe(0);
  });
});

describe("mergedRowLockText (the pricing editor)", () => {
  it("tells the pricer where the merged row's rate goes", () => {
    expect(mergedRowLockText({ merged_into_row: 9 })).toBe(
      "Merged with row 9 in the client's file. Price it on row 9.",
    );
  });

  it("says nothing for a row that is not merged", () => {
    expect(mergedRowLockText({ merged_into_row: 0 })).toBeNull();
    expect(mergedRowLockText({})).toBeNull();
  });
});

describe("isBlankMergedFigure (the pricing editor)", () => {
  const cols = [
    { value_field: "qty_total" },
    { value_field: "qty_by_area" },
    { value_field: "rate_combined" },
    { value_field: "rate_by_area" },
    { value_field: "amount_total" },
    { value_field: "amount_by_area" },
  ];

  it("shows a merged row's quantity, rate and amount blank, not 0", () => {
    for (const d of cols) expect(isBlankMergedFigure({ merged_into_row: 7 }, d, 0)).toBe(true);
  });

  it("shows a merged row whose Qty cell says RO (rate only, stored as 0) blank, never 0", () => {
    expect(isBlankMergedFigure({ merged_into_row: 35 }, { value_field: "qty_total" }, 0)).toBe(true);
    expect(shownCellValue({ merged_into_row: 35 }, { value_field: "qty_total" }, 0)).toBeUndefined();
  });

  it("shows a merged row's own quantity, read-only, and still no rate or amount (owner, Q2)", () => {
    expect(isBlankMergedFigure({ merged_into_row: 35 }, { value_field: "qty_total" }, 4)).toBe(false);
    expect(isBlankMergedFigure({ merged_into_row: 35 }, { value_field: "qty_by_area" }, 2)).toBe(false);
    for (const f of ["rate_combined", "rate_by_area", "amount_total", "amount_by_area"]) {
      expect(isBlankMergedFigure({ merged_into_row: 35 }, { value_field: f }, 500)).toBe(true);
    }
  });

  it("keeps a merged row's description and every unmerged row's figures", () => {
    expect(isBlankMergedFigure({ merged_into_row: 7 }, { value_field: "description" }, "x")).toBe(false);
    for (const d of cols) expect(isBlankMergedFigure({ merged_into_row: 0 }, d, 0)).toBe(false);
  });
});

describe("isMergedRow", () => {
  it("is true only when merged_into_row names a top row", () => {
    expect(isMergedRow({ merged_into_row: 7 })).toBe(true);
    expect(isMergedRow({ merged_into_row: 0 })).toBe(false);
    expect(isMergedRow({ merged_into_row: null })).toBe(false);
    expect(isMergedRow({})).toBe(false);
  });
});

describe("mergedRowInputLockText (#1781)", () => {
  it("names the top row a merged row's other inputs belong to", () => {
    expect(mergedRowInputLockText({ merged_into_row: 9 })).toBe(
      "Merged with row 9 in the client's file. Make changes on row 9.",
    );
  });

  it("says nothing for a row that is not merged", () => {
    expect(mergedRowInputLockText({ merged_into_row: 0 })).toBeNull();
    expect(mergedRowInputLockText({})).toBeNull();
  });
});

describe("canOpenRowDetail", () => {
  it("keeps a merged row's detail panel shut: its type and parent follow its top row", () => {
    expect(canOpenRowDetail({ merged_into_row: 9 })).toBe(false);
  });

  it("opens every other row's detail panel", () => {
    expect(canOpenRowDetail({ merged_into_row: 0 })).toBe(true);
    expect(canOpenRowDetail({})).toBe(true);
  });
});

describe("placeableChildren", () => {
  const rows = [
    { row_index: 3, effective_parent_index: -1, merged_into_row: 0 },
    { row_index: 4, effective_parent_index: 3, merged_into_row: 9 },
    { row_index: 5, effective_parent_index: 3, merged_into_row: 0 },
    { row_index: 6, effective_parent_index: 5, merged_into_row: 0 },
  ];

  it("lists a row's children that a restructure may move, leaving its merged rows under it", () => {
    expect(placeableChildren(rows, 3).map((r) => r.row_index)).toEqual([5]);
  });

  it("lists nothing when every child is a merged row", () => {
    expect(placeableChildren(rows.slice(0, 2), 3)).toEqual([]);
  });
});

describe("mergedChildrenStayLine (the Change row type confirm)", () => {
  const rows = [
    { row_index: 0, source_row_number: 9, effective_parent_index: null, merged_into_row: 0 },
    { row_index: 1, source_row_number: 10, effective_parent_index: 0, merged_into_row: 9 },
    { row_index: 2, source_row_number: 11, effective_parent_index: 0, merged_into_row: 9 },
    { row_index: 3, source_row_number: 12, effective_parent_index: 0, merged_into_row: 0 },
    { row_index: 4, source_row_number: 13, effective_parent_index: 3, merged_into_row: 12 },
  ];

  it("names every merged row that stays under the reclassified row", () => {
    expect(mergedChildrenStayLine(rows, rows[0])).toBe("Rows 10 and 11 are merged into this row and stay under it.");
  });

  it("names one merged row in the singular", () => {
    expect(mergedChildrenStayLine(rows, rows[3])).toBe("Row 13 is merged into this row and stays under it.");
  });

  it("lists three or more merged rows with commas", () => {
    const three = [...rows, { row_index: 5, source_row_number: 14, effective_parent_index: 0, merged_into_row: 9 }];
    expect(mergedChildrenStayLine(three, three[0])).toBe("Rows 10, 11 and 14 are merged into this row and stay under it.");
  });

  it("leaves out a merged row that hangs under this row but is merged into another (its top row a Spacer)", () => {
    const fallback = [
      ...rows,
      { row_index: 5, source_row_number: 21, effective_parent_index: 3, merged_into_row: 20 },
    ];
    expect(mergedChildrenStayLine(fallback, fallback[3])).toBe("Row 13 is merged into this row and stays under it.");
  });

  it("says nothing for a row with no merged children", () => {
    expect(mergedChildrenStayLine(rows, rows[1])).toBeNull();
    expect(mergedChildrenStayLine(rows, rows[4])).toBeNull();
  });
});

describe("mergedRowLeftOutLines (#1773 review)", () => {
  it("says per sheet how many values on merged rows a download left out", () => {
    expect(mergedRowLeftOutLines({ "HVAC BOQ": 3, Electrical: 1 })).toEqual([
      "HVAC BOQ: 3 values on merged rows were left out.",
      "Electrical: 1 value on merged rows was left out.",
    ]);
  });

  it("adds the internal download's BCS costs to the same sheet's line", () => {
    expect(mergedRowLeftOutLines({ "HVAC BOQ": 2 }, { "HVAC BOQ": 1, Plumbing: 4 })).toEqual([
      "HVAC BOQ: 2 values and 1 BCS cost on merged rows were left out.",
      "Plumbing: 4 BCS costs on merged rows were left out.",
    ]);
  });

  it("says nothing when nothing was left out", () => {
    expect(mergedRowLeftOutLines({}, {})).toEqual([]);
    expect(mergedRowLeftOutLines({})).toEqual([]);
  });
});

describe("dormant values on a merged row (#1773 review)", () => {
  it("the pricing editor shows no remark or colour on a merged row", () => {
    const row = { merged_into_row: 7, remark: "typed before", color_by_cell: { E: "yellow" }, description: "d" };
    expect(withoutDormantValues(row)).toEqual({ merged_into_row: 7, remark: null, color_by_cell: {}, description: "d" });
  });

  it("any other row is returned as it is, the same object (the grid's row memo holds)", () => {
    const row = { merged_into_row: 0, remark: "kept", color_by_cell: { E: "yellow" } };
    expect(withoutDormantValues(row)).toBe(row);
  });

  it("a merged row's BCS cost or category entry is left out; every other row's stays", () => {
    const rows = [{ source_row_number: 7 }, { source_row_number: 8, merged_into_row: 7 }];
    const byExcelRow = new Map([[7, "top"], [8, "merged"], [9, "not in the rows"]]);
    expect([...dropMergedRowEntries(byExcelRow, rows)]).toEqual([[7, "top"], [9, "not in the rows"]]);
  });
});
