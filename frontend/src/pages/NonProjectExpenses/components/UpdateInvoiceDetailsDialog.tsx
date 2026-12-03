// src/pages/non-project-expenses/components/UpdateInvoiceDetailsDialog.tsx

import React, { useState, useEffect, useCallback, useMemo } from "react";
import { useFrappeUpdateDoc } from "frappe-react-sdk";
import { TailSpin } from "react-loader-spinner";
import { formatDate as formatDateFns } from "date-fns";
import { X, Download, AlertTriangle } from "lucide-react";

import {
    AlertDialog, AlertDialogCancel, AlertDialogContent, AlertDialogDescription,
    AlertDialogHeader, AlertDialogTitle, AlertDialogFooter, AlertDialogAction
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useToast } from "@/components/ui/use-toast";
import { Separator } from "@/components/ui/separator";
import { NonProjectExpenses } from "@/types/NirmaanStack/NonProjectExpenses";
import { ProjectExpenses } from "@/types/NirmaanStack/ProjectExpenses";
import SITEURL from "@/constants/siteURL";
import { cn } from "@/lib/utils";
import { InvoiceFilesPicker } from "@/components/common/InvoiceFilesPicker";
import { useInvoiceFilesUpload } from "@/hooks/useInvoiceFilesUpload";
import { joinedInvoicePlan } from "@/utils/expenses/joinedInvoice";
import { getFrappeError } from "@/utils/frappeErrors";
import { invoiceAttachmentUrl } from "@/utils/porterExpense";

/** The invoice form is the same on both expense ledgers — one dialog serves both. */
type ExpenseDoctype = "Project Expenses" | "Non Project Expenses";
type InvoiceFields = "name" | "invoice_date" | "invoice_ref" | "invoice_attachment" | "porter_order";

interface UpdateInvoiceDetailsDialogProps {
    isOpen: boolean;
    setIsOpen: (open: boolean) => void;
    expense: Pick<NonProjectExpenses, InvoiceFields> | Pick<ProjectExpenses, InvoiceFields>;
    /** Which ledger `expense` belongs to. Defaults to the Non Project Expenses page's own. */
    doctype?: ExpenseDoctype;
    /**
     * The invoice FILE (and so its ref) must be present to save. The Paid tab's Upload / Edit Inv sets
     * it; the Non Project Expenses page's "Record Invoice" does not, since a ref may be recorded there
     * before the file arrives.
     */
    requireAttachment?: boolean;
    /**
     * A card spend's invoice (Pending Invoices Upload -> Credit Card, #1570): the FILE is required, the ref and
     * date optional (a food receipt may carry neither), and the save goes through this callback (the card
     * endpoint) instead of a plain document update. Given only by that sub-tab.
     */
    cardSave?: (values: CardInvoiceValues) => Promise<void>;
    /**
     * The Payment Done tab's Upload / Edit Inv (owner, 2026-10-31): the save goes through this callback
     * (`api/expenses/paid_invoice`) instead of a plain document update, under the usual rules. The file is
     * uploaded unattached, since the viewer (HR) may not write the expense; the server files it under it.
     */
    save?: (values: CardInvoiceValues) => Promise<void>;
    /** After a save: the screen's refresh. When it returns a promise the dialog waits for it, spinner showing, and
     *  closes only after it (owner, 2026-12-03). */
    onSuccess?: () => void | Promise<unknown>;
}

/** What a card spend's invoice save sends (and the Payment Done tab's `save`). */
export interface CardInvoiceValues {
    invoice_attachment: string;
    invoice_ref: string | null;
    invoice_date: string | null;
}

interface InvoiceFormState {
    invoice_date: string;
    invoice_ref: string;
}
type InvoiceFormErrors = Partial<InvoiceFormState & { attachment: string }>;

/** What happens to the file already on the expense when no new file is picked. */
type ExistingFileAction = "keep" | "remove";


/**
 * Upload / Edit Invoice, shared by Pending Invoices Upload (Credit Card, Cashbook), the Non Project Expenses page and
 * Payments -> Payment Done. Up to 20 files are picked in `InvoiceFilesPicker` (owner, 2026-12-03): one is uploaded and
 * saved as it is, as before; two or more are joined by the server into one PDF (`useInvoiceFilesUpload`), which is
 * then saved exactly as one uploaded file would be. Each screen's own save and rules are unchanged.
 */
