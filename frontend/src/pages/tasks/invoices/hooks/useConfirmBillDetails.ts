/**
 * Confirm on All Invoices -> Details missing (#1816, GLOSSARY *Details missing*): the bill's file and the figures
 * the Confirm view starts from (the bill's own, else what the reader read), and the Confirm call. The caller passes
 * the refresh of its own list; the confirmed bill leaves it.
 */
import { useCallback } from "react";

import { useFrappeGetCall, useFrappePostCall } from "@/lib/frappe";
import { useToast } from "@/components/ui/use-toast";
import { getFrappeError } from "@/utils/frappeErrors";

import { type BillFigureField, type BillFigures, billFiguresPayload } from "../utils/billFigures";

const API = "nirmaan_stack.api.expenses.expense_bill_approval";

/** A bill as the Confirm view shows it (`get_expense_bill_to_confirm`); a figure is null where none is known. It
 *  names the Vendor the bill links (null when none), and whether it is listed because that Vendor is not confirmed
 *  (#1820). */
export type BillToConfirm = {
    name: string;
    bill_file: string;
    vendor: string | null;
    vendor_name: string | null;
    vendor_not_confirmed: 0 | 1;
} & Record<BillFigureField, string | number | null>;

export const useConfirmBillDetails = (bill: string, onConfirmed: () => void) => {
    const { toast } = useToast();
    const { data, error, isLoading } = useFrappeGetCall<{ message: BillToConfirm }>(
        `${API}.get_expense_bill_to_confirm`, { bill }, `expense-bill-to-confirm-${bill}`,
        { revalidateOnFocus: false },
    );
    const { call, loading: confirming } = useFrappePostCall(`${API}.confirm_expense_bill`);

    const confirm = useCallback(async (figures: BillFigures) => {
        try {
            await call({ bill, ...billFiguresPayload(figures) });
            toast({ title: "Bill confirmed", description: `${bill} has its details now.`, variant: "success" });
            onConfirmed();
        } catch (e) {
            toast({ title: "Could not confirm the bill", description: getFrappeError(e), variant: "destructive" });
        }
    }, [bill, call, onConfirmed, toast]);

    return { billToConfirm: data?.message ?? null, error, isLoading, confirm, confirming };
};
