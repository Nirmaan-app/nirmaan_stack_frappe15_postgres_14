// Unit tests for the pure priced-marker helpers in PricingGrid (BoQ Phase 5 Slice 3a).
//
// These pin the marker-derivation logic: a rate cell is "priced" SOLELY from the overlay's
// priced_* markers, NEVER from a zero-check on the value (the load-bearing correctness rule
// -- a committed 0.0 rate can be a valid priced value). The JSX grid itself is manual-cert
// (no jsdom / @testing-library added); only these pure functions are unit-tested.
import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import {
  isRateDescriptor,
  isCellPriced,
  isAmountDescriptor,
  findPairedRateDescriptor,
  findCorrespondingRateDescriptors,
  computeAmount,
  buildRateCell,
  nextCell,
  deriveSaveStatus,
  isTakeoverError,
  orderCommittedSheets,
  isGridOnlySheet,
  isPriceableType,
  classificationVisible,
  isMasterSetBlank,
  countMasterSetBlankRows,
  isCategoryPickable,
  isCategoryGateOpen,
  toggleRowSelection,
  pruneSelectionToEligible,
  passesTickedFilter,
  suggestConfirmCopy,
  buildOptimisticVerdict,
  colorClassForToken,
  swatchClassForToken,
  rowColorCells,
  remarkPreview,
  evaluateAmountCell,
  lookupOperandValue,
  validateFormulaRefs,
  groupDraftsByRow,
  pricingRowPropsAreEqual,
  isPendingRateValue,
  EMPTY_PENDING_LABEL_MAP,
  isNonZeroNum,
  isRowQtyBearing,
  isRateEditableRow,
  isBcsWritableRow,
  shouldExitFullscreenOnEsc,
  parentExcelRowOf,
  isJumpFlashRow,
  seedWidthPx,
  columnWidthKey,
  clampColumnWidth,
  clampRowHeight,
  FIXED_ANCHOR_COUNT,
  DESCRIPTOR_COL_START,
  buildAnchorWidthKeys,
  descriptionWidthSeeds,
  colIndexFromColKeyPure,
  descriptionWidthKey,
  bcsCellKey,
  bcsDraftsForRow,
  batchDraftsToDrop,
  shownAmountValue,
} from "./PricingGrid";
import { BCS_RATE_FIELDS, mergeBcsRowValues } from "./bcsColumns";
import type { DescriptionColumn } from "./reviewRender";
import type {
  AmountFormulaNode,
  AmountFormulaRef,
  ColumnDescriptor,
  ColumnFormula,
  PricedRow,
  SheetCategoryRow,
} from "./boqTypes";

function desc(
  value_field: string,
  value_key: string | null = null,
  rate_subkey: string | null = null,
  col = "X",
): ColumnDescriptor {
  return { col, role: "r", area: value_key, value_field, value_key, rate_subkey };
}

describe("isRateDescriptor", () => {
  it("is true for the per-area rate field and the three scalar rate fields", () => {
    expect(isRateDescriptor(desc("rate_by_area", "Phase 1", "combined_rate"))).toBe(true);
    expect(isRateDescriptor(desc("rate_supply"))).toBe(true);
    expect(isRateDescriptor(desc("rate_install"))).toBe(true);
    expect(isRateDescriptor(desc("rate_combined"))).toBe(true);
  });

  it("is false for qty / amount / identity descriptors", () => {
    expect(isRateDescriptor(desc("qty_by_area", "Phase 1"))).toBe(false);
    expect(isRateDescriptor(desc("amount_by_area", "Phase 1", "total"))).toBe(false);
    expect(isRateDescriptor(desc("amount_total"))).toBe(false);
    expect(isRateDescriptor(desc("sl_no_value"))).toBe(false);
  });
});

describe("isCellPriced", () => {
  it("per-area: true when the priced_by_area marker is set", () => {
    const row = {
      rate_by_area: { "Phase 1": { combined_rate: 150 } },
      priced_by_area: { "Phase 1": { combined_rate: true } },
    } as unknown as PricedRow;
    expect(isCellPriced(row, desc("rate_by_area", "Phase 1", "combined_rate"))).toBe(true);
  });

  it("per-area: false when no priced_by_area marker exists (un-priced)", () => {
    const row = { rate_by_area: { "Phase 1": { combined_rate: 150 } } } as unknown as PricedRow;
    expect(isCellPriced(row, desc("rate_by_area", "Phase 1", "combined_rate"))).toBe(false);
  });

  it("per-area: false when the area is marked but not this rate kind", () => {
    const row = {
      priced_by_area: { "Phase 1": { supply_rate: true } },
    } as unknown as PricedRow;
    expect(isCellPriced(row, desc("rate_by_area", "Phase 1", "combined_rate"))).toBe(false);
  });

  it("ZERO-RATE IS PRICED: a 0.0 rate with the marker set is priced (no zero-check)", () => {
    const row = {
      rate_by_area: { "Phase 1": { combined_rate: 0 } },
      priced_by_area: { "Phase 1": { combined_rate: true } },
    } as unknown as PricedRow;
    expect(isCellPriced(row, desc("rate_by_area", "Phase 1", "combined_rate"))).toBe(true);
  });

  it("scalar: true when priced_rate_combined is set; false when absent", () => {
    const priced = { priced_rate_combined: true } as unknown as PricedRow;
    const unpriced = {} as unknown as PricedRow;
    expect(isCellPriced(priced, desc("rate_combined"))).toBe(true);
    expect(isCellPriced(unpriced, desc("rate_combined"))).toBe(false);
  });

  it("non-rate descriptor is never priced (even if a stray marker exists)", () => {
    const row = {
      priced_by_area: { "Phase 1": { combined_rate: true } },
    } as unknown as PricedRow;
    expect(isCellPriced(row, desc("amount_by_area", "Phase 1", "total"))).toBe(false);
    expect(isCellPriced(row, desc("qty_by_area", "Phase 1"))).toBe(false);
  });
});

// ── Slice 3b helpers ──────────────────────────────────────────────────────────

describe("isAmountDescriptor", () => {
  it("is true for the per-area amount field and the scalar amount fields", () => {
    expect(isAmountDescriptor(desc("amount_by_area", "Phase 1", "total"))).toBe(true);
    expect(isAmountDescriptor(desc("amount_total"))).toBe(true);
    expect(isAmountDescriptor(desc("amount_supply"))).toBe(true);
    expect(isAmountDescriptor(desc("amount_install"))).toBe(true);
  });
  it("is false for rate / qty / identity descriptors", () => {
    expect(isAmountDescriptor(desc("rate_by_area", "Phase 1", "combined_rate"))).toBe(false);
    expect(isAmountDescriptor(desc("rate_combined"))).toBe(false);
    expect(isAmountDescriptor(desc("qty_by_area", "Phase 1"))).toBe(false);
    expect(isAmountDescriptor(desc("sl_no_value"))).toBe(false);
  });
});

describe("computeAmount", () => {
  it("returns qty x rate", () => {
    expect(computeAmount(10, 25)).toBe(250);
    expect(computeAmount(2.5, 4)).toBe(10);
  });
  it("a 0 rate yields 0 (a valid priced amount, not null)", () => {
    expect(computeAmount(220, 0)).toBe(0);
  });
  it("returns null when qty or rate is missing", () => {
    expect(computeAmount(null, 5)).toBeNull();
    expect(computeAmount(5, null)).toBeNull();
    expect(computeAmount(undefined, undefined)).toBeNull();
  });
});

describe("findPairedRateDescriptor", () => {
  it("pairs a per-area amount cell to its same-area rate cell by kind (total->combined_rate)", () => {
    const descriptors = [
      desc("rate_by_area", "Phase 1", "combined_rate", "E"),
      desc("amount_by_area", "Phase 1", "total", "F"),
      desc("rate_by_area", "Phase 2", "combined_rate", "H"),
    ];
    const amountD = descriptors[1];
    const paired = findPairedRateDescriptor(amountD, descriptors);
    expect(paired?.col).toBe("E"); // Phase 1 combined_rate -- NOT the Phase 2 rate
  });
  it("pairs a scalar amount field to its scalar rate field (amount_total->rate_combined)", () => {
    const descriptors = [desc("rate_combined", null, null, "D"), desc("amount_total", null, null, "G")];
    const paired = findPairedRateDescriptor(descriptors[1], descriptors);
    expect(paired?.col).toBe("D");
  });
  it("returns null when no matching rate column is mapped (different kind / absent)", () => {
    // amount_install Phase 2, but only a combined_rate Phase 2 rate exists -> no pairing.
    const descriptors = [
      desc("rate_by_area", "Phase 2", "combined_rate", "H"),
      desc("amount_by_area", "Phase 2", "install", "I"),
    ];
    expect(findPairedRateDescriptor(descriptors[1], descriptors)).toBeNull();
  });
});

describe("buildRateCell", () => {
  const row = {
    source_row_number: 34,
    description: "cable 1.1.2",
  } as unknown as PricedRow;

  it("per-area rate cell: area = value_key, rateKind = rate_subkey verbatim", () => {
    const cell = buildRateCell(row, desc("rate_by_area", "Phase 1", "combined_rate", "E"));
    expect(cell).toEqual({
      excelRow: 34,
      colLetter: "E",
      area: "Phase 1",
      rateKind: "combined_rate",
      description: "cable 1.1.2",
    });
  });

  it("scalar rate cell: area omitted, rateKind derived (rate_combined -> combined_rate)", () => {
    const cell = buildRateCell(row, desc("rate_combined", null, null, "D"));
    expect(cell.area).toBeUndefined();
    expect(cell.colLetter).toBe("D");
    expect(cell.rateKind).toBe("combined_rate");
    expect(cell.excelRow).toBe(34);
    expect(cell.description).toBe("cable 1.1.2");
  });
});

// ── Slice 3b.2: nextCell coordinate nav ─────────────────────────────────────────
// A 3-row x 4-col grid (rowCount=3, colCount=4); cells (0,0)..(2,3).
describe("nextCell", () => {
  const R = 3;
  const C = 4;

  it("arrows move one cell and STOP at each edge (no wrap)", () => {
    expect(nextCell({ rowIndex: 1, colIndex: 1 }, "up", R, C)).toEqual({ rowIndex: 0, colIndex: 1 });
    expect(nextCell({ rowIndex: 1, colIndex: 1 }, "down", R, C)).toEqual({ rowIndex: 2, colIndex: 1 });
    expect(nextCell({ rowIndex: 1, colIndex: 1 }, "left", R, C)).toEqual({ rowIndex: 1, colIndex: 0 });
    expect(nextCell({ rowIndex: 1, colIndex: 1 }, "right", R, C)).toEqual({ rowIndex: 1, colIndex: 2 });
    // edges -> null (no move, no wrap)
    expect(nextCell({ rowIndex: 0, colIndex: 1 }, "up", R, C)).toBeNull();
    expect(nextCell({ rowIndex: 2, colIndex: 1 }, "down", R, C)).toBeNull();
    expect(nextCell({ rowIndex: 1, colIndex: 0 }, "left", R, C)).toBeNull();
    expect(nextCell({ rowIndex: 1, colIndex: 3 }, "right", R, C)).toBeNull();
    // an arrow at the row edge does NOT wrap to the next/prev row
    expect(nextCell({ rowIndex: 0, colIndex: 3 }, "right", R, C)).toBeNull();
    expect(nextCell({ rowIndex: 1, colIndex: 0 }, "left", R, C)).toBeNull();
  });

  it("Tab moves right and WRAPS at a row's end to the next row's first cell", () => {
    expect(nextCell({ rowIndex: 0, colIndex: 1 }, "tab", R, C)).toEqual({ rowIndex: 0, colIndex: 2 });
    expect(nextCell({ rowIndex: 0, colIndex: 3 }, "tab", R, C)).toEqual({ rowIndex: 1, colIndex: 0 }); // wrap
    // Tab off the VERY LAST cell of the last row -> null (stop; contain focus)
    expect(nextCell({ rowIndex: 2, colIndex: 3 }, "tab", R, C)).toBeNull();
  });

  it("Shift-Tab moves left and WRAPS at a row's start to the previous row's last cell", () => {
    expect(nextCell({ rowIndex: 1, colIndex: 2 }, "shift-tab", R, C)).toEqual({ rowIndex: 1, colIndex: 1 });
    expect(nextCell({ rowIndex: 1, colIndex: 0 }, "shift-tab", R, C)).toEqual({ rowIndex: 0, colIndex: 3 }); // wrap
    // Shift-Tab off the VERY FIRST cell -> null (stop; contain focus)
    expect(nextCell({ rowIndex: 0, colIndex: 0 }, "shift-tab", R, C)).toBeNull();
  });

  it("Enter (mapped to 'down') moves down and stops at the bottom row", () => {
    expect(nextCell({ rowIndex: 0, colIndex: 2 }, "down", R, C)).toEqual({ rowIndex: 1, colIndex: 2 });
    expect(nextCell({ rowIndex: 2, colIndex: 2 }, "down", R, C)).toBeNull();
  });

  it("includes the trailing remarks column when colCount is +1 (Slice 4a.2)", () => {
    // 5 fixed anchors + 2 descriptors -> remarks is the LAST column at colIndex 7;
    // colCount = FIXED_ANCHOR_COUNT(5) + descriptors(2) + 1 = 8. Two rows (0,1).
    const RC = 8;
    // arrow-right from the last descriptor (col 6) lands ON the remarks cell (col 7)
    expect(nextCell({ rowIndex: 0, colIndex: 6 }, "right", 2, RC)).toEqual({ rowIndex: 0, colIndex: 7 });
    // arrow-left from remarks returns to the last descriptor
    expect(nextCell({ rowIndex: 0, colIndex: 7 }, "left", 2, RC)).toEqual({ rowIndex: 0, colIndex: 6 });
    // arrow-right off the remarks cell (the new right edge) STOPS (no wrap)
    expect(nextCell({ rowIndex: 0, colIndex: 7 }, "right", 2, RC)).toBeNull();
    // Tab off the remarks cell WRAPS to the next row's first cell
    expect(nextCell({ rowIndex: 0, colIndex: 7 }, "tab", 2, RC)).toEqual({ rowIndex: 1, colIndex: 0 });
    // Tab off the remarks cell of the LAST row STOPS (focus contained)
    expect(nextCell({ rowIndex: 1, colIndex: 7 }, "tab", 2, RC)).toBeNull();
  });
});

