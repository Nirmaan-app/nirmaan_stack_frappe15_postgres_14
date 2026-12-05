import { format, formatISO, parseISO } from "date-fns";

import { formatToCompactRupee } from "@/utils/FormatPrice";

/**
 * Reports → Audit View: the pure rules behind the tab (F4). The column set of each table and the summary-strip
 * sums. The rows come from `api/reports/audit_view.get_audit_view_rows`; every key is always present, null where
 * n/a. Invoices and Payments hold project and non-project rows in one table, told apart by the Report Type column
 * (owner 2026-12-02: it replaced the All Project View / Non Project View select). Orders is project data only.
 */

export type AuditTab = "orders" | "invoices" | "payments";
export type AuditAgainst = "PO" | "WO" | "Project Expense" | "Non-Project Expense";
/** The Report Type column: "Non Project data" for a Non-Project Expense, "Project data" for the rest. */
export type AuditReportType = "Project data" | "Non Project data";

/** One PO / WO, dated by its created date. Project view only. */
export interface AuditOrderRow {
  against: "PO" | "WO";
  id: string;
  project: string | null;
  project_name: string | null;
  vendor: string | null;
  vendor_name: string | null;
  /** The vendor record's Vendor Code (read from its GSTIN); null with no vendor or no GSTIN. */
  vendor_code: string | null;
  date: string | null;
  excl_gst: number | null;
  gst: number | null;
  incl_gst: number | null;
  total_invoiced: number | null;
}

/** One approved invoice (credit notes are negative), dated by its invoice date. */
export interface AuditInvoiceRow {
  report_type: AuditReportType;
  against: AuditAgainst;
  id: string;
  invoice_no: string | null;
  project: string | null;
  project_name: string | null;
  vendor: string | null;
  vendor_name: string | null;
  /** The vendor record's Vendor Code (read from its GSTIN); null with no vendor or no GSTIN. */
  vendor_code: string | null;
  /** The vendor record's GST number and PAN; null with no vendor (expenses) or when blank. */
  vendor_gst: string | null;
  vendor_pan: string | null;
  /**
   * Nirmaan Billing GST: the name of our own Project GST the invoice is billed to (Noida / Gurugram / Bengaluru).
   * A PO / WO's own Project GST, else its project's, else Bengaluru; a Project Expense its project's, else
   * Bengaluru; a Non-Project Expense always Bengaluru (server: `audit_view.billing_gstin`).
   */
  billing_gst: string | null;
  expense_type: string | null;
  /** An expense's description, shown in the Against column; null on a PO / WO invoice. */
  description: string | null;
  date: string | null;
  /** The day the invoice (or expense) record was made in Nirmaan; `date` is the date on the bill. */
  created_on: string | null;
  /** Excl GST and GST as typed on upload; null when not typed (old invoices, before Sep 2026) and on expenses. */
  invoice_excl_gst: number | null;
  invoice_gst: number | null;
  /** The invoice incl GST. */
  invoice_amount: number | null;
  /** The PO / WO's created date; null for an expense. */
  order_date: string | null;
  /** The attached invoice file's URL (site-relative), or null when no file is attached. */
  invoice_url: string | null;
}

/** One paid payment, dated by its payment date. `tds` is null for an expense (no TDS field). */
export interface AuditPaymentRow {
  report_type: AuditReportType;
  against: AuditAgainst;
  id: string;
  project: string | null;
  project_name: string | null;
  vendor: string | null;
  vendor_name: string | null;
  /** The vendor record's Vendor Code (read from its GSTIN); null with no vendor or no GSTIN. */
  vendor_code: string | null;
  expense_type: string | null;
  /** An expense's description, shown in the Against column; null on a PO / WO payment. */
  description: string | null;
  date: string | null;
  utr: string | null;
  amount_paid: number | null;
  tds: number | null;
  net_paid: number | null;
  is_gst_payment: boolean;
  order_date: string | null;
}

export type AuditRow = AuditOrderRow | AuditInvoiceRow | AuditPaymentRow;

