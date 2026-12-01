// @vitest-environment jsdom
import { createRoot, type Root } from "react-dom/client";
import { act } from "react-dom/test-utils";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { EMPTY_PAYMENT_MODE, PAYMENT_MODE_CHEQUE, type PaymentModeValue } from "../paymentMode";
import { PaymentModeFields } from "./PaymentModeFields";

vi.mock("frappe-react-sdk", () => ({ useFrappeFileUpload: () => ({ upload: vi.fn(), loading: false }) }));
vi.mock("@/components/cheques/useChequePhotoReader", () => ({
  useChequePhotoReader: () => ({ photo: null, reading: false, read: vi.fn(), cancel: vi.fn() }),
  usePayeeVendorMismatch: () => null,
}));
vi.mock("@/components/cheques/useExistingCheque", () => ({ useExistingCheque: () => null }));

Reflect.set(globalThis, "IS_REACT_ACT_ENVIRONMENT", true);

const CHEQUE: PaymentModeValue = { ...EMPTY_PAYMENT_MODE, mode: PAYMENT_MODE_CHEQUE, amount: "20000" };

let container: HTMLDivElement;
let root: Root;

beforeEach(() => {
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
});

const render = (props: Partial<Parameters<typeof PaymentModeFields>[0]> = {}) =>
  act(() => root.render(<PaymentModeFields value={CHEQUE} onChange={vi.fn()} amount={20000} {...props} />));

const text = () => container.textContent ?? "";
const at = (s: string) => text().indexOf(s);

describe("the PO Request Payment dialog in Cheque mode is as before (owner, 2026-11-30)", () => {
  it('says "Write the cheque for" under the cheque fields, after the photo and the amount', () => {
    render();
    expect(text()).toContain("Write the cheque for ₹20,000.00.");
    expect(at("Write the cheque for")).toBeGreaterThan(at("Cheque photo"));
    expect(at("Write the cheque for")).toBeGreaterThan(at("Cheque amount"));
  });

  it("shows none of the Work Order cheque's box, Matches or Must be", () => {
    render();
    expect(text()).not.toContain("Request stays disabled");
    expect(text()).not.toContain("Matches");
    expect(text()).not.toContain("Must be");
  });
});

describe("the Work Order Request Payment dialog in Cheque mode (amountMustMatch)", () => {
  const tds = { ratePct: 2, tds: 400, net: 19600 };

  it("opens with the Write-the-cheque box above the photo, offers Vendor / Company, and checks the amount", () => {
    render({ amountMustMatch: true, tdsChoice: true, tds });
    expect(at("Write the cheque for")).toBeGreaterThanOrEqual(0);
    expect(at("Write the cheque for")).toBeLessThan(at("Cheque photo"));
    expect(text()).toContain("₹20,000.00 requested − ₹400.00 TDS (2%), withheld at approval.");
    expect(text()).toContain("borne by");
    expect(text()).toContain("Company");
    expect(text()).toContain("Must be ₹19,600.00");
  });
});

describe("G5: the Work Order cheque section when the TDS forecast call fails", () => {
  it("says the TDS could not be worked out and offers Retry, which asks again", () => {
    const retry = vi.fn();
    render({ amountMustMatch: true, amount: undefined, tdsFailed: true, onRetryTds: retry });
    expect(text()).toContain("The TDS could not be worked out");
    const button = [...container.querySelectorAll("button")].find((b) => b.textContent === "Retry");
    expect(button).toBeDefined();
    act(() => button!.click());
    expect(retry).toHaveBeenCalledTimes(1);
    expect(text()).not.toContain("Write the cheque for");
  });

  it("says nothing of it on a PO cheque", () => {
    render({ tdsFailed: true, onRetryTds: vi.fn() });
    expect(text()).not.toContain("could not be worked out");
  });
});
