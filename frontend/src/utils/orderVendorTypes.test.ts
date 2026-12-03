import { describe, expect, it } from "vitest";

import { ORDER_PICKERS, orderVendorFilters, vendorOfferedForOrder } from "./orderVendorTypes";

/** Which of these vendors a picker offers, read through the Frappe filter every picker sends. */
const offeredBy = (picker: (typeof ORDER_PICKERS)[number], vendors: { name: string; vendor_type: string }[]) => {
    const [[field, op, types]] = orderVendorFilters(picker);
    expect([field, op]).toEqual(["vendor_type", "in"]);
    return vendors.filter((v) => (types as string[]).includes(v.vendor_type)).map((v) => v.name);
};

const VENDORS = [
    { name: "VEN-Material-1", vendor_type: "Material" },
    { name: "VEN-Service-1", vendor_type: "Service" },
    { name: "VEN-Both-1", vendor_type: "Material & Service" },
    { name: "VEN-Expense-1", vendor_type: "Expense Vendor" },
    { name: "VEN-Blank-1", vendor_type: "" },
];

describe("vendors offered for orders", () => {
    it("a Purchase Order picker offers Material and Material & Service vendors", () => {
        expect(offeredBy("Purchase Order", VENDORS)).toEqual(["VEN-Material-1", "VEN-Both-1"]);
    });

    it("a Work Order picker offers Service and Material & Service vendors", () => {
        expect(offeredBy("Work Order", VENDORS)).toEqual(["VEN-Service-1", "VEN-Both-1"]);
    });

    it("the Custom PR and Delivery Challan pickers offer every order vendor type", () => {
        for (const picker of ["Custom PR", "Delivery Challan"] as const) {
            expect(offeredBy(picker, VENDORS)).toEqual(["VEN-Material-1", "VEN-Service-1", "VEN-Both-1"]);
        }
    });

    it("an Expense Vendor promoted by Add Vendor is offered under its old ID (#1821)", () => {
        const promoted = [{ name: "VEN-Expense-1", vendor_type: "Material" }];
        expect(offeredBy("Purchase Order", promoted)).toEqual(["VEN-Expense-1"]);
        expect(offeredBy("Custom PR", promoted)).toEqual(["VEN-Expense-1"]);
        expect(offeredBy("Work Order", [{ name: "VEN-Expense-2", vendor_type: "Service" }])).toEqual(["VEN-Expense-2"]);
    });

    it("no order picker offers a Vendor of any other type", () => {
        for (const picker of ORDER_PICKERS) {
            expect(offeredBy(picker, VENDORS)).not.toContain("VEN-Expense-1");
            expect(offeredBy(picker, VENDORS)).not.toContain("VEN-Blank-1");
            expect(vendorOfferedForOrder("Expense Vendor", picker)).toBe(false);
            expect(vendorOfferedForOrder(undefined, picker)).toBe(false);
        }
    });
});
