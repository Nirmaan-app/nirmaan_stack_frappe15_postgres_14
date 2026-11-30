// @vitest-environment jsdom
/**
 * The project Financials tab's Project Invoices Export writes the same 9 columns as the
 * Project Invoices sheet's Export, with names (not ids) and the inflows paid against each invoice.
 */
import { describe, expect, it } from "vitest";
import type { ProjectInvoice } from "@/types/NirmaanStack/ProjectInvoice";
import { groupInflowsByInvoice } from "@/utils/projectInvoices/groupInflowsByInvoice";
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

describe("groupInflowsByInvoice", () => {
  it("groups by invoice, skips inflows with no invoice, and reads a text amount as a number", () => {
    expect([...inflowsByInvoice.keys()]).toEqual(["PINV-1"]);
    expect(inflowsByInvoice.get("PINV-1")?.map((i) => i.amount)).toEqual([100000, 50000]);
  });
});
