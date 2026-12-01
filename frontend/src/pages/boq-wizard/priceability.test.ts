// Unit tests for priceability (BoQ Phase 5 Slice 4b-A -- the shared qty-bearing-priceable
// definition + the computed review-flag derivation). The spine is tested directly: the
// locked owner rule (node_type gate AND qty-bearing in >=1 area; option-(i) fully-priced),
// the three flags (needs-rate / won't-compute / qty-anomaly), F4 not_yet/broken surfacing,
// the priced N/M count, and the incomplete-row predicate.
import { describe, it, expect } from "vitest";
import {
  areFormulasComplete,
  buildDismissedKeySet,
  buildDivergenceEntries,
  buildFlagEntries,
  computePricedCount,
  computeRowFlags,
  dismissalKey,
  filterActiveReviewEntries,
  hasAnyFlag,
  isAmountColumnCovered,
  isEntryDismissed,
  isFullyPriced,
  isPriceableLine,
  isRateFilled,
  isRowIncomplete,
  qtyBearingAreas,
  reviewEntryKey,
} from "./priceability";
import type {
  ColumnDescriptor,
  ColumnFormula,
  DismissalRef,
  PricedRow,
  ReviewEntry,
} from "./boqTypes";

function desc(
  col: string,
  role: string,
  value_field: string,
  value_key: string | null = null,
  rate_subkey: string | null = null,
): ColumnDescriptor {
  return { col, role, area: value_key, value_field, value_key, rate_subkey };
}

// Narrow row factory -- priceability reads only these fields; cast the rest.
function prow(p: Partial<PricedRow>): PricedRow {
  return p as unknown as PricedRow;
}

// ── Per-area, two-area combined sheet (the common multi-area shape). ──────────────
const PER_AREA_CDS: ColumnDescriptor[] = [
  desc("A", "sl_no", "sl_no_value"),
  desc("B", "description", "description"),
  desc("D", "qty", "qty_by_area", "A1"),
  desc("E", "rate_combined_by_area", "rate_by_area", "A1", "combined_rate"),
  desc("F", "amount_total_by_area", "amount_by_area", "A1", "total"),
  desc("G", "qty", "qty_by_area", "A2"),
  desc("H", "rate_combined_by_area", "rate_by_area", "A2", "combined_rate"),
  desc("I", "amount_total_by_area", "amount_by_area", "A2", "total"),
];

// ── Scalar single-total sheet (single "area" = the scalar sentinel). ──────────────
const SCALAR_CDS: ColumnDescriptor[] = [
  desc("B", "description", "description"),
  desc("C", "qty_total", "qty_total"),
  desc("E", "rate_combined", "rate_combined"),
  desc("F", "amount_total", "amount_total"),
];

