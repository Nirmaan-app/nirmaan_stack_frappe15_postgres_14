/**
 * pricingRollup -- pure parent-tree amount-rollup helper for the pricing-editor
 * Summary panel (BoQ Phase 5).
 *
 * Excel-pivot-style rollup over the committed rows already on the pricing page:
 *   ROWS    = nodes in the parent tree (built by inverting effective_parent_index --
 *             the SAME field reviewRender.computeDepths walks).
 *   COLUMNS = each AMOUNT-bearing column descriptor the sheet carries -- the panel
 *             imposes NO shape of its own; it mirrors whatever amount descriptors the
 *             sheet has (single combined / per-area / supply-install-total split /
 *             asymmetric per-area / any combination).
 *   VALUES  = per-row amount summed over the node's descendants (self + transitive
 *             children), column-by-column. NO merging of per-area and scalar surfaces,
 *             NO derived totals -- each amount descriptor rolls up independently.
 *
 * The summing rule (locked):
 *   - Per-row amount = computeAmount(qty, pairedRate) using the EXISTING PricingGrid
 *     helpers (computeAmount / findPairedRateDescriptor) + the qty source (per-area
 *     qty_by_area[area]; scalar qty_total). The pairing is REUSED, never reinvented.
 *   - A row contributes its OWN amount by AMOUNT-PRESENCE: a resolved amount counts; a
 *     missing pairing / missing rate yields null -> contributes nothing. This SUMMATION
 *     gate stays amount-presence by design -- you sum the amounts that resolve, regardless
 *     of node_type (a non-priceable row simply has no amount to add).
 *   - A priced PREAMBLE carries an amount for ITS OWN ROW ONLY -- never a sum of its
 *     children. node.totals = node's own amount + the rolled totals of its children, so
 *     a preamble's own amount is added exactly once (no double-count). (design v1.3 Sec.6
 *     priceability; node shape Option A.)
 *   - Slice 4b-A: node_type IS now on the delivered committed row (PricedRow.node_type).
 *     The PRICEABLE-POPULATION decision (the incomplete-subtotal marker, node.incomplete)
 *     routes through the SHARED priceability helper (isRowIncomplete) -- the §6
 *     one-shared-definition rule -- so the summary and the grid agree on the SAME priceable
 *     population. The amount SUMMATION above is intentionally NOT regated (regating it would
 *     change committed-amount totals); only the new incompleteness SIGNAL uses the helper.
 *
 * Cycle safety: a malformed effective_parent_index cycle must not hang. computeDepths
 * (reused) has its own memo+cycle guard; the rolled-total recursion uses an in-progress
 * guard and the tree build uses a DFS path-set guard, so the helper always terminates.
 *
 * PURE -- no React, no I/O, no backend call; computed entirely from data already fetched
 * for the grid (rows + columnDescriptors from get_priced_rows). Unit-tested in
 * pricingRollup.test.ts.
 */
import {
  computeAmount,
  findPairedRateDescriptor,
  isAmountDescriptor,
  lookupOperandValue,
  rowLeftOutOfMargin,
  isPriceableType,
  evaluateAmountCell,
  shownAmountValue,
  isCellPriced,
  isRateDescriptor,
} from "./PricingGrid";
import { evaluateAmountColumn, pickFormula } from "./amountFormula";
import { computeDepths, resolveDescriptorValue } from "./reviewRender";
import { hasAnyQty, isPriceableLine, isRowIncomplete } from "./priceability";
import { isMergedRow } from "./mergedRows";
// BCS-S5: the cost axis of the SAME tree. The arithmetic lives in bcsColumns (unchanged); the
// section rolling + the recomputed ratio live in the pure bcsRollup leaf.
import { rollBcsSections, type BcsRollupResult } from "./bcsRollup";
import {
  bcsRowQuantity,
  bcsTotalCell,
  pickBcsTotalFormula,
  pickBoqTotalFormula,
  pickMarginCostFormula,
  marginCostCell,
  boqTotalAmount,
  bcsAmountColumns,
  mergeBcsRowValues,
  type BcsRateKind,
} from "./bcsColumns";
import {
  amountsEqual,
  buildReconChoiceMap,
  reconChoiceKey,
  resolveDivergence,
  SUSPECT_INSTALL_TO_SUPPLY_RATIO,
  isRateOnlyQtyText,
} from "./reconcile";
import { ROLE_LABELS } from "./boqTypes";
import type {
  AmountFormulaNode,
  AmountFormulaRef,
  BcsRateField,
  BcsRowRate,
  BcsSource,
  ColumnDescriptor,
  ColumnFormula,
  PricedRow,
  ReconChoice,
  ReconciliationChoiceRef,
} from "./boqTypes";

