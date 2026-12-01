import { PAYMENT_STATUS } from "@/constants/paymentStatus";
import { PAYMENT_MODE_CHEQUE } from "@/pages/ProjectPayments/paymentMode";

/**
 * Does a PO's or Work Order's Transaction Details list this payment (#1519, spec #1514)? A cheque payment
 * only once it is Paid or Rejected: until the bank pays the cheque no money has left, and the record's
 * cheque card shows it instead. A Rejected one is listed so the page shows the rejection, its reason and its
 * delete button (on a PO, deleting it is what sets its term back to Created). Every other payment (Online, or
 * blank, which reads as Online) is listed at every status. A row filter only: the paid and due totals do not
 * change. Work Orders follow the PO rule since the owner's call of 2026-12-01.
 */
export const listedInTransactionDetails = (p: { mode_of_payment?: string | null; status?: string | null }): boolean =>
    p.mode_of_payment !== PAYMENT_MODE_CHEQUE ||
    p.status === PAYMENT_STATUS.PAID ||
    p.status === PAYMENT_STATUS.REJECTED;

/** One cheque payment Transaction Details leaves out for now, as the pending-cheques badge lists it. */
export interface PendingChequePayment {
    name: string;
    cheque_no: string;
    status: string;
    amount: number;
}

/**
 * The cheque payments `listedInTransactionDetails` leaves out (Requested, CEO Pending, Approved,
 * Reconciliation Pending), for the badge in the card's header that says they exist. `amountOf` gives each
 * one's cheque amount: the row's To be paid (net of a Vendor-borne TDS, whole for a Company one).
 */
export const pendingChequePayments = <P extends { name: string; mode_of_payment?: string | null; status?: string | null; cheque_no?: string | null }>(
    payments: P[] | undefined,
    amountOf: (p: P) => number,
): { rows: PendingChequePayment[]; total: number } => {
    const rows = (payments || [])
        .filter((p) => !listedInTransactionDetails(p))
        .map((p) => ({ name: p.name, cheque_no: p.cheque_no || "", status: p.status || "", amount: amountOf(p) }));
    const total = Math.round(rows.reduce((sum, r) => sum + r.amount, 0) * 100) / 100;
    return { rows, total };
};