/**
 * A row as the table holds it: `name` is a client-side key (the table hook needs one), unique even
 * when one PO has several invoices or payments. Added by `useAuditViewData`, never sent by the server.
 */
export type AuditTableRow = AuditRow & { name: string };

/** `get_audit_view_summary`: the three tab cards' figures. */
export interface AuditViewSummary {
  orders: { count: number; incl_gst: number; total_invoiced: number; by_against: AuditByAgainst };
  invoices: { count: number; invoice_amount: number; by_against: AuditByAgainst };
  payments: { count: number; amount_paid: number; tds: number; net_paid: number; by_against: AuditByAgainst };
}

/** The tab's headline figure per Against (orders incl. GST, invoices amount, payments net paid). */
export type AuditByAgainst = Partial<Record<AuditAgainst, number>>;

export const AUDIT_TABS: readonly AuditTab[] = ["orders", "invoices", "payments"];

/** The URL param that keeps the open tab card. */
export const AUDIT_TAB_PARAM = "audit_tab";

/**
 * Set ("1") while step 1 is done on this page, so a refresh keeps it. The shared report date stores a preset or
 * custom range in the URL but nothing for ALL, so without this a refreshed page could not tell "ALL picked"
 * from "nothing picked yet" and dropped the range and the open tab.
 */
export const AUDIT_RANGE_PARAM = "audit_range";

/** Whether step 1 counts as done when the page loads: a range in the URL, or ALL picked here before a refresh. */
export const auditRangeChosenAtLoad = (selectionKind: string, rangeParam: string | null | undefined): boolean =>
  selectionKind !== "all" || rangeParam === "1";

/**
 * Whether a row's own record name (`id`: the PO / WO number, or the expense's name) contains the search text, in any
 * case. The table's search also reads this, since the Against column shows an expense's description, not its name
 * (PR #1736 walk: searching qs21qubbrb found 0 rows).
 */
export const auditIdMatches = (id: string | null | undefined, search: unknown): boolean => {
  const term = String(search ?? "").trim().toLowerCase();
  return term !== "" && !!id && id.toLowerCase().includes(term);
};

interface AuditTabMeta {
  title: string;
  /** The date each tab is dated by, lower case ("Dated by <basis>"). */
  basis: string;
  /** What each tab's scope leaves out, for the context line. */
  scope: string;
}

export const AUDIT_TAB_META: Record<AuditTab, AuditTabMeta> = {
  orders: { title: "Orders", basis: "created date", scope: "PO status not Inactive, Cancelled or Merged" },
  invoices: { title: "Invoices", basis: "invoice date", scope: "Approved invoices only" },
  payments: { title: "Payments", basis: "payment date", scope: "Paid only" },
};

/** What the context line says the tab covers: Orders "PO + WO" (project data only: a non-project expense has no
 *  order). Invoices and Payments show nothing here (owner 2026-12-02): their Report Type column tells the two apart. */
export const auditTabSources = (tab: AuditTab): string | null => (tab === "orders" ? "PO + WO" : null);

/** The tab to open from the URL's `audit_tab`. An unknown or missing value opens Orders. */
export const resolveAuditTab = (raw: string | null | undefined): AuditTab => AUDIT_TABS.find((t) => t === raw) ?? "orders";

/** A table column of the Audit View: its key (the column id) and its header. */
export type AuditColumnKey =
  | "report_type"
  | "against"
  | "id"
  | "invoice_no"
  | "project"
  | "vendor_code"
  | "vendor"
  | "vendor_gst"
  | "vendor_pan"
  | "billing_gst"
  | "expense_type"
  | "date"
  | "created_on"
  | "utr"
  | "excl_gst"
  | "gst"
  | "incl_gst"
  | "total_invoiced"
  | "invoice_excl_gst"
  | "invoice_gst"
  | "invoice_amount"
  | "amount_paid"
  | "tds"
  | "net_paid";

export interface AuditColumnSpec {
  key: AuditColumnKey;
  label: string;
}