/**
 * BCS-S5: SAVED-ONLY cost drafts. The summary is a save-time view (see `rowOwnAmount`), so the
 * cost side is merged against an EMPTY draft map exactly as the amount side is -- a drafted
 * numerator over a saved denominator would be a margin belonging to neither moment. Module-level
 * so the fold never allocates one per row.
 */
const NO_BCS_DRAFTS: ReadonlyMap<BcsRateField, string> = new Map();

/**
 * What the rollup needs to add the BCS cost axis. OMIT IT ENTIRELY and `RollupResult.bcs` is null
 * -- the panel then renders exactly as it did before this slice, which is the state every sheet
 * without BCS set up (and every sheet browsed in version history) is in.
 */
export interface BcsRollupInput {
  /** Stored per-row cost rates from `get_sheet_bcs_rates`, keyed by EXCEL row -- the key the grid
   *  looks up with (`bcsRatesByExcelRow.get(row.source_row_number)`). */
  ratesByExcelRow: ReadonlyMap<number, BcsRowRate>;
  /** The sheet's live rate kinds (`bcsLiveRateKinds`) -- halves OR combined, never both. */
  kinds: readonly BcsRateKind[];
  /** The confirmed QUANTITY source: the cost's multiplicand. */
  qtySource: BcsSource | null;
  /** The confirmed AMOUNT source. Its columns ARE the tendered denominator. */
  amountSource: BcsSource | null;
  /** BCS-S9: the sheet's declared BCS Total formula, or null/absent for the built-in
   *  `(cost boxes) x quantity`. MUST be the same tree the grid is given -- the whole point of
   *  routing both through `bcsTotalCell` is that the panel and the grid agree. */
  totalFormula?: AmountFormulaNode | null;
}

/** One amount column in the rollup -- mirrors one amount-bearing descriptor on the sheet. */
export interface RollupColumn {
  /** The amount descriptor's Excel column letter -- the stable per-column key. */
  col: string;
  /** Display label, mirroring the grid header (`${col} — ${role}${ · area}`). */
  label: string;
  /** The source amount descriptor. */
  descriptor: ColumnDescriptor;
}

/** One node in the rollup tree (one committed row + its rolled totals + children). */
export interface RollupNode {
  rowIndex: number;
  sourceRowNumber: number | null;
  description: string | null;
  /** effective_classification (taxonomy) -- display only; selection is amount-presence. */
  classification: string | null;
  /** Effective depth (from computeDepths) -- the indent / aggregation level. */
  depth: number;
  /** This row's OWN amount per column key (null = no amount on this row for that column). */
  ownAmounts: Record<string, number | null>;
  /** Rolled total per column key = this row's own + every descendant's own. */
  totals: Record<string, number>;
  /** Whether this node has at least one child (an expandable parent). */
  isParent: boolean;
  /**
   * Slice 4b-A incomplete-subtotal signal: true iff this node has >=1 qty-bearing descendant
   * (self included) that is NOT fully priced OR whose amount is not_yet/broken (via the shared
   * priceability.isRowIncomplete). A node whose only unpriced descendants are zero-qty /
   * non-priceable rows is COMPLETE (false). A read-derived SIGNAL -- it does not change totals.
   */
  incomplete: boolean;
  children: RollupNode[];
}

/**
 * One per-column reconciliation failure: Option 1 (tree total = sum of top-level rolled
 * totals) disagreed with Option 2 (flat sum of every row's own amount) beyond the epsilon --
 * a sign the parent tree is structurally corrupted (e.g. a cycle truncating a subtree).
 */
export interface IntegrityError {
  col: string;
  label: string;
  option1: number; // the tree total (the value still shown)
  option2: number; // the flat line-item total (the cross-check)
}

/** The full rollup: the mirrored amount columns + the forest of roots + the project totals. */
export interface RollupResult {
  columns: RollupColumn[];
  roots: RollupNode[];
  /** Per-column project GRAND TOTAL (Option 1): the sum of the TOP-LEVEL nodes' rolled totals
   *  (each line item counted once; root-level orphans included). The value the panel shows. */
  grandTotals: Record<string, number>;
  /** Per-column reconciliation failures (Option 1 vs Option 2). Empty = clean. */
  integrityErrors: IntegrityError[];
  /**
   * BCS-S5: the PARALLEL cost/tendered/% Margin structure -- null when BCS is not set up on the
   * version being viewed.
   *
   * ⚠️ IT IS PARALLEL TO `columns`, NEVER PART OF IT, AND THAT IS STRUCTURAL. Every `RollupColumn`
   * carries a real `ColumnDescriptor` and `columns` is built 1:1 from `amountDescs`, so there is
   * no seam for a column with no backing descriptor -- and a computed cost, a summed tendered
   * amount and a percentage have none. Forcing a synthetic descriptor in would put a fake entry in
   * front of every consumer that reads `columns` for the sheet's real amount structure. The panel
   * renders these three OUTSIDE its `columns.map` loop.
   */
  bcs: BcsRollupResult | null;
}

