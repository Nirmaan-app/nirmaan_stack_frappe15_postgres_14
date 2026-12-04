/**
 * Pending Approval -> Cashbook / Credit Card (#1644): the Approve and Reject forms of one waiting Expense bill.
 * Approve starts from the number, date, supplier, GSTIN, base, GST and total the row offers (the bill's own, else what
 * the reader read) for a person to correct, and needs the total, base and GST (spec #1812); Reject needs a reason.
 * Mount one keyed by the bill, so each opens with a fresh form.
 */
import { zodResolver } from "@hookform/resolvers/zod";
import { format } from "date-fns";
import { useMemo } from "react";
import { useForm } from "react-hook-form";

import { Button } from "@/components/ui/button";
import {
    Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
} from "@/components/ui/dialog";
import { Form, FormControl, FormField, FormItem, FormLabel, FormMessage } from "@/components/ui/form";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { formatDate } from "@/utils/FormatDate";

import { BILL_FIGURE_FIELDS } from "../utils/billFigures";
import {
    type ApproveBillValues, type PendingExpenseBillRow, type RejectBillValues,
    approveBillSchema, approveFormDefaults, billCheckText, rejectBillSchema,
} from "../utils/expenseBillApprovalView";

interface BillDecisionDialogProps<V> {
    row: PendingExpenseBillRow;
    submitting: boolean;
    onSubmit: (values: V) => void;
    onClose: () => void;
}

/** Approve `row`'s bill, with its invoice number and date a person may correct. */
export const ApproveBillDialog = ({ row, submitting, onSubmit, onClose }: BillDecisionDialogProps<ApproveBillValues>) => {
    const today = useMemo(() => format(new Date(), "yyyy-MM-dd"), []);
    const form = useForm<ApproveBillValues>({
        resolver: zodResolver(approveBillSchema(today)),
        defaultValues: approveFormDefaults(row),
    });

    return (
        <Dialog open onOpenChange={(open) => { if (!open && !submitting) onClose(); }}>
            <DialogContent>
                <DialogHeader>
                    <DialogTitle>Approve bill</DialogTitle>
                    <DialogDescription>
                        {`${row.expense}, ${row.payment_date ? `spent ${formatDate(row.payment_date)}` : "not paid yet"}. ${billCheckText(row)}`}
                    </DialogDescription>
                </DialogHeader>
                <Form {...form}>
                    <form noValidate onSubmit={form.handleSubmit(onSubmit)} className="flex flex-col gap-3">
                        <FormField
                            control={form.control}
                            name="invoice_no"
                            render={({ field }) => (
                                <FormItem>
                                    <FormLabel>Invoice number</FormLabel>
                                    <FormControl><Input {...field} /></FormControl>
                                    <FormMessage />
                                </FormItem>
                            )}
                        />
                        <FormField
                            control={form.control}
                            name="invoice_date"
                            render={({ field }) => (
                                <FormItem>
                                    <FormLabel>Invoice date</FormLabel>
                                    <FormControl><Input type="date" max={today} {...field} /></FormControl>
                                    <FormMessage />
                                </FormItem>
                            )}
                        />
                        <div className="grid grid-cols-2 gap-3">
                            {BILL_FIGURE_FIELDS.map(({ name, label, required, amount }) => (
                                <FormField
                                    key={name}
                                    control={form.control}
                                    name={name}
                                    render={({ field }) => (
                                        <FormItem className={amount ? undefined : "col-span-2 sm:col-span-1"}>
                                            <FormLabel>{label}{required && <sup className="text-destructive"> *</sup>}</FormLabel>
                                            <FormControl>
                                                <Input {...field} inputMode={amount ? "decimal" : undefined} />
                                            </FormControl>
                                            <FormMessage />
                                        </FormItem>
                                    )}
                                />
                            ))}
                        </div>
                        <p className="text-xs text-muted-foreground">
                            Correct them if the bill says otherwise. GST may be 0 on a bill with no GST. The number and date
                            are copied onto the expense.
                        </p>
                        <DialogFooter>
                            <Button type="button" variant="ghost" onClick={onClose} disabled={submitting}>Cancel</Button>
                            <Button type="submit" disabled={submitting}>{submitting ? "Approving..." : "Approve"}</Button>
                        </DialogFooter>
                    </form>
                </Form>
            </DialogContent>
        </Dialog>
    );
};

/** Reject `row`'s bill for a typed reason. */
export const RejectBillDialog = ({ row, submitting, onSubmit, onClose }: BillDecisionDialogProps<RejectBillValues>) => {
    const form = useForm<RejectBillValues>({ resolver: zodResolver(rejectBillSchema), defaultValues: { reason: "" } });

    return (
        <Dialog open onOpenChange={(open) => { if (!open && !submitting) onClose(); }}>
            <DialogContent>
                <DialogHeader>
                    <DialogTitle>Reject bill</DialogTitle>
                    <DialogDescription>
                        {row.expense}: the bill comes off the expense, which waits in Pending Invoices Upload for a new
                        one, showing your reason.
                    </DialogDescription>
                </DialogHeader>
                <Form {...form}>
                    <form noValidate onSubmit={form.handleSubmit(onSubmit)} className="flex flex-col gap-3">
                        <FormField
                            control={form.control}
                            name="reason"
                            render={({ field }) => (
                                <FormItem>
                                    <FormLabel>Reason <sup className="text-destructive">*</sup></FormLabel>
                                    <FormControl><Textarea {...field} /></FormControl>
                                    <FormMessage />
                                </FormItem>
                            )}
                        />
                        <DialogFooter>
                            <Button type="button" variant="ghost" onClick={onClose} disabled={submitting}>Cancel</Button>
                            <Button type="submit" variant="destructive" disabled={submitting}>
                                {submitting ? "Rejecting..." : "Reject"}
                            </Button>
                        </DialogFooter>
                    </form>
                </Form>
            </DialogContent>
        </Dialog>
    );
};
