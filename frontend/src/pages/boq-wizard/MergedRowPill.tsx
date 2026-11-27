import { Merge } from "lucide-react";

import { mergedRowBadge } from "./mergedRows";

interface MergedRowPillProps {
  /** The top row this row is merged into (`merged_into_row`); 0, null or absent = not a merged row. */
  mergedIntoRow?: number | null;
}

/**
 * Spec #1773: the grey "Merged into row N" pill at the start of a merged row's Description cell, with
 * its hover text. One component for the review screen and the pricing editor, so the reason shows
 * the same way on both, and without a hover (touch screens have none). Renders nothing on any other row.
 */
export function MergedRowPill({ mergedIntoRow }: MergedRowPillProps) {
  const badge = mergedRowBadge({ merged_into_row: mergedIntoRow });
  if (!badge) return null;
  return (
    <span
      title={badge.title}
      className="mr-1.5 inline-flex items-center gap-1 rounded-full bg-slate-100 dark:bg-slate-800 px-2 py-0.5 text-[10px] font-medium leading-none text-slate-600 dark:text-slate-300 whitespace-nowrap not-italic align-middle"
    >
      <Merge className="h-3 w-3" aria-hidden />
      {badge.label}
    </span>
  );
}

/**
 * Spec #1773 review: the priced downloads' result-note box naming, per sheet, what the download left
 * out because it sits on a merged row (`mergedRowLeftOutLines`). Neutral, not a warning: leaving
 * them out is the rule, each merged item is priced on its top row. Renders nothing when no line.
 */
export function MergedRowsLeftOut({ lines }: { lines: string[] }) {
  if (lines.length === 0) return null;
  return (
    <div className="rounded-md border px-3 py-2">
      <p className="text-sm font-medium">Merged rows (each item is priced on its top row):</p>
      <ul className="mt-1.5 space-y-0.5 pl-4 text-sm text-muted-foreground">
        {lines.map((line) => (
          <li key={line}>&middot; {line}</li>
        ))}
      </ul>
    </div>
  );
}
