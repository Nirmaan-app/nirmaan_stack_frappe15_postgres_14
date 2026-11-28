// Unit tests for rollupByParent (BoQ Phase 5 -- Summary panel parent-tree amount rollups).
//
// Anti-anchoring coverage: the FIVE real committed amount-column shapes seen across the
// corpus (symmetric per-area, asymmetric per-area, scalar single-total, full per-area +
// scalar split, priced-preamble) prove the column-by-column rollup mirrors ANY amount
// structure; two negatives (cycle, blank/un-priced) prove it is safe + correct on edge
// data. Totals are keyed by the amount descriptor's Excel col letter (RollupNode.totals).
import { describe, it, expect } from "vitest";
import {
  rollupByParent,
  minPreambleDepth,
  defaultCollapsedSet,
} from "./pricingRollup";
import type {
  AmountFormulaNode,
  AmountFormulaRef,
  ColumnDescriptor,
  ColumnFormula,
  PricedRow,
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

// Narrow row factory -- rollupByParent reads only these fields; cast the rest.
function prow(p: Partial<PricedRow>): PricedRow {
  return p as unknown as PricedRow;
}

// Find a root node by its row_index.
function root(result: ReturnType<typeof rollupByParent>, rowIndex: number) {
  return result.roots.find((n) => n.rowIndex === rowIndex);
}

describe("rollupByParent", () => {
  // ── T1: HVAC-like -- per-area single combined (total), SYMMETRIC across 2 areas ──
  it("T1 per-area symmetric (total both areas): each area's total rolls up independently", () => {
    const cds = [
      desc("A", "sl_no", "sl_no_value"),
      desc("B", "description", "description"),
      desc("D", "qty", "qty_by_area", "Phase 1"),
      desc("E", "rate_combined_by_area", "rate_by_area", "Phase 1", "combined_rate"),
      desc("F", "amount_total_by_area", "amount_by_area", "Phase 1", "total"),
      desc("G", "qty", "qty_by_area", "Phase 2"),
      desc("H", "rate_combined_by_area", "rate_by_area", "Phase 2", "combined_rate"),
      desc("I", "amount_total_by_area", "amount_by_area", "Phase 2", "total"),
    ];
    const rows = [
      prow({ row_index: 0, effective_parent_index: null, effective_classification: "preamble", description: "P" }),
      prow({
        row_index: 1, effective_parent_index: 0, effective_classification: "line_item", description: "i1",
        qty_by_area: { "Phase 1": 10, "Phase 2": 2 },
        rate_by_area: { "Phase 1": { combined_rate: 5 }, "Phase 2": { combined_rate: 3 } } as never,
      }),
      prow({
        row_index: 2, effective_parent_index: 0, effective_classification: "line_item", description: "i2",
        qty_by_area: { "Phase 1": 4, "Phase 2": 1 },
        rate_by_area: { "Phase 1": { combined_rate: 5 }, "Phase 2": { combined_rate: 10 } } as never,
      }),
    ];
    const result = rollupByParent(rows, cds);
    expect(result.columns.map((c) => c.col)).toEqual(["F", "I"]); // only amount cols
    const p = root(result, 0)!;
    expect(p.totals["F"]).toBe(70); // 10*5 + 4*5
    expect(p.totals["I"]).toBe(16); // 2*3 + 1*10
    // independent: the two areas do not bleed into each other
    expect(p.totals["F"]).not.toBe(p.totals["I"]);
  });

  // ── T2: Electrical-like -- ASYMMETRIC per-area (area1 total / area2 install) ──
  it("T2 asymmetric per-area (total / install): columns keep their OWN kinds, not normalized", () => {
    const cds = [
      desc("D", "qty", "qty_by_area", "Phase 1"),
      desc("E", "rate_combined_by_area", "rate_by_area", "Phase 1", "combined_rate"),
      desc("F", "amount_total_by_area", "amount_by_area", "Phase 1", "total"),
      desc("G", "qty", "qty_by_area", "Phase 2"),
      desc("H", "rate_install_by_area", "rate_by_area", "Phase 2", "install_rate"),
      desc("I", "amount_install_by_area", "amount_by_area", "Phase 2", "install"),
    ];
    const rows = [
      prow({ row_index: 0, effective_parent_index: null, effective_classification: "preamble", description: "P" }),
      prow({
        row_index: 1, effective_parent_index: 0, effective_classification: "line_item", description: "i1",
        qty_by_area: { "Phase 1": 10, "Phase 2": 4 },
        rate_by_area: { "Phase 1": { combined_rate: 5 }, "Phase 2": { install_rate: 7 } } as never,
      }),
    ];
    const result = rollupByParent(rows, cds);
    const p = root(result, 0)!;
    expect(p.totals["F"]).toBe(50); // Phase1 total = 10 * combined_rate 5
    expect(p.totals["I"]).toBe(28); // Phase2 install = 4 * install_rate 7
  });

  // ── T3: low side-like -- SCALAR single total (post-fix clean: rate_combined present) ──
  it("T3 scalar single total: one scalar amount_total column rolls up", () => {
    const cds = [
      desc("D", "qty_total", "qty_total"),
      desc("E", "rate_combined", "rate_combined"),
      desc("G", "amount_total", "amount_total"),
    ];
    const rows = [
      prow({ row_index: 0, effective_parent_index: null, effective_classification: "preamble", description: "P" }),
      prow({ row_index: 1, effective_parent_index: 0, effective_classification: "line_item", description: "i1", qty_total: 40, rate_combined: 1120 }),
      prow({ row_index: 2, effective_parent_index: 0, effective_classification: "line_item", description: "i2", qty_total: 2, rate_combined: 100 }),
    ];
    const result = rollupByParent(rows, cds);
    expect(result.columns.map((c) => c.col)).toEqual(["G"]);
    expect(root(result, 0)!.totals["G"]).toBe(45000); // 40*1120 + 2*100
  });

  it("a MERGED row (spec #1773) adds nothing to the Summary, even with a qty and a rate", () => {
    const cds = [
      desc("D", "qty_total", "qty_total"),
      desc("E", "rate_combined", "rate_combined"),
      desc("G", "amount_total", "amount_total"),
    ];
    const rows = [
      prow({ row_index: 0, effective_parent_index: null, effective_classification: "preamble", description: "P" }),
      prow({ row_index: 1, effective_parent_index: 0, effective_classification: "line_item", description: "top", qty_total: 2, rate_combined: 100 }),
      prow({ row_index: 2, effective_parent_index: 0, effective_classification: "line_item", description: "merged", qty_total: 2, rate_combined: 100, merged_into_row: 7 }),
    ];
    const result = rollupByParent(rows, cds);
    expect(root(result, 0)!.totals["G"]).toBe(200); // the top row's 2*100 only
  });

  // ── T4: VRF-like -- FULL per-area + scalar supply/install/total split (maximal) ──
  it("T4 maximal split: all 9 amount columns roll up INDEPENDENTLY, no surface-merge", () => {
    const cds = [
      desc("E", "qty", "qty_by_area", "L1"),
      desc("F", "qty", "qty_by_area", "L2"),
      desc("G", "qty_total", "qty_total"),
      desc("H", "rate_supply_by_area", "rate_by_area", "L1", "supply_rate"),
      desc("I", "rate_install_by_area", "rate_by_area", "L1", "install_rate"),
      desc("J", "rate_combined_by_area", "rate_by_area", "L1", "combined_rate"),
      desc("K", "rate_supply_by_area", "rate_by_area", "L2", "supply_rate"),
      desc("L", "rate_install_by_area", "rate_by_area", "L2", "install_rate"),
      desc("M", "rate_combined_by_area", "rate_by_area", "L2", "combined_rate"),
      desc("N", "rate_supply", "rate_supply"),
      desc("O", "rate_install", "rate_install"),
      desc("P", "rate_combined", "rate_combined"),
      desc("Q", "amount_supply_by_area", "amount_by_area", "L1", "supply"),
      desc("R", "amount_install_by_area", "amount_by_area", "L1", "install"),
      desc("S", "amount_total_by_area", "amount_by_area", "L1", "total"),
      desc("T", "amount_supply_by_area", "amount_by_area", "L2", "supply"),
      desc("U", "amount_install_by_area", "amount_by_area", "L2", "install"),
      desc("V", "amount_total_by_area", "amount_by_area", "L2", "total"),
      desc("W", "amount_supply", "amount_supply"),
      desc("X", "amount_install", "amount_install"),
      desc("Y", "amount_total", "amount_total"),
    ];
    const rows = [
      prow({ row_index: 0, effective_parent_index: null, effective_classification: "preamble", description: "P" }),
      prow({
        row_index: 1, effective_parent_index: 0, effective_classification: "line_item", description: "i1",
        qty_by_area: { L1: 2, L2: 3 }, qty_total: 5,
        rate_by_area: {
          L1: { supply_rate: 10, install_rate: 1, combined_rate: 11 },
          L2: { supply_rate: 20, install_rate: 2, combined_rate: 22 },
        } as never,
        rate_supply: 100, rate_install: 5, rate_combined: 105,
      }),
    ];
    const result = rollupByParent(rows, cds);
    expect(result.columns).toHaveLength(9); // Q R S T U V W X Y
    const p = root(result, 0)!;
    expect(p.totals["Q"]).toBe(20);  // L1 supply  = 2 * 10
    expect(p.totals["R"]).toBe(2);   // L1 install = 2 * 1
    expect(p.totals["S"]).toBe(22);  // L1 total   = 2 * 11
    expect(p.totals["T"]).toBe(60);  // L2 supply  = 3 * 20
    expect(p.totals["U"]).toBe(6);   // L2 install = 3 * 2
    expect(p.totals["V"]).toBe(66);  // L2 total   = 3 * 22
    expect(p.totals["W"]).toBe(500); // scalar supply  = 5 * 100
    expect(p.totals["X"]).toBe(25);  // scalar install = 5 * 5
    expect(p.totals["Y"]).toBe(525); // scalar total   = 5 * 105
    // independence: per-area and scalar surfaces are distinct, never merged
    expect(p.totals["Q"]).not.toBe(p.totals["W"]);
    expect(p.totals["S"]).not.toBe(p.totals["Y"]);
  });

  // ── T5: PRICED PREAMBLE -- own amount counted ONCE, not doubled with children ──
  it("T5 priced preamble: parent total = preamble's own + children's (no double-count)", () => {
    const cds = [
      desc("D", "qty_total", "qty_total"),
      desc("E", "rate_combined", "rate_combined"),
      desc("G", "amount_total", "amount_total"),
    ];
    const rows = [
      prow({ row_index: 0, effective_parent_index: null, effective_classification: "preamble", description: "priced preamble", qty_total: 2, rate_combined: 100 }),
      prow({ row_index: 1, effective_parent_index: 0, effective_classification: "line_item", description: "c1", qty_total: 5, rate_combined: 10 }),
      prow({ row_index: 2, effective_parent_index: 0, effective_classification: "line_item", description: "c2", qty_total: 3, rate_combined: 10 }),
    ];
    const result = rollupByParent(rows, cds);
    const p = root(result, 0)!;
    expect(p.ownAmounts["G"]).toBe(200);  // the preamble's OWN amount (2 * 100)
    expect(p.totals["G"]).toBe(280);      // 200 own + 50 + 30 -- own counted ONCE
    expect(p.children).toHaveLength(2);
  });

  // ── T6 (negative): cycle guard -- malformed parent cycle terminates, no hang ──
  it("T6 cycle guard: a malformed effective_parent_index cycle does not hang", () => {
    const cds = [
      desc("D", "qty_total", "qty_total"),
      desc("E", "rate_combined", "rate_combined"),
      desc("G", "amount_total", "amount_total"),
    ];
    const rows = [
      // 2-node mutual cycle (neither is a root -> excluded from the forest)
      prow({ row_index: 0, effective_parent_index: 1, effective_classification: "line_item", description: "A", qty_total: 1, rate_combined: 9 }),
      prow({ row_index: 1, effective_parent_index: 0, effective_classification: "line_item", description: "B", qty_total: 1, rate_combined: 9 }),
      // a healthy root + child
      prow({ row_index: 2, effective_parent_index: null, effective_classification: "preamble", description: "R", qty_total: 1, rate_combined: 100 }),
      prow({ row_index: 3, effective_parent_index: 2, effective_classification: "line_item", description: "rc", qty_total: 2, rate_combined: 10 }),
      // self-parent -> treated as a root leaf, no self-loop
      prow({ row_index: 4, effective_parent_index: 4, effective_classification: "line_item", description: "self", qty_total: 1, rate_combined: 5 }),
    ];
    const result = rollupByParent(rows, cds); // must RETURN (not hang)
    expect(root(result, 2)!.totals["G"]).toBe(120); // 100 own + 2*10 child -- healthy branch correct
    expect(root(result, 4)!.totals["G"]).toBe(5);   // self-parent root leaf = its own amount
    expect(root(result, 0)).toBeUndefined();        // cycle members are not roots
  });

  // ── T7 (negative): blank / un-priced rows contribute ZERO to the rollup ──
  it("T7 blank/un-priced: zero rate -> 0, no rate -> null, both contribute nothing", () => {
    const cds = [
      desc("D", "qty_total", "qty_total"),
      desc("E", "rate_combined", "rate_combined"),
      desc("G", "amount_total", "amount_total"),
    ];
    const rows = [
      prow({ row_index: 0, effective_parent_index: null, effective_classification: "preamble", description: "P" }),
      prow({ row_index: 1, effective_parent_index: 0, effective_classification: "line_item", description: "zero-rate", qty_total: 10, rate_combined: 0 }),
      prow({ row_index: 2, effective_parent_index: 0, effective_classification: "line_item", description: "no-rate", qty_total: 5 }),
      prow({ row_index: 3, effective_parent_index: 0, effective_classification: "note", description: "note row" }),
    ];
    const result = rollupByParent(rows, cds);
    const p = root(result, 0)!;
    expect(p.totals["G"]).toBe(0);                 // 0 + (null->0) + (null->0)
    expect(root(result, 1)).toBeUndefined();       // children are not roots
    // verify the per-row own values via the tree
    const zero = p.children.find((c) => c.rowIndex === 1)!;
    const norate = p.children.find((c) => c.rowIndex === 2)!;
    expect(zero.ownAmounts["G"]).toBe(0);          // computeAmount(10, 0) === 0
    expect(norate.ownAmounts["G"]).toBeNull();     // computeAmount(5, null) === null
  });
});

// ── Summary-panel default-view helpers (display support; math unchanged) ──────────
// minPreambleDepth + defaultCollapsedSet pin the "open expanded to the shallowest
// preamble tier" default across level-1, level-0, and single-tier shapes. Built via
// rollupByParent (descriptors irrelevant -> []) so depth is the real computed depth.
describe("minPreambleDepth + defaultCollapsedSet", () => {
  const node = (
    row_index: number,
    effective_parent_index: number | null,
    cls: string,
  ): PricedRow =>
    ({ row_index, effective_parent_index, effective_classification: cls } as unknown as PricedRow);

  it("D1 level-1 shallowest: preamble under a depth-0 root -> min depth 1, that tier collapsed", () => {
    const rows = [
      node(0, null, "line_item"), // depth 0 (a root parent)
      node(1, 0, "preamble"),     // depth 1 -- shallowest preamble
      node(2, 1, "line_item"),    // depth 2
    ];
    const { roots } = rollupByParent(rows, []);
    expect(minPreambleDepth(roots)).toBe(1);
    expect([...defaultCollapsedSet(roots)]).toEqual([1]); // depth-1 parent collapsed
  });

  it("D2 level-0/level-less: top preamble at depth 0 -> min depth 0, root collapsed", () => {
    const rows = [
      node(0, null, "preamble"), // depth 0 -- shallowest preamble
      node(1, 0, "line_item"),   // depth 1
    ];
    const { roots } = rollupByParent(rows, []);
    expect(minPreambleDepth(roots)).toBe(0);
    expect([...defaultCollapsedSet(roots)]).toEqual([0]);
  });

  it("D3 multiple preambles at one tier: both depth-0 preambles collapsed", () => {
    const rows = [
      node(0, null, "preamble"), node(1, 0, "line_item"),
      node(2, null, "preamble"), node(3, 2, "line_item"),
    ];
    const { roots } = rollupByParent(rows, []);
    expect(minPreambleDepth(roots)).toBe(0);
    expect([...defaultCollapsedSet(roots)].sort((a, b) => a - b)).toEqual([0, 2]);
  });

  it("D4 no preamble: min depth null -> empty collapsed (panel opens fully expanded)", () => {
    const rows = [node(0, null, "line_item"), node(1, 0, "line_item")];
    const { roots } = rollupByParent(rows, []);
    expect(minPreambleDepth(roots)).toBeNull();
    expect(defaultCollapsedSet(roots).size).toBe(0);
  });
});

// ── Summary fix: formula-aware rollup + grand total + reconciliation ──────────────
//
// The zero-fix: a formula-only amount column (no paired rate) contributes its FORMULA value
// to the rollup (previously it paired to null -> 0 while the grid cell showed the right
// number). The grand-total row (Option 1) + the Option-1-vs-Option-2 reconciliation guard.
function fref(value_field: string, value_key: string | null = null, rate_subkey: string | null = null): AmountFormulaRef {
  return { value_field, value_key, rate_subkey };
}
function fleaf(r: AmountFormulaRef): AmountFormulaNode {
  return { ref: r };
}
function fop(o: "+" | "*", ...operands: AmountFormulaNode[]): AmountFormulaNode {
  return { op: o, operands };
}
function cf(
  target_value_field: string,
  target_value_key: string | null,
  target_rate_subkey: string | null,
  formula: AmountFormulaNode | null,
): ColumnFormula {
  return { target_value_field, target_value_key, target_rate_subkey, target_col: null, formula };
}

describe("rollupByParent -- formula-aware (the zero-fix)", () => {
  // A 2-area sheet: Phase 1 has a COMBINED rate (the amount pairs, no formula needed); Phase 2
  // is SPLIT supply+install with a single total -> the OLD pairing returns null (combined rate
  // absent) -> 0. A per-area OVERRIDE formula on Phase 2's total fixes it. Phase 1 stays on the
  // unchanged pairing path.
  const cds = [
    desc("D", "qty", "qty_by_area", "Phase 1"),
    desc("E", "rate_combined_by_area", "rate_by_area", "Phase 1", "combined_rate"),
    desc("F", "amount_total_by_area", "amount_by_area", "Phase 1", "total"),
    desc("G", "qty", "qty_by_area", "Phase 2"),
    desc("H", "rate_supply_by_area", "rate_by_area", "Phase 2", "supply_rate"),
    desc("I", "rate_install_by_area", "rate_by_area", "Phase 2", "install_rate"),
    desc("J", "amount_total_by_area", "amount_by_area", "Phase 2", "total"),
  ];
  // Phase 2 total = qty x (supply + install) -- a per-area override.
  const phase2Formula = cf(
    "amount_by_area", "Phase 2", "total",
    fop("*", fleaf(fref("qty_by_area", "Phase 2")),
      fop("+", fleaf(fref("rate_by_area", "Phase 2", "supply_rate")), fleaf(fref("rate_by_area", "Phase 2", "install_rate")))),
  );
  const li = prow({
    row_index: 1,
    effective_parent_index: null,
    effective_classification: "line_item",
    qty_by_area: { "Phase 1": 10, "Phase 2": 5 } as Record<string, number>,
    rate_by_area: {
      "Phase 1": { combined_rate: 8 },
      "Phase 2": { supply_rate: 3, install_rate: 4 },
    } as unknown as PricedRow["rate_by_area"],
    priced_by_area: {
      "Phase 1": { combined_rate: true },
      "Phase 2": { supply_rate: true, install_rate: true },
    } as unknown as PricedRow["priced_by_area"],
  });

  it("WITHOUT the formula, Phase 2's split-rate total rolls up ZERO (the bug)", () => {
    const r = root(rollupByParent([li], cds, []), 1)!;
    expect(r.totals["F"]).toBe(80); // Phase 1 pairs to combined: 10 x 8
    expect(r.totals["J"]).toBe(0); // Phase 2 total has no paired combined rate -> 0
  });

  it("WITH the formula, Phase 2 contributes (10 x 8 = 80; 5 x (3+4) = 35); Phase 1 UNCHANGED", () => {
    const r = root(rollupByParent([li], cds, [phase2Formula]), 1)!;
    expect(r.totals["F"]).toBe(80); // Phase 1 unchanged (no formula -> pairing)
    expect(r.totals["J"]).toBe(35); // Phase 2 now formula-driven: 5 x (3+4)
  });

  it("REGRESSION (D-2): Phase 1's no-formula number is identical with or without columnFormulas", () => {
    const noArg = root(rollupByParent([li], cds), 1)!;
    const withFormula = root(rollupByParent([li], cds, [phase2Formula]), 1)!;
    expect(noArg.totals["F"]).toBe(80);
    expect(withFormula.totals["F"]).toBe(80); // the formula on J never touches F
  });

  it("treat-as-0: a formula whose rate operand is an UNFILLED 0.0 (no marker) folds to 0 (not_yet)", () => {
    // Prepopulated-rate fix: a NON-ZERO committed rate (no marker) is now USABLE, so the
    // genuine-unfilled case is a committed 0.0 -> not_yet -> 0 (the §0 "needs a rate" signal).
    const unfilled = prow({
      row_index: 1, effective_parent_index: null, effective_classification: "line_item",
      qty_by_area: { "Phase 2": 5 } as Record<string, number>,
      rate_by_area: { "Phase 2": { supply_rate: 0, install_rate: 0 } } as unknown as PricedRow["rate_by_area"],
      // 0.0 committed rates, NO priced markers -> the saved-only lookup returns undefined -> not_yet.
    });
    const r = root(rollupByParent([unfilled], cds, [phase2Formula]), 1)!;
    expect(r.totals["J"]).toBe(0);
  });

  it("PREPOPULATED-RATE FIX flows to the SUMMARY: non-zero committed rates (no marker) roll up", () => {
    // The same shared lookupOperandValue (drafts={}) now reads a non-zero committed rate ->
    // the summary totals it (previously it folded to 0 alongside the grid cell).
    const prepopulated = prow({
      row_index: 1, effective_parent_index: null, effective_classification: "line_item",
      qty_by_area: { "Phase 2": 5 } as Record<string, number>,
      rate_by_area: { "Phase 2": { supply_rate: 3, install_rate: 4 } } as unknown as PricedRow["rate_by_area"],
      // NON-ZERO committed rates, NO priced markers (the 150/166 case).
    });
    const r = root(rollupByParent([prepopulated], cds, [phase2Formula]), 1)!;
    expect(r.totals["J"]).toBe(35); // 5 * (3 + 4)
  });

  it("treat-as-0: a CYCLE/broken formula folds to 0", () => {
    const scalarCds = [desc("C", "qty_total", "qty_total"), desc("G", "amount_total", "amount_total")];
    const selfCycle = cf("amount_total", null, null, fleaf(fref("amount_total"))); // self-ref -> broken
    const row = prow({ row_index: 1, effective_parent_index: null, effective_classification: "line_item", qty_total: 5 });
    const r = root(rollupByParent([row], scalarCds, [selfCycle]), 1)!;
    expect(r.totals["G"]).toBe(0);
  });
});

describe("rollupByParent -- grand total (Option 1) + reconciliation", () => {
  // Scalar amount sheet: pairing path (no formulas). amount_total pairs to rate_combined.
  const cds = [
    desc("C", "qty_total", "qty_total"),
    desc("D", "rate_combined", "rate_combined"),
    desc("G", "amount_total", "amount_total"),
  ];
  const li = (idx: number, parent: number | null, qty: number, rate: number, cls = "line_item") =>
    prow({
      row_index: idx, effective_parent_index: parent, effective_classification: cls,
      qty_total: qty, rate_combined: rate,
    });

  it("grand total = sum of top-level rolled totals incl. a root orphan; each item counted once", () => {
    // root preamble (own 0) -> child line item (50); a SEPARATE root orphan line item (30).
    const rows = [
      prow({ row_index: 0, effective_parent_index: null, effective_classification: "preamble" }),
      li(1, 0, 10, 5), // child of the preamble -> 50, inside root 0's rolled total
      li(2, null, 6, 5), // root-level ORPHAN line item -> 30
    ];
    const res = rollupByParent(rows, cds);
    // Option 1: rolled(0)=0+50=50, rolled(2)=30 -> grand total 80 (each item once).
    expect(res.grandTotals["G"]).toBe(80);
    expect(res.integrityErrors).toEqual([]); // a well-formed tree reconciles
  });

  it("a well-formed tree with fractional amounts reconciles (epsilon does not false-fire)", () => {
    const rows = [li(0, null, 1, 0.1), li(1, 0, 1, 0.2), li(2, 0, 1, 0.3)];
    const res = rollupByParent(rows, cds);
    expect(res.integrityErrors).toEqual([]);
    expect(res.grandTotals["G"]).toBeCloseTo(0.6, 9);
  });

  it("a CORRUPTED tree (a 2-cycle with no root) -> the integrity check FIRES", () => {
    // A.parent=B, B.parent=A -> neither is a root -> Option 1 = 0; Option 2 = 50 + 30 = 80.
    const rows = [li(1, 2, 10, 5), li(2, 1, 6, 5)];
    const res = rollupByParent(rows, cds);
    expect(res.grandTotals["G"]).toBe(0); // no roots -> tree total 0
    expect(res.integrityErrors.length).toBe(1);
    expect(res.integrityErrors[0].col).toBe("G");
    expect(res.integrityErrors[0].option1).toBe(0);
    expect(res.integrityErrors[0].option2).toBe(80); // the flat line-item sum still finds it
  });
});

// ── Slice 4b-A: the incomplete-subtotal SIGNAL (node.incomplete) ──
//
// node.incomplete is an OR over self + descendants of priceability.isRowIncomplete (a
// qty-bearing priceable row not fully priced / not_yet / broken). The amount TOTALS are
// UNCHANGED by this signal (verified alongside). A 2-area combined sheet so a child can be
// half-priced (one area filled, the other qty-bearing area not). (The per-subtotal review-strip
// entries `incompleteSubtotalEntries` were removed -- the signal now drives one SummaryPanel
// message; only node.incomplete is tested here.)
describe("rollupByParent -- incomplete-subtotal signal (Slice 4b-A)", () => {
  const cds = [
    desc("D", "qty", "qty_by_area", "A1"),
    desc("E", "rate_combined_by_area", "rate_by_area", "A1", "combined_rate"),
    desc("F", "amount_total_by_area", "amount_by_area", "A1", "total"),
    desc("G", "qty", "qty_by_area", "A2"),
    desc("H", "rate_combined_by_area", "rate_by_area", "A2", "combined_rate"),
    desc("I", "amount_total_by_area", "amount_by_area", "A2", "total"),
  ];

  it("a parent with a HALF-priced qty-bearing child is incomplete", () => {
    const rows = [
      prow({ row_index: 0, source_row_number: 10, effective_parent_index: null,
        effective_classification: "preamble", node_type: "Preamble", description: "P" }),
      prow({ row_index: 1, source_row_number: 11, effective_parent_index: 0,
        effective_classification: "line_item", node_type: "Line Item", description: "i1",
        qty_by_area: { A1: 10, A2: 4 },
        rate_by_area: { A1: { combined_rate: 5 }, A2: { combined_rate: 0 } } as never }), // A2 unfilled
    ];
    const res = rollupByParent(rows, cds);
    expect(root(res, 0)!.incomplete).toBe(true);
  });

  it("a parent whose ONLY unpriced descendant is ZERO-QTY is COMPLETE (no flag)", () => {
    const rows = [
      prow({ row_index: 0, source_row_number: 10, effective_parent_index: null,
        effective_classification: "preamble", node_type: "Preamble", description: "P" }),
      // a fully-priced qty-bearing child
      prow({ row_index: 1, source_row_number: 11, effective_parent_index: 0,
        effective_classification: "line_item", node_type: "Line Item",
        qty_by_area: { A1: 10 }, rate_by_area: { A1: { combined_rate: 5 } } as never }),
      // a zero-qty child (a spacer-like line) -- must NOT make the parent incomplete
      prow({ row_index: 2, source_row_number: 12, effective_parent_index: 0,
        effective_classification: "line_item", node_type: "Line Item",
        qty_by_area: { A1: 0, A2: 0 } }),
    ];
    const res = rollupByParent(rows, cds);
    expect(root(res, 0)!.incomplete).toBe(false);
  });

  it("a FULLY-priced subtree is complete; the amount totals are unaffected by the signal", () => {
    const rows = [
      prow({ row_index: 0, source_row_number: 10, effective_parent_index: null,
        effective_classification: "preamble", node_type: "Preamble" }),
      prow({ row_index: 1, source_row_number: 11, effective_parent_index: 0,
        effective_classification: "line_item", node_type: "Line Item",
        qty_by_area: { A1: 10, A2: 4 },
        rate_by_area: { A1: { combined_rate: 5 }, A2: { combined_rate: 7 } } as never }),
    ];
    const res = rollupByParent(rows, cds);
    expect(root(res, 0)!.incomplete).toBe(false);
    // totals unchanged by the 4b-A signal: A1 = 10*5 = 50, A2 = 4*7 = 28.
    expect(root(res, 0)!.totals["F"]).toBe(50);
    expect(root(res, 0)!.totals["I"]).toBe(28);
  });
});

// ── Cluster B: the per-cell reconciliation choice threads into rowOwnAmount (D1/D4) ──
describe("rollupByParent reconciliation-choice resolution (Cluster B)", () => {
  // Amount col F (Phase 1 total) has a formula qty x rate(combined). The row's committed
  // (document) amount is 80 but the formula computes 10 * 5 = 50 -> a DIVERGENCE.
  const CDS: ColumnDescriptor[] = [
    desc("D", "qty", "qty_by_area", "Phase 1"),
    desc("E", "rate_combined_by_area", "rate_by_area", "Phase 1", "combined_rate"),
    desc("F", "amount_total_by_area", "amount_by_area", "Phase 1", "total"),
  ];
  const FORMULAS: ColumnFormula[] = [
    {
      target_value_field: "amount_by_area",
      target_value_key: null,
      target_rate_subkey: "total",
      target_col: "F",
      formula: {
        op: "*",
        operands: [
          { ref: { value_field: "qty_by_area", value_key: null, rate_subkey: null } },
          { ref: { value_field: "rate_by_area", value_key: null, rate_subkey: "combined_rate" } },
        ],
      } as AmountFormulaNode,
    },
  ];
  const rows = (): PricedRow[] => [
    prow({ row_index: 0, source_row_number: 6, effective_parent_index: null, effective_classification: "preamble", description: "P", node_type: "Preamble" }),
    prow({
      row_index: 1, source_row_number: 34, effective_parent_index: 0,
      effective_classification: "line_item", description: "i1", node_type: "Line Item",
      qty_by_area: { "Phase 1": 10 },
      rate_by_area: { "Phase 1": { combined_rate: 5 } } as never,
      amount_by_area: { "Phase 1": { total: 80 } } as never,
      priced_by_area: { "Phase 1": { combined_rate: true } } as never,
    }),
  ];

  it("DEFAULTS a divergent cell to the DOCUMENT value when unset (D1)", () => {
    const res = rollupByParent(rows(), CDS, FORMULAS, []); // no choices
    expect(root(res, 0)!.totals["F"]).toBe(80); // document, NOT the formula's 50
  });

  it("take_formula resolves the cell to the FORMULA value", () => {
    const res = rollupByParent(rows(), CDS, FORMULAS, [
      { excel_row: 34, col_letter: "F", choice: "take_formula" },
    ]);
    expect(root(res, 0)!.totals["F"]).toBe(50);
  });

  it("keep_document keeps the document value (same as unset)", () => {
    const res = rollupByParent(rows(), CDS, FORMULAS, [
      { excel_row: 34, col_letter: "F", choice: "keep_document" },
    ]);
    expect(root(res, 0)!.totals["F"]).toBe(80);
  });

  it("DOC-0 exception: a doc-0 cell rolls up the FORMULA value, not 0 (silent, no choice needed)", () => {
    // Same row but the committed (document) amount is 0 -> an absent/blank value. The formula
    // computes 10 * 5 = 50, so totals roll up 50 (formula wins silently), NOT the document 0.
    const docZeroRows: PricedRow[] = [
      prow({ row_index: 0, source_row_number: 6, effective_parent_index: null, effective_classification: "preamble", description: "P", node_type: "Preamble" }),
      prow({
        row_index: 1, source_row_number: 34, effective_parent_index: 0,
        effective_classification: "line_item", description: "i1", node_type: "Line Item",
        qty_by_area: { "Phase 1": 10 },
        rate_by_area: { "Phase 1": { combined_rate: 5 } } as never,
        amount_by_area: { "Phase 1": { total: 0 } } as never,
        priced_by_area: { "Phase 1": { combined_rate: true } } as never,
      }),
    ];
    const res = rollupByParent(docZeroRows, CDS, FORMULAS, []); // no choices
    expect(root(res, 0)!.totals["F"]).toBe(50); // formula, NOT the document 0
    expect(res.integrityErrors).toHaveLength(0); // Option-1 == Option-2 stays balanced
  });

  it("Option-1 == Option-2 stays balanced with a MIXED document/formula set (no integrity error)", () => {
    // Two diverging line items; one keep_document, one take_formula -> a mixed set. Because the
    // chosen value is resolved ONCE in rowOwnAmount (ownByIdx), both rollup routes agree.
    const mixed: PricedRow[] = [
      prow({ row_index: 0, source_row_number: 6, effective_parent_index: null, effective_classification: "preamble", description: "P", node_type: "Preamble" }),
      prow({
        row_index: 1, source_row_number: 34, effective_parent_index: 0,
        effective_classification: "line_item", description: "i1", node_type: "Line Item",
        qty_by_area: { "Phase 1": 10 }, rate_by_area: { "Phase 1": { combined_rate: 5 } } as never,
        amount_by_area: { "Phase 1": { total: 80 } } as never,
        priced_by_area: { "Phase 1": { combined_rate: true } } as never,
      }),
      prow({
        row_index: 2, source_row_number: 35, effective_parent_index: 0,
        effective_classification: "line_item", description: "i2", node_type: "Line Item",
        qty_by_area: { "Phase 1": 4 }, rate_by_area: { "Phase 1": { combined_rate: 7 } } as never,
        amount_by_area: { "Phase 1": { total: 99 } } as never,
        priced_by_area: { "Phase 1": { combined_rate: true } } as never,
      }),
    ];
    const res = rollupByParent(mixed, CDS, FORMULAS, [
      { excel_row: 34, col_letter: "F", choice: "keep_document" }, // -> 80
      { excel_row: 35, col_letter: "F", choice: "take_formula" }, // -> 4*7 = 28
    ]);
    expect(res.integrityErrors).toEqual([]);
    expect(res.grandTotals["F"]).toBe(108); // 80 + 28
    expect(root(res, 0)!.totals["F"]).toBe(108);
  });
});

// ── BCS-S5: the cost axis, through the REAL entry point ───────────────────────────
//
// bcsRollup.test.ts pins the section arithmetic over synthetic nodes. These pin the WIRING: that
// `rollupByParent` composes the row cost from the sheet's own quantity + stored rates, that the
// tendered denominator is the SAME number the panel's amount columns show, and that omitting the
// BCS input leaves every pre-BCS-S5 caller byte-identical.
describe("rollupByParent -- the BCS cost axis (BCS-S5)", () => {
  // qty_total (D) x rate_combined (E) -> amount_total (G). BCS reads quantity from D and the
  // tendered amount from G; the COST comes from the stored BcsRowRate, not from column E.
  const BCS_CDS = [
    desc("D", "qty_total", "qty_total"),
    desc("E", "rate_combined", "rate_combined"),
    desc("G", "amount_total", "amount_total"),
  ];
  const entry = (col: string, role: string, value_field: string) => ({
    col, role, area: null, value_field, value_key: null, rate_subkey: null,
  });
  const QTY_SOURCE = { mode: "qty_total", columns: [entry("D", "qty_total", "qty_total")] };
  const AMT_SOURCE = { mode: "amount_total", columns: [entry("G", "amount_total", "amount_total")] };

  /** A stored cost row -- only the three rate fields and the excel_row key matter here. */
  const rate = (excel_row: number, combined_rate: number) =>
    ({ excel_row, supply_rate: null, install_rate: null, combined_rate }) as never;

  const bcsInput = (rates: Array<{ excel_row: number; combined_rate: number }>) => ({
    ratesByExcelRow: new Map(rates.map((r) => [r.excel_row, rate(r.excel_row, r.combined_rate)])),
    kinds: ["combined"] as const,
    qtySource: QTY_SOURCE,
    amountSource: AMT_SOURCE,
  });

  // One tiny line at 90% margin beside one huge line at 2%.
  const skewedRows = () => [
    prow({ row_index: 0, source_row_number: 10, effective_parent_index: null, effective_classification: "preamble", description: "Section", node_type: "Preamble" }),
    prow({ row_index: 1, source_row_number: 11, effective_parent_index: 0, effective_classification: "line_item", description: "tiny", node_type: "Line Item", qty_total: 1, rate_combined: 10 }),
    prow({ row_index: 2, source_row_number: 12, effective_parent_index: 0, effective_classification: "line_item", description: "huge", node_type: "Line Item", qty_total: 1, rate_combined: 1_000_000 }),
  ];

  it("B1 no BCS input -> bcs is null and nothing else changes (pre-BCS-S5 callers unaffected)", () => {
    const res = rollupByParent(skewedRows(), BCS_CDS);
    expect(res.bcs).toBeNull();
    expect(res.grandTotals["G"]).toBe(1_000_010);
  });

  it("★ B2 the RATIO RULE end-to-end: the section reports the WEIGHTED margin, not the average", () => {
    const res = rollupByParent(
      skewedRows(), BCS_CDS, [], [],
      bcsInput([{ excel_row: 11, combined_rate: 1 }, { excel_row: 12, combined_rate: 980_000 }]),
    );
    const section = res.bcs!.byRowIndex.get(0)!;
    expect(section.cost).toBe(980_001); // 1x1 + 1x980,000
    expect(section.tendered).toBe(1_000_010); // 1x10 + 1x1,000,000
    const pct = section.margin.kind === "value" ? section.margin.value : NaN;
    expect(pct).toBeCloseTo(2.00088, 4);
    expect(pct).not.toBeCloseTo(46, 0); // the mean of the two lines' 90% and 2%
    expect(pct).not.toBeCloseTo(92, 0); // their sum
  });

  it("a MERGED row's stored cost is dormant: the Summary's cost side skips it (#1773 review)", () => {
    // Row 13 is merged into row 12 but kept a Qty of its own; its cost was stored before it was
    // known to be merged.
    const rows = [
      ...skewedRows(),
      prow({ row_index: 3, source_row_number: 13, effective_parent_index: 0, effective_classification: "note", description: "merged", node_type: "Other", qty_total: 1, merged_into_row: 12 }),
    ];
    const res = rollupByParent(
      rows, BCS_CDS, [], [],
      bcsInput([{ excel_row: 11, combined_rate: 1 }, { excel_row: 13, combined_rate: 500 }]),
    );
    expect(res.bcs!.byRowIndex.get(0)!.cost).toBe(1);
    expect(res.bcs!.grand.cost).toBe(1);
  });

  it("B3 THE CONSISTENCY RULE: tendered IS the node's own rolled amount total, to the last unit", () => {
    const rows = skewedRows();
    const res = rollupByParent(rows, BCS_CDS, [], [], bcsInput([{ excel_row: 11, combined_rate: 1 }]));
    // The number the panel's amount column shows for this section, and the margin's denominator.
    expect(res.bcs!.byRowIndex.get(0)!.tendered).toBe(root(res, 0)!.totals["G"]);
    expect(res.bcs!.grand.tendered).toBe(res.grandTotals["G"]);
  });

  it("B4 an UNCOSTED sheet reports cost null and a blank margin -- never a 0% section", () => {
    const res = rollupByParent(skewedRows(), BCS_CDS, [], [], bcsInput([]));
    const section = res.bcs!.byRowIndex.get(0)!;
    expect(section.cost).toBeNull(); // NOT 0
    expect(section.tendered).toBe(1_000_010);
    expect(section.margin).toEqual({ kind: "blank", reason: "no_cost" });
    expect(res.bcs!.grand.cost).toBeNull();
  });

  it("B5 a stored ZERO cost is costed -- 0 and 'nobody costed it' stay different facts", () => {
    const res = rollupByParent(
      skewedRows(), BCS_CDS, [], [],
      bcsInput([{ excel_row: 11, combined_rate: 0 }, { excel_row: 12, combined_rate: 0 }]),
    );
    const section = res.bcs!.byRowIndex.get(0)!;
    expect(section.cost).toBe(0); // a real claim: this section costs nothing
    expect(section.margin).toEqual({ kind: "value", value: 100 });
  });

  it("B6 a row with no QUANTITY has no cost, however its rate is stored", () => {
    const rows = [
      prow({ row_index: 0, source_row_number: 10, effective_parent_index: null, effective_classification: "preamble", description: "S", node_type: "Preamble" }),
      prow({ row_index: 1, source_row_number: 11, effective_parent_index: 0, effective_classification: "line_item", description: "no qty", node_type: "Line Item", rate_combined: 10 }),
    ];
    const res = rollupByParent(rows, BCS_CDS, [], [], bcsInput([{ excel_row: 11, combined_rate: 5 }]));
    expect(res.bcs!.byRowIndex.get(0)!.cost).toBeNull();
  });

  it("B7 every node gets an entry, and a priced PREAMBLE's own cost counts exactly once", () => {
    const rows = skewedRows();
    // Give the preamble itself a quantity, so it carries a cost of its own beside its children's.
    rows[0] = prow({ ...rows[0], qty_total: 2 });
    const res = rollupByParent(
      rows, BCS_CDS, [], [],
      bcsInput([
        { excel_row: 10, combined_rate: 3 }, // the preamble: 2 x 3 = 6
        { excel_row: 11, combined_rate: 1 }, // 1 x 1 = 1
        { excel_row: 12, combined_rate: 4 }, // 1 x 4 = 4
      ]),
    );
    expect([...res.bcs!.byRowIndex.keys()].sort((a, b) => a - b)).toEqual([0, 1, 2]);
    expect(res.bcs!.byRowIndex.get(0)!.cost).toBe(11); // 6 + 1 + 4, the preamble's own once
    expect(res.bcs!.grand.cost).toBe(11);
  });
});
