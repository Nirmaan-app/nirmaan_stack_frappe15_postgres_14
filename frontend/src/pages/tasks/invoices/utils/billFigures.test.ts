import { describe, expect, it } from "vitest";

import { billFiguresErrors, type BillFigures } from "./billFigures";

const FIGURES: BillFigures = {
    invoice_amount: "1180", invoice_base_amount: "1000", invoice_gst_amount: "180", supplier_name: "", supplier_gstin: "",
};

describe("billFiguresErrors (the server's require_details)", () => {
    it("takes a total, base and GST that are numbers of 0 or more", () => {
        expect(billFiguresErrors(FIGURES)).toEqual({});
        expect(billFiguresErrors({ ...FIGURES, invoice_base_amount: "1180", invoice_gst_amount: "0" })).toEqual({});
    });

    it("refuses a figure that is not a number, as missing", () => {
        expect(billFiguresErrors({ ...FIGURES, invoice_amount: "NaN" }).invoice_amount).toBe("Enter the bill's total.");
        expect(billFiguresErrors({ ...FIGURES, invoice_base_amount: "nan" }).invoice_base_amount)
            .toBe("Enter the bill's base amount.");
        expect(billFiguresErrors({ ...FIGURES, invoice_gst_amount: "Infinity" }).invoice_gst_amount)
            .toBe("Enter the bill's GST (0 when the bill has none).");
    });

    it("refuses a negative total, base or GST", () => {
        expect(billFiguresErrors({ ...FIGURES, invoice_amount: "-1180" }).invoice_amount)
            .toBe("The bill's total cannot be negative.");
        expect(billFiguresErrors({ ...FIGURES, invoice_base_amount: "-1000" }).invoice_base_amount)
            .toBe("The bill's base amount cannot be negative.");
        expect(billFiguresErrors({ ...FIGURES, invoice_gst_amount: "-180" }).invoice_gst_amount)
            .toBe("The bill's GST cannot be negative.");
    });
});
