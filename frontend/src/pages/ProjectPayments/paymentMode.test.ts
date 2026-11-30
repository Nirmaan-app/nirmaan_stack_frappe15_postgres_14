import { describe, expect, it } from "vitest";

import {
	chequeAmountFor,
	chequeAmountHint,
	chequeAmountMustMatch,
	chequeModeOffered,
	EMPTY_PAYMENT_MODE,
	isChequePayment,
	isPaymentModeComplete,
	paymentModeArgs,
	requestAmountAsStored,
	paymentModeSummary,
	type PaymentModeValue,
} from "./paymentMode";
import type { TdsForecast } from "./tdsForecast";

// The server's forecasts (`services/tds_forecast`), in the shape the cheque fields read (`toTdsForecast`).
const WITHHELD: TdsForecast = { ratePct: 2, tds: 1000, net: 49000 };
const COMPANY_BORNE: TdsForecast = { ratePct: 2, tds: 1000, net: 50000 };

/** A cheque as the dialog holds it once its photo is uploaded and read. */
const cheque: PaymentModeValue = {
	...EMPTY_PAYMENT_MODE,
	mode: "Cheque",
	cheque_no: " 004512 ",
	cheque_date: "2026-09-19",
	amount: "49000",
	attachment: "/private/files/cheque.jpg",
};

describe("paymentMode", () => {
	it("an online request needs nothing more and sends only its mode", () => {
		expect(isPaymentModeComplete(EMPTY_PAYMENT_MODE, "")).toBe(true);
		expect(paymentModeArgs(EMPTY_PAYMENT_MODE)).toEqual({ mode_of_payment: "Online" });
	});

	it("a cheque needs its photo, number, date and amount", () => {
		expect(isPaymentModeComplete(cheque, "")).toBe(true);
		expect(isPaymentModeComplete({ ...cheque, attachment: "" }, "")).toBe(false);
		expect(isPaymentModeComplete({ ...cheque, cheque_no: "  " }, "")).toBe(false);
		expect(isPaymentModeComplete({ ...cheque, cheque_date: "" }, "")).toBe(false);
		expect(isPaymentModeComplete({ ...cheque, amount: "" }, "")).toBe(false);
		expect(isPaymentModeComplete({ ...cheque, amount: 0 }, "")).toBe(false);
	});

	it("a cheque cannot be requested while its photo is read, or once its number is already recorded", () => {
		expect(isPaymentModeComplete({ ...cheque, photoBusy: true }, "")).toBe(false);
		expect(isPaymentModeComplete(cheque, "CHQ-26-00007")).toBe(false);
	});

	it("sends the cheque trimmed, leading zeros kept, drawn on ICICI Bank", () => {
		expect(paymentModeArgs(cheque)).toEqual({
			mode_of_payment: "Cheque",
			bank: "ICICI Bank",
			cheque_no: "004512",
			cheque_date: "2026-09-19",
			cheque_amount: 49000,
			cheque_attachment: "/private/files/cheque.jpg",
		});
	});

	it("a Payment cheque is always drawn on ICICI Bank, the only bank whose statement clears it (#1516)", () => {
		expect(paymentModeArgs(cheque)).toMatchObject({ bank: "ICICI Bank" });
		expect(paymentModeArgs(cheque)).not.toHaveProperty("bank_name");
	});

	it("reads a blank mode as Online", () => {
		expect(isChequePayment({ mode_of_payment: "Cheque" })).toBe(true);
		expect(isChequePayment({ mode_of_payment: "" })).toBe(false);
		expect(isChequePayment({})).toBe(false);
		expect(isChequePayment(null)).toBe(false);
	});

	describe("the cheque is written for the amount AFTER TDS", () => {
		it("an ordinary Work Order: 50,000 at 2% is a 49,000 cheque", () => {
			expect(chequeAmountFor(50000, WITHHELD)).toBe(49000);
		});

		it("a company-borne Work Order is written for the full amount", () => {
			expect(chequeAmountFor(50000, COMPANY_BORNE)).toBe(50000);
		});

		it("a payment with no forecast (a GST payment, a Procurement Order) is written for the amount", () => {
			expect(chequeAmountFor(50000, null)).toBe(50000);
		});
	});

	describe("chequeAmountHint: a soft warning on the cheque's amount, never a block", () => {
		const wo = WITHHELD;

		it("says nothing when the cheque matches what it should be written for, within ₹2", () => {
			expect(chequeAmountHint(49000, 50000, wo)).toBeNull();
			expect(chequeAmountHint("49001.5", 50000, wo)).toBeNull();
			expect(chequeAmountHint(50000, 50000, null)).toBeNull();
		});

		it("says nothing before there is an amount", () => {
			expect(chequeAmountHint("", 50000, wo)).toBeNull();
		});

		it("on a Work Order, names a cheque written for the gross amount", () => {
			expect(chequeAmountHint(50000, 50000, wo)).toEqual({ kind: "gross", expected: 49000, gross: 50000, tds: 1000 });
		});

		it("names any other difference", () => {
			expect(chequeAmountHint(45000, 50000, wo)).toEqual({ kind: "differs", expected: 49000, gross: 50000, tds: 1000 });
			expect(chequeAmountHint(45000, 50000, null)).toEqual({ kind: "differs", expected: 50000, gross: 50000, tds: 0 });
		});

		it("a company-borne Work Order's cheque is the full amount, so the gross is right", () => {
			expect(chequeAmountHint(50000, 50000, COMPANY_BORNE)).toBeNull();
		});
	});
});

