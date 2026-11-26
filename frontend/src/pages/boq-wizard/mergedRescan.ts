/**
 * Re-scan merges (spec #1773, ticket #1778): the one typed accessor (F2) for the plan
 * `merged_rescan.get_merged_rescan_plan` returns, and the words the confirm dialog shows.
 *
 * The rows are kept EXACTLY as the server returned them: `apply_merged_rescan` takes them back and
 * refuses when they differ from a plan it builds again, so the dialog must never reshape them.
 */

export const MERGED_RESCAN_PLAN_METHOD = "nirmaan_stack.api.boq.wizard.merged_rescan.get_merged_rescan_plan";
export const MERGED_RESCAN_APPLY_METHOD = "nirmaan_stack.api.boq.wizard.merged_rescan.apply_merged_rescan";

/** One value stored on a merged row: a copied cell on its node, or a record of a value layer. */
export interface RescanValue {
  layer: string;
  record: string;
  field: string;
  label: string;
  value: unknown;
}

/** One merged row the re-scan would mark and clear. */
export interface RescanRow {
  excel_row: number;
  /** The top row of the merge, which keeps the item's Qty, Rate and Amount. */
  merged_into_row: number;
  node: string;
  node_type: string;
  description: string | null;
  needs_mark: boolean;
  values: RescanValue[];
}

export interface RescanPlan {
  committedVersion: number;
  rows: RescanRow[];
  rowCount: number;
  valueCount: number;
}

function isRecord(v: unknown): v is Record<string, unknown> {
  return typeof v === "object" && v !== null && !Array.isArray(v);
}

function isRow(v: unknown): v is RescanRow {
  return (
    isRecord(v) &&
    typeof v.excel_row === "number" &&
    typeof v.merged_into_row === "number" &&
    Array.isArray(v.values)
  );
}

/** Parse the plan endpoint's `message`. Throws on a payload that is not a plan. */
export function parseRescanPlan(raw: unknown): RescanPlan {
  if (!isRecord(raw) || !Array.isArray(raw.rows) || !raw.rows.every(isRow)) {
    throw new Error("The re-scan returned a list this screen cannot read.");
  }
  const rows = raw.rows;
  return {
    committedVersion: Number(raw.committed_version),
    rows,
    rowCount: rows.length,
    valueCount: rows.reduce((n, r) => n + r.values.length, 0),
  };
}

const BCS_LABEL: Record<string, string> = {
  supply_rate: "Supply",
  install_rate: "Install",
  combined_rate: "Combined",
};

/** A stored value as the dialog shows it. */
export function formatRescanValue(value: unknown): string {
  if (typeof value === "number") return value.toLocaleString("en-IN");
  if (isRecord(value)) {
    const parts = Object.entries(value).map(
      ([k, v]) => `${BCS_LABEL[k] ?? k} ${typeof v === "number" ? v.toLocaleString("en-IN") : String(v)}`,
    );
    return parts.length ? parts.join(" · ") : "0";
  }
  return value == null ? "" : String(value);
}

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

/** The dialog's one-line summary of what confirming will do. */
export function rescanSummary(plan: RescanPlan): string {
  if (plan.rowCount === 0) return "Every merged row on this sheet is already marked and holds no values.";
  const rows = `${plural(plan.rowCount, "merged row", "merged rows")} found.`;
  if (plan.valueCount === 0) return `${rows} ${plan.rowCount === 1 ? "It holds" : "They hold"} no values to clear.`;
  return `${rows} ${plural(plan.valueCount, "value", "values")} on them will be cleared, and kept in their history.`;
}

/** The confirm button's words. */
export function rescanConfirmLabel(plan: RescanPlan): string {
  if (plan.valueCount === 0) return `Mark ${plural(plan.rowCount, "row", "rows")}`;
  return `Mark rows and clear ${plural(plan.valueCount, "value", "values")}`;
}
