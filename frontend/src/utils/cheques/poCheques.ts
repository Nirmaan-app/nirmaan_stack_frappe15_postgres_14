import { CHEQUE_TYPE, type ChequeType } from "@/types/NirmaanStack/Cheques";

import { WO_DOCTYPE, type LineOfRecord } from "./chequeDeposit";

/**
 * The PO page's "Cheques issued for this PO" card (#1521, spec #1514, stories 20-23), and the same card on a Work
 * Order page (ADR-0035 Amendments C and D), pure so vitest covers it without React (F4). The card lists, through the
 * Cheque Tracker's list (`api/cheques/list_cheques.get_cheques`), the Payment cheques with a line on the PO and
 * the Security Deposit cheques that secure the PO or Work Order.
 */

/**
 * The card's words for the page it sits on. A Work Order is paid by cheque too (ADR-0035 Amendment D), so its
 * card lists the Payment cheques that pay it beside the Security Deposit cheques that secure it, as a PO's does.
 */
export const chequesCardCopy = (doctype: string) =>
    doctype === WO_DOCTYPE
        ? {
            title: "Cheques issued for this WO",
            subtitle: "Payment cheques that pay this WO, and Security Deposit cheques handed to its vendor as a guarantee.",
            empty: "No cheque has been issued for this WO.",
            onlyThis: "Only this WO",
        }
        : {
            title: "Cheques issued for this PO",
            subtitle: "Payment cheques that pay this PO, and Security Deposit cheques handed to its vendor as a guarantee.",
            empty: "No cheque has been issued for this PO.",
            onlyThis: "Only this PO",
        };

/**
 * The card's cache key for the PO / Work Order `record`. A Request Payment in Cheque mode refreshes it on success
 * (`useRefreshPoChequesCard`), so the new cheque shows without waiting for the `cheques:changed` socket event,
 * which a page whose socket connected before login never receives.
 */
export const poChequesCardKey = (record: string) => `cheques-of-po-${record}`;

/** The list filters for the card: every cheque, of either type, whose lines name `po` (or a Work Order). */
export const poChequesFilters = (po: string): [string, "=", string][] => [["record_name", "=", po]];

/** What a row needs to say how much of it is for the PO (`record_amount`: its lines' total on that PO). */
interface PoChequeAmountRow {
    cheque_type: ChequeType;
    amount: number;
    record_amount?: number | null;
}

const paise = (v: number) => Math.round(v * 100);

/**
 * The row's amount: what a Payment cheque pays for this PO, and the whole cheque (`whole`, shown smaller) only
 * when it also pays something else (story 23). A deposit pays nothing on the PO it secures, so it shows whole.
 */
export const poChequeAmount = (row: PoChequeAmountRow): { forPo: number; whole: number | null } => {
    if (row.cheque_type === CHEQUE_TYPE.SECURITY_DEPOSIT || row.record_amount == null) {
        return { forPo: row.amount, whole: null };
    }
    return { forPo: row.record_amount, whole: paise(row.record_amount) === paise(row.amount) ? null : row.amount };
};

/** The other POs the cheque's lines name beside `po`, once each, in line order. */
export const alsoFor = (lines: LineOfRecord[], po: string): string[] => [
    ...new Set(lines.flatMap((l) => (l.record_name && l.record_name !== po ? [l.record_name] : []))),
];
