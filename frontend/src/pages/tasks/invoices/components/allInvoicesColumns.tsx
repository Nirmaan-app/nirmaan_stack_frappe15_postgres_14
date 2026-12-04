/**
 * Columns of All Invoices -> Cashbook / Credit Card and -> Porter (#1646, spec #1637). Server-mode tables: each
 * column id is the list endpoint's field it sorts and filters by.
 *
 * Every column sets `size`: the shared table is `table-fixed` and gives an unsized column 150px.
 */
import type { ColumnDef } from "@tanstack/react-table";

import { TruncatedText } from "@/components/common/TruncatedText";
import { DataTableColumnHeader } from "@/components/data-table/data-table-column-header";
import { Button } from "@/components/ui/button";
import { formatDate } from "@/utils/FormatDate";
import { formatForReport } from "@/utils/FormatPrice";

import {
    type AllExpenseBillRow, type PorterInvoiceListRow, approvalText, billDecision, offersReadAgain, porterResultText,
} from "../utils/allInvoicesView";
import { billCheckText } from "../utils/expenseBillApprovalView";
import {
    BillCheckResultCell, FileLinkCell, InvoiceNoDateCell, MoneyCell, invoiceNoDateText, rightAlignedHeader,
    spendDate,
} from "./ExpenseBillCells";

interface AllExpenseBillColumnOptions {
    /** Given to whoever may read a bill again (`canReadExpenseBillAgain`); the server checks it too. */
    readAgain?: {
        onReadAgain: (row: AllExpenseBillRow) => void;
        /** The bill whose Read again is being sent, if any. */
        readingAgainBill: string | null;
    };
    /** Opens Confirm on a bill in Details missing (#1816); the list's viewers are the ones who may confirm. */
    onConfirm?: (row: AllExpenseBillRow) => void;
}

/** The Details column as one line: the list, and why a bill is on it when its Vendor is not confirmed (#1820). */
const detailsMissingText = (row: AllExpenseBillRow): string =>
    !row.details_missing ? "" : row.vendor_not_confirmed ? "Details missing: Vendor not confirmed" : "Details missing";

const decisionText = (row: AllExpenseBillRow): string => {
    const decided = billDecision(row);
    return decided ? `${decided.by}, ${formatDate(decided.on)}` : "";
};

const readAgainColumn = ({ onReadAgain, readingAgainBill }: NonNullable<AllExpenseBillColumnOptions["readAgain"]>): ColumnDef<AllExpenseBillRow> => ({
    id: "actions",
    size: 110,
    header: () => <div className="text-right">Actions</div>,
    cell: ({ row }) => offersReadAgain(row.original) && (
        <div className="flex justify-end">
            <Button
                size="sm"
                variant="secondary"
                disabled={readingAgainBill === row.original.name}
                onClick={() => onReadAgain(row.original)}
            >
                Read again
            </Button>
        </div>
    ),
    enableSorting: false,
    meta: { excludeFromExport: true },
});

