/**
 * All Invoices -> Cashbook / Credit Card / Other expenses (#1646, #1818, GLOSSARY *Expense bills*): every Expense bill of the
 * pill, latest and history, with its Bill check and approval. Server mode: paged, filtered, sorted and searched by
 * `api/expenses/all_expense_bills.get_all_expense_bills`; the pill rides as the filter `["kind", "=", <pill>]`.
 * Read again shows on a latest Not read bill that was not rejected, for whoever may read it again (`offersReadAgain`).
 * The Details missing filter (#1816) lists the approved bills lacking their total, base or GST; Confirm opens on one
 * (the list's viewers, Admin and Accountants, are the ones who may confirm; the server checks it too).
 */
import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { DataTable } from "@/components/data-table/new-data-table";
import { canReadExpenseBillAgain } from "@/constants/roles";
import { useServerDataTable } from "@/hooks/useServerDataTable";
import { useUserData } from "@/hooks/useUserData";

import { useReadExpenseBillAgain } from "../hooks/useReadExpenseBillAgain";
import { BILL_HISTORY_OPTIONS, DETAILS_MISSING_OPTIONS } from "../utils/allInvoicesView";
import type { AllExpenseBillRow } from "../utils/allInvoicesView";
import { BILL_APPROVAL_STATUSES, BILL_CHECK_RESULTS, type ExpenseBillKind } from "../utils/expenseBillApprovalView";
import { getAllExpenseBillColumns } from "./allInvoicesColumns";
import { ConfirmBillDetailsDialog } from "./ConfirmBillDetailsDialog";

const API = "nirmaan_stack.api.expenses.all_expense_bills.get_all_expense_bills";

const SEARCHABLE_FIELDS = [
    { value: "paid_by", label: "Paid by", placeholder: "Search by who paid...", default: true },
    { value: "invoice_no", label: "Invoice No", placeholder: "Search by invoice no..." },
    { value: "expense", label: "Expense", placeholder: "Search by expense ID..." },
    { value: "project_name", label: "Project", placeholder: "Search by project..." },
    { value: "uploaded_by_name", label: "Invoice Added By", placeholder: "Search by who attached it..." },
];

// Fixed value lists, so the pre-fetched facet path, not `meta.facet`: a self-fetching facet reads a doctype, and these
// lists are a SQL query (frontend/CODING_STANDARDS § Building a table).
const FACETS = {
    bill_check: { title: "Bill check", options: BILL_CHECK_RESULTS.map((v) => ({ label: v, value: v })) },
    approval: { title: "Approval", options: BILL_APPROVAL_STATUSES.map((v) => ({ label: v, value: v })) },
    is_latest: { title: "Bill", options: BILL_HISTORY_OPTIONS },
    details_missing: { title: "Details", options: DETAILS_MISSING_OPTIONS },
};

const EXPORT_FILE_NAMES: Record<ExpenseBillKind, string> = {
    cashbook: "Cashbook_Bills",
    card: "Credit_Card_Bills",
    other: "Other_Expense_Bills",
};

interface AllExpenseBillsProps {
    kind: ExpenseBillKind;
}

export const AllExpenseBills: React.FC<AllExpenseBillsProps> = ({ kind }) => {
    const { role, user_id } = useUserData();
    const canReadAgain = canReadExpenseBillAgain(role, user_id);
    // The table's refetch exists only after the table, which takes these columns.
    const refetchRef = useRef<() => void>(() => undefined);
    const refetchList = useCallback(() => refetchRef.current(), []);
    const { onReadAgain, readingAgainBill } = useReadExpenseBillAgain(refetchList);
    // The bill Confirm is open on, by name (frontend/CODING_STANDARDS § Fetching or mutating data).
    const [confirming, setConfirming] = useState<{ bill: string; expense: string } | null>(null);
    const onConfirm = useCallback((row: AllExpenseBillRow) => setConfirming({ bill: row.name, expense: row.expense }), []);
    const onConfirmed = useCallback(() => {
        setConfirming(null);
        refetchList();
    }, [refetchList]);

    const columns = useMemo(
        () => getAllExpenseBillColumns({
            readAgain: canReadAgain ? { onReadAgain, readingAgainBill } : undefined,
            onConfirm,
        }),
        [canReadAgain, onReadAgain, readingAgainBill, onConfirm],
    );
    const additionalFilters = useMemo(() => [["kind", "=", kind]], [kind]);

    const {
        table, totalCount, isLoading, error, searchTerm, setSearchTerm, selectedSearchField, setSelectedSearchField,
        exportAllRows, isExporting, refetch,
    } = useServerDataTable<AllExpenseBillRow>({
        doctype: "Expense Bill",
        columns,
        fetchFields: [],
        searchableFields: SEARCHABLE_FIELDS,
        apiEndpoint: API,
        additionalFilters,
        urlSyncKey: `all_expense_bills_${kind}`,
        defaultSort: "creation desc",
        enableRowSelection: false,
    });
    useEffect(() => {
        refetchRef.current = refetch;
    }, [refetch]);

    return (
        <>
            <DataTable<AllExpenseBillRow>
                table={table}
                columns={columns}
                isLoading={isLoading}
                error={error}
                totalCount={totalCount}
                searchFieldOptions={SEARCHABLE_FIELDS}
                selectedSearchField={selectedSearchField}
                onSelectedSearchFieldChange={setSelectedSearchField}
                searchTerm={searchTerm}
                onSearchTermChange={setSearchTerm}
                facetFilterOptions={FACETS}
                dateFilterColumns={["payment_date", "creation"]}
                showExportButton={true}
                onExport="default"
                onExportAll={exportAllRows}
                isExporting={isExporting}
                exportFileName={EXPORT_FILE_NAMES[kind]}
                showRowSelection={false}
            />
            {confirming && (
                <ConfirmBillDetailsDialog
                    key={confirming.bill}
                    bill={confirming.bill}
                    expense={confirming.expense}
                    onClose={() => setConfirming(null)}
                    onConfirmed={onConfirmed}
                />
            )}
        </>
    );
};

export default AllExpenseBills;
