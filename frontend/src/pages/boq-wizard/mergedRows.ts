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