describe("priceability -- the shared spine", () => {
  it("zero-qty-EVERYWHERE priceable row is NOT a priceable line (drops out)", () => {
    const row = prow({
      row_index: 1, source_row_number: 11, node_type: "Line Item",
      qty_by_area: { A1: 0, A2: 0 },
    });
    expect(qtyBearingAreas(row, PER_AREA_CDS)).toEqual([]);
    expect(isPriceableLine(row, PER_AREA_CDS)).toBe(false);
    expect(isFullyPriced(row, PER_AREA_CDS)).toBe(false);
  });

  it("single-area (scalar) qty-bearing priceable row is a priceable line", () => {
    const row = prow({
      row_index: 1, source_row_number: 11, node_type: "Preamble", qty_total: 10,
    });
    expect(qtyBearingAreas(row, SCALAR_CDS)).toEqual([null]); // the scalar sentinel
    expect(isPriceableLine(row, SCALAR_CDS)).toBe(true);
  });

  it("a MERGED row (spec #1773) is not a priceable line: no count, no flag, never incomplete", () => {
    // A Line Item with qty and no rate would need a rate -- unless it is a merged row, whose
    // rate belongs to its merge's top row.
    const top = prow({ row_index: 1, source_row_number: 7, node_type: "Line Item", qty_total: 2 });
    const merged = prow({
      row_index: 2, source_row_number: 8, node_type: "Line Item", qty_total: 2, merged_into_row: 7,
    });
    expect(isPriceableLine(merged, SCALAR_CDS)).toBe(false);
    expect(computePricedCount([top, merged], SCALAR_CDS)).toEqual({ priced: 0, total: 1 });
    expect(computeRowFlags(merged, SCALAR_CDS, []).needsRate).toBe(false);
    expect(isRowIncomplete(merged, SCALAR_CDS, [])).toBe(false);
    expect(buildFlagEntries([merged], SCALAR_CDS, []).map((e) => e.kind)).toEqual([]);
  });

  it("a MERGED row that kept its own Qty gets no flag, not even qty on a non-priceable type (#1773 review)", () => {
    // Nobody can clear a flag on a merged row: it takes no rate, Looks OK or choice.
    const merged = prow({
      row_index: 2, source_row_number: 8, node_type: "Other", qty_total: 2, merged_into_row: 7,
    });
    const flags = computeRowFlags(merged, SCALAR_CDS, []);
    expect(flags.qtyAnomaly).toBe(false);
    expect(hasAnyFlag(flags)).toBe(false);
    expect(buildFlagEntries([merged], SCALAR_CDS, []).map((e) => e.kind)).toEqual([]);
  });

  it("a non-priceable node_type is never a priceable line, even with qty", () => {
    const row = prow({
      row_index: 1, source_row_number: 11, node_type: "Other", qty_total: 10,
    });
    expect(isPriceableLine(row, SCALAR_CDS)).toBe(false);
  });

  it("multi-area PARTIAL-qty: fully-priced IGNORES the no-qty area", () => {
    // qty only in A1; A1 rate filled (committed non-zero). A2 has no qty -> ignored.
    const row = prow({
      row_index: 1, source_row_number: 11, node_type: "Line Item",
      qty_by_area: { A1: 10, A2: 0 },
      rate_by_area: { A1: { combined_rate: 5 } } as never, // committed non-zero in A1
    });
    expect(qtyBearingAreas(row, PER_AREA_CDS)).toEqual(["A1"]); // A2 excluded (no qty)
    expect(isPriceableLine(row, PER_AREA_CDS)).toBe(true);
    expect(isFullyPriced(row, PER_AREA_CDS)).toBe(true); // A1 filled; A2 ignored
  });

  it("fully-priced MULTI-area row (both qty-bearing areas filled)", () => {
    const row = prow({
      row_index: 1, source_row_number: 11, node_type: "Line Item",
      qty_by_area: { A1: 10, A2: 4 },
      rate_by_area: { A1: { combined_rate: 5 }, A2: { combined_rate: 7 } } as never,
    });
    expect(qtyBearingAreas(row, PER_AREA_CDS).sort()).toEqual(["A1", "A2"]);
    expect(isFullyPriced(row, PER_AREA_CDS)).toBe(true);
  });

  it("half-priced MULTI-area row (one qty-bearing area unpriced) is NOT fully priced", () => {
    const row = prow({
      row_index: 1, source_row_number: 11, node_type: "Line Item",
      qty_by_area: { A1: 10, A2: 4 },
      rate_by_area: { A1: { combined_rate: 5 }, A2: { combined_rate: 0 } } as never, // A2 zero/unfilled
    });
    expect(isFullyPriced(row, PER_AREA_CDS)).toBe(false);
  });

  it("FILLED is never a bare zero-check: an editor-priced deliberate 0 counts as filled", () => {
    const rd = PER_AREA_CDS.find((d) => d.col === "E")!; // A1 combined rate
    const row = prow({
      row_index: 1, source_row_number: 11, node_type: "Line Item",
      qty_by_area: { A1: 10 },
      rate_by_area: { A1: { combined_rate: 0 } } as never, // value 0 ...
      priced_by_area: { A1: { combined_rate: true } }, // ... but editor-priced (marker)
    });
    expect(isRateFilled(row, rd, PER_AREA_CDS)).toBe(true); // a deliberate 0 IS filled
    expect(isFullyPriced(row, PER_AREA_CDS)).toBe(true);
  });

  it("an UNFILLED committed 0 is NOT filled (no marker, value 0)", () => {
    const rd = PER_AREA_CDS.find((d) => d.col === "E")!;
    const row = prow({
      row_index: 1, source_row_number: 11, node_type: "Line Item",
      qty_by_area: { A1: 10 },
      rate_by_area: { A1: { combined_rate: 0 } } as never, // 0, no marker
    });
    expect(isRateFilled(row, rd, PER_AREA_CDS)).toBe(false);
    expect(isFullyPriced(row, PER_AREA_CDS)).toBe(false);
  });

  it("a prepopulated committed NON-ZERO rate counts as filled (no marker)", () => {
    const rd = PER_AREA_CDS.find((d) => d.col === "E")!;
    const row = prow({
      row_index: 1, source_row_number: 11, node_type: "Line Item",
      qty_by_area: { A1: 10 },
      rate_by_area: { A1: { combined_rate: 1120 } } as never, // a real tender rate, no marker
    });
    expect(isRateFilled(row, rd, PER_AREA_CDS)).toBe(true);
  });
});