/**
 * The columns of one table, in order. No status column anywhere. Invoices and Payments open with Report Type
 * (Project data / Non Project data); then Type and Against, as on the Payments page. A non-project row has no
 * Project, Vendor, Vendor GST or PAN ("—"). The UTR column reads "UTR / Ref": a PO / WO payment's UTR, an expense's
 * payment ref.
 */
export const auditColumnSpecs = (tab: AuditTab): AuditColumnSpec[] => {
  // As on the Payments page: Type = the PO / WO / Expense pill with the expense type under it; Against = the
  // PO / WO number, or the expense's description. The keys stay `against` / `id` (URL-synced filters).
  const reportType: AuditColumnSpec = { key: "report_type", label: "Report Type" };
  const against: AuditColumnSpec = { key: "against", label: "Type" };
  const id: AuditColumnSpec = { key: "id", label: "Against" };
  // Vendor Code right before Vendor, on every tab (owner 2026-12-05).
  const who: AuditColumnSpec[] = [
    { key: "project", label: "Project" },
    { key: "vendor_code", label: "Vendor Code" },
    { key: "vendor", label: "Vendor" },
  ];

  if (tab === "orders") {
    return [
      against, id, ...who,
      { key: "date", label: "Created date" },
      { key: "excl_gst", label: "Excl. GST" },
      { key: "gst", label: "GST" },
      { key: "incl_gst", label: "Incl. GST" },
      { key: "total_invoiced", label: "Total Invoiced" },
    ];
  }
  if (tab === "invoices") {
    // Owner 2026-12-02: the vendor's GST / PAN, Nirmaan's billing GST, the record's created day and the typed split.
    return [
      reportType, against, id,
      { key: "invoice_no", label: "Invoice No." },
      ...who,
      { key: "vendor_gst", label: "Vendor GST" },
      { key: "vendor_pan", label: "Vendor PAN" },
      { key: "billing_gst", label: "Nirmaan Billing GST" },
      { key: "date", label: "Invoice date" },
      { key: "created_on", label: "Created On" },
      { key: "invoice_excl_gst", label: "Invoiced excl GST" },
      { key: "invoice_gst", label: "GST Amount" },
      { key: "invoice_amount", label: "Invoice incl GST" },
    ];
  }
  return [
    reportType, against, id, ...who,
    { key: "date", label: "Payment date" },
    { key: "utr", label: "UTR / Ref" },
    { key: "amount_paid", label: "Amount Paid" },
    { key: "tds", label: "TDS" },
    { key: "net_paid", label: "Net Paid" },
  ];
};

/** The date part of a "YYYY-MM-DD" or "YYYY-MM-DD HH:MM:SS" string; null when blank. */
const datePart = (value: string | null | undefined): string | null => {
  const d = (value ?? "").trim().slice(0, 10);
  return d.length === 10 ? d : null;
};

/**
 * True when the row's order was created before the selected range: it is listed because its invoice
 * or payment date is inside the range. Never true without a from-date (ALL) or without an order date.
 * The table's "Order created / Order outside range" line that read it is hidden for now (owner
 * 2026-11-20); kept, with its tests, so the line can come back. Rows still carry `order_date`.
 */
export const isOrderOutsideRange = (
  orderDate: string | null | undefined,
  fromDate: string | null | undefined,
): boolean => {
  const order = datePart(orderDate);
  const from = datePart(fromDate);
  return !!order && !!from && order < from;
};

/** A DateRange end as the API's "YYYY-MM-DD"; undefined when unset (an unbounded side). */
export const toAuditApiDate = (d: Date | undefined | null): string | undefined =>
  d ? formatISO(d, { representation: "date" }) : undefined;

/** The range for the context line: "01-Apr-2026 – 30-Apr-2026", "From 01-Apr-2026", or "All dates". */
export const auditRangeLabel = (from?: string, to?: string): string => {
  const show = (d: string) => format(parseISO(d), "dd-MMM-yyyy");
  if (from && to) return from === to ? show(from) : `${show(from)} – ${show(to)}`;
  if (from) return `From ${show(from)}`;
  if (to) return `Until ${show(to)}`;
  return "All dates";
};

