/**
 * The Vendor page's Expense Bills tab (#1824, spec #1812 story 45, GLOSSARY *Expense Vendor*): pure rules.
 */

/** A bill's own total, base and GST as the server holds them: 0 when not given (a Currency column is never null). */
export interface BillFigureFields {
    invoice_amount: number;
    invoice_base_amount: number;
    invoice_gst_amount: number;
}

/** A bill's total, base and GST for display; null for one not given. As on the server (`bill_details`): a total of
 *  0 is no total, and base and GST both 0 is no split, while a GST of 0 beside a base is a shop with no GST. */
export const billFigures = (row: BillFigureFields): { total: number | null; base: number | null; gst: number | null } => {
    const split = !!row.invoice_base_amount || !!row.invoice_gst_amount;
    return {
        total: row.invoice_amount || null,
        base: split ? row.invoice_base_amount : null,
        gst: split ? row.invoice_gst_amount : null,
    };
};

/** The tab shows when the viewer may list Expense bills (the server's gate) and the Vendor has at least one;
 *  `billCount` is undefined while it loads. */
export const showsExpenseBillsTab = (canListBills: boolean, billCount: number | undefined): boolean =>
    canListBills && (billCount ?? 0) > 0;