// ── Slice 3c: deriveSaveStatus (the save-status chip state) ──────────────────────
describe("deriveSaveStatus", () => {
  const base = { inFlight: 0, hasUnsaved: false, hasSaved: false, hasError: false };

  it("error wins over everything", () => {
    expect(deriveSaveStatus({ ...base, hasError: true, inFlight: 1, hasUnsaved: true })).toBe("failed");
  });
  it("in-flight (saving) wins over unsaved/saved when no error", () => {
    expect(deriveSaveStatus({ ...base, inFlight: 2, hasUnsaved: true, hasSaved: true })).toBe("saving");
  });
  it("unsaved drafts (not saving, no error) -> unsaved", () => {
    expect(deriveSaveStatus({ ...base, hasUnsaved: true, hasSaved: true })).toBe("unsaved");
  });
  it("a prior success with nothing pending -> saved", () => {
    expect(deriveSaveStatus({ ...base, hasSaved: true })).toBe("saved");
  });
  it("nothing happened yet -> idle", () => {
    expect(deriveSaveStatus(base)).toBe("idle");
  });
});

// ── Phase-2 prefill: findCorrespondingRateDescriptors (cross-area rate correspondence) ──
// Covers the real committed corpus shapes (recon-verified). The match key is:
// both value_field === "rate_by_area", SAME rate_subkey, DIFFERENT value_key; everything
// else (scalar, half-populated) returns [].
describe("findCorrespondingRateDescriptors", () => {
  // The full VRF 9-rate descriptor set (L1/L2 supply/install/combined per-area + N/O/P scalar).
  const vrf9 = (): ColumnDescriptor[] => [
    desc("rate_by_area", "L1", "supply_rate", "H"),
    desc("rate_by_area", "L1", "install_rate", "I"),
    desc("rate_by_area", "L1", "combined_rate", "J"),
    desc("rate_by_area", "L2", "supply_rate", "K"),
    desc("rate_by_area", "L2", "install_rate", "L"),
    desc("rate_by_area", "L2", "combined_rate", "M"),
    desc("rate_supply", null, null, "N"),
    desc("rate_install", null, null, "O"),
    desc("rate_combined", null, null, "P"),
  ];

  it("per-area symmetric 2-area combined (Electrical/HVAC/FF): Phase 1 -> Phase 2 only", () => {
    const ds = [
      desc("rate_by_area", "Phase 1", "combined_rate", "E"),
      desc("rate_by_area", "Phase 2", "combined_rate", "H"),
    ];
    expect(findCorrespondingRateDescriptors(ds[0], ds).map((d) => d.col)).toEqual(["H"]);
  });

  it("VRF triple subkey: L1 supply_rate -> L2 supply_rate ONLY (not install/combined/scalar)", () => {
    const ds = vrf9();
    const src = ds.find((d) => d.col === "H")!; // L1 supply_rate
    expect(findCorrespondingRateDescriptors(src, ds).map((d) => d.col)).toEqual(["K"]);
  });

  it("scalar source (low side rate_supply, area null) -> []", () => {
    const ds = [desc("rate_supply"), desc("rate_install")];
    expect(findCorrespondingRateDescriptors(ds[0], ds)).toEqual([]);
  });

  it("VRF scalar source (rate_combined, area null) -> [] (no per-area analog)", () => {
    const ds = vrf9();
    const src = ds.find((d) => d.col === "P")!; // scalar rate_combined
    expect(findCorrespondingRateDescriptors(src, ds)).toEqual([]);
  });

  it("half-populated source (rate_by_area, null rate_subkey) -> [] (fail-closed)", () => {
    const ds = [
      desc("rate_by_area", "Phase 1", null, "E"),
      desc("rate_by_area", "Phase 2", "combined_rate", "H"),
    ];
    expect(findCorrespondingRateDescriptors(ds[0], ds)).toEqual([]);
  });

  it("mixed VRF list: L1 combined (J) -> L2 combined (M) ONLY, never a scalar", () => {
    const ds = vrf9();
    const src = ds.find((d) => d.col === "J")!; // L1 combined_rate
    const got = findCorrespondingRateDescriptors(src, ds).map((d) => d.col);
    expect(got).toEqual(["M"]);
  });
});

describe("isTakeoverError", () => {
  it("is true for a message containing the BOQ_PRICING_LOCKED marker", () => {
    expect(
      isTakeoverError("BOQ_PRICING_LOCKED: This sheet is being priced by Asha. Reload to continue."),
    ).toBe(true);
  });

  it("is true for a ', '-joined multi-message string containing the marker", () => {
    // getFrappeError joins multiple _server_messages with ", " -- the marker still survives.
    expect(
      isTakeoverError("Sheet locked, BOQ_PRICING_LOCKED: being priced by Asha."),
    ).toBe(true);
  });

  it("is false for a generic save error", () => {
    expect(isTakeoverError("Could not save the rate. Please try again.")).toBe(false);
  });

  it("is false for an empty string", () => {
    expect(isTakeoverError("")).toBe(false);
  });
});

// ── Slice 3d: orderCommittedSheets (workbook tab order) ─────────────────────────
describe("orderCommittedSheets", () => {
  const s = (sheet_name: string, sheet_order: number | null) => ({ sheet_name, sheet_order });

  it("orders by sheet_order ascending (out-of-order input -> workbook order)", () => {
    const out = orderCommittedSheets([s("Sheet_X", 3), s("Sheet_Y", 1), s("Sheet_Z", 2)]);
    expect(out.map((x) => x.sheet_name)).toEqual(["Sheet_Y", "Sheet_Z", "Sheet_X"]);
    // sheet_order rides through unchanged (the tab strip reads it).
    expect(out.map((x) => x.sheet_order)).toEqual([1, 2, 3]);
  });

  it("sorts a null sheet_order LAST, tiebroken by name", () => {
    const out = orderCommittedSheets([s("B", null), s("A", null), s("C", 5)]);
    expect(out.map((x) => x.sheet_name)).toEqual(["C", "A", "B"]);
  });

  it("preserves the sheet_name VERBATIM (a trailing space is NOT trimmed, #152)", () => {
    // "Elec " (order 2) and "Elec" (order 1) are DISTINCT names; both round-trip verbatim.
    const out = orderCommittedSheets([s("Elec ", 2), s("Elec", 1)]);
    expect(out.map((x) => x.sheet_name)).toEqual(["Elec", "Elec "]);
    expect(out[1].sheet_name).toBe("Elec "); // trailing space intact
  });

  it("does not mutate the input array", () => {
    const input = [s("B", 2), s("A", 1)];
    const out = orderCommittedSheets(input);
    expect(input.map((x) => x.sheet_name)).toEqual(["B", "A"]); // original order untouched
    expect(out.map((x) => x.sheet_name)).toEqual(["A", "B"]);
  });
});

// ── General-specs faithful-grid view: isGridOnlySheet (disposition lookup) ──────
describe("isGridOnlySheet", () => {
  const list = [
    { sheet_name: "SOW", sheet_disposition: "grid_only" },
    { sheet_name: "Electrical", sheet_disposition: "grid_and_nodes" },
    { sheet_name: "Elec ", sheet_disposition: "grid_only" }, // trailing-space variant
  ];

  it("returns true for a grid_only sheet", () => {
    expect(isGridOnlySheet(list, "SOW")).toBe(true);
  });

  it("returns false for a grid_and_nodes data sheet", () => {
    expect(isGridOnlySheet(list, "Electrical")).toBe(false);
  });

  it("returns false when the sheet is not found (indeterminate window)", () => {
    expect(isGridOnlySheet(list, "Unknown")).toBe(false);
    expect(isGridOnlySheet([], "SOW")).toBe(false); // empty list (still loading)
  });

  it("matches sheet_name VERBATIM (#152 -- trailing space is significant)", () => {
    expect(isGridOnlySheet(list, "Elec ")).toBe(true); // trailing-space grid_only
    expect(isGridOnlySheet(list, "Elec")).toBe(false); // trimmed != stored -> not found
  });
});

// ── Slice 3e: priceability gate -- isPriceableType ──────────────────────────────
describe("isPriceableType", () => {
  it("is true for the priceable node types (VERBATIM)", () => {
    expect(isPriceableType("Preamble")).toBe(true);
    expect(isPriceableType("Line Item")).toBe(true);
  });

  it("is false for Other (non-priceable)", () => {
    expect(isPriceableType("Other")).toBe(false);
  });

  it("is false for null / undefined (absent node_type -> non-priceable)", () => {
    expect(isPriceableType(null)).toBe(false);
    expect(isPriceableType(undefined)).toBe(false);
  });

  it("is false for any unrecognized / mis-cased value (no fuzzy match)", () => {
    expect(isPriceableType("preamble")).toBe(false); // lowercase taxonomy != node_type axis
    expect(isPriceableType("line item")).toBe(false);
    expect(isPriceableType("note")).toBe(false);
    expect(isPriceableType("")).toBe(false);
  });

  it("Slice G2e: TRIMS node_type so it matches the server's stripped eligible set", () => {
    expect(isPriceableType(" Line Item ")).toBe(true);
    expect(isPriceableType("Preamble\t")).toBe(true);
    expect(isPriceableType("   ")).toBe(false); // whitespace-only -> not eligible
  });
});

// ── Slice G2e: the ONE shared master-set-blank predicate (amber fill == Check-Category filter) ──
describe("isMasterSetBlank", () => {
  const mcat = (over: Partial<SheetCategoryRow> = {}): SheetCategoryRow => ({
    excel_row: 10, rule_category_id: "", ai_category_id: "", final_category_id: "",
    routing: "Auto-accepted", routing_reason: "", human_category_id: "",
    effective_category_id: "", ...over,
  });
  const row = (node_type: PricedRow["node_type"]) =>
    ({ node_type } as Pick<PricedRow, "node_type">);

  it("(j) TRUE for a never-classified eligible row (no category record -> undefined)", () => {
    expect(isMasterSetBlank(row("Line Item"), undefined)).toBe(true);
    expect(isMasterSetBlank(row("Preamble"), undefined)).toBe(true);
  });

  it("(j) TRUE for a blank (classified-and-empty) eligible row", () => {
    expect(isMasterSetBlank(row("Line Item"), mcat({ effective_category_id: "" }))).toBe(true);
  });

  it("qty-less Preamble is in the master set (priceability is NOT part of this axis)", () => {
    // The predicate keys only on node_type + emptiness; a zero-qty Preamble is eligible + blank.
    expect(isMasterSetBlank(row("Preamble"), undefined)).toBe(true);
  });

  it("(j) FALSE for a row DISPLAYING a category (auto or human)", () => {
    expect(isMasterSetBlank(row("Line Item"), mcat({ effective_category_id: "db_switchgear" }))).toBe(false);
    expect(
      isMasterSetBlank(row("Line Item"), mcat({ effective_category_id: "x", human_category_id: "x" })),
    ).toBe(false);
  });

  it("(j) FALSE for a non-eligible ('Other') row even when blank", () => {
    expect(isMasterSetBlank(row("Other"), undefined)).toBe(false);
    expect(isMasterSetBlank(row("Other"), mcat({ effective_category_id: "" }))).toBe(false);
  });

  it("WHITESPACE effective id counts as blank (client trims, matching the server strip)", () => {
    expect(isMasterSetBlank(row("Line Item"), mcat({ effective_category_id: "   " }))).toBe(true);
  });

  // ADR-0014 Amendment E. This predicate is the client half of the category GATE, so a carried
  // row must read exactly like any other row displaying a category -- provenance is a rendering
  // concern and must never leak into whether the sheet's rates unlock. If a carried row were
  // counted blank the gate would stay shut on rows the carry had just filled.
  it("Amendment E: FALSE for a carried row -- an inherited category is still a category", () => {
    expect(
      isMasterSetBlank(
        row("Line Item"),
        mcat({ effective_category_id: "db_switchgear", carried_from_boq: "BOQ-26-00066" }),
      ),
    ).toBe(false);
    expect(
      isMasterSetBlank(
        row("Preamble"),
        mcat({
          effective_category_id: "x",
          human_category_id: "x",
          carried_from_boq: "BOQ-26-00066",
        }),
      ),
    ).toBe(false);
  });

  it("Amendment E: provenance never rescues a BLANK row from the gate", () => {
    expect(
      isMasterSetBlank(
        row("Line Item"),
        mcat({ effective_category_id: "", carried_from_boq: "BOQ-26-00066" }),
      ),
    ).toBe(true);
  });

  it("node_type whitespace still resolves to the master set (Scope 3 trim)", () => {
    expect(isMasterSetBlank(row(" Line Item " as PricedRow["node_type"]), undefined)).toBe(true);
  });
});

