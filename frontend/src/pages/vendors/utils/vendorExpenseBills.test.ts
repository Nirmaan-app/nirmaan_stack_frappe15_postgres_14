import { describe, expect, it } from "vitest";

import { billFigures, showsExpenseBillsTab } from "./vendorExpenseBills";

describe("billFigures", () => {
    it("shows a bill's total, base and GST as given", () => {
        expect(billFigures({ invoice_amount: 1180, invoice_base_amount: 1000, invoice_gst_amount: 180 }))
            .toEqual({ total: 1180, base: 1000, gst: 180 });
    });

    it("shows a GST of 0 beside a base: a shop with no GST", () => {
        expect(billFigures({ invoice_amount: 500, invoice_base_amount: 500, invoice_gst_amount: 0 }))
            .toEqual({ total: 500, base: 500, gst: 0 });
    });

    it("shows none for a total of 0, and no split when base and GST are both 0: not given", () => {
        expect(billFigures({ invoice_amount: 0, invoice_base_amount: 0, invoice_gst_amount: 0 }))
            .toEqual({ total: null, base: null, gst: null });
        expect(billFigures({ invoice_amount: 1180, invoice_base_amount: 0, invoice_gst_amount: 0 }))
            .toEqual({ total: 1180, base: null, gst: null });
    });
});

describe("showsExpenseBillsTab", () => {
    it("shows the tab to someone who may list Expense bills when the Vendor has one", () => {
        expect(showsExpenseBillsTab(true, 2)).toBe(true);
    });

    it("hides it for a Vendor with none, while the count loads, and from someone who may not list bills", () => {
        expect(showsExpenseBillsTab(true, 0)).toBe(false);
        expect(showsExpenseBillsTab(true, undefined)).toBe(false);
        expect(showsExpenseBillsTab(false, 2)).toBe(false);
    });
});
