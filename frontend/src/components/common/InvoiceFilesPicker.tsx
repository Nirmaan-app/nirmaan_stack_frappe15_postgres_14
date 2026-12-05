/**
 * The invoice file field of every expense dialog that takes an invoice (owner, 2026-12-03): the shared Upload / Edit
 * Invoice dialog, Edit Project Expense and Edit Non-Project Expense.
 *
 * It looks like the one-file `CustomAttachment` it replaces (an outlined button) but takes up to 20 PDFs and photos,
 * chosen or dropped on the button; a stacked-files icon, plural wording and one line under the empty button say so.
 * Only PDFs and photos (owner, 2026-12-03): the chooser offers nothing else, and any other dropped file is left out
 * with one line naming it. Picked files are plain rows: name, size, and a remove button. Once 2 or more are picked
 * they are numbered, since that is the page order of the joined PDF, and one line says so
 * (`utils/expenses/joinedInvoice`). Saving the files as one URL is `hooks/useInvoiceFilesUpload`.
 */
import { useMemo, useRef, useState, type DragEvent } from "react";
import { Files, X } from "lucide-react";

import { cn } from "@/lib/utils";
import { MAX_INVOICE_FILES, isInvoiceFile, joinedInvoicePlan, pickInvoiceFiles } from "@/utils/expenses/joinedInvoice";

/** PDFs and the photo kinds that join into a PDF (`reimbursements/rules.isMergeable`); no Excel, CSV or HEIC. */
const ACCEPTED_FILES = [
    "application/pdf", ".pdf", ".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".tif", ".tiff",
].join(",");

const fileSize = (bytes: number) =>
    bytes < 1024 * 1024 ? `${Math.max(1, Math.round(bytes / 1024))} KB` : `${(bytes / (1024 * 1024)).toFixed(1)} MB`;

interface Props {
    files: File[];
    onFilesChange: (files: File[]) => void;
    /** The button's words while nothing is picked, e.g. "Upload New Attachment" or "Replace Attachment". */
    label: string;
    disabled?: boolean;
    /** A save-time error from the dialog. */
    error?: string | null;
}

export function InvoiceFilesPicker({ files, onFilesChange, label, disabled, error }: Props) {
    const input = useRef<HTMLInputElement>(null);
    const [over, setOver] = useState(false);
    // The names of the last chosen or dropped files that were left out (not a PDF or a photo).
    const [skipped, setSkipped] = useState<string[]>([]);
    const plan = useMemo(() => joinedInvoicePlan(files.map((f) => f.name)), [files]);
    const numbered = files.length > 1;
    const full = files.length >= MAX_INVOICE_FILES;

    const add = (list: FileList | null) => {
        if (!list?.length) return;
        const { kept, skipped: left } = pickInvoiceFiles(Array.from(list));
        setSkipped(left);
        if (kept.length) onFilesChange([...files, ...kept].slice(0, MAX_INVOICE_FILES));
    };
    const onDrop = (e: DragEvent) => {
        e.preventDefault();
        setOver(false);
        if (!disabled && !full) add(e.dataTransfer.files);
    };

    return (
        <div className="w-full space-y-2">
            {files.length > 0 && (
                <ul className="max-h-48 space-y-1 overflow-y-auto" aria-label="Invoice files">
                    {files.map((f, i) => {
                        const bad = !isInvoiceFile(f.name);
                        return (
                            <li key={`${f.name}-${i}`}
                                className={cn("flex items-center gap-2 rounded-md px-2 py-1.5 text-sm",
                                    bad ? "bg-destructive/10 text-destructive" : "bg-accent/10")}>
                                {numbered && (
                                    <span className="w-4 shrink-0 text-right text-xs tabular-nums text-muted-foreground">{i + 1}</span>
                                )}
                                <span className="min-w-0 flex-1 truncate" title={f.name}>{f.name}</span>
                                <span className="shrink-0 text-xs text-muted-foreground">{bad ? "Not a PDF or photo" : fileSize(f.size)}</span>
                                <button type="button" disabled={disabled} aria-label={`Remove ${f.name}`}
                                    onClick={() => onFilesChange(files.filter((_, j) => j !== i))}
                                    className="shrink-0 rounded p-0.5 text-muted-foreground hover:text-destructive disabled:opacity-50">
                                    <X className="h-3.5 w-3.5" />
                                </button>
                            </li>
                        );
                    })}
                </ul>
            )}

            {/* At 20 the button stays, greyed out, and says why (owner, 2026-12-03). */}
            <button
                type="button"
                disabled={disabled || full}
                onClick={() => input.current?.click()}
                onDragOver={(e) => { e.preventDefault(); setOver(true); }}
                onDragLeave={() => setOver(false)}
                onDrop={onDrop}
                className={cn(
                    "flex w-full items-center justify-center gap-2 rounded-md border p-2 text-sm font-medium text-primary",
                    "transition-colors duration-200 hover:bg-accent/20",
                    "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary focus-visible:ring-offset-2",
                    "disabled:cursor-not-allowed disabled:opacity-50",
                    over ? "border-primary bg-primary/5" : error && !files.length ? "border-destructive" : "border-input",
                )}
            >
                <Files className="h-4 w-4" aria-hidden="true" />
                {full ? `${MAX_INVOICE_FILES} files is the most for one invoice.` : files.length ? "Add more files" : label}
            </button>
            {files.length === 0 && (
                <p className="text-xs text-muted-foreground">Pick one or more PDFs or photos. Two or more are saved as one PDF.</p>
            )}
            <input
                ref={input}
                type="file"
                multiple
                accept={ACCEPTED_FILES}
                className="hidden"
                onChange={(e) => { add(e.target.files); e.target.value = ""; }}
            />

            {skipped.length > 0 && (
                <p className="text-xs text-destructive">Only PDFs and photos can be added. Not added: {skipped.join(", ")}.</p>
            )}
            {plan.summary && (numbered || plan.problem) && (
                <p className={cn("text-xs", plan.problem ? "text-destructive" : "text-muted-foreground")}>{plan.summary}</p>
            )}
            {error && error !== plan.problem && <p className="text-xs text-destructive">{error}</p>}
        </div>
    );
}
