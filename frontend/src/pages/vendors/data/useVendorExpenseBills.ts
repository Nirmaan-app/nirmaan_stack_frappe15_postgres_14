/**
 * Vendor reads for Expense bills (#1824, spec #1812 stories 39 and 45): the endpoints of
 * `api/expenses/vendor_expense_bills.py`, both in the data-table contract.
 */
import { useFrappeGetCall } from "@/lib/frappe";
import { useApiErrorLogger } from "@/utils/sentry/useApiErrorLogger";

/** The Vendor page's Expense Bills tab: a Vendor's Expense bills (filter `["vendor", "=", <Vendor>]`). */
export const VENDOR_EXPENSE_BILLS_API = "nirmaan_stack.api.expenses.vendor_expense_bills.get_vendor_expense_bills";
/** Vendors -> Expense Vendors to clean up: Expense Vendors no Expense bill or Porter Invoice links. */
export const UNLINKED_EXPENSE_VENDORS_API =
    "nirmaan_stack.api.expenses.vendor_expense_bills.get_unlinked_expense_vendors";

interface ListPage {
    total_count: number;
}

/** How many Expense bills link `vendorId`; undefined while loading, and never asked when `enabled` is false (the
 *  viewer may not list Expense bills, so the server would refuse). */
export const useVendorExpenseBillCount = (vendorId: string, enabled: boolean): number | undefined => {
    const response = useFrappeGetCall<{ message: ListPage }>(
        VENDOR_EXPENSE_BILLS_API,
        { filters: JSON.stringify([["vendor", "=", vendorId]]), limit_start: 0, limit_page_length: 1 },
        enabled ? ["vendor", "expenseBillCount", vendorId] : null,
    );
    useApiErrorLogger(response.error, {
        hook: "useVendorExpenseBillCount",
        api: "get_vendor_expense_bills",
        feature: "vendor",
        entity_id: vendorId,
    });
    return response.data?.message.total_count;
};
