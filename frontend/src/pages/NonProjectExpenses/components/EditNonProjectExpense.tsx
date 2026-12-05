// src/pages/non-project-expenses/components/EditNonProjectExpense.tsx

import React, { useCallback, useEffect, useState, useMemo } from "react";
import {
    useFrappeGetDocList,
    GetDocListArgs,
    FrappeDoc
} from "frappe-react-sdk";
import { TailSpin } from "react-loader-spinner";
import { formatDate as formatDateFns } from "date-fns";
import { Check, ChevronsUpDown, Download as DownloadIcon, X as XIcon, AlertTriangle } from "lucide-react";

// --- UI Components ---
import {
    AlertDialog, AlertDialogCancel, AlertDialogContent, AlertDialogDescription,
    AlertDialogHeader, AlertDialogTitle, AlertDialogFooter, AlertDialogAction
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { InvoiceFilesPicker } from "@/components/common/InvoiceFilesPicker";
import { useInvoiceFilesUpload } from "@/hooks/useInvoiceFilesUpload";
import { joinedInvoicePlan } from "@/utils/expenses/joinedInvoice";
import { Checkbox } from "@/components/ui/checkbox";
import { isPaidExpense } from "@/pages/ProjectPayments/config/queueRowActions";
import { useExpenseFieldAccess, useSaveExpenseEdit } from "@/hooks/useExpenseDecision";
import { mayEditExpenseField } from "@/utils/expenses/expenseDecision";
import { OFFICE_RENT_TDS, tdsTypeLock } from "@/utils/expenses/expenseTds";
import { useWithheldTds } from "@/hooks/useWithheldTds";
import { useToast } from "@/components/ui/use-toast";
import { getFrappeError } from "@/utils/frappeErrors";
import { Separator } from "@/components/ui/separator";
import {
    Popover, PopoverContent, PopoverTrigger,
} from "@/components/ui/popover";
import {
    Command, CommandEmpty, CommandGroup, CommandInput, CommandItem, CommandList,
} from "@/components/ui/command";
import { cn } from "@/lib/utils";
import SITEURL from "@/constants/siteURL";
import { hasMoveLine, isPorterExpense, projectField } from "@/utils/porterExpense";
import {
    PorterProjectLock,
    PorterSectionBlock,
    useCashbookMoveLine,
    usePorterExpense,
} from "@/components/common/PorterExpense";

// --- Types ---
import { NonProjectExpenses as NonProjectExpensesType } from "@/types/NirmaanStack/NonProjectExpenses";
import { ExpenseType } from "@/types/NirmaanStack/ExpenseType";

// --- Utils & State ---
import { parseNumber } from "@/utils/parseNumber";
import { useDialogStore } from "@/zustand/useDialogStore";
import { queryKeys, getNonProjectExpenseTypeListOptions } from "@/config/queryKeys";
import { ExpenseEditPayToSection, useExpenseEditPayTo } from "@/components/payees/ExpenseEditPayTo";
import { expenseAccountSaveError } from "@/components/payees/useChangeExpenseAccount";
import { reimbursementAccountLine } from "@/utils/payees/paidTo";

interface EditExpenseFormState {
    type: string;
    description: string;
    comment: string;
    amount: string;
    payment_date: string;
    payment_ref: string;
    invoice_date: string;
    invoice_ref: string;
}

type AttachmentUpdateAction = "keep" | "replace" | "remove";

interface EditNonProjectExpenseProps {
    expenseToEdit: NonProjectExpensesType;
    onSuccess?: () => void; // To refetch list and close dialog (handled by parent)
}

export const EditNonProjectExpense: React.FC<EditNonProjectExpenseProps> = ({ expenseToEdit, onSuccess }) => {
    const { editNonProjectExpenseDialog, setEditNonProjectExpenseDialog } = useDialogStore();
    const { toast } = useToast();

    const [formState, setFormState] = useState<EditExpenseFormState>({
        type: "", description: "", comment: "", amount: "", payment_date: "", payment_ref: "", invoice_date: "", invoice_ref: ""
    });
    const [formErrors, setFormErrors] = useState<Partial<Record<keyof EditExpenseFormState, string>>>({});

    // Which fields this caller may change is the server's answer (`get_expense_edit_access`, story
    // 50): on a Paid expense Admin and the Accountant Lead correct its details, and its amount and
    // payment stay read-only for everyone. A field the answer withholds is shown disabled and never sent.
    const isPaid = isPaidExpense(expenseToEdit?.status);
    const fieldAccess = useExpenseFieldAccess();
    // An Office Rent expense whose 10% TDS was withheld keeps its amount, for everyone (#1526): the
    // server refuses the change, so the field is locked here and says why, and is never sent (#1527).
    const withheldTds = useWithheldTds(
        expenseToEdit?.type === OFFICE_RENT_TDS.expenseType && expenseToEdit?.name ? [expenseToEdit.name] : [],
    )[expenseToEdit?.name ?? ""];
    const amountLocked = !!withheldTds;
    // Once approved, the type cannot change to or from Office Rent (spec #1522 review batch 2): the server
    // refuses it (`expense_tds.guard_tds_type_change`), so the select says why and does not offer it.
    const typeLock = tdsTypeLock(expenseToEdit?.status, expenseToEdit?.type);
    const mayEdit = useCallback(
        (field: string) =>
            !(field === "amount" && amountLocked) && mayEditExpenseField(fieldAccess, expenseToEdit?.status, field),
        [fieldAccess, expenseToEdit?.status, amountLocked],
    );
    // A reimbursement's expense (ADR-0040) has no Expense Type: its claim link says what it is, so the type is
    // neither shown as a picker nor required (owner, 2026-10-23).
    const reimbursement = expenseToEdit?.reimbursement || null;

    // A Porter Expense (#1450), a Cashbook expense (#1757) or a card spend (#1761): it shows a locked Project row -- moving it onto a
    // project is Move (Rectify) in Bulk Import, which keeps the import's record in step. A Porter Expense also shows
    // its Porter facts, read-only. Any other Non-Project expense shows neither, as before.
    const project = projectField(expenseToEdit, "Non Project Expenses");
    const isPorter = isPorterExpense(expenseToEdit);
    const porter = usePorterExpense("Non Project Expenses", expenseToEdit?.name, isPorter && editNonProjectExpenseDialog);
    const cashbookLine = useCashbookMoveLine(
        "Non Project Expenses",
        expenseToEdit?.name,
        hasMoveLine(expenseToEdit) && editNonProjectExpenseDialog,
    );

    // Section toggles. The payment section is Paid-only and cannot be switched off there: unticking
    // it used to clear the payment fields while the expense stayed Paid.
    const [recordPaymentDetails, setRecordPaymentDetails] = useState(false);
    const [recordInvoiceDetails, setRecordInvoiceDetails] = useState(false);

    // New files staged for upload
    // Up to 20 (`InvoiceFilesPicker`): one replaces the invoice as it is, two or more as one joined PDF.
    const [newInvoiceAttachmentFiles, setNewInvoiceAttachmentFiles] = useState<File[]>([]);

    // Existing attachment URLs from expenseToEdit
    const [existingInvoiceAttachmentUrl, setExistingInvoiceAttachmentUrl] = useState<string | undefined>(undefined);

    // Actions for attachments
    const [invoiceAttachmentAction, setInvoiceAttachmentAction] = useState<AttachmentUpdateAction>("keep");

    const [expenseTypePopoverOpen, setExpenseTypePopoverOpen] = useState(false);

    // A new invoice file becomes the Expense's Expense bill on the server (#1818).
    const { save: saveEdit, loading: updateLoading } = useSaveExpenseEdit("Non Project Expenses");
    const { uploadInvoiceFiles, uploading: uploadLoading } = useInvoiceFilesUpload();

    const expenseTypeFetchOptions = useMemo(() => getNonProjectExpenseTypeListOptions(), []);
    const expenseTypeQueryKey = queryKeys.expenseTypes.list(expenseTypeFetchOptions);
    const { data: expenseTypesData, isLoading: expenseTypesLoading } = useFrappeGetDocList<ExpenseType>(
        "Expense Type", expenseTypeFetchOptions as GetDocListArgs<FrappeDoc<ExpenseType>>, expenseTypeQueryKey
    );

    // Who gets paid (#1465): whoever the server lets change the account at this status sets it here,
    // saved with the edit.
    const selectedExpenseType = expenseTypesData?.find(et => et.name === formState.type);
    const payTo = useExpenseEditPayTo({
        doctype: "Non Project Expenses",
        name: expenseToEdit.name,
        status: expenseToEdit.status,
        rule: selectedExpenseType ? selectedExpenseType.payee_rule ?? null : undefined,
        vendorNamed: false,
    });
    const { reset: resetPayTo } = payTo;

    // Initialize form state when expenseToEdit or dialog visibility changes
    useEffect(() => {
        if (editNonProjectExpenseDialog && expenseToEdit) {
            setFormState({
                type: expenseToEdit.type || "",
                description: expenseToEdit.description || "",
                comment: expenseToEdit.comment || "",
                amount: expenseToEdit.amount?.toString() || "",
                // Prefill from the saved value, otherwise leave EMPTY (no auto-today).
                payment_date: expenseToEdit.payment_date ? formatDateFns(new Date(expenseToEdit.payment_date), "yyyy-MM-dd") : "",
                payment_ref: expenseToEdit.payment_ref || "",
                invoice_date: expenseToEdit.invoice_date ? formatDateFns(new Date(expenseToEdit.invoice_date), "yyyy-MM-dd") : "",
                invoice_ref: expenseToEdit.invoice_ref || "",
            });
            // Determine if sections should be initially open
            // Keyed on the STATUS: a Reconciliation Pending expense can already carry a payment ref
            // the bank import wrote, and that must neither open this section nor be cleared by it.
            const paid = isPaidExpense(expenseToEdit.status);
            const hasInvoice = !!(expenseToEdit.invoice_date || expenseToEdit.invoice_ref || expenseToEdit.invoice_attachment);
            setRecordPaymentDetails(paid);
            // A Paid expense also requires its invoice, so keep both open.
            setRecordInvoiceDetails(hasInvoice || paid);

            setExistingInvoiceAttachmentUrl(expenseToEdit.invoice_attachment);

            setInvoiceAttachmentAction(expenseToEdit.invoice_attachment ? "keep" : "remove");

            setNewInvoiceAttachmentFiles([]);
            setFormErrors({});
            setExpenseTypePopoverOpen(false);
        }
    }, [editNonProjectExpenseDialog, expenseToEdit]);


    const expenseTypeOptionsForCommand = useMemo<Array<{ value: string; label: string }>>(() =>
        expenseTypesData?.map(et => ({ value: et.name, label: et.expense_name })) || [],
        [expenseTypesData]
    );

    const handleInputChange = useCallback((e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => { /* Same as New... */
        const { name, value } = e.target;
        setFormState(prev => ({ ...prev, [name]: value }));
        if (formErrors[name as keyof EditExpenseFormState]) {
            setFormErrors(prev => ({ ...prev, [name]: undefined }));
        }
    }, [formErrors]);
    const handleExpenseTypeSelect = useCallback((currentValue: string) => { /* Same as New... */
        setFormState(prev => ({ ...prev, type: currentValue === formState.type ? "" : currentValue }));
        setExpenseTypePopoverOpen(false);
        if (formErrors.type && currentValue) {
            setFormErrors(prev => ({ ...prev, type: undefined }));
        }
    }, [formState.type, formErrors.type]);

    const validateForm = useCallback((): boolean => { /* Same as New... */
        const errors: Partial<Record<keyof EditExpenseFormState, string>> = {};
        if (!formState.type && !reimbursement) errors.type = "Expense Type is required.";
        if (!formState.description.trim()) errors.description = "Description is required.";
        if (!formState.amount || parseNumber(formState.amount) === 0) errors.amount = "Amount cannot be zero. Use negative for refunds.";
        // Marking Paid (Record Payment Details) makes BOTH dates mandatory.
        if ((recordPaymentDetails || recordInvoiceDetails) && !formState.invoice_date) errors.invoice_date = "Invoice date is required.";
        // An invoice attachment (kept existing or newly staged) requires an Invoice Ref.
        const hasInvoiceAttachment = newInvoiceAttachmentFiles.length > 0 || (invoiceAttachmentAction !== "remove" && !!existingInvoiceAttachmentUrl);
        if (recordInvoiceDetails && hasInvoiceAttachment && !formState.invoice_ref.trim()) errors.invoice_ref = "Invoice reference is required when an invoice is attached.";
        setFormErrors(errors);
        return Object.keys(errors).length === 0;
    }, [formState, recordPaymentDetails, recordInvoiceDetails, newInvoiceAttachmentFiles, invoiceAttachmentAction, existingInvoiceAttachmentUrl]);

    // Attachment Handlers (similar to UpdatePayment/InvoiceDetailsDialog)
    const handleNewInvoiceFilesSelected = (files: File[]) => {
        setNewInvoiceAttachmentFiles(files);
        setInvoiceAttachmentAction(files.length ? "replace" : (existingInvoiceAttachmentUrl ? "keep" : "remove"));
    };
    const handleRemoveExistingInvoiceAttachment = () => {
        setNewInvoiceAttachmentFiles([]);
        setInvoiceAttachmentAction("remove");
    };

    // THE close: Cancel, Escape and a save all come through here, so the next open starts clean (Who
    // gets paid included). A save closes it here too, not only through the parent's store write,
    // which bypasses `onOpenChange`.
    const closeDialog = useCallback(() => {
        setEditNonProjectExpenseDialog(false);
        setFormState({ type: "", description: "", comment: "", amount: "", payment_date: "", payment_ref: "", invoice_date: "", invoice_ref: "" });
        setFormErrors({});
        setRecordPaymentDetails(false);
        setRecordInvoiceDetails(false);
        setNewInvoiceAttachmentFiles([]);
        setExistingInvoiceAttachmentUrl(undefined);
        setInvoiceAttachmentAction("keep");
        setExpenseTypePopoverOpen(false);
        resetPayTo();
    }, [resetPayTo, setEditNonProjectExpenseDialog]);

    const handleSubmit = useCallback(async () => {
        if (!validateForm()) {
            toast({ title: "Validation Error", description: "Please correct the form errors.", variant: "destructive" });
            return;
        }
        const joinProblem = recordInvoiceDetails ? joinedInvoicePlan(newInvoiceAttachmentFiles.map((f) => f.name)).problem : null;
        if (joinProblem) {
            toast({ title: "Invoice files", description: joinProblem, variant: "destructive" });
            return;
        }

        // Who gets paid, resolved FIRST: a new payee is added now, and a duplicate stops the save
        // before anything is written. It is copied onto the expense after the update below.
        let payee: string | null | undefined;
        try {
            payee = await payTo.resolve();
        } catch (error: unknown) {
            toast({ title: "Could not update the expense", description: expenseAccountSaveError(error), variant: "destructive" });
            return;
        }

        const dataToUpdate: Partial<NonProjectExpensesType> = {
            // A reimbursement's expense keeps no type (it never had one to change).
            type: reimbursement ? expenseToEdit.type : formState.type,
            description: formState.description.trim(),
            comment: formState.comment.trim() || undefined, // Send null to clear if empty
            amount: parseNumber(formState.amount),
        };

        // The payment date, ref and proof are never written from here: Mark as Paid records them, and
        // once Paid the server locks them for everyone (`expense_decision.PAID_EDITABLE_FIELDS`).

        try {
            // Handle Invoice Details. The upload is inside the try: the server's refusal to join the picked files
            // (too large, unreadable, missing) is shown like any other, and nothing is saved.
            if (recordInvoiceDetails) {
                dataToUpdate.invoice_date = formState.invoice_date;
                dataToUpdate.invoice_ref = formState.invoice_ref.trim() || null;
                if (invoiceAttachmentAction === "replace" && newInvoiceAttachmentFiles.length > 0) {
                    dataToUpdate.invoice_attachment = await uploadInvoiceFiles(
                        newInvoiceAttachmentFiles,
                        { doctype: "Non Project Expenses", docname: expenseToEdit.name, fieldname: "invoice_attachment" },
                    );
                } else if (invoiceAttachmentAction === "remove") {
                    dataToUpdate.invoice_attachment = null;
                }
            } else { // If section is unchecked, clear related fields
                dataToUpdate.invoice_date = null;
                dataToUpdate.invoice_ref = null;
                dataToUpdate.invoice_attachment = null;
            }

            // Only what the server lets this caller change.
            const allowed = Object.fromEntries(Object.entries(dataToUpdate).filter(([field]) => mayEdit(field)));
            await saveEdit(expenseToEdit.name, allowed, newInvoiceAttachmentFiles.length);
            await payTo.apply(payee);
            toast({ title: "Success!", description: "Non-project expense updated successfully!", variant: "success" });
            closeDialog();
            onSuccess?.(); // The parent refetches.
        } catch (error: any) {
            console.error("Error updating non-project expense:", error);
            toast({ title: "Failed!", description: getFrappeError(error) || "Failed to update expense.", variant: "destructive" });
        }
    }, [
        saveEdit, expenseToEdit.name, formState, validateForm, toast, onSuccess, uploadInvoiceFiles, mayEdit, payTo, closeDialog,
        recordInvoiceDetails, invoiceAttachmentAction, newInvoiceAttachmentFiles
    ]);



    const isLoadingOverall = updateLoading || uploadLoading || expenseTypesLoading || payTo.busy;
    const editHasInvoiceAttachment = newInvoiceAttachmentFiles.length > 0 || (invoiceAttachmentAction !== "remove" && !!existingInvoiceAttachmentUrl);
    const isSubmitDisabled = isLoadingOverall || !!payTo.problem || (!formState.type && !reimbursement) || !formState.description.trim() || !formState.amount || (recordPaymentDetails && !formState.invoice_date) || (recordInvoiceDetails && !formState.invoice_date) || (recordInvoiceDetails && editHasInvoiceAttachment && !formState.invoice_ref.trim());
    const selectedExpenseTypeLabel = expenseTypeOptionsForCommand.find(option => option.value === formState.type)?.label || "Select Expense Type...";


    // --- Attachment Display Logic (similar to UpdatePaymentDetailsDialog) ---
    const renderAttachmentSection = (
        existingUrl: string | undefined,
        newFiles: File[],
        action: AttachmentUpdateAction,
        onNewFilesSelected: (files: File[]) => void,
        onRemoveExisting: () => void,
        labelPrefix: string,
    ) => {
        const effectiveExistingUrl = (action === "keep" || action === "replace") && existingUrl;

        return (
            <div className="grid grid-cols-4 items-start gap-3">
                <Label className="text-right col-span-1 pt-2">{labelPrefix} Attachment</Label>
                <div className="col-span-3 space-y-2">
                    {/* Existing saved file — hidden once a replacement is staged. */}
                    {effectiveExistingUrl && newFiles.length === 0 && (
                        <div className="flex items-center justify-between p-2 bg-muted/60 rounded-md text-sm">
                            <div className="flex items-center gap-2 min-w-0">
                                <DownloadIcon className="h-4 w-4 text-primary flex-shrink-0" />
                                <a href={SITEURL + effectiveExistingUrl} target="_blank" rel="noopener noreferrer" className="truncate hover:underline" title={`View ${effectiveExistingUrl.split('/').pop()}`}>{effectiveExistingUrl.split('/').pop()}</a>
                            </div>
                            <Button variant="ghost" size="icon" onClick={onRemoveExisting} className="h-7 w-7 text-destructive hover:bg-destructive/10" disabled={isLoadingOverall}><XIcon className="h-4 w-4" /><span className="sr-only">Remove existing</span></Button>
                        </div>
                    )}
                    {action === "remove" && existingUrl && newFiles.length === 0 && (
                        <div className="flex items-center gap-2 p-2 bg-amber-50 dark:bg-amber-900/30 rounded-md text-sm text-amber-700 dark:text-amber-400 border border-amber-200 dark:border-amber-700">
                            <AlertTriangle className="h-4 w-4 flex-shrink-0" /><span>Attachment will be removed.</span>
                        </div>
                    )}
                    <InvoiceFilesPicker
                        files={newFiles}
                        onFilesChange={onNewFilesSelected}
                        label={effectiveExistingUrl ? "Replace with New Files" : `Upload ${labelPrefix} Attachments`}
                        disabled={isLoadingOverall}
                    />
                </div>
            </div>
        );
    };


    return (
        <AlertDialog
            open={editNonProjectExpenseDialog}
            onOpenChange={(isOpen) => (isOpen ? setEditNonProjectExpenseDialog(true) : closeDialog())}
        >
            <AlertDialogContent className="max-w-lg">
                <AlertDialogHeader>
                    <AlertDialogTitle className="text-center text-xl">Edit Non-Project Expense</AlertDialogTitle>
                    <AlertDialogDescription className="text-center">ID: {expenseToEdit.name}</AlertDialogDescription>
                    <Separator className="my-3" />
                </AlertDialogHeader>
                <div className="space-y-3 py-1 max-h-[70vh] overflow-y-auto pr-2">
                    {project.locked && (
                        <PorterProjectLock
                            id="project_edit_npe"
                            value="Non-Project"
                            section={porter.section ?? cashbookLine}
                            hint={project.hint}
                            undoOnly={!isPorter}
                            onFollow={() => setEditNonProjectExpenseDialog(false)}
                        />
                    )}
                    {/* Core Details: Type, Description, Amount */}
                    <div className="grid grid-cols-4 items-center gap-3">
                        <Label htmlFor="type_edit_npe_trigger" className="text-right col-span-1">Type {!reimbursement && <sup className="text-destructive">*</sup>}</Label>
                        <div className="col-span-3">
                            {reimbursement ? (
                                <p id="type_edit_npe_trigger" className="rounded-md border bg-muted/40 px-3 py-2 text-sm">
                                    Reimbursement · <span className="font-mono">{reimbursement}</span>
                                </p>
                            ) : (
                            <Popover open={expenseTypePopoverOpen} onOpenChange={setExpenseTypePopoverOpen}>
                                <PopoverTrigger asChild>
                                    <Button id="type_edit_npe_trigger" variant="outline" role="combobox" aria-expanded={expenseTypePopoverOpen} className="w-full justify-between" disabled={expenseTypesLoading || isLoadingOverall || typeLock.selectLocked}>
                                        <span className="truncate">{selectedExpenseTypeLabel}</span><ChevronsUpDown className="ml-2 h-4 w-4 shrink-0 opacity-50" />
                                    </Button>
                                </PopoverTrigger>
                                <PopoverContent className="w-[--radix-popover-trigger-width] p-0" align="start">
                                    <Command>
                                        <CommandInput placeholder="Search expense type..." /><CommandList><CommandEmpty>No type found.</CommandEmpty><CommandGroup>
                                            {expenseTypeOptionsForCommand.map((option) => (
                                                <CommandItem key={option.value} value={option.value} onSelect={handleExpenseTypeSelect}
                                                    disabled={option.value === typeLock.blockedType}>
                                                    <Check className={cn("mr-2 h-4 w-4", formState.type === option.value ? "opacity-100" : "opacity-0")} />{option.label}
                                                    {option.value === typeLock.blockedType && (
                                                        <span className="ml-auto pl-2 text-xs text-muted-foreground">not after approval</span>
                                                    )}
                                                </CommandItem>
                                            ))}
                                        </CommandGroup></CommandList>
                                    </Command>
                                </PopoverContent>
                            </Popover>
                            )}
                            {formErrors.type && <p className="text-xs text-destructive mt-1">{formErrors.type}</p>}
                            {typeLock.selectLocked && <p className="text-xs text-muted-foreground mt-1">{typeLock.reason}</p>}
                        </div>
                    </div>
                    <div className="grid grid-cols-4 items-center gap-3">
                        <Label htmlFor="description_edit_npe" className="text-right col-span-1">Description <sup className="text-destructive">*</sup></Label>
                        <Textarea id="description_edit_npe" name="description" value={formState.description} onChange={handleInputChange} className="col-span-3 h-20" disabled={isLoadingOverall} />
                        {formErrors.description && <p className="col-span-3 col-start-2 text-xs text-destructive mt-1">{formErrors.description}</p>}
                    </div>
                    <div className="grid grid-cols-4 items-center gap-3">
                        <Label htmlFor="comment_edit_npe" className="text-right col-span-1">Comment</Label>
                        <Textarea id="comment_edit_npe" name="comment" value={formState.comment} onChange={handleInputChange} className="col-span-3 h-20" disabled={isLoadingOverall} />
                    </div>
                    <div className="grid grid-cols-4 items-center gap-3">
                        <Label htmlFor="amount_edit_npe" className="text-right col-span-1">Amount <sup className="text-destructive">*</sup></Label>
                        <Input id="amount_edit_npe" name="amount" type="number" value={formState.amount} onChange={handleInputChange} className="col-span-3" disabled={isLoadingOverall || !mayEdit("amount")} />
                        {amountLocked && <p className="col-span-3 col-start-2 text-xs text-muted-foreground mt-0.5">10% TDS has been withheld; the amount is locked.</p>}
                        {!amountLocked && isPaid && !mayEdit("amount") && <p className="col-span-3 col-start-2 text-xs text-muted-foreground mt-0.5">Paid — the amount can no longer be changed.</p>}
                        {formErrors.amount && <p className="col-span-3 col-start-2 text-xs text-destructive mt-1">{formErrors.amount}</p>}
                        <p className="col-span-3 col-start-2 text-xs text-muted-foreground mt-0.5">
                            Use negative amount for refunds.
                        </p>
                    </div>
                    <ExpenseEditPayToSection
                        payTo={payTo}
                        expenseType={selectedExpenseType?.expense_name || formState.type}
                        disabled={isLoadingOverall}
                        ruleLine={reimbursement ? reimbursementAccountLine(payTo.canRemove) : undefined}
                    />

                    {/* Payment Details are recorded via "Mark as Paid"; shown, read-only unless the
                        server allows otherwise, only on an already-Paid expense. */}
                    {expenseToEdit.status === "Paid" && (
                    <>
                    <Separator className="my-4" />
                    <div className="flex items-center space-x-2">
                        <Checkbox id="recordPaymentDetails_edit_npe" checked={recordPaymentDetails} disabled />
                        <Label htmlFor="recordPaymentDetails_edit_npe" className="font-medium">Payment Details (Paid)</Label>
                    </div>
                    {recordPaymentDetails && (
                        <div className="pl-6 space-y-3 border-l-2 ml-2 mt-2 border-dashed">
                            <div className="grid grid-cols-4 items-center gap-3"> {/* Date */}
                                <Label htmlFor="payment_date_edit_npe" className="text-right col-span-1">Payment Date</Label>
                                <Input id="payment_date_edit_npe" name="payment_date" type="date" value={formState.payment_date} className="col-span-3" disabled readOnly />
                            </div>
                            <div className="grid grid-cols-4 items-center gap-3"> {/* Ref */}
                                <Label htmlFor="payment_ref_edit_npe" className="text-right col-span-1">Payment Ref</Label>
                                <Input id="payment_ref_edit_npe" name="payment_ref" value={formState.payment_ref} className="col-span-3" disabled readOnly />
                            </div>
                            <div className="grid grid-cols-4 items-start gap-3"> {/* Proof, read-only */}
                                <Label className="text-right col-span-1 pt-2">Payment Attachment</Label>
                                <div className="col-span-3">
                                    {expenseToEdit.payment_attachment ? (
                                        <div className="flex items-center gap-2 min-w-0 p-2 bg-muted/60 rounded-md text-sm">
                                            <DownloadIcon className="h-4 w-4 text-primary flex-shrink-0" />
                                            <a href={SITEURL + expenseToEdit.payment_attachment} target="_blank" rel="noopener noreferrer" className="truncate hover:underline">{expenseToEdit.payment_attachment.split('/').pop()}</a>
                                        </div>
                                    ) : <p className="text-sm text-muted-foreground pt-2">--</p>}
                                </div>
                            </div>
                        </div>
                    )}
                    </>
                    )}

                    <Separator className="my-4" />
                    {/* Invoice Details Section */}
                    <div className="flex items-center space-x-2">
                        <Checkbox id="recordInvoiceDetails_edit_npe" checked={recordInvoiceDetails} onCheckedChange={(checked) => setRecordInvoiceDetails(Boolean(checked))} disabled={isLoadingOverall || recordPaymentDetails} />
                        <Label htmlFor="recordInvoiceDetails_edit_npe" className="font-medium">Invoice Details</Label>
                    </div>
                    {recordInvoiceDetails && (
                        <div className="pl-6 space-y-3 border-l-2 ml-2 mt-2 border-dashed">
                            <div className="grid grid-cols-4 items-center gap-3"> {/* Date */}
                                <Label htmlFor="invoice_date_edit_npe" className="text-right col-span-1">Invoice Date <sup className="text-destructive">*</sup></Label>
                                <Input id="invoice_date_edit_npe" name="invoice_date" type="date" value={formState.invoice_date} onChange={handleInputChange} max={formatDateFns(new Date(), "yyyy-MM-dd")} className="col-span-3" disabled={isLoadingOverall} />
                                {formErrors.invoice_date && <p className="col-span-3 col-start-2 text-xs text-destructive mt-1">{formErrors.invoice_date}</p>}
                            </div>
                            <div className="grid grid-cols-4 items-center gap-3"> {/* Ref */}
                                <Label htmlFor="invoice_ref_edit_npe" className="text-right col-span-1">Invoice Ref{editHasInvoiceAttachment && <sup className="text-destructive"> *</sup>}</Label>
                                <Input id="invoice_ref_edit_npe" name="invoice_ref" value={formState.invoice_ref} onChange={handleInputChange} className={cn("col-span-3", ((editHasInvoiceAttachment && !formState.invoice_ref.trim()) || formErrors.invoice_ref) && "border-destructive")} disabled={isLoadingOverall} />
                                {((editHasInvoiceAttachment && !formState.invoice_ref.trim()) || formErrors.invoice_ref) && <p className="col-span-3 col-start-2 text-xs text-destructive mt-1">{formErrors.invoice_ref || "Invoice Ref is required because an invoice is attached."}</p>}
                            </div>
                            {renderAttachmentSection(existingInvoiceAttachmentUrl, newInvoiceAttachmentFiles, invoiceAttachmentAction, handleNewInvoiceFilesSelected, handleRemoveExistingInvoiceAttachment, "Invoice")}
                        </div>
                    )}

                    {isPorter && (
                        <>
                            <Separator className="my-4" />
                            <PorterSectionBlock section={porter.section} isLoading={porter.isLoading} error={porter.error} />
                        </>
                    )}
                </div>
                <AlertDialogFooter className="pt-4">
                    {isLoadingOverall ? (
                        <div className="flex justify-center w-full"><TailSpin color="#4f46e5" height={28} width={28} /></div>
                    ) : (
                        <>
                            <AlertDialogCancel asChild><Button variant="outline">Cancel</Button></AlertDialogCancel>
                            <AlertDialogAction onClick={handleSubmit} disabled={isSubmitDisabled}>Save Changes</AlertDialogAction>
                        </>
                    )}
                </AlertDialogFooter>
            </AlertDialogContent>
        </AlertDialog>
    );
};