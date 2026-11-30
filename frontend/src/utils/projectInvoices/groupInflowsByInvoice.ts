import type { LinkedInflowEntry } from "@/pages/ProjectInvoices/config/projectInvoices.config";

/** The `Project Inflows` fields the Inflows column reads. */
export interface InflowAgainstInvoice {
  name: string;
  invoice?: string | null;
  utr?: string;
  amount?: number | string | null;
  payment_date?: string;
  inflow_attachment?: string;
}

/**
 * The Project Invoices sheet's inflow fetch: every inflow paid against any invoice, not only the
 * visible page's. The sheet's Export writes every invoice and reads its Inflows column from this
 * list, so a page-scoped fetch wrote "--" for each invoice past page 1. Few inflows name an invoice.
 */
export const LINKED_INFLOWS_FILTERS: [string, string, string][] = [["invoice", "is", "set"]];

/**
 * Groups inflows by the Project Invoice they were paid against (one invoice can be paid in several
 * inflows). Inflows with no `invoice` are left out. A non-numeric `amount` becomes `undefined`.
 */
export const groupInflowsByInvoice = (
  inflows: readonly InflowAgainstInvoice[] | undefined
): Map<string, LinkedInflowEntry[]> => {
  const grouped = new Map<string, LinkedInflowEntry[]>();
  (inflows ?? []).forEach((inf) => {
    if (!inf.invoice) return;
    const list = grouped.get(inf.invoice) ?? [];
    list.push({
      name: inf.name,
      utr: inf.utr,
      inflow_attachment: inf.inflow_attachment,
      amount: typeof inf.amount === "number" ? inf.amount : Number(inf.amount) || undefined,
      payment_date: inf.payment_date,
    });
    grouped.set(inf.invoice, list);
  });
  return grouped;
};