describe("paymentModeSummary", () => {
	it("splits payments by mode, a blank mode reading as Online, and leaves expenses out", () => {
		expect(
			paymentModeSummary([
				{ source: "Vendor Payment", mode_of_payment: "Cheque", amount: 162075 },
				{ source: "Vendor Payment", mode_of_payment: "Online", amount: 20000 },
				{ source: "Vendor Payment", mode_of_payment: "", amount: "5000" },
				{ source: "Project Expense", mode_of_payment: "", amount: "75000" },
			])
		).toEqual({ online: { count: 2, total: 25000 }, cheque: { count: 1, total: 162075 } });
	});
});

describe("chequeModeOffered", () => {
	it("offers Cheque on a PO and on a Work Order payment (ADR-0035 Amendment D)", () => {
		expect(chequeModeOffered("Procurement Orders")).toBe(true);
		expect(chequeModeOffered("Service Requests")).toBe(true);
		expect(chequeModeOffered("Project Expenses")).toBe(false);
	});
});

describe("chequeAmountMustMatch", () => {
	it("holds a Work Order cheque to its figure; a PO cheque keeps the soft warning", () => {
		expect(chequeAmountMustMatch("Service Requests")).toBe(true);
		expect(chequeAmountMustMatch("Procurement Orders")).toBe(false);
	});

	it("a ₹30,000 Work Order request at 2%: ₹29,400 matches, the gross does not", () => {
		const tds: TdsForecast = { ratePct: 2, tds: 600, net: 29400 };
		expect(chequeAmountHint(29400, 30000, tds)).toBeNull();
		expect(chequeAmountHint(29402, 30000, tds)).toBeNull();
		expect(chequeAmountHint(30000, 30000, tds)?.kind).toBe("gross");
		expect(chequeAmountHint(29000, 30000, tds)?.kind).toBe("differs");
	});

	it("G9: a Work Order cheque for the whole amount must be the request to the rupee", () => {
		const company: TdsForecast = { ratePct: 2, tds: 600, net: 30000 };
		const whole = { wholeExact: true };
		expect(chequeAmountHint(30000, 30000, company, whole)).toBeNull();
		expect(chequeAmountHint(29999, 30000, company, whole)).toEqual({ kind: "differs", expected: 30000, gross: 30000, tds: 600 });
		expect(chequeAmountHint(30001, 30000, company, whole)?.expected).toBe(30000);
		// No forecast (no rate, a GST payment): the whole amount as the request stores it, in whole rupees.
		expect(chequeAmountHint(29999, 30000, null, whole)?.expected).toBe(30000);
		expect(chequeAmountHint(30000, 30000.4, null, whole)).toBeNull();
		// A Vendor cheque keeps its ±₹2.
		const vendor: TdsForecast = { ratePct: 2, tds: 600, net: 29400 };
		expect(chequeAmountHint(29402, 30000, vendor, whole)).toBeNull();
	});

	it("a PO cheque keeps its ±₹2 soft warning on the whole amount", () => {
		expect(chequeAmountHint(29999, 30000, null)).toBeNull();
	});
});

describe("requestAmountAsStored", () => {
	it("whole rupees, a half to the even rupee, as the server stores a request (Python's round)", () => {
		expect(requestAmountAsStored(30000.4)).toBe(30000);
		expect(requestAmountAsStored(30000.6)).toBe(30001);
		expect(requestAmountAsStored(30000.5)).toBe(30000);
		expect(requestAmountAsStored(30001.5)).toBe(30002);
	});
});
