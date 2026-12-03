import { describe, expect, it } from "vitest";

import { NOT_SET_FACET_VALUE } from "@/components/data-table/facetConfig";

import {
    type PendingExpenseBillRow,
    BILL_APPROVAL_FILTER_OPTIONS,
    BILL_CHECK_FILTER_OPTIONS,
    approveBillSchema,
    approveFormDefaults,
    expenseListBillCheck,
    expenseListBillCheckText,
    billCheckText,
    lastBillRejectedText,
    rejectBillSchema,
} from "./expenseBillApprovalView";

const ROW: PendingExpenseBillRow = {
    name: "EB-2026-00001",
    expense: "NPE-0001",
    expense_doctype: "Non Project Expenses",
    payment_date: "2026-09-10",
    line_amount: 1180,
    read_total: 1250,
    bill_check: "Mismatched",
    bill_check_reason: "The bill's total is ₹1,250.00; the statement line is ₹1,180.00.",
    invoice_no: "TYPED-3",
    invoice_date: "2026-09-04",
    paid_by: "TEST HOLDER",
    project: null,
    project_name: null,
    uploaded_by: "walk-accountant@example.com",
    uploaded_by_name: "Walk Accountant",
    bill_file: "/private/files/bill.pdf",
    invoice_amount: null, invoice_base_amount: null, invoice_gst_amount: null, supplier_name: null, supplier_gstin: null,
};

describe("a waiting expense bill's cells", () => {
    it("show the Bill check with its reason", () => {
        expect(billCheckText(ROW)).toBe("Mismatched: The bill's total is ₹1,250.00; the statement line is ₹1,180.00.");
        expect(billCheckText({ ...ROW, bill_check: "Not checked", bill_check_reason: null })).toBe("Not checked");
    });

});

const NO_FIGURES = {
    invoice_amount: "", invoice_base_amount: "", invoice_gst_amount: "", supplier_name: "", supplier_gstin: "",
};

describe("the approve form", () => {
    it("starts from the number and date the row offers", () => {
        expect(approveFormDefaults(ROW)).toEqual({ invoice_no: "TYPED-3", invoice_date: "2026-09-04", ...NO_FIGURES });
    });

    it("starts from the figures the row offers", () => {
        expect(approveFormDefaults({ ...ROW, invoice_amount: 1250, invoice_base_amount: 1250, invoice_gst_amount: 0, supplier_name: "Test Shop" }))
            .toEqual({
                invoice_no: "TYPED-3", invoice_date: "2026-09-04", invoice_amount: "1250", invoice_base_amount: "1250",
                invoice_gst_amount: "0", supplier_name: "Test Shop", supplier_gstin: "",
            });
    });

    it("starts blank when the row offers none", () => {
        expect(approveFormDefaults({ ...ROW, invoice_no: null, invoice_date: null })).toEqual({ invoice_no: "", invoice_date: "", ...NO_FIGURES });
    });
});

