/**
 * Add Invoice Dialog
 *
 * Enterprise-styled dialog for adding vendor invoices with duplicate validation.
 *
 * Validation Flow:
 * 1. On invoice_no input (debounced): Check for duplicates via API
 * 2. If duplicate in SAME PO/SR: Block submission with error
 * 3. If duplicate in OTHER PO/SR (same vendor): Show warning, allow override
 */

import { CustomAttachment } from "@/components/helpers/CustomAttachment";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Checkbox } from "@/components/ui/checkbox";
import { RadioGroup, RadioGroupItem } from "@/components/ui/radiogroup";
import { toast } from "@/components/ui/use-toast";
import { useUserData } from "@/hooks/useUserData";
import { ProcurementOrder } from "@/types/NirmaanStack/ProcurementOrders";
import { ServiceRequests } from "@/types/NirmaanStack/ServiceRequests";
import { parseNumber } from "@/utils/parseNumber";
import {
  FUTURE_INVOICE_DATE_MESSAGE,
  isFutureInvoiceDate,
  toLocalDateString,
} from "@/utils/invoiceDate";
import {
  gstOnGstOffWorkOrder,
  missingSplitLabels,
  signedFigure,
  splitForEditForm,
  splitMismatch,
} from "@/utils/invoiceAmounts";
import {
  creditNoteSave,
  kindChoiceNote,
  offersGoodsReturned,
  pickCreditReason,
  settleCreditReason,
  showsKindChoice,
  signFigureText,
  type CreditReason,
  type CreditReasonPick,
  type InvoiceKind,
} from "@/utils/invoiceCreditNote";
import { formatToIndianRupeeOrZero } from "@/utils/FormatPrice";
import { isGstExplicitlyOff, isGstOn } from "@/utils/workOrderGst";
import { unsignedGeneratedCopy } from "@/utils/generatedInvoices";
import { useGeneratedInvoices } from "@/pages/ServiceRequests/hooks/useGeneratedInvoices";
import { useDialogStore } from "@/zustand/useDialogStore";
import {
  useFrappeFileUpload,
  useFrappeGetDoc,
  useFrappePostCall,
  useSWRConfig,
} from "frappe-react-sdk";
import SITEURL from "@/constants/siteURL";
import { useCallback, useState, useEffect, useRef, useMemo } from "react";
import { TailSpin } from "react-loader-spinner";
import { KeyedMutator } from "swr";
import {
  FileText,
  Calendar,
  IndianRupee,
  AlertTriangle,
  CheckCircle2,
  XCircle,
  Loader2,
  Eye,
  Sparkles,
} from "lucide-react";
import { cn } from "@/lib/utils";
import { LineItemMappingReview, LineMatch } from "./LineItemMappingReview";
import { isAdminProfile, isDeveloperProfile } from "@/constants/roles";

type DocumentType = ProcurementOrder | ServiceRequests;

interface InvoiceDialogProps<T extends DocumentType> {
  docType: "Procurement Orders" | "Service Requests";
  docName: string | undefined;
  docMutate: KeyedMutator<T[]>;
  vendor?: string;
}

interface DuplicateCheckResult {
  exists_in_current_doc: boolean;
  exists_in_other_doc: boolean;
  other_doc_name: string | null;
  other_doc_type: string | null;
}

const initialInvoiceState = {
  invoice_no: "",
  amount: "",
  // Invoice Base Amount / Invoice GST Amount (ADR-0030) -- required on create.
  base_amount: "",
  gst_amount: "",
  date: "",
  is_credit_note: false,
};

/** Form fields the AI can pre-fill (each highlighted amber until the user edits it). */
type AutofillField = "invoice_no" | "date" | "amount" | "base_amount" | "gst_amount";

/** Base + GST are required on a new invoice (the server refuses without them too). */
const refuseMissingSplit = (missing: string[]): boolean => {
  if (missing.length === 0) return false;
  toast({
    title: "Validation Error",
    description: `Please enter the ${missing.join(" and the ")}.`,
    variant: "destructive",
  });
  return true;
};

// --- Credit / return note sign helpers ---
// Force an amount string negative (credit / return note). "" / non-numeric → unchanged.
const forceNegativeAmount = (amt: string): string => {
  const n = Number(String(amt).replace(/,/g, ""));
  if (!amt || !isFinite(n) || n === 0) return amt;
  return String(-Math.abs(n));
};

// Apply a sign to every row's quantity — negative for a return note, positive otherwise.
const applyQtySign = <T extends { quantity?: any }>(
  rows: T[] | null,
  negative: boolean
): T[] | null => {
  if (!Array.isArray(rows)) return rows;
  return rows.map((r) => {
    const q = Number(r?.quantity);
    if (!isFinite(q) || q === 0) return r;
    return { ...r, quantity: negative ? -Math.abs(q) : Math.abs(q) };
  });
};

// Apply the sign to a lineMatch object's mappings[].quantity.
const applyMatchQtySign = (lm: any, negative: boolean): any => {
  if (!lm || !Array.isArray(lm.mappings)) return lm;
  return { ...lm, mappings: applyQtySign(lm.mappings, negative) };
};