describe("priceability -- the three flags", () => {
  it("needs_rate fires per-area (priced in A1, qty-bearing A2 unpriced -> fires for A2)", () => {
    const row = prow({
      row_index: 1, source_row_number: 11, node_type: "Line Item",
      qty_by_area: { A1: 10, A2: 4 },
      rate_by_area: { A1: { combined_rate: 5 }, A2: { combined_rate: 0 } } as never,
    });
    const f = computeRowFlags(row, PER_AREA_CDS, []);
    expect(f.needsRate).toBe(true);
    expect(f.needsRateAreas).toEqual(["A2"]);
  });

  it("needs_rate does NOT fire on a fully-priced row", () => {
    const row = prow({
      row_index: 1, source_row_number: 11, node_type: "Line Item",
      qty_by_area: { A1: 10 },
      rate_by_area: { A1: { combined_rate: 5 } } as never,
    });
    expect(computeRowFlags(row, PER_AREA_CDS, []).needsRate).toBe(false);
  });

  it("qty_anomaly fires on a NON-priceable row type carrying qty (and nowhere else)", () => {
    const anomaly = prow({
      row_index: 1, source_row_number: 11, node_type: "Other", qty_total: 5,
    });
    const clean = prow({
      row_index: 2, source_row_number: 12, node_type: "Line Item", qty_total: 5,
    });
    expect(computeRowFlags(anomaly, SCALAR_CDS, []).qtyAnomaly).toBe(true);
    expect(computeRowFlags(clean, SCALAR_CDS, []).qtyAnomaly).toBe(false);
  });

  // De-dupe (cert fix): a missing-rate gap reports needs_rate ONLY, not ALSO not_yet -- the
  // amount couldn't compute BECAUSE that same rate is missing, so not_yet there is the rate gap
  // restated. (UPDATED from "not_yet fires when a formula needs a not-yet-entered rate", which
  // asserted not_yet on a needs_rate row -- exactly the duplication this fix removes.)
  it("de-dupe: a missing-rate gap reports needs_rate ONLY, not also not_yet (single area)", () => {
    const formula: ColumnFormula = {
      target_value_field: "amount_total", target_value_key: null, target_rate_subkey: null,
      target_col: "F",
      formula: { ref: { value_field: "rate_combined", value_key: null, rate_subkey: null } },
    };
    const row = prow({
      row_index: 1, source_row_number: 11, node_type: "Line Item",
      qty_total: 10, // unfilled rate (no rate_combined / no marker) -> needs_rate
    });
    const f = computeRowFlags(row, SCALAR_CDS, [formula]);
    expect(f.needsRate).toBe(true);
    expect(f.notYet).toBe(false); // SUPPRESSED (was asserted true before the de-dupe)
    expect(f.broken).toBe(false);
  });

  it("broken fires when a formula references a column that doesn't exist (dangling)", () => {
    const formula: ColumnFormula = {
      target_value_field: "amount_total", target_value_key: null, target_rate_subkey: null,
      target_col: "F",
      formula: { ref: { value_field: "rate_supply", value_key: null, rate_subkey: null } }, // no such col
    };
    const row = prow({
      row_index: 1, source_row_number: 11, node_type: "Line Item",
      qty_total: 10, rate_combined: 5,
    });
    const f = computeRowFlags(row, SCALAR_CDS, [formula]);
    expect(f.broken).toBe(true);
    expect(f.brokenCols).toContain("F");
  });
});