export const UpdateInvoiceDetailsDialog: React.FC<UpdateInvoiceDetailsDialogProps> = ({
    isOpen, setIsOpen, expense, doctype = "Non Project Expenses", requireAttachment = false, cardSave, save, onSuccess
}) => {
    const cardMode = !!cardSave;
    const fileRequired = requireAttachment || cardMode;
    const { toast } = useToast();
    const { updateDoc, loading: updateLoading } = useFrappeUpdateDoc();
    const { uploadInvoiceFiles, uploading: uploadLoading } = useInvoiceFilesUpload();

    const [formState, setFormState] = useState<InvoiceFormState>({ invoice_date: "", invoice_ref: "" });
    const [existingAttachmentUrl, setExistingAttachmentUrl] = useState<string | undefined>(undefined);
    const [existingAction, setExistingAction] = useState<ExistingFileAction>("keep");
    // The new files picked, in order. Any picked file replaces the one already on the expense.
    const [pickedFiles, setPickedFiles] = useState<File[]>([]);
    const joinPlan = useMemo(() => joinedInvoicePlan(pickedFiles.map((f) => f.name)), [pickedFiles]);
    const [formErrors, setFormErrors] = useState<InvoiceFormErrors>({});
    // The whole save, upload through callback: `upload`'s loading ends before a `save` / `cardSave` callback does.
    const [saving, setSaving] = useState(false);

    useEffect(() => {
        if (isOpen && expense) {
            setFormState({
                invoice_date: expense.invoice_date ? formatDateFns(new Date(expense.invoice_date), "yyyy-MM-dd") : cardMode ? "" : formatDateFns(new Date(), "yyyy-MM-dd"),
                invoice_ref: expense.invoice_ref || "",
            });
            setExistingAttachmentUrl(expense.invoice_attachment);
            setPickedFiles([]);
            setExistingAction("keep");
            setFormErrors({});
        }
    }, [isOpen, expense, cardMode]);

    const handleInputChange = useCallback((e: React.ChangeEvent<HTMLInputElement>) => {
        const { name, value } = e.target;
        setFormState(prev => ({ ...prev, [name]: value }));
        if (formErrors[name as keyof InvoiceFormState]) {
            setFormErrors(prev => ({ ...prev, [name]: undefined }));
        }
    }, [formErrors]);

    const handleFilesPicked = (next: File[]) => {
        setPickedFiles(next);
        setFormErrors(prev => ({ ...prev, attachment: undefined }));
    };

    // Edit when the expense already carries an invoice file, upload otherwise.
    const isEditMode = !!expense.invoice_attachment;
    const keepsExisting = !!existingAttachmentUrl && existingAction === "keep";
    // An invoice attachment (kept existing or newly picked) requires an Invoice Ref -- the same rule
    // every expense dialog applies.
    const hasAttachment = pickedFiles.length > 0 || keepsExisting;
    const refRequired = !cardMode && (requireAttachment || hasAttachment);
    // With `requireAttachment`, Save stays disabled until both the file and the ref are there -- an
    // invoice with neither is not an invoice. `validate` below repeats it as the backstop.
    const missingRequired = fileRequired && (!hasAttachment || (refRequired && !formState.invoice_ref.trim()));

    const validate = () => {
        const errors: InvoiceFormErrors = {};
        if (!formState.invoice_date) { if (!cardMode) errors.invoice_date = "Invoice date is required."; }
        // `max` only limits the picker -- a typed date can still land past today.
        else if (formState.invoice_date > formatDateFns(new Date(), "yyyy-MM-dd")) errors.invoice_date = "Invoice date cannot be in the future.";
        if (fileRequired && !hasAttachment) errors.attachment = "Invoice file is required.";
        else if (joinPlan.problem) errors.attachment = joinPlan.problem;
        if (refRequired && !formState.invoice_ref.trim()) errors.invoice_ref = "Invoice reference is required when an invoice is attached.";
        setFormErrors(errors);
        // The first problem, for the pop-up: its real reason, not a generic line (owner, 2026-12-03).
        return errors.attachment ?? errors.invoice_date ?? errors.invoice_ref ?? null;
    };

    // The picked files as ONE file URL: against the expense, or loose for `save` (Payment Done), whose server files it
    // under the expense. Loose, a joined PDF is still named after the expense (no write permission needed for that).
    const uploadPicked = () => save
        ? uploadInvoiceFiles(pickedFiles, undefined, expense.name)
        : uploadInvoiceFiles(pickedFiles, { doctype, docname: expense.name, fieldname: "invoice_attachment" });

    const handleSubmit = async () => {
        const problem = validate();
        if (problem) {
            toast({ title: "Can't save the invoice", description: problem, variant: "destructive" });
            return;
        }

        const dataToUpdate: { invoice_date: string; invoice_ref: string | null; invoice_attachment?: string | null } = {
            invoice_date: formState.invoice_date,
            invoice_ref: formState.invoice_ref.trim() || null,
        };

        setSaving(true);
        try {
            if (pickedFiles.length > 0) {
                dataToUpdate.invoice_attachment = await uploadPicked();
            } else if (existingAttachmentUrl && existingAction === "remove") {
                dataToUpdate.invoice_attachment = null;
            }
            // Nothing picked and the existing file kept: invoice_attachment is not added to dataToUpdate.

            const viaCallback = cardSave ?? save;
            if (viaCallback) {
                await viaCallback({
                    invoice_attachment: dataToUpdate.invoice_attachment ?? existingAttachmentUrl ?? "",
                    invoice_ref: dataToUpdate.invoice_ref,
                    invoice_date: dataToUpdate.invoice_date || null,
                });
            } else {
                await updateDoc(doctype, expense.name, dataToUpdate);
            }
            // The dialog stays open, spinner showing, until the screen has its fresh list (owner, 2026-12-03): it closes
            // only once everything is done, so the saved row is already gone from the list behind it. The save itself
            // has succeeded here, so a failed refresh is not reported as a failed save.
            try {
                await onSuccess?.();
            } catch (refreshError) {
                console.error("Invoice saved; refreshing the list failed:", refreshError);
            }
            toast({ title: "Success", description: "Invoice details updated.", variant: "success" });
            setIsOpen(false);
        } catch (error: any) {
            toast({ title: "Error", description: getFrappeError(error) || "Failed to update invoice details.", variant: "destructive" });
        } finally {
            setSaving(false);
        }
    };

    const isLoadingOverall = saving || updateLoading || uploadLoading;

    // The file already on the expense: kept (with a link and a remove button), replaced by what is picked, or removed.
    let existingDisplay: React.ReactNode = null;
    if (existingAttachmentUrl && pickedFiles.length > 0) {
        existingDisplay = (
            <div className="flex items-center gap-2 p-2 bg-amber-50 dark:bg-amber-900/30 rounded-md text-sm text-amber-700 dark:text-amber-400 border border-amber-200 dark:border-amber-700">
                <AlertTriangle className="h-4 w-4 flex-shrink-0" />
                <span>The current file will be replaced.</span>
            </div>
        );
    } else if (keepsExisting) {
        existingDisplay = (
            <div className="flex items-center justify-between p-2 bg-muted/60 rounded-md text-sm">
                <div className="flex items-center gap-2 min-w-0">
                    <Download className="h-4 w-4 text-primary flex-shrink-0" />
                    <a
                        href={
                            SITEURL +
                            (invoiceAttachmentUrl(doctype, { ...expense, invoice_attachment: existingAttachmentUrl }) ??
                                existingAttachmentUrl)
                        }
                        target="_blank"
                        rel="noopener noreferrer"
                        className="truncate hover:underline"
                        title={`View ${existingAttachmentUrl.split('/').pop()}`}
                    >
                        {existingAttachmentUrl.split('/').pop()}
                    </a>
                </div>
                <Button variant="ghost" size="icon" onClick={() => setExistingAction("remove")} className="h-7 w-7 text-destructive hover:bg-destructive/10">
                    <X className="h-4 w-4" />
                    <span className="sr-only">Remove existing attachment</span>
                </Button>
            </div>
        );
    } else if (existingAttachmentUrl) {
        existingDisplay = (
            <div className="flex items-center gap-2 p-2 bg-amber-50 dark:bg-amber-900/30 rounded-md text-sm text-amber-700 dark:text-amber-400 border border-amber-200 dark:border-amber-700">
                <AlertTriangle className="h-4 w-4 flex-shrink-0" />
                <span>Attachment will be removed.</span>
            </div>
        );
    }

    return (
        // No closing mid-save (Escape / outside click): a host that unmounts the dialog on close
        // would drop the upload half-way.
        <AlertDialog open={isOpen} onOpenChange={(open) => { if (!isLoadingOverall) setIsOpen(open); }}>
            {/* Capped at the screen and scrolled, as the Raise Reimbursement dialog is: up to 20 picked files would
                otherwise push Save Invoice off a phone screen with no way to scroll to it. */}
            <AlertDialogContent className="max-h-[92vh] overflow-y-auto">
                <AlertDialogHeader>
                    <AlertDialogTitle>{isEditMode ? "Edit Invoice" : "Upload Invoice"}</AlertDialogTitle>
                    <AlertDialogDescription>Expense ID: {expense.name}</AlertDialogDescription>
                    <Separator className="my-2" />
                </AlertDialogHeader>
                <div className="space-y-4 py-2">
                    <div className="grid grid-cols-4 items-center gap-4">
                        <Label htmlFor="invoice_date_update_id" className="text-right col-span-1">Invoice Date{!cardMode && <sup className="text-destructive"> *</sup>}</Label>
                        <Input id="invoice_date_update_id" name="invoice_date" type="date" value={formState.invoice_date} onChange={handleInputChange} max={formatDateFns(new Date(), "yyyy-MM-dd")} className="col-span-3" />
                        {formErrors.invoice_date && <p className="col-span-3 col-start-2 text-xs text-destructive mt-1">{formErrors.invoice_date}</p>}
                    </div>
                    <div className="grid grid-cols-4 items-center gap-4">
                        <Label htmlFor="invoice_ref_update_id" className="text-right col-span-1">Invoice Ref{refRequired && <sup className="text-destructive"> *</sup>}</Label>
                        <Input id="invoice_ref_update_id" name="invoice_ref" value={formState.invoice_ref} onChange={handleInputChange} className={cn("col-span-3", formErrors.invoice_ref && "border-destructive")} />
                        {formErrors.invoice_ref && <p className="col-span-3 col-start-2 text-xs text-destructive mt-1">{formErrors.invoice_ref}</p>}
                    </div>

                    <div className="grid grid-cols-4 items-start gap-3">
                        <Label className="text-right col-span-1 pt-2">Invoice Attachment{fileRequired && <sup className="text-destructive"> *</sup>}</Label>
                        <div className="col-span-3 space-y-2">
                            {existingDisplay}
                            <InvoiceFilesPicker
                                files={pickedFiles}
                                onFilesChange={handleFilesPicked}
                                label={keepsExisting ? "Replace with New Files" : "Upload Attachments"}
                                disabled={isLoadingOverall}
                                error={formErrors.attachment}
                            />
                        </div>
                    </div>
                </div>
                <AlertDialogFooter>
                    {isLoadingOverall ? <div className="flex justify-center w-full"><TailSpin color="#4f46e5" height={24} width={24} /></div> : (
                        <>
                            <AlertDialogCancel>Cancel</AlertDialogCancel>
                            {/* preventDefault: an AlertDialogAction closes the dialog on click, BEFORE the save
                                runs -- a validation error then vanished with the dialog and nothing saved.
                                handleSubmit closes it itself, on success only. */}
                            <AlertDialogAction
                                disabled={missingRequired}
                                title={missingRequired ? (cardMode ? "Attach the invoice file" : "Attach the invoice file and enter its ref") : undefined}
                                onClick={(e) => { e.preventDefault(); handleSubmit(); }}>
                                Save Invoice
                            </AlertDialogAction>
                        </>
                    )}
                </AlertDialogFooter>
            </AlertDialogContent>
        </AlertDialog>
    );
};
