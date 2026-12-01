import type { Filter, FrappeDoc } from "@/lib/frappe";
import type { LinkedInflowEntry } from "@/pages/ProjectInvoices/config/projectInvoices.config";
import type { ProjectInflows } from "@/types/NirmaanStack/ProjectInflows";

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
 * `!= ""` is the SDK-typed form of "is set" (its operator types have no `is`): the SQL
 * `invoice != ''` also leaves out NULL, so both select the same rows.
 */
export const LINKED_INFLOWS_FILTERS: Filter<FrappeDoc<ProjectInflows>>[] = [["invoice", "!=", ""]];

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
