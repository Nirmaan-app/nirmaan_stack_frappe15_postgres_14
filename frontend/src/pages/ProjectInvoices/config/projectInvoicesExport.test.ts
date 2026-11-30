// @vitest-environment jsdom
/**
 * The project Financials tab's Project Invoices Export writes the same 9 columns as the
 * Project Invoices sheet's Export, with names (not ids) and the inflows paid against each invoice.
 */
import { describe, expect, it } from "vitest";
import type { ProjectInvoice } from "@/types/NirmaanStack/ProjectInvoice";
import { groupInflowsByInvoice, LINKED_INFLOWS_FILTERS } from "@/utils/projectInvoices/groupInflowsByInvoice";
import { getProjectInvoiceColumns, getProjectInvoiceExportColumns } from "./projectInvoices.config";

type ExportMeta = {
  exportHeaderName?: string;
  exportValue?: (row: ProjectInvoice) => unknown;
  excludeFromExport?: boolean;
};

const inflowsByInvoice = groupInflowsByInvoice([
  { name: "INF-1", invoice: "PINV-1", utr: "UTR111", amount: 100000 },
  { name: "INF-2", invoice: "PINV-1", utr: "", amount: "50000" },
  { name: "INF-3", invoice: null, utr: "UTR333", amount: 10 },
]);

const columns = getProjectInvoiceExportColumns({
  getProjectName: (id) => (id === "PROJ-1" ? "CTS Chennai" : id || "--"),
  getCustomerName: (id) => (id === "CUST-1" ? "Acme Builders" : id || "--"),
  getUserName: (id) => (id === "a@x.com" ? "Asha" : id || "--"),
  getGstName: (id) => (id === "GST-TN" ? "Tamil Nadu" : id || "--"),
  getInflowsForInvoice: (id) => inflowsByInvoice.get(id) ?? [],
});

const invoice = {
  name: "PINV-1",
  invoice_no: "INV-045",
  project: "PROJ-1",
  customer: "CUST-1",
  project_gst: "GST-TN",
  amount_excl_gst: 500000,
  amount: 590000,
  invoice_date: "2026-11-12",
  owner: "a@x.com",
} as ProjectInvoice;

const exportRow = (row: ProjectInvoice) =>
  columns.map((col) => (col.meta as ExportMeta).exportValue?.(row));

describe("Project Invoices export columns", () => {
  it("has the sheet's 9 columns in order, with no Actions column", () => {
    expect(columns.map((col) => (col.meta as ExportMeta | undefined)?.exportHeaderName)).toEqual([
      "Invoice No",
      "Project",
      "Customer",
      "Project GST",
      "Invoice (Excl. GST)",
      "Invoice (Incl. GST)",
      "Inflows",
      "Date",
      "Created By",
    ]);
  });

  it("writes names, amounts, inflow references and the date for one invoice", () => {
    expect(exportRow(invoice)).toEqual([
      "INV-045",
      "CTS Chennai",
      "Acme Builders",
      "Tamil Nadu",
      500000,
      590000,
      "UTR111; INF-2",
      "12-Nov-2026",
      "Asha",
    ]);
  });

  it("leaves Excl. GST empty and Inflows as -- when the invoice has neither", () => {
    const row = exportRow({ ...invoice, name: "PINV-2", amount_excl_gst: undefined });
    expect(row[4]).toBe("");
    expect(row[6]).toBe("--");
  });
});

describe("Project Invoices sheet as an Admin sees it (Edit + Delete)", () => {
  const adminColumns = getProjectInvoiceColumns({
    getProjectName: (id) => id || "--",
    getCustomerName: (id) => id || "--",
    getUserName: (id) => id || "--",
    getGstName: (id) => id || "--",
    canEdit: true,
    canDelete: true,
    onEdit: () => undefined,
    onDelete: () => undefined,
  });

  it("still shows the Actions column on screen", () => {
    expect(adminColumns.some((col) => col.id === "actions")).toBe(true);
  });

  it("keeps the Actions column out of the CSV, so Export writes the same 9 columns", () => {
    // The table's Export (new-data-table.tsx) drops every column marked excludeFromExport.
    const exported = adminColumns.filter((col) => !(col.meta as ExportMeta | undefined)?.excludeFromExport);
    expect(exported.map((col) => (col.meta as ExportMeta | undefined)?.exportHeaderName)).toEqual([
      "Invoice No",
      "Project",
      "Customer",
      "Project GST",
      "Invoice (Excl. GST)",
      "Invoice (Incl. GST)",
      "Inflows",
      "Date",
      "Created By",
    ]);
  });
});

describe("Project Invoices sheet Export, an invoice past the first page", () => {
  // The sheet shows 50 invoices a page but its Export writes all of them. Its Inflows column reads
  // the inflows the sheet loaded, so the sheet loads every inflow linked to an invoice, not only
  // the visible page's (walk of 2026-11-30: INV-25-26-104, row 89 of 225, exported "--").
  it("loads every inflow that names an invoice, with no filter on the visible page's invoices", () => {
    expect(LINKED_INFLOWS_FILTERS).toEqual([["invoice", "is", "set"]]);
  });

  it("writes the inflow of invoice 89 of 225", () => {
    const invoices = Array.from({ length: 225 }, (_, i) => ({ ...invoice, name: `PINV-${i + 1}` }) as ProjectInvoice);
    const page1 = new Set(invoices.slice(0, 50).map((inv) => inv.name));
    // What LINKED_INFLOWS_FILTERS returns: the one linked inflow, whatever page the sheet shows.
    const loaded = groupInflowsByInvoice([{ name: "INF-89", invoice: "PINV-89", utr: "TDS Receivable", amount: 1 }]);
    const sheetColumns = getProjectInvoiceExportColumns({
      getProjectName: (id) => id || "--",
      getCustomerName: (id) => id || "--",
      getUserName: (id) => id || "--",
      getGstName: (id) => id || "--",
      getInflowsForInvoice: (id) => loaded.get(id) ?? [],
    });
    const inflowsCell = (row: ProjectInvoice) =>
      sheetColumns.map((col) => (col.meta as ExportMeta).exportValue?.(row))[6];

    expect(page1.has("PINV-89")).toBe(false);
    expect(inflowsCell(invoices[88])).toBe("TDS Receivable");
    expect(inflowsCell(invoices[0])).toBe("--");
  });
});

describe("groupInflowsByInvoice", () => {
  it("groups by invoice, skips inflows with no invoice, and reads a text amount as a number", () => {
    expect([...inflowsByInvoice.keys()]).toEqual(["PINV-1"]);
    expect(inflowsByInvoice.get("PINV-1")?.map((i) => i.amount)).toEqual([100000, 50000]);
  });
});