// FIX (cert): not_yet / broken are GATED behind the priceability spine (isPriceableLine +
// per-area qty-bearing, option-(i)), symmetric with needs_rate -- so a notes/header/non-
// priceable row never flags, and a no-qty area's amount cell is ignored on a priceable row.
describe("priceability -- not_yet/broken priceability gate (FIX)", () => {
  // The scalar amount = rate_combined formula (would evaluate not_yet when the rate is absent).
  const notYetFormula: ColumnFormula = {
    target_value_field: "amount_total", target_value_key: null, target_rate_subkey: null,
    target_col: "F",
    formula: { ref: { value_field: "rate_combined", value_key: null, rate_subkey: null } },
  };
  // A dangling-ref formula (would evaluate broken).
  const danglingFormula: ColumnFormula = {
    target_value_field: "amount_total", target_value_key: null, target_rate_subkey: null,
    target_col: "F",
    formula: { ref: { value_field: "rate_supply", value_key: null, rate_subkey: null } }, // no such col
  };

  it("the BUG REPRO: a NON-priceable row whose amount cell would evaluate blank does NOT flag", () => {
    // "Other" (non-priceable) with qty + a not-yet formula -> would-be not_yet, but the whole
    // loop is skipped (not a priceable line) -> notYet AND broken BOTH false.
    const note = prow({
      row_index: 1, source_row_number: 11, node_type: "Other", qty_total: 10,
    });
    const f = computeRowFlags(note, SCALAR_CDS, [notYetFormula]);
    expect(f.notYet).toBe(false);
    expect(f.broken).toBe(false);
  });

  it("broken does NOT fire on a NON-priceable row (gated out), but DOES on a priceable one", () => {
    const note = prow({
      row_index: 1, source_row_number: 11, node_type: "Other", qty_total: 10, rate_combined: 5,
    });
    const line = prow({
      row_index: 2, source_row_number: 12, node_type: "Line Item", qty_total: 10, rate_combined: 5,
    });
    expect(computeRowFlags(note, SCALAR_CDS, [danglingFormula]).broken).toBe(false); // gated out
    expect(computeRowFlags(line, SCALAR_CDS, [danglingFormula]).broken).toBe(true); // fires
  });

  it("option-(i) + de-dupe: A1's not_yet de-duped by needs_rate; no-qty A2 ignored", () => {
    // Area-wildcard default amount = qty x combined_rate. A1 is qty-bearing but unpriced ->
    // needs_rate(A1), so A1's amount not_yet is DE-DUPED (the gap rides needs_rate, not also
    // not_yet). A2 has NO qty -> skipped by the option-(i) gate. So notYetCols is empty.
    // (UPDATED: the A1 positive was `notYetCols.toContain("F")`; A1 is now a needs_rate area.)
    const perAreaFormula: ColumnFormula = {
      target_value_field: "amount_by_area", target_value_key: null, target_rate_subkey: "total",
      target_col: "F",
      formula: {
        op: "*",
        operands: [
          { ref: { value_field: "qty_by_area", value_key: null, rate_subkey: null } },
          { ref: { value_field: "rate_by_area", value_key: null, rate_subkey: "combined_rate" } },
        ],
      },
    };
    const row = prow({
      row_index: 1, source_row_number: 11, node_type: "Line Item",
      qty_by_area: { A1: 10 }, // A2 absent -> not qty-bearing
    });
    const f = computeRowFlags(row, PER_AREA_CDS, [perAreaFormula]);
    expect(f.needsRateAreas).toContain("A1"); // the A1 rate gap is reported -- via needs_rate
    expect(f.notYetCols).not.toContain("F"); // A1's not_yet de-duped (needs_rate covers it)
    expect(f.notYetCols).not.toContain("I"); // A2 (no qty) ignored -- option-(i) gate
  });
});

