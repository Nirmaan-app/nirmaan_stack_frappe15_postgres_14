/**
 * An Expense bill's figures a person gives when they approve it (spec #1812, #1814, GLOSSARY *Expense bill*): the
 * total, base and GST (required, none negative; GST may be 0, but base and GST not both 0) and the supplier name and GSTIN
 * (optional). The Approve dialog of Pending Approval and the Payment Done upload that approves at once both ask for
 * them; the server checks the same rule (`services/expense_bills/bill_details.require_details`).
 */
import { z } from "zod";

import type { ExpenseBillDocType } from "@/types/doctypes/ExpenseBill";

/** The bill fields, named as on the Expense bill (and on Vendor Invoices). */
export type BillFigureField = keyof Pick<
    ExpenseBillDocType, "invoice_amount" | "invoice_base_amount" | "invoice_gst_amount" | "supplier_name" | "supplier_gstin"
>;

/** The form's values: text as typed. */
export type BillFigures = Record<BillFigureField, string>;

/** The fields in the order a form shows them, with their labels and whether each is required. */
export const BILL_FIGURE_FIELDS: readonly { name: BillFigureField; label: string; required: boolean; amount: boolean }[] = [
    { name: "supplier_name", label: "Supplier name", required: false, amount: false },
    { name: "supplier_gstin", label: "Supplier GSTIN", required: false, amount: false },
    { name: "invoice_base_amount", label: "Base amount", required: true, amount: true },
    { name: "invoice_gst_amount", label: "GST", required: true, amount: true },
    { name: "invoice_amount", label: "Total (incl. GST)", required: true, amount: true },
];

/** The figures a form starts from: what the row offers (the bill's own, else what the reader read), blank where none. */
export const billFiguresDefaults = (row: Partial<Record<BillFigureField, string | number | null>> = {}): BillFigures => ({
    invoice_amount: row.invoice_amount == null ? "" : String(row.invoice_amount),
    invoice_base_amount: row.invoice_base_amount == null ? "" : String(row.invoice_base_amount),
    invoice_gst_amount: row.invoice_gst_amount == null ? "" : String(row.invoice_gst_amount),
    supplier_name: row.supplier_name == null ? "" : String(row.supplier_name),
    supplier_gstin: row.supplier_gstin == null ? "" : String(row.supplier_gstin),
});

/** A typed amount as a number; null when blank or not a number. */
const amountOf = (text: string): number | null => {
    const cleaned = text.replace(/,/g, "").trim();
    if (cleaned === "") return null;
    const value = Number(cleaned);
    return Number.isFinite(value) ? value : null;
};

/** What is wrong with `values`, by field (empty when nothing is): the server's rule, said before the request. */
export const billFiguresErrors = (values: BillFigures): Partial<Record<BillFigureField, string>> => {
    const errors: Partial<Record<BillFigureField, string>> = {};
    const total = amountOf(values.invoice_amount);
    const base = amountOf(values.invoice_base_amount);
    const gst = amountOf(values.invoice_gst_amount);
    if (!total) errors.invoice_amount = "Enter the bill's total.";
    if (base === null) errors.invoice_base_amount = "Enter the bill's base amount.";
    if (gst === null) errors.invoice_gst_amount = "Enter the bill's GST (0 when the bill has none).";
    if (base === 0 && gst === 0) errors.invoice_base_amount = "Enter the bill's base amount; base and GST cannot both be 0.";
    if (total !== null && total < 0) errors.invoice_amount = "The bill's total cannot be negative.";
    if (base !== null && base < 0) errors.invoice_base_amount = "The bill's base amount cannot be negative.";
    if (gst !== null && gst < 0) errors.invoice_gst_amount = "The bill's GST cannot be negative.";
    return errors;
};

/** The figures' fields as text, before `billFiguresErrors`'s rule: a form that asks for more extends it, then
 *  refines with `refineBillFigures` (the Approve form, `expenseBillApprovalView.approveBillSchema`). */
export const billFiguresFields = z.object({
    invoice_amount: z.string(),
    invoice_base_amount: z.string(),
    invoice_gst_amount: z.string(),
    supplier_name: z.string(),
    supplier_gstin: z.string(),
});

/** `billFiguresErrors`'s rule as zod issues, one per field. */
export const refineBillFigures = (values: BillFigures, ctx: z.RefinementCtx): void => {
    for (const [path, message] of Object.entries(billFiguresErrors(values))) {
        ctx.addIssue({ code: z.ZodIssueCode.custom, path: [path], message });
    }
};

/** The form of the figures alone (Confirm on Details missing, #1816): `billFiguresErrors`'s rule. */
export const billFiguresSchema = billFiguresFields.superRefine(refineBillFigures);

/** The figures as the endpoints take them: trimmed text, blanks as null. */
export const billFiguresPayload = (values: BillFigures): Record<BillFigureField, string | null> => ({
    invoice_amount: values.invoice_amount.trim() || null,
    invoice_base_amount: values.invoice_base_amount.trim() || null,
    invoice_gst_amount: values.invoice_gst_amount.trim() || null,
    supplier_name: values.supplier_name.trim() || null,
    supplier_gstin: values.supplier_gstin.trim() || null,
});
