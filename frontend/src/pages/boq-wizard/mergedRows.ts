/**
 * Merged rows (spec #1773): a row below the top of a vertical merge over the Unit, Qty, Rate or
 * Amount column in the client's workbook (under a merge over no Rate or Amount column, a row with
 * its own Qty or Rate is not one; owner, 2026-11-28). The server decides which rows are merged (the parse sets
 * `merged_into_row`, the top row's Excel row; 0 or absent = not merged) and refuses a rate on one
 * (`pricing._guard_not_merged_row`, reading `persist.node_merged_into_row`). This module is the
 * client's one home for the rule (`isMergedRow`) and its wording.
 */

type MaybeMerged = { merged_into_row?: number | null };

/** Is this row a merged row? The client's one test of the rule. */
export function isMergedRow(row: MaybeMerged): boolean {
  return !!row.merged_into_row;
}

/**
 * Can the review screen open this row's detail panel? Not on a merged row: it is a Note under its
 * top row, and the server refuses any change to its type or parent (#1788).
 */
export function canOpenRowDetail(row: MaybeMerged): boolean {
  return !isMergedRow(row);
}

/**
 * The children of `parentIdx` a restructure places when that row is reclassified. A merged child
 * stays under its top row whatever the top row becomes, so it is never offered for a move.
 */
export function placeableChildren<R extends MaybeMerged & { effective_parent_index?: number | null }>(
  rows: R[],
  parentIdx: number,
): R[] {
  return rows.filter((r) => r.effective_parent_index === parentIdx && !isMergedRow(r));
}

/**
 * The reclassify confirm's line naming the rows merged into `top` that stay under it when it is
 * reclassified (owner, 2026-11-27), or null when it has none. A merged row hung under `top` only
 * because its own top row is a Spacer is merged into another row, so it is not named.
 */
export function mergedChildrenStayLine<
  R extends MaybeMerged & { effective_parent_index?: number | null; source_row_number: number },
>(rows: R[], top: { row_index: number; source_row_number: number }): string | null {
  const nums = rows
    .filter((r) => r.effective_parent_index === top.row_index && r.merged_into_row === top.source_row_number)
    .map((r) => r.source_row_number);
  if (nums.length === 0) return null;
  if (nums.length === 1) return `Row ${nums[0]} is merged into this row and stays under it.`;
  const list = `${nums.slice(0, -1).join(", ")} and ${nums[nums.length - 1]}`;
  return `Rows ${list} are merged into this row and stay under it.`;
}

/** What the review screen shows on a merged row: its label and the hover text. */
export interface MergedRowBadge {
  label: string;
  title: string;
}

/** The review screen's "Merged into row N" badge for a merged row, or null for any other row. */
export function mergedRowBadge(row: MaybeMerged): MergedRowBadge | null {
  if (!isMergedRow(row)) return null;
  const top = row.merged_into_row;
  return {
    label: `Merged into row ${top}`,
    title: `In the client's file, this row's Unit, Qty, Rate or Amount cell is merged with row ${top}, so it is priced on row ${top}.`,
  };
}

const QTY_FIELDS = new Set(["qty_total", "qty_by_area"]);

/**
 * Is this a merged row's quantity cell with no quantity of its own? A Qty cell the client's merge
 * covers is stored as 0 (none); a Qty in a cell the merge does not cover is the client's own, and
 * shows, read-only (owner decision Q2, 2026-11-28).
 */
function isBlankMergedQty(row: MaybeMerged, d: { value_field: string }, val: unknown): boolean {
  if (!isMergedRow(row) || !QTY_FIELDS.has(d.value_field)) return false;
  const n = typeof val === "number" ? val : Number(val);
  return val === null || val === undefined || val === "" || !Number.isFinite(n) || n === 0;
}

/**
 * The value a review cell shows. A merged row's quantity shows blank, not 0, unless it is the
 * row's own (Q2). Every other cell shows `val` unchanged. Only the read-only cells use it: the
 * editable quantity cells are template-origin only, and a template BoQ is never parsed from a
 * client workbook, so it has no merged rows.
 */