/** A money figure as a finite number: null, undefined and NaN count as 0. */
const money = (v: number | null | undefined): number => (typeof v === "number" && Number.isFinite(v) ? v : 0);

const sum = <T>(rows: readonly T[], get: (r: T) => number | null | undefined): number =>
  rows.reduce((s, r) => s + money(get(r)), 0);

/** Invoiced as a % of order value, to 1 decimal; null when the order value is 0 (no % to show). */
export const invoicedPercent = (invoiced: number, orderValue: number): number | null =>
  orderValue ? Math.round((invoiced / orderValue) * 1000) / 10 : null;

export interface AuditOrdersSummary {
  count: number;
  exclGst: number;
  gst: number;
  inclGst: number;
  totalInvoiced: number;
  invoicedPct: number | null;
}

export const summariseAuditOrders = (rows: readonly AuditOrderRow[]): AuditOrdersSummary => {
  const inclGst = sum(rows, (r) => r.incl_gst);
  const totalInvoiced = sum(rows, (r) => r.total_invoiced);
  return {
    count: rows.length,
    exclGst: sum(rows, (r) => r.excl_gst),
    gst: sum(rows, (r) => r.gst),
    inclGst,
    totalInvoiced,
    invoicedPct: invoicedPercent(totalInvoiced, inclGst),
  };
};

export interface AuditInvoicesSummary {
  count: number;
  /** Credit notes are negative, so they net off. */
  invoiceAmount: number;
}

export const summariseAuditInvoices = (rows: readonly AuditInvoiceRow[]): AuditInvoicesSummary => ({
  count: rows.length,
  invoiceAmount: sum(rows, (r) => r.invoice_amount),
});

export interface AuditPaymentsSummary {
  count: number;
  amountPaid: number;
  tds: number;
  netPaid: number;
  /** True when no row has a TDS figure (all expenses): the card shows "—" for TDS. */
  noTds: boolean;
  /** Rows with no TDS field (expenses), for the card's note. */
  rowsWithoutTds: number;
  /** WO GST paid as its own row. */
  gstPayments: number;
}

/** Amount paid + TDS = Net paid, summed from the rows; Net paid is the server's figure per row. */
export const summariseAuditPayments = (rows: readonly AuditPaymentRow[]): AuditPaymentsSummary => {
  const rowsWithoutTds = rows.filter((r) => r.tds === null || r.tds === undefined).length;
  return {
    count: rows.length,
    amountPaid: sum(rows, (r) => r.amount_paid),
    tds: sum(rows, (r) => r.tds),
    netPaid: sum(rows, (r) => r.net_paid),
    noTds: rows.length > 0 && rowsWithoutTds === rows.length,
    rowsWithoutTds,
    gstPayments: rows.filter((r) => r.is_gst_payment === true).length,
  };
};

/** The value an empty Vendor Code / Vendor GST / Vendor PAN cell filters as (the cell itself shows "—"; an export leaves it empty). */
export const AUDIT_BLANK = "N/A";

/**
 * The Invoices columns whose filter offers an "N/A" choice for empty cells. Nirmaan Billing GST is not one: it is never
 * empty, since the server falls back to Bengaluru (`audit_view.billing_gstin`).
 */
export const AUDIT_BLANK_FACETS: ReadonlySet<string> = new Set<AuditColumnKey>(["vendor_code", "vendor_gst", "vendor_pan"]);

/**
 * Faceted-filter options from the loaded rows: "<value> (<count>)", sorted. Blanks are left out, unless `withBlank`:
 * then they count as one "N/A" option (the column's accessor must return `AUDIT_BLANK` for a blank cell).
 */
export const auditFacetOptions = <T>(
  rows: readonly T[],
  get: (r: T) => string | null | undefined,
  withBlank = false,
): { label: string; value: string }[] => {
  const counts = new Map<string, number>();
  for (const r of rows) {
    const v = get(r) || (withBlank ? AUDIT_BLANK : "");
    if (v) counts.set(v, (counts.get(v) ?? 0) + 1);
  }
  return [...counts.entries()]
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([value, n]) => ({ label: `${value} (${n})`, value }));
};

