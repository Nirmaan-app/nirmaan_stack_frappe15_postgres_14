/**
 * Mode of Payment on a Project Payment request — Online or Cheque (owner, 2026-09-19).
 *
 * A cheque is already written when it is requested, so it is captured on the request and it skips
 * "Payment need to paid": once approved (and its Work Order TDS withheld, as for any payment) the
 * server moves it straight on to Reconciliation Pending. The rule lives in
 * `services/cheque_payments.py`; this module only shapes the request and reads the row.
 *
 * Since #1414 (spec #1407) a cheque request starts from the cheque's photo, and the server makes the
 * payment's own new one-line Cheque from it (`api/payments/payment_cheque.py`).
 */

import { CHEQUE_BANK, type ChequeBank } from "@/types/NirmaanStack/Cheques";
import { parseNumber } from "@/utils/parseNumber";

import type { TdsForecast } from "./tdsForecast";

export const PAYMENT_MODE_ONLINE = "Online";
export const PAYMENT_MODE_CHEQUE = "Cheque";
export type PaymentMode = typeof PAYMENT_MODE_ONLINE | typeof PAYMENT_MODE_CHEQUE;

/**
 * The dialog's own state. The cheque fields carry the cheque form's names (`chequePhoto.ts`), so
 * the photo reader fills them. There is no bank: a Payment cheque is drawn on ICICI Bank (#1516).
 * `cheque_date` is the `<input type="date">` value, `YYYY-MM-DD`; `amount` is what the cheque is
 * written for, as its input holds it.
 */
export interface PaymentModeValue {
	mode: PaymentMode;
	cheque_no: string;
	cheque_date: string;
	amount: number | string;
	/** The uploaded cheque photo's file URL; empty until it is uploaded. */
	attachment: string;
	/** True while the photo uploads or is read: the fields may still change under the user. */
	photoBusy: boolean;
	/**
	 * A Work Order cheque whose TDS the vendor would bear: the requester chose that the company bears it, so the
	 * cheque is written for the whole amount (`tdsPreview.withCompanyBearingTds`). Sent as `tds_by_company`.
	 */
	tds_by_company?: boolean;
}

export const EMPTY_PAYMENT_MODE: PaymentModeValue = {
	mode: PAYMENT_MODE_ONLINE,
	cheque_no: "",
	cheque_date: "",
	amount: "",
	attachment: "",
	photoBusy: false,
};

/**
 * Does Request Payment on this record offer Cheque? On a PO and on a Work Order (ADR-0035 Amendment D).
 * The server allows the same two (`services/cheques/payment_rules.cheque_mode_problem`).
 */
export const chequeModeOffered = (docType: string): boolean =>
	docType === "Procurement Orders" || docType === "Service Requests";

/**
 * Must the cheque be written for "Write the cheque for" before Request is allowed? On a Work Order only
 * (ADR-0035 Amendment D, rule 1): approval takes the TDS from the cheque, so a cheque for the wrong figure
 * would pay the vendor the wrong amount. The server refuses the same
 * (`payment_rules.wo_cheque_amount_problem`). A PO cheque keeps the soft warning.
 */
export const chequeAmountMustMatch = (docType: string): boolean => docType === "Service Requests";

/** What the create endpoints take (`create_payment_request_for_service`, `create_project_payment`). */
export interface PaymentModeArgs {
	mode_of_payment: PaymentMode;
	bank?: ChequeBank;
	bank_name?: string;
	cheque_no?: string;
	cheque_date?: string;
	cheque_amount?: number;
	cheque_attachment?: string;
	/** 1: the company bears this Work Order cheque's TDS (`payment_cheque.refuse_unless_wo_cheque_matches`). */
	tds_by_company?: 1;
}

/**
 * Online needs nothing more. A cheque needs its photo (uploaded and read), number, date and an amount,
 * and a bank + number not already recorded: `duplicateOf` is the Cheque that has them
 * (`useDuplicateChequeOf`), "" when none. The server refuses the same
 * (`payment_cheque.refuse_unless_cheque_can_be_made`). The bank is not asked: it is ICICI Bank.
 */
export const isPaymentModeComplete = (v: PaymentModeValue, duplicateOf: string): boolean =>
	v.mode !== PAYMENT_MODE_CHEQUE ||
	(!v.photoBusy &&
		!duplicateOf &&
		v.attachment !== "" &&
		v.cheque_no.trim() !== "" &&
		v.cheque_date.trim() !== "" &&
		parseNumber(v.amount) > 0);

/**
 * What a request sends. A Payment cheque is always drawn on ICICI Bank, the only bank whose statement the
 * import reads, since only an imported line clears a cheque (#1516); the server refuses any other bank.
 */
