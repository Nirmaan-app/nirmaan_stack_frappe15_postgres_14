import { describe, expect, it } from "vitest";
import {
  creditNoteSave,
  kindChoiceNote,
  offersGoodsReturned,
  pickCreditReason,
  settleCreditReason,
  showsKindChoice,
  signFigureText,
} from "./invoiceCreditNote";

describe("showsKindChoice", () => {
  it("hides the Invoice / Credit Note choice when the AI read a credit note", () => {
    expect(showsKindChoice(true)).toBe(false);
  });
  it("shows it when the AI read an invoice or could not read the file", () => {
    expect(showsKindChoice(false)).toBe(true);
  });
});

describe("creditNoteSave", () => {
  it("saves an Invoice as before: flag 0, plus amounts, plus qty", () => {
    expect(creditNoteSave("invoice", null)).toEqual({ isCreditNote: false, negativeAmounts: false, negativeQty: false });
  });
  it("ignores a stale reason on an Invoice", () => {
    expect(creditNoteSave("invoice", "returned")).toEqual(creditNoteSave("invoice", null));
  });
  it("saves goods returned like the old Add Invoice + AI credit: flag 0, minus amounts, minus qty", () => {
    expect(creditNoteSave("credit", "returned")).toEqual({ isCreditNote: false, negativeAmounts: true, negativeQty: true });
  });
  it("saves price / discount like the old Add Credit: flag 1, minus amounts, qty untouched", () => {
    expect(creditNoteSave("credit", "price")).toEqual({ isCreditNote: true, negativeAmounts: true, negativeQty: false });
  });
  it("has no save until Goods returned? is answered", () => {
    expect(creditNoteSave("credit", null)).toBeNull();
  });
});

describe("signFigureText", () => {
  it.each([
    ["9440", true, "-9440"],
    ["-9440", true, "-9440"],
    ["-9440", false, "9440"],
    ["59000", false, "59000"],
    ["1,770.50", true, "-1770.5"],
    ["", true, ""],
    ["0", true, "0"],
    ["abc", true, "abc"],
  ])("%s, negative=%s -> %s", (value, negative, expected) => {
    expect(signFigureText(value, negative)).toBe(expected);
  });
});

