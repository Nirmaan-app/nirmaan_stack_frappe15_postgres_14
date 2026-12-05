import { describe, expect, it } from "vitest";

import { VENDOR_COUNT_SPECS, requiresGst, vendorCountSplit } from "./vendorTypes";

/** What `get_counts` answers for the specs, given these Vendors (it counts with Frappe filters). */
const countsFor = (vendorTypes: (string | null)[]) =>
    Object.fromEntries(
        VENDOR_COUNT_SPECS.map((spec) => {
            const filters = (spec.filters ?? []) as [string, string, string][];
            const kept = vendorTypes.filter((type) => filters.every(([field, op, value]) => field === "vendor_type" && op === "=" && type === value));
            return [spec.key, kept.length];
        })
    );

describe("Total Vendors", () => {
    it("counts every Vendor and splits ordinary from Expense Vendors", () => {
        const counts = countsFor(["Material", "Service", "Material & Service", "Expense Vendor", "Expense Vendor", null]);

        expect(vendorCountSplit(counts)).toEqual({ total: 6, ordinary: 4, expense: 2 });
    });

    it("is unknown while the counts load", () => {
        expect(vendorCountSplit(undefined)).toBeUndefined();
    });
});

describe("requiresGst", () => {
    it("asks every type but Service for a GSTIN", () => {
        expect(["Material", "Service", "Material & Service", "Expense Vendor"].map(requiresGst))
            .toEqual([true, false, true, true]);
    });

    it("asks nothing of a Vendor with no type", () => {
        expect([undefined, null, ""].map(requiresGst)).toEqual([false, false, false]);
    });
});
