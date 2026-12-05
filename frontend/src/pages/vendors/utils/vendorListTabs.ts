import { EXPENSE_VENDOR, VENDOR_TYPES } from "@/utils/vendorTypes";

/**
 * The Vendors page's tabs (owner, 2026-12-05): "PO/WO Vendors" (every type a PO / WO is raised on) and "Expense
 * Vendors" (made from a bill's GSTIN, spec #1812), for everyone who opens the page, and "Expense Vendors to clean up"
 * for whoever may list Expense bills (#1824). Each list tab sends its own Type filter, so its search, facets, total
 * and Export see only its vendors, and keeps its own table state in the URL. Pure: no React.
 */
export type VendorListTab = "po_wo" | "expense";
export type VendorsView = VendorListTab | "cleanup";

export const VENDOR_LIST_TABS: Record<VendorListTab, {
  label: string;
  filters: [string, string, string][];
  urlSyncKey: string;
  exportFileName: string;
}> = {
  po_wo: {
    label: "PO/WO Vendors",
    filters: [["vendor_type", "!=", EXPENSE_VENDOR]],
    urlSyncKey: "vendors_po_wo",
    exportFileName: "po_wo_vendors",
  },
  expense: {
    label: "Expense Vendors",
    filters: [["vendor_type", "=", EXPENSE_VENDOR]],
    urlSyncKey: "vendors_expense",
    exportFileName: "expense_vendors",
  },
};

/**
 * The PO/WO tab's Type filter: a fixed list of the order vendor types, never Expense Vendor. Fixed, not the
 * self-fetching facet: that query drops every filter on the field it counts, the tab's own scope among them, so it
 * would offer Expense Vendor (owner chose a fixed list, no counts, over changing the shared data table).
 */
export const PO_WO_TYPE_OPTIONS: { label: string; value: string }[] = VENDOR_TYPES
  .filter((type) => type !== EXPENSE_VENDOR)
  .map((type) => ({ label: type, value: type }));

/** The `?tab=` value of each view; the first tab, PO/WO Vendors, has none. */
export const VIEW_PARAM: Record<Exclude<VendorsView, "po_wo">, string> = { expense: "expense", cleanup: "cleanup" };

/**
 * The view to show for a `?tab=` value. Anything unknown or missing is PO/WO Vendors, and so is `cleanup` for a
 * user who may not see that tab (a typed or shared link).
 */
export const vendorsViewFromParam = (param: string | null | undefined, canSeeCleanup: boolean): VendorsView => {
  if (param === VIEW_PARAM.expense) return "expense";
  if (param === VIEW_PARAM.cleanup && canSeeCleanup) return "cleanup";
  return "po_wo";
};
