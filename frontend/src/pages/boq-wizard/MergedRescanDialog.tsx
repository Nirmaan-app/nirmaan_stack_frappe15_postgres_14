/**
 * MergedRescanDialog -- "Re-scan merges" on a committed sheet (spec #1773, ticket #1778). DRAFT for
 * owner approval.
 *
 * Opening it asks the server to read the BoQ's workbook again and list every merged row that is
 * not yet marked or still holds a value, with every value on it (get_merged_rescan_plan). Nothing
 * changes until the user confirms; the confirm sends the list back unchanged and the server
 * refuses when anything on it changed since (apply_merged_rescan). A refusal -- a changed list,
 * the pricing lock held by someone else, a BoQ with no workbook, frozen categories -- is shown in
 * the dialog in the server's words.
 */
import { useEffect, useState } from "react";
import { AlertTriangle, Loader2 } from "lucide-react";
import { useFrappePostCall } from "@/lib/frappe";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { getFrappeErrorText } from "@/utils/frappeErrors";
import {
  MERGED_RESCAN_APPLY_METHOD,
  MERGED_RESCAN_PLAN_METHOD,
  formatRescanValue,
  parseRescanPlan,
  rescanConfirmLabel,
  rescanSummary,
  type RescanPlan,
} from "./mergedRescan";

interface MergedRescanDialogProps {
  open: boolean;
  boqId: string;
  sheetName: string;
  onClose: () => void;
  /** Called after a successful write, with the one-line result to show on the page. */
  onApplied: (message: string) => void;
}

export function MergedRescanDialog({ open, boqId, sheetName, onClose, onApplied }: MergedRescanDialogProps) {
  const { call: planCall } = useFrappePostCall<{ message: unknown }>(MERGED_RESCAN_PLAN_METHOD);
  const { call: applyCall } = useFrappePostCall<{ message: { rows_marked: number; values_superseded: number } }>(
    MERGED_RESCAN_APPLY_METHOD,
  );
  const [plan, setPlan] = useState<RescanPlan | null>(null);
  const [loading, setLoading] = useState(false);
  const [applying, setApplying] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    setPlan(null);
    setError(null);
    setLoading(true);
    planCall({ boq_name: boqId, sheet_name: sheetName })
      .then((res) => {
        if (!cancelled) setPlan(parseRescanPlan(res.message));
      })
      .catch((e: unknown) => {
        if (!cancelled) setError(getFrappeErrorText(e) || "Could not re-scan this sheet's workbook.");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [open, boqId, sheetName, planCall]);

  const apply = async () => {
    if (!plan) return;
    setApplying(true);
    setError(null);
    try {
      const res = await applyCall({
        boq_name: boqId,
        sheet_name: sheetName,
        committed_version: plan.committedVersion,
        rows: JSON.stringify(plan.rows),
      });
      const { rows_marked, values_superseded } = res.message;
      onApplied(`Re-scan done: ${rows_marked} merged rows marked, ${values_superseded} values cleared.`);
    } catch (e) {
      setError(getFrappeErrorText(e) || "Could not apply the re-scan. Nothing was changed.");
    } finally {
      setApplying(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={(o) => { if (!o && !applying) onClose(); }}>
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
          <Button variant="outline" onClick={onClose} disabled={applying}>
            {plan && plan.rowCount === 0 ? "Close" : "Cancel"}
          </Button>
          {plan && plan.rowCount > 0 && (
            <Button variant="destructive" onClick={() => void apply()} disabled={applying}>
              {applying && <Loader2 className="h-4 w-4 animate-spin" />}
              {rescanConfirmLabel(plan)}
            </Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