describe("pickCreditReason", () => {
  const po = [{ quote: 170 }, { quote: 40 }, { quote: 110 }];
  const gum = { description: "Gum", po_item_name: "Gum", quantity: 40, rate: 170, po_row: 0, status: "matched" };

  it("goods returned: every line at the PO rate (VI-2026-05783, gum 40 x 170)", () => {
    expect(pickCreditReason([gum], po)).toEqual({
      reason: "returned",
      note: "Picked from the PDF: Gum 40 × ₹170 at the PO rate.",
    });
  });
  it("counts a rate within 5% of the PO rate as the PO rate (46.2 on 46.23)", () => {
    expect(pickCreditReason([{ ...gum, rate: 46.2 }], [{ quote: 46.23 }])?.reason).toBe("returned");
  });
  it("reads a minus qty / rate as its size", () => {
    expect(pickCreditReason([{ ...gum, quantity: -40, rate: -170 }], po)?.reason).toBe("returned");
  });
  it("price: a qty below the PO rate is a discount (VI-2026-05219, 130 x 10 on a 40 item)", () => {
    expect(pickCreditReason([{ ...gum, po_item_name: "Bolt", quantity: 130, rate: 10, po_row: 1 }], po)).toEqual({
      reason: "price",
      note: "Picked from the PDF: Bolt 130 × ₹10, below PO rate ₹40.",
    });
  });
  it("price: 20 x 82 on a 110 item (VI-2026-05986)", () => {
    expect(pickCreditReason([{ ...gum, quantity: 20, rate: 82, po_row: 2 }], po)?.reason).toBe("price");
  });
  it("price: a 'Rate Difference' line, even unmatched", () => {
    const line = { description: "Rate Difference", quantity: 1, rate: 1300, status: "unmatched" };
    expect(pickCreditReason([line], po)?.reason).toBe("price");
  });
  it("price: a line with no qty", () => {
    expect(pickCreditReason([{ ...gum, quantity: null }], po)?.reason).toBe("price");
  });
  it("uses amount / qty when the rate was not read", () => {
    expect(pickCreditReason([{ ...gum, rate: null, amount: 6800 }], po)?.reason).toBe("returned");
  });
  it("skips charge lines (freight, round off)", () => {
    const freight = { description: "Freight", quantity: 1, rate: 500, status: "non_item" };
    expect(pickCreditReason([gum, freight], po)?.note).toBe("Picked from the PDF: Gum 40 × ₹170 at the PO rate.");
  });
  it("adds a count when there are more lines", () => {
    expect(pickCreditReason([gum, gum, gum], po)?.note).toContain("(+2 more lines)");
  });
  it.each([
    ["no lines", []],
    ["only charge lines", [{ description: "Round off", quantity: 1, rate: 1, status: "non_item" }]],
    ["a line not mapped to a PO item (VI-2026-06073 RJ45)", [gum, { ...gum, status: "unmatched", po_row: null }]],
    ["a rate above the PO rate", [{ ...gum, rate: 250 }]],
    ["returned and price lines mixed", [gum, { ...gum, quantity: 130, rate: 10, po_row: 1 }]],
  ])("asks when %s", (_label, lines) => {
    expect(pickCreditReason(lines as never, po)).toBeNull();
  });
  it("asks when the PO items are missing", () => {
    expect(pickCreditReason([gum], null)).toBeNull();
  });
});

describe("offersGoodsReturned", () => {
  const matched = { description: "Gum", quantity: 40, rate: 170, po_row: 0, status: "matched" };
  it("offers Yes when a line is matched to a PO item", () => {
    expect(offersGoodsReturned([matched])).toBe(true);
  });
  it.each([
    ["no read (Auto-fill Failed)", null],
    ["no lines", []],
    ["only charge lines", [{ description: "Freight", quantity: 1, status: "non_item" }]],
    ["only unmatched lines", [{ ...matched, status: "unmatched", po_row: null }]],
    ["a matched status with no PO row", [{ ...matched, po_row: null }]],
  ])("does not offer Yes with %s", (_label, lines) => {
    expect(offersGoodsReturned(lines as never)).toBe(false);
  });
});

describe("settleCreditReason", () => {
  const matched = { description: "Gum", quantity: 40, rate: 170, po_row: 0, status: "matched" };
  it("keeps the answer when matched lines exist", () => {
    expect(settleCreditReason("returned", [matched])).toBe("returned");
    expect(settleCreditReason("price", [matched])).toBe("price");
    expect(settleCreditReason(null, [matched])).toBeNull();
  });
  it("answers price / discount when no line is matched, even over a Yes", () => {
    expect(settleCreditReason("returned", [])).toBe("price");
    expect(settleCreditReason(null, null)).toBe("price");
  });
  it("never pre-picks Yes from a PDF with no matched lines", () => {
    const unmatched = [{ ...matched, status: "unmatched", po_row: null }];
    const pick = pickCreditReason(unmatched, [{ quote: 170 }]);
    expect(pick?.reason).not.toBe("returned");
    expect(settleCreditReason(pick?.reason ?? null, unmatched)).toBe("price");
  });
});

describe("kindChoiceNote", () => {
  it("says the AI found no credit note when it read the file", () => {
    expect(kindChoiceNote(false)).toBe(
      "The AI did not find a credit note. If this document is a credit note, pick Credit Note."
    );
  });
  it("says the file could not be read when the read failed", () => {
    expect(kindChoiceNote(true)).toBe(
      "The file could not be read. If this document is a credit note, pick Credit Note."
    );
  });
});
