import { ColumnDef, HeaderContext } from "@tanstack/react-table";
import { DataTableColumnHeader } from "@/components/data-table/data-table-column-header";
import { Badge } from "@/components/ui/badge";
import { ExpenseBankLinesPopover } from "@/pages/ProjectPayments/components/ExpenseBankLinesPopover";
import { OrderDetailLink } from "@/pages/ProjectPayments/components/OrderDetailLink";
import { formatDate } from "@/utils/FormatDate";
import { formatForReport, formatToRoundedIndianRupee } from "@/utils/FormatPrice";
import { facetedFilterFn } from "@/utils/tableFilters";
import SITEURL from "@/constants/siteURL";
import { cn } from "@/lib/utils";
import {
  AUDIT_BLANK,
  AuditAgainst,
  AuditColumnKey,
  AuditColumnSpec,
  AuditReportType,
  AuditRow,
  AuditTab,
  AuditTableRow,
  auditColumnSpecs,
} from "../../utils/auditView";

/** Reads one key of any tab's row: each key is present on its own tab's rows, null where n/a. */
const field = (row: AuditRow, key: string): unknown => (row as unknown as Record<string, unknown>)[key];

/** The Report Type badge: project data in sky (the app's report-tab colour), non-project data in plain slate. */
export const REPORT_TYPE_CLASSES: Record<AuditReportType, string> = {
  "Project data": "border-sky-200 bg-sky-50 text-sky-700",
  "Non Project data": "border-slate-200 bg-card text-slate-600",
};

export const AGAINST_CLASSES: Record<AuditAgainst, string> = {
  PO: "border-blue-200 bg-blue-50 text-blue-700",
  WO: "border-violet-200 bg-violet-50 text-violet-700",
  "Project Expense": "border-amber-200 bg-amber-50 text-amber-800",
  "Non-Project Expense": "border-slate-200 bg-slate-100 text-slate-700",
};

const text = (row: AuditRow, key: string): string | null => {
  const v = field(row, key);
  return typeof v === "string" && v !== "" ? v : null;
};

const num = (row: AuditRow, key: string): number | null => {
  const v = field(row, key);
  return typeof v === "number" && Number.isFinite(v) ? v : null;
};

const Dash = () => <span className="text-muted-foreground">—</span>;

