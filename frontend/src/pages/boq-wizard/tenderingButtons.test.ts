// TB-1 B4 -- THE TENDERING PAGE'S ACTION ROW (owner 19:56 R3; 20:00 / 20:02 R4; TB1-1 (a) 20:40; 19:29 "4 a" R5).
// The page (SheetPricingPage.tsx, ~5,800 lines, the whole SDK) cannot be mounted in jsdom here, so its action row is pinned from
// its source, as bcs3Access.test.ts pins its gates; the row's real width at 1366 / 1280 is the browser cert's (C1).
//   (+) "Sheet summary" (renamed) still toggles today's strip (setSummaryOpen); "Summary" alone is gone from the row
//   (+) "BoQ summary" and "Calculator" sit right after it, inside ONE gate = canSeeBcsCost (Admin + Estimates), named apart
//       from the BCS switch's gate; (-) for anyone else the gate is false (canSeeBcsCost) and nothing of either renders
//   (+) R4 step 3 (TB1-1 (a)): Full screen, Lock, Freeze columns, Save now are icons only, each with its name as aria-label AND
//       as the start of its hover title (both states for the toggles); (-) none shows its old words as text
//   (+) R4 step 2: "Fast render" is a switch (role="switch", aria-checked) on the same state, still reading "Fast render"
//   (+) R4 step 1: the row's buttons are compact (px-2 / gap-1) - text size untouched
//   (+) R8: NO new PricingGrid prop (the memo shield): the grid's props are exactly the 64 of 87692f841
//   (+) the windows mount only while open and get the page's own reads (no second load) and stable closers
import fs from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { canSeeBcsCost } from "./boqAccess";

const page = fs.readFileSync(path.join(__dirname, "SheetPricingPage.tsx"), "utf-8");
const rowStart = page.indexOf("{/* Row 2: action buttons.");
const rowEnd = page.indexOf("{/* ── Lock banners");
const row = page.slice(rowStart, rowEnd);
/** The JSX text children of the row (what a user reads), comments dropped. */
const visibleText = row.replace(/\{\/\*[\s\S]*?\*\/\}/g, "").replace(/\/\/.*$/gm, "");

