// TB-1 -- boqSummaryLive.ts (pure): the BoQ summary's live sheet (the tendering page's window).
//   sheetsToRead      (+) every sheet but the live one, keyed by name + version; (+) no skip (the hub) = every sheet, the old key
//   mergeLiveFigures  (+) the live figures replace the sheet's entry; (-) null figures leave it out (blank, never half-read);
//                     (+) no live (the hub) = the read map itself, the same object
import { describe, expect, it } from "vitest";
import type { SheetFigures } from "./BoqSummaryBlock";
import { mergeLiveFigures, sheetsToRead } from "./boqSummaryLive";

const S = [{ sheet_name: "A", committed_version: 1 }, { sheet_name: "B", committed_version: 2 }, { sheet_name: "C ", committed_version: 1 }];
const F = (n: number): SheetFigures => ({ boqAmount: n, bcsSupply: null, typedInstall: null, rowsWithAmount: 1, rowsWithSupply: 0 });

describe("sheetsToRead", () => {
  it("(+) every sheet but the live one (names verbatim), keyed by name + version", () => {
    const r = sheetsToRead(S, "B");
    expect(r.toRead.map((s) => s.sheet_name)).toEqual(["A", "C "]);
    expect(r.key).toBe(JSON.stringify([["A", 1], ["C ", 1]]));
    expect(sheetsToRead(S, "C").toRead).toHaveLength(3); // "C" is not "C " (#152: verbatim)
  });
  it("(+) no skip (the hub): every sheet, keyed exactly as before TB-1", () => {
    const r = sheetsToRead(S, undefined);
    expect(r.toRead).toBe(S);
    expect(r.key).toBe(JSON.stringify(S.map((s) => [s.sheet_name, s.committed_version])));
  });
});

describe("mergeLiveFigures", () => {
  const read = new Map([["A", F(1)], ["C ", F(3)]]);
  it("(+) the live figures stand for the live sheet", () => {
    const m = mergeLiveFigures(read, { sheet: "B", figures: F(2) });
    expect([...m.keys()]).toEqual(["A", "C ", "B"]);
    expect(m.get("B")?.boqAmount).toBe(2);
    expect(read.has("B")).toBe(false); // the read map is not changed
  });
  it("(-) null figures (reads landing): the live sheet is left out - a blank line, never a half-read figure", () => {
    expect(mergeLiveFigures(read, { sheet: "B", figures: null }).has("B")).toBe(false);
  });
  it("(+) no live (the hub): the read map itself", () => {
    expect(mergeLiveFigures(read, undefined)).toBe(read);
  });
});
