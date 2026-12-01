// @vitest-environment jsdom
//
// PR #1803 x spec #1773 -- THE TOOLTIP OF A BCS COST CELL THAT CANNOT BE TYPED IN (the one conflict of logic in PricingGrid.tsx).
//   PR (BCS-FX): an Electrical row's empty installation cell says it is entered on the BoQ summary, also when the box is shut.
//   #1773 (#1781): a merged row's BCS cells are shut and say which row to change instead.
//   (+) a plain Electrical row, read-only: its empty installation cell's title is BCS_INSTALL_ON_SUMMARY;
//   (+) a merged Electrical row: every BCS cell's title is the merged-row lock (it wins over "on the BoQ summary");
//   (+) a merged row on a grid that may save cost: still shut (no input), with the same lock title.
import { createRoot, type Root } from "react-dom/client";
import { act } from "react-dom/test-utils";
import { afterEach, describe, expect, it } from "vitest";

import { PricingGrid, BCS_INSTALL_ON_SUMMARY } from "./PricingGrid";
import { mergedRowInputLockText } from "./mergedRows";
import type { ColumnDescriptor, PricedRow } from "./boqTypes";

(globalThis as unknown as { IS_REACT_ACT_ENVIRONMENT: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
class StubResizeObserver { observe() { /* no layout */ } unobserve() { /* no layout */ } disconnect() { /* no layout */ } }
if (!(globalThis as unknown as { ResizeObserver?: unknown }).ResizeObserver) {
  (globalThis as unknown as { ResizeObserver: unknown }).ResizeObserver = StubResizeObserver;
}
if (!Element.prototype.scrollIntoView) Element.prototype.scrollIntoView = () => { /* no layout */ };

let root: Root | null = null;
let host: HTMLDivElement | null = null;
afterEach(() => { act(() => root?.unmount()); host?.remove(); root = null; host = null; });

const row = (er: number, idx: number, merged: number | null) => ({
  name: `n${er}`, boq: "B", sheet_name: "S", source_row_number: er, row_index: idx, classification: "Line Item", level: 1,
  parent_index: null, path: null, attached_to_index: null, attached_notes: null, promoted_from_line_item: 0, preamble_level_override: null,
  preamble_candidate_score: null, preamble_candidate_signals: null, needs_classification_review: 0, review_reason: null, sl_no_value: `${idx}`,
  description: `Made-up socket ${er}`, description_parts_raw: null, unit: "Nos", make_model: null, is_rate_only: 0, is_synthetic: 0,
  qty_total: merged ? null : 2, qty_by_area: null, rate_supply: null, rate_install: null, node_type: "Line Item", merged_into_row: merged,
}) as unknown as PricedRow;
const SUPPLY: ColumnDescriptor = { col: "F", role: "Rate (Supply)", area: null, value_field: "rate_supply", value_key: null, rate_subkey: null };
const PLAIN = row(40, 0, null);
const MERGED = row(41, 1, 40);

function mount(canSave: boolean) {
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
  act(() => root!.render(
    <PricingGrid
      rows={[PLAIN, MERGED]}
      columnDescriptors={[SUPPLY]}
      onSaveRate={() => Promise.resolve()}
      bcsKinds={["supply", "install"]}
      onSaveBcsRates={canSave ? () => Promise.resolve() : undefined}
      bcsInstallOnSummaryRows={new Set([40, 41])}
    />,
  ));
}
const bcsCells = (er: number) =>
  [...host!.querySelectorAll(`tr`)].filter((tr) => tr.textContent?.includes(`Made-up socket ${er}`))
    .flatMap((tr) => [...tr.querySelectorAll("td[data-colkey='bcs:supply'], td[data-colkey='bcs:install']")]) as HTMLTableCellElement[];

describe("PR #1803 x #1773: the BCS cost cell's title", () => {
  it("(+) read-only grid: a plain Electrical row's empty installation cell says it is on the BoQ summary", () => {
    mount(false);
    const cells = bcsCells(40);
    expect(cells.length).toBe(2);
    expect(cells.map((c) => c.getAttribute("title"))).toContain(BCS_INSTALL_ON_SUMMARY);
  });

  it("(+) read-only grid: a merged row's BCS cells carry the merged-row lock, not the BoQ summary hint", () => {
    mount(false);
    const cells = bcsCells(41);
    expect(cells.length).toBe(2);
    for (const c of cells) expect(c.getAttribute("title")).toBe(mergedRowInputLockText(MERGED));
  });

  it("(+) a grid that may save cost: a merged row's BCS cells are still shut, with the lock title", () => {
    mount(true);
    const cells = bcsCells(41);
    expect(cells.length).toBe(2);
    for (const c of cells) {
      expect(c.querySelector("input")).toBeNull();
      expect(c.getAttribute("title")).toBe(mergedRowInputLockText(MERGED));
    }
  });
});
