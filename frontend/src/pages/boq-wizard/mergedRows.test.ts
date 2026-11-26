import { describe, expect, it } from "vitest";

import { mergedRowLabel } from "./mergedRows";

describe("mergedRowLabel", () => {
  it("names the top row a merged row sits below", () => {
    expect(mergedRowLabel({ merged_into_row: 25 })).toBe("Merged into row 25");
  });

  it("says nothing for a row that is not merged (0, null or absent)", () => {
    expect(mergedRowLabel({ merged_into_row: 0 })).toBeNull();
    expect(mergedRowLabel({ merged_into_row: null })).toBeNull();
    expect(mergedRowLabel({})).toBeNull();
  });
});