export function InvoiceDialog<T extends DocumentType>({
  docType,
  docName,
  docMutate,
  vendor,
}: InvoiceDialogProps<T>) {
  const {
    toggleNewInvoiceDialog, newInvoiceDialog,
    toggleEditInvoiceDialog, editInvoiceDialog,
    selectedInvoice, setSelectedInvoice,
  } = useDialogStore();
  const { mutate: globalMutate } = useSWRConfig();
  const userData = useUserData();
  // Nirmaan Admins may edit the AI line-item mapping even after an invoice is Approved
  // (backend update_invoice_data mirrors this: admin can rebuild a locked mapping).
  const isAdminOrDeveloper = userData?.user_id === "Administrator" || isAdminProfile(userData?.role) || isDeveloperProfile(userData?.role);

  const isEditMode = !!selectedInvoice;
  const isOpen = newInvoiceDialog || editInvoiceDialog;
  const toggleDialog = isEditMode ? toggleEditInvoiceDialog : toggleNewInvoiceDialog;

  // A new PO invoice decides Invoice or Credit Note in the form (utils/invoiceCreditNote).
  // Work Orders and Edit keep the saved / plain behaviour.
  const offersCreditNote = docType === "Procurement Orders" && !isEditMode;
  const [invoiceKind, setInvoiceKind] = useState<InvoiceKind>("invoice");
  const [creditReason, setCreditReason] = useState<CreditReason | null>(null);
  // The AI read a credit note: the form is a Credit Note and the Invoice / Credit Note choice is hidden.
  const [aiReadCredit, setAiReadCredit] = useState(false);
  // "Goods returned?" answered from the PDF's lines (null = the lines don't say; the form asks).
  const [creditPick, setCreditPick] = useState<CreditReasonPick | null>(null);
  // The AI read failed (Auto-fill Failed or nothing returned): the kind choice says so.
  const [aiReadFailed, setAiReadFailed] = useState(false);

  // Form state
  const [selectedAttachment, setSelectedAttachment] = useState<File | null>(
    null
  );
  const [invoiceData, setInvoiceData] = useState(initialInvoiceState);
  // A credit entry: the form's Credit Note choice on a new PO invoice, the saved flag otherwise.
  // Drives the title and the button text.
  const isCreditEntry = offersCreditNote ? invoiceKind === "credit" : invoiceData.is_credit_note;
  // Amount, base and GST are stored minus on a credit entry (both "Goods returned?" answers).
  const negativeAmounts = isCreditEntry;

  // Duplicate validation state
  const [duplicateCheckResult, setDuplicateCheckResult] =
    useState<DuplicateCheckResult | null>(null);
  const [isCheckingDuplicate, setIsCheckingDuplicate] = useState(false);
  const [showDuplicateConfirmDialog, setShowDuplicateConfirmDialog] =
    useState(false);
  const debounceTimerRef = useRef<NodeJS.Timeout | null>(null);

  // Autofill state
  const [stage, setStage] = useState<"upload" | "review" | "form">("upload");
  const [isAutofilling, setIsAutofilling] = useState(false);
  const [autofilledFields, setAutofilledFields] = useState<Set<AutofillField>>(new Set());
  const [uploadedFileUrl, setUploadedFileUrl] = useState<string | null>(null);
  const [autofillConfidence, setAutofillConfidence] = useState<Record<string, number> | null>(null);
  // Why the AI left GST blank (e.g. "Only CGST found — enter the total GST"), #1336.
  const [gstNote, setGstNote] = useState("");
  const [autofillExtractedValues, setAutofillExtractedValues] = useState<{
    invoice_no?: string;
    invoice_date?: string;
    amount?: string;
    base_amount?: string;
    gst_amount?: string;
    supplier_gstin?: string;
    receiver_gstin?: string;
  } | null>(null);
  const [autofillAllEntities, setAutofillAllEntities] = useState<
    Array<{ type: string; value: string; confidence: number }> | null
  >(null);
  const [autofillValidation, setAutofillValidation] = useState<{
    applicable: boolean;
    amount?: {
      order_total: number;
      existing_invoiced_sum: number;
      new_amount: number;
      would_be_total: number;
      would_exceed: boolean;
      message: string | null;
    } | null;
    supplier_gstin?: { extracted: string; expected: string; match: boolean | null; message: string | null } | null;
    receiver_gstin?: { extracted: string; expected: string; match: boolean | null; message: string | null } | null;
  } | null>(null);
  // Line-item extraction + PO mapping (PO invoices with a line-item table only).
  const [lineItems, setLineItems] = useState<any[] | null>(null);
  const [poItemsForMatch, setPoItemsForMatch] = useState<any[] | null>(null);
  const [lineMatch, setLineMatch] = useState<LineMatch | null>(null);
  const [rawExtraction, setRawExtraction] = useState<any | null>(null);

  // "Goods returned? Yes" is offered only with lines matched to PO items; without them the answer
  // is price / discount (utils/invoiceCreditNote.settleCreditReason).
  const goodsReturnedOffered = offersGoodsReturned(lineMatch?.mappings);
  const effectiveCreditReason =
    invoiceKind === "credit" ? settleCreditReason(creditReason, lineMatch?.mappings) : creditReason;
  const creditSave = offersCreditNote ? creditNoteSave(invoiceKind, effectiveCreditReason) : null;
  // A Credit Note still waiting for its "Goods returned?" answer.
  const creditReasonMissing = offersCreditNote && invoiceKind === "credit" && !effectiveCreditReason;

  // API hooks
  const { call: updateInvoiceApiCall, loading: updateInvoiceApiCallLoading } =
    useFrappePostCall(
      "nirmaan_stack.api.delivery_notes.update_invoice_data.update_invoice_data"
    );
  const { call: checkDuplicateApi } = useFrappePostCall(
    "nirmaan_stack.api.invoices.check_duplicate_invoice.check_duplicate_invoice"
  );
  const { call: extractInvoiceFieldsApi } = useFrappePostCall(
    "nirmaan_stack.api.invoice_autofill.extract_invoice_fields"
  );
  const { upload, loading: uploadLoading } = useFrappeFileUpload();

  // Fetch attachment details if in edit mode
  const { data: attachmentDoc } = useFrappeGetDoc(
    "Nirmaan Attachments",
    selectedInvoice?.invoice_attachment,
    isEditMode && selectedInvoice?.invoice_attachment ? `Nirmaan-Attachment-${selectedInvoice.invoice_attachment}` : null
  );

  // Editing a Pending invoice, you can REPLACE the file to re-run autofill and
  // pull the exact values again (fields + line-item mapping) — all in this one
  // dialog, no separate review step. A Pending PO invoice additionally gets its
  // line → PO-item mapping rebuilt from the fresh extraction on save.
  const canReExtract = isEditMode && (
    selectedInvoice?.status === "Pending" ||
    (isAdminOrDeveloper && selectedInvoice?.status === "Approved")   // admins can also fix approved invoices
  );
  const canEditMapping = canReExtract && docType === "Procurement Orders";
  // True once a replaced file has actually been re-extracted (drives rebuild).
  const [reExtracted, setReExtracted] = useState(false);

  // Load the invoice's existing auto-fill snapshot (line mapping + extracted
  // entities) + PO items, so a Pending PO invoice's prior extraction is shown
  // inline and editable. The fresh re-extraction (file replace) takes over.
  const { data: savedInvoiceDoc } = useFrappeGetDoc<{
    autofill_line_match_json?: string;
    autofill_all_entities_json?: string;
  }>(
    "Vendor Invoices",
    selectedInvoice?.name,
    canEditMapping && selectedInvoice?.name ? `Invoice-Edit-Snapshot-${selectedInvoice.name}` : null
  );

  const { data: poDocForEdit } = useFrappeGetDoc<{ items?: any[] }>(
    "Procurement Orders",
    docName,
    canEditMapping ? `Invoice-Edit-PO-${docName}` : null
  );

  // A Work Order's GST flag, for the "bill shows GST on a GST-off Work Order" warning.
  const isWorkOrder = docType === "Service Requests";
  const { data: workOrderForGst } = useFrappeGetDoc<{ gst?: string }>(
    "Service Requests",
    docName,
    isOpen && isWorkOrder && docName ? `Invoice-WO-GST-${docName}` : null
  );
  // Read as the server reads it (`work_order_gst.gst_is_on`); nothing is said until it has loaded.
  const workOrderGstOff = isWorkOrder && !!workOrderForGst && !isGstOn(workOrderForGst);
  // This Work Order's generated invoices, for the "generated invoice not signed" warning (same cache as the page).
  const { state: generatedState } = useGeneratedInvoices(
    isOpen && isWorkOrder && !isEditMode && docName ? docName : null
  );
  // What the over-total banner calls the order (matches the server's refusal).
  const orderLabel = isWorkOrder ? "Work Order" : "PO";

  // Base + GST are required on a NEW invoice only: an older invoice saved before the split
  // existed stays editable without it (the server applies the same rule).
  const missingSplit = useMemo(
    () => (isEditMode ? [] : missingSplitLabels(invoiceData.base_amount, invoiceData.gst_amount)),
    [isEditMode, invoiceData.base_amount, invoiceData.gst_amount]
  );

  // Reset form when dialog closes or Populate when editing
  useEffect(() => {
    if (isOpen) {
      if (selectedInvoice) {
        const split = splitForEditForm(
          selectedInvoice.invoice_base_amount,
          selectedInvoice.invoice_gst_amount
        );
        setInvoiceData({
          invoice_no: selectedInvoice.invoice_no || "",
          amount: String(selectedInvoice.invoice_amount || ""),
          base_amount: split.base,
          gst_amount: split.gst,
          date: selectedInvoice.invoice_date || "",
          is_credit_note: !!selectedInvoice.is_credit_note,
        });
        // Edit mode skips the upload-first stage.
        setStage("form");
      } else {
        // Add mode always opens as an Invoice; a PO's form switches to Credit Note when the AI
        // reads one, or when the user picks it.
        setInvoiceData(initialInvoiceState);
        setStage("upload");
      }
      setInvoiceKind("invoice");
      setCreditReason(null);
      setAiReadCredit(false);
      setCreditPick(null);
      setAiReadFailed(false);
      setSelectedAttachment(null);
      setDuplicateCheckResult(null);
      setIsCheckingDuplicate(false);
      setAutofilledFields(new Set());
      setUploadedFileUrl(null);
      setAutofillConfidence(null);
      setGstNote("");
      setAutofillExtractedValues(null);
      setAutofillAllEntities(null);
      setAutofillValidation(null);
      setLineItems(null);
      setPoItemsForMatch(null);
      setLineMatch(null);
      setRawExtraction(null);
      setReExtracted(false);
    }
  }, [isOpen, selectedInvoice]);

  // Reset autofill state when user picks a different file
  useEffect(() => {
    setAutofilledFields(new Set());
    setUploadedFileUrl(null);
    setAutofillConfidence(null);
    setGstNote("");
    setAutofillExtractedValues(null);
    setAutofillAllEntities(null);
    setAutofillValidation(null);
    setLineItems(null);
    setPoItemsForMatch(null);
    setLineMatch(null);
    setRawExtraction(null);
    setReExtracted(false);
    // A new file is read afresh: its own AI read decides Invoice or Credit Note again.
    setInvoiceKind("invoice");
    setCreditReason(null);
    setAiReadCredit(false);
    setCreditPick(null);
    setAiReadFailed(false);
  }, [selectedAttachment]);

  // Edit mode: show the invoice's existing auto-filled mapping + entities inline
  // (pre-populated) once the snapshot + PO items load. Once the file is
  // re-extracted, the fresh data wins — don't overwrite it here.
  useEffect(() => {
    if (!canEditMapping || reExtracted) return;
    const raw = savedInvoiceDoc?.autofill_line_match_json;
    if (!raw) return;
    try {
      const parsed = JSON.parse(raw) as LineMatch;
      if (!parsed || !Array.isArray(parsed.mappings)) return;
      setLineMatch(parsed);
      setPoItemsForMatch(
        (poDocForEdit?.items || []).map((it: any) => ({
          item_id: it.item_id,
          item_name: it.item_name,
          unit: it.unit,
          quantity: it.quantity,
          received_quantity: it.received_quantity,
          quote: it.quote,
          amount: it.amount,
        }))
      );
      let entities: any[] = [];
      try {
        const e = savedInvoiceDoc?.autofill_all_entities_json
          ? JSON.parse(savedInvoiceDoc.autofill_all_entities_json)
          : [];
        if (Array.isArray(e)) entities = e;
      } catch { /* ignore malformed entities snapshot */ }
      setRawExtraction({ entities });
    } catch { /* ignore malformed mapping snapshot */ }
  }, [canEditMapping, reExtracted, savedInvoiceDoc?.autofill_line_match_json, savedInvoiceDoc?.autofill_all_entities_json, poDocForEdit]);

  // Handle closing manually to clear selectedInvoice
  const handleClose = useCallback(() => {
    if (isEditMode) {
      setSelectedInvoice(null);
    }
    toggleDialog();
  }, [isEditMode, setSelectedInvoice, toggleDialog]);

  // Debounced duplicate check on invoice_no change
  useEffect(() => {
    // Clear existing timer
    if (debounceTimerRef.current) {
      clearTimeout(debounceTimerRef.current);
    }

    const trimmedInvoiceNo = invoiceData.invoice_no.trim();

    // Skip duplicate check if in Edit mode and invoice number hasn't changed
    if (isEditMode && trimmedInvoiceNo === selectedInvoice?.invoice_no) {
      setDuplicateCheckResult(null);
      setIsCheckingDuplicate(false);
      return;
    }

    // Only check if we have at least 3 characters
    if (trimmedInvoiceNo.length < 3) {
      setDuplicateCheckResult(null);
      setIsCheckingDuplicate(false);
      return;
    }

    setIsCheckingDuplicate(true);

    debounceTimerRef.current = setTimeout(async () => {
      try {
        const response = await checkDuplicateApi({
          invoice_no: trimmedInvoiceNo,
          document_type: docType,
          document_name: docName,
          vendor: vendor,
        });

        if (response.message) {
          setDuplicateCheckResult(response.message as DuplicateCheckResult);
        }
      } catch (error) {
        console.error("Error checking duplicate:", error);
        setDuplicateCheckResult(null);
      } finally {
        setIsCheckingDuplicate(false);
      }
    }, 500);

    return () => {
      if (debounceTimerRef.current) {
        clearTimeout(debounceTimerRef.current);
      }
    };
  }, [invoiceData.invoice_no, docType, docName, vendor, checkDuplicateApi, isEditMode, selectedInvoice]);

  const uploadInvoice = useCallback(async () => {
    if (!selectedAttachment || !docName || !docType) return null;

    // Reuse the URL from autofill upload if available — avoids double upload.
    if (uploadedFileUrl) return uploadedFileUrl;

    try {
      const result = await upload(selectedAttachment, {
        doctype: docType,
        docname: docName,
        fieldname: "attachment",
        isPrivate: true,
      });
      setUploadedFileUrl(result.file_url);
      return result.file_url;
    } catch (error) {
      toast({
        title: "Upload Failed",
        description: `Failed to upload Invoice attachment: ${
          error instanceof Error ? error.message : String(error)
        }`,
        variant: "destructive",
      });
      throw error;
    }
  }, [selectedAttachment, docType, docName, upload, uploadedFileUrl]);

  const runAutofillExtraction = useCallback(async (file: File) => {
    if (!docName || !docType) return;
    setIsAutofilling(true);
    try {
      const uploaded = await upload(file, {
        doctype: docType,
        docname: docName,
        fieldname: "attachment",
        isPrivate: true,
      });
      const fileUrl = uploaded.file_url;
      setUploadedFileUrl(fileUrl);

      const response = await extractInvoiceFieldsApi({
        file_url: fileUrl,
        // PO invoices get line-item extraction + PO mapping; SR invoices don't.
        docname: docType === "Procurement Orders" ? docName : undefined,
        // A Work Order's read also asks about the signature when a generated invoice awaits its signed copy.
        work_order: docType === "Service Requests" ? docName : undefined,
      });
      const extracted = response?.message;
      if (!extracted) {
        toast({
          title: "Auto-fill returned nothing",
          description: "AI could not extract any fields. Please fill in manually.",
          variant: "default",
        });
        setAiReadFailed(true);
        setStage("form");
        return;
      }

      // Compute updates synchronously so `filled.size` reflects the actual count
      // when we decide which toast to show. Previously this logic ran inside a
      // `setInvoiceData(updater)` callback which executes asynchronously during
      // React reconciliation — so the toast check always saw an empty Set.
      const filled = new Set<AutofillField>();
      const updates: Partial<typeof initialInvoiceState> = {};

      if (extracted.invoice_no) {
        updates.invoice_no = extracted.invoice_no;
        filled.add("invoice_no");
      }
      if (extracted.invoice_date) {
        updates.date = extracted.invoice_date;
        filled.add("date");
      }
      if (extracted.amount) {
        updates.amount = extracted.amount;
        filled.add("amount");
      }
      // Base (taxable value) and GST from the bill. "0" is a real read (no GST on the bill).
      if (extracted.base_amount) {
        updates.base_amount = extracted.base_amount;
        filled.add("base_amount");
      }
      if (extracted.gst_amount) {
        updates.gst_amount = extracted.gst_amount;
        filled.add("gst_amount");
      }
      setGstNote(typeof extracted.gst_note === "string" ? extracted.gst_note : "");

      // Credit-note handling:
      //   New PO invoice: a credit read makes the form a Credit Note (no Invoice / Credit Note
      //     choice) with minus amounts; line qty waits for the "Goods returned?" answer.
      //   Edit (saved is_credit_note) / Work Order: amount minus on a saved credit note or a
      //     credit read; a credit read on a non-credit invoice also turns line qty minus.
      const creditNote = !!extracted.credit_note_detected;
      // The PDF's lines may answer "Goods returned?" (same rate as the PO → returned; below it → price).
      const pick = offersCreditNote
        ? pickCreditReason(extracted.line_match?.mappings, extracted.po_items)
        : null;
      const pickedReason = creditNote ? pick?.reason ?? null : null;
      if (offersCreditNote) {
        setAiReadCredit(creditNote);
        setInvoiceKind(creditNote ? "credit" : "invoice");
        setCreditPick(pick);
        setCreditReason(pickedReason);
      }
      if (invoiceData.is_credit_note || creditNote) {
        if (updates.amount) updates.amount = forceNegativeAmount(updates.amount);
        if (updates.base_amount) updates.base_amount = forceNegativeAmount(updates.base_amount);
        if (updates.gst_amount) updates.gst_amount = forceNegativeAmount(updates.gst_amount);
      }

      setInvoiceData((prev) => ({ ...prev, ...updates }));
      setAutofilledFields(filled);
      if (extracted.confidence && typeof extracted.confidence === "object") {
        setAutofillConfidence(extracted.confidence);
      }
      // Capture original AI-extracted values so we can persist them on submit
      // independently of any manual edits the user makes before submitting.
      // Supplier + receiver GSTINs feed the auto-approve gates on the backend
      // (compared to Vendors.vendor_gst and PO.project_gst respectively).
      setAutofillExtractedValues({
        invoice_no: extracted.invoice_no || "",
        invoice_date: extracted.invoice_date || "",
        amount: extracted.amount || "",
        base_amount: extracted.base_amount || "",
        gst_amount: extracted.gst_amount || "",
        supplier_gstin: extracted.supplier_gstin || "",
        receiver_gstin: extracted.receiver_gstin || "",
      });
      // Capture the FULL entity list so reviewers can later inspect everything
      // Document AI returned (supplier_name, supplier_gstin, total_tax_amount,
      // purchase_order, etc.) from the recon page hover card.
      if (Array.isArray(extracted.entities)) {
        setAutofillAllEntities(extracted.entities);
      }
      // Capture validation results (amount overage, GSTIN matches) so the form
      // can render warnings and block submit on hard violations.
      if (extracted.validation) {
        setAutofillValidation(extracted.validation);
      }

      // Capture line items + the PO mapping (PO invoices only). When present we
      // route through a dedicated Review step so the user can verify/correct the
      // mapping before the final form.
      setRawExtraction(extracted);
      // Return note: Gemini says credit note on a non-credit invoice → line quantities go negative
      // (reduces invoiced qty). A new PO invoice keeps qty as read here unless the PDF's lines
      // answered "Goods returned?" with Yes; a later answer signs it (handleCreditReason).
      const qtyNegative =
        (!offersCreditNote && creditNote && !invoiceData.is_credit_note) ||
        !!creditNoteSave("credit", pickedReason)?.negativeQty;
      const hasLineItems = Array.isArray(extracted.line_items) && extracted.line_items.length > 0;
      if (hasLineItems) setLineItems(applyQtySign(extracted.line_items, qtyNegative));
      if (Array.isArray(extracted.po_items)) setPoItemsForMatch(extracted.po_items);
      const hasMapping = !!extracted.line_match && Array.isArray(extracted.line_match.mappings);
      if (hasMapping) setLineMatch(applyMatchQtySign(extracted.line_match, qtyNegative));

      if (filled.size === 0) {
        toast({
          title: "No high-confidence fields found",
          description: "AI did not return values above the confidence threshold. Please fill in manually.",
          variant: "default",
        });
      } else {
        toast({
          title: "Auto-filled from invoice",
          description: `${filled.size} field(s) extracted. Please review before submitting.`,
          variant: "success",
        });
      }
      // EDIT never steps through the review screen — the fresh extraction
      // (fields + mapping) is applied inline and we stay on the form. CREATE
      // shows the CONTENT form first; the PO line-item mapping is verified in the
      // dedicated Review step only AFTER the content page passes its validation.
      if (isEditMode) setReExtracted(true);
      setStage("form");
    } catch (error) {
      console.error("Auto-fill error:", error);
      toast({
        title: "Auto-fill Failed",
        description:
          error instanceof Error
            ? `${error.message} You can fill in the details manually.`
            : "Could not extract fields from invoice. Please fill in manually.",
        variant: "destructive",
      });
      setAiReadFailed(true);
      setStage("form");
    } finally {
      setIsAutofilling(false);
    }
  }, [docName, docType, upload, extractInvoiceFieldsApi, isEditMode, invoiceData.is_credit_note, offersCreditNote]);

  // The user picks Invoice or Credit Note (shown only when the AI did not read a credit note).
  // The figures take the kind's sign. Line qty goes back to as-read until "Goods returned?" is
  // answered, unless the PDF's lines answer it (creditPick).
  const handleInvoiceKind = useCallback((kind: InvoiceKind) => {
    setInvoiceKind(kind);
    const reason = kind === "credit" ? creditPick?.reason ?? null : null;
    setCreditReason(reason);
    const negativeQty = !!creditNoteSave(kind, reason)?.negativeQty;
    const negative = kind === "credit";
    setInvoiceData((prev) => ({
      ...prev,
      amount: signFigureText(prev.amount, negative),
      base_amount: signFigureText(prev.base_amount, negative),
      gst_amount: signFigureText(prev.gst_amount, negative),
    }));
    setLineItems((prev) => applyQtySign(prev, negativeQty));
    setLineMatch((prev) => applyMatchQtySign(prev, negativeQty));
  }, [creditPick]);

  // "Goods returned?" on a Credit Note: returned → line qty minus (lowers Invoice Qty); price → qty as read.
  const handleCreditReason = useCallback((reason: CreditReason) => {
    setCreditReason(reason);
    const negativeQty = !!creditNoteSave("credit", reason)?.negativeQty;
    setLineItems((prev) => applyQtySign(prev, negativeQty));
    setLineMatch((prev) => applyMatchQtySign(prev, negativeQty));
  }, []);

  const handleAttachmentSelect = useCallback((file: File | null) => {
    setSelectedAttachment(file);
    // Create, OR replacing the file while editing a Pending invoice → re-run
    // autofill so the exact values (fields + mapping) come back.
    if (file && (!isEditMode || canReExtract)) {
      runAutofillExtraction(file);
    }
  }, [isEditMode, canReExtract, runAutofillExtraction]);

  const clearAutofillFlag = useCallback((field: AutofillField) => {
    setAutofilledFields((prev) => {
      if (!prev.has(field)) return prev;
      const next = new Set(prev);
      next.delete(field);
      return next;
    });
  }, []);

  const submitInvoice = useCallback(async () => {
    if (!docName) {
      toast({
        title: "Error",
        description: "Document name is missing.",
        variant: "destructive",
      });
      return;
    }

    try {
      // Upload attachment if selected
      let attachmentUrl: string | null = null;
      if (selectedAttachment) {
        attachmentUrl = await uploadInvoice();
      }

      // Prepare API payload. Credit entries are stored with NEGATIVE amounts; regular invoices
      // stay as typed. A new PO invoice's flag comes from its Credit Note answer
      // (utils/invoiceCreditNote: price → 1, goods returned → 0 with minus line qty).
      const parsedAmount = parseNumber(invoiceData.amount);
      const isCreditNoteFlag = creditSave ? creditSave.isCreditNote : invoiceData.is_credit_note;
      const invoicePayloadForApi = {
        invoice_no: invoiceData.invoice_no.trim(),
        amount: negativeAmounts ? -Math.abs(parsedAmount || 0) : parsedAmount,
        // Signed like the amount (the server re-signs a credit note too). Blank -> null.
        base_amount: signedFigure(invoiceData.base_amount, negativeAmounts),
        gst_amount: signedFigure(invoiceData.gst_amount, negativeAmounts),
        date: invoiceData.date,
        is_credit_note: isCreditNoteFlag ? 1 : 0,
        updated_by: userData?.user_id,
      };
      // A new PO Credit Note's lines carry its answer's sign, even after a qty edit in the review.
      const signLines = offersCreditNote && invoiceKind === "credit" && !!creditSave;
      const savedLineItems = signLines ? applyQtySign(lineItems, !!creditSave?.negativeQty) : lineItems;
      const savedLineMatch = signLines ? applyMatchQtySign(lineMatch, !!creditSave?.negativeQty) : lineMatch;

      // Only mark as autofilled if at least one field was AI-extracted
      // and we're creating a new invoice (not editing).
      const autofillUsed = !isEditMode && autofilledFields.size > 0;
      // Edit-mode mapping rebuild: a Pending PO invoice with a mapping shown
      // inline (loaded from the snapshot, re-extracted, or edited). Rebuilding
      // from an unchanged mapping is a no-op. Backend re-guards on status.
      const rebuildMappings = canEditMapping && !!lineMatch;

      const apiPayload = {
        docname: docName,
        invoice_data: JSON.stringify(invoicePayloadForApi),
        invoice_attachment: attachmentUrl,
        isSR: docType === "Service Requests",
        invoice_id: selectedInvoice?.name, // Pass invoice ID if editing
        autofill_used: autofillUsed,
        autofill_confidence_json:
          autofillUsed && autofillConfidence
            ? JSON.stringify(autofillConfidence)
            : null,
        autofill_extracted_invoice_no:
          autofillUsed ? (autofillExtractedValues?.invoice_no || null) : null,
        autofill_extracted_invoice_date:
          autofillUsed ? (autofillExtractedValues?.invoice_date || null) : null,
        autofill_extracted_amount:
          autofillUsed ? (autofillExtractedValues?.amount || null) : null,
        autofill_extracted_base_amount:
          autofillUsed ? (autofillExtractedValues?.base_amount || null) : null,
        autofill_extracted_gst_amount:
          autofillUsed ? (autofillExtractedValues?.gst_amount || null) : null,
        autofill_extracted_supplier_gstin:
          autofillUsed ? (autofillExtractedValues?.supplier_gstin || null) : null,
        autofill_extracted_receiver_gstin:
          autofillUsed ? (autofillExtractedValues?.receiver_gstin || null) : null,
        autofill_all_entities_json:
          (autofillUsed || rebuildMappings) && autofillAllEntities && autofillAllEntities.length > 0
            ? JSON.stringify(autofillAllEntities)
            : null,
        // Line items + the PO mapping (fresh on create; re-extracted on edit).
        autofill_line_items_json:
          (autofillUsed || rebuildMappings) && savedLineItems && savedLineItems.length > 0
            ? JSON.stringify(savedLineItems)
            : null,
        autofill_line_match_json:
          (autofillUsed || rebuildMappings) && savedLineMatch ? JSON.stringify(savedLineMatch) : null,
        // Source file_url AI extracted from. Backend's auto-approve gate 13
        // confirms the saved invoice_attachment maps to the same file (no swap
        // between auto-fill and submit).
        autofill_source_file_url: autofillUsed ? (uploadedFileUrl || null) : null,
        // Rebuild the child line_mappings from the corrected mapping (edit of a
        // Pending PO invoice); backend re-guards on status.
        rebuild_line_mappings: rebuildMappings,
      };

      const response = await updateInvoiceApiCall(apiPayload);

      if (response.message?.status === 200) {
        toast({
          title: "Success!",
          description:
            response.message.message ||
            `Invoice ${isEditMode ? "updated" : "added"} for ${docName}.`,
          variant: "success",
        });
        // Soft checks the server ran on the saved figures (never blocking).
        const serverWarnings: string[] = response.message.warnings || [];
        if (serverWarnings.length > 0) {
          toast({
            title: "Saved -- please check the amounts",
            description: serverWarnings.join(" "),
            variant: "default",
          });
        }
        await docMutate();
        await globalMutate((key) =>
          typeof key === "string" && (
            key.startsWith("VendorInvoices-") ||
            key.startsWith("Invoice-Attachments-") ||
            key.startsWith("Nirmaan Attachments-")
          )
        );
        globalMutate("Recon-Total-Invoiced-By-Document");
        // Also refresh the PO/WO Invoices reconciliation pages (keyless
        // useFrappeGetCall → default SWR key is the request URL; match by method name).
        globalMutate((key) => {
          const k = typeof key === "string" ? key : JSON.stringify(key ?? "");
          return k.includes("po_wise_invoice_data") || k.includes("sr_wise_invoice_data");
        });
        handleClose();
      } else {
        throw new Error(
          response.message?.message || `Failed to ${isEditMode ? "update" : "add"} invoice.`
        );
      }
    } catch (error) {
      console.error(`Error ${isEditMode ? "updating" : "adding"} invoice:`, error);
      toast({
        title: "Failed",
        description:
          error instanceof Error ? error.message : "An unexpected error occurred.",
        variant: "destructive",
      });
    }
  }, [
    docName,
    docType,
    userData?.user_id,
    invoiceData,
    selectedAttachment,
    uploadInvoice,
    updateInvoiceApiCall,
    docMutate,
    globalMutate,
    handleClose,
    isEditMode,
    selectedInvoice,
    autofilledFields,
    autofillConfidence,
    autofillExtractedValues,
    autofillAllEntities,
    uploadedFileUrl,
    canEditMapping,
    reExtracted,
    lineMatch,
    lineItems,
    creditSave,
    negativeAmounts,
    offersCreditNote,
    invoiceKind,
  ]);

  /** Refuses (with a toast) a Credit Note whose "Goods returned?" is not answered yet. */
  const refuseMissingCreditReason = useCallback((): boolean => {
    if (!creditReasonMissing) return false;
    toast({
      title: "Validation Error",
      description: "Please answer \"Goods returned?\" for this credit note.",
      variant: "destructive",
    });
    return true;
  }, [creditReasonMissing]);

  const handleSubmit = useCallback(() => {
    // Validate required fields
    if (
      !invoiceData.date ||
      !invoiceData.invoice_no.trim() ||
      !invoiceData.amount
    ) {
      toast({
        title: "Validation Error",
        description:
          "Please fill all required fields (Invoice No, Date, Amount).",
        variant: "destructive",
      });
      return;
    }

    if (refuseMissingSplit(missingSplit)) return;
    if (refuseMissingCreditReason()) return;

    // Hard-block a future invoice date. Mirrors the server's
    // `_check_invoice_date_not_future`; the button is already disabled, this
    // guards the keyboard / programmatic path.
    if (isFutureInvoiceDate(invoiceData.date)) {
      toast({
        title: "Invalid Invoice Date",
        description: FUTURE_INVOICE_DATE_MESSAGE,
        variant: "destructive",
      });
      return;
    }

    // Attachment is optional in Edit mode if one already exists
    if (!isEditMode && !selectedAttachment) {
        toast({
            title: "Validation Error",
            description: "Please attach an invoice file.",
            variant: "destructive",
        });
        return;
    }

    // Block if duplicate in same document
    if (duplicateCheckResult?.exists_in_current_doc) {
      toast({
        title: "Duplicate Invoice",
        description: `Invoice number "${invoiceData.invoice_no}" already exists in this ${
          docType === "Procurement Orders" ? "Purchase Order" : "Service Request"
        }.`,
        variant: "destructive",
      });
      return;
    }

    // Show warning dialog if duplicate in other document
    if (duplicateCheckResult?.exists_in_other_doc) {
      setShowDuplicateConfirmDialog(true);
      return;
    }

    // Proceed with submission
    submitInvoice();
  }, [invoiceData, duplicateCheckResult, docType, submitInvoice, isEditMode, selectedAttachment, missingSplit, refuseMissingCreditReason]);

  const handleConfirmDuplicate = useCallback(() => {
    setShowDuplicateConfirmDialog(false);
    submitInvoice();
  }, [submitInvoice]);

  // Add flow: the content page must validate before the user can reach the
  // line-item mapping. Mirrors handleSubmit's required-field + hard-duplicate
  // guards, but advances to the Review (mapping) step instead of submitting.
  // (Amount-overage / GST-mismatch are already enforced via the button's disabled
  // state, identical to Submit.)
  const handleContinueToMapping = useCallback(() => {
    if (!invoiceData.date || !invoiceData.invoice_no.trim() || !invoiceData.amount) {
      toast({
        title: "Validation Error",
        description: "Please fill all required fields (Invoice No, Date, Amount).",
        variant: "destructive",
      });
      return;
    }
    if (refuseMissingSplit(missingSplit)) return;
    if (refuseMissingCreditReason()) return;
    if (isFutureInvoiceDate(invoiceData.date)) {
      toast({
        title: "Invalid Invoice Date",
        description: FUTURE_INVOICE_DATE_MESSAGE,
        variant: "destructive",
      });
      return;
    }
    if (!isEditMode && !selectedAttachment) {
      toast({
        title: "Validation Error",
        description: "Please attach an invoice file.",
        variant: "destructive",
      });
      return;
    }
    if (duplicateCheckResult?.exists_in_current_doc) {
      toast({
        title: "Duplicate Invoice",
        description: `Invoice number "${invoiceData.invoice_no}" already exists in this ${
          docType === "Procurement Orders" ? "Purchase Order" : "Service Request"
        }.`,
        variant: "destructive",
      });
      return;
    }
    setStage("review");
  }, [invoiceData, duplicateCheckResult, docType, isEditMode, selectedAttachment, missingSplit, refuseMissingCreditReason]);

  const isLoading = uploadLoading || updateInvoiceApiCallLoading;

  // Determine validation state for UI
  const getValidationState = () => {
    if (isCheckingDuplicate) return "checking";
    if (!invoiceData.invoice_no.trim() || invoiceData.invoice_no.trim().length < 3)
      return "idle";
    
    // If in Edit mode and unchanged, it's valid
    if (isEditMode && invoiceData.invoice_no.trim() === selectedInvoice?.invoice_no) return "idle";

    if (duplicateCheckResult?.exists_in_current_doc) return "error";
    if (duplicateCheckResult?.exists_in_other_doc) return "warning";
    if (duplicateCheckResult && !duplicateCheckResult.exists_in_current_doc && !duplicateCheckResult.exists_in_other_doc) return "valid";
    return "idle";
  };

  const validationState = getValidationState();

  // Future-dated invoices are hard-blocked. The server
  // (`_check_invoice_date_not_future`) is the real boundary — this gate just
  // refuses before a round-trip and explains why inline. Recomputed per render
  // so correcting the date clears the block immediately.
  const invoiceDateIsFuture = isFutureInvoiceDate(invoiceData.date);
  // Shared with the date input's `max` so the hint and the gate agree.
  const todayLocal = toLocalDateString();

  // Live amount overage check — recomputes against the current value in the
  // amount field, so editing the value clears or re-triggers the warning.
  // Falls back to the autofill snapshot's order total (PO or Work Order) + existing-invoiced sum.
  const liveAmountValidation = useMemo(() => {
    if (!autofillValidation?.applicable || !autofillValidation.amount) {
      return null;
    }
    const orderTotal = autofillValidation.amount.order_total;
    // When editing, this invoice is already inside existing_invoiced_sum — subtract its
    // ORIGINAL amount so we don't double-count it (mirrors the backend's exclude_invoice_id
    // in update_invoice_data._check_invoice_amount_overage).
    const rawExisting = autofillValidation.amount.existing_invoiced_sum;
    const existing = isEditMode
      ? Math.max(0, rawExisting - (parseNumber(selectedInvoice?.invoice_amount) || 0))
      : rawExisting;
    const current = parseNumber(invoiceData.amount) || 0;
    if (orderTotal <= 0 || current <= 0) return null;
    const wouldBeTotal = existing + current;
    // Tolerate up to ₹10 of rounding drift — must match the backend
    // hard-block threshold in update_invoice_data._check_invoice_amount_overage.
    const wouldExceed = wouldBeTotal > orderTotal + 10;
    return {
      orderTotal,
      existing,
      current,
      wouldBeTotal,
      wouldExceed,
    };
  }, [autofillValidation, invoiceData.amount, isEditMode, selectedInvoice]);

  // Soft checks on the three figures -- warn, never block (the server returns the same two).
  const splitGap = splitMismatch(
    invoiceData.amount,
    invoiceData.base_amount,
    invoiceData.gst_amount,
    negativeAmounts
  );
  const gstShownOnGstOffWorkOrder = gstOnGstOffWorkOrder(invoiceData.gst_amount, workOrderGstOff);
  // ADR-0050 decision 1: the upload is a generated invoice's copy the AI found unsigned. Rule 1 can't approve it;
  // rules 2 and 3 still can, so this warns and never blocks.
  const unsignedCopy = isEditMode
    ? undefined
    : unsignedGeneratedCopy({
        generated: generatedState?.invoices ?? [],
        gstOff: isWorkOrder && isGstExplicitlyOff(workOrderForGst),
        aiRead: autofilledFields.size > 0 && !!selectedAttachment,
        submittedNo: invoiceData.invoice_no,
        extractedNo: autofillExtractedValues?.invoice_no,
        amount: parseNumber(invoiceData.amount),
        entities: autofillAllEntities,
      });

  // Block on a GSTIN mismatch on BOTH create and edit. In edit these only carry a value
  // after the attachment is replaced (a fresh extraction), so an edit that doesn't touch
  // the file is unaffected; replacing it with a wrong-GSTIN invoice is now blocked too.
  const supplierGstinMismatch =
    autofillValidation?.supplier_gstin?.match === false &&
    !!autofillValidation.supplier_gstin.message;
  const receiverGstinMismatch =
    autofillValidation?.receiver_gstin?.match === false &&
    !!autofillValidation.receiver_gstin.message;
  // "Couldn't verify" cases — vendor/project has a GSTIN configured but AI
  // failed to extract it from the invoice file. Soft-warn only; do NOT block
  // submit. Reviewer will manually verify the GSTIN against the attached file.
  const supplierGstinMissing =
    !isEditMode &&
    autofillValidation?.supplier_gstin?.match === null &&
    !!autofillValidation?.supplier_gstin?.expected &&
    !autofillValidation?.supplier_gstin?.extracted &&
    !!autofillValidation?.supplier_gstin?.message;
  const receiverGstinMissing =
    !isEditMode &&
    autofillValidation?.receiver_gstin?.match === null &&
    !!autofillValidation?.receiver_gstin?.expected &&
    !autofillValidation?.receiver_gstin?.extracted &&
    !!autofillValidation?.receiver_gstin?.message;

  return (
    <>
      {/* Main Invoice Dialog */}
      <AlertDialog
        open={isOpen}
        onOpenChange={(open) => !open && !isLoading && !isAutofilling ? handleClose() : undefined}
      >
        <AlertDialogContent className={cn("p-0 gap-0 overflow-hidden", (stage === "review" || (canEditMapping && !!lineMatch)) ? "max-w-3xl" : "max-w-lg")}>
          {/* Header */}
          <div className="bg-gray-50/80 px-6 py-4 border-b">
            <AlertDialogHeader className="space-y-1">
              <AlertDialogTitle className="flex items-center gap-2 text-lg font-semibold">
                <FileText className="h-5 w-5 text-primary" />
                {/* A new PO entry matches its button, "Add Invoice/Credit", until it is a Credit Note.
                    Work Orders and Edit keep their titles. */}
                {isEditMode
                  ? "Edit Invoice"
                  : isCreditEntry
                    ? "Add Credit Note"
                    : offersCreditNote
                      ? "Add Invoice/Credit"
                      : "Add Invoice"}
              </AlertDialogTitle>
              <AlertDialogDescription className="text-sm text-muted-foreground">
                {isEditMode
                  ? `Update details for invoice ${selectedInvoice.invoice_no}`
                  : docType === "Procurement Orders"
                    ? "Add a vendor invoice or credit note for this Purchase Order"
                    : "Add invoice for this Service Request"
                }
              </AlertDialogDescription>
            </AlertDialogHeader>
          </div>

          {/* Body */}
          {stage === "upload" ? (
            // ───────── Stage 1: Upload-only screen ─────────
            <div className="px-6 py-8 space-y-4">
              {!isAutofilling ? (
                <>
                  <div className="text-center space-y-1">
                    <h3 className="text-base font-semibold text-gray-900">
                      Upload your invoice
                    </h3>
                    <p className="text-xs text-muted-foreground">
                      We'll read the invoice and fill in the details for you.
                    </p>
                  </div>
                  <CustomAttachment
                    maxFileSize={20 * 1024 * 1024}
                    selectedFile={selectedAttachment}
                    onFileSelect={handleAttachmentSelect}
                    label="Choose Invoice File (PDF or image)"
                    className="w-full"
                    disabled={isLoading || isAutofilling}
                  />
                  <p className="text-[11px] text-center text-muted-foreground">
                    Supported: PDF, PNG, JPG · max 20 MB
                  </p>
                </>
              ) : (
                <div className="flex flex-col items-center gap-3 py-6">
                  <Loader2 className="h-8 w-8 text-amber-600 animate-spin" />
                  <div className="text-center space-y-1">
                    <p className="text-sm font-medium text-gray-900">
                      Reading your invoice…
                    </p>
                    <p className="text-xs text-muted-foreground">
                      AI is extracting invoice details. This usually takes a few seconds.
                    </p>
                  </div>
                </div>
              )}
              {!isAutofilling && (
                <div className="flex justify-end pt-2 border-t">
                  <Button variant="outline" onClick={handleClose}>
                    Cancel
                  </Button>
                </div>
              )}
            </div>
          ) : stage === "review" && lineMatch ? (
            // ───────── Stage 2: Review extraction + verify PO mapping ─────────
            <>
              <div className="px-6 py-4 max-h-[65vh] overflow-y-auto">
                <LineItemMappingReview
                  extracted={rawExtraction}
                  poItems={poItemsForMatch || []}
                  lineMatch={lineMatch}
                  onChange={setLineMatch}
                  editableQty
                />
              </div>
              <div className="bg-gray-50/80 px-6 py-4 border-t flex items-center justify-between gap-3">
                <Button variant="outline" onClick={() => setStage("form")} disabled={isLoading}>
                  Back
                </Button>
                <Button onClick={handleSubmit} disabled={isLoading || isAutofilling}>
                  {isLoading ? "Processing..." : isCreditEntry ? "Add Credit Note" : "Add Invoice"}
                </Button>
              </div>
            </>
          ) : (
            // ───────── Stage 3: Form (prefilled if autofill ran) ─────────
            <>
          <div className="px-6 py-5 space-y-4 max-h-[70vh] overflow-y-auto">
            {/* New PO invoice: Invoice or Credit Note, pinned at the top. The AI read a credit note →
                a Credit Note note only; otherwise the Invoice / Credit Note choice. A Credit Note
                then asks "Goods returned?" (utils/invoiceCreditNote). */}
            {offersCreditNote && (
              <div className="space-y-3">
                {showsKindChoice(aiReadCredit) ? (
                  <div className="space-y-1.5">
                    <Label className="text-sm font-medium">This document is</Label>
                    <div
                      role="radiogroup"
                      aria-label="Invoice or Credit Note"
                      className="grid grid-cols-2 overflow-hidden rounded-md border"
                    >
                      {(["invoice", "credit"] as const).map((kind) => (
                        <button
                          key={kind}
                          type="button"
                          role="radio"
                          aria-checked={invoiceKind === kind}
                          onClick={() => handleInvoiceKind(kind)}
                          disabled={isLoading || isAutofilling}
                          className={cn(
                            "py-2 text-sm font-semibold transition-colors",
                            invoiceKind === kind
                              ? "bg-primary text-primary-foreground"
                              : "bg-background hover:bg-muted"
                          )}
                        >
                          {kind === "invoice" ? "Invoice" : "Credit Note"}
                        </button>
                      ))}
                    </div>
                    <p className="text-xs text-muted-foreground">{kindChoiceNote(aiReadFailed)}</p>
                  </div>
                ) : (
                  <div className="flex items-start gap-2 rounded-md bg-amber-50 border border-amber-300 px-3 py-2">
                    <AlertTriangle className="h-4 w-4 text-amber-600 flex-shrink-0 mt-0.5" />
                    <div className="text-xs text-amber-900 leading-snug">
                      <p className="font-medium">Credit Note</p>
                      <p className="mt-0.5">The AI read this document as a credit note. Its amounts are saved as minus.</p>
                    </div>
                  </div>
                )}
                {invoiceKind === "credit" && (
                  <div className="space-y-1.5">
                    <Label className="text-sm font-medium">
                      Goods returned? <span className="text-red-500">*</span>
                    </Label>
                    <RadioGroup
                      value={effectiveCreditReason ?? ""}
                      onValueChange={(value) => {
                        if (value === "returned" || value === "price") handleCreditReason(value);
                      }}
                      disabled={isLoading || isAutofilling}
                    >
                      {([
                        ["returned", "Yes, goods returned", "Invoice Qty of the returned items goes down."],
                        ["price", "No, only price / discount", "Amount goes down. Invoice Qty does not change."],
                      ] as const).map(([reason, title, hint]) => {
                        const notOffered = reason === "returned" && !goodsReturnedOffered;
                        return (
                        <label
                          key={reason}
                          htmlFor={`credit_reason_${reason}`}
                          className={cn(
                            "flex items-start gap-2 rounded-md border px-3 py-2",
                            notOffered ? "cursor-not-allowed opacity-50" : "cursor-pointer",
                            effectiveCreditReason === reason && "border-primary bg-primary/5"
                          )}
                        >
                          <RadioGroupItem
                            value={reason}
                            id={`credit_reason_${reason}`}
                            className="mt-0.5"
                            disabled={notOffered}
                          />
                          <span className="text-sm leading-snug">
                            <span className="font-medium">{title}</span>
                            <span className="block text-xs text-muted-foreground">{hint}</span>
                          </span>
                        </label>
                        );
                      })}
                    </RadioGroup>
                    {!goodsReturnedOffered && (
                      <p className="text-xs text-muted-foreground" data-testid="goods-returned-not-offered">
                        The PDF's items couldn't be read, so returned quantities can't be recorded. It will be
                        saved as a price credit (Invoice Qty unchanged).
                      </p>
                    )}
                    {goodsReturnedOffered && creditPick && effectiveCreditReason === creditPick.reason && (
                      <p className="flex items-start gap-1.5 text-xs text-muted-foreground">
                        <Sparkles className="h-3.5 w-3.5 flex-shrink-0 mt-px text-amber-700" />
                        <span>{creditPick.note} Change it if this is wrong.</span>
                      </p>
                    )}
                  </div>
                )}
              </div>
            )}
            {/* Editing a saved credit note — pinned at the top so it's the first thing seen. */}
            {isEditMode && invoiceData.is_credit_note && (
              <div className="flex items-start gap-2 rounded-md bg-amber-50 border border-amber-300 px-3 py-2">
                <AlertTriangle className="h-4 w-4 text-amber-600 flex-shrink-0 mt-0.5" />
                <div className="text-xs text-amber-900 leading-snug">
                  <p className="font-medium">Credit Note</p>
                  <p className="mt-0.5">
                    This invoice will <b>not</b> affect the PO's invoiced quantity (the Purchase Order
                    <i> invoice_qty</i>). Its amount is stored as negative and excluded from the PO's invoiced total.
                  </p>
                </div>
              </div>
            )}
            {!isEditMode && autofilledFields.size > 0 && (
              <div className="flex items-center gap-2 rounded-md bg-amber-50 border border-amber-200 px-3 py-2 -mt-1">
                <Sparkles className="h-3.5 w-3.5 text-amber-700 flex-shrink-0" />
                <span className="text-xs text-amber-900 leading-snug">
                  Auto-filled from your invoice. Please review and edit if anything is wrong.
                </span>
              </div>
            )}


            {/* Hard-block banner: amount overage on the PO / Work Order */}
            {liveAmountValidation?.wouldExceed && (
              <div className="flex items-start gap-2 rounded-md bg-red-50 border border-red-300 px-3 py-2">
                <XCircle className="h-4 w-4 text-red-600 flex-shrink-0 mt-0.5" />
                <div className="text-xs text-red-900 leading-snug">
                  <p className="font-medium">Amount exceeds {orderLabel} total — submit blocked.</p>
                  <p className="mt-0.5">
                    Already invoiced ₹{liveAmountValidation.existing.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}.
                    This invoice ₹{liveAmountValidation.current.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })} would push the total to
                    ₹{liveAmountValidation.wouldBeTotal.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })},
                    over the {orderLabel} total of ₹{liveAmountValidation.orderTotal.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}.
                  </p>
                  <p className="mt-0.5 italic">Revise the amount before submitting.</p>
                </div>
              </div>
            )}

            {/* Hard-block: supplier GSTIN mismatch */}
            {supplierGstinMismatch && (
              <div className="flex items-start gap-2 rounded-md bg-red-50 border border-red-300 px-3 py-2">
                <XCircle className="h-4 w-4 text-red-600 flex-shrink-0 mt-0.5" />
                <div className="text-xs text-red-900 leading-snug">
                  <p className="font-medium">Supplier GSTIN mismatch — submit blocked.</p>
                  <p className="mt-0.5">{autofillValidation?.supplier_gstin?.message}</p>
                  <p className="mt-0.5 italic">Re-upload the correct invoice or verify the vendor's GSTIN on file.</p>
                </div>
              </div>
            )}

            {/* Hard-block: receiver GSTIN mismatch */}
            {receiverGstinMismatch && (
              <div className="flex items-start gap-2 rounded-md bg-red-50 border border-red-300 px-3 py-2">
                <XCircle className="h-4 w-4 text-red-600 flex-shrink-0 mt-0.5" />
                <div className="text-xs text-red-900 leading-snug">
                  <p className="font-medium">Receiver (Nirmaan) GSTIN mismatch — submit blocked.</p>
                  <p className="mt-0.5">{autofillValidation?.receiver_gstin?.message}</p>
                  <p className="mt-0.5 italic">Re-upload the correct invoice or verify the PO's Project GST setup.</p>
                </div>
              </div>
            )}

            {/* Soft-warn: supplier GSTIN not extracted (AI couldn't read it).
                Submit stays enabled — reviewer verifies against the file. */}
            {supplierGstinMissing && (
              <div className="flex items-start gap-2 rounded-md bg-amber-50 border border-amber-300 px-3 py-2">
                <AlertTriangle className="h-4 w-4 text-amber-600 flex-shrink-0 mt-0.5" />
                <div className="text-xs text-amber-900 leading-snug">
                  <p className="font-medium">Supplier GSTIN not extracted</p>
                  <p className="mt-0.5">{autofillValidation?.supplier_gstin?.message}</p>
                  <p className="mt-0.5 italic">You can submit — a reviewer will verify the GSTIN against the attached file.</p>
                </div>
              </div>
            )}

            {/* Soft-warn: receiver GSTIN not extracted. */}
            {receiverGstinMissing && (
              <div className="flex items-start gap-2 rounded-md bg-amber-50 border border-amber-300 px-3 py-2">
                <AlertTriangle className="h-4 w-4 text-amber-600 flex-shrink-0 mt-0.5" />
                <div className="text-xs text-amber-900 leading-snug">
                  <p className="font-medium">Receiver (Nirmaan) GSTIN not extracted</p>
                  <p className="mt-0.5">{autofillValidation?.receiver_gstin?.message}</p>
                  <p className="mt-0.5 italic">You can submit — a reviewer will verify the GSTIN against the attached file.</p>
                </div>
              </div>
            )}

            {/* Invoice Number */}
            <div className="space-y-1.5">
              <Label
                htmlFor="invoice_no"
                className="text-sm font-medium flex items-center gap-1"
              >
                Invoice Number
                <span className="text-red-500">*</span>
              </Label>
              <div className="relative">
                <FileText className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-gray-400" />
                <Input
                  id="invoice_no"
                  type="text"
                  placeholder="Enter invoice number"
                  value={invoiceData.invoice_no}
                  onChange={(e) => {
                    clearAutofillFlag("invoice_no");
                    setInvoiceData((prev) => ({
                      ...prev,
                      invoice_no: e.target.value,
                    }));
                  }}
                  className={cn(
                    "pl-10 pr-10",
                    validationState === "error" &&
                      "border-red-500 focus-visible:ring-red-500",
                    validationState === "warning" &&
                      "border-amber-500 focus-visible:ring-amber-500",
                    validationState === "valid" &&
                      "border-green-500 focus-visible:ring-green-500",
                    autofilledFields.has("invoice_no") &&
                      "bg-amber-50 border-amber-300 focus-visible:ring-amber-400"
                  )}
                  disabled={isLoading || isAutofilling}
                />
                {/* Validation indicator */}
                <div className="absolute right-3 top-1/2 -translate-y-1/2">
                  {validationState === "checking" && (
                    <Loader2 className="h-4 w-4 text-gray-400 animate-spin" />
                  )}
                  {validationState === "error" && (
                    <XCircle className="h-4 w-4 text-red-500" />
                  )}
                  {validationState === "warning" && (
                    <AlertTriangle className="h-4 w-4 text-amber-500" />
                  )}
                  {validationState === "valid" && (
                    <CheckCircle2 className="h-4 w-4 text-green-500" />
                  )}
                </div>
              </div>
              {/* Validation messages */}
              {validationState === "error" && (
                <p className="text-xs text-red-600 flex items-center gap-1 mt-1">
                  <XCircle className="h-3 w-3" />
                  This invoice number already exists in this{" "}
                  {docType === "Procurement Orders" ? "PO" : "SR"}
                </p>
              )}
              {validationState === "warning" && duplicateCheckResult && (
                <p className="text-xs text-amber-600 flex items-center gap-1 mt-1">
                  <AlertTriangle className="h-3 w-3" />
                  Exists in{" "}
                  {duplicateCheckResult.other_doc_type === "Procurement Orders"
                    ? "PO"
                    : "SR"}
                  : {duplicateCheckResult.other_doc_name}
                </p>
              )}
            </div>

            {/* Date and Amount Row */}
            <div className="grid grid-cols-2 gap-4">
              {/* Invoice Date */}
              <div className="space-y-1.5">
                <Label
                  htmlFor="invoice_date"
                  className="text-sm font-medium flex items-center gap-1"
                >
                  Invoice Date
                  <span className="text-red-500">*</span>
                </Label>
                <div className="relative">
                  <Calendar className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-gray-400" />
                  <Input
                    id="invoice_date"
                    type="date"
                    value={invoiceData.date}
                    onChange={(e) => {
                      clearAutofillFlag("date");
                      setInvoiceData((prev) => ({
                        ...prev,
                        date: e.target.value,
                      }));
                    }}
                    max={todayLocal}
                    className={cn(
                      "pl-10",
                      autofilledFields.has("date") &&
                        "bg-amber-50 border-amber-300 focus-visible:ring-amber-400",
                      invoiceDateIsFuture &&
                        "border-red-500 focus-visible:ring-red-400"
                    )}
                    disabled={isLoading || isAutofilling}
                  />
                </div>
                {invoiceDateIsFuture && (
                  <p className="text-xs text-red-600 flex items-center gap-1">
                    <AlertTriangle className="h-3 w-3 shrink-0" />
                    {FUTURE_INVOICE_DATE_MESSAGE}
                  </p>
                )}
              </div>

              {/* Invoice Amount */}
              <div className="space-y-1.5">
                <Label
                  htmlFor="invoice_amount"
                  className="text-sm font-medium flex items-center gap-1"
                >
                  Amount (incl. GST)
                  <span className="text-red-500">*</span>
                </Label>
                <div className="relative">
                  <IndianRupee className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-gray-400" />
                  <Input
                    id="invoice_amount"
                    type="text"
                    inputMode="decimal"
                    placeholder="0.00"
                    value={invoiceData.amount}
                    onChange={(e) => {
                      const value = e.target.value;
                      if (/^-?\d*\.?\d*$/.test(value)) {
                        clearAutofillFlag("amount");
                        setInvoiceData((prev) => ({ ...prev, amount: value }));
                      }
                    }}
                    className={cn(
                      "pl-10",
                      autofilledFields.has("amount") &&
                        "bg-amber-50 border-amber-300 focus-visible:ring-amber-400"
                    )}
                    disabled={isLoading || isAutofilling}
                  />
                </div>
              </div>
            </div>

            {/* Invoice Base Amount + Invoice GST Amount (ADR-0030) */}
            <div className="grid grid-cols-2 gap-4">
              {([
                ["base_amount", "Base Amount (excl. GST)"],
                ["gst_amount", "GST Amount"],
              ] as const).map(([field, label]) => (
                <div key={field} className="space-y-1.5">
                  <Label
                    htmlFor={`invoice_${field}`}
                    className="text-sm font-medium flex items-center gap-1"
                  >
                    {label}
                    {!isEditMode && <span className="text-red-500">*</span>}
                  </Label>
                  <div className="relative">
                    <IndianRupee className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-gray-400" />
                    <Input
                      id={`invoice_${field}`}
                      type="text"
                      inputMode="decimal"
                      placeholder="0.00"
                      value={invoiceData[field]}
                      onChange={(e) => {
                        const value = e.target.value;
                        if (/^-?\d*\.?\d*$/.test(value)) {
                          clearAutofillFlag(field);
                          setInvoiceData((prev) => ({ ...prev, [field]: value }));
                        }
                      }}
                      className={cn(
                        "pl-10",
                        autofilledFields.has(field) &&
                          "bg-amber-50 border-amber-300 focus-visible:ring-amber-400"
                      )}
                      disabled={isLoading || isAutofilling}
                    />
                  </div>
                  {field === "gst_amount" && gstNote && !invoiceData.gst_amount && (
                    <p className="text-xs text-amber-700">{gstNote}</p>
                  )}
                </div>
              ))}
            </div>

            {/* Soft-warn: base + GST more than ₹5 away from the total. Submit stays enabled. */}
            {splitGap && (
              <div className="flex items-start gap-2 rounded-md bg-amber-50 border border-amber-300 px-3 py-2">
                <AlertTriangle className="h-4 w-4 text-amber-600 flex-shrink-0 mt-0.5" />
                <div className="text-xs text-amber-900 leading-snug">
                  <p className="font-medium">Base + GST does not match the amount</p>
                  <p className="mt-0.5">
                    Base + GST = {formatToIndianRupeeOrZero(splitGap.splitTotal)}, {formatToIndianRupeeOrZero(splitGap.gap)} away
                    from the amount. Round-off, other charges or TCS can explain a gap.
                  </p>
                  <p className="mt-0.5 italic">You can submit — check the figures against the bill.</p>
                </div>
              </div>
            )}

            {/* Soft-warn: the bill shows GST, but this Work Order has GST off. */}
            {gstShownOnGstOffWorkOrder && (
              <div className="flex items-start gap-2 rounded-md bg-amber-50 border border-amber-300 px-3 py-2">
                <AlertTriangle className="h-4 w-4 text-amber-600 flex-shrink-0 mt-0.5" />
                <div className="text-xs text-amber-900 leading-snug">
                  <p className="font-medium">GST on a GST-off Work Order</p>
                  <p className="mt-0.5">
                    This bill shows GST, but the Work Order has GST off. Check whether the vendor
                    should be charging GST.
                  </p>
                  <p className="mt-0.5 italic">You can submit.</p>
                </div>
              </div>
            )}

            {/* Credit Note — read-only indicator, shown ONLY when editing an invoice that
                actually IS a credit note. Hidden for normal invoices (no noise); in add
                mode the Invoice / Credit Note block at the top decides it. */}
            {isEditMode && invoiceData.is_credit_note && (
              <div className="flex items-start gap-2 rounded-md border border-gray-200 bg-gray-50 px-3 py-2">
                <Checkbox
                  id="is_credit_note"
                  checked={invoiceData.is_credit_note}
                  disabled
                  className="mt-0.5"
                />
                <div className="text-sm leading-snug">
                  <Label htmlFor="is_credit_note" className="font-medium">
                    Credit Note
                  </Label>
                  <p className="text-xs text-muted-foreground mt-0.5">
                    Read-only. Credit notes are excluded from the PO's invoiced quantity.
                  </p>
                </div>
              </div>
            )}

            {/* Attachment */}
            <div className="space-y-1.5">
              <Label className="text-sm font-medium">
                Invoice Attachment
                {!isEditMode && <span className="text-red-500">*</span>}
              </Label>
              <CustomAttachment
                maxFileSize={20 * 1024 * 1024}
                selectedFile={selectedAttachment}
                onFileSelect={handleAttachmentSelect}
                label={isEditMode ? "Replace Current Attachment" : "Attach Invoice File"}
                className="w-full"
                disabled={isLoading || isAutofilling}
              />

              {isAutofilling && (
                <div className="mt-2 flex items-center gap-2 rounded-md bg-amber-50 border border-amber-200 px-3 py-2">
                  <Loader2 className="h-4 w-4 text-amber-700 animate-spin" />
                  <span className="text-xs text-amber-900">
                    Reading invoice with Document AI… this takes a few seconds.
                  </span>
                </div>
              )}
              {!isAutofilling && autofilledFields.size > 0 && (
                <div className="mt-2 flex items-center gap-2 rounded-md bg-amber-50 border border-amber-200 px-3 py-2">
                  <Sparkles className="h-3.5 w-3.5 text-amber-700" />
                  <span className="text-xs text-amber-900">
                    Auto-filled fields are highlighted in amber. Please review and edit if needed.
                  </span>
                </div>
              )}
              {isEditMode && (
                <div className="flex flex-col gap-1 mt-1">
                  {selectedInvoice?.invoice_attachment ? (
                    <div className="flex items-center gap-2">
                       <span className="text-[10px] text-muted-foreground uppercase font-semibold">Current:</span>
                       <a 
                         href={`${SITEURL}${attachmentDoc?.attachment}`} 
                         target="_blank" 
                         rel="noopener noreferrer"
                         className="text-[10px] text-blue-600 hover:underline flex items-center gap-1"
                       >
                         <Eye className="h-3 w-3" />
                         View Previous Image
                       </a>
                    </div>
                  ) : (
                    <span className="text-[10px] text-muted-foreground italic tracking-tight">No existing attachment</span>
                  )}
                  <p className="text-[10px] text-muted-foreground italic">
                      Leave empty to keep existing attachment.
                  </p>
                </div>
              )}
            </div>

            {/* Existing / re-extracted line-item mapping — shown inline & editable. */}
            {canEditMapping && lineMatch && (
              <div className="space-y-1.5">
                <Label className="text-sm font-medium">Line items &amp; PO mapping</Label>
                <div className="rounded-md border p-3">
                  <LineItemMappingReview
                    extracted={rawExtraction}
                    poItems={poItemsForMatch || []}
                    lineMatch={lineMatch}
                    onChange={setLineMatch}
                    editableQty
                  />
                </div>
              </div>
            )}
          </div>

          {/* Soft-warn, right above Submit: a generated invoice's copy with an empty signature box. Submit stays enabled. */}
          {unsignedCopy && (
            <div className="px-6 pt-3 border-t">
              <div className="flex items-start gap-2 rounded-md bg-amber-50 border border-amber-300 px-3 py-2">
                <AlertTriangle className="h-4 w-4 text-amber-600 flex-shrink-0 mt-0.5" />
                <div className="text-xs text-amber-900 leading-snug">
                  <p className="font-medium">Generated invoice not signed</p>
                  <p className="mt-0.5">
                    {unsignedCopy.invoice_no} is this Work Order's generated invoice, but its Authorized Signature
                    box looks empty. The System approves it only if the amounts match the Work Order total or
                    Amount Paid; otherwise it waits for an Accountant.
                  </p>
                  <p className="mt-0.5 italic">You can submit. Upload the vendor's signed copy if you have it.</p>
                </div>
              </div>
            </div>
          )}

          {/* Footer */}
          <div className="bg-gray-50/80 px-6 py-4 border-t flex justify-end gap-3">
            {isLoading ? (
              <div className="flex items-center gap-2 text-sm text-muted-foreground">
                <TailSpin color="#dc2626" width={20} height={20} />
                <span>Processing...</span>
              </div>
            ) : (
              <>
                <Button variant="outline" onClick={handleClose} disabled={isLoading}>
                    Cancel
                </Button>
                <Button
                  onClick={!isEditMode && lineMatch ? handleContinueToMapping : handleSubmit}
                  disabled={
                    !invoiceData.date ||
                    !invoiceData.invoice_no.trim() ||
                    !invoiceData.amount ||
                    missingSplit.length > 0 ||
                    (!isEditMode && !selectedAttachment) ||
                    isLoading ||
                    isAutofilling ||
                    validationState === "error" ||
                    validationState === "checking" ||
                    !!liveAmountValidation?.wouldExceed ||
                    supplierGstinMismatch ||
                    receiverGstinMismatch ||
                    invoiceDateIsFuture ||
                    creditReasonMissing
                  }
                >
                  {!isEditMode && lineMatch
                    ? "Continue to line items →"
                    : isEditMode ? "Update Invoice" : isCreditEntry ? "Add Credit Note" : "Add Invoice"}
                </Button>
              </>
            )}
          </div>
            </>
          )}
        </AlertDialogContent>
      </AlertDialog>

      {/* Duplicate Warning Confirmation Dialog */}
      <AlertDialog
        open={showDuplicateConfirmDialog}
        onOpenChange={setShowDuplicateConfirmDialog}
      >
        <AlertDialogContent className="max-w-md">
          <AlertDialogHeader>
            <AlertDialogTitle className="flex items-center gap-2 text-amber-600">
              <AlertTriangle className="h-5 w-5" />
              Duplicate Invoice Warning
            </AlertDialogTitle>
            <AlertDialogDescription className="space-y-3 pt-2">
              <p>
                Invoice number <strong>{invoiceData.invoice_no}</strong> already
                exists in:
              </p>
              <div className="bg-amber-50 border border-amber-200 rounded-md p-3 text-sm">
                <p className="font-medium text-amber-800">
                  {duplicateCheckResult?.other_doc_type === "Procurement Orders"
                    ? "Purchase Order"
                    : "Service Request"}
                  : {duplicateCheckResult?.other_doc_name}
                </p>
              </div>
              <p className="text-sm">
                Are you sure you want to add this invoice anyway?
              </p>
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction
              onClick={handleConfirmDuplicate}
              className="bg-amber-600 hover:bg-amber-700"
            >
              Continue Anyway
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  );
}
