/**
 * An expense invoice from the files picked in `InvoiceFilesPicker` (the shared Upload / Edit Invoice dialog and the
 * Edit expense dialogs; owner 2026-12-02 / 12-03). Only PDFs and photos may be picked, one file or many (owner
 * 2026-12-03: no Excel or CSV): the Reimbursements receipts' rule for a file that joins (`isMergeable`). One file is
 * saved as it is, as before. Two or more are joined, in the order picked, into one PDF on the server
 * (`services/joined_invoice.py`), which repeats the checks (`join_problem`).
 */
import { isMergeable } from "@/utils/reimbursements/rules";

/** At most this many files, as the Reimbursements picker (`MAX_RECEIPTS`) and the server allow. */
export const MAX_INVOICE_FILES = 20;

export interface JoinedInvoicePlan {
    /** The line under the picked files: only once 2 or more are picked (one file is saved as it is). */
    summary: string | null;
    /** Why Save Invoice can't go ahead with these files, or null. */
    problem: string | null;
}

/** May this file be picked as (part of) an invoice? A PDF or a photo, by its name. */
export const isInvoiceFile = (fileName: string): boolean => isMergeable(fileName);

/** The chosen or dropped files split into the ones the picker keeps and the names it leaves out. */
export function pickInvoiceFiles<T extends { name: string }>(files: T[]): { kept: T[]; skipped: string[] } {
    return {
        kept: files.filter((f) => isInvoiceFile(f.name)),
        skipped: files.filter((f) => !isInvoiceFile(f.name)).map((f) => f.name),
    };
}

/** What Save Invoice will do with the files picked, by name, in order. */
export function joinedInvoicePlan(fileNames: string[]): JoinedInvoicePlan {
    const count = fileNames.length;
    if (count === 0) return { summary: null, problem: null };
    if (count > MAX_INVOICE_FILES) {
        return { summary: null, problem: `Attach at most ${MAX_INVOICE_FILES} files to one invoice.` };
    }
    const bad = fileNames.filter((name) => !isInvoiceFile(name));
    if (bad.length) {
        return {
            summary: `${bad[0]} isn't a PDF or a photo. Remove it.`,
            problem: `${bad[0]} isn't a PDF or a photo. Only PDFs and photos can be attached.`,
        };
    }
    return { summary: count === 1 ? null : "Saved as one PDF, in this order.", problem: null };
}
