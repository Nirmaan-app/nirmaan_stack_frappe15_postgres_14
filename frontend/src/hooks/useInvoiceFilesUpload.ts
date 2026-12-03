/**
 * The files picked in `InvoiceFilesPicker`, saved as ONE file URL for an expense's invoice (owner, 2026-12-03).
 *
 * One file is uploaded as before: against the record `target` names, or loose when there is none (Payment Done's
 * Upload / Edit Inv, whose server files it under the expense). Two or more are uploaded loose, as the Reimbursements
 * Raise dialog uploads receipts, and the server joins them, in order, into one PDF filed the same way and deletes the
 * uploads (`api/expenses/invoice_files.join_invoice_files`); a loose join is still named after its expense when the
 * caller passes `nameFor`. The caller then saves the URL exactly as it saved one uploaded file.
 */
import { useCallback } from "react";
import { useFrappeFileUpload, useFrappePostCall } from "@/lib/frappe";

const JOIN_API = "nirmaan_stack.api.expenses.invoice_files.join_invoice_files";

/** The record a one-file upload is made against: an expense and its invoice field. */
export interface InvoiceUploadTarget {
    doctype: "Project Expenses" | "Non Project Expenses";
    docname: string;
    fieldname: string;
}

/** Loose uploads (no record to attach to) whose joined PDF is still named after an expense: `<expense>-invoice.pdf`. */
export interface LooseNamedFor {
    nameFor: string;
}

export function useInvoiceFilesUpload() {
    const { upload, loading } = useFrappeFileUpload();
    const { call: join, loading: joining } = useFrappePostCall<{ message: { file_url: string } }>(JOIN_API);

    const uploadInvoiceFiles = useCallback(async (
        files: File[], target?: InvoiceUploadTarget | LooseNamedFor,
    ): Promise<string> => {
        const record = target && "docname" in target ? target : undefined;
        const nameFor = target && "nameFor" in target ? target.nameFor : undefined;
        if (files.length === 1) {
            const uploaded = await upload(files[0], record ? { ...record, isPrivate: true } : { isPrivate: true });
            return uploaded.file_url as string;
        }
        const urls: string[] = [];
        for (const file of files) {
            urls.push((await upload(file, { isPrivate: true })).file_url as string);
        }
        const joined = await join({
            file_urls: urls,
            ...(record ? { doctype: record.doctype, docname: record.docname }
                : nameFor ? { name_for: nameFor } : {}),
        });
        return joined.message.file_url;
    }, [upload, join]);

    return { uploadInvoiceFiles, uploading: loading || joining };
}
