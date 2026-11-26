/**
 * Merged rows (spec #1773): a row below the top of a vertical merge over the Unit, Qty, Rate or
 * Amount column in the client's workbook. The server decides which rows are merged (the parse sets
 * `merged_into_row`, the top row's Excel row; 0 or null = not merged). This module only words it.
 */

/** The review screen's label for a merged row ("Merged into row N"), or null for any other row. */
export function mergedRowLabel(row: { merged_into_row?: number | null }): string | null {
  const top = row.merged_into_row;
  return top ? `Merged into row ${top}` : null;
}

/** The hover text beside the label: why the row carries no quantity, rate or amount. */
export function mergedRowTitle(row: { merged_into_row?: number | null }): string | null {
  const top = row.merged_into_row;
  return top
    ? `In the client's file, this row's Unit, Qty, Rate or Amount cell is merged with row ${top}, so its figures belong to row ${top}.`
    : null;
}