describe("the approve form's checks", () => {
    const schema = approveBillSchema("2026-09-15");
    const FIGURES = {
        invoice_amount: "1180", invoice_base_amount: "1000", invoice_gst_amount: "180", supplier_name: "", supplier_gstin: "",
    };
    const errorsOf = (values: Record<string, string>) => {
        const parsed = schema.safeParse({ invoice_no: "", invoice_date: "", ...FIGURES, ...values });
        return parsed.success ? {} : parsed.error.flatten().fieldErrors;
    };

    it("takes a number and a date up to today, the number trimmed", () => {
        expect(schema.parse({ invoice_no: "  INV-9 ", invoice_date: "2026-09-15", ...FIGURES }))
            .toEqual({ invoice_no: "INV-9", invoice_date: "2026-09-15", ...FIGURES });
    });

    it("takes neither number nor date: both are optional", () => {
        expect(schema.parse({ invoice_no: "", invoice_date: "", ...FIGURES })).toEqual({ invoice_no: "", invoice_date: "", ...FIGURES });
    });

    it("refuses a date after today, or one that is not a date", () => {
        expect(errorsOf({ invoice_date: "2026-09-16" }).invoice_date).toEqual(["The invoice date cannot be after today."]);
        expect(errorsOf({ invoice_date: "15/09/2026" }).invoice_date).toEqual(["Give the date as a calendar date."]);
    });

    it("needs the total, the base and the GST", () => {
        expect(errorsOf({ invoice_amount: "" }).invoice_amount).toEqual(["Enter the bill's total."]);
        expect(errorsOf({ invoice_amount: "0" }).invoice_amount).toEqual(["Enter the bill's total."]);
        expect(errorsOf({ invoice_base_amount: " " }).invoice_base_amount).toEqual(["Enter the bill's base amount."]);
        expect(errorsOf({ invoice_gst_amount: "" }).invoice_gst_amount).toEqual(["Enter the bill's GST (0 when the bill has none)."]);
        expect(errorsOf({ invoice_base_amount: "0", invoice_gst_amount: "0" }).invoice_base_amount)
            .toEqual(["Enter the bill's base amount; base and GST cannot both be 0."]);
    });

    it("takes a GST of 0 beside a base, and no supplier GSTIN", () => {
        expect(errorsOf({ invoice_base_amount: "1,180", invoice_gst_amount: "0", supplier_gstin: "" })).toEqual({});
    });
});

describe("the reject form's check", () => {
    it("needs a reason, and trims it", () => {
        expect(rejectBillSchema.safeParse({ reason: "   " }).success).toBe(false);
        expect(rejectBillSchema.parse({ reason: " Bill of another shop " })).toEqual({ reason: "Bill of another shop" });
    });
});

describe("a spend back in Pending Invoices Upload", () => {
    it("says why its last bill was rejected", () => {
        expect(lastBillRejectedText("Bill of another shop")).toBe("Last bill rejected: Bill of another shop");
    });

    it("says nothing when no bill was rejected", () => {
        expect(lastBillRejectedText(null)).toBeNull();
        expect(lastBillRejectedText(undefined)).toBeNull();
    });
});

describe("the Bill check column of the expense lists", () => {
    it.each([
        ["Checking", "Pending"],
        ["Matched", "Auto-approved"],
        ["Matched", "Approved"],
        ["Mismatched", "Pending"],
        ["Mismatched", "Rejected"],
        ["Not read", "Approved"],
        ["Not checked", "Pending"],
    ] as const)("shows a %s bill that is %s", (result, approval) => {
        const row = { bill_check: result, bill_approval: approval };

        expect(expenseListBillCheck(row)).toEqual({ result, approval });
        expect(expenseListBillCheckText(row)).toBe(`${result} · ${approval}`);
    });

    it("shows a dash for an Expense with no Expense bill", () => {
        expect(expenseListBillCheck({ bill_check: null, bill_approval: null })).toBeNull();
        expect(expenseListBillCheck({})).toBeNull();
        expect(expenseListBillCheckText({})).toBe("—");
    });

    it("filters on each result, each approval status, and no bill", () => {
        expect(BILL_CHECK_FILTER_OPTIONS.map((o) => o.label)).toEqual([
            "Checking", "Matched", "Mismatched", "Not read", "Not checked", "— (no bill)",
        ]);
        expect(BILL_APPROVAL_FILTER_OPTIONS.map((o) => o.label)).toEqual([
            "Auto-approved", "Pending", "Approved", "Rejected", "— (no bill)",
        ]);
        expect(BILL_CHECK_FILTER_OPTIONS.at(-1)?.value).toBe(NOT_SET_FACET_VALUE);
        expect(BILL_APPROVAL_FILTER_OPTIONS.at(-1)?.value).toBe(NOT_SET_FACET_VALUE);
    });
});