// ── Slice G3a: the LIVE blank count (banner) over the SAME isMasterSetBlank predicate ──
describe("countMasterSetBlankRows", () => {
  const mcat = (over: Partial<SheetCategoryRow> = {}): SheetCategoryRow => ({
    excel_row: 0, rule_category_id: "", ai_category_id: "", final_category_id: "",
    routing: "Auto-accepted", routing_reason: "", human_category_id: "",
    effective_category_id: "", ...over,
  });
  const r = (source_row_number: number, node_type: PricedRow["node_type"]) =>
    ({ source_row_number, node_type } as Pick<PricedRow, "node_type" | "source_row_number">);
  // 10 LI categorised | 11 LI blank-record | 12 Preamble never-classified (absent from map) |
  // 13 LI whitespace id | 14 Other blank | 15 Preamble categorised
  const rows = [r(10, "Line Item"), r(11, "Line Item"), r(12, "Preamble"), r(13, "Line Item"),
                r(14, "Other"), r(15, "Preamble")];
  const cats = new Map<number, SheetCategoryRow>([
    [10, mcat({ effective_category_id: "db_switchgear" })],
    [11, mcat({ effective_category_id: "", routing: "Needs review" })],
    // 12 is NEVER-classified -> deliberately ABSENT from the map
    [13, mcat({ effective_category_id: "   " })],
    [14, mcat({ effective_category_id: "" })],
    [15, mcat({ effective_category_id: "db_switchgear" })],
  ]);

  it("(a) counts a NEVER-classified eligible row (absent from the map)", () => {
    // Iterating the ROWS (not the map) is what catches row 12; keying off the map would miss it.
    expect(countMasterSetBlankRows([r(12, "Preamble")], new Map())).toBe(1);
  });

  it("(b) counts a WHITESPACE-only category id (the predicate trims)", () => {
    expect(countMasterSetBlankRows([r(13, "Line Item")], cats)).toBe(1);
  });

  it("(c) does NOT count an 'Other' row", () => {
    expect(countMasterSetBlankRows([r(14, "Other")], cats)).toBe(0);
  });

  it("(d) does NOT count a row DISPLAYING a category", () => {
    expect(countMasterSetBlankRows([r(10, "Line Item")], cats)).toBe(0);
  });

  it("counts the whole fixture correctly (11 blank + 12 never-classified + 13 whitespace = 3)", () => {
    expect(countMasterSetBlankRows(rows, cats)).toBe(3);
  });

  it("(i) PARITY: matches the server population -- eligible {LI, Preamble}, blank incl. no-record", () => {
    // The server's blank_category_eligible_rows(..., "eligible") counts exactly this set:
    // eligible = node_type in {Line Item, Preamble}; blank = empty resolved category incl. no record.
    // Same rows/cats -> the client count equals what the server would return (3).
    const eligibleBlank = rows.filter(
      (row) => (row.node_type === "Line Item" || row.node_type === "Preamble")
        && !(cats.get(row.source_row_number)?.effective_category_id ?? "").trim(),
    ).length;
    expect(countMasterSetBlankRows(rows, cats)).toBe(eligibleBlank);
    expect(eligibleBlank).toBe(3);
  });
});

// ── Slice G3a: the gate-open boolean (count 0 OR override) ──
describe("isCategoryGateOpen", () => {
  it("(e) opens at count 0, closes at count > 0", () => {
    expect(isCategoryGateOpen(0, false)).toBe(true);
    expect(isCategoryGateOpen(1, false)).toBe(false);
    expect(isCategoryGateOpen(9, false)).toBe(false);
  });
  it("(e/f) the override opens the gate regardless of the count (the count still reports blanks)", () => {
    expect(isCategoryGateOpen(3, true)).toBe(true);
    expect(isCategoryGateOpen(0, true)).toBe(true);
    // and the COUNT is independent of the override (the banner still shows the blanks) --
    const rows = [{ source_row_number: 1, node_type: "Line Item" } as Pick<PricedRow, "node_type" | "source_row_number">];
    expect(countMasterSetBlankRows(rows, new Map())).toBe(1); // 1 blank even though the gate is open
  });
});

// ── Slice G3a: the optimistic verdict builder (pick vs clear) ──
describe("buildOptimisticVerdict", () => {
  const base: SheetCategoryRow = {
    excel_row: 7, rule_category_id: "", ai_category_id: "", final_category_id: "",
    routing: "Auto-accepted", routing_reason: "", human_category_id: "", effective_category_id: "",
  };
  const eligible = { node_type: "Line Item" } as Pick<PricedRow, "node_type">;

  it("a PICK produces a NON-blank verdict -> isMasterSetBlank FALSE (count drops)", () => {
    const opt = buildOptimisticVerdict(base, "db_switchgear");
    expect(opt.human_category_id).toBe("db_switchgear");
    expect(opt.effective_category_id).toBe("db_switchgear");
    expect(isMasterSetBlank(eligible, opt)).toBe(false);
    expect(opt.excel_row).toBe(7); // base identity preserved
  });

  it("(g) a CLEAR produces a BLANK verdict -> isMasterSetBlank TRUE (count RISES)", () => {
    const opt = buildOptimisticVerdict(base, "");
    expect(opt.human_category_id).toBe("");
    expect((opt.effective_category_id ?? "").trim()).toBe("");
    expect(isMasterSetBlank(eligible, opt)).toBe(true);
  });
});

// ── Slice G2d GAP B: a FAILED category clear REVERTS the optimistic state (count returns) ──
// G3a's optimistic clear makes the live count RISE immediately; the SUCCESS path was cert-covered but
// the FAILURE path (the save throws -> dropOverride removes the optimistic entry -> the count returns
// to its pre-clear value) was untested. SheetPricingPage merges catData + categoryOverrides into the
// map countMasterSetBlankRows reads (its useMemo: `new Map(catData)` then `overrides.forEach(set)`) and
// dropOverride deletes the entry. That setState wiring is not unit-testable in this node-env harness
// (no jsdom/@testing-library, vitest.config.ts), so this test reproduces the SAME merge shape over the
// REAL pure helpers and asserts the count round-trip the revert guarantees; the component wiring itself
// is covered by the browser cert (C5).
describe("failed category clear reverts the optimistic count (Gap B)", () => {
  const mcat = (over: Partial<SheetCategoryRow> = {}): SheetCategoryRow => ({
    excel_row: 10, rule_category_id: "", ai_category_id: "", final_category_id: "",
    routing: "Auto-accepted", routing_reason: "", human_category_id: "",
    effective_category_id: "", ...over,
  });
  const rows = [{ source_row_number: 10, node_type: "Line Item" } as
    Pick<PricedRow, "node_type" | "source_row_number">];
  // Merge exactly as SheetPricingPage does (catData first, then the optimistic overrides win).
  const merged = (
    catData: ReadonlyMap<number, SheetCategoryRow>,
    overrides: ReadonlyMap<number, SheetCategoryRow>,
  ) => {
    const m = new Map(catData);
    overrides.forEach((c, k) => m.set(k, c));
    return m;
  };

  it("clear raises the count, then a failed save drops the override and the count returns", () => {
    const catData = new Map<number, SheetCategoryRow>([
      [10, mcat({ effective_category_id: "db_switchgear" })], // row 10 starts CATEGORISED
    ]);
    const before = countMasterSetBlankRows(rows, merged(catData, new Map()));
    expect(before).toBe(0); // nothing blank pre-clear

    // Optimistic CLEAR: overlay a blank verdict for row 10 -> the count RISES.
    const base = catData.get(10) as SheetCategoryRow;
    const overrides = new Map<number, SheetCategoryRow>([[10, buildOptimisticVerdict(base, "")]]);
    const duringClear = countMasterSetBlankRows(rows, merged(catData, overrides));
    expect(duringClear).toBe(1);
    expect(duringClear).toBeGreaterThan(before);

    // Save FAILS -> dropOverride removes the optimistic entry -> the count REVERTS to pre-clear.
    overrides.delete(10);
    const afterRevert = countMasterSetBlankRows(rows, merged(catData, overrides));
    expect(afterRevert).toBe(before);
  });
});

// ── Slice 4a: annotation helpers (color + remark) ───────────────────────────────
describe("colorClassForToken", () => {
  it("maps each of the 8 tokens to a distinct left-border class", () => {
    const tokens = ["red", "orange", "yellow", "green", "blue", "purple", "pink", "grey"];
    const classes = tokens.map((t) => colorClassForToken(t));
    classes.forEach((c) => expect(c).toMatch(/^border-l-4 border-l-/));
    expect(new Set(classes).size).toBe(8); // all distinct
    expect(colorClassForToken("red")).toBe("border-l-4 border-l-red-500");
  });

  it("returns '' for an unknown / absent token (fail-safe)", () => {
    expect(colorClassForToken("teal")).toBe("");
    expect(colorClassForToken(null)).toBe("");
    expect(colorClassForToken(undefined)).toBe("");
    expect(colorClassForToken("")).toBe("");
  });
});

describe("swatchClassForToken", () => {
  it("maps a token to a solid bg swatch class; '' for unknown/absent", () => {
    expect(swatchClassForToken("blue")).toBe("bg-blue-500");
    expect(swatchClassForToken("grey")).toBe("bg-gray-400");
    expect(swatchClassForToken("nope")).toBe("");
    expect(swatchClassForToken(null)).toBe("");
    expect(swatchClassForToken(undefined)).toBe("");
  });
});

describe("rowColorCells", () => {
  it("returns every descriptor column's letter (the apply-to-row targets)", () => {
    const ds = [
      desc("rate_by_area", "Phase 1", "combined_rate", "E"),
      desc("amount_by_area", "Phase 1", "total", "F"),
      desc("rate_combined", null, null, "D"),
    ];
    expect(rowColorCells(ds)).toEqual(["E", "F", "D"]);
  });

  it("returns [] for an empty descriptor set", () => {
    expect(rowColorCells([])).toEqual([]);
  });
});

describe("remarkPreview", () => {
  it("returns '' for null / undefined / blank", () => {
    expect(remarkPreview(null)).toBe("");
    expect(remarkPreview(undefined)).toBe("");
    expect(remarkPreview("   ")).toBe("");
  });

  it("returns the trimmed text unchanged when within the cap", () => {
    expect(remarkPreview("  check qty  ")).toBe("check qty");
  });

  it("truncates with an ellipsis past the cap", () => {
    const out = remarkPreview("abcdefghij", 5);
    expect(out).toBe("abcd…");
    expect(out.length).toBe(5);
  });
});