export const getAllExpenseBillColumns = ({ readAgain, onConfirm }: AllExpenseBillColumnOptions): ColumnDef<AllExpenseBillRow>[] => [
    {
        accessorKey: "payment_date",
        size: 120,
        header: ({ column }) => <DataTableColumnHeader column={column} title="Spend date" />,
        cell: ({ row }) => <div className="whitespace-nowrap">{spendDate(row.original.payment_date)}</div>,
        meta: { exportHeaderName: "Spend date", exportValue: (row: AllExpenseBillRow) => spendDate(row.payment_date) },
    },
    {
        accessorKey: "expense",
        size: 140,
        header: ({ column }) => <DataTableColumnHeader column={column} title="Expense" />,
        cell: ({ row }) => <TruncatedText text={row.original.expense} className="max-w-full" />,
        meta: { exportHeaderName: "Expense" },
    },
    {
        accessorKey: "line_amount",
        size: 120,
        header: rightAlignedHeader<AllExpenseBillRow>("Compared amount"),
        cell: ({ row }) => <MoneyCell value={row.original.line_amount} />,
        meta: { exportHeaderName: "Compared amount", exportValue: (row: AllExpenseBillRow) => formatForReport(row.line_amount), isNumeric: true },
    },
    {
        accessorKey: "read_total",
        size: 120,
        header: rightAlignedHeader<AllExpenseBillRow>("Bill total read"),
        cell: ({ row }) => <MoneyCell value={row.original.read_total} />,
        meta: {
            exportHeaderName: "Bill total read",
            exportValue: (row: AllExpenseBillRow) => (row.read_total === null ? "" : formatForReport(row.read_total)),
            isNumeric: true,
        },
    },
    {
        accessorKey: "invoice_no",
        size: 140,
        header: ({ column }) => <DataTableColumnHeader column={column} title="Invoice no. / date" />,
        cell: ({ row }) => <InvoiceNoDateCell row={row.original} />,
        meta: { exportHeaderName: "Invoice no. / date", exportValue: invoiceNoDateText },
    },
    {
        accessorKey: "bill_check",
        size: 170,
        header: ({ column }) => <DataTableColumnHeader column={column} title="Bill check" />,
        cell: ({ row }) => <BillCheckResultCell row={row.original} />,
        meta: { exportHeaderName: "Bill check", exportValue: (row: AllExpenseBillRow) => billCheckText(row) },
    },
    {
        accessorKey: "approval",
        size: 150,
        header: ({ column }) => <DataTableColumnHeader column={column} title="Approval" />,
        cell: ({ row }) => (
            <div>
                <div className="font-medium">{row.original.approval}</div>
                {row.original.approval === "Rejected" && row.original.rejection_reason && (
                    <TruncatedText text={row.original.rejection_reason} className="max-w-full text-xs text-muted-foreground" />
                )}
            </div>
        ),
        meta: { exportHeaderName: "Approval", exportValue: (row: AllExpenseBillRow) => approvalText(row) },
    },
    {
        id: "decided",
        size: 150,
        header: "Decided by / on",
        cell: ({ row }) => {
            const decided = billDecision(row.original);
            return decided ? (
                <div>
                    <TruncatedText text={decided.by} className="max-w-full" />
                    <div className="text-xs text-muted-foreground whitespace-nowrap">{formatDate(decided.on)}</div>
                </div>
            ) : null;
        },
        enableSorting: false,
        meta: { exportHeaderName: "Decided by / on", exportValue: decisionText },
    },
    {
        // A bill a newer one replaced is history; the Expense's latest bill is the one that counts.
        id: "is_latest",
        accessorFn: (row) => String(row.is_latest),
        size: 95,
        header: ({ column }) => <DataTableColumnHeader column={column} title="Bill" />,
        cell: ({ row }) => (row.original.is_latest ? "Latest" : <span className="text-muted-foreground">Replaced</span>),
        enableSorting: false,
        meta: { exportHeaderName: "Bill", exportValue: (row: AllExpenseBillRow) => (row.is_latest ? "Latest" : "Replaced") },
    },
    {
        // The Details missing filter's column (#1816): a listed bill says so and offers Confirm.
        id: "details_missing",
        accessorFn: (row) => String(row.details_missing),
        size: 130,
        header: ({ column }) => <DataTableColumnHeader column={column} title="Details" />,
        cell: ({ row }) => !!row.original.details_missing && (
            <div className="flex flex-col items-start gap-1">
                <span className="text-xs font-medium text-amber-700">Details missing</span>
                {!!row.original.vendor_not_confirmed && (
                    <span className="text-xs text-muted-foreground">Vendor not confirmed</span>
                )}
                {onConfirm && (
                    <Button size="sm" variant="outline" className="h-7" onClick={() => onConfirm(row.original)}>
                        Confirm
                    </Button>
                )}
            </div>
        ),
        enableSorting: false,
        meta: {
            exportHeaderName: "Details",
            exportValue: detailsMissingText,
        },
    },
    {
        // The Vendor the bill links (#1819, #1820): found or made by its supplier GSTIN.
        id: "vendor_name",
        size: 150,
        header: "Vendor",
        cell: ({ row }) => <TruncatedText text={row.original.vendor_name || row.original.vendor || "--"} className="max-w-full" />,
        enableSorting: false,
        meta: { exportHeaderName: "Vendor", exportValue: (row: AllExpenseBillRow) => row.vendor_name || row.vendor || "" },
    },
    {
        accessorKey: "paid_by",
        size: 130,
        header: ({ column }) => <DataTableColumnHeader column={column} title="Paid by" />,
        cell: ({ row }) => <TruncatedText text={row.original.paid_by || "--"} className="max-w-full" />,
        meta: { exportHeaderName: "Paid by", exportValue: (row: AllExpenseBillRow) => row.paid_by ?? "" },
    },
    {
        // Blank for a Non-Project spend.
        accessorKey: "project_name",
        size: 140,
        header: ({ column }) => <DataTableColumnHeader column={column} title="Project" />,
        cell: ({ row }) => <TruncatedText text={row.original.project_name || row.original.project || ""} className="max-w-full" />,
        meta: { exportHeaderName: "Project", exportValue: (row: AllExpenseBillRow) => row.project_name || row.project || "" },
    },
    {
        accessorKey: "uploaded_by_name",
        size: 140,
        header: ({ column }) => <DataTableColumnHeader column={column} title="Invoice Added By" />,
        cell: ({ row }) => <TruncatedText text={row.original.uploaded_by_name || row.original.uploaded_by || "--"} className="max-w-full font-medium" />,
        meta: { exportHeaderName: "Invoice Added By", exportValue: (row: AllExpenseBillRow) => row.uploaded_by_name || row.uploaded_by || "" },
    },
    {
        accessorKey: "creation",
        size: 115,
        header: ({ column }) => <DataTableColumnHeader column={column} title="Attached on" />,
        cell: ({ row }) => <div className="whitespace-nowrap">{formatDate(row.original.creation)}</div>,
        meta: { exportHeaderName: "Attached on", exportValue: (row: AllExpenseBillRow) => formatDate(row.creation) },
    },
    {
        id: "bill_file",
        size: 65,
        header: "File",
        cell: ({ row }) => <FileLinkCell file={row.original.bill_file} />,
        enableSorting: false,
        meta: { exportHeaderName: "File", exportValue: (row: AllExpenseBillRow) => row.bill_file },
    },
    ...(readAgain ? [readAgainColumn(readAgain)] : []),
];