// De-dupe (cert fix): an amount cell's not_yet is SUPPRESSED when its AREA is already a
// needs_rate area (the amount-not-computed there is the SAME rate gap needs_rate reports).
// PER-AREA. broken is NEVER suppressed. not_yet STILL fires for a NON-rate cause.
describe("priceability -- not_yet de-dupe vs needs_rate (FIX)", () => {
  it("PER-AREA: A1 (rated) computes, A2 (unrated) reports needs_rate -- neither in notYetCols", () => {
    // A1: qty + rate -> amount computes (never flagged). A2: qty, NO rate -> needs_rate(A2);
    // A2's amount not_yet is DE-DUPED. So notYetCols is empty; A2 is judged independently of A1.
    const perAreaFormula: ColumnFormula = {
      target_value_field: "amount_by_area", target_value_key: null, target_rate_subkey: "total",
      target_col: "F",
      formula: {
        op: "*",
        operands: [
          { ref: { value_field: "qty_by_area", value_key: null, rate_subkey: null } },
          { ref: { value_field: "rate_by_area", value_key: null, rate_subkey: "combined_rate" } },
        ],
      },
    };
    const row = prow({
      row_index: 1, source_row_number: 11, node_type: "Line Item",
      qty_by_area: { A1: 10, A2: 4 },
      rate_by_area: { A1: { combined_rate: 5 } } as never, // A1 filled; A2 rate absent
    });
    const f = computeRowFlags(row, PER_AREA_CDS, [perAreaFormula]);
    expect(f.needsRateAreas).toContain("A2"); // A2 rate gap (reported via needs_rate)
    expect(f.needsRateAreas).not.toContain("A1"); // A1 is filled
    expect(f.notYetCols).not.toContain("I"); // A2's amount not_yet de-duped by needs_rate
    expect(f.notYetCols).not.toContain("F"); // A1 computed -> never flagged
  });

  it("non-rate not_yet SURVIVES: rate filled, but the formula refs an uncomputed amount operand", () => {
    // amount_total (F) = amount_supply (G). The rate IS filled (so the area is NOT needs_rate),
    // but amount_supply has no stored value / no formula -> F evaluates not_yet for a NON-rate
    // cause -> NOT suppressed (the area isn't a needs_rate area). This is where not_yet earns it.
    const cds = [
      desc("B", "description", "description"),
      desc("C", "qty_total", "qty_total"),
      desc("E", "rate_combined", "rate_combined"),
      desc("F", "amount_total", "amount_total"),
      desc("G", "amount_supply", "amount_supply"), // the (uncomputed) operand F references
    ];
    const formula: ColumnFormula = {
      target_value_field: "amount_total", target_value_key: null, target_rate_subkey: null,
      target_col: "F",
      formula: { ref: { value_field: "amount_supply", value_key: null, rate_subkey: null } },
    };
    const row = prow({
      row_index: 1, source_row_number: 11, node_type: "Line Item",
      qty_total: 10, rate_combined: 5, // rate FILLED -> scalar area is NOT needs_rate
      // amount_supply absent -> the referenced operand is uncomputed
    });
    const f = computeRowFlags(row, cds, [formula]);
    expect(f.needsRate).toBe(false); // rate filled -> no needs_rate, so no de-dupe applies
    expect(f.notYet).toBe(true); // survives -- a non-rate cause
    expect(f.notYetCols).toContain("F");
  });

  it("broken is NOT suppressed even on a needs_rate row", () => {
    // The row has a missing rate (needs_rate) AND a dangling amount formula -> broken still
    // fires (broken is a different, real problem -- never de-duped, unlike not_yet).
    const dangling: ColumnFormula = {
      target_value_field: "amount_total", target_value_key: null, target_rate_subkey: null,
      target_col: "F",
      formula: { ref: { value_field: "rate_supply", value_key: null, rate_subkey: null } }, // no such col
    };
    const row = prow({
      row_index: 1, source_row_number: 11, node_type: "Line Item", qty_total: 10, // no rate -> needs_rate
    });
    const f = computeRowFlags(row, SCALAR_CDS, [dangling]);
    expect(f.needsRate).toBe(true);
    expect(f.broken).toBe(true); // NOT suppressed
    expect(f.brokenCols).toContain("F");
  });

  it("isRowIncomplete stays TRUE for a needs_rate row (summary unaffected by the suppression)", () => {
    // A needs_rate row is not fully priced -> isRowIncomplete returns true via !isFullyPriced,
    // BEFORE its amount loop -- so suppressing not_yet never flips a rate-gap row to "complete".
    const row = prow({
      row_index: 1, source_row_number: 11, node_type: "Line Item",
      qty_by_area: { A1: 10 }, // A1 rate missing -> needs_rate
    });
    expect(computeRowFlags(row, PER_AREA_CDS, []).needsRate).toBe(true);
    expect(isRowIncomplete(row, PER_AREA_CDS, [])).toBe(true);
  });
});

describe("priceability -- the priced N/M count", () => {
  it("M = priceable lines, N = fully priced (per-row, strict done-test)", () => {
    const rows = [
      // priceable + fully priced (N + M)
      prow({ row_index: 1, source_row_number: 11, node_type: "Line Item",
        qty_by_area: { A1: 10 }, rate_by_area: { A1: { combined_rate: 5 } } as never }),
      // priceable + half priced (M only)
      prow({ row_index: 2, source_row_number: 12, node_type: "Line Item",
        qty_by_area: { A1: 10, A2: 4 },
        rate_by_area: { A1: { combined_rate: 5 }, A2: { combined_rate: 0 } } as never }),
      // priceable type but zero-qty everywhere -> NOT in M
      prow({ row_index: 3, source_row_number: 13, node_type: "Preamble",
        qty_by_area: { A1: 0, A2: 0 } }),
      // non-priceable type -> NOT in M
      prow({ row_index: 4, source_row_number: 14, node_type: "Other", qty_by_area: { A1: 9 } }),
    ];
    expect(computePricedCount(rows, PER_AREA_CDS)).toEqual({ priced: 1, total: 2 });
  });

  it("empty / no-priceable sheet -> 0 of 0", () => {
    expect(computePricedCount([], PER_AREA_CDS)).toEqual({ priced: 0, total: 0 });
  });
});

