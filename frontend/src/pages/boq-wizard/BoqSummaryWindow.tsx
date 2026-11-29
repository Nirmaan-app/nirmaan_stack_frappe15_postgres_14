/**
 * TB-1 THE BOQ SUMMARY WINDOW (owner 29 Nov 13:38 "opening the BoQ summary as a floating modal on the tendering page itself";
 * 19:29 "1a" / "2 a" / "3a"; R2, R7, R8). The SAME block the BoQ's main page shows (`BoqSummaryBlock`: same table, same Area /
 * ticks / Edit / Remove, the same `save_boq_summary_inputs` - no new write path), inside the floating window.
 *
 *   THE CURRENT SHEET'S LINE IS LIVE: it is worked out by the block's own `sheetFigures` from the three reads the pricing page
 *   ALREADY holds (`get_priced_rows`, `get_bcs_state`, `get_sheet_bcs_rates` - the same three the block reads per sheet), so there
 *   is no second load, and it moves after every saved rate (the page refetches its rows after a save). The block skips its own
 *   read of that one sheet.
 *   THE OTHER SHEETS are read once when the window opens, and again on "Refresh" (which also re-reads the summary's inputs).
 *   SPEED (R8, "tendering page ... its responsiveness is extremely critical"): this component is mounted only while the window
 *   is open (closed = 0 work); it is `memo`'d on the page's per-fetch objects, so a page re-render that changes none of them
 *   (a keystroke, a scroll, a toolbar toggle) does not reach it; the live figures are memoised on those objects and computed
 *   from DEFERRED copies (`useDeferredValue`), so the ~10 ms rollup never blocks a keystroke or a scroll frame. No new prop on
 *   `PricingGrid`.
 */
import { memo, useCallback, useDeferredValue, useMemo, useState } from "react";
import { RefreshCw } from "lucide-react";
import { FloatingWindow } from "./FloatingWindow";
import { TENDERING_ACTION_ROW } from "./tenderingTools";
import { BoqSummaryBlock, sheetFigures, useBoqSummary, type SheetFigures } from "./BoqSummaryBlock";
import type { GetBcsStateResponse, GetPricedRowsResponse, GetSheetBcsRatesResponse } from "./boqTypes";

/** The window's title (and the button's words on the page). */
export const BOQ_SUMMARY_WINDOW_TITLE = "BoQ summary";

/**
 * PURE. The current sheet's figures from the page's own three reads, exactly as `useSheetFigures` builds them from its reads
 * (the same `sheetFigures` call); null while a read the figures need has not landed (never a half-read line).
 */
export function liveSheetFigures(priced: GetPricedRowsResponse | null | undefined, state: GetBcsStateResponse | null | undefined,
  rates: GetSheetBcsRatesResponse | null | undefined): SheetFigures | null {
  if (!priced) return null;
  const bcsOn = !!state?.is_ready;
  if (bcsOn && !rates) return null; // the cost side is on but its rows are still loading
  return sheetFigures({ rows: priced.rows ?? [], descriptors: priced.column_descriptors ?? [], formulas: priced.column_formulas ?? [],
    recon: priced.reconciliation_choices ?? [], bcsOn, qtySource: state?.bcs_qty_source ?? null,
    amountSource: state?.bcs_amount_source ?? null, rates: rates?.rows ?? [] });
}

export interface BoqSummaryWindowProps {
  boqId: string;
  sheetName: string;
  /** The page's live `get_priced_rows` message (SWR data: the same object until the next fetch). */
  priced: GetPricedRowsResponse | undefined;
  /** The page's `get_bcs_state` message. */
  bcsState: GetBcsStateResponse | null | undefined;
  /** The page's `get_sheet_bcs_rates` message. */
  bcsRates: GetSheetBcsRatesResponse | null | undefined;
  onClose: () => void;
}

function BoqSummaryWindowImpl({ boqId, sheetName, priced, bcsState, bcsRates, onClose }: BoqSummaryWindowProps) {
  const dPriced = useDeferredValue(priced);
  const dState = useDeferredValue(bcsState);
  const dRates = useDeferredValue(bcsRates);
  const figures = useMemo(() => liveSheetFigures(dPriced, dState, dRates), [dPriced, dState, dRates]);
  const live = useMemo(() => ({ sheet: sheetName, figures }), [sheetName, figures]);
  // "Refresh": the summary's inputs (the same SWR key the block reads, so this is the block's own read) and the other sheets.
  const { mutate } = useBoqSummary(boqId);
  const [refreshToken, setRefreshToken] = useState(0);
  const refresh = useCallback(() => {
    void mutate();
    setRefreshToken((t) => t + 1);
  }, [mutate]);
  const bar = useMemo(() => (
    <button type="button" onClick={refresh} title="Read the other sheets and the summary's inputs again"
      className="inline-flex items-center gap-1 rounded-md border border-border bg-background px-2 py-0.5 text-xs hover:bg-muted focus:outline-none focus:ring-2 focus:ring-ring">
      <RefreshCw className="h-3.5 w-3.5" aria-hidden /> Refresh
    </button>
  ), [refresh]);
  return (
    <FloatingWindow title={BOQ_SUMMARY_WINDOW_TITLE} onClose={onClose} size={{ width: 920, height: 640 }} offset={-24} bar={bar}
      anchorSelector={TENDERING_ACTION_ROW} side="right" testId="boq-summary-window">
      <div className="p-2">
        <BoqSummaryBlock boqId={boqId} live={live} refreshToken={refreshToken} foldable={false} />
      </div>
    </FloatingWindow>
  );
}

/** Memo'd: the page passes per-fetch objects and a stable `onClose`, so its other re-renders never reach the window. */
export const BoqSummaryWindow = memo(BoqSummaryWindowImpl);
