/**
 * Vendor Invoice Recon -> All Invoices (#1646, spec #1637, GLOSSARY *Expense bills*): the pure rules of the
 * Cashbook / Credit Card / Porter tables (its pills are `reconPills`).
 *
 * Cashbook and Credit Card list every Expense bill, latest and history
 * (`api/expenses/all_expense_bills.get_all_expense_bills`); Porter lists one row per Porter Invoice with its Validate
 * result (`api/invoices/all_porter_invoices.get_all_porter_invoices`).
 */
import type { BillApprovalStatus, BillCheckResult } from "./expenseBillApprovalView";

/** One Expense bill, as `get_all_expense_bills` returns it. */
export interface AllExpenseBillRow {
    /** The Expense bill. */
    name: string;
    expense: string;
    expense_doctype: "Project Expenses" | "Non Project Expenses";
    /** The spend date. */
    /** None on an Other expenses bill whose Expense is not paid yet (#1818). */
    payment_date: string | null;
    /** The amount of the statement line the bill was compared against. */
    line_amount: number;
    /** The bill's total (incl. GST) the reader found; null unless the bill was compared (Matched / Mismatched). */
    read_total: number | null;
    bill_check: BillCheckResult;
    bill_check_reason: string | null;
    approval: BillApprovalStatus;
    rejection_reason: string | null;
    /** Who approved the bill (a user id; "System" on an Auto-approved bill), their full name (null for "System"),
     *  and when. */
    approved_by: string | null;
    approved_by_name: string | null;
    approved_on: string | null;
    /** Who rejected the bill (a user id), their full name, and when. */
    rejected_by: string | null;
    rejected_by_name: string | null;
    rejected_on: string | null;
    /** 1 on the Expense's latest bill, 0 on one a newer bill replaced. */
    is_latest: 0 | 1;
    invoice_no: string | null;
    invoice_date: string | null;
    /** The wallet holder or the card holder. */
    paid_by: string | null;
    project: string | null;
    project_name: string | null;
    uploaded_by: string | null;
    uploaded_by_name: string | null;
    bill_file: string;
    creation: string;
    /** 1 when the bill is in Details missing (#1816): its Expense's latest, approved, and lacking its total, base or
     *  GST, or its Vendor not confirmed (`services/expense_bills/bill_details.details_missing_sql`). */
    details_missing: 0 | 1;
    /** 1 when the bill is in Details missing because its Vendor is not confirmed (#1820, GLOSSARY *Vendor not
     *  confirmed*): a supplier GSTIN, no Vendor, and no Matched read. */
    vendor_not_confirmed: 0 | 1;
    /** The Vendor the bill links (#1819, #1820) and its name; null when it links none. */
    vendor: string | null;
    vendor_name: string | null;
}

/** The approval as one line: a rejected bill's reason follows its status. */
export const approvalText = (row: Pick<AllExpenseBillRow, "approval" | "rejection_reason">): string =>
    row.approval === "Rejected" && row.rejection_reason ? `Rejected: ${row.rejection_reason}` : row.approval;

type BillDecisionFields = Pick<
    AllExpenseBillRow,
    "approval" | "approved_by" | "approved_by_name" | "approved_on" | "rejected_by" | "rejected_by_name" | "rejected_on"
>;

/** Who decided the bill (their name, else their id: "System") and when: the approver of an Approved or Auto-approved
 *  bill, whoever rejected a Rejected one; null on a Pending bill, or a decided one that records no decider. */
export const billDecision = (row: BillDecisionFields): { by: string; on: string } | null => {
    const [by, on] = row.approval === "Rejected" ? [row.rejected_by_name ?? row.rejected_by, row.rejected_on]
        : row.approval === "Pending" ? [null, null]
        : [row.approved_by_name ?? row.approved_by, row.approved_on];
    return by && on ? { by, on } : null;
};

/** Read again reaches an Expense's latest bill whose Bill check is Not read, unless it was rejected (GLOSSARY
 *  *Read again*); the server checks it too (`read_expense_bill_again`). */
export const offersReadAgain = (row: Pick<AllExpenseBillRow, "bill_check" | "is_latest" | "approval">): boolean =>
    row.bill_check === "Not read" && !!row.is_latest && row.approval !== "Rejected";

/** Latest bill of its Expense, or one a newer bill replaced. */
export const BILL_HISTORY_OPTIONS = [
    { label: "Latest", value: "1" },
    { label: "Replaced", value: "0" },
];

/** The Details missing filter (#1816, GLOSSARY *Details missing*): the bills an Admin or Accountant confirms. */
export const DETAILS_MISSING_OPTIONS = [{ label: "Details missing", value: "1" }];

/** A Porter Invoice's Validate result (its `validation_status`). */
export const PORTER_VALIDATION_STATUSES = ["Queued", "Downloading", "Reading", "Comparing", "Passed", "Failed", "Error"] as const;

/** One Porter Invoice, as `get_all_porter_invoices` returns it; its name is Porter's invoice number. */
export interface PorterInvoiceListRow {
    name: string;
    import_batch: string | null;
    validation_status: (typeof PORTER_VALIDATION_STATUSES)[number] | null;
    validation_message: string | null;
    city: string | null;
    completed_orders: number | null;
    read_invoice_date: string | null;
    fare_total: number | null;
    tax_total: number | null;
    invoice_total: number;
    /** Null until its PDF arrived. */
    invoice_file: string | null;
    creation: string;
}

/** The Validate result as one line: the result, then its message when it has one. */
export const porterResultText = (row: Pick<PorterInvoiceListRow, "validation_status" | "validation_message">): string =>
    row.validation_message ? `${row.validation_status ?? ""}: ${row.validation_message}` : row.validation_status ?? "";