describe("priceability -- isRowIncomplete (the incomplete-subtotal atom)", () => {
  it("a half-priced priceable row is incomplete", () => {
    const row = prow({
      row_index: 1, source_row_number: 11, node_type: "Line Item",
      qty_by_area: { A1: 10, A2: 4 },
      rate_by_area: { A1: { combined_rate: 5 }, A2: { combined_rate: 0 } } as never,
    });
    expect(isRowIncomplete(row, PER_AREA_CDS, [])).toBe(true);
  });

  it("a fully-priced clean row is NOT incomplete", () => {
    const row = prow({
      row_index: 1, source_row_number: 11, node_type: "Line Item",
      qty_by_area: { A1: 10 }, rate_by_area: { A1: { combined_rate: 5 } } as never,
    });
    expect(isRowIncomplete(row, PER_AREA_CDS, [])).toBe(false);
  });

  it("a zero-qty / non-priceable row is NEVER incomplete (the don't-flag case)", () => {
    const zeroQty = prow({ row_index: 1, source_row_number: 11, node_type: "Line Item",
      qty_by_area: { A1: 0, A2: 0 } });
    const note = prow({ row_index: 2, source_row_number: 12, node_type: "Other", qty_total: 0 });
    expect(isRowIncomplete(zeroQty, PER_AREA_CDS, [])).toBe(false);
    expect(isRowIncomplete(note, PER_AREA_CDS, [])).toBe(false);
  });
});

describe("priceability -- buildFlagEntries (the strip feed)", () => {
  it("emits one entry per row per active flag kind, carrying the Excel row + description", () => {
    const rows = [
      prow({ row_index: 1, source_row_number: 11, node_type: "Line Item", description: "needs",
        qty_by_area: { A1: 10, A2: 4 },
        rate_by_area: { A1: { combined_rate: 5 }, A2: { combined_rate: 0 } } as never }),
      prow({ row_index: 2, source_row_number: 12, node_type: "Other", description: "anomaly",
        qty_total: 9 }),
    ];
    const entries = buildFlagEntries(rows, PER_AREA_CDS, []);
    const kinds = entries.map((e) => e.kind);
    expect(kinds).toContain("needs_rate"); // row 11 (A2 unpriced)
    expect(kinds).toContain("qty_anomaly"); // row 12 (Other + qty)
    expect(entries.find((e) => e.kind === "qty_anomaly")!.excelRow).toBe(12);
    expect(entries.find((e) => e.kind === "needs_rate")!.description).toBe("needs");
  });
});

// ── Slice 4b-ACKNOWLEDGE: the dismiss filter (active vs show-all) ──────────────────
describe("priceability -- acknowledge dismiss filter", () => {
  const entry = (excelRow: number, kind: ReviewEntry["kind"]): ReviewEntry => ({
    kind,
    excelRow,
    description: `row ${excelRow}`,
    text: "x",
  });

  // T11: the filter excludes dismissed (excelRow, kind) entries from the active view; the
  // full (show-all) list still includes them.
  it("excludes dismissed entries from active; show-all keeps them", () => {
    const entries: ReviewEntry[] = [
      entry(11, "needs_rate"),
      entry(11, "qty_anomaly"),
      entry(12, "remark"),
    ];
    const dismissals: DismissalRef[] = [{ excel_row: 11, flag_kind: "needs_rate" }];
    const dismissed = buildDismissedKeySet(dismissals);

    const active = filterActiveReviewEntries(entries, dismissed);
    // active drops ONLY the dismissed (11, needs_rate); the other row-11 kind stays.
    expect(active).toHaveLength(2);
    expect(active.some((e) => e.excelRow === 11 && e.kind === "needs_rate")).toBe(false);
    expect(active.some((e) => e.excelRow === 11 && e.kind === "qty_anomaly")).toBe(true);
    expect(active.some((e) => e.excelRow === 12 && e.kind === "remark")).toBe(true);
    // the show-all list is the unfiltered input -- nothing is lost.
    expect(entries).toHaveLength(3);
  });

  it("re-arm semantics: an undismissed remark survives while its row's flag is dismissed", () => {
    // Mirrors the backend D3 exclusion at the read layer: a row can have a dismissed flag AND
    // a live remark; only the dismissed key is filtered.
    const entries: ReviewEntry[] = [entry(20, "needs_rate"), entry(20, "remark")];
    const dismissed = buildDismissedKeySet([{ excel_row: 20, flag_kind: "needs_rate" }]);
    const active = filterActiveReviewEntries(entries, dismissed);
    expect(active).toEqual([entry(20, "remark")]);
  });

  // T12: the membership composite matches the strip's `${kind}:${excelRow}` key exactly.
  it("dismissalKey matches the strip list key composite and reviewEntryKey reuses it", () => {
    expect(dismissalKey(34, "needs_rate")).toBe("needs_rate:34");
    const e = entry(34, "needs_rate");
    // the strip renders <li key={`${e.kind}:${e.excelRow}`}> -- the membership key MUST equal it.
    expect(reviewEntryKey(e)).toBe(`${e.kind}:${e.excelRow}`);
    // and a dismissal built from the backend's (excel_row, flag_kind) matches that exact entry.
    const dismissed = buildDismissedKeySet([{ excel_row: 34, flag_kind: "needs_rate" }]);
    expect(isEntryDismissed(e, dismissed)).toBe(true);
    expect(isEntryDismissed(entry(34, "qty_anomaly"), dismissed)).toBe(false);
  });
});

