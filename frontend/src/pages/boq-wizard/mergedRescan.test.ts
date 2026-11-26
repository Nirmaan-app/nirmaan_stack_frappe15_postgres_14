import { describe, expect, it } from "vitest";
import {
  formatRescanValue,
  parseRescanPlan,
  rescanConfirmLabel,
  rescanSummary,
} from "./mergedRescan";

// A plan in the shape get_merged_rescan_plan returns (merged rows 8 and 10 of the shared fixture).
const RAW = {
  boq_name: "BOQ-1",
  sheet_name: "HVAC BOQ",
  committed_version: 1,
  row_count: 2,
  value_count: 4,
  rows: [
    {
      excel_row: 8,
      merged_into_row: 7,
      node: "N8",
      node_type: "Other",
      description: "complete with vibration isolators",
      needs_mark: true,
      values: [
        { layer: "node", record: "N8", field: "qty", label: "Qty", value: 1 },
        { layer: "rate", record: "P1", field: "E", label: "Rate, column E", value: 95000 },
        { layer: "bcs", record: "B1", field: "rates", label: "BCS cost", value: { supply_rate: 500 } },
      ],
    },
    {
      excel_row: 10,
      merged_into_row: 9,
      node: "N10",
      node_type: "Other",
      description: "with three-way valve",
      needs_mark: false,
      values: [{ layer: "color", record: "C1", field: "E", label: "Colour, column E", value: "yellow" }],
    },
  ],
};

describe("parseRescanPlan", () => {
  it("reads the plan's rows and values", () => {
    const plan = parseRescanPlan(RAW);
    expect(plan.committedVersion).toBe(1);
    expect(plan.rows.map((r) => [r.excel_row, r.merged_into_row, r.values.length])).toEqual([
      [8, 7, 3],
      [10, 9, 1],
    ]);
  });

  it("keeps the rows exactly as returned, for the write to compare", () => {
    expect(parseRescanPlan(RAW).rows).toEqual(RAW.rows);
  });

  it("refuses a payload that is not a plan", () => {
    expect(() => parseRescanPlan({ rows: "nope" })).toThrow();
  });
});

describe("formatRescanValue", () => {
  it("writes a number with Indian grouping", () => {
    expect(formatRescanValue(95000)).toBe("95,000");
  });

  it("names each BCS cost it holds", () => {
    expect(formatRescanValue({ supply_rate: 500, install_rate: 120 })).toBe("Supply 500 · Install 120");
  });

  it("shows text as it is", () => {
    expect(formatRescanValue("yellow")).toBe("yellow");
  });
});

describe("rescanSummary", () => {
  it("counts the values and the rows they sit on", () => {
    expect(rescanSummary(parseRescanPlan(RAW))).toBe(
      "2 merged rows found. 4 values on them will be cleared, and kept in their history.",
    );
  });

  it("says when there is nothing to do", () => {
    const empty = parseRescanPlan({ ...RAW, rows: [], row_count: 0, value_count: 0 });
    expect(rescanSummary(empty)).toBe("Every merged row on this sheet is already marked and holds no values.");
  });

  it("says when rows only need marking", () => {
    const markOnly = parseRescanPlan({
      ...RAW,
      value_count: 0,
      row_count: 1,
      rows: [{ ...RAW.rows[0], values: [] }],
    });
    expect(rescanSummary(markOnly)).toBe("1 merged row found. It holds no values to clear.");
  });
});

describe("rescanConfirmLabel", () => {
  it("names how many values the click clears", () => {
    expect(rescanConfirmLabel(parseRescanPlan(RAW))).toBe("Mark rows and clear 4 values");
  });

  it("says Mark rows when there is nothing to clear", () => {
    expect(rescanConfirmLabel(parseRescanPlan({ ...RAW, value_count: 0, rows: [{ ...RAW.rows[0], values: [] }] })))
      .toBe("Mark 1 row");
  });
});