describe("TB-1 the action row", () => {
  it("finds the row", () => {
    expect(rowStart).toBeGreaterThan(0);
    expect(rowEnd).toBeGreaterThan(rowStart);
  });

  it("(+) 'Sheet summary' toggles today's strip; (-) the bare 'Summary' label is gone", () => {
    const i = visibleText.indexOf("Sheet summary");
    expect(i).toBeGreaterThan(0);
    const btn = visibleText.slice(visibleText.lastIndexOf("<Button", i), i);
    expect(btn).toContain("onClick={() => setSummaryOpen((o) => !o)}");
    expect(visibleText).not.toMatch(/\n\s*Summary\n/);
  });

  it("(+) 'BoQ summary' and 'Calculator' come right after it, inside one gate = canSeeBcsCost", () => {
    const s = visibleText.indexOf("Sheet summary");
    const gate = visibleText.indexOf("{canUseTenderingTools && (", s);
    const boq = visibleText.indexOf("{BOQ_SUMMARY_WINDOW_TITLE}", s);
    const calc = visibleText.indexOf("{CALCULATOR_WINDOW_TITLE}", s);
    const review = visibleText.indexOf("Review{", s);
    expect(s < gate && gate < boq && boq < calc && calc < review).toBe(true);
    expect(page).toContain("const canUseTenderingTools = showBcsCost;");
    expect(page).toContain("const showBcsCost = canSeeBcsCost(bcsViewerRole, bcsViewer);");
    // the BCS switch's own gate is still the FIRST `{showBcsCost && (` (bcs3Access.test.ts reads it)
    expect(page.indexOf("onClick={handleBcsButtonClick}") - page.indexOf("{showBcsCost && (")).toBeLessThan(400);
  });

  it("(+) Admin / Estimates / Administrator pass the gate; (-) PMO, procurement, Billing, Project Lead and loading do not", () => {
    expect(canSeeBcsCost("Nirmaan Admin Profile", "a@x")).toBe(true);
    expect(canSeeBcsCost("Nirmaan Estimates Executive Profile", "e@x")).toBe(true);
    expect(canSeeBcsCost(undefined, "Administrator")).toBe(true);
    for (const r of ["Nirmaan PMO Executive Profile", "Nirmaan Procurement Executive Profile", "Nirmaan Billing Executive Profile",
      "Nirmaan Project Lead Profile", "Loading", "Error", ""]) expect(canSeeBcsCost(r, "u@x"), r).toBe(false);
  });

  it("(+) Full screen / Lock / Freeze columns / Save now: icons only, each named by aria-label and its hover title", () => {
    const named: Array<[string, string, string]> = [
      ['aria-label={expanded ? "Exit full screen" : "Full screen"}', '"Exit full screen (Esc)"', '"Full screen - expand'],
      ['aria-label={isLocked ? "Unlock" : "Lock"}', '"Unlock - this sheet', '"Lock - lock this sheet'],
      ['aria-label={frozen ? "Unfreeze" : "Freeze columns"}', '"Unfreeze -- let', '"Freeze columns -- freeze'],
      ['aria-label="Save now"', 'title="Save now - flush', 'title="Save now - flush'],
    ];
    for (const [aria, t1, t2] of named) {
      expect(row, aria).toContain(aria);
      expect(row, t1).toContain(t1);
      expect(row, t2).toContain(t2);
    }
    // (-) the old words are no longer button text
    for (const old of ['{expanded ? "Exit full screen" : "Full screen"}\n', '{isLocked ? "Unlock" : "Lock"}\n',
      '{frozen ? "Unfreeze" : "Freeze columns"}\n']) expect(visibleText.includes(`            ${old}`), old).toBe(false);
    expect(visibleText).not.toMatch(/<Save className="h-4 w-4" \/>\s*Save now/);
    // the loud on-colours stay
    expect(row).toContain('"bg-teal-600 text-white');
    expect(row).toContain('"bg-sky-600 text-white');
  });

  it("(+) 'Fast render' is a switch on the same state, still reading 'Fast render'", () => {
    expect(row).toContain('role="switch"');
    expect(row).toContain("aria-checked={virtualized}");
    expect(row).toContain("onClick={() => setVirtualized((v) => !v)}");
    expect(visibleText).toMatch(/>\s*Fast render\s*</);
    expect(visibleText).not.toContain('"Fast render: on"');
  });

  it("(+) compact buttons (step 1): px-2 / gap-1 on the row and its buttons; text size not reduced", () => {
    expect(row).toContain('<div className="flex flex-wrap items-center gap-1" data-floating-anchor="tendering-action-row">');
    expect((row.match(/className="gap-1 px-2"/g) ?? []).length).toBe(6);
    expect((row.match(/"gap-1 px-2",\n/g) ?? []).length).toBe(4);
    expect(row).not.toMatch(/text-xs|text-\[1[0-3]px\]/);
  });

  it("(+) NO new PricingGrid prop: the grid's props are exactly the 64 of 87692f841 (memo shield)", () => {
    const i = page.indexOf("<PricingGrid\n");
    const props = [...page.slice(i, page.indexOf("/>", i)).matchAll(/^\s+([a-zA-Z]+)=/gm)].map((m) => m[1]);
    expect(props.join(" ")).toBe("key ref rows columnDescriptors rowFlags onSaveRate onBatchWrite onSaveRemark onSaveColor reconChoices " +
      "onSaveReconChoice categoriesByExcelRow hasRun rowTypeFilterOptions rowTypeFilter onRowTypeFilterChange categoryFilterOptions " +
      "categoryFilter onCategoryFilterChange categoryLabelById pendingLabelByCategory onCategoryClick rowSuggestionsByExcelRow " +
      "matchResultRows onSuggestionBadgeClick tickableRows selectedRows onToggleTick showOnlyTicked onToggleTicked columnFormulas " +
      "onSaveFormula bcsKinds bcsRatesByExcelRow bcsQtySource bcsAmountSource onSaveBcsRates bcsReadOnlyReason onBcsHelperClick " +
      "bcsInstallOnSummaryRows onDirtyChange onHistoryChange override formulasComplete categoryGateOpen editable lockInfo expanded " +
      "hiddenCols currentHitExcelRow collapsed childrenByParent onToggleCollapse onRevealRow frozen virtualized marginFrom marginTo " +
      "marginRangeCount onApplyMarginRange marginSortDir onCycleMarginSort viewFiltersActive onClearViewFilters");
  });

  it("(+) the windows mount only while open, read the page's own reads, close through stable callbacks", () => {
    expect(page).toContain("{canUseTenderingTools && boqSummaryWinOpen && boqId && sheetName && (");
    expect(page).toContain("priced={pricedData?.message}");
    expect(page).toContain("bcsState={bcsData?.message}");
    expect(page).toContain("bcsRates={bcsRatesData?.message}");
    expect(page).toContain("const closeBoqSummaryWin = useCallback(() => setBoqSummaryWinOpen(false), []);");
    expect(page).toContain("{canUseTenderingTools && calculatorWinOpen && (");
    expect(page).toContain("<CalculatorWindow workPackages={workPackages} onClose={closeCalculatorWin} />");
  });
});