// ── The MANDATORY amount-formula gate (Phase 5) -- the per-COVERAGE completeness predicate ──
describe("areFormulasComplete (the mandatory amount-formula gate)", () => {
  // A minimal structurally-valid formula tree (a single leaf -- presence is what coverage needs).
  const LEAF = { ref: { value_field: "qty_by_area", value_key: null, rate_subkey: null } } as never;
  function cf(
    target_value_field: string,
    target_value_key: string | null,
    target_rate_subkey: string | null,
    formula: ColumnFormula["formula"] = LEAF,
  ): ColumnFormula {
    return { target_value_field, target_value_key, target_rate_subkey, target_col: null, formula };
  }
  // PER_AREA_CDS has TWO amount columns -- F (A1, total) and I (A2, total) -- both rate_subkey
  // "total", so ONE wildcard default covers both. A descriptor set with NO amount columns:
  const NO_AMOUNT_CDS: ColumnDescriptor[] = [
    desc("A", "sl_no", "sl_no_value"),
    desc("B", "description", "description"),
    desc("D", "qty", "qty_by_area", "A1"),
    desc("E", "rate_combined_by_area", "rate_by_area", "A1", "combined_rate"),
  ];

  it("a WILDCARD DEFAULT (null value_key) covers ALL per-area amount cols sharing its kind", () => {
    // one (amount_by_area, null, total) formula covers BOTH F (A1) and I (A2) -> complete.
    expect(areFormulasComplete(PER_AREA_CDS, [cf("amount_by_area", null, "total")])).toBe(true);
  });

  it("per-area OVERRIDES cover their own columns (both needed for completeness)", () => {
    const both = [cf("amount_by_area", "A1", "total"), cf("amount_by_area", "A2", "total")];
    expect(areFormulasComplete(PER_AREA_CDS, both)).toBe(true);
    // only A1 overridden -> I (A2) uncovered -> INCOMPLETE.
    expect(areFormulasComplete(PER_AREA_CDS, [cf("amount_by_area", "A1", "total")])).toBe(false);
  });

  it("INCOMPLETE when an amount column has no covering formula (none declared)", () => {
    expect(areFormulasComplete(PER_AREA_CDS, [])).toBe(false);
  });

  it("TRIVIALLY COMPLETE when the sheet has zero amount columns", () => {
    expect(areFormulasComplete(NO_AMOUNT_CDS, [])).toBe(true);
  });

  it("a present-but-CLEARED record (null .formula) does NOT count as covered", () => {
    expect(areFormulasComplete(PER_AREA_CDS, [cf("amount_by_area", null, "total", null)])).toBe(false);
  });

  it("a SCALAR amount column is covered by a scalar (null/null) formula", () => {
    expect(areFormulasComplete(SCALAR_CDS, [cf("amount_total", null, null)])).toBe(true);
    expect(areFormulasComplete(SCALAR_CDS, [])).toBe(false);
  });
});

describe("isAmountColumnCovered (the per-column predicate shared with the gate + badge)", () => {
  const LEAF = { ref: { value_field: "qty_by_area", value_key: null, rate_subkey: null } } as never;
  function cf(
    target_value_field: string,
    target_value_key: string | null,
    target_rate_subkey: string | null,
    formula: ColumnFormula["formula"] = LEAF,
  ): ColumnFormula {
    return { target_value_field, target_value_key, target_rate_subkey, target_col: null, formula };
  }
  const F = PER_AREA_CDS[4]; // amount_by_area · A1 · total
  const I = PER_AREA_CDS[7]; // amount_by_area · A2 · total
  const SCALAR_AMT = SCALAR_CDS[3]; // amount_total (scalar)

  it("TRUE when covered by a per-area OVERRIDE (exact value_key)", () => {
    expect(isAmountColumnCovered(F, [cf("amount_by_area", "A1", "total")])).toBe(true);
  });

  it("TRUE when covered by a WILDCARD DEFAULT (null value_key) sharing the kind -- BOTH areas", () => {
    const wildcard = [cf("amount_by_area", null, "total")];
    expect(isAmountColumnCovered(F, wildcard)).toBe(true);
    expect(isAmountColumnCovered(I, wildcard)).toBe(true);
  });

  it("FALSE when no formula resolves (none, or a different-kind wildcard)", () => {
    expect(isAmountColumnCovered(F, [])).toBe(false);
    expect(isAmountColumnCovered(F, [cf("amount_by_area", null, "supply")])).toBe(false);
  });

  it("FALSE for a present-but-CLEARED record (null .formula)", () => {
    expect(isAmountColumnCovered(F, [cf("amount_by_area", null, "total", null)])).toBe(false);
  });

  it("a SCALAR amount column is covered by a scalar (null/null) formula", () => {
    expect(isAmountColumnCovered(SCALAR_AMT, [cf("amount_total", null, null)])).toBe(true);
    expect(isAmountColumnCovered(SCALAR_AMT, [])).toBe(false);
  });

  it("areFormulasComplete == every amount column isAmountColumnCovered (one shared predicate)", () => {
    const amountCols = PER_AREA_CDS.filter((d) => d.value_field === "amount_by_area");
    // all covered via one wildcard default -> every() true <=> gate complete.
    const allCovered = [cf("amount_by_area", null, "total")];
    expect(amountCols.every((d) => isAmountColumnCovered(d, allCovered))).toBe(true);
    expect(areFormulasComplete(PER_AREA_CDS, allCovered)).toBe(true);
    // only A1 overridden -> I (A2) uncovered -> every() false <=> gate incomplete.
    const partial = [cf("amount_by_area", "A1", "total")];
    expect(amountCols.every((d) => isAmountColumnCovered(d, partial))).toBe(false);
    expect(areFormulasComplete(PER_AREA_CDS, partial)).toBe(false);
  });
});

