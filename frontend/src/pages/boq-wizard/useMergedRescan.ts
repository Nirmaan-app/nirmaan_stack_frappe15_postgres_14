/**
 * useMergedRescan -- owns Re-scan merges' two calls (spec #1773, ticket #1778): `open()` fetches the
 * plan from the click that opens the dialog (never from an effect watching the open flag), and
 * `apply()` posts the rows back exactly as they arrived.
 */
import { useCallback, useState } from "react";
import { useFrappePostCall } from "@/lib/frappe";
import { getFrappeErrorText } from "@/utils/frappeErrors";
import {
  MERGED_RESCAN_APPLY_METHOD,
  MERGED_RESCAN_PLAN_METHOD,
  parseRescanPlan,
  type RescanPlan,
} from "./mergedRescan";

interface ApplyResult {
  rows_marked: number;
  values_superseded: number;
}

/** The dialog's state and the two actions that change it. */
export interface MergedRescan {
  isOpen: boolean;
  plan: RescanPlan | null;
  loading: boolean;
  applying: boolean;
  error: string | null;
  open: () => void;
  close: () => void;
  apply: () => Promise<ApplyResult | null>;
}

export function useMergedRescan(boqId: string, sheetName: string): MergedRescan {
  const { call: planCall } = useFrappePostCall<{ message: unknown }>(MERGED_RESCAN_PLAN_METHOD);
  const { call: applyCall } = useFrappePostCall<{ message: ApplyResult }>(MERGED_RESCAN_APPLY_METHOD);
  const [isOpen, setIsOpen] = useState(false);
  const [plan, setPlan] = useState<RescanPlan | null>(null);
  const [loading, setLoading] = useState(false);
  const [applying, setApplying] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const open = useCallback(() => {
    setIsOpen(true);
    setPlan(null);
    setError(null);
    setLoading(true);
    planCall({ boq_name: boqId, sheet_name: sheetName })
      .then((res) => setPlan(parseRescanPlan(res.message)))
      .catch((e: unknown) => setError(getFrappeErrorText(e) || "Could not re-scan this sheet's workbook."))
      .finally(() => setLoading(false));
  }, [planCall, boqId, sheetName]);

  const close = useCallback(() => setIsOpen(false), []);

  const apply = useCallback(async (): Promise<ApplyResult | null> => {
    if (!plan) return null;
    setApplying(true);
    setError(null);
    try {
      const res = await applyCall({
        boq_name: boqId,
        sheet_name: sheetName,
        committed_version: plan.committedVersion,
        rows: JSON.stringify(plan.rows),
      });
      setIsOpen(false);
      return res.message;
    } catch (e) {
      setError(getFrappeErrorText(e) || "Could not apply the re-scan. Nothing was changed.");
      return null;
    } finally {
      setApplying(false);
    }
  }, [applyCall, plan, boqId, sheetName]);

  return { isOpen, plan, loading, applying, error, open, close, apply };
}