/** Mirror the grid header label for an amount descriptor. */
function columnLabel(d: ColumnDescriptor): string {
  return `${d.col} — ${ROLE_LABELS[d.role] ?? d.role}${d.area ? ` · ${d.area}` : ""}`;
}

/**
 * One row's OWN amount for one amount descriptor (SAVED values only -- the summary is
 * save-time, Option A; no draftRates). Returns null when the row contributes nothing for that
 * column (treat-as-0 in the fold).
 *
 * FORMULA-AWARE (the zero-fix): when an amount column has an APPLICABLE formula (F2
 * pickFormula precedence: per-area override > area-wildcard default), the row's own amount is
 * the FORMULA value -- evaluateAmountColumn with a SAVED-ONLY lookup (lookupOperandValue with
 * EMPTY draftRates, so a rate operand reads its saved-when-priced value, never a draft). An
 * un-resolvable formula (not_yet = a saved-unpriced rate; broken = cycle/dangling) -> null ->
 * folds to 0. This is what F4 added to the GRID cell; without it a formula-only amount column
 * (no paired rate) rolled up ZERO while the cell showed the right number.
 *
 * NO FORMULA: the EXISTING findPairedRateDescriptor -> computeAmount path, BYTE-FOR-BYTE
 * unchanged (the D-2 regression guard -- a no-formula column's rolled numbers must be
 * identical pre/post; this path is NOT routed through evaluateAmountCell, whose priced-gate
 * differs from this committed-rate recompute).
 *
 * Per-area amount descriptors carry value_key (the area); scalar amount descriptors have
 * value_key === null. qty source mirrors PricingGrid: qty_by_area[area] / qty_total.
 */
function rowOwnAmount(
  row: PricedRow,
  amountD: ColumnDescriptor,
  descriptors: ColumnDescriptor[],
  columnFormulas: ColumnFormula[],
  choiceMap: Map<string, ReconChoice>,
): number | null {
  // A MERGED row (spec #1773) has no amount of its own: its figures belong to its merge's top row.
  if (isMergedRow(row)) return null;
  // FORMULA-WINS (only when one applies) -- reuses F2's precedence + evaluator.
  const concreteCol: AmountFormulaRef = {
    value_field: amountD.value_field,
    value_key: amountD.value_key,
    rate_subkey: amountD.rate_subkey,
  };
  const applicable = pickFormula(concreteCol, columnFormulas);
  if (applicable && applicable.formula) {
    // Saved-only lookup = lookupOperandValue with EMPTY draftRates (skips the draft branch ->
    // a rate reads its saved-when-priced value; un-priced -> undefined -> not_yet -> null).
    const res = evaluateAmountColumn(concreteCol, columnFormulas, (ref) =>
      lookupOperandValue(row, ref, descriptors, {}),
    );
    const formulaVal = res.ok ? res.value : null; // not_yet / broken -> null (treat-as-0)
    // Cluster B (D4): resolve the chosen value ONCE here -- both Option-1 (tree) and Option-2
    // (flat) rollup routes read THIS via ownByIdx, so the reconciliation guard stays valid by
    // construction. D1: a divergent cell defaults to the DOCUMENT value (committed amount) while
    // unset / keep_document; take_formula uses the formula value. A non-diverging cell (equal, or
    // an unresolvable formula -> null) keeps today's behavior (the formula value).
    const docRaw = resolveDescriptorValue(row, amountD);
    const docVal = typeof docRaw === "number" ? docRaw : null;
    const choice = choiceMap.get(reconChoiceKey(row.source_row_number, amountD.col));
    const recon = resolveDivergence(docVal, formulaVal, choice);
    if (recon.diverges) return recon.value;
    return formulaVal;
  }

  // NO FORMULA: the original single-paired-rate path, UNCHANGED (the D-2 guard).
  const rateD = findPairedRateDescriptor(amountD, descriptors);
  if (!rateD) return null; // no paired rate column on this sheet -> not recomputable
  const area = amountD.value_key; // non-null => per-area; null => scalar
  const qty =
    area !== null && area !== undefined
      ? (row.qty_by_area?.[area] ?? null)
      : (row.qty_total ?? null);
  const rateVal = resolveDescriptorValue(row, rateD);
  const rate = typeof rateVal === "number" ? rateVal : null;
  return computeAmount(qty, rate);
}