/** A stored file URL is site-relative ("/private/files/…"); a full URL (cloud storage) is used as is. */
const fileHref = (url: string) => (/^https?:\/\//.test(url) ? url : SITEURL + url);

const isOrder = (row: AuditRow) => row.against === "PO" || row.against === "WO";

/** An expense's description up to its first line break (what follows is often bank details), as on the Payments page. */
const firstLine = (description: string | null): string => (description ?? "").split("\n")[0].trim();

/** What the Against column shows: the PO / WO number, or the expense's description (its record name if it has none). */
const againstText = (row: AuditRow): string => (isOrder(row) ? row.id : firstLine(text(row, "description")) || row.id);

/** The headline money column of each tab, in bold. */
const HEADLINE: AuditColumnKey[] = ["incl_gst", "invoice_amount", "net_paid"];

/**
 * Column widths (px). The shared table is `table-fixed` and gives every column 150px unless told
 * otherwise, which overflowed long headers and pushed the money columns off-screen. Each width fits its header
 * (filter icon + title + sort arrow, Inter 14px medium) and its widest value plus the cell's 16px padding, measured
 * in Chrome 2026-12-02. Invoices and Payments are wider than the table's ~1,094px on a 1440px screen with the
 * sidebar open, so they scroll sideways. A date column needs ~132px for "Payment date" plus its sort arrow.
 */
const WIDTH: Record<AuditColumnKey, number> = {
  report_type: 150,
  // Fits the widest pill, "Non-Project Expense" (~140px with the cell padding), now that it shares the table.
  against: 160,
  id: 170,
  invoice_no: 130,
  // Wide enough that a whole name shows (owner 2026-12-02): on localhost 99% of project names are <= 42 characters
  // and vendor names <= 48, about two lines here. Longer ones wrap onto a third line rather than being cut off.
  project: 250,
  vendor_code: 140,
  vendor: 270,
  vendor_gst: 170,
  vendor_pan: 150,
  billing_gst: 200,
  expense_type: 170,
  date: 132,
  created_on: 125,
  utr: 125,
  excl_gst: 110,
  gst: 90,
  incl_gst: 115,
  total_invoiced: 125,
  invoice_excl_gst: 160,
  invoice_gst: 120,
  invoice_amount: 150,
  amount_paid: 125,
  tds: 85,
  net_paid: 115,
};
const TEXT_KEYS: ReadonlySet<AuditColumnKey> = new Set([
  "report_type", "against", "id", "invoice_no", "project", "vendor_code", "vendor", "vendor_gst", "vendor_pan", "billing_gst", "expense_type", "date",
  "created_on", "utr",
]);
const isMoneyKey = (key: AuditColumnKey) => !TEXT_KEYS.has(key);

/**
 * Columns with a faceted filter get a filter icon in front of their header title (the shared table
 * puts it there), which pushes the title ~24px right of the values. Their TEXT cells are indented by
 * the same amount so the text starts under the title. (The Against badge is not: a chip reads fine
 * under the icon, and the indent would cost the table 24px it does not have.)
 */
const FACET_INDENT = "pl-6";

/** One column from its spec. */
const column = (spec: AuditColumnSpec): ColumnDef<AuditTableRow> => ({
  size: WIDTH[spec.key],
  ...columnBody(spec),
});

const columnBody = (spec: AuditColumnSpec): ColumnDef<AuditTableRow> => {
  // Money headers sit on the right, over their right-aligned figures (`ml-auto` inside the header's flex row).
  const header = ({ column: c }: HeaderContext<AuditTableRow, unknown>) => (
    <DataTableColumnHeader
      column={c}
      title={spec.label}
      className={cn(isMoneyKey(spec.key) ? "ml-auto text-right" : "whitespace-nowrap")}
    />
  );

  switch (spec.key) {
    case "report_type":
      // Project data / Non Project data: the first column of Invoices and Payments, with a filter. It replaced the
      // All Project View / Non Project View select (owner 2026-12-02).
      return {
        id: "report_type",
        accessorFn: (row) => text(row, "report_type") ?? "",
        header,
        cell: ({ getValue }) => {
          const v = getValue<string>() as AuditReportType;
          // A chip, like the Type pill: not indented under the filter icon.
          return <Badge variant="outline" className={cn("whitespace-nowrap text-[11px] font-medium", REPORT_TYPE_CLASSES[v])}>{v}</Badge>;
        },
        filterFn: facetedFilterFn,
        meta: { exportHeaderName: spec.label, exportValue: (row: AuditRow) => text(row, "report_type") ?? "" },
      };
    case "against":
      // Type, as on the Payments page: the pill (+ a WO's "GST payment" tag), the expense type under it. Its filter
      // picks a type: PO / WO / Project Expense / Non-Project Expense.
      return {
        id: "against",
        accessorFn: (row) => row.against,
        header,
        cell: ({ row }) => {
          const r = row.original;
          const expenseType = text(r, "expense_type");
          return (
            <div className="flex min-w-0 flex-col gap-0.5 overflow-hidden">
              <span className="inline-flex flex-wrap items-center gap-1">
                <Badge variant="outline" className={cn("whitespace-nowrap text-[11px] font-medium", AGAINST_CLASSES[r.against])}>
                  {r.against}
                </Badge>
                {field(r, "is_gst_payment") === true && (
                  <span className="text-[11px] font-medium text-red-600">GST payment</span>
                )}
              </span>
              {expenseType && (
                <span className="truncate text-[10px] font-medium text-muted-foreground" title={expenseType}>{expenseType}</span>
              )}
            </div>
          );
        },
        filterFn: facetedFilterFn,
        meta: {
          exportHeaderName: spec.label,
          exportValue: (row: AuditRow) => {
            const expenseType = text(row, "expense_type");
            return expenseType ? `${row.against} (${expenseType})` : row.against;
          },
        },
      };
    case "id":
      // Against, as on the Payments page: a PO / WO number, or the expense's description (up to two lines, the
      // full text on hover) instead of its record name. Search and sort read the same text the cell shows.
      return {
        id: "id",
        accessorFn: againstText,
        header,
        cell: ({ row }) => {
          const r = row.original;
          if (isOrder(r)) {
            return (
              <OrderDetailLink docName={r.id} className="block truncate font-mono text-xs text-blue-600 underline-offset-2 hover:underline">
                {r.id}
              </OrderDetailLink>
            );
          }
          const description = text(r, "description");
          // An expense opens the same Expense details card as the Payments & Expenses table:
          // type, project, vendor, the full description and its bank lines, fetched only when opened.
          return (
            <ExpenseBankLinesPopover
              doctype={r.against === "Project Expense" ? "Project Expenses" : "Non Project Expenses"}
              name={r.id}
              subtitle={text(r, "expense_type") ?? undefined}
              description={description ?? undefined}
              status="Paid"
            >
              <span className="line-clamp-2 break-words text-left font-medium" title={description ?? r.id}>
                {againstText(r)}
              </span>
            </ExpenseBankLinesPopover>
          );
        },
        meta: {
          exportHeaderName: spec.label,
          exportValue: (row: AuditRow) => (isOrder(row) ? row.id : text(row, "description") ?? row.id),
        },
      };
    case "project":
    case "vendor": {
      const nameKey = `${spec.key}_name`;
      return {
        id: spec.key,
        accessorFn: (row) => text(row, nameKey) ?? text(row, spec.key) ?? "",
        header,
        cell: ({ getValue }) => {
          const v = getValue<string>();
          // The whole name, wrapped (no "…" cut-off).
          return <div className={cn("break-words", FACET_INDENT)} title={v || undefined}>{v || <Dash />}</div>;
        },
        filterFn: facetedFilterFn,
        meta: {
          exportHeaderName: spec.label,
          exportValue: (row: AuditRow) => text(row, nameKey) ?? text(row, spec.key) ?? "",
        },
      };
    }
    case "expense_type":
      return {
        id: "expense_type",
        accessorFn: (row) => text(row, "expense_type") ?? "",
        header,
        cell: ({ getValue }) => (
          <div className={cn("line-clamp-2 break-words", FACET_INDENT)} title={getValue<string>() || undefined}>
            {getValue<string>() || <Dash />}
          </div>
        ),
        filterFn: facetedFilterFn,
        meta: { exportHeaderName: spec.label, exportValue: (row: AuditRow) => text(row, "expense_type") ?? "" },
      };
    case "vendor_code":
    case "vendor_gst":
    case "vendor_pan":
    case "billing_gst": {
      // Vendor Code / GST / PAN (mono, like other ids) and Nirmaan Billing GST. An empty Vendor Code / GST / PAN filters
      // as "N/A", so
      // the accessor reads AUDIT_BLANK for an empty cell; the cell itself shows "—". Billing GST is never empty
      // (Bengaluru fallback) and its filter has no N/A choice; the same accessor keeps an unexpected empty one safe.
      const key = spec.key;
      const mono = key !== "billing_gst";
      return {
        id: key,
        accessorFn: (row) => text(row, key) ?? AUDIT_BLANK,
        header,
        cell: ({ row }) => {
          const v = text(row.original, key);
          return v ? (
            <div className={cn("truncate", FACET_INDENT, mono && "font-mono text-xs")} title={v}>{v}</div>
          ) : (
            <div className={FACET_INDENT}><Dash /></div>
          );
        },
        filterFn: facetedFilterFn,
        meta: { exportHeaderName: spec.label, exportValue: (row: AuditRow) => text(row, key) ?? "" },
      };
    }
    case "created_on":
      return {
        id: "created_on",
        accessorFn: (row) => text(row, "created_on") ?? undefined,
        sortUndefined: 1,
        header,
        cell: ({ getValue }) => {
          const v = getValue<string | undefined>();
          return v ? <span className="whitespace-nowrap">{formatDate(v)}</span> : <Dash />;
        },
        meta: {
          exportHeaderName: spec.label,
          exportValue: (row: AuditRow) => {
            const v = text(row, "created_on");
            return v ? formatDate(v) : "";
          },
        },
      };
    case "date":
      return {
        id: "date",
        // A row with no date (one Paid payment has none) sorts after the dated rows, not before them.
        accessorFn: (row) => row.date ?? undefined,
        sortUndefined: 1,
        header,
        cell: ({ row }) => (row.original.date ? <span className="whitespace-nowrap">{formatDate(row.original.date)}</span> : <Dash />),
        meta: { exportHeaderName: spec.label, exportValue: (row: AuditRow) => (row.date ? formatDate(row.date) : "") },
      };
    case "invoice_no":
      return {
        id: "invoice_no",
        accessorFn: (row) => text(row, "invoice_no") ?? "",
        header,
        // A link to the invoice file when one is attached; plain text otherwise.
        cell: ({ row, getValue }) => {
          const invoiceNo = getValue<string>();
          if (!invoiceNo) return <Dash />;
          const url = text(row.original, "invoice_url");
          return url ? (
            <a
              href={fileHref(url)}
              target="_blank"
              rel="noreferrer"
              title={`Open invoice ${invoiceNo}`}
              className="block truncate font-mono text-xs text-blue-600 underline-offset-2 hover:underline"
            >
              {invoiceNo}
            </a>
          ) : (
            <div className="truncate font-mono text-xs" title={invoiceNo}>{invoiceNo}</div>
          );
        },
        meta: { exportHeaderName: spec.label, exportValue: (row: AuditRow) => text(row, "invoice_no") ?? "" },
      };
    case "utr":
      return {
        id: spec.key,
        accessorFn: (row) => text(row, spec.key) ?? "",
        header,
        cell: ({ getValue }) =>
          getValue<string>() ? (
            <div className="truncate font-mono text-xs" title={getValue<string>()}>{getValue<string>()}</div>
          ) : (
            <Dash />
          ),
        meta: { exportHeaderName: spec.label, exportValue: (row: AuditRow) => text(row, spec.key) ?? "" },
      };
    default: {
      // A money column. TDS is null on an expense (no TDS field), and an invoice's excl GST / GST is null when it
      // was never typed (old invoices) or on an expense: "—".
      const key = spec.key;
      return {
        id: key,
        accessorFn: (row) => num(row, key) ?? 0,
        header,
        cell: ({ row }) => {
          const v = num(row.original, key);
          return (
            <div className={cn("whitespace-nowrap text-right tabular-nums", HEADLINE.includes(key) && "font-medium")}>
              {v === null ? <Dash /> : formatToRoundedIndianRupee(v)}
            </div>
          );
        },
        sortingFn: "basic",
        meta: {
          exportHeaderName: spec.label,
          exportValue: (row: AuditRow) => {
            const v = num(row, key);
            return v === null ? "" : String(formatForReport(v));
          },
        },
      };
    }
  }
};

/** The table's columns for a tab (order and labels from `auditColumnSpecs`). */
export const getAuditViewColumns = (tab: AuditTab): ColumnDef<AuditTableRow>[] => auditColumnSpecs(tab).map(column);
