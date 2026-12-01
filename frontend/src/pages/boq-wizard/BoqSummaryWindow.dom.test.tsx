// @vitest-environment jsdom
//
// TB-1 B2 -- THE BoQ SUMMARY WINDOW on the tendering page (owner 29 Nov 13:38; 19:29 "1a" / "2 a" / "3a"; R2, R7, R8).
//   (+) the window shows the SAME block (title, table, Area / ticks) inside the floating window
//   (+) the CURRENT sheet's line is taken from the page's own reads: the block makes NO read of that sheet, and its figures
//       equal the hub block's figures for the same reads (the hub reads the sheet itself)
//   (+) after a saved rate (the page's rows refetched) the live line moves; (-) the other sheets are NOT read again
//   (+) "Refresh" reads the other sheets (never the current one) and the summary's inputs again
//   (+) the block's only write is still save_boq_summary_inputs (a tick saves through it, nothing else is posted)
//   (-) a non-cost user: nothing renders in the window and no cost read fires
//   (+) the hub's block (no `live`) still reads every sheet itself, as before
//   K3 (owner 23:55): (+) the window shows no Fold / Open button and the body; (-) the hub keeps Fold and it still folds
//   liveSheetFigures (pure): = sheetFigures over the same reads; (-) null until the reads it needs have landed
import { createRoot, type Root } from "react-dom/client";
import { act } from "react-dom/test-utils";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { BoqSummaryResponse } from "./BoqSummaryBlock";
import type { GetBcsStateResponse, GetPricedRowsResponse, GetSheetBcsRatesResponse } from "./boqTypes";

const h = vi.hoisted(() => ({
  role: "Nirmaan Admin Profile",
  summary: null as unknown,
  calls: [] as { method: string; key: unknown }[],
  call: { get: vi.fn() },
  save: vi.fn(),
  mutate: vi.fn(),
}));
vi.mock("@/hooks/useUserData", () => ({ useUserData: () => ({ role: h.role, user_id: "someone@example.invalid" }) }));
vi.mock("@/lib/frappe", async () => {
  const { createContext } = await import("react");
  return {
    FrappeContext: createContext({ call: h.call }),
    useFrappeGetCall: (method: string, _args: unknown, key: unknown) => {
      h.calls.push({ method, key });
      return { data: key === null ? undefined : { message: h.summary }, mutate: h.mutate };
    },
    useFrappePostCall: () => ({ call: h.save }),
  };
});
import { BoqSummaryBlock, sheetFigures } from "./BoqSummaryBlock";
import { BoqSummaryWindow, liveSheetFigures } from "./BoqSummaryWindow";