// ── Formula Builder F4: the amount-cell compute swap (formula-wins-else-pairing) ──
//
// These pin the heart of F4: an amount column WITH a formula recomputes from the row's
// draft/saved values via F2 (killing the supply+install->single-total stale bug that
// findPairedRateDescriptor couldn't pair); a column with NO formula keeps the byte-for-byte
// pairing fallback; a formula that can't resolve renders BLANK (not_yet) or BLANK+marker
// (broken / cycle / dangling) -- NEVER a stale/wrong number. Plain value maps + cast rows
// stand in for the live grid (these helpers are pure).
function ref(value_field: string, value_key: string | null = null, rate_subkey: string | null = null): AmountFormulaRef {
  return { value_field, value_key, rate_subkey };
}
function leaf(r: AmountFormulaRef): AmountFormulaNode {
  return { ref: r };
}
function op(o: "+" | "*", ...operands: AmountFormulaNode[]): AmountFormulaNode {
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
function prow(p: Partial<PricedRow>): PricedRow {
  return { row_index: 1, source_row_number: 10, ...p } as unknown as PricedRow;
}

describe("parentExcelRowOf (parent click-to-jump resolver)", () => {
  // byIdx mirrors PricingGrid's row_index -> PricedRow map. Parent row_index 2 lives at Excel 30.
  const parent = { row_index: 2, source_row_number: 30 } as unknown as PricedRow;
  const byIdx = new Map<number, PricedRow>([[2, parent]]);

  it("a row with a valid parent resolves to the parent's source_row_number", () => {
    const child = { row_index: 5, source_row_number: 31, effective_parent_index: 2 } as unknown as PricedRow;
    expect(parentExcelRowOf(child, byIdx)).toBe(30);
  });

  it("a root row (effective_parent_index null) resolves to null (no jump target)", () => {
    const root = { row_index: 5, source_row_number: 31, effective_parent_index: null } as unknown as PricedRow;
    expect(parentExcelRowOf(root, byIdx)).toBeNull();
  });

  it("the -1 root sentinel also resolves to null", () => {
    const root = { row_index: 5, source_row_number: 31, effective_parent_index: -1 } as unknown as PricedRow;
    expect(parentExcelRowOf(root, byIdx)).toBeNull();
  });

  it("a parent index absent from byIdx resolves to null safely (no throw)", () => {
    const orphan = { row_index: 5, source_row_number: 31, effective_parent_index: 99 } as unknown as PricedRow;
    expect(parentExcelRowOf(orphan, byIdx)).toBeNull();
  });
});

describe("isJumpFlashRow (parent-jump landing flash predicate)", () => {
  it("the matching row is flashed (true)", () => {
    expect(isJumpFlashRow(30, 30)).toBe(true);
  });

  it("a null flash target -> no row flashed (false)", () => {
    expect(isJumpFlashRow(30, null)).toBe(false);
  });

  it("a non-matching row is not flashed (false)", () => {
    expect(isJumpFlashRow(30, 31)).toBe(false);
  });
});

describe("column width model (frozen-left + resize bundle)", () => {
  describe("columnWidthKey (stable width-state key resolver)", () => {
    it("an anchor maps to its fixed-index key", () => {
      expect(columnWidthKey("anchor", 2)).toBe("a2");
      expect(columnWidthKey("anchor", 0)).toBe("a0");
    });
    it("a descriptor maps to a d:<col> key", () => {
      expect(columnWidthKey("descriptor", "E")).toBe("d:E");
    });
    it("remarks maps to the literal remarks key", () => {
      expect(columnWidthKey("remarks", "")).toBe("remarks");
    });
    it("NEG: two different descriptors do not collide", () => {
      expect(columnWidthKey("descriptor", "E")).not.toBe(columnWidthKey("descriptor", "F"));
    });
  });

  describe("seedWidthPx (Tailwind hint -> px seed)", () => {
    it("maps the known hints", () => {
      expect(seedWidthPx("w-16")).toBe(64);
      expect(seedWidthPx("w-36")).toBe(144);
      expect(seedWidthPx("w-28")).toBe(112);
      expect(seedWidthPx("w-48")).toBe(192);
      expect(seedWidthPx("description")).toBe(280);
    });
    it("NEG/edge: an unknown hint falls back to a sane default", () => {
      expect(seedWidthPx("w-99")).toBe(112);
      expect(seedWidthPx("")).toBe(112);
    });
  });

  describe("clampColumnWidth (per-kind min-width floor)", () => {
    it("a rate column clamps UP to the rate floor when dragged below", () => {
      expect(clampColumnWidth(50, true)).toBe(96);
    });
    it("a non-rate column uses the small floor", () => {
      expect(clampColumnWidth(30, false)).toBe(48);
    });
    it("NEG: a width above the floor passes through (rounded)", () => {
      expect(clampColumnWidth(200, true)).toBe(200);
      expect(clampColumnWidth(200, false)).toBe(200);
      expect(clampColumnWidth(150.6, false)).toBe(151);
    });
  });

  describe("clampRowHeight (manual row-resize floor, Slice 2)", () => {
    it("clamps UP to the 40px floor when dragged below", () => {
      expect(clampRowHeight(10)).toBe(40);
      expect(clampRowHeight(39)).toBe(40);
      expect(clampRowHeight(0)).toBe(40);
      expect(clampRowHeight(-50)).toBe(40); // a drag past the top can't invert the height
    });
    it("a height at/above the floor passes through (rounded)", () => {
      expect(clampRowHeight(40)).toBe(40);
      expect(clampRowHeight(120)).toBe(120);
      expect(clampRowHeight(80.4)).toBe(80);
      expect(clampRowHeight(80.6)).toBe(81);
    });
  });
});

describe("lookupOperandValue", () => {
  // descriptors: a scalar rate (col E) + a scalar qty.
  const rateE = desc("rate_supply", null, null, "E");
  const qtyD = desc("qty_total", null, null, "C");
  const cols = [rateE, qtyD, desc("amount_total", null, null, "G")];

  it("a RATE operand reads the optimistic DRAFT when editing", () => {
    const row = prow({ row_index: 1 });
    const v = lookupOperandValue(row, ref("rate_supply"), cols, { "1:E": "7.5" });
    expect(v).toBe(7.5);
  });
  it("a RATE operand reads the SAVED rate when priced + not editing", () => {
    const row = prow({ row_index: 1, rate_supply: 12, priced_rate_supply: true });
    expect(lookupOperandValue(row, ref("rate_supply"), cols, {})).toBe(12);
  });
  // Prepopulated-rate fix: an UNMARKED committed rate is usable when its committed value is
  // NON-ZERO (a real tender-doc rate, e.g. 1120 on Alorica/VRF); a committed 0 stays undefined.
  it("a NON-ZERO committed rate (no marker, not editing) is USABLE -> its value (THE FIX)", () => {
    const row = prow({ row_index: 1, rate_supply: 1120 }); // committed value present, NOT priced
    expect(lookupOperandValue(row, ref("rate_supply"), cols, {})).toBe(1120);
  });
  it("a committed 0.0 rate (no marker) stays undefined -> not_yet (genuine-free-0 blanks)", () => {
    const row = prow({ row_index: 1, rate_supply: 0 }); // committed 0, NOT priced
    expect(lookupOperandValue(row, ref("rate_supply"), cols, {})).toBeUndefined();
  });
  it("a DELIBERATELY-priced 0 (marker set) returns 0 -- distinct from a 0.0 unpriced rate", () => {
    const priced0 = prow({ row_index: 1, rate_supply: 0, priced_rate_supply: true });
    expect(lookupOperandValue(priced0, ref("rate_supply"), cols, {})).toBe(0);
  });
  it("a per-area NON-ZERO committed rate (no marker) is USABLE (the 166/VRF case)", () => {
    const areaCols = [desc("rate_by_area", "L1", "combined_rate", "H")];
    // value present in rate_by_area[L1].combined_rate, NO priced_by_area marker.
    const row = prow({
      row_index: 1,
      rate_by_area: { L1: { combined_rate: 158400 } } as unknown as PricedRow["rate_by_area"],
    });
    expect(lookupOperandValue(row, ref("rate_by_area", "L1", "combined_rate"), areaCols, {})).toBe(158400);
  });
  it("a draft (editing) still wins over the committed value (unchanged)", () => {
    const row = prow({ row_index: 1, rate_supply: 1120 });
    expect(lookupOperandValue(row, ref("rate_supply"), cols, { "1:E": "999" })).toBe(999);
  });
  it("a QTY operand reads its stored value; a real 0 stays 0 (NOT marker-gated -- scope guard)", () => {
    // The non-zero rate gate is RATE-ONLY: a committed qty of 0 still reads as 0, not undefined.
    expect(lookupOperandValue(prow({ qty_total: 9 }), ref("qty_total"), cols, {})).toBe(9);
    expect(lookupOperandValue(prow({ qty_total: 0 }), ref("qty_total"), cols, {})).toBe(0);
  });
  it("a missing key -> undefined (never 0-substituted)", () => {
    expect(lookupOperandValue(prow({}), ref("qty_total"), cols, {})).toBeUndefined();
  });
});

describe("validateFormulaRefs (dangling-ref gate)", () => {
  const cols = [desc("qty_total", null, null, "C"), desc("rate_supply", null, null, "E"), desc("amount_total", null, null, "G")];
  it("all refs match a descriptor -> valid", () => {
    const tree = op("*", leaf(ref("qty_total")), leaf(ref("rate_supply")));
    expect(validateFormulaRefs(tree, null, cols)).toBe(true);
  });
  it("a ref matching NO descriptor -> invalid (orphaned by a re-commit)", () => {
    const tree = op("*", leaf(ref("qty_total")), leaf(ref("rate_install"))); // rate_install absent
    expect(validateFormulaRefs(tree, null, cols)).toBe(false);
  });
  it("a wildcard ref binds to the area, then matches the per-area descriptor", () => {
    const areaCols = [desc("rate_by_area", "Phase 1", "combined_rate", "H")];
    const tree = leaf(ref("rate_by_area", null, "combined_rate")); // wildcard
    expect(validateFormulaRefs(tree, "Phase 1", areaCols)).toBe(true);
    expect(validateFormulaRefs(tree, "Phase 2", areaCols)).toBe(false); // no Phase 2 column
  });
});

describe("evaluateAmountCell -- formula wins", () => {
  // The BUG: separate supply + install rates, ONE total-amount column. findPairedRateDescriptor
  // can't pair it (returns null -> stale). A formula amount_total = qty x (supply + install)
  // fixes it -> recompute live from the DRAFT rates.
  const qtyD = desc("qty_total", null, null, "C");
  const supD = desc("rate_supply", null, null, "E");
  const insD = desc("rate_install", null, null, "F");
  const amtD = desc("amount_total", null, null, "G");
  const cols = [qtyD, supD, insD, amtD];
  const formula = cf("amount_total", null, null, op("*", leaf(ref("qty_total")), op("+", leaf(ref("rate_supply")), leaf(ref("rate_install")))));

  it("THE BUG FIX: recomputes from draft rates (qty x (supply + install))", () => {
    const row = prow({ row_index: 1, qty_total: 10 });
    const drafts = { "1:E": "3", "1:F": "4" };
    expect(evaluateAmountCell(amtD, row, cols, [formula], drafts)).toEqual({ kind: "value", value: 70 }); // 10*(3+4)
  });

  it("a single draft updates live; the other rate from its SAVED priced value", () => {
    const row = prow({ row_index: 1, qty_total: 2, rate_install: 4, priced_rate_install: true });
    const drafts = { "1:E": "3" }; // editing supply; install is saved+priced
    expect(evaluateAmountCell(amtD, row, cols, [formula], drafts)).toEqual({ kind: "value", value: 14 }); // 2*(3+4)
  });

  // BCS-6a MOVED CHECK (owner QR-POISON = (a), 2026-11-27 01:43 ("option a"): a row priced on ONE side shows that side in its supply + install total). Until BCS-6a a missing install rate blanked qty x (supply + install).
  it("a missing rate on ONE side of supply + install -> that side alone (BCS-6a, owner QR-POISON (a))", () => {
    const row = prow({ row_index: 1, qty_total: 10 });
    const drafts = { "1:E": "3" }; // install absent + un-priced
    expect(evaluateAmountCell(amtD, row, cols, [formula], drafts)).toEqual({ kind: "value", value: 30 }); // 10 x (3 + 0)
  });

  it("(-) BOTH rates missing -> still BLANK not_yet (a row priced on no side)", () => {
    const row = prow({ row_index: 1, qty_total: 10 });
    expect(evaluateAmountCell(amtD, row, cols, [formula], {})).toEqual({ kind: "blank", reason: "not_yet" });
  });

  it("a real 0 operand computes (0), it is NOT blanked", () => {
    const row = prow({ row_index: 1, qty_total: 0 });
    const drafts = { "1:E": "3", "1:F": "4" };
    expect(evaluateAmountCell(amtD, row, cols, [formula], drafts)).toEqual({ kind: "value", value: 0 }); // 0*(3+4)
  });

  it("a CYCLE (self-referential formula) -> BLANK broken", () => {
    const cyc = cf("amount_total", null, null, leaf(ref("amount_total")));
    const row = prow({ row_index: 1, qty_total: 5 });
    expect(evaluateAmountCell(amtD, row, cols, [cyc], {})).toEqual({ kind: "blank", reason: "broken" });
  });

  it("a DANGLING ref (formula uses a column not on the sheet) -> BLANK broken", () => {
    // rate_install is in the formula but NOT in cols (orphaned by a re-commit).
    const colsNoInstall = [qtyD, supD, amtD];
    const row = prow({ row_index: 1, qty_total: 10 });
    expect(evaluateAmountCell(amtD, row, colsNoInstall, [formula], { "1:E": "3" })).toEqual({ kind: "blank", reason: "broken" });
  });

  it("PREPOPULATED-RATE FIX e2e: non-zero committed rates (no marker, no draft) now COMPUTE", () => {
    // The 150/166 bug: rates present from the tender doc (no priced marker, never edited).
    // Previously every operand read undefined -> the cell blanked. Now it computes.
    const row = prow({ row_index: 1, qty_total: 10, rate_supply: 880, rate_install: 240 });
    expect(evaluateAmountCell(amtD, row, cols, [formula], {})).toEqual({ kind: "value", value: 11200 }); // 10*(880+240)
  });

  // BCS-6a MOVED CHECK (owner QR-POISON = (a), 2026-11-27 01:43 ("option a"): a row priced on ONE side shows that side in its supply + install total).
  it("PREPOPULATED-RATE e2e: a 0.0 unpriced install beside a prepopulated supply -> the supply side (BCS-6a, QR-POISON (a))", () => {
    // qty + supply prepopulated, install a committed 0.0 (unfilled): the 0.0 is still "no rate" (needs a rate), and the row
    // now shows its one priced side, 10 x 880.
    const row = prow({ row_index: 1, qty_total: 10, rate_supply: 880, rate_install: 0 });
    expect(evaluateAmountCell(amtD, row, cols, [formula], {})).toEqual({ kind: "value", value: 8800 });
  });

  it("(-) PREPOPULATED-RATE: BOTH rates a committed 0.0 -> still BLANKS (needs a rate)", () => {
    const row = prow({ row_index: 1, qty_total: 10, rate_supply: 0, rate_install: 0 });
    expect(evaluateAmountCell(amtD, row, cols, [formula], {})).toEqual({ kind: "blank", reason: "not_yet" });
  });
});

describe("evaluateAmountCell -- no formula falls back to the pairing (UNCHANGED)", () => {
  // amount_total pairs to rate_combined (the SCALAR_AMOUNT_TO_RATE_FIELD map).
  const qtyD = desc("qty_total", null, null, "C");
  const cmbD = desc("rate_combined", null, null, "D");
  const amtD = desc("amount_total", null, null, "G");
  const cols = [qtyD, cmbD, amtD];

  it("computes qty x paired-rate from the draft (the old live path)", () => {
    const row = prow({ row_index: 1, qty_total: 5 });
    expect(evaluateAmountCell(amtD, row, cols, [], { "1:D": "10" })).toEqual({ kind: "value", value: 50 });
  });

  it("computes from the SAVED paired rate when priced + not editing", () => {
    const row = prow({ row_index: 1, qty_total: 4, rate_combined: 25, priced_rate_combined: true });
    expect(evaluateAmountCell(amtD, row, cols, [], {})).toEqual({ kind: "value", value: 100 });
  });

  it("un-priced + not editing -> the committed value (no stale recompute)", () => {
    const row = prow({ row_index: 1, qty_total: 4, rate_combined: 0 }); // not priced
    expect(evaluateAmountCell(amtD, row, cols, [], {})).toEqual({ kind: "committed" });
  });

  it("an amount column with no paired rate at all -> committed", () => {
    const row = prow({ row_index: 1, qty_total: 4 });
    expect(evaluateAmountCell(amtD, row, [qtyD, amtD], [], {})).toEqual({ kind: "committed" });
  });

  it("a per-area override wins over a default for its area", () => {
    // default total = qty x supply; override Phase 1 total = qty x install. cols for Phase 1.
    const qty1 = desc("qty_by_area", "Phase 1", null, "C");
    const sup1 = desc("rate_by_area", "Phase 1", "supply_rate", "E");
    const ins1 = desc("rate_by_area", "Phase 1", "install_rate", "F");
    const amt1 = desc("amount_by_area", "Phase 1", "total", "G");
    const cols = [qty1, sup1, ins1, amt1];
    const def = cf("amount_by_area", null, "total", op("*", leaf(ref("qty_by_area")), leaf(ref("rate_by_area", null, "supply_rate"))));
    const ovr = cf("amount_by_area", "Phase 1", "total", op("*", leaf(ref("qty_by_area", "Phase 1")), leaf(ref("rate_by_area", "Phase 1", "install_rate"))));
    const row = prow({ row_index: 1, qty_by_area: { "Phase 1": 3 } as Record<string, number> });
    // editing supply (E=5) + install (F=10); override uses install -> 3*10 = 30 (not the default's 3*5).
    expect(evaluateAmountCell(amt1, row, cols, [def, ovr], { "1:E": "5", "1:F": "10" })).toEqual({ kind: "value", value: 30 });
  });
});

// ── Editor perf fix: PricingGrid row-level memoization (recon items 1+2) ─────────
//
// These are the MEMO-WORKS proof. The grid environment is `node` (no jsdom / RTL), so the row
// re-render behaviour is proven via the two PURE surfaces the memoization rests on:
//   (1) groupDraftsByRow -- the load-bearing anti-defeat slicer: a memoized row receives only
//       its own draft slice, and an UNRELATED row's slice keeps a STABLE reference across a
//       keystroke (so a keystroke in row X never re-renders row Y);
//   (2) pricingRowPropsAreEqual -- the React.memo comparator: it SKIPS a re-render iff every
//       prop is unchanged (so a cursor move re-renders only the 2 active-flipped rows) and
//       RE-renders when this row's own data/active-state changes (so memoization never goes
//       stale -- the correctness side).

describe("groupDraftsByRow (per-row draft slicing + reference reuse)", () => {
  it("groups a flat `${rowIndex}:${col}` map into per-row sub-maps with FULL keys kept", () => {
    const drafts = { "5:E": "3", "5:F": "4", "7:E": "9" };
    const out = groupDraftsByRow(drafts, new Map());
    expect(out.get(5)).toEqual({ "5:E": "3", "5:F": "4" });
    expect(out.get(7)).toEqual({ "7:E": "9" });
    expect(out.size).toBe(2);
  });

  it("a row with no drafts is simply absent (the grid maps absent -> the shared EMPTY_SLICE)", () => {
    const out = groupDraftsByRow({ "5:E": "3" }, new Map());
    expect(out.has(7)).toBe(false);
  });

  it("THE ANTI-DEFEAT RULE: a keystroke in row 5 does NOT change row 7's slice reference", () => {
    const first = groupDraftsByRow({ "5:E": "3", "7:E": "9" }, new Map());
    const row7a = first.get(7);
    // Simulate a keystroke in row 5 (a NEW drafts object, row 5 changed, row 7 untouched).
    const second = groupDraftsByRow({ "5:E": "3.1", "7:E": "9" }, first);
    expect(second.get(7)).toBe(row7a); // row 7's slice reference is REUSED (memo holds for it)
    expect(second.get(5)).not.toBe(first.get(5)); // row 5's slice changed (it re-renders)
    expect(second.get(5)).toEqual({ "5:E": "3.1" });
  });

  it("an UNCHANGED row keeps its slice reference even when another row changes", () => {
    const first = groupDraftsByRow({ "5:E": "3", "7:E": "9" }, new Map());
    const row5a = first.get(5);
    // row 7 changes this time; row 5 must keep its reference.
    const second = groupDraftsByRow({ "5:E": "3", "7:E": "9.5" }, first);
    expect(second.get(5)).toBe(row5a);
    expect(second.get(7)).not.toBe(first.get(7));
  });

  it("ignores a malformed (no-colon) key without throwing", () => {
    const out = groupDraftsByRow({ bogus: "x", "5:E": "3" }, new Map());
    expect(out.has(5)).toBe(true);
    expect(out.size).toBe(1);
  });
});

describe("pricingRowPropsAreEqual (React.memo comparator)", () => {
  type RowProps = Parameters<typeof pricingRowPropsAreEqual>[0];

  // A base props object with every field a STABLE reference. A `next` built by spreading this
  // keeps all references identical except the one field a test overrides -- exactly the
  // single-field-change scenarios the memo must discriminate.
  function baseProps(): RowProps {
    const noop = () => {};
    return {
      row: { row_index: 5, source_row_number: 50 } as unknown as PricedRow,
      rowIndex: 0,
      depth: 0,
      parentExcelRow: null,
      flags: undefined,
      rowDraftRates: {},
      rowProposedRates: {},
      activeColIndex: null,
      anyCellActive: false,
      openRemark: false,
      displayDescriptors: [],
      columnDescriptors: [],
      columnFormulas: [],
      override: false,
      formulasComplete: true,
      categoryGateOpen: true,
      onSaveRate: undefined,
      onSaveColor: undefined,
      onSaveRemark: undefined,
      colCount: 6,
      rowCount: 1,
      remarksColIndex: 5,
      commitRate: noop,
      scheduleAutoSave: noop,
      onCellFocus: noop,
      registerCell: noop,
      focusCell: noop,
      setDraftRates: noop,
      setProposedRates: noop,
      setOpenRemark: noop,
    } as unknown as RowProps;
  }

  it("SKIPS (returns true) when every prop reference is unchanged -- the cursor-move win for an unrelated row", () => {
    const prev = baseProps();
    // An unrelated row's draft changed elsewhere -> THIS row's props are all identical.
    expect(pricingRowPropsAreEqual(prev, { ...prev })).toBe(true);
  });

  it("RE-renders (false) when THIS row's activeColIndex changes (it gained/lost the cursor)", () => {
    const prev = baseProps();
    expect(pricingRowPropsAreEqual(prev, { ...prev, activeColIndex: 3 })).toBe(false);
    // and the inverse: a row losing the cursor (3 -> null) also re-renders
    const active = { ...prev, activeColIndex: 3 };
    expect(pricingRowPropsAreEqual(active, { ...active, activeColIndex: null })).toBe(false);
  });

  it("RE-renders (false) when THIS row's draft slice reference changes (a keystroke in this row)", () => {
    const prev = baseProps();
    expect(pricingRowPropsAreEqual(prev, { ...prev, rowDraftRates: { "5:E": "1" } })).toBe(false);
  });

  it("RE-renders (false) when this row's flags / row / color data changes (no staleness after a save->mutate)", () => {
    const prev = baseProps();
    expect(
      pricingRowPropsAreEqual(prev, { ...prev, flags: { needsRate: true } as unknown as RowProps["flags"] }),
    ).toBe(false);
    expect(
      pricingRowPropsAreEqual(prev, { ...prev, row: { row_index: 5 } as unknown as PricedRow }),
    ).toBe(false);
    expect(pricingRowPropsAreEqual(prev, { ...prev, rowProposedRates: { "5:E": "1" } })).toBe(false);
  });

  it("RE-renders (false) when the open-remark / override / proposal state of this row changes", () => {
    const prev = baseProps();
    expect(pricingRowPropsAreEqual(prev, { ...prev, openRemark: true })).toBe(false);
    expect(pricingRowPropsAreEqual(prev, { ...prev, override: true })).toBe(false);
    expect(pricingRowPropsAreEqual(prev, { ...prev, anyCellActive: true })).toBe(false);
  });

  it("RE-renders (false) when formulasComplete flips (the gate locked/unlocked the sheet)", () => {
    const prev = baseProps(); // formulasComplete: true
    expect(pricingRowPropsAreEqual(prev, { ...prev, formulasComplete: false })).toBe(false);
    // unchanged -> still skips (the per-sheet boolean is identical for an unrelated re-render)
    expect(pricingRowPropsAreEqual(prev, { ...prev })).toBe(true);
  });

  it("RE-renders (false) when a shared callback / descriptor reference changes (a page re-render handed fresh ones)", () => {
    const prev = baseProps();
    expect(pricingRowPropsAreEqual(prev, { ...prev, commitRate: () => {} })).toBe(false);
    expect(pricingRowPropsAreEqual(prev, { ...prev, displayDescriptors: [] })).toBe(false);
    expect(pricingRowPropsAreEqual(prev, { ...prev, columnFormulas: [] })).toBe(false);
  });
});

// ── Preamble-only qty-bearing rate-edit gate (the asymmetric, owner-locked rule) ──
//
// A rate cell is editable iff: override OR Line Item (always) OR a qty-bearing Preamble. A
// zero-qty Preamble is read-only; a zero-qty Line Item stays editable (rate-only). The
// qty-bearing predicate is "qty ANYWHERE" (Definition A) -- scalar qty_total OR any per-area
// qty -- DELIBERATELY looser than priceability.isPriceableLine (which restricts to a
// rate-column area); the two answer different questions and are NOT to be aligned.

describe("isNonZeroNum (the qty-bearing leaf -- self-contained in PricingGrid)", () => {
  it("is true ONLY for a finite non-zero number (a negative qty counts)", () => {
    expect(isNonZeroNum(5)).toBe(true);
    expect(isNonZeroNum(-3)).toBe(true);
    expect(isNonZeroNum(0.0001)).toBe(true);
  });
  it("is false for 0, null, undefined, '', a '0' string, NaN, Infinity", () => {
    expect(isNonZeroNum(0)).toBe(false);
    expect(isNonZeroNum(null)).toBe(false);
    expect(isNonZeroNum(undefined)).toBe(false);
    expect(isNonZeroNum("")).toBe(false);
    expect(isNonZeroNum("0")).toBe(false); // a numeric string is NOT a number -> not qty-bearing
    expect(isNonZeroNum("5")).toBe(false);
    expect(isNonZeroNum(NaN)).toBe(false);
    expect(isNonZeroNum(Infinity)).toBe(false);
  });
});

describe("isRowQtyBearing (qty ANYWHERE: qty_total OR any qty_by_area)", () => {
  it("true when the scalar qty_total is non-zero (even with no area qty)", () => {
    expect(isRowQtyBearing(prow({ qty_total: 220, qty_by_area: null }))).toBe(true);
  });
  it("true when ANY per-area qty is non-zero (even if qty_total is 0/null)", () => {
    expect(isRowQtyBearing(prow({ qty_total: 0, qty_by_area: { "Phase 1": 0, "Phase 2": 4 } }))).toBe(true);
    expect(isRowQtyBearing(prow({ qty_total: null, qty_by_area: { L1: 158400 } }))).toBe(true);
  });
  it("true for a NEGATIVE qty (a real, non-zero quantity)", () => {
    expect(isRowQtyBearing(prow({ qty_total: -2, qty_by_area: null }))).toBe(true);
  });
  it("FALSE when qty_total is 0/null AND every area qty is 0", () => {
    expect(isRowQtyBearing(prow({ qty_total: 0, qty_by_area: { "Phase 1": 0, "Phase 2": 0 } }))).toBe(false);
    expect(isRowQtyBearing(prow({ qty_total: null, qty_by_area: {} }))).toBe(false);
    expect(isRowQtyBearing(prow({ qty_total: 0, qty_by_area: null }))).toBe(false);
  });
});

describe("isBcsWritableRow (#1781: a merged row takes no cost; nothing else gates it)", () => {
  it("a merged row's cost boxes are never writable, even with the save callback", () => {
    expect(isBcsWritableRow(prow({ node_type: "Line Item", merged_into_row: 7 }), true)).toBe(false);
  });

  it("any unmerged row is writable when the page offers the save -- no priceability, formula or category test", () => {
    // A qty-less Preamble and a non-priceable type are refused a RATE, never a cost.
    expect(isBcsWritableRow(prow({ node_type: "Preamble", qty_total: 0, qty_by_area: null }), true)).toBe(true);
    expect(isBcsWritableRow(prow({ node_type: "Other", merged_into_row: 0 }), true)).toBe(true);
    expect(isBcsWritableRow(prow({ node_type: "Line Item" }), true)).toBe(true);
  });

  it("no save callback (locked / BCS not set up) -> nothing is writable", () => {
    expect(isBcsWritableRow(prow({ node_type: "Line Item" }), false)).toBe(false);
  });
});

describe("isRateEditableRow (the asymmetric Preamble/Line-Item gate)", () => {
  it("PREAMBLE zero-qty -> NOT editable (the new lock)", () => {
    expect(isRateEditableRow(prow({ node_type: "Preamble", qty_total: 0, qty_by_area: null }), false)).toBe(false);
    expect(
      isRateEditableRow(prow({ node_type: "Preamble", qty_total: 0, qty_by_area: { A: 0 } }), false),
    ).toBe(false);
  });
  it("PREAMBLE with qty -> editable", () => {
    expect(isRateEditableRow(prow({ node_type: "Preamble", qty_total: 5, qty_by_area: null }), false)).toBe(true);
    expect(
      isRateEditableRow(prow({ node_type: "Preamble", qty_total: 0, qty_by_area: { A: 3 } }), false),
    ).toBe(true);
  });
  it("LINE ITEM is ALWAYS editable -- a zero-qty Line Item is a valid rate-only line", () => {
    expect(isRateEditableRow(prow({ node_type: "Line Item", qty_total: 0, qty_by_area: null }), false)).toBe(true);
    expect(isRateEditableRow(prow({ node_type: "Line Item", qty_total: 220, qty_by_area: { "Phase 1": 220 } }), false)).toBe(true);
  });
  it("a NON-priceable type (Other) -> NOT editable", () => {
    expect(isRateEditableRow(prow({ node_type: "Other", qty_total: 99, qty_by_area: null }), false)).toBe(false);
  });
  it("a null/undefined node_type -> NOT editable (old/absent payload)", () => {
    expect(isRateEditableRow(prow({ node_type: null, qty_total: 5, qty_by_area: null }), false)).toBe(false);
    expect(isRateEditableRow(prow({ qty_total: 5 }), false)).toBe(false); // node_type undefined
  });
  it("OVERRIDE unlocks EVERYTHING (zero-qty Preamble, Other, null type)", () => {
    expect(isRateEditableRow(prow({ node_type: "Preamble", qty_total: 0, qty_by_area: null }), true)).toBe(true);
    expect(isRateEditableRow(prow({ node_type: "Other", qty_total: 0, qty_by_area: null }), true)).toBe(true);
    expect(isRateEditableRow(prow({ node_type: null, qty_total: 0, qty_by_area: null }), true)).toBe(true);
  });
  it("a MERGED row (spec #1773) is never editable, not even with the override", () => {
    const merged = { merged_into_row: 7, qty_total: 3, qty_by_area: null };
    for (const node_type of ["Line Item", "Preamble", "Other"] as const) {
      expect(isRateEditableRow(prow({ ...merged, node_type }), false)).toBe(false);
      expect(isRateEditableRow(prow({ ...merged, node_type }), true)).toBe(false);
    }
  });
  it("merged_into_row 0 is not a merged row", () => {
    expect(isRateEditableRow(prow({ node_type: "Line Item", merged_into_row: 0 }), false)).toBe(true);
  });
});

// ── The MANDATORY formula gate composition (override can NOT bypass it) ────────────
// The grid's rate-cell render gate is `onSaveRate && formulasComplete && isRateDescriptor(d) &&
// isRateEditableRow(row, override)`. formulasComplete is a SEPARATE AND-term BEFORE
// isRateEditableRow; the override lives INSIDE isRateEditableRow, so it can NEVER reach past
// formulasComplete. The render isn't unit-testable in the node env, so this proves the boolean
// composition directly -- the load-bearing override-can't-bypass property.
describe("the mandatory formula gate composition (override cannot bypass)", () => {
  // The (formulasComplete-aware) editability term, mirroring the grid's render condition with the
  // descriptor/onSaveRate terms factored out (both already covered by other tests).
  const rateEditable = (row: PricedRow, override: boolean, formulasComplete: boolean) =>
    formulasComplete && isRateEditableRow(row, override);

  it("formulasComplete=false => NOT editable EVEN with override=true (any row type)", () => {
    const lineItem = prow({ node_type: "Line Item", qty_total: 220, qty_by_area: null });
    const other = prow({ node_type: "Other", qty_total: 99, qty_by_area: null });
    // override true would unlock the type/qty axis -- but formulasComplete=false gates it OUT.
    expect(rateEditable(lineItem, true, false)).toBe(false);
    expect(rateEditable(other, true, false)).toBe(false);
    expect(rateEditable(lineItem, false, false)).toBe(false);
  });

  it("formulasComplete=true => the asymmetric rules apply unchanged", () => {
    const lineItem = prow({ node_type: "Line Item", qty_total: 0, qty_by_area: null });
    const zeroPreamble = prow({ node_type: "Preamble", qty_total: 0, qty_by_area: null });
    expect(rateEditable(lineItem, false, true)).toBe(true); // Line Item always editable
    expect(rateEditable(zeroPreamble, false, true)).toBe(false); // zero-qty Preamble locked
    expect(rateEditable(zeroPreamble, true, true)).toBe(true); // override unlocks it (gate open)
  });
});

// ── Slice 4c: full-screen Esc-to-exit predicate ────────────────────────────────
describe("shouldExitFullscreenOnEsc", () => {
  // A minimal stand-in for an active element (only tagName is read).
  const el = (tag: string): Element => ({ tagName: tag }) as unknown as Element;

  it("Escape + not-defaultPrevented + non-input focus => exit", () => {
    expect(shouldExitFullscreenOnEsc({ key: "Escape", defaultPrevented: false }, null)).toBe(true);
    expect(shouldExitFullscreenOnEsc({ key: "Escape", defaultPrevented: false }, el("DIV"))).toBe(true);
    expect(shouldExitFullscreenOnEsc({ key: "Escape", defaultPrevented: false }, el("BUTTON"))).toBe(true);
  });

  it("defaultPrevented (a popover already handled the Esc) => no exit", () => {
    expect(shouldExitFullscreenOnEsc({ key: "Escape", defaultPrevented: true }, null)).toBe(false);
  });

  it("focus in an <input> / <textarea> (mid-edit) => no exit", () => {
    expect(shouldExitFullscreenOnEsc({ key: "Escape", defaultPrevented: false }, el("INPUT"))).toBe(false);
    expect(shouldExitFullscreenOnEsc({ key: "Escape", defaultPrevented: false }, el("TEXTAREA"))).toBe(false);
  });

  it("a non-Escape key => no exit (the listener ignores everything else)", () => {
    expect(shouldExitFullscreenOnEsc({ key: "Enter", defaultPrevented: false }, null)).toBe(false);
    expect(shouldExitFullscreenOnEsc({ key: "ArrowDown", defaultPrevented: false }, null)).toBe(false);
    expect(shouldExitFullscreenOnEsc({ key: "Escape ", defaultPrevented: false }, null)).toBe(false);
  });
});

// ── MC-5: description fan-out geometry (Option-1 freeze) ──────────────────────
describe("MC-5 description fan-out geometry", () => {
  const dcol = (col: string, label?: string): DescriptionColumn => {
    const l = label ?? col;
    return { col, label: l, headerText: l === col ? col : `${l} (${col})` };
  };
  const B = dcol("B", "Main Category");
  const C = dcol("C", "Sub Category");
  const D = dcol("D", "Item Spec");
  const eac = (cols: DescriptionColumn[], fan: boolean) => buildAnchorWidthKeys(cols, fan).length;

  describe("buildAnchorWidthKeys", () => {
    it("legacy (no parts) -> today's [a0..a4]; length === FIXED_ANCHOR_COUNT", () => {
      expect(buildAnchorWidthKeys([B], false)).toEqual(["a0", "a1", "a2", "a3", "a4"]);
      expect(buildAnchorWidthKeys([B], false).length).toBe(FIXED_ANCHOR_COUNT);
    });
    it("fan-out -> a0..a3 + one letter-keyed slot per description column", () => {
      expect(buildAnchorWidthKeys([B, C], true)).toEqual(["a0", "a1", "a2", "a3", "desc:B", "desc:C"]);
      expect(buildAnchorWidthKeys([B, C, D], true)).toEqual(["a0", "a1", "a2", "a3", "desc:B", "desc:C", "desc:D"]);
    });
  });

  describe("effective anchor count + descriptorColStart (= length, length+1)", () => {
    it("legacy = 5 / 6, byte-identical to the module consts", () => {
      expect(eac([B], false)).toBe(5);
      expect(eac([B], false)).toBe(FIXED_ANCHOR_COUNT);
      expect(eac([B], false) + 1).toBe(DESCRIPTOR_COL_START);
    });
    it("N=2 -> 6 anchors, descriptors start at 7; Category colIndex = 6", () => {
      expect(eac([B, C], true)).toBe(6);
      expect(eac([B, C], true) + 1).toBe(7);
    });
    it("N=3 -> 7 anchors, descriptors start at 8; Category colIndex = 7", () => {
      expect(eac([B, C, D], true)).toBe(7);
      expect(eac([B, C, D], true) + 1).toBe(8);
    });
  });

  describe("descriptionWidthSeeds (split the 280 budget)", () => {
    it("first 280, extras 160, keyed by desc:<letter>", () => {
      expect(descriptionWidthSeeds([B, C, D])).toEqual({ "desc:B": 280, "desc:C": 160, "desc:D": 160 });
    });
    it("the first column reuses the exact Description seed (280) the legacy a4 had", () => {
      expect(descriptionWidthSeeds([B])["desc:B"]).toBe(seedWidthPx("description"));
    });
  });

  describe("descriptionWidthKey", () => {
    it("keys a description column by Excel letter, distinct from descriptors' d:<col>", () => {
      expect(descriptionWidthKey("C")).toBe("desc:C");
      expect(descriptionWidthKey("C")).not.toBe(columnWidthKey("descriptor", "C"));
    });
  });

  describe("colIndexFromColKeyPure -- fan-out (N=2)", () => {
    const anchorKeys = buildAnchorWidthKeys([B, C], true); // [a0,a1,a2,a3,desc:B,desc:C]
    const dcs = anchorKeys.length + 1; // descriptorColStart = 7
    const descKeys = ["d:E", "d:F"];
    const rci = dcs + descKeys.length; // remarksColIndex = 9
    const resolve = (k: string | undefined) => colIndexFromColKeyPure(k, anchorKeys, descKeys, dcs, rci);

    it("resolves the fan-out description keys to their anchor colIndices (4, 5)", () => {
      expect(resolve("desc:B")).toBe(4);
      expect(resolve("desc:C")).toBe(5);
    });
    it("description colIndices are < descriptorColStart (read-only, excluded from the rate path)", () => {
      expect(resolve("desc:B")!).toBeLessThan(dcs);
      expect(resolve("desc:C")!).toBeLessThan(dcs);
    });
    it("resolves fixed anchors, descriptors past descriptorColStart, remarks, and null for unknown", () => {
      expect(resolve("a0")).toBe(0);
      expect(resolve("a3")).toBe(3);
      expect(resolve("d:E")).toBe(7);
      expect(resolve("d:F")).toBe(8);
      expect(resolve("remarks")).toBe(rci);
      expect(resolve("nope")).toBeNull();
      expect(resolve(undefined)).toBeNull();
    });
  });

  describe("colIndexFromColKeyPure -- legacy = exactly today", () => {
    const anchorKeys = buildAnchorWidthKeys([B], false); // [a0..a4]
    const dcs = anchorKeys.length + 1; // 6 === DESCRIPTOR_COL_START
    it("descriptorColStart === DESCRIPTOR_COL_START and a4 resolves to colIndex 4", () => {
      expect(dcs).toBe(DESCRIPTOR_COL_START);
      expect(colIndexFromColKeyPure("a4", anchorKeys, ["d:E"], dcs, 7)).toBe(4);
    });
  });
});

// ---------------------------------------------------------------------------------------------
// UI SLICE (U1) PINS -- the THREE existing view-filter clauses, asserted against the UNCHANGED
// code and proven green BEFORE the header filters are added as a FOURTH clause.
//
// `passesViewFilter` (SheetPricingPage) is a per-render closure and is not exported, so the pins
// bite on the EXPORTED predicates it composes plus a local reconstruction of the composition. The
// invariant U1 must not break: each axis is INDEPENDENT, they compose with AND, and an axis that
// is switched OFF is a pass-through (it must never mean "hide everything").
// ---------------------------------------------------------------------------------------------
describe("U1 pins -- the three existing view-filter clauses", () => {
  const ALL_ON = { showSpacers: true, showNotes: true, showSubtotals: true };
  const row = (nodeType: string, cls: string | null) =>
    ({ node_type: nodeType, effective_classification: cls, source_row_number: 1 }) as never;

  // Clause 3 -- row type.
  it("row-type: each toggle hides ONLY its own classification, and nothing else", () => {
    expect(classificationVisible("spacer", { ...ALL_ON, showSpacers: false })).toBe(false);
    expect(classificationVisible("note", { ...ALL_ON, showSpacers: false })).toBe(true);
    expect(classificationVisible("subtotal_marker", { ...ALL_ON, showSpacers: false })).toBe(true);
    expect(classificationVisible("line_item", { ...ALL_ON, showSpacers: false })).toBe(true);
  });

  it("row-type: ALL toggles on is a pass-through -- never hides anything", () => {
    for (const cls of ["spacer", "note", "subtotal_marker", "line_item", "preamble", null]) {
      expect(classificationVisible(cls, ALL_ON)).toBe(true);
    }
  });

  // Clause 2 -- check-category, via the ONE shared blank predicate.
  it("check-category: keys on the SHARED isMasterSetBlank predicate (eligible AND empty)", () => {
    expect(isMasterSetBlank(row("Line Item", null), undefined)).toBe(true);
    expect(isMasterSetBlank(row("Other", null), undefined)).toBe(false); // not eligible
    expect(
      isMasterSetBlank(row("Line Item", null), { effective_category_id: "wiring_cabling" } as never),
    ).toBe(false); // has a category
  });

  // The COMPOSITION itself: AND across axes, off = pass-through.
  it("composition: the three clauses AND together, and every axis OFF keeps every row", () => {
    const passes = (
      r: { node_type: string; effective_classification: string | null },
      opts: { showOnlyUnpriced: boolean; showNeedsReview: boolean; toggles: typeof ALL_ON },
      unpriced: boolean,
      cat: unknown,
    ) =>
      (!opts.showOnlyUnpriced || unpriced) &&
      (!opts.showNeedsReview || isMasterSetBlank(r as never, cat as never)) &&
      classificationVisible(r.effective_classification, opts.toggles);

    const r = { node_type: "Line Item", effective_classification: "line_item" };
    const allOff = { showOnlyUnpriced: false, showNeedsReview: false, toggles: ALL_ON };
    expect(passes(r, allOff, false, { effective_category_id: "x" })).toBe(true);
    // one axis on and failing -> excluded
    expect(passes(r, { ...allOff, showNeedsReview: true }, false, { effective_category_id: "x" })).toBe(false);
    // two axes on, both passing -> included
    expect(passes(r, { ...allOff, showOnlyUnpriced: true, showNeedsReview: true }, true, undefined)).toBe(true);
  });
});

// ── SELECTED-ROW runs: selection helpers + the confirmation copy ─────────────────────
//
// Plain-English coverage. toggleRowSelection is the ONE way a tick changes the selection, so it
// must be immutable (the grid derives per-row booleans from the reference). pruneSelectionToEligible
// is what keeps the confirmation's count honest after a re-classify drops a row out of the
// population -- the server REJECTS such a selection outright rather than narrowing it silently.
// suggestConfirmCopy is the wording itself: the whole-sheet branch MUST carry the overwrite warning,
// because that sentence is what a stray click needs to run into.

describe("toggleRowSelection (immutable, keyed by durable excel row)", () => {
  it("adds a row that is not selected", () => {
    const out = toggleRowSelection(new Set([16]), 41);
    expect([...out].sort((a, b) => a - b)).toEqual([16, 41]);
  });

  it("removes a row that is selected", () => {
    expect([...toggleRowSelection(new Set([16, 41]), 16)]).toEqual([41]);
  });

  it("NEVER mutates the input set (the grid compares references)", () => {
    const before = new Set([16]);
    const out = toggleRowSelection(before, 41);
    expect([...before]).toEqual([16]);
    expect(out).not.toBe(before);
  });

  it("round-trips: tick then untick returns an equivalent (not identical) empty set", () => {
    const once = toggleRowSelection(new Set<number>(), 28);
    expect([...toggleRowSelection(once, 28)]).toEqual([]);
  });
});

describe("pruneSelectionToEligible (drops ticks the run would reject)", () => {
  it("drops a row that is no longer eligible", () => {
    const out = pruneSelectionToEligible(new Set([16, 99]), new Set([16, 41]));
    expect([...out]).toEqual([16]);
  });

  it("returns the SAME reference when nothing was dropped (cannot churn the grid or loop)", () => {
    const sel = new Set([16, 41]);
    expect(pruneSelectionToEligible(sel, new Set([16, 41, 99]))).toBe(sel);
  });

  it("an empty eligible set drops everything", () => {
    expect([...pruneSelectionToEligible(new Set([16]), new Set<number>())]).toEqual([]);
  });

  it("an empty selection is returned as-is", () => {
    const sel = new Set<number>();
    expect(pruneSelectionToEligible(sel, new Set([16]))).toBe(sel);
  });
});

describe("suggestConfirmCopy (the confirmation before ANY AI call)", () => {
  it("SELECTED branch: names the count and promises the other rows are carried forward", () => {
    const c = suggestConfirmCopy(4, 94);
    expect(c.wholeSheet).toBe(false);
    expect(c.title).toBe("Suggest rates for 4 selected rows?");
    expect(c.body).toContain("carried forward unchanged");
    expect(c.confirmLabel).toBe("Run 4 rows");
    // NEGATIVE: a selected-row run has no overwrite consequence, so it must NOT warn about one
    expect(c.warning).toBe("");
  });

  it("SELECTED branch: singular wording for exactly one row", () => {
    const c = suggestConfirmCopy(1, 94);
    expect(c.title).toBe("Suggest rates for 1 selected row?");
    expect(c.confirmLabel).toBe("Run 1 row");
  });

  it("WHOLE-SHEET branch: names the row count AND carries the overwrite warning", () => {
    const c = suggestConfirmCopy(0, 94);
    expect(c.wholeSheet).toBe(true);
    expect(c.title).toBe("Re-extract the whole sheet (94 rows)?");
    expect(c.body).toContain("94 eligible rows");
    // THE product requirement: the sentence a stray click must run into
    expect(c.warning).toContain("OVERWRITES");
    expect(c.warning).toContain("already correct");
    // and it must point at the cheaper alternative
    expect(c.warning).toContain("tick them");
    expect(c.confirmLabel).toBe("Re-extract all 94 rows");
  });

  it("the two branches are distinguishable by `wholeSheet` alone (drives destructive styling)", () => {
    expect(suggestConfirmCopy(0, 10).wholeSheet).toBe(true);
    expect(suggestConfirmCopy(1, 10).wholeSheet).toBe(false);
  });
});

// SLICE SR-1 (owner 2026-11-17 13:09 + QR-1 "option a" + QR-2 "2a 3a"): a selected-row run reads ONLY the ticked rows,
// first run included; the 12e-5b "will also read" line (and its inflated count) is retired. Four cases + the info line
// + the read-again line. (Replaces the 12e-5b AC7 describe, which pinned the auto-add.)
describe("suggestConfirmCopy: SR-1 the four cases (selected / whole sheet x first run / later run)", () => {
  it("SELECTED, FIRST run (no run on the sheet): only the ticked rows are read; the rest get no suggestions; info line by category", () => {
    const c = suggestConfirmCopy(5, 120, ["Wiring & Cabling", "Wiring & Cabling", "Cable Tray"], null);
    expect(c.title).toBe("Suggest rates for 5 selected rows?");
    expect(c.body).toBe("Only the 5 rows you selected will be read. This sheet has no suggestions yet; the other 115 eligible rows will not be read and will have no suggestions.");
    expect(c.neverRead).toBe("Not in this run: 3 rows (by category: Wiring & Cabling 2, Cable Tray 1). Select them, or clear the selection to run the whole sheet.");
    expect(c.confirmLabel).toBe("Run 5 rows"); // the count is the ticked rows only - never inflated
    expect(c.warning).toBe("");
    expect(c.wholeSheet).toBe(false);
    expect("readAgain" in c).toBe(false);
  });
  it("SELECTED, LATER run (live run): carried-forward body; the info line only when the live run left rows unread", () => {
    const c = suggestConfirmCopy(5, 120, ["VRF", "VRF"], "live");
    expect(c.body).toBe("Only the 5 rows you selected will be read. Every other row keeps the attributes it already has -- they are carried forward unchanged.");
    expect(c.neverRead).toBe("2 rows on this sheet have not been read yet (by category: VRF 2). They are not in this run. Select them, or clear the selection to run the whole sheet.");
    expect(c.confirmLabel).toBe("Run 5 rows");
    expect(suggestConfirmCopy(1, 120, ["VRF"], "live").neverRead).toContain("1 row on this sheet has not been read yet");
    // NEGATIVE: nothing unread -> no info line at all
    expect("neverRead" in suggestConfirmCopy(5, 120, [], "live")).toBe(false);
  });
  it("SELECTED over a HALTED partial (QR-2 Q2 (a)): the later-run wording - the halted run's rows ARE carried, never 'no suggestions'", () => {
    const c = suggestConfirmCopy(3, 8, ["Lights", "Lights"], "partial");
    expect(c.body).toContain("carried forward unchanged");
    expect(c.body).not.toContain("will have no suggestions");
    expect(c.neverRead).toContain("2 rows on this sheet have not been read yet");
  });
  it("WHOLE SHEET, FIRST run (no live run): reads every row, NO overwrite warning, still the big destructive action", () => {
    for (const src of [null, "partial"] as const) {
      const c = suggestConfirmCopy(0, 120, ["X"], src);
      expect(c.title).toBe("Suggest rates for the whole sheet (120 rows)?");
      expect(c.body).toBe("No rows are selected, so all 120 eligible rows will be read. To read just a few, tick them in the Excel-row column first.");
      expect(c.warning).toBe("");
      expect(c.confirmLabel).toBe("Run all 120 rows");
      expect(c.wholeSheet).toBe(true);
      expect("readAgain" in c).toBe(false);
    }
  });
  it("WHOLE SHEET over a LIVE run: today's re-extract text + (QR-2 Q2 (a)) how many rows are read again", () => {
    const c = suggestConfirmCopy(0, 120, Array(80).fill("VRF"), "live");
    expect(c.title).toBe("Re-extract the whole sheet (120 rows)?");
    expect(c.warning).toContain("OVERWRITES");
    expect(c.readAgain).toBe("40 of these rows already have suggestions from an earlier run; they will be read again.");
    expect(suggestConfirmCopy(0, 2, ["VRF"], "live").readAgain).toBe("1 of these rows already has suggestions from an earlier run; it will be read again.");
    // NEGATIVE: a live run that read nothing on the sheet's current population -> no read-again line
    expect("readAgain" in suggestConfirmCopy(0, 3, ["a", "b", "c"], "live")).toBe(false);
  });
});

// ── SELROW filter: "show only ticked rows" ────────────────────────────────────────────
//
// Plain-English coverage. The toggle narrows the grid to the ticked rows so a selection can be
// checked before any spend. It READS the page's one selection set, so unticking while filtered
// drops the row immediately with no special case. OFF -- or nothing ticked -- is a PASS-THROUGH,
// never "hide everything": an empty grid with no explanation is the worse failure.

describe("passesTickedFilter (toggle, not a value list)", () => {
  const sel = new Set([16, 41]);

  it("OFF is a pass-through for every row", () => {
    expect(passesTickedFilter(false, sel, 16)).toBe(true);
    expect(passesTickedFilter(false, sel, 99)).toBe(true);
  });

  it("ON keeps ticked rows and drops the rest", () => {
    expect(passesTickedFilter(true, sel, 16)).toBe(true);
    expect(passesTickedFilter(true, sel, 41)).toBe(true);
    expect(passesTickedFilter(true, sel, 99)).toBe(false);
  });

  it("ON with an EMPTY selection is a PASS-THROUGH, never an empty grid", () => {
    // the accidental state: the user unticks the last row while the filter is on
    expect(passesTickedFilter(true, new Set<number>(), 16)).toBe(true);
    expect(passesTickedFilter(true, new Set<number>(), 99)).toBe(true);
  });

  it("UNTICKING WHILE FILTERED drops the row immediately (it reads the live set)", () => {
    const before = new Set([16, 41]);
    expect(passesTickedFilter(true, before, 16)).toBe(true);
    const after = toggleRowSelection(before, 16); // untick 16
    expect(passesTickedFilter(true, after, 16)).toBe(false);
    expect(passesTickedFilter(true, after, 41)).toBe(true);
  });

  it("composes as an AND clause: it only ever REMOVES rows, never adds one back", () => {
    const rows = [10, 16, 28, 41];
    const visible = rows.filter((r) => passesTickedFilter(true, sel, r));
    expect(visible).toEqual([16, 41]);
    const off = rows.filter((r) => passesTickedFilter(false, sel, r));
    expect(off).toEqual(rows);
  });
});

// ── BCS-S3a-fix: THE KEY-SPACE SEAM ─────────────────────────────────────────────
//
// ★ THIS IS THE TEST THAT WOULD HAVE CAUGHT THE S3a DEFECT, AND THE REASON IT EXISTS HERE.
//
// Two passing tests pinned two INCOMPATIBLE key spaces and never met:
//   * `groupDraftsByRow` keeps FULL `${row_index}:${field}` keys  (pinned above, still green);
//   * `mergeBcsRowValues` reads BARE `BcsRateField` keys          (pinned in bcsColumns.test.ts).
// Both were correct. Both stayed green. `PricingGrid` passed a full-key slice into the bare-key
// reader behind an `as` cast, every lookup missed, and the controlled cost <Input> reverted on
// every keystroke -- so the 1 s debounce could commit a number the user never typed.
//
// ⚠️ THE POINT OF THESE TESTS IS THAT THEY CROSS THE SEAM WITH A **REAL** `groupDraftsByRow`
// SLICE. A hand-written bare-key literal is exactly what let the defect through: it agrees with
// whichever side wrote it and can never disagree with the other. Do not "simplify" these to
// object literals.
describe("BCS draft key space -- where PricingGrid's drafts cross into bcsColumns", () => {
  const key = bcsCellKey(12, "supply_rate");

  it("THE REGRESSION: a REAL groupDraftsByRow slice reads through mergeBcsRowValues", () => {
    const slice = groupDraftsByRow({ [key]: "150" }, new Map()).get(12)!;
    const merged = mergeBcsRowValues(null, bcsDraftsForRow(12, slice));
    expect(merged.supply_rate).toBe("150"); // was `null` before the fix
  });

  it("THE NEGATIVE: the two key spaces genuinely do not overlap (why the cast was fatal)", () => {
    const slice = groupDraftsByRow({ [key]: "150" }, new Map()).get(12)!;
    expect(slice["supply_rate"]).toBeUndefined(); // the bare-key read the cast promised
    expect(slice[key]).toBe("150"); // the only key actually present
  });

  it("the draft WINS over the stored value -- what makes a keystroke visible at all", () => {
    const slice = groupDraftsByRow({ [key]: "150" }, new Map()).get(12)!;
    const merged = mergeBcsRowValues(
      { supply_rate: 99, install_rate: 7, combined_rate: 0 },
      bcsDraftsForRow(12, slice),
    );
    expect(merged.supply_rate).toBe("150"); // the draft
    expect(merged.install_rate).toBe("7"); // the untouched sibling, from storage
  });

  it("a partially-typed decimal survives the crossing (the box must not fight the user)", () => {
    const slice = groupDraftsByRow({ [bcsCellKey(4, "combined_rate")]: "12." }, new Map()).get(4)!;
    expect(mergeBcsRowValues(null, bcsDraftsForRow(4, slice)).combined_rate).toBe("12.");
  });

  it("an EMPTIED box crosses as \"\", not as absent -- \"\" saves as 0, absent keeps the old value", () => {
    const slice = groupDraftsByRow({ [key]: "" }, new Map()).get(12)!;
    expect(bcsDraftsForRow(12, slice).get("supply_rate")).toBe("");
    expect(mergeBcsRowValues({ supply_rate: 99 }, bcsDraftsForRow(12, slice)).supply_rate).toBe("");
  });

  it("reads only THIS row -- another row's drafts cannot leak into this row's merge", () => {
    const drafts = { [bcsCellKey(12, "supply_rate")]: "150", [bcsCellKey(13, "supply_rate")]: "999" };
    expect(bcsDraftsForRow(13, drafts).get("supply_rate")).toBe("999");
    // The whole map and one row's slice are interchangeable inputs -- both are full-key.
    const slice12 = groupDraftsByRow(drafts, new Map()).get(12)!;
    expect(bcsDraftsForRow(12, slice12)).toEqual(bcsDraftsForRow(12, drafts));
  });

  it("no drafts -> an EMPTY map, so mergeBcsRowValues falls through to stored / null", () => {
    expect(bcsDraftsForRow(12, {}).size).toBe(0);
    expect(mergeBcsRowValues(null, bcsDraftsForRow(12, {})).supply_rate).toBeNull();
    expect(mergeBcsRowValues({ supply_rate: 5 }, bcsDraftsForRow(12, {})).supply_rate).toBe("5");
  });

  it("a rate draft in the SAME row cannot be mistaken for a cost draft", () => {
    // cellKey is `${row_index}:${col}` -- the same shape, a different vocabulary. A rate draft
    // on column "E" must never resolve as a BCS field.
    const merged = mergeBcsRowValues(null, bcsDraftsForRow(12, { "12:E": "42" }));
    expect(merged.supply_rate).toBeNull();
    expect(merged.install_rate).toBeNull();
    expect(merged.combined_rate).toBeNull();
  });

  it("covers EVERY canonical stored field -- a fourth rate could not be dropped in translation", () => {
    const drafts: Record<string, string> = {};
    for (const f of BCS_RATE_FIELDS) drafts[bcsCellKey(12, f)] = "1";
    expect([...bcsDraftsForRow(12, drafts).keys()].sort()).toEqual([...BCS_RATE_FIELDS].sort());
  });
});

// ── BCS-S3b: THE FIGURE ON SCREEN ───────────────────────────────────────────────
//
// ⚠️ OWNER RULING, load-bearing. % Margin divides by the number the user can SEE. The Tendered
// Total Amount column exists to put that denominator on screen beside the margin, so the two
// must come from one decision -- and that decision was, until this slice, inline in the amount
// <td>'s render. `shownAmountValue` is that decision extracted whole: the amount cell and the
// Tendered sum now call the SAME function, so they cannot disagree about what the row charges.
//
// The reconciliation choice is the case that makes this real: on a diverging cell the screen
// shows the DOCUMENT amount by default, not the formula's. A denominator that quietly used the
// formula value there would produce a margin the sheet visibly contradicts.
describe("shownAmountValue -- the ONE 'what does this amount cell show?' decision", () => {
  it("shows the formula value when nothing diverges", () => {
    expect(shownAmountValue({ kind: "value", value: 1500 }, 1500, undefined)).toBe(1500);
  });

  // BCS-6a MOVED CHECK (owner R-BCS-158, 2026-11-27: "defaulyt case should be to keep the calculated
  // amount" -> "2 yes agree"). Until BCS-6a an unresolved divergence showed the DOCUMENT amount (1200).
  it("shows the CALCULATED amount on an unresolved divergence -- BCS-6a, owner R-BCS-158", () => {
    // The screen shows 1500 (qty x rate); the margin divides by the same 1500.
    expect(shownAmountValue({ kind: "value", value: 1500 }, 1200, undefined)).toBe(1500);
  });

  it("shows the DOCUMENT amount when the user chose keep_document", () => {
    expect(shownAmountValue({ kind: "value", value: 1500 }, 1200, "keep_document")).toBe(1200);
  });

  it("shows the FORMULA value when the user chose take_formula", () => {
    expect(shownAmountValue({ kind: "value", value: 1500 }, 1200, "take_formula")).toBe(1500);
  });

  it("shows the FORMULA value on a doc-0 cell, silently -- the DOC-0 amendment", () => {
    // We upload UNPRICED BoQs, so almost every committed amount is 0. resolveDivergence treats
    // that as an absent value, not a client-stated price of zero.
    expect(shownAmountValue({ kind: "value", value: 1500 }, 0, undefined)).toBe(1500);
  });

  it("shows the COMMITTED amount when no formula applies", () => {
    expect(shownAmountValue({ kind: "committed" }, 900, undefined)).toBe(900);
    expect(shownAmountValue({ kind: "committed" }, null, undefined)).toBeNull();
  });

  it("is BLANK when the cell is blank, for either reason", () => {
    // A cell that cannot resolve contributes NOTHING to the denominator -- it must never fall
    // back to the committed value, which is exactly the number the formula was overriding.
    expect(shownAmountValue({ kind: "blank", reason: "not_yet" }, 900, undefined)).toBeNull();
    expect(shownAmountValue({ kind: "blank", reason: "broken" }, 900, undefined)).toBeNull();
  });
});

// ── BCS-S3a-fix, defect 2: the batch (paste) draft lifecycle ────────────────────
describe("batchDraftsToDrop -- the two draft layers do NOT settle alike", () => {
  it("drops BOTH layers when the batch fulfils (the refetch landed)", () => {
    expect(batchDraftsToDrop("fulfilled")).toEqual({ rates: true, bcs: true });
  });

  it("KEEPS the cost drafts when the batch REJECTS -- the S3a defect", () => {
    expect(batchDraftsToDrop("rejected").bcs).toBe(false);
  });

  it("still drops the RATE drafts on a rejection (pre-S3a behaviour, deliberately unchanged)", () => {
    expect(batchDraftsToDrop("rejected").rates).toBe(true);
  });
});

// ══════════════════════════════════════════════════════════════════════════════════════════════
// SLICE 2 (2026-09-22, owner P-c): the PENDING MARK -- a row whose category's config declares
// `pending_label` shows it on every empty / zero rate cell until a non-zero rate is typed. A visible
// mark, not a submission block. The grid receives a per-row PRIMITIVE, never the map.
describe("SLICE 2 / the pending mark", () => {
  it("isPendingRateValue: empty, whitespace, null/undefined and any zero are pending", () => {
    // "0x" too: parseFloat reads the leading 0, so a typed "0x" is a zero as far as the mark is concerned
    for (const v of ["", "   ", null, undefined, "0", "0.0", "0.00", 0, "-0", " 0 ", "0x"]) expect(isPendingRateValue(v), String(v)).toBe(true);
  });
  it("⚠️ NEGATIVE: a non-zero value clears it; a non-numeric string is not pending", () => {
    for (const v of ["1", "0.5", "-3", 1490, "1e3", "abc", "x0"]) expect(isPendingRateValue(v), String(v)).toBe(false);
  });
  it("the shared empty map is one reference, and a row's pendingLabel flips the memo only when IT changes", () => {
    expect(EMPTY_PENDING_LABEL_MAP.size).toBe(0);
    const noop = () => {};
    const prev = {
      row: { row_index: 5, source_row_number: 50 }, rowIndex: 0, depth: 0, parentExcelRow: null, flags: undefined,
      rowDraftRates: {}, rowProposedRates: {}, activeColIndex: null, anyCellActive: false, openRemark: false,
      displayDescriptors: [], columnDescriptors: [], columnFormulas: [], override: false, formulasComplete: true,
      categoryGateOpen: true, colCount: 6, rowCount: 1, remarksColIndex: 5, pendingLabel: null,
      commitRate: noop, scheduleAutoSave: noop, onCellFocus: noop, registerCell: noop, focusCell: noop,
      setDraftRates: noop, setProposedRates: noop, setOpenRemark: noop,
    } as unknown as Parameters<typeof pricingRowPropsAreEqual>[0];
    expect(pricingRowPropsAreEqual(prev, { ...prev })).toBe(true);
    expect(pricingRowPropsAreEqual(prev, { ...prev, pendingLabel: "Waiting" })).toBe(false);
    expect(pricingRowPropsAreEqual({ ...prev, pendingLabel: "Waiting" }, { ...prev, pendingLabel: "Waiting" })).toBe(true);
  });
  it("(source) SLICE 3 (owner Q-c, inverting the slice-2 pin): ONLY the editable rate render draws the mark -- the read-only render never does, so a heading / preamble row shows nothing", () => {
    const src = readFileSync(join(__dirname, "PricingGrid.tsx"), "utf8");
    expect(src.match(/pendingRateMark\(pendingLabel, /g) ?? []).toHaveLength(1);
    expect(src).not.toContain("isRateDescriptor(d) ? pendingRateMark(pendingLabel, val");
    // the one call sits INSIDE the editable branch, i.e. behind the grid's own rate-editable condition
    const editableStart = src.indexOf("isRateEditableRow(row, override)\n        ) {");
    const amountStart = src.indexOf("// ── AMOUNT cell (F4)");
    const readOnlyStart = src.indexOf("// ── Default read-only cell");
    expect(editableStart).toBeGreaterThan(0);
    expect(src.indexOf("pendingRateMark(pendingLabel, value)")).toBeGreaterThan(editableStart);
    expect(src.indexOf("pendingRateMark(pendingLabel, value)")).toBeLessThan(amountStart);
    expect(src.slice(readOnlyStart)).not.toContain("pendingRateMark(");
    expect(src).toContain("if (!pendingLabel || !isPendingRateValue(value)) return null;");
    expect(src).toContain("prev.pendingLabel === next.pendingLabel &&");
    expect(src).toContain("pendingLabel={pendingLabelByCategory.get(categoriesByExcelRow.get(row.source_row_number)?.effective_category_id ?? \"\") ?? null}");
    expect(src).toContain("pendingLabelByCategory = EMPTY_PENDING_LABEL_MAP");
    // the page builds the map from the configs' pending_label and hands the SHARED empty when none
    const page = readFileSync(join(__dirname, "SheetPricingPage.tsx"), "utf8");
    expect(page).toContain("const label = cfg.pending_label;");
    expect(page).toContain("return m.size > 0 ? m : EMPTY_PENDING_LABEL_MAP;");
    expect(page).toContain("pendingLabelByCategory={pendingLabelByCategory}");
  });
});

// ── Spec #1773 / #1780: a merged row takes no category ──
describe("merged rows and the category blank rule", () => {
  const catWithId = (effective_category_id: string): SheetCategoryRow => ({
    excel_row: 0, rule_category_id: "", ai_category_id: "", final_category_id: "",
    routing: "Auto-accepted", routing_reason: "", human_category_id: "",
    effective_category_id,
  });
  type Row = Pick<PricedRow, "node_type" | "source_row_number" | "merged_into_row">;
  const r = (source_row_number: number, node_type: PricedRow["node_type"], merged_into_row = 0): Row =>
    ({ source_row_number, node_type, merged_into_row });

  it("a blank merged row of an item type is not blank: its top row carries the category", () => {
    expect(isMasterSetBlank(r(8, "Line Item", 7), undefined)).toBe(false);
    expect(isMasterSetBlank(r(10, "Preamble", 9), catWithId(""))).toBe(false);
  });

  it("the live count leaves merged rows out, so it matches the server's gate count", () => {
    // 7 categorised top | 8 merged into 7, blank | 9 blank top | 10 merged into 9, blank
    const rows = [r(7, "Line Item"), r(8, "Line Item", 7), r(9, "Line Item"), r(10, "Preamble", 9)];
    const cats = new Map([[7, catWithId("db_switchgear")]]);
    expect(countMasterSetBlankRows(rows, cats)).toBe(1);
  });

  it("the gate opens once every non-merged row is categorised", () => {
    const rows = [r(7, "Line Item"), r(8, "Line Item", 7)];
    expect(countMasterSetBlankRows(rows, new Map([[7, catWithId("db_switchgear")]]))).toBe(0);
  });

  it("the category picker is locked on a merged row, even one holding a category", () => {
    expect(isCategoryPickable(r(8, "Line Item", 7), undefined, true)).toBe(false);
    expect(isCategoryPickable(r(8, "Line Item", 7), catWithId("db_switchgear"), true)).toBe(false);
  });

  it("the picker on other rows is unchanged: a classified row, or an eligible row once run", () => {
    expect(isCategoryPickable(r(7, "Line Item"), catWithId("db_switchgear"), false)).toBe(true);
    expect(isCategoryPickable(r(9, "Line Item"), undefined, true)).toBe(true);
    expect(isCategoryPickable(r(9, "Line Item"), undefined, false)).toBe(false);
    expect(isCategoryPickable(r(5, "Other"), undefined, true)).toBe(false);
  });
});
