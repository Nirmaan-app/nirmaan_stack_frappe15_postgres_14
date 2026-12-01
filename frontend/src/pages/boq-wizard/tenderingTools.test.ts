// TB-1 -- the pure rules of the tendering page's floating tools (tenderingTools.ts).
//   calculatorPackages        the switch = CALCULATOR_WORKBOOKS' packages in order, once each; a new entry joins by data
//   defaultCalculatorPackage  the sheet's work package when it is a package (or starts with one + a space), else the first
//   clampResize / initialSize / initialPos   the floating window's size and opening place stay on screen, never below the minimum
import { describe, expect, it } from "vitest";
import { CALCULATOR_WORKBOOKS } from "@/pages/pricing/PricingCalculator";
import { BELOW_ROW_GAP, MIN_WINDOW, calculatorPackages, clampResize, defaultCalculatorPackage, initialPos, initialSize, placeBelowAnchor } from "./tenderingTools";

describe("calculatorPackages - the package switch is built from data (owner 19:29 '5a')", () => {
  it("(+) today's data gives Electrical then HVAC", () => {
    expect(calculatorPackages(CALCULATOR_WORKBOOKS)).toEqual(["Electrical", "HVAC"]);
  });
  it("(+) a test-only extra entry joins with no other change; a repeated package is listed once; blanks are dropped", () => {
    expect(calculatorPackages({ ...CALCULATOR_WORKBOOKS, "/elv-pricing": "ELV" })).toEqual(["Electrical", "HVAC", "ELV"]);
    expect(calculatorPackages({ "/a": "HVAC", "/b": "HVAC", "/c": " ", "/d": "Electrical" })).toEqual(["HVAC", "Electrical"]);
  });
  it("(-) no data, no package", () => {
    expect(calculatorPackages({})).toEqual([]);
  });
});

describe("defaultCalculatorPackage - the window opens on the sheet's package, else Electrical (R1)", () => {
  const P = ["Electrical", "HVAC"];
  it("(+) 'Electrical' -> Electrical; the four 'HVAC ...' work packages -> HVAC (case aside)", () => {
    expect(defaultCalculatorPackage(["Electrical"], P)).toBe("Electrical");
    for (const wp of ["HVAC Ancillary Work", "HVAC Ducting", "HVAC VRF/DX", "HVAC Chilled Water type", "hvac ducting"]) {
      expect(defaultCalculatorPackage([wp], P)).toBe("HVAC");
    }
  });
  it("(+) the FIRST work package that is a package wins", () => {
    expect(defaultCalculatorPackage(["ELV System", "HVAC Ducting", "Electrical"], P)).toBe("HVAC");
    expect(defaultCalculatorPackage(["Electrical", "HVAC Ducting"], P)).toBe("Electrical");
  });
  it("(-) a work package that is no package (ELV, Fire, BMS), none at all, or a name that only begins like one -> the first package", () => {
    expect(defaultCalculatorPackage(["ELV System"], P)).toBe("Electrical");
    expect(defaultCalculatorPackage(["Fire Sprinkler System", "BMS"], P)).toBe("Electrical");
    expect(defaultCalculatorPackage([], P)).toBe("Electrical");
    expect(defaultCalculatorPackage(["HVACX"], P)).toBe("Electrical"); // not "HVAC" + a space
    expect(defaultCalculatorPackage(["  "], P)).toBe("Electrical");
  });
  it("(+) a future package's data line catches its work packages with no window change", () => {
    expect(defaultCalculatorPackage(["ELV System"], [...P, "ELV"])).toBe("ELV");
  });
  it("(-) no package at all -> null", () => {
    expect(defaultCalculatorPackage(["Electrical"], [])).toBeNull();
  });
});