/**
 * Build the parent-tree amount rollup. Pure. Cycle-safe.
 *
 * @param rows committed rows (PricedRow[]) already fetched for the grid.
 * @param columnDescriptors the sheet's descriptors (Excel order) from get_priced_rows.
 * @returns { columns, roots } -- the mirrored amount columns + the rolled forest.
 */
export function rollupByParent(
  rows: PricedRow[],
  columnDescriptors: ColumnDescriptor[],
  columnFormulas: ColumnFormula[] = [],
  reconChoices: ReconciliationChoiceRef[] = [],
  bcsInput?: BcsRollupInput | null,
): RollupResult {
  const amountDescs = columnDescriptors.filter(isAmountDescriptor);
  // Cluster B (D4): the per-cell choice map, built ONCE -> rowOwnAmount resolves the chosen value
  // a single time per cell (document-default), so both rollup routes stay consistent.
  const choiceMap = buildReconChoiceMap(reconChoices);
  const columns: RollupColumn[] = amountDescs.map((d) => ({
    col: d.col,
    label: columnLabel(d),
    descriptor: d,
  }));

  // Depth (reused -- single source of truth with the grid + its own cycle guard).
  const depths = computeDepths(rows);
  const byIdx = new Map<number, PricedRow>(rows.map((r) => [r.row_index, r]));

  // Invert effective_parent_index into a children map + the root set. A row is a ROOT
  // when its parent is null / negative / self / not present (mirrors the grid's
  // `pIdx >= 0 && byIdx.has(pIdx)` parent test) -- so no row is silently dropped.
  const childrenOf = new Map<number, number[]>();
  const rootIdxs: number[] = [];
  for (const r of rows) {
    const p = r.effective_parent_index;
    const isRoot =
      p === null || p === undefined || p < 0 || p === r.row_index || !byIdx.has(p);
    if (isRoot) {
      rootIdxs.push(r.row_index);
    } else {
      const arr = childrenOf.get(p as number);
      if (arr) arr.push(r.row_index);
      else childrenOf.set(p as number, [r.row_index]);
    }
  }

  // Each row's own amount per column (computed once). FORMULA-AWARE via columnFormulas.
  const ownByIdx = new Map<number, Record<string, number | null>>();
  for (const r of rows) {
    const m: Record<string, number | null> = {};
    for (const d of amountDescs)
      m[d.col] = rowOwnAmount(r, d, columnDescriptors, columnFormulas, choiceMap);
    ownByIdx.set(r.row_index, m);
  }

  // Slice 4b-A: each row's OWN incompleteness (via the SHARED priceability helper -- the §6
  // alignment). Rolled up by an OR over self + descendants below (parallels the amount roll).
  const ownIncompleteByIdx = new Map<number, boolean>();
  for (const r of rows) {
    ownIncompleteByIdx.set(r.row_index, isRowIncomplete(r, columnDescriptors, columnFormulas));
  }

  // Rolled total per node = own + sum of children's rolled totals (null own -> 0).
  // Memoized; an in-progress guard breaks any (unreachable-but-defensive) cycle.
  const totalsMemo = new Map<number, Record<string, number>>();
  const inProgress = new Set<number>();
  const rolled = (idx: number): Record<string, number> => {
    const cached = totalsMemo.get(idx);
    if (cached) return cached;
    const own = ownByIdx.get(idx) ?? {};
    const m: Record<string, number> = {};
    for (const d of amountDescs) m[d.col] = own[d.col] ?? 0;
    if (inProgress.has(idx)) return m; // cycle re-entry -> own-only, do not recurse
    inProgress.add(idx);
    for (const c of childrenOf.get(idx) ?? []) {
      const cr = rolled(c);
      for (const d of amountDescs) m[d.col] += cr[d.col];
    }
    inProgress.delete(idx);
    totalsMemo.set(idx, m);
    return m;
  };

  // Slice 4b-A: rolled incompleteness = own OR any descendant's. Memoized; the same
  // in-progress guard breaks any (defensive) cycle -> own-only on re-entry.
  const incompleteMemo = new Map<number, boolean>();
  const inProgressIncomplete = new Set<number>();
  const rolledIncomplete = (idx: number): boolean => {
    const cached = incompleteMemo.get(idx);
    if (cached !== undefined) return cached;
    let inc = ownIncompleteByIdx.get(idx) ?? false;
    if (inProgressIncomplete.has(idx)) return inc; // cycle re-entry -> own-only
    inProgressIncomplete.add(idx);
    for (const c of childrenOf.get(idx) ?? []) inc = rolledIncomplete(c) || inc;
    inProgressIncomplete.delete(idx);
    incompleteMemo.set(idx, inc);
    return inc;
  };

  // Build the node tree from roots. A DFS path-set guard guarantees termination even if
  // a cycle were somehow reachable (a child already on the current path is skipped).
  const build = (idx: number, path: Set<number>): RollupNode => {
    path.add(idx);
    const r = byIdx.get(idx);
    const childIdxs = (childrenOf.get(idx) ?? []).filter((c) => !path.has(c));
    const children = childIdxs.map((c) => build(c, path));
    path.delete(idx);
    return {
      rowIndex: idx,
      sourceRowNumber: r?.source_row_number ?? null,
      description: r?.description ?? null,
      classification: r?.effective_classification ?? null,
      depth: depths.get(idx) ?? 0,
      ownAmounts: ownByIdx.get(idx) ?? {},
      totals: rolled(idx),
      isParent: (childrenOf.get(idx)?.length ?? 0) > 0,
      incomplete: rolledIncomplete(idx),
      children,
    };
  };

  const roots = rootIdxs.map((idx) => build(idx, new Set<number>()));

  // ── Grand total (Option 1) + reconciliation cross-check (Option 2) ──────────────
  // Option 1 = the sum of the TOP-LEVEL nodes' rolled totals (each node counted once; root
  // orphans are roots, so nothing is missed). Option 2 = the flat sum of EVERY row's own
  // amount (the same set rolled() sums, but without the tree walk). Both treat-as-0, both
  // saved-only -> for a well-formed acyclic forest they are EQUAL by construction; they
  // diverge only when the tree is structurally corrupted (e.g. a cycle truncates a subtree),
  // which is exactly what the integrity check surfaces.
  const grandTotals: Record<string, number> = {};
  const option2: Record<string, number> = {};
  for (const d of amountDescs) {
    grandTotals[d.col] = roots.reduce((s, r) => s + (r.totals[d.col] ?? 0), 0);
    let flat = 0;
    for (const own of ownByIdx.values()) flat += own[d.col] ?? 0;
    option2[d.col] = flat;
  }

  const integrityErrors: IntegrityError[] = [];
  for (const c of columns) {
    const o1 = grandTotals[c.col];
    const o2 = option2[c.col];
    // Reuse the SHARED amountsEqual tolerance (reconcile.ts) -- one epsilon everywhere, so the
    // guard and the divergence test never drift.
    if (!amountsEqual(o1, o2)) {
      integrityErrors.push({ col: c.col, label: c.label, option1: o1, option2: o2 });
    }
  }

  // ── BCS-S5: the cost axis of the SAME tree ─────────────────────────────────────
  // Deliberately computed HERE, after `roots` and `grandTotals`, and delegated to `bcsRollup`:
  //
  //   * THE CONSISTENCY RULE. The tendered figure IS `node.totals` / `grandTotals` -- the numbers
  //     the panel's own amount columns show. Deriving it a second way would let the summary and
  //     the grid disagree about one section on formula resolution, reconciliation choice or draft
  //     state, and the Tendered column exists precisely so the two can be read against each other.
  //   * SAVED-ONLY on both sides. `rowOwnAmount` above resolves amounts with no drafts; the cost
  //     below merges against `NO_BCS_DRAFTS` for the same reason.
  //   * The cost per row is composed from `bcsColumns` primitives ONLY -- quantity x unit cost,
  //     the same three calls the grid's `computeBcsRowCells` makes. `bcsColumns.ts` stays the sole
  //     owner of what a cost and a margin ARE; nothing is re-derived here.
  let bcs: BcsRollupResult | null = null;
  if (bcsInput) {
    const bcsRowByIdx = new Map<number, number | null>();
    for (const r of rows) {
      // A merged row's stored cost is a dormant value (#1773 review): the cost side skips it.
      if (isMergedRow(r)) {
        bcsRowByIdx.set(r.row_index, null);
        continue;
      }
      const qty = bcsRowQuantity(
        bcsInput.qtySource,
        (e) => resolveDescriptorValue(r, e),
        columnDescriptors,
      );
      const merged = mergeBcsRowValues(
        bcsInput.ratesByExcelRow.get(r.source_row_number),
        NO_BCS_DRAFTS,
      );
      // BCS-S9: the SHARED `bcsTotalCell` -- the same function the grid's cell comes from, so
      // an edited formula moves both surfaces together. `cost` here is a number-or-null, so the
      // discriminated cell is unwrapped: a blank (uncosted / no quantity) stays null, which is
      // exactly what `rollBcsSections` needs to keep "absent" apart from "zero".
      const resolveSheetColumn = (ref: AmountFormulaRef): number | null => {
        const raw = resolveDescriptorValue(r, ref as unknown as ColumnDescriptor);
        return typeof raw === "number" && Number.isFinite(raw) ? raw : null;
      };
      const cell = bcsTotalCell(
        bcsInput.totalFormula ?? pickBcsTotalFormula(columnFormulas),
        qty,
        merged,
        bcsInput.kinds,
        resolveSheetColumn,
      );
      // BCS-S11: the section cost is the margin's NUMERATOR, so it must follow a re-pointed
      // cost side exactly as the grid's does -- otherwise an edited numerator would move the
      // grid's margin and leave the Summary panel's section margin on the old basis.
      const costCell = marginCostCell(
        pickMarginCostFormula(columnFormulas),
        cell,
        merged,
        qty,
        resolveSheetColumn,
      );
      // BCS-6a P2f: a row with NO rate anywhere (none in the app, none in the uploaded file) AND no
      // amount on screen is LEFT OUT of the margin -- its BCS cost as well as its amount (owner R-BCS-158 1,
      // "1 agree"; POINT 4: a no-rate row WITH an amount, a file lump sum, counts at that amount).
      bcsRowByIdx.set(
        r.row_index,
        costCell.kind === "value" && !rowLeftOutOfMargin(r, columnDescriptors, columnFormulas) ? costCell.value : null,
      );
    }
    // BCS-S10 / BCS-6a: the section denominator is ALWAYS the rolled PER-ROW figure (see
    // rollBcsSections' `ownTendered`), with or without a BOQ Total formula -- the SAME `boqTotalAmount`
    // the grid's % Margin column divides by, so the panel and the column cannot disagree:
    //   * D2: with no BOQ Total formula and no confirmed amount source, `boqTotalAmount` falls back to
    //     the sheet's own amount columns (`bcsAmountColumns`, the S12e rule the grid and the BoQ
    //     summary already used). Until BCS-6a the panel read the CONFIRMED columns only and showed no
    //     amount and a blank % Margin on 33 dev2 sheets (BCS-S6 D2).
    //   * D1: a formula ref reaches the resolver as the sheet's real column, so the choice is found.
    //   * D3: a one-sided row counts its one side (`columnDescriptors` + `columnFormulas` passed).
    //   * P2f: a row with no rate anywhere and no amount is out (null), exactly as its cost above.
    // BCS-6a: each amount column is read EXACTLY as the grid's % Margin column reads it -- the amount ON
    // SCREEN (`evaluateAmountCell` + `shownAmountValue`, saved-only: no drafts), owner R1 "the actual rates
    // ... which the user has selcted". `rowOwnAmount` (the panel's own amount columns) is not used here: its
    // no-formula path recomputes qty x rate and never shows a committed figure, so a lump sum written in
    // the file (POINT 4) would have been dropped from the panel's margin while the grid counted it.
    const shownAmount = (r: PricedRow) => (entry: ColumnDescriptor): number | null => {
      const cell = evaluateAmountCell(entry, r, columnDescriptors, columnFormulas, {});
      const raw = resolveDescriptorValue(r, entry);
      return shownAmountValue(cell, typeof raw === "number" ? raw : null, choiceMap.get(reconChoiceKey(r.source_row_number, entry.col)));
    };
    const boqFormula = pickBoqTotalFormula(columnFormulas);
    const boqByIdx = new Map<number, number | null>();
    for (const r of rows) {
      boqByIdx.set(
        r.row_index,
        // BCS-6a: a non-priceable row ("Other": a total / note row) never adds its committed figure (see computeBcsRowCells).
        // #1773: nor does a merged row -- a rate it still holds is dormant, like its cost above.
        !isPriceableType(r.node_type) || isMergedRow(r) || rowLeftOutOfMargin(r, columnDescriptors, columnFormulas)
          ? null
          : boqTotalAmount(
              boqFormula,
              bcsInput.amountSource,
              (entry) => shownAmount(r)(entry as ColumnDescriptor),
              columnDescriptors,
              columnFormulas,
            ),
      );
    }
    bcs = rollBcsSections(
      roots,
      (idx) => bcsRowByIdx.get(idx) ?? null,
      bcsAmountColumns(bcsInput.amountSource, columnDescriptors).map((c) => c.col),
      grandTotals,
      (idx) => boqByIdx.get(idx) ?? null,
    );
  }

  return { columns, roots, grandTotals, integrityErrors, bcs };
}

