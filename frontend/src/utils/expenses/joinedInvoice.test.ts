import { describe, expect, it } from "vitest";

import { MAX_INVOICE_FILES, isInvoiceFile, joinedInvoicePlan, pickInvoiceFiles } from "./joinedInvoice";

describe("isInvoiceFile", () => {
    it("takes PDFs and photos only (owner: no Excel or CSV)", () => {
        for (const name of ["bill.pdf", "BILL.PDF", "photo.jpg", "photo.jpeg", "scan.png", "pic.webp"]) {
            expect(isInvoiceFile(name)).toBe(true);
        }
        for (const name of ["budget.xlsx", "rates.csv", "notes.txt", "IMG_0042.HEIC", "noextension"]) {
            expect(isInvoiceFile(name)).toBe(false);
        }
    });
});

describe("pickInvoiceFiles", () => {
    it("keeps PDFs and photos in order and names the rest as left out", () => {
        const files = [{ name: "a.pdf" }, { name: "budget.xlsx" }, { name: "b.jpg" }, { name: "rates.csv" }];
        expect(pickInvoiceFiles(files)).toEqual({
            kept: [{ name: "a.pdf" }, { name: "b.jpg" }],
            skipped: ["budget.xlsx", "rates.csv"],
        });
    });
});

describe("joinedInvoicePlan", () => {
    it("says nothing when no file is picked", () => {
        expect(joinedInvoicePlan([])).toEqual({ summary: null, problem: null });
    });

    it("saves one PDF or photo as it is, with no line under it", () => {
        expect(joinedInvoicePlan(["bill.pdf"])).toEqual({ summary: null, problem: null });
        expect(joinedInvoicePlan(["photo.jpg"])).toEqual({ summary: null, problem: null });
    });

    it("refuses an Excel or CSV even on its own", () => {
        expect(joinedInvoicePlan(["budget.xlsx"]).problem).toBe(
            "budget.xlsx isn't a PDF or a photo. Only PDFs and photos can be attached.",
        );
        expect(joinedInvoicePlan(["rates.csv"]).problem).toMatch(/^rates\.csv isn't a PDF or a photo/);
    });

    it("joins PDFs and photos into one PDF", () => {
        expect(joinedInvoicePlan(["flight-ticket.pdf", "boarding-pass.JPG", "gst-invoice.pdf"])).toEqual({
            summary: "Saved as one PDF, in this order.",
            problem: null,
        });
    });

    it("names the first file that isn't a PDF or a photo", () => {
        expect(joinedInvoicePlan(["bill.pdf", "budget.xlsx", "notes.txt"])).toEqual({
            summary: "budget.xlsx isn't a PDF or a photo. Remove it.",
            problem: "budget.xlsx isn't a PDF or a photo. Only PDFs and photos can be attached.",
        });
    });

    it("refuses more than 20 files", () => {
        const names = Array.from({ length: MAX_INVOICE_FILES + 1 }, (_, i) => `page-${i}.pdf`);
        expect(joinedInvoicePlan(names)).toEqual({ summary: null, problem: "Attach at most 20 files to one invoice." });
        expect(joinedInvoicePlan(names.slice(0, MAX_INVOICE_FILES)).problem).toBeNull();
    });
});
