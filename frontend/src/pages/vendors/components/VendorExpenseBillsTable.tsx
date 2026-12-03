/**
 * The Vendor page's Expense Bills tab (#1824, spec #1812 story 45, GLOSSARY *Expense Vendor*): every Expense bill
 * that links the Vendor, on any pill, latest and history, with its date, Expense, total, base, GST, approval and
 * file. Server mode: `api/expenses/vendor_expense_bills.get_vendor_expense_bills`, rows as All Invoices'. Read only;
 * the vendor ledger, balances, credit and Payments tab do not read Expense bills.
 */
import type { ColumnDef } from "@tanstack/react-table";
import React, { useMemo } from "react";

import { TruncatedText } from "@/components/common/TruncatedText";
import { DataTable } from "@/components/data-table/new-data-table";
import { DataTableColumnHeader } from "@/components/data-table/data-table-column-header";
import { useServerDataTable } from "@/hooks/useServerDataTable";
import {
    FileLinkCell, InvoiceNoDateCell, MoneyCell, invoiceNoDateText, rightAlignedHeader, spendDate,
} from "@/pages/tasks/invoices/components/ExpenseBillCells";
import { type AllExpenseBillRow, approvalText } from "@/pages/tasks/invoices/utils/allInvoicesView";
import { formatForReport } from "@/utils/FormatPrice";

import { VENDOR_EXPENSE_BILLS_API } from "../data/useVendorExpenseBills";
import { type BillFigureFields, billFigures } from "../utils/vendorExpenseBills";

/** A row of the tab: All Invoices' row with the bill's own total, base and GST. */
type VendorExpenseBillRow = AllExpenseBillRow & BillFigureFields;

const SEARCHABLE_FIELDS = [
    { value: "invoice_no", label: "Invoice No", placeholder: "Search by invoice no...", default: true },
    { value: "expense", label: "Expense", placeholder: "Search by expense ID..." },
    { value: "project_name", label: "Project", placeholder: "Search by project..." },
];

const moneyText = (value: number | null) => (value === null ? "" : formatForReport(value));

const moneyColumn = (
    id: "invoice_amount" | "invoice_base_amount" | "invoice_gst_amount",
    title: string,
    pick: (figures: ReturnType<typeof billFigures>) => number | null,
): ColumnDef<VendorExpenseBillRow> => ({
    accessorKey: id,
    size: 120,
    header: rightAlignedHeader<VendorExpenseBillRow>(title),
    cell: ({ row }) => <MoneyCell value={pick(billFigures(row.original))} />,
    meta: {
        exportHeaderName: title,
        exportValue: (row: VendorExpenseBillRow) => moneyText(pick(billFigures(row))),
        isNumeric: true,
    },
});

const COLUMNS: ColumnDef<VendorExpenseBillRow>[] = [
    {
        accessorKey: "invoice_no",
        size: 150,
        header: ({ column }) => <DataTableColumnHeader column={column} title="Invoice no. / date" />,
        cell: ({ row }) => <InvoiceNoDateCell row={row.original} />,
        meta: { exportHeaderName: "Invoice no. / date", exportValue: invoiceNoDateText },
    },
    {
        accessorKey: "payment_date",
        size: 120,
        header: ({ column }) => <DataTableColumnHeader column={column} title="Spend date" />,
        cell: ({ row }) => <div className="whitespace-nowrap">{spendDate(row.original.payment_date)}</div>,
        meta: { exportHeaderName: "Spend date", exportValue: (row: VendorExpenseBillRow) => spendDate(row.payment_date) },
    },
    {
        accessorKey: "expense",
        size: 140,
        header: ({ column }) => <DataTableColumnHeader column={column} title="Expense" />,
        cell: ({ row }) => <TruncatedText text={row.original.expense} className="max-w-full" />,
        meta: { exportHeaderName: "Expense" },
    },
    moneyColumn("invoice_amount", "Total", (f) => f.total),
    moneyColumn("invoice_base_amount", "Base", (f) => f.base),
    moneyColumn("invoice_gst_amount", "GST", (f) => f.gst),
    {
        accessorKey: "approval",
        size: 150,
        header: ({ column }) => <DataTableColumnHeader column={column} title="Status" />,
        cell: ({ row }) => (
            <div>
                <div className="font-medium">{row.original.approval}</div>
                {!row.original.is_latest && <div className="text-xs text-muted-foreground">Replaced</div>}
            </div>
        ),
        enableSorting: false,
        meta: {
            exportHeaderName: "Status",
            exportValue: (row: VendorExpenseBillRow) => `${approvalText(row)}${row.is_latest ? "" : " (Replaced)"}`,
        },
    },
    {
        accessorKey: "project_name",
        size: 140,
        header: ({ column }) => <DataTableColumnHeader column={column} title="Project" />,
        cell: ({ row }) => <TruncatedText text={row.original.project_name || row.original.project || ""} className="max-w-full" />,
        enableSorting: false,
        meta: { exportHeaderName: "Project", exportValue: (row: VendorExpenseBillRow) => row.project_name || row.project || "" },
    },
    {
        id: "bill_file",
        size: 80,
        header: "File",
        cell: ({ row }) => <FileLinkCell file={row.original.bill_file} />,
        enableSorting: false,
        meta: { excludeFromExport: true },
    },
];

interface VendorExpenseBillsTableProps {
    vendorId: string;
    vendorName: string;
}

export const VendorExpenseBillsTable: React.FC<VendorExpenseBillsTableProps> = ({ vendorId, vendorName }) => {
    const additionalFilters = useMemo(() => [["vendor", "=", vendorId]], [vendorId]);
    const {
        table, totalCount, isLoading, error, searchTerm, setSearchTerm, selectedSearchField, setSelectedSearchField,
        exportAllRows, isExporting,
    } = useServerDataTable<VendorExpenseBillRow>({
        doctype: "Expense Bill",
        columns: COLUMNS,
        fetchFields: [],
        searchableFields: SEARCHABLE_FIELDS,
        apiEndpoint: VENDOR_EXPENSE_BILLS_API,
        additionalFilters,
        urlSyncKey: `vendor_expense_bills_${vendorId}`,
        defaultSort: "creation desc",
        enableRowSelection: false,
    });

    return (
        <DataTable<VendorExpenseBillRow>
            table={table}
            columns={COLUMNS}
            isLoading={isLoading}
            error={error}
            totalCount={totalCount}
            searchFieldOptions={SEARCHABLE_FIELDS}
            selectedSearchField={selectedSearchField}
            onSelectedSearchFieldChange={setSelectedSearchField}
            searchTerm={searchTerm}
            onSearchTermChange={setSearchTerm}
            dateFilterColumns={["payment_date"]}
            showExportButton={true}
            onExport="default"
            onExportAll={exportAllRows}
            isExporting={isExporting}
            exportFileName={`${vendorName}_Expense_Bills`}
            showRowSelection={false}
        />
    );
};

export default VendorExpenseBillsTable;
