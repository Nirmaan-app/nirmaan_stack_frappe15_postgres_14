// PR #1803 x spec #1773 -- A MERGED ROW LEAVES EVERY BCS MARGIN FIGURE AND EVERY NOTE POINT.
// Spec #1773 (merged rows): a row below the top of a client's vertical merge takes no input and leaves every count. A merged
// row can still hold a dormant value: a rate or BCS cost stored before the row was known to be merged, which
// `mark_merged_rows_on_committed_sheets` and "Re-scan merges" keep until a person clears it. PR #1803's BCS-6a margins read
// the amount ON SCREEN and its note lists read the rates as the grid does, so each must leave a merged row out:
//   (-) the grid's % Margin and Tendered cells are blank on a merged row;
//   (-) the Summary panel and the BoQ summary leave its amount and its cost out;
//   (-) note point 3 ("left out") and point 4 ("rates appear incorrect") never list it;
//   (-) note point 5 (BoQ supply, no BCS supply) never lists it on a halves sheet with no Amount (Supply) column.
// The sheet is BOQ-26-00479's production snapshot reduced to numbers (bcs6a479.fixture.json, see bcs6aMargins.test.ts); its
// row 60 (qty 20, rates 120 + 25, BCS 85 + 10, amount on screen 2,900, cost 1,900) is marked merged into row 59.
import { describe, expect, it } from "vitest";
import FIX from "./bcs6a479.fixture.json";
import { computeBcsRowCells } from "./PricingGrid";
import { amountExceptions, rollupByParent } from "./pricingRollup";
import { sheetFigures } from "./BoqSummaryBlock";
import { bcsLiveRateKinds, bcsRowQuantity } from "./bcsColumns";
import { buildReconChoiceMap } from "./reconcile";
import { resolveDescriptorValue } from "./reviewRender";
import type { BcsRowRate, ColumnDescriptor, ColumnFormula, PricedRow, ReconciliationChoiceRef } from "./boqTypes";

const descriptors: ColumnDescriptor[] = FIX.column_descriptors.map((s) => {
  const [col, role, value_field] = s.split(":");
  return { col, role, value_field, value_key: null, rate_subkey: null, area: null, header_label: col } as ColumnDescriptor;
});
const formulas: ColumnFormula[] = FIX.column_formulas.map((f) =>
  ({ target_value_field: f.target_value_field, target_value_key: null, target_rate_subkey: null, formula: f.formula }) as unknown as ColumnFormula);
const recon: ReconciliationChoiceRef[] = FIX.reconciliation_choices.map((s) => {
  const [k, choice] = s.split("=");
  const [er, col] = k.split(":");
  return { excel_row: Number(er), col_letter: col, choice } as ReconciliationChoiceRef;
});
const plain: PricedRow[] = FIX.rows.map((r) => ({
  source_row_number: r.excel_row, row_index: r.row_index, node_type: "Line Item", effective_classification: "line_item",
  effective_parent_index: null, description: `row ${r.excel_row}`, qty_total: r.qty, rate_supply: r.rate_supply, rate_install: r.rate_install,
  amount_supply: r.amount_supply, amount_install: r.amount_install, amount_total: r.amount_total,
  priced_rate_supply: r.priced_rate_supply, priced_rate_install: r.priced_rate_install,
}) as unknown as PricedRow);
const MERGED_ER = 60;
const rows = plain.map((r) => (r.source_row_number === MERGED_ER ? ({ ...r, merged_into_row: 59 } as PricedRow) : r));
const mergedRow = rows.find((r) => r.source_row_number === MERGED_ER)!;
const bcsRates: BcsRowRate[] = FIX.rows.map((r) =>
  ({ excel_row: r.excel_row, supply_rate: r.bcs_supply, install_rate: r.bcs_install, combined_rate: r.bcs_combined || null, is_filled: 1 }) as unknown as BcsRowRate);
const ratesByExcelRow = new Map(bcsRates.map((r) => [r.excel_row, r]));
const kinds = bcsLiveRateKinds(descriptors);
const qtySource = FIX.bcs_state.bcs_qty_source, amountSource = FIX.bcs_state.bcs_amount_source;
// Row 60's own figures in the snapshot (bcs6aMargins.test.ts pins them): 2,900 on screen, 1,900 of cost.
const ROW60_AMOUNT = 2900, ROW60_COST = 1900;

describe("PR #1803 x #1773: the grid's BCS cells on a merged row", () => {
  it("(-) Tendered and % Margin are blank on a merged row with a dormant rate", () => {
    const c = computeBcsRowCells({
      row: mergedRow, bcsRow: ratesByExcelRow.get(MERGED_ER), rowBcsDrafts: {}, bcsKinds: kinds,
      bcsQty: bcsRowQuantity(qtySource, (e) => resolveDescriptorValue(mergedRow, e), descriptors), bcsAmountSource: amountSource,
      columnDescriptors: descriptors, columnFormulas: formulas, rowDraftRates: {}, reconChoiceMap: buildReconChoiceMap(recon),
    });
    expect(c.amountCell.kind).toBe("blank");
    expect(c.marginCell.kind).toBe("blank");
  });
});

