import { PAYMENT_STATUS } from "@/constants/paymentStatus";
import { PAYMENT_MODE_CHEQUE } from "@/pages/ProjectPayments/paymentMode";

/**
 * Does a PO's Transaction Details list this payment (#1519, spec #1514)? A cheque payment only once it is
 * Paid or Rejected: until the bank pays the cheque no money has left, and the PO's cheque card shows it
 * instead. A Rejected one is listed so the PO page shows the rejection, its reason and its delete button:
 * deleting it is what sets its term back to Created. Every other payment (Online, or blank, which reads as
 * Online) is listed at every status. A row filter only: the PO's paid and due totals come from the PO
 * itself and do not change. PO only: a Work Order's Transaction Details lists every payment, a cheque one at
 * every status (owner, 2026-11-30; ADR-0035 Amendment D).
 */
export const listedInTransactionDetails = (p: { mode_of_payment?: string | null; status?: string | null }): boolean =>
    p.mode_of_payment !== PAYMENT_MODE_CHEQUE ||
    p.status === PAYMENT_STATUS.PAID ||
    p.status === PAYMENT_STATUS.REJECTED;
