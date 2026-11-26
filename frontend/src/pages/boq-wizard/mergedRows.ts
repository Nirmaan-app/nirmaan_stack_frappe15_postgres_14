/**
 * Merged rows (spec #1773): a row below the top of a vertical merge over the Unit, Qty, Rate or
 * Amount column in the client's workbook. The server decides which rows are merged (the parse sets
 * `merged_into_row`, the top row's Excel row; 0 or absent = not merged). This module only words it.
 */

/** What the review screen shows on a merged row: its label and the hover text. */
export interface MergedRowBadge {
  label: string;
  title: string;
}

/** The review screen's "Merged into row N" badge for a merged row, or null for any other row. */
export function mergedRowBadge(row: { merged_into_row?: number | null }): MergedRowBadge | null {
  const top = row.merged_into_row;
  if (!top) return null;
  return {
    label: `Merged into row ${top}`,
    title: `In the client's file, this row's Unit, Qty, Rate or Amount cell is merged with row ${top}, so its figures belong to row ${top}.`,
  };
}

const QTY_FIELDS = new Set(["qty_total", "qty_by_area"]);

/**
 * The value a review cell shows. A merged row's quantity shows blank, not 0: its quantity belongs
 * to the top row, and the stored 0 only means it has none. Every other cell shows `val` unchanged.
 * Only the read-only cells use it: the editable quantity cells are template-origin only, and a
 * template BoQ is never parsed from a client workbook, so it has no merged rows.
 */
export function shownCellValue(
  row: { merged_into_row?: number | null },
  d: { value_field: string },
  val: unknown,
): unknown {
  return row.merged_into_row && QTY_FIELDS.has(d.value_field) ? undefined : val;
}

/** The pricing editor's lock text for a merged row (its gutter tooltip), or null for any other row. */
export function mergedRowLock(row: { merged_into_row?: number | null }): string | null {
  const top = row.merged_into_row;
  if (!top) return null;
  return `Merged with row ${top} in the client's file. Price it on row ${top}.`;
}

const PRICING_FIGURE_FIELDS = new Set([
  "qty_total", "qty_by_area",
  "rate_supply", "rate_install", "rate_combined", "rate_by_area",
  "amount_supply", "amount_install", "amount_total", "amount_by_area",
]);

/**
 * The value a pricing-editor cell shows. A merged row's quantity, rate and amount show blank, not 0:
 * its figures belong to its merge's top row. Every other cell shows `val` unchanged.
 */
export function shownPricingValue(
  row: { merged_into_row?: number | null },
  d: { value_field: string },
  val: unknown,
): unknown {
  return row.merged_into_row && PRICING_FIGURE_FIELDS.has(d.value_field) ? undefined : val;
}
