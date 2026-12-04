import type { CountSpec, CountsResult } from "@/hooks/useCounts";

/**
 * Every Vendor type (`Vendors.vendor_type`; the backend's `services/vendor_types.VENDOR_TYPES`). An
 * Expense Vendor (spec #1812) is one the app creates from a bill's supplier GSTIN: it is never offered
 * for an order (`orderVendorTypes.ts`), and name lookups of every Vendor read this list.
 */
export const EXPENSE_VENDOR = "Expense Vendor";
export const VENDOR_TYPES = ["Material", "Service", "Material & Service", EXPENSE_VENDOR] as const;
export type VendorType = (typeof VENDOR_TYPES)[number];

export const isExpenseVendor = (vendorType: string | null | undefined): boolean => vendorType === EXPENSE_VENDOR;

/** Must a Vendor of this type have a GSTIN? Every type but Service (an Expense Vendor is made from one). */
export const requiresGst = (vendorType: string | null | undefined): boolean =>
    VENDOR_TYPES.some((type) => type === vendorType && type !== "Service");

/** The `get_counts` specs behind the dashboards' Total Vendors card: every Vendor, and the Expense Vendors. */
export const VENDOR_COUNT_SPECS: CountSpec[] = [
    { key: "vendors", doctype: "Vendors" },
    { key: "expenseVendors", doctype: "Vendors", filters: [["vendor_type", "=", EXPENSE_VENDOR]] },
];

export interface VendorCountSplit {
    total: number;
    ordinary: number;
    expense: number;
}

/** Total Vendors counts every Vendor, and the card shows how many are ordinary and how many Expense Vendors. */
export const vendorCountSplit = (counts: CountsResult | undefined): VendorCountSplit | undefined => {
    const total = counts?.vendors;
    const expense = counts?.expenseVendors;
    if (typeof total !== "number" || typeof expense !== "number") return undefined;
    return { total, ordinary: total - expense, expense };
};

/** "1,204 ordinary · 18 Expense", the line under the Total Vendors count. */
export const vendorSplitLabel = (split: VendorCountSplit | undefined): string | undefined =>
    split && `${split.ordinary.toLocaleString("en-IN")} ordinary · ${split.expense.toLocaleString("en-IN")} Expense`;