// ── Cluster B: buildDivergenceEntries (D2b -- the review-strip divergence kind) ──
describe("buildDivergenceEntries", () => {
  // amount total = qty x rate(combined), a wildcard default covering both A1 (F) and A2 (I).
  const TOTAL_FORMULA: ColumnFormula = {
    target_value_field: "amount_by_area",
    target_value_key: null,
    target_rate_subkey: "total",
    target_col: null,
    formula: {
      op: "*",
      operands: [
        { ref: { value_field: "qty_by_area", value_key: null, rate_subkey: null } },
        { ref: { value_field: "rate_by_area", value_key: null, rate_subkey: "combined_rate" } },
      ],
    },
  };
  // A1 is PRICED (formula computes 10*5 = 50) and DIVERGES from the document 80. A2 is NOT priced
  // (formula -> not_yet -> NO computed number), so even though its document amount (999) differs
  // from nothing, it must NOT flag -- divergence fires only on kind === "value".
  const divergeRow = (): PricedRow =>
    prow({
      row_index: 1, source_row_number: 34, effective_parent_index: null,
      effective_classification: "line_item", node_type: "Line Item", description: "i1",
      qty_by_area: { A1: 10, A2: 2 },
      rate_by_area: { A1: { combined_rate: 5 } } as never,
      amount_by_area: { A1: { total: 80 }, A2: { total: 999 } } as never,
      priced_by_area: { A1: { combined_rate: true } } as never,
    });

  it("flags an UNRESOLVED divergence ONLY for the cell with a computed number (kind === value)", () => {
    const entries = buildDivergenceEntries([divergeRow()], PER_AREA_CDS, [TOTAL_FORMULA], []);
    expect(entries).toHaveLength(1);
    expect(entries[0].kind).toBe("divergence");
    expect(entries[0].excelRow).toBe(34);
    // names F (the diverging, computed cell) -- NOT I (A2 is not_yet -> no number -> no divergence).
    expect(entries[0].text).toContain("F");
    expect(entries[0].text).not.toContain("I");
  });

  it("a MERGED row whose amounts differ gets no divergence entry (#1773 review)", () => {
    const merged = { ...divergeRow(), merged_into_row: 33 };
    expect(buildDivergenceEntries([merged], PER_AREA_CDS, [TOTAL_FORMULA], [])).toEqual([]);
  });

  it("drops the entry once the cell is RESOLVED (keep_document or take_formula)", () => {
    const resolved = buildDivergenceEntries([divergeRow()], PER_AREA_CDS, [TOTAL_FORMULA], [
      { excel_row: 34, col_letter: "F", choice: "take_formula" },
    ]);
    expect(resolved).toHaveLength(0);
  });

  it("emits nothing when document and formula agree (no divergence)", () => {
    const agree = prow({
      row_index: 1, source_row_number: 34, effective_parent_index: null,
      effective_classification: "line_item", node_type: "Line Item", description: "i1",
      qty_by_area: { A1: 10 },
      rate_by_area: { A1: { combined_rate: 5 } } as never,
      amount_by_area: { A1: { total: 50 } } as never, // 10*5 == 50 -> equal
      priced_by_area: { A1: { combined_rate: true } } as never,
    });
    expect(buildDivergenceEntries([agree], PER_AREA_CDS, [TOTAL_FORMULA], [])).toHaveLength(0);
  });
});
