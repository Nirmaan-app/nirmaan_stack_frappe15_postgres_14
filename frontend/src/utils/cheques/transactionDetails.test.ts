import { describe, expect, it } from "vitest";

import { listedInTransactionDetails, pendingChequePayments } from "./transactionDetails";

const WAITING = ["Requested", "CEO Pending", "Approved", "Reconciliation Pending"];
const EVERY_STATUS = [...WAITING, "Rejected", "Paid"];

describe("listedInTransactionDetails", () => {
    it.each(WAITING)("hides a cheque payment at %s: the bank has not paid it yet", (status) => {
        expect(listedInTransactionDetails({ mode_of_payment: "Cheque", status })).toBe(false);
    });

    it("lists a cheque payment once it is Paid", () => {
        expect(listedInTransactionDetails({ mode_of_payment: "Cheque", status: "Paid" })).toBe(true);
    });

    it("lists a Rejected cheque payment, so the PO page shows the rejection and can delete it", () => {
        expect(listedInTransactionDetails({ mode_of_payment: "Cheque", status: "Rejected" })).toBe(true);
    });

    it.each(EVERY_STATUS)("lists an online payment at %s, as before", (status) => {
        expect(listedInTransactionDetails({ mode_of_payment: "Online", status })).toBe(true);
    });

    it.each(EVERY_STATUS)("lists a payment with no mode (read as Online) at %s", (status) => {
        expect(listedInTransactionDetails({ mode_of_payment: "", status })).toBe(true);
        expect(listedInTransactionDetails({ status })).toBe(true);
    });
});

describe("pendingChequePayments", () => {
    // The worked example: two waiting cheques of ₹29,400 each are left out; Paid, Rejected and Online are listed.
    const payments = [
        { name: "P1", mode_of_payment: "Cheque", status: "Reconciliation Pending", cheque_no: "930117", net: 29400 },
        { name: "P2", mode_of_payment: "Cheque", status: "CEO Pending", cheque_no: "930118", net: 29400 },
        { name: "P3", mode_of_payment: "Cheque", status: "Paid", cheque_no: "930101", net: 20000 },
        { name: "P4", mode_of_payment: "Cheque", status: "Rejected", cheque_no: "930105", net: 10000 },
        { name: "P5", mode_of_payment: "Online", status: "Requested", net: 15000 },
    ];

    it("counts only the cheque payments the list leaves out, at their cheque amount", () => {
        const { rows, total } = pendingChequePayments(payments, (p) => p.net);
        expect(rows).toEqual([
            { name: "P1", cheque_no: "930117", status: "Reconciliation Pending", amount: 29400 },
            { name: "P2", cheque_no: "930118", status: "CEO Pending", amount: 29400 },
        ]);
        expect(total).toBe(58800);
    });

    it("is empty when every cheque payment is Paid or Rejected, or there are no payments", () => {
        expect(pendingChequePayments(payments.slice(2), (p) => p.net)).toEqual({ rows: [], total: 0 });
        expect(pendingChequePayments(undefined, () => 0)).toEqual({ rows: [], total: 0 });
    });

    it("sums paise without drift", () => {
        const odd = [0.1, 0.2].map((net, i) => ({ name: `Q${i}`, mode_of_payment: "Cheque", status: "Approved", net }));
        expect(pendingChequePayments(odd, (p) => p.net).total).toBe(0.3);
    });
});
