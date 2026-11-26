/**
 * MergedRescanDialog -- "Re-scan merges" on a committed sheet (spec #1773, ticket #1778). DRAFT for
 * owner approval.
 *
 * A view over `useMergedRescan`, which the page owns: the plan lists every merged row the workbook
 * shows that is not yet marked or still holds a value, grouped by row with each value and the count.
 * Nothing changes until the confirm; the server refuses when anything on the list changed since.
 * A refusal -- a changed list, the pricing lock held by someone else, a BoQ with no workbook,
 * frozen categories -- is shown in the dialog in the server's words.
 */
import { AlertTriangle, Loader2 } from "lucide-react";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { formatRescanValue, rescanConfirmLabel, rescanSummary } from "./mergedRescan";
import type { MergedRescan } from "./useMergedRescan";

interface MergedRescanDialogProps {
  rescan: MergedRescan;
  /** Called after a successful write, with the one-line result to show on the page. */
  onApplied: (message: string) => void;
}

export function MergedRescanDialog({ rescan, onApplied }: MergedRescanDialogProps) {
  const { isOpen, plan, loading, applying, error, close, apply } = rescan;

  const confirm = async () => {
    const result = await apply();
    if (result) {
      onApplied(
        `Re-scan done: ${result.rows_marked} merged rows marked, ${result.values_superseded} values cleared.`,
      );
    }
  };

  return (
    <Dialog open={isOpen} onOpenChange={(o) => { if (!o && !applying) close(); }}>
      <DialogContent className="flex max-h-[85vh] max-w-2xl flex-col">
        <DialogHeader className="shrink-0">
          <DialogTitle>Re-scan merges</DialogTitle>
          <DialogDescription>
            Reads the client's workbook again and finds the rows whose Unit, Qty, Rate or Amount the
            client merged into the row above. Those rows are priced on their top row, so the values
            below are cleared from them.
          </DialogDescription>
        </DialogHeader>

        <div className="min-h-0 flex-1 overflow-y-auto space-y-3 pr-1">
          {loading && (
            <p className="flex items-center gap-2 text-sm text-muted-foreground">
              <Loader2 className="h-4 w-4 animate-spin" /> Reading the workbook…
            </p>
          )}

          {error && (
            <div
              role="alert"
              className="flex items-start gap-2 rounded-md border border-red-300 bg-red-50 px-3 py-2 text-sm text-red-900 dark:border-red-800 dark:bg-red-950/40 dark:text-red-100"
            >
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
              <span>{error}</span>
            </div>
          )}

          {plan && (
            <>
              <p className="text-sm font-medium" data-testid="rescan-summary">{rescanSummary(plan)}</p>
              <ul className="space-y-2">
                {plan.rows.map((row) => (
                  <li key={row.excel_row} className="rounded-md border px-3 py-2" data-testid="rescan-row">
                    <div className="flex flex-wrap items-baseline gap-x-2 text-sm">
                      <span className="font-semibold">Row {row.excel_row}</span>
                      <span className="text-muted-foreground">merged into row {row.merged_into_row}</span>
                      {row.description && (
                        <span className="min-w-0 basis-full truncate text-xs text-muted-foreground" title={row.description}>
                          {row.description}
                        </span>
                      )}
                    </div>
                    {row.values.length > 0 ? (
                      <dl className="mt-1 grid grid-cols-[minmax(0,1fr)_auto] gap-x-4 gap-y-0.5 text-xs">
                        {row.values.map((v) => (
                          <div key={`${v.layer}:${v.record}:${v.field}`} className="contents">
                            <dt className="text-muted-foreground">{v.label}</dt>
                            <dd className="text-right font-mono">{formatRescanValue(v.value)}</dd>
                          </div>
                        ))}
                      </dl>
                    ) : (
                      <p className="mt-1 text-xs text-muted-foreground">No values: the row is only marked.</p>
                    )}
                  </li>
                ))}
              </ul>
            </>
          )}
        </div>

        <DialogFooter className="shrink-0">
          <Button variant="outline" onClick={close} disabled={applying}>
            {plan && plan.rowCount === 0 ? "Close" : "Cancel"}
          </Button>
          {plan && plan.rowCount > 0 && (
            <Button variant="destructive" onClick={() => void confirm()} disabled={applying}>
              {applying && <Loader2 className="h-4 w-4 animate-spin" />}
              {rescanConfirmLabel(plan)}
            </Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
