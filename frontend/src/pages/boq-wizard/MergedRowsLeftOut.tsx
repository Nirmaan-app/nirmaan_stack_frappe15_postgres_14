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