export const getPorterInvoiceColumns = (): ColumnDef<PorterInvoiceListRow>[] => [
    {
        accessorKey: "name",
        size: 160,
        header: ({ column }) => <DataTableColumnHeader column={column} title="Invoice no." />,
        cell: ({ row }) => <TruncatedText text={row.original.name} className="max-w-full font-medium" />,
        meta: { exportHeaderName: "Invoice no." },
    },
    {
        accessorKey: "read_invoice_date",
        size: 120,
        header: ({ column }) => <DataTableColumnHeader column={column} title="Invoice date" />,
        cell: ({ row }) => <div className="whitespace-nowrap">{row.original.read_invoice_date ? formatDate(row.original.read_invoice_date) : "--"}</div>,
        meta: {
            exportHeaderName: "Invoice date",
            exportValue: (row: PorterInvoiceListRow) => (row.read_invoice_date ? formatDate(row.read_invoice_date) : ""),
        },
    },
    {
        accessorKey: "validation_status",
        size: 220,
        header: ({ column }) => <DataTableColumnHeader column={column} title="Validate result" />,
        cell: ({ row }) => (
            <div>
                <div className="font-medium">{row.original.validation_status || "--"}</div>
                {row.original.validation_message && (
                    <TruncatedText text={row.original.validation_message} className="max-w-full text-xs text-muted-foreground" />
                )}
            </div>
        ),
        meta: { exportHeaderName: "Validate result", exportValue: (row: PorterInvoiceListRow) => porterResultText(row) },
    },
    {
        accessorKey: "city",
        size: 110,
        header: ({ column }) => <DataTableColumnHeader column={column} title="City" />,
        cell: ({ row }) => <TruncatedText text={row.original.city || "--"} className="max-w-full" />,
        meta: { exportHeaderName: "City" },
    },
    {
        accessorKey: "completed_orders",
        size: 90,
        header: rightAlignedHeader<PorterInvoiceListRow>("Trips"),
        cell: ({ row }) => <div className="text-right tabular-nums">{row.original.completed_orders ?? "--"}</div>,
        meta: { exportHeaderName: "Trips", isNumeric: true },
    },
    {
        accessorKey: "invoice_total",
        size: 130,
        header: rightAlignedHeader<PorterInvoiceListRow>("Total (incl. GST)"),
        cell: ({ row }) => <MoneyCell value={row.original.invoice_total} />,
        meta: {
            exportHeaderName: "Total (incl. GST)",
            exportValue: (row: PorterInvoiceListRow) => formatForReport(row.invoice_total),
            isNumeric: true,
        },
    },
    {
        accessorKey: "import_batch",
        size: 150,
        header: ({ column }) => <DataTableColumnHeader column={column} title="Import" />,
        cell: ({ row }) => <TruncatedText text={row.original.import_batch || "--"} className="max-w-full" />,
        meta: { exportHeaderName: "Import" },
    },
    {
        accessorKey: "creation",
        size: 115,
        header: ({ column }) => <DataTableColumnHeader column={column} title="Imported on" />,
        cell: ({ row }) => <div className="whitespace-nowrap">{formatDate(row.original.creation)}</div>,
        meta: { exportHeaderName: "Imported on", exportValue: (row: PorterInvoiceListRow) => formatDate(row.creation) },
    },
    {
        id: "invoice_file",
        size: 65,
        header: "PDF",
        cell: ({ row }) => <FileLinkCell file={row.original.invoice_file} label="Open" />,
        enableSorting: false,
        meta: { exportHeaderName: "PDF", exportValue: (row: PorterInvoiceListRow) => row.invoice_file ?? "" },
    },
];
