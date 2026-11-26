import { describe, expect, it } from "vitest";

import { mergedRowBadge } from "./mergedRows";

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
