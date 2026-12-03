/**
 * Vendors -> Expense Vendors to clean up (#1824, spec #1812 story 39, GLOSSARY *Expense Vendor*): the Expense Vendors
 * that no Expense bill and no Porter Invoice links, as a re-match leaves one behind. Listed for a person to remove;
 * the app deletes no Vendor, and each row opens its Vendor page. Server mode:
 * `api/expenses/vendor_expense_bills.get_unlinked_expense_vendors`.
 */
import type { ColumnDef } from "@tanstack/react-table";
import React from "react";
import { Link } from "react-router-dom";

import { DataTable } from "@/components/data-table/new-data-table";
import { DataTableColumnHeader } from "@/components/data-table/data-table-column-header";
import { useServerDataTable } from "@/hooks/useServerDataTable";
import { formatDate } from "@/utils/FormatDate";

import { UNLINKED_EXPENSE_VENDORS_API } from "../data/useVendorExpenseBills";

interface UnlinkedExpenseVendorRow {
    name: string;
    vendor_name: string;
    vendor_gst: string | null;
    creation: string;
}

const SEARCHABLE_FIELDS = [
    { value: "vendor_name", label: "Vendor Name", placeholder: "Search by name...", default: true },
    { value: "vendor_gst", label: "GST No.", placeholder: "Search by GST No...." },
    { value: "name", label: "Vendor ID", placeholder: "Search by ID..." },
];

const COLUMNS: ColumnDef<UnlinkedExpenseVendorRow>[] = [
    {
        accessorKey: "name",
        size: 170,
        header: ({ column }) => <DataTableColumnHeader column={column} title="Vendor ID" />,
        cell: ({ row }) => (
            <Link className="text-blue-600 hover:underline font-medium whitespace-nowrap" to={`/vendors/${row.original.name}`}>
                {row.original.name}
            </Link>
        ),
        meta: { exportHeaderName: "Vendor ID" },
    },
    {
        accessorKey: "vendor_name",
        size: 260,
        header: ({ column }) => <DataTableColumnHeader column={column} title="Vendor Name" />,
        cell: ({ row }) => (
            <Link className="hover:underline font-medium whitespace-normal leading-tight block" to={`/vendors/${row.original.name}`}>
                {row.original.vendor_name}
            </Link>
        ),
        meta: { exportHeaderName: "Vendor Name" },
    },
    {
        accessorKey: "vendor_gst",
        size: 180,
        header: ({ column }) => <DataTableColumnHeader column={column} title="GST Number" />,
        cell: ({ row }) => <div className="font-medium text-sm whitespace-nowrap">{row.original.vendor_gst || "--"}</div>,
        meta: { exportHeaderName: "GST Number" },
    },
    {
        accessorKey: "creation",
        size: 130,
        header: ({ column }) => <DataTableColumnHeader column={column} title="Created On" />,
        cell: ({ row }) => <div className="font-medium whitespace-nowrap">{formatDate(row.original.creation)}</div>,
        meta: { exportHeaderName: "Created On", exportValue: (row: UnlinkedExpenseVendorRow) => formatDate(row.creation) },
    },
];

export const UnlinkedExpenseVendorsTable: React.FC = () => {
    const {
        table, totalCount, isLoading, error, searchTerm, setSearchTerm, selectedSearchField, setSelectedSearchField,
        exportAllRows, isExporting,
    } = useServerDataTable<UnlinkedExpenseVendorRow>({
        doctype: "Vendors",
        columns: COLUMNS,
        fetchFields: [],
        searchableFields: SEARCHABLE_FIELDS,
        apiEndpoint: UNLINKED_EXPENSE_VENDORS_API,
        urlSyncKey: "unlinked_expense_vendors",
        defaultSort: "creation desc",
        enableRowSelection: false,
    });

    return (
        <div className="flex flex-col gap-2">
            <p className="text-sm text-muted-foreground">
                Expense Vendors that no Expense bill and no Porter Invoice links any more (left behind when a bill was
                matched to another Vendor). Open one to check it before removing it; the app removes none.
            </p>
            <DataTable<UnlinkedExpenseVendorRow>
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
                dateFilterColumns={["creation"]}
                showExportButton={true}
                onExport="default"
                onExportAll={exportAllRows}
                isExporting={isExporting}
                exportFileName="Expense_Vendors_To_Clean_Up"
                showRowSelection={false}
            />
        </div>
    );
};

export default UnlinkedExpenseVendorsTable;