export function shownCellValue(row: MaybeMerged, d: { value_field: string }, val: unknown): unknown {
  return isBlankMergedQty(row, d, val) ? undefined : val;
}

/** The pricing editor's lock text for a merged row (its gutter tooltip), or null for any other row. */
export function mergedRowLockText(row: MaybeMerged): string | null {
  if (!isMergedRow(row)) return null;
  const top = row.merged_into_row;
  return `Merged with row ${top} in the client's file. Price it on row ${top}.`;
}

/**
 * The pricing editor's text for a merged row's other inputs (#1781: BCS cost, remark, colour, Looks
 * OK, document-vs-formula), or null for any other row. The rate keeps `mergedRowLockText`.
 */
export function mergedRowInputLockText(row: MaybeMerged): string | null {
  if (!isMergedRow(row)) return null;
  const top = row.merged_into_row;
  return `Merged with row ${top} in the client's file. Make changes on row ${top}.`;
}

const PRICE_FIELDS = new Set([
  "rate_supply", "rate_install", "rate_combined", "rate_by_area",
  "amount_supply", "amount_install", "amount_total", "amount_by_area",
]);

/**
 * Does this pricing-editor cell show blank because its row is merged? A merged row's rate and
 * amount show blank, not 0: it is priced on its merge's top row. Its quantity shows blank too,
 * unless it is the row's own (Q2): then it shows, read-only, and no amount is taken from it
 * (`pricingRollup.rowOwnAmount` gives a merged row none). `val` is the cell's stored value.
 */
export function isBlankMergedFigure(row: MaybeMerged, d: { value_field: string }, val: unknown): boolean {
  return (isMergedRow(row) && PRICE_FIELDS.has(d.value_field)) || isBlankMergedQty(row, d, val);
}

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

/**
 * The priced downloads' result-note lines (#1773 review): per sheet, how many values (rates, remarks,
 * colours) and, in the internal download, BCS costs stored on merged rows were left out of the file.
 * Takes the responses' `merged_row_values_skipped` and `merged_row_costs_skipped`; sheets in workbook
 * order as the server sent them, values' sheets first. Empty when nothing was left out.
 */
export function mergedRowLeftOutLines(
  values: Record<string, number>,
  costs: Record<string, number> = {},
): string[] {
  const sheets = [...new Set([...Object.keys(values), ...Object.keys(costs)])];
  return sheets.flatMap((sheet) => {
    const v = values[sheet] ?? 0;
    const c = costs[sheet] ?? 0;
    const parts = [v ? plural(v, "value", "values") : null, c ? plural(c, "BCS cost", "BCS costs") : null]
      .filter((p): p is string => p !== null);
    if (parts.length === 0) return [];
    const were = v + c === 1 ? "was" : "were";
    // The sheet name as the hub's other result lines print it: trimmed, unless that leaves nothing (#152).
    return [`${sheet.trim() || sheet}: ${parts.join(" and ")} on merged rows ${were} left out.`];
  });
}

/**
 * Dormant values (GLOSSARY, #1773 review): a remark or colour a person stored on a row before it was
 * known to be merged. They are kept, never deleted, but the pricing editor shows none of them, like
 * its rate. Returns the row without them; any other row is returned as it is, the same object.
 */
export function withoutDormantValues<R extends MaybeMerged & { remark?: string | null; color_by_cell?: Record<string, string> }>(
  row: R,
): R {
  return isMergedRow(row) ? { ...row, remark: null, color_by_cell: {} } : row;
}

/**
 * A per-row layer keyed by Excel row (BCS costs, categories) without the entries of `rows`' merged
 * rows: their stored values are dormant (#1773 review), so the editor neither shows nor counts them.
 */
export function dropMergedRowEntries<V>(
  byExcelRow: ReadonlyMap<number, V>,
  rows: ReadonlyArray<MaybeMerged & { source_row_number: number }>,
): Map<number, V> {
  const merged = new Set(rows.filter(isMergedRow).map((r) => r.source_row_number));
  return new Map([...byExcelRow].filter(([excelRow]) => !merged.has(excelRow)));
}