/**
 * Facet options plus any picked value they no longer hold, as "<value> (0)": when another filter leaves no row with a
 * picked value, it stays listed (and ticked) so it can be unticked, instead of becoming an invisible filter.
 */
export const auditKeepPickedOptions = (
  options: { label: string; value: string }[],
  picked: readonly string[],
): { label: string; value: string }[] => {
  const have = new Set(options.map((o) => o.value));
  const missing = picked.filter((v) => !have.has(v)).map((value) => ({ label: `${value} (0)`, value }));
  return missing.length ? [...options, ...missing] : options;
};

/**
 * One small badge per active table filter, plus the search, for the context line (owner 2026-12-02): "Report Type:
 * Project data", "Type: PO, WO", "Vendor: Apex Steel, +2 more", "Search: “apex”". The summary cards count only the
 * rows these leave. `titles` maps a column id to its filter's title (Type for `against`).
 */
export const auditFilterBadges = (
  filters: readonly { id: string; value: unknown }[],
  titles: Readonly<Record<string, string>>,
  search?: string | null,
): string[] => {
  const badges = filters.flatMap((f) => {
    const values = (Array.isArray(f.value) ? f.value : [f.value]).map((v) => String(v ?? "").trim()).filter(Boolean);
    if (values.length === 0) return [];
    const shown = values.length <= 2 ? values.join(", ") : `${values[0]}, +${values.length - 1} more`;
    return [`${titles[f.id] ?? f.id}: ${shown}`];
  });
  const term = (search ?? "").trim();
  return term ? [...badges, `Search: “${term}”`] : badges;
};

/** The tab cards' short headline figure ("₹3.23 Cr"); the formatter lives in utils/FormatPrice (rule R1). */
export const compactRupees = formatToCompactRupee;

/** Share of a total as a % to 1 decimal; 0 when the total is 0 (bars and legends never divide by 0). */
export const sharePercent = (part: number, total: number): number =>
  total ? Math.round((part / total) * 1000) / 10 : 0;

export interface AuditBreakdownItem {
  key: string;
  count: number;
  value: number;
}

/**
 * Rows grouped by `getKey` with their count and summed `getValue`, largest value first (ties by key).
 * With `order`, the keys come in that order instead and a missing key is listed with 0 (the By type card
 * always shows every type of the tab). Blank keys group as "Other".
 */
export const auditBreakdown = <T>(
  rows: readonly T[],
  getKey: (r: T) => string | null | undefined,
  getValue: (r: T) => number | null | undefined,
  order?: readonly string[],
): AuditBreakdownItem[] => {
  const by = new Map<string, AuditBreakdownItem>();
  for (const r of rows) {
    const key = getKey(r) || "Other";
    const item = by.get(key) ?? { key, count: 0, value: 0 };
    const v = Number(getValue(r));
    item.count += 1;
    item.value += Number.isFinite(v) ? v : 0;
    by.set(key, item);
  }
  if (order) return order.map((key) => by.get(key) ?? { key, count: 0, value: 0 });
  return [...by.values()].sort((a, b) => b.value - a.value || a.key.localeCompare(b.key));
};

/** The two Report Type values, in card order (Project data first). */
export const AUDIT_REPORT_TYPES: readonly AuditReportType[] = ["Project data", "Non Project data"];

/**
 * A tab's figure split by Report Type, both always listed (₹0 too), with each one's row count. The amounts are the
 * plain sums (a credit note counts negative), so the two add up to the card's own figure.
 */
export const auditReportTypeSplit = <T extends { report_type: AuditReportType }>(
  rows: readonly T[],
  getValue: (r: T) => number | null | undefined,
): AuditBreakdownItem[] => auditBreakdown(rows, (r) => r.report_type, getValue, AUDIT_REPORT_TYPES);

/** The Against values a tab can hold, in card order. */
export const auditAgainstFor = (tab: AuditTab): AuditAgainst[] =>
  tab === "orders" ? ["PO", "WO"] : ["PO", "WO", "Project Expense", "Non-Project Expense"];