describe("the floating window's size and place (R6)", () => {
  const view = { width: 1366, height: 633 };
  it("(+) a resize inside the screen is kept as asked", () => {
    expect(clampResize({ width: 700, height: 400 }, { left: 100, top: 50 }, view)).toEqual({ width: 700, height: 400 });
  });
  it("(-) never below the minimum", () => {
    expect(clampResize({ width: 10, height: -50 }, { left: 0, top: 0 }, view)).toEqual(MIN_WINDOW);
  });
  it("(-) never past the screen's right / bottom edge from where the window stands", () => {
    expect(clampResize({ width: 5000, height: 5000 }, { left: 366, top: 133 }, view)).toEqual({ width: 1000, height: 500 });
    // a window pushed so far that less than the minimum is left keeps the minimum (the drag clamp brings it back)
    expect(clampResize({ width: 5000, height: 5000 }, { left: 1300, top: 600 }, view)).toEqual(MIN_WINDOW);
  });
  it("(+) the opening size is the wanted one cut to the screen less a margin, and the window opens centred (nudged)", () => {
    expect(initialSize({ width: 920, height: 640 }, view)).toEqual({ width: 920, height: 601 });
    expect(initialSize({ width: 920, height: 640 }, { width: 300, height: 200 })).toEqual(MIN_WINDOW);
    expect(initialPos({ width: 920, height: 601 }, view)).toEqual({ left: 223, top: 16 });
    expect(initialPos({ width: 920, height: 601 }, view, -24)).toEqual({ left: 199, top: 0 }); // never above the screen
    expect(initialPos({ width: 920, height: 601 }, view, 24)).toEqual({ left: 247, top: 40 });
  });
});

describe("placeBelowAnchor - a window never OPENS over the action row (owner 23:14)", () => {
  // the row as measured on the page: top 213, 36 px high (normal window); Full screen: top 175
  const rowNormal = { bottom: 249, left: 296 };
  const rowFull = { bottom: 211, left: 16 };
  const centredBoq = (v: { width: number; height: number }) => {
    const size = initialSize({ width: 920, height: 640 }, v);
    return { pos: initialPos(size, v, -24), size };
  };
  for (const v of [{ width: 1366, height: 633 }, { width: 1280, height: 633 }]) {
    for (const [mode, row] of [["normal", rowNormal], ["Full screen", rowFull]] as const) {
      it(`(+) ${v.width} ${mode}: the BoQ summary opens below the row, against the right edge, inside the screen`, () => {
        const p = placeBelowAnchor(centredBoq(v), v, row, "right");
        expect(p.pos.top).toBe(row.bottom + BELOW_ROW_GAP);
        expect(p.pos.left + p.size.width).toBe(v.width - 16);
        expect(p.pos.top + p.size.height).toBeLessThanOrEqual(v.height);
        expect(p.size.height).toBeGreaterThanOrEqual(MIN_WINDOW.height);
      });
    }
  }
  it("(+) the Calculator opens at the row's left edge, `drop` px lower, so its title bar clears the BoQ summary's", () => {
    const v = { width: 1280, height: 633 };
    const size = initialSize({ width: 880, height: 620 }, v);
    const p = placeBelowAnchor({ pos: initialPos(size, v, 24), size }, v, rowNormal, "left", 24);
    expect(p.pos).toEqual({ left: 296, top: 249 + BELOW_ROW_GAP + 24 });
    expect(p.pos.left + p.size.width).toBeLessThanOrEqual(v.width);
  });
  it("(-) a position OVER the row (the old centred opening) is moved down below it", () => {
    const v = { width: 1366, height: 633 };
    const over = centredBoq(v); // top 0 - right over the row
    expect(over.pos.top).toBeLessThan(rowNormal.bottom);
    expect(placeBelowAnchor(over, v, rowNormal, "keep").pos.top).toBe(rowNormal.bottom + BELOW_ROW_GAP);
  });
  it("(-) a position already below the row stays where it is", () => {
    const v = { width: 1366, height: 900 };
    const p = placeBelowAnchor({ pos: { left: 100, top: 400 }, size: { width: 500, height: 300 } }, v, rowNormal, "keep");
    expect(p.pos).toEqual({ left: 100, top: 400 });
  });
  it("(+) no row on screen (toolbars collapsed / not found): no floor; a row scrolled above the screen floors at the top", () => {
    const v = { width: 1366, height: 633 };
    expect(placeBelowAnchor({ pos: { left: 10, top: 5 }, size: { width: 500, height: 300 } }, v, null).pos.top).toBe(5);
    expect(placeBelowAnchor({ pos: { left: 10, top: 0 }, size: { width: 500, height: 300 } }, v, { bottom: -400, left: 0 }).pos.top).toBe(BELOW_ROW_GAP);
  });
  it("(-) a screen too short for the minimum below the row: the window rises only as far as it must", () => {
    const v = { width: 1366, height: 400 };
    const p = placeBelowAnchor({ pos: { left: 0, top: 0 }, size: { width: 500, height: 600 } }, v, { bottom: 300, left: 0 });
    expect(p.size.height).toBe(MIN_WINDOW.height);
    expect(p.pos.top).toBe(400 - MIN_WINDOW.height);
  });
});