// ── BCS-6a P2g: the note's three exception lists ─────────────────────────────────────────────────
/**
 * "How the BoQ amount was taken on this sheet" (owner R-BCS-156 / 158 / 159, R3 / R5 / R6; mockup board 2): every row's
 * BoQ amount is quantity x the rate chosen, as shown in the Amount column, except the rows listed here, by Excel row number
 * (ascending, each once). Saved-only, as every other Summary figure.
 *   keptDocument -- an amount cell whose document and calculated amounts differ and where the user CHOSE "keep the
 *                   document's amount" (`resolveDivergence` -> keep_document). Since BCS-6a that happens only by choice.
 *   fileRate     -- a priceable line (priceability's owner-locked rule) at least one of whose rates comes from the uploaded
 *                   file, not from the app (a rate that `lookupOperandValue` reads, without the "priced in the app" marker).
 *                   Owner Q-NOTE-2 = (a), 2026-11-27 01:43: "ANY rate it uses comes from the uploaded file".
 *   leftOut      -- no rate in the app or in the file AND no amount on screen (`rowLeftOutOfMargin`, P2f + POINT 4), on a
 *                   priceable line or on a row that carries a BCS cost (`costRows`) -- its amount and its cost are left out.
 *   suspect      -- BCS-6a K2c, the 4th point (owner ANSWER 12, 2026-11-27 10:25 / 10:43): "The rates/amounts on these rows
 *                   appear incorrect." A Preamble / Line Item row whose effective rates (as the grid reads them) show
 *                   `rateWithoutQuantity` OR `installAboveSupply` -- NEVER a comparison with the uploaded file's amount (owner:
 *                   "no relation to the uploaded numbers"). It drops out once the user has picked a value on one of its amount
 *                   cells ("Use formula" or "Keep document"), or has typed a rate that clears the condition.
 */
