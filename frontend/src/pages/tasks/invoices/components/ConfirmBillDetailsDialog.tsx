/**
 * Confirm on All Invoices -> Details missing (#1816, spec #1812 stories 23-26): the bill's file beside its supplier
 * name, GSTIN, base, GST and total, prefilled (the bill's own, else what the reader read), for an Admin or
 * Accountant to check against the bill and confirm. The total, base and GST are required (GST may be 0), as on
 * Approve; the bill's approval stays as it is. It shows the Vendor the bill links, which Confirm sets from the GSTIN
 * given (#1820). Mount one per bill; it fetches that bill's view itself.
 */
import { zodResolver } from "@hookform/resolvers/zod";
import { ExternalLink } from "lucide-react";
import { useForm } from "react-hook-form";

import { Button } from "@/components/ui/button";
import {
    Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
} from "@/components/ui/dialog";
import { Form, FormControl, FormField, FormItem, FormLabel, FormMessage } from "@/components/ui/form";
import { Input } from "@/components/ui/input";
import SITEURL from "@/constants/siteURL";
import { getFrappeError } from "@/utils/frappeErrors";

import { type BillToConfirm, useConfirmBillDetails } from "../hooks/useConfirmBillDetails";
import { BILL_FIGURE_FIELDS, type BillFigures, billFiguresDefaults, billFiguresSchema } from "../utils/billFigures";

/** The file name of a stored bill: the storage URL's `file_name` param, else the path's last segment. */
const fileNameOf = (url: string) => {
    const [path, query = ""] = url.split("?");
    return new URLSearchParams(query).get("file_name") || path.split("/").pop() || "";
};

/** The bill shown inline: the image, or the PDF in a frame. */
const BillFile = ({ url, bill }: { url: string; bill: string }) => {
    const href = `${SITEURL}${url}`;
    return /\.pdf$/i.test(fileNameOf(url)) ? (
        <iframe src={href} title={`Bill of ${bill}`} className="h-[65vh] w-full rounded border" />
    ) : (
        <img src={href} alt={`Bill of ${bill}`} className="max-h-[65vh] w-full rounded border object-contain" />
    );
};

interface ConfirmFormProps {
    view: BillToConfirm;
    confirming: boolean;
    onSubmit: (values: BillFigures) => void;
    onClose: () => void;
}

/** The Vendor the bill links now (#1820): Confirm links the one holding the GSTIN given, or makes an Expense Vendor. */
const BillVendor = ({ view }: { view: BillToConfirm }) => (
    <div className="rounded border px-3 py-2 text-sm">
        <span className="text-muted-foreground">Vendor: </span>
        {view.vendor ? (
            <span className="font-medium">{view.vendor_name || view.vendor} ({view.vendor})</span>
        ) : (
            <span className="font-medium text-amber-700">
                {view.vendor_not_confirmed ? "Vendor not confirmed" : "None"}
            </span>
        )}
        {!view.vendor && (
            <p className="mt-1 text-xs text-muted-foreground">
                Confirm links the Vendor that holds the supplier GSTIN, or creates an Expense Vendor named with the
                supplier name.
            </p>
        )}
    </div>
);

const ConfirmForm = ({ view, confirming, onSubmit, onClose }: ConfirmFormProps) => {
    const form = useForm<BillFigures>({ resolver: zodResolver(billFiguresSchema), defaultValues: billFiguresDefaults(view) });

    return (
        <Form {...form}>
            <form noValidate onSubmit={form.handleSubmit(onSubmit)} className="flex flex-col gap-3">
                <BillVendor view={view} />
                {BILL_FIGURE_FIELDS.map(({ name, label, required, amount }) => (
                    <FormField
                        key={name}
                        control={form.control}
                        name={name}
                        render={({ field }) => (
                            <FormItem>
                                <FormLabel>{label}{required && <sup className="text-destructive"> *</sup>}</FormLabel>
                                <FormControl><Input {...field} inputMode={amount ? "decimal" : undefined} /></FormControl>
                                <FormMessage />
                            </FormItem>
                        )}
                    />
                ))}
                <p className="text-xs text-muted-foreground">
                    Check them against the bill. GST may be 0 on a bill with no GST. The bill stays approved as it is.
                </p>
                <DialogFooter>
                    <Button type="button" variant="ghost" onClick={onClose} disabled={confirming}>Cancel</Button>
                    <Button type="submit" disabled={confirming}>{confirming ? "Confirming..." : "Confirm"}</Button>
                </DialogFooter>
            </form>
        </Form>
    );
};

interface ConfirmBillDetailsDialogProps {
    bill: string;
    /** The expense the bill is on, for the title. */
    expense: string;
    onClose: () => void;
    /** After a Confirm lands: refresh the list and close. */
    onConfirmed: () => void;
}

export const ConfirmBillDetailsDialog = ({ bill, expense, onClose, onConfirmed }: ConfirmBillDetailsDialogProps) => {
    const { billToConfirm, error, isLoading, confirm, confirming } = useConfirmBillDetails(bill, onConfirmed);

    return (
        <Dialog open onOpenChange={(open) => { if (!open && !confirming) onClose(); }}>
            <DialogContent className="max-w-5xl">
                <DialogHeader>
                    <DialogTitle className="flex items-center gap-3">
                        Confirm bill details
                        {billToConfirm?.bill_file && (
                            <a
                                href={`${SITEURL}${billToConfirm.bill_file}`}
                                target="_blank"
                                rel="noreferrer"
                                className="inline-flex items-center gap-1 text-sm font-normal text-blue-600 hover:underline"
                            >
                                Open in new tab <ExternalLink className="h-3.5 w-3.5" />
                            </a>
                        )}
                    </DialogTitle>
                    <DialogDescription>{`${bill} on ${expense}: Details missing.`}</DialogDescription>
                </DialogHeader>
                {error ? (
                    <p className="text-sm text-destructive">{getFrappeError(error)}</p>
                ) : isLoading || !billToConfirm ? (
                    <p className="text-sm text-muted-foreground">Loading the bill...</p>
                ) : (
                    <div className="grid gap-4 md:grid-cols-[3fr_2fr]">
                        <BillFile url={billToConfirm.bill_file} bill={expense} />
                        <ConfirmForm view={billToConfirm} confirming={confirming} onSubmit={confirm} onClose={onClose} />
                    </div>
                )}
            </DialogContent>
        </Dialog>
    );
};