export const paymentModeArgs = (v: PaymentModeValue): PaymentModeArgs =>
	v.mode === PAYMENT_MODE_CHEQUE
		? {
				mode_of_payment: PAYMENT_MODE_CHEQUE,
				bank: CHEQUE_BANK.ICICI,
				cheque_no: v.cheque_no.trim(),
				cheque_date: v.cheque_date,
				cheque_amount: parseNumber(v.amount),
				cheque_attachment: v.attachment,
			}
		: { mode_of_payment: PAYMENT_MODE_ONLINE };

/** Was this payment requested as a cheque? Blank (every payment before the field) reads as Online. */
export const isChequePayment = (row?: { mode_of_payment?: string | null } | null): boolean =>
	(row?.mode_of_payment || "").trim() === PAYMENT_MODE_CHEQUE;

/**
 * What this payment's cheque is written for. A cheque requested here pays this one payment (#1414);
 * joining several payments on one cheque is done from the Cheque Tracker.
 *
 * ⚠️ AFTER TDS (owner, 2026-09-19). A Work Order payment is netted at approval — ₹50,000 requested
 * at 2% is recorded as ₹49,000 — and the cheque must match what the record will say, or the
 * vendor is overpaid by the tax and reconciliation cannot match the bank line. A company-borne
 * Work Order (Miscellaneous / Transportation only) is not reduced, which the server's forecast already
 * reflects in its `net` (`tdsPreview.toTdsForecast`); a Procurement Order has no forecast and is written
 * for the amount.
 */
export const chequeAmountFor = (amount: number, tds: TdsForecast | null): number =>
	tds ? tds.net : amount;

/**
 * Within this much the cheque's amount is taken to match (the Cheque lines' gap rule, spec #1407). The server's
 * Work Order rule uses the same ₹2 (`payment_rules.WO_CHEQUE_AMOUNT_TOLERANCE`).
 */
const AMOUNT_TOLERANCE = 2;

export interface ChequeAmountHint {
	/** `gross`: a Work Order cheque written for the amount before TDS. `differs`: any other gap. */
	kind: "gross" | "differs";
	/** What the cheque should be written for (`chequeAmountFor`). */
	expected: number;
	/** The amount requested. */
	gross: number;
	/** The TDS forecast to be withheld; 0 when none. */
	tds: number;
}

/**
 * The amount a request stores: whole rupees, a half going to the even rupee, as the server rounds it
 * (`tds_forecast.request_amount_as_stored`, Python's `round`).
 */
export const requestAmountAsStored = (amount: number): number => {
	const floor = Math.floor(amount);
	if (Math.abs(amount - floor - 0.5) < 1e-9) return floor % 2 === 0 ? floor : floor + 1;
	return Math.round(amount);
};

/**
 * The warning on the cheque's amount (read off the photo or typed), or null when it matches what the
 * cheque should be written for, within ₹2. On a PO it never blocks the request; a Work Order dialog holds
 * Request on it (`chequeAmountMustMatch`).
 *
 * `wholeExact` (a Work Order cheque, G9): a cheque for the whole amount (Company chosen, a company-borne Work
 * Order, no forecast) must equal the request as stored, to the rupee, so the payment approval keeps whole and
 * the bank line agree. The server refuses the same (`payment_rules.wo_cheque_amount_problem`, `whole`). A
 * Vendor cheque, written for the net, keeps its ±₹2.
 */
export const chequeAmountHint = (
	chequeAmount: number | string,
	requested: number,
	tds: TdsForecast | null,
	{ wholeExact = false }: { wholeExact?: boolean } = {}
): ChequeAmountHint | null => {
	const amount = parseNumber(chequeAmount);
	if (amount <= 0 || requested <= 0) return null;
	if (wholeExact) {
		const stored = requestAmountAsStored(requested);
		if (!tds || tds.net === stored) {
			if (amount === stored) return null;
			return { kind: "differs", expected: stored, gross: requested, tds: tds ? tds.tds : 0 };
		}
	}
	const expected = chequeAmountFor(requested, tds);
	if (Math.abs(amount - expected) <= AMOUNT_TOLERANCE) return null;
	const withheld = tds ? tds.tds : 0;
	const gross = expected !== requested && Math.abs(amount - requested) <= AMOUNT_TOLERANCE;
	return { kind: gross ? "gross" : "differs", expected, gross: requested, tds: withheld };
};

export interface ModeTally {
	count: number;
	total: number;
}

/**
 * A bulk selection split by Mode of Payment, for the confirm dialog's "Mode of Payment" box.
 * Payments only: an expense has no mode and is left out of both lines.
 */
export const paymentModeSummary = (
	rows: ReadonlyArray<{ source?: string; mode_of_payment?: string | null; amount?: number | string }>
): { online: ModeTally; cheque: ModeTally } => {
	const online: ModeTally = { count: 0, total: 0 };
	const cheque: ModeTally = { count: 0, total: 0 };
	for (const r of rows) {
		if (r.source !== "Vendor Payment") continue;
		const tally = isChequePayment(r) ? cheque : online;
		tally.count += 1;
		tally.total += parseNumber(r.amount);
	}
	return { online, cheque };
};
