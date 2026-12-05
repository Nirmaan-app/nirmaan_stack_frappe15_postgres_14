// @vitest-environment jsdom
/**
 * Audit View Export: the CSV the table's Export button writes, from the real columns through the shared
 * `exportToCsv` (headers, order and each cell's export value). Owner asked 2026-12-02 to check Export after the
 * merged table and the new invoice columns.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { parse } from "papaparse";

import { exportToCsv } from "@/utils/exportToCsv";
import type { AuditInvoiceRow, AuditPaymentRow, AuditTableRow } from "../../utils/auditView";
import { getAuditViewColumns } from "./auditViewColumns";

let blobs: Blob[] = [];

beforeEach(() => {
  blobs = [];
  vi.spyOn(URL, "createObjectURL").mockImplementation((b) => {
    blobs.push(b as Blob);
    return "blob:test";
  });
  vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => undefined);
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => undefined);
  vi.spyOn(console, "log").mockImplementation(() => undefined);
});

afterEach(() => vi.restoreAllMocks());

/** Runs the Export and returns the CSV as rows of cells (header row first). */
const exportCsv = async (tab: "invoices" | "payments", rows: AuditTableRow[]): Promise<string[][]> => {
  exportToCsv(`Audit_View_${tab}`, rows, getAuditViewColumns(tab));
  expect(blobs).toHaveLength(1);
  // jsdom's Blob has no .text(): read it the browser way.
  const text = await new Promise<string>((resolve) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.readAsText(blobs[0]);
  });
  return parse<string[]>(text, { skipEmptyLines: true }).data;
};

const invoice = (over: Partial<AuditInvoiceRow>): AuditTableRow => ({
  name: `i-${Math.random()}`, report_type: "Project data", against: "PO", id: "PO/412/00074/25-26", invoice_no: "ATS/0981",
  project: "P1", project_name: "Metro Mall Interiors", vendor: "V1", vendor_name: "Apex Steel Traders",
  vendor_code: "C-06-7312-1", vendor_gst: "06AAKCA7312M1ZP", vendor_pan: "AAKCA7312M", billing_gst: "Gurugram", expense_type: null, description: null,
  date: "2026-11-03", created_on: "2026-11-05", invoice_excl_gst: 200000, invoice_gst: 36000, invoice_amount: 236000,
  order_date: "2026-10-01", invoice_url: null, ...over,
});

const payment = (over: Partial<AuditPaymentRow>): AuditTableRow => ({
  name: `p-${Math.random()}`, report_type: "Project data", against: "WO", id: "SR-00091-000231", project: "P1",
  project_name: "Greenfield School Annex", vendor: "V2", vendor_name: "Vertex HVAC Services",
  vendor_code: "C-29-4821-1", expense_type: null,
  description: null, date: "2026-11-20", utr: "UTR123", amount_paid: 92512, tds: 1888, net_paid: 94400,
  is_gst_payment: false, order_date: null, ...over,
});

describe("Audit View Export: Invoices", () => {
  it("writes every column in screen order with its header", async () => {
    const [header] = await exportCsv("invoices", [invoice({})]);
    expect(header).toEqual([
      "Report Type", "Type", "Against", "Invoice No.", "Project", "Vendor Code", "Vendor", "Vendor GST", "Vendor PAN",
      "Nirmaan Billing GST", "Invoice date", "Created On", "Invoiced excl GST", "GST Amount", "Invoice incl GST",
    ]);
  });

  it("writes a PO invoice's values, dates as dd-MMM-yyyy and money as plain rupees", async () => {
    const [, row] = await exportCsv("invoices", [invoice({})]);
    expect(row).toEqual([
      "Project data", "PO", "PO/412/00074/25-26", "ATS/0981", "Metro Mall Interiors", "C-06-7312-1",
      "Apex Steel Traders",
      "06AAKCA7312M1ZP", "AAKCA7312M", "Gurugram", "03-Nov-2026", "05-Nov-2026", "200000", "36000", "236000",
    ]);
  });

  it("leaves an untyped split empty (never 0), keeps a typed GST of 0, and keeps a credit note negative", async () => {
    const [, old, gstOff, credit] = await exportCsv("invoices", [
      invoice({ invoice_excl_gst: null, invoice_gst: null, invoice_amount: 59000 }),
      invoice({ against: "WO", invoice_excl_gst: 45000, invoice_gst: 0, invoice_amount: 45000 }),
      invoice({ invoice_excl_gst: -100, invoice_gst: -18, invoice_amount: -118 }),
    ]);
    expect(old.slice(12)).toEqual(["", "", "59000"]);
    expect(gstOff.slice(12)).toEqual(["45000", "0", "45000"]);
    expect(credit.slice(12)).toEqual(["-100", "-18", "-118"]);
  });

  it("writes a non-project expense: its type with the expense type, its description, blanks for project / vendor", async () => {
    const [, row] = await exportCsv("invoices", [invoice({
      report_type: "Non Project data", against: "Non-Project Expense", id: "npe-1", invoice_no: "RENT/NOV-26",
      project: null, project_name: null, vendor: null, vendor_name: null, vendor_code: null, vendor_gst: null,
      vendor_pan: null,
      billing_gst: "Bengaluru", expense_type: "Office Rent", description: "Office rent, November 2026\nBank: XXXX",
      invoice_excl_gst: null, invoice_gst: null, invoice_amount: 62000,
    })]);
    expect(row).toEqual([
      "Non Project data", "Non-Project Expense (Office Rent)", "Office rent, November 2026\nBank: XXXX", "RENT/NOV-26",
      "", "", "", "", "", "Bengaluru", "03-Nov-2026", "05-Nov-2026", "", "", "62000",
    ]);
  });
});

describe("Audit View Export: Payments", () => {
  it("writes the headers and a WO payment, and an expense's TDS empty", async () => {
    const [header, wo, expense] = await exportCsv("payments", [
      payment({}),
      payment({ report_type: "Non Project data", against: "Non-Project Expense", id: "npe-2", project: null,
        project_name: null, vendor: null, vendor_name: null, vendor_code: null, expense_type: "Electricity",
        description: "EB bill",
        utr: "REF-9", amount_paid: 21190, tds: null, net_paid: 21190 }),
    ]);
    expect(header).toEqual([
      "Report Type", "Type", "Against", "Project", "Vendor Code", "Vendor", "Payment date", "UTR / Ref", "Amount Paid",
      "TDS", "Net Paid",
    ]);
    expect(wo).toEqual([
      "Project data", "WO", "SR-00091-000231", "Greenfield School Annex", "C-29-4821-1", "Vertex HVAC Services",
      "20-Nov-2026", "UTR123",
      "92512", "1888", "94400",
    ]);
    expect(expense).toEqual([
      "Non Project data", "Non-Project Expense (Electricity)", "EB bill", "", "", "", "20-Nov-2026", "REF-9", "21190", "", "21190",
    ]);
  });
});