describe("PR #1803 x #1773: the Summary panel and the BoQ summary", () => {
  it("(-) the Summary panel leaves the merged row's amount and cost out", () => {
    const res = rollupByParent(rows, descriptors, formulas, recon, { ratesByExcelRow, kinds, qtySource, amountSource });
    expect(res.bcs!.grand.tendered).toBe(FIX.expected.summary_amount - ROW60_AMOUNT);
    expect(res.bcs!.grand.cost).toBe(FIX.expected.summary_cost - ROW60_COST);
  });

  it("(-) the BoQ summary's line leaves it out of the BoQ amount and of point 3, though its stored cost reaches the block", () => {
    const f = sheetFigures({ rows, descriptors, formulas, recon, bcsOn: true, qtySource, amountSource, rates: bcsRates });
    expect(f.boqAmount).toBe(FIX.expected.summary_amount - ROW60_AMOUNT);
    expect(f.exceptions!.leftOut).not.toContain(MERGED_ER);
    expect(f.exceptions!.keptDocument).not.toContain(MERGED_ER);
    expect(f.exceptions!.fileRate).not.toContain(MERGED_ER);
  });

  it("(-) point 3: a merged row with no rate anywhere but a dormant BCS cost is not 'left out' -- it never counted", () => {
    const bare = { ...mergedRow, rate_supply: 0, rate_install: 0, priced_rate_supply: false, priced_rate_install: false,
      amount_supply: 0, amount_install: 0, amount_total: 0 } as PricedRow;
    const sheet = rows.map((r) => (r.source_row_number === MERGED_ER ? bare : r));
    const ex = amountExceptions(sheet, descriptors, formulas, recon, new Set([MERGED_ER]));
    expect(ex.leftOut).not.toContain(MERGED_ER);
  });
});

describe("PR #1803 x #1773: note point 4 ('rates appear incorrect')", () => {
  const d = (col: string, vf: string) => ({ col, role: vf, value_field: vf, value_key: null, rate_subkey: null, area: null, header_label: col }) as ColumnDescriptor;
  const descs = [d("D", "qty_total"), d("E", "rate_supply"), d("F", "rate_install"), d("I", "amount_total")];
  const row = (er: number, extra: object) => ({ source_row_number: er, row_index: er, node_type: "Line Item",
    effective_classification: "line_item", effective_parent_index: null, description: `item ${er}`, ...extra }) as unknown as PricedRow;
  // A rate with no quantity (rule 1) and an install rate far above supply (rule 2), each once on a plain row and once merged.
  const sheet = [
    row(10, { qty_total: 0, rate_supply: 500, priced_rate_supply: true }),
    row(11, { qty_total: 0, rate_supply: 500, priced_rate_supply: true, merged_into_row: 10 }),
    row(20, { qty_total: 2, rate_supply: 100, rate_install: 900, priced_rate_supply: true, priced_rate_install: true }),
    row(21, { qty_total: 2, rate_supply: 100, rate_install: 900, priced_rate_supply: true, priced_rate_install: true, merged_into_row: 20 }),
  ];

  it("(+) the plain rows are listed; (-) the merged rows are not", () => {
    expect(amountExceptions(sheet, descs).suspect).toEqual([10, 20]);
  });
});

describe("PR #1803 x #1773: note point 5 on a halves sheet with no Amount (Supply) column", () => {
  const d = (col: string, vf: string) => ({ col, role: vf, value_field: vf, value_key: null, rate_subkey: null, area: null, header_label: col }) as ColumnDescriptor;
  const descs = [d("D", "qty_total"), d("E", "rate_supply"), d("F", "rate_install"), d("I", "amount_total")];
  const row = (er: number, extra: object) => ({ source_row_number: er, row_index: er, node_type: "Line Item",
    effective_classification: "line_item", effective_parent_index: null, description: `item ${er}`, ...extra }) as unknown as PricedRow;
  // Both rows: qty 2 x supply 100 on screen, no BCS supply. Row 31 is merged into row 30.
  const sheet = [
    row(30, { qty_total: 2, rate_supply: 100, rate_install: 10, priced_rate_supply: true, priced_rate_install: true }),
    row(31, { qty_total: 2, rate_supply: 100, rate_install: 10, priced_rate_supply: true, priced_rate_install: true, merged_into_row: 30 }),
  ];
  const rates = [30, 31].map((er) => ({ excel_row: er, supply_rate: 0, install_rate: 5, combined_rate: null, is_filled: 1 }) as unknown as BcsRowRate);

  it("(+) the plain row is listed; (-) the merged row is not", () => {
    const f = sheetFigures({ rows: sheet, descriptors: descs, formulas: [], recon: [], bcsOn: true, qtySource: null, amountSource: null, rates });
    expect(f.point5).toEqual([30]);
  });
});