(globalThis as unknown as { IS_REACT_ACT_ENVIRONMENT: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
const d = (col: string, vf: string) => ({ col, role: vf, area: null, value_field: vf, value_key: null, rate_subkey: null });
const DESCS = [d("D", "qty_total"), d("E", "rate_supply"), d("F", "rate_install"), d("G", "amount_supply"), d("H", "amount_install")];
/** One line item per sheet: qty, supply rate, install rate, stored BCS supply / install. */
const SHEETS: Record<string, [number, number, number, number, number]> = { A: [10, 100, 20, 70, 5], B: [5, 200, 0, 150, 0], C: [2, 500, 100, 300, 50] };
const priced = (name: string, supply = SHEETS[name][1]): GetPricedRowsResponse => {
  const [qty, , i] = SHEETS[name];
  return { commit_version: 1, column_descriptors: DESCS, column_formulas: [], reconciliation_choices: [],
    rows: [{ row_index: 0, effective_parent_index: null, effective_classification: "line_item", description: "item", source_row_number: 5,
      qty_total: qty, rate_supply: supply, rate_install: i, priced_rate_supply: supply !== 0, priced_rate_install: i !== 0, node_type: "Line Item" }],
  } as unknown as GetPricedRowsResponse;
};
const state = { is_ready: true, bcs_qty_source: null, bcs_amount_source: null } as unknown as GetBcsStateResponse;
const rates = (name: string) => ({ rows: [{ excel_row: 5, supply_rate: SHEETS[name][3], install_rate: SHEETS[name][4], combined_rate: 0 }] }) as unknown as GetSheetBcsRatesResponse;
function fakeServer(method: string, args: { sheet_name: string }) {
  if (method.endsWith("get_priced_rows")) return { message: priced(args.sheet_name) };
  if (method.endsWith("get_bcs_state")) return { message: state };
  return { message: rates(args.sheet_name) };
}
function summary(): BoqSummaryResponse {
  const names = ["A", "B", "C"];
  return { boq: "BOQ-X", has_record: true, area_sqft: 5, covered_sheets: [], carpet_area: null, rates: { install_per_sqft: 42, tray_cutting: 200 },
    sheets: names.map((n, k) => ({ sheet_name: n, sheet_order: k + 1, committed_version: 1, ticked: false })), ticked: [],
    floor: { caught: [], mentioned: [], no_reading_rows: 0, metres: 0, system_amount: null },
    installation: { area_part_system: null, area_part: null, area_part_changed: false, floor_part_system: null, floor_part: null,
      floor_part_changed: false, total: null } };
}

let root: Root | null = null;
let host: HTMLDivElement | null = null;
const tick = async () => { for (let k = 0; k < 20; k++) await act(() => new Promise((r) => setTimeout(r, 5))); };
async function mount(el: JSX.Element, s: BoqSummaryResponse = summary()) {
  h.summary = s;
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
  await act(async () => root!.render(el));
  await tick();
}
const rerender = async (el: JSX.Element) => { await act(async () => root!.render(el)); await tick(); };
const sheetReads = () => h.call.get.mock.calls.map((c) => `${String(c[0]).split(".").pop()}:${(c[1] as { sheet_name: string }).sheet_name}`);
const line = (name: string) => [...document.body.querySelectorAll("tr")].find((tr) => tr.textContent?.startsWith(name))!;
const cellsOf = (name: string) => [...line(name).querySelectorAll("td")].map((td) => td.textContent);
const onClose = () => {};
const Win = (p: { a?: GetPricedRowsResponse } = {}) => (
  <BoqSummaryWindow boqId="BOQ-X" sheetName="A" priced={p.a ?? A0} bcsState={state} bcsRates={RA} onClose={onClose} />
);
const A0 = priced("A");
const RA = rates("A");

beforeEach(() => {
  h.role = "Nirmaan Admin Profile"; h.calls = []; h.call.get.mockReset(); h.save.mockReset(); h.mutate.mockReset();
  h.call.get.mockImplementation((m: string, a: { sheet_name: string }) => Promise.resolve(fakeServer(m, a)));
  h.save.mockResolvedValue({ message: summary() });
});
afterEach(() => { act(() => root?.unmount()); host?.remove(); root = null; host = null; document.body.innerHTML = ""; });

describe("TB-1 the BoQ summary window", () => {
  it("(+) the SAME block in the floating window; (+) the current sheet is NOT read again, the others are", async () => {
    await mount(<Win />);
    const w = document.body.querySelector('[data-testid="boq-summary-window"]')!;
    expect(w.getAttribute("aria-label")).toBe("BoQ summary");
    expect(w.querySelector("section[aria-label='BoQ summary']")?.textContent).toContain("BoQ summary · our cost and margin");
    expect(w.querySelector("input[aria-label='Area in sq ft']")).not.toBeNull();
    expect(sheetReads().filter((s) => s.endsWith(":A"))).toEqual([]);
    expect(sheetReads()).toEqual(["get_priced_rows:B", "get_bcs_state:B", "get_sheet_bcs_rates:B",
      "get_priced_rows:C", "get_bcs_state:C", "get_sheet_bcs_rates:C"]);
  });

  it("(+) the live line equals the hub block's line for the same reads", async () => {
    await mount(<BoqSummaryBlock boqId="BOQ-X" />);
    const hub = { A: cellsOf("A"), B: cellsOf("B"), total: cellsOf("BoQ total") };
    act(() => root?.unmount()); host?.remove(); document.body.innerHTML = "";
    h.call.get.mockClear();
    await mount(<Win />);
    expect(cellsOf("A")).toEqual(hub.A);
    expect(cellsOf("B")).toEqual(hub.B);
    expect(cellsOf("BoQ total")).toEqual(hub.total);
    expect(hub.A[1]).toBe("1,200"); // 10 x 100 + 10 x 20: a real figure, not a blank
  });

  it("(+) after a saved rate the live line moves; (-) the other sheets are not read again", async () => {
    await mount(<Win />);
    expect(cellsOf("A")[1]).toBe("1,200");
    const before = h.call.get.mock.calls.length;
    await rerender(<Win a={priced("A", 150)} />); // the page refetched its rows after a save: 10 x 150 + 10 x 20
    expect(cellsOf("A")[1]).toBe("1,700");
    expect(h.call.get.mock.calls.length).toBe(before);
  });

  it("(+) Refresh reads the other sheets (never the current one) and the summary's inputs again", async () => {
    await mount(<Win />);
    h.call.get.mockClear();
    const refresh = [...document.body.querySelectorAll("button")].find((b) => b.textContent?.trim() === "Refresh")!;
    await act(async () => { refresh.dispatchEvent(new MouseEvent("click", { bubbles: true })); });
    await tick();
    expect(h.mutate).toHaveBeenCalled();
    expect(sheetReads()).toEqual(["get_priced_rows:B", "get_bcs_state:B", "get_sheet_bcs_rates:B",
      "get_priced_rows:C", "get_bcs_state:C", "get_sheet_bcs_rates:C"]);
  });

  it("(+) the block's only write is still save_boq_summary_inputs", async () => {
    await mount(<Win />);
    const tick1 = [...document.body.querySelectorAll("label")].find((l) => l.textContent?.trim() === "B")!.querySelector("input")!;
    await act(async () => { tick1.click(); });
    expect(h.save).toHaveBeenCalledTimes(1);
    expect(h.save.mock.calls[0][0]).toEqual({ boq: "BOQ-X", covered_sheets: JSON.stringify(["B"]) });
  });

  it("(-) a non-cost user: nothing renders in the window and no cost read fires", async () => {
    h.role = "Nirmaan PMO Executive Profile";
    await mount(<Win />);
    expect(document.body.querySelector("section[aria-label='BoQ summary']")).toBeNull();
    expect(h.calls.every((c) => c.key === null)).toBe(true);
    expect(h.call.get).not.toHaveBeenCalled();
  });

  it("(+) the hub's block (no `live`) still reads every sheet itself", async () => {
    await mount(<BoqSummaryBlock boqId="BOQ-X" />);
    expect(sheetReads().filter((s) => s.startsWith("get_priced_rows"))).toEqual(["get_priced_rows:A", "get_priced_rows:B", "get_priced_rows:C"]);
  });

  // TB-1 K3 (owner 23:55, verbatim "remove fold button from modal but keep it on th ehub").
  const foldButtons = () => [...document.body.querySelectorAll("section[aria-label='BoQ summary'] button")]
    .filter((b) => ["Fold", "Open"].includes(b.textContent?.trim() ?? ""));
  it("(+) the window: NO Fold / Open button, and the block's body is shown", async () => {
    await mount(<Win />);
    expect(document.body.querySelector("section[aria-label='BoQ summary']")).not.toBeNull();
    expect(foldButtons()).toEqual([]);
    expect(document.body.querySelector("input[aria-label='Area in sq ft']")).not.toBeNull();
    expect(cellsOf("A")[1]).toBe("1,200");
    act(() => root?.unmount()); host?.remove(); document.body.innerHTML = "";
    // no committed sheet: the hub opens folded by default, the window never folds (a fresh mount: the window is memo'd)
    await mount(<Win />, { ...summary(), sheets: [] });
    expect(document.body.querySelector("section[aria-label='BoQ summary']")).not.toBeNull();
    expect(foldButtons()).toEqual([]);
    expect(document.body.querySelector("input[aria-label='Area in sq ft']")).not.toBeNull();
  });

  it("(-) the hub with no committed sheet still opens folded (today's default)", async () => {
    await mount(<BoqSummaryBlock boqId="BOQ-X" />, { ...summary(), sheets: [] });
    expect(document.body.querySelector("section[aria-label='BoQ summary']")).not.toBeNull();
    expect(foldButtons().map((b) => b.textContent?.trim())).toEqual(["Open"]);
    expect(document.body.querySelector("input[aria-label='Area in sq ft']")).toBeNull();
  });

  it("(-) the hub keeps its Fold button, and it still folds and opens the body", async () => {
    await mount(<BoqSummaryBlock boqId="BOQ-X" />);
    expect(foldButtons().map((b) => b.textContent?.trim())).toEqual(["Fold"]);
    await act(async () => { (foldButtons()[0] as HTMLButtonElement).click(); });
    expect(document.body.querySelector("input[aria-label='Area in sq ft']")).toBeNull();
    expect(foldButtons().map((b) => b.textContent?.trim())).toEqual(["Open"]);
    await act(async () => { (foldButtons()[0] as HTMLButtonElement).click(); });
    expect(document.body.querySelector("input[aria-label='Area in sq ft']")).not.toBeNull();
  });
});

describe("liveSheetFigures (pure)", () => {
  it("(+) = sheetFigures over the same reads (the block's own per-sheet call)", () => {
    expect(liveSheetFigures(A0, state, RA)).toEqual(sheetFigures({ rows: A0.rows, descriptors: DESCS, formulas: [], recon: [], bcsOn: true,
      qtySource: null, amountSource: null, rates: RA.rows }));
  });
  it("(-) null until the rows land; null while the cost side is on and its rows have not landed; BCS off needs no cost rows", () => {
    expect(liveSheetFigures(undefined, state, RA)).toBeNull();
    expect(liveSheetFigures(A0, state, undefined)).toBeNull();
    const off = liveSheetFigures(A0, { ...state, is_ready: false } as GetBcsStateResponse, undefined);
    expect(off?.boqAmount).toBe(1200);
    expect(off?.bcsSupply).toBeNull();
  });
});
