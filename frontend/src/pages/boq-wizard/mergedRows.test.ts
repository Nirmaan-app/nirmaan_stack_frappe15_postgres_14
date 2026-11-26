import { describe, expect, it } from "vitest";

import { mergedRowBadge, mergedRowLock, shownCellValue, shownPricingValue } from "./mergedRows";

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
  });

  it("keeps the top row's and any unmerged row's quantity, 0 included", () => {
    expect(shownCellValue({ merged_into_row: 0 }, total, 1)).toBe(1);
    expect(shownCellValue({}, total, 0)).toBe(0);
  });

  it("leaves a merged row's other columns as they are", () => {
    expect(shownCellValue({ merged_into_row: 7 }, rate, 0)).toBe(0);
  });
});

describe("mergedRowLock (the pricing editor)", () => {
  it("tells the pricer where the merged row's rate goes", () => {
    expect(mergedRowLock({ merged_into_row: 9 })).toBe(
      "Merged with row 9 in the client's file. Price it on row 9.",
    );
  });

  it("says nothing for a row that is not merged", () => {
    expect(mergedRowLock({ merged_into_row: 0 })).toBeNull();
    expect(mergedRowLock({})).toBeNull();
  });
});

describe("shownPricingValue (the pricing editor)", () => {
  const cols = [
    { value_field: "qty_total" },
    { value_field: "qty_by_area" },
    { value_field: "rate_combined" },
    { value_field: "rate_by_area" },
    { value_field: "amount_total" },
    { value_field: "amount_by_area" },
  ];

  it("shows a merged row's quantity, rate and amount blank, not 0", () => {
    for (const d of cols) expect(shownPricingValue({ merged_into_row: 7 }, d, 0)).toBeUndefined();
  });

  it("keeps a merged row's description and every unmerged row's figures", () => {
    expect(shownPricingValue({ merged_into_row: 7 }, { value_field: "description" }, "text")).toBe("text");
    for (const d of cols) expect(shownPricingValue({ merged_into_row: 0 }, d, 0)).toBe(0);
  });
});