export interface AmountExceptions {
  keptDocument: number[];
  fileRate: number[];
  leftOut: number[];
  suspect: number[];
}

/** The row's effective rate for one rate column, as the grid reads it (saved price incl. a deliberate 0, else a non-zero file rate). */
function effectiveRate(row: PricedRow, d: ColumnDescriptor, descriptors: ColumnDescriptor[]): number | undefined {
  return lookupOperandValue(row, { value_field: d.value_field, value_key: d.value_key, rate_subkey: d.rate_subkey }, descriptors, {});
}

/** K2c rule (1), owner "1 ok": a rate is present (supply, install or combined > 0) but the quantity is missing or 0 everywhere.
 *  K2e (owner ANSWER 16 / 18): a RATE-ONLY item is never listed - (a) the parser marked it (`is_rate_only`), or (b) the file's
 *  quantity cell reads a rate-only text (`isRateOnlyQtyText`, the list `RATE_ONLY_QTY_TEXTS`). Still listed: a number in the
 *  file's quantity cell the row reads as 0, and a blank / 0 quantity with no rate-only mark. */
export function rateWithoutQuantity(row: PricedRow, descriptors: ColumnDescriptor[]): boolean {
  if (hasAnyQty(row)) return false;
  if (row.is_rate_only === 1 || isRateOnlyQtyText(row.qty_cell_text)) return false;
  return descriptors.filter(isRateDescriptor).some((d) => (effectiveRate(row, d, descriptors) ?? 0) > 0);
}

