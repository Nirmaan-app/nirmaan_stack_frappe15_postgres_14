/**
 * The PO "Add Invoice" form decides Invoice or Credit Note itself (the "Add Credit" button is gone).
 *
 * - The AI read a credit note → the form is a Credit Note; no Invoice / Credit Note choice is shown.
 * - The AI read an invoice, or could not read the file → the form shows the Invoice / Credit Note choice.
 * - A Credit Note asks "Goods returned?"; `pickCreditReason` answers it from the PDF's lines where they
 *   are clear (the user can still change it). The two answers save exactly what the two old buttons saved,
 *   so stored data, the Invoice Qty recompute and old invoices are unchanged:
 *     returned → old "Add Invoice" + AI credit: is_credit_note 0, amounts minus, line qty minus
 *                (lowers Invoice Qty).
 *     price    → old "Add Credit": is_credit_note 1, amounts minus, line qty as read
 *                (the recompute skips is_credit_note = 1, so Invoice Qty does not change).
 */

import { formatToRoundedIndianRupee } from "@/utils/FormatPrice";

/** What the uploaded document is. */
export type InvoiceKind = "invoice" | "credit";

/** The answer to "Goods returned?" on a Credit Note: goods came back, or only the price / a discount. */
export type CreditReason = "returned" | "price";

/** How the form's choice is saved. */
export interface CreditNoteSave {
  /** The `is_credit_note` flag sent to `update_invoice_data`. */
  isCreditNote: boolean;
  /** Amount, base and GST are stored minus. */
  negativeAmounts: boolean;
  /** Every mapped line's qty is stored minus (lowers Invoice Qty). */
  negativeQty: boolean;
}

/** Whether the form shows the Invoice / Credit Note choice: only when the AI did not read a credit note. */
export const showsKindChoice = (aiReadCredit: boolean): boolean => !aiReadCredit;

/** The line under the Invoice / Credit Note choice: why it is shown (no credit note found, or no read at all). */
export const kindChoiceNote = (readFailed: boolean): string =>
  `${readFailed ? "The file could not be read." : "The AI did not find a credit note."} ` +
  "If this document is a credit note, pick Credit Note.";

/**
 * How a choice is saved, or null while a Credit Note still waits for its "Goods returned?" answer
 * (the form refuses to continue until it is answered).
 */
export const creditNoteSave = (kind: InvoiceKind, reason: CreditReason | null): CreditNoteSave | null => {
  if (kind === "invoice") return { isCreditNote: false, negativeAmounts: false, negativeQty: false };
  if (reason === "returned") return { isCreditNote: false, negativeAmounts: true, negativeQty: true };
  if (reason === "price") return { isCreditNote: true, negativeAmounts: true, negativeQty: false };
  return null;
};

/** One credit-note line as the AI read it and mapped it to the PO (a `line_match.mappings` row). */
export interface CreditLine {
  description?: string | null;
  quantity?: number | string | null;
  rate?: number | string | null;
  amount?: number | string | null;
  po_row?: number | null;
  po_item_name?: string | null;
  status?: string | null;
}

/** The PO item a line maps to (`po_items[po_row]`); only its rate is read. */
export interface CreditPoItem {
  quote?: number | string | null;
}

/** The "Goods returned?" answer read from the PDF's lines, with the line that shows why. */
export interface CreditReasonPick {
  reason: CreditReason;
  note: string;
}

/** A line rate within 5% of the PO rate counts as the PO rate. */
const SAME_RATE_TOLERANCE = 0.05;
const PRICE_WORDS_RE = /\b(rate\s*diff\w*|price\s*diff\w*|discount)\b/i;

const num = (v: unknown): number => {
  const n = Number(String(v ?? "").replace(/,/g, ""));
  return Number.isFinite(n) ? Math.abs(n) : 0;
};

type LineVerdict = { reason: CreditReason | null; note: string };

const judgeLine = (line: CreditLine, poItems: CreditPoItem[]): LineVerdict => {
  const qty = num(line.quantity);
  const rate = num(line.rate) || (qty ? num(line.amount) / qty : 0);
  const what = line.po_item_name || line.description || "line";
  if (PRICE_WORDS_RE.test(line.description || "")) {
    return { reason: "price", note: `"${line.description}"` };
  }
  if (!qty) return { reason: "price", note: `${what} has no qty` };
  const quote = line.status === "matched" && line.po_row != null ? num(poItems[line.po_row]?.quote) : 0;
  if (!quote || !rate) return { reason: null, note: "" };
  const shown = `${what} ${qty} × ${formatToRoundedIndianRupee(rate)}`;
  if (Math.abs(rate - quote) <= quote * SAME_RATE_TOLERANCE) {
    return { reason: "returned", note: `${shown} at the PO rate` };
  }
  if (rate < quote) return { reason: "price", note: `${shown}, below PO rate ${formatToRoundedIndianRupee(quote)}` };
  return { reason: null, note: "" };
};

/**
 * Answer "Goods returned?" from the credit note's own lines, or null when the form must ask.
 *
 * Charge lines (freight, round off, GST — `status` "non_item") are skipped. Each remaining line is:
 *   returned → mapped to a PO item at the PO rate (±5%);
 *   price    → says "rate difference" / "price difference" / "discount", has no qty, or is mapped
 *              to a PO item below the PO rate (e.g. 130 × ₹10 on a ₹40 item is ₹10 off each unit);
 *   unclear  → anything else (not mapped, or above the PO rate).
 * Every line returned → returned; every line price → price; no lines, or any unclear or mixed → null.
 */
export const pickCreditReason = (
  lines: CreditLine[] | null | undefined,
  poItems: CreditPoItem[] | null | undefined
): CreditReasonPick | null => {
  const goods = (lines ?? []).filter((l) => l.status !== "non_item");
  if (goods.length === 0) return null;
  const verdicts = goods.map((l) => judgeLine(l, poItems ?? []));
  const reason = verdicts[0].reason;
  if (!reason || verdicts.some((v) => v.reason !== reason)) return null;
  const more = verdicts.length > 1 ? ` (+${verdicts.length - 1} more line${verdicts.length > 2 ? "s" : ""})` : "";
  return { reason, note: `Picked from the PDF: ${verdicts[0].note}${more}.` };
};

/** A line matched to a PO item: the only lines "Goods returned? Yes" can put a minus qty on. */
const isMatchedLine = (line: CreditLine): boolean => line.status === "matched" && line.po_row != null;

/**
 * Whether "Goods returned? Yes" may be offered: only when a line is matched to a PO item. With none
 * (the read failed, found no item lines, or none matched), Yes would save a counted entry with no
 * lines, and the recount's ORDERED-FB rule would raise Invoice Qty to the ordered qty.
 */
export const offersGoodsReturned = (lines: CreditLine[] | null | undefined): boolean =>
  (lines ?? []).some(isMatchedLine);

/** The "Goods returned?" answer the form saves: price / discount when Yes is not offered, else as given. */
export const settleCreditReason = (
  reason: CreditReason | null,
  lines: CreditLine[] | null | undefined
): CreditReason | null => (offersGoodsReturned(lines) ? reason : "price");

/**
 * A typed figure with the sign the chosen kind shows: minus on a Credit Note, plus on an Invoice.
 * Blank, zero and non-numeric text are returned unchanged.
 */
export const signFigureText = (value: string, negative: boolean): string => {
  const n = Number(String(value).replace(/,/g, ""));
  if (!value || !Number.isFinite(n) || n === 0) return value;
  return String(negative ? -Math.abs(n) : Math.abs(n));
};