/** K2c rule (2): the install rate is more than `SUSPECT_INSTALL_TO_SUPPLY_RATIO` times the supply rate (both > 0), per scalar pair or per
 *  area. No lower limit (owner: "some installation rates may be below 10% of the supply rate"). */
export function installAboveSupply(row: PricedRow, descriptors: ColumnDescriptor[]): boolean {
  const rates = descriptors.filter(isRateDescriptor);
  const pairs: Array<[ColumnDescriptor | undefined, ColumnDescriptor | undefined]> = [
    [rates.find((d) => d.value_field === "rate_supply"), rates.find((d) => d.value_field === "rate_install")],
  ];
  for (const area of new Set(rates.filter((d) => d.value_field === "rate_by_area").map((d) => d.value_key))) {
    const inArea = rates.filter((d) => d.value_field === "rate_by_area" && d.value_key === area);
    pairs.push([inArea.find((d) => d.rate_subkey === "supply_rate"), inArea.find((d) => d.rate_subkey === "install_rate")]);
  }
  return pairs.some(([s, i]) => {
    if (!s || !i) return false;
    const sv = effectiveRate(row, s, descriptors) ?? 0;
    const iv = effectiveRate(row, i, descriptors) ?? 0;
    return sv > 0 && iv > 0 && iv > SUSPECT_INSTALL_TO_SUPPLY_RATIO * sv;
  });
}

export function amountExceptions(
  rows: PricedRow[],
  columnDescriptors: ColumnDescriptor[],
  columnFormulas: ColumnFormula[] = [],
  reconChoices: ReconciliationChoiceRef[] = [],
  costRows?: ReadonlySet<number>,
): AmountExceptions {
  const choiceMap = buildReconChoiceMap(reconChoices);
  const amountDescs = columnDescriptors.filter(isAmountDescriptor);
  const rateDescs = columnDescriptors.filter(isRateDescriptor);
  const kept = new Set<number>();
  const file = new Set<number>();
  const out = new Set<number>();
  const suspect = new Set<number>();
  for (const r of rows) {
    const er = r.source_row_number;
    if (typeof er !== "number") continue;
    // #1773: a merged row is in no point: its rates, cost and choices are dormant, and it never counts in the margin.
    if (isMergedRow(r)) continue;
    const priceable = isPriceableLine(r, columnDescriptors);
    // K2c: the 4th point - a Preamble / Line Item row whose rates look wrong, until the user picks a value on one of its cells.
    const picked = amountDescs.some((d) => choiceMap.has(reconChoiceKey(er, d.col)));
    if (isPriceableType(r.node_type) && !picked
      && (rateWithoutQuantity(r, columnDescriptors) || installAboveSupply(r, columnDescriptors))) suspect.add(er);
    if (rowLeftOutOfMargin(r, columnDescriptors, columnFormulas)) {
      if (priceable || costRows?.has(er)) out.add(er);
      continue;
    }
    for (const d of amountDescs) {
      const cell = evaluateAmountCell(d, r, columnDescriptors, columnFormulas, {});
      if (cell.kind !== "value") continue;
      const raw = resolveDescriptorValue(r, d);
      const rec = resolveDivergence(typeof raw === "number" ? raw : null, cell.value, choiceMap.get(reconChoiceKey(er, d.col)));
      if (rec.diverges && rec.resolved === "keep_document") kept.add(er);
    }
    if (
      priceable &&
      rateDescs.some(
        (d) =>
          !isCellPriced(r, d) &&
          lookupOperandValue(r, { value_field: d.value_field, value_key: d.value_key, rate_subkey: d.rate_subkey }, columnDescriptors, {}) !== undefined,
      )
    )
      file.add(er);
  }
  const sorted = (x: Set<number>) => [...x].sort((a, b) => a - b);
  return { keptDocument: sorted(kept), fileRate: sorted(file), leftOut: sorted(out), suspect: sorted(suspect) };
}

/** Consecutive row numbers joined into ranges: [4,5,6,9] -> [[4,6],[9,9]]. Pure (the note's long-list form). */
export function rowRanges(rowsAsc: readonly number[]): Array<[number, number]> {
  const out: Array<[number, number]> = [];
  for (const n of rowsAsc) {
    const last = out[out.length - 1];
    if (last && n === last[1] + 1) last[1] = n;
    else out.push([n, n]);
  }
  return out;
}

// ── Summary-panel default-view helpers (display support; rollupByParent UNCHANGED) ──
// These drive the panel's "open expanded down to the shallowest preamble tier" default.
// Pure (unit-tested). They READ the rollup forest; they do not change the rollup math.

/**
 * Minimum effective depth among PREAMBLE nodes in the rollup forest, or null if the sheet
 * has no preamble. The panel opens expanded down to this tier (0 on a level-less sheet,
 * 1 otherwise -- computed from the data, never hardcoded).
 */
export function minPreambleDepth(roots: RollupNode[]): number | null {
  let min: number | null = null;
  const walk = (n: RollupNode) => {
    if (n.classification === "preamble" && (min === null || n.depth < min)) min = n.depth;
    for (const c of n.children) walk(c);
  };
  for (const r of roots) walk(r);
  return min;
}

/**
 * The default-collapsed set for the panel: every node WITH CHILDREN at the shallowest
 * preamble depth -- so that tier is visible and everything deeper is collapsed beneath it
 * (rows shallower than that tier, if any, stay visible because they are not in the set).
 * Empty when the sheet has no preamble (the panel then opens fully expanded).
 */
export function defaultCollapsedSet(roots: RollupNode[]): Set<number> {
  const depth = minPreambleDepth(roots);
  const set = new Set<number>();
  if (depth === null) return set;
  const walk = (n: RollupNode) => {
    if (n.depth === depth && n.children.length > 0) set.add(n.rowIndex);
    for (const c of n.children) walk(c);
  };
  for (const r of roots) walk(r);
  return set;
}

// (Slice 4b-A fix) `incompleteSubtotalEntries` was removed -- the per-subtotal review-STRIP
// entries were noise. RollupNode.incomplete (+ ownIncompleteByIdx / rolledIncomplete /
// isRowIncomplete) is KEPT: SummaryPanel reads it for ONE quiet panel-level message.
