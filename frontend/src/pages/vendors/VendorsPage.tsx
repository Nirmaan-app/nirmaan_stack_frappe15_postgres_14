import { useCallback, useMemo } from "react";
import { ColumnDef, Row } from "@tanstack/react-table";
import { Link, useSearchParams } from "react-router-dom";
import { cn } from "@/lib/utils";
import { isExpenseVendor, VENDOR_COUNT_SPECS, vendorCountSplit } from "@/utils/vendorTypes";
import { useCounts } from "@/hooks/useCounts";

import { DataTable } from "@/components/data-table/new-data-table";
import { DataTableColumnHeader } from "@/components/data-table/data-table-column-header";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  HoverCard,
  HoverCardContent,
  HoverCardTrigger,
} from "@/components/ui/hover-card";
import { Ellipsis } from "lucide-react";
import { toast } from "@/components/ui/use-toast";
import { exportToCsv } from "@/utils/exportToCsv";

import { useServerDataTable } from "@/hooks/useServerDataTable";
import { FacetDeclaration } from "@/components/data-table/facetConfig";
import { useVendorHoldVendors } from "@/hooks/useVendorHoldVendors";
import { VENDOR_LIST_API } from "@/components/payees/vendorPayeeAccount";
import { formatDate } from "@/utils/FormatDate";
import { useUsersList } from "@/pages/ProcurementRequests/ApproveNewPR/hooks/useUsersList";
import { accountNumberCsvCell } from "@/utils/payees/payeeForm";
import { VENDOR_HOLD_ROW_CLASSES } from "@/utils/vendorHoldRowStyles";

import {
  type VendorListRow,
  VENDOR_DOCTYPE,
  VENDOR_LIST_FIELDS_TO_FETCH,
  VENDOR_SEARCHABLE_FIELDS,
  VENDOR_DATE_COLUMNS,
  VENDOR_HIDDEN_COLUMNS,
} from "./vendors.constants";
import {
  PO_WO_TYPE_OPTIONS,
  VENDOR_LIST_TABS,
  VIEW_PARAM,
  type VendorListTab,
  type VendorsView,
  vendorsViewFromParam,
} from "./utils/vendorListTabs";
import { VendorsOverallSummaryCard } from "./components/VendorsOverallSummaryCard";
import { vendorKeys } from "./data/useVendorQueries";
import { UnlinkedExpenseVendorsTable } from "./components/UnlinkedExpenseVendorsTable";
import { canActionInvoiceApprovals } from "@/constants/roles";
import { useUserData } from "@/hooks/useUserData";

/** The PO/WO tab's Type filter: a fixed list of the order vendor types (no counts), never Expense Vendor. */
const PO_WO_TYPE_FILTER = {
  vendor_type: {
    title: "Vendor Type",
    options: PO_WO_TYPE_OPTIONS,
  },
};

/** One of the Vendors page's two lists (`VENDOR_LIST_TABS`): the same table, scoped to its vendor types. */
function VendorsList({ tab, total, totalLoading, totalError }: {
  tab: VendorListTab;
  /** The tab's total (the same count its button shows), for the card above the table. */
  total: number | undefined;
  totalLoading: boolean;
  totalError: unknown;
}) {
  const tabConfig = VENDOR_LIST_TABS[tab];
  // --- Data fetching handled by hooks ---
  const { onHoldVendorIds } = useVendorHoldVendors();
  const { data: userList } = useUsersList();

  const getRowClassName = useCallback((row: Row<VendorListRow>) => {
    if (onHoldVendorIds.has(row.original.name)) return VENDOR_HOLD_ROW_CLASSES;
    return undefined;
  }, [onHoldVendorIds]);

  const allColumns = useMemo<ColumnDef<VendorListRow>[]>(
    () => [
      {
        accessorKey: "name",
        header: ({ column }) => (
          <DataTableColumnHeader column={column} title="Vendor ID" />
        ),
        cell: ({ row }) => {
          const vendor = row.original;
          const typePrefix =
            vendor.vendor_type === "Material"
              ? "M"
              : vendor.vendor_type === "Service"
              ? "S"
              : vendor.vendor_type === "Material & Service"
              ? "MS"
              : isExpenseVendor(vendor.vendor_type)
              ? "E"
              : "V";
          return (
            <Link
              className="text-blue-600 hover:underline font-medium whitespace-nowrap"
              to={`/vendors/${vendor.name}`}
            >
              {typePrefix}-{vendor.name.slice(-4)}
            </Link>
          );
        },
        size: 120,
        meta: { columnLabel: "Vendor ID", exportHeaderName: "Vendor ID" },
      },
      {
        accessorKey: "vendor_name",
        header: ({ column }) => (
          <DataTableColumnHeader column={column} title="Vendor Name" />
        ),
        cell: ({ row }) => (
          <Link
            className="hover:underline font-medium whitespace-normal leading-tight block"
            to={`/vendors/${row.original.name}`}
          >
            {row.getValue("vendor_name")}
          </Link>
        ),
        size: 250,
        meta: { columnLabel: "Vendor Name", exportHeaderName: "Vendor Name" },
      },
      {
        accessorKey: "vendor_nickname",
        header: ({ column }) => (
          <DataTableColumnHeader column={column} title="Nickname" />
        ),
        cell: ({ row }) => (
          <span className="font-medium text-primary/80">
            {row.getValue("vendor_nickname") || "--"}
          </span>
        ),
        size: 150,
        meta: {
          exportHeaderName: "Nickname",
          exportValue: (row: VendorListRow) => row.vendor_nickname,
        },
      },
      {
        // Read from the GSTIN by the server on every save (services/vendor_code.py); blank with no GSTIN.
        accessorKey: "vendor_code",
        header: ({ column }) => (
          <DataTableColumnHeader column={column} title="Vendor Code" />
        ),
        cell: ({ row }) => (
          <span className="font-medium text-sm whitespace-nowrap">
            {row.original.vendor_code || "--"}
          </span>
        ),
        size: 140,
        enableSorting: false,
        meta: {
          exportHeaderName: "Vendor Code",
          exportValue: (row: VendorListRow) => row.vendor_code,
        },
      },
      {
        accessorKey: "vendor_type",
        header: ({ column }) => (
          <DataTableColumnHeader column={column} title="Type" />
        ),
        cell: ({ row }) => {
          const vendorType = row.getValue("vendor_type") as string;
          // An Expense Vendor (made from a bill's GSTIN, spec #1812) wears its own badge.
          return isExpenseVendor(vendorType) ? (
            <Badge variant="outline" className="border-amber-300 bg-amber-50 text-amber-800">{vendorType}</Badge>
          ) : (
            <Badge variant="outline">{vendorType}</Badge>
          );
        },
        size: 180,
        enableColumnFilter: true,
        // No self-fetching facet here: that query drops every filter on vendor_type, the PO/WO tab's own scope
        // among them, so it would offer Expense Vendor. The tab passes a fixed list instead (`typeFilterOptions`).
        meta: { columnLabel: "Vendor Type", exportHeaderName: "Type" },
      },
      {
        accessorKey: "vendor_status",
        header: ({ column }) => (
          <DataTableColumnHeader column={column} title="Status" />
        ),
        cell: ({ row }) => {
          const status = row.getValue("vendor_status") as string;
          const isOnHold = status === "On-Hold";
          return (
            <Badge
              variant="outline"
              className={cn(
                "text-xs font-medium",
                isOnHold
                  ? "bg-amber-50 text-amber-700 border-amber-300"
                  : "bg-green-50 text-green-700 border-green-300"
              )}
            >
              {status || "Active"}
            </Badge>
          );
        },
        size: 120,
        enableColumnFilter: true,
        meta: {
          columnLabel: "Status",
          exportHeaderName: "Status",
          facet: {
            field: "vendor_status",
            title: "Status",
          } satisfies FacetDeclaration,
        },
      },
      {
        accessorKey: "vendor_category",
        header: ({ column }) => (
          <DataTableColumnHeader column={column} title="Categories" />
        ),
        cell: ({ row }) => {
          const categories = row.original.vendor_category?.categories || [];
          if (categories.length === 0)
            return <span className="text-xs text-muted-foreground">N/A</span>;
          const displayCategories = categories.slice(0, 2);
          const remainingCount = categories.length - displayCategories.length;
          return (
            <div className="flex flex-wrap gap-1 items-center">
              {displayCategories.map((cat) => (
                <Badge key={cat} variant="secondary" className="text-xs">
                  {cat}
                </Badge>
              ))}
              {remainingCount > 0 && (
                <HoverCard>
                  <HoverCardTrigger asChild>
                    <Button variant="ghost" size="icon" className="h-6 w-6 p-0">
                      <Ellipsis className="h-4 w-4" />
                    </Button>
                  </HoverCardTrigger>
                  <HoverCardContent className="w-auto max-w-xs p-2">
                    <div className="flex flex-wrap gap-1">
                      {categories.slice(2).map((cat) => (
                        <Badge
                          key={cat}
                          variant="secondary"
                          className="text-xs"
                        >
                          {cat}
                        </Badge>
                      ))}
                    </div>
                  </HoverCardContent>
                </HoverCard>
              )}
            </div>
          );
        },
        size: 250,
        enableSorting: false,
        enableColumnFilter: true,
        meta: {
          // JSON field: the backend lists the names inside `categories` and filters
          // vendors holding ANY ticked one (data_table/facets.py + utils.py).
          // "N/A" = vendors with no categories (same label the cell shows).
          facet: {
            field: "vendor_category",
            title: "Category",
            includeBlankBucket: true,
            blankLabel: "N/A",
          } satisfies FacetDeclaration,
          exportHeaderName: "Categories",
          exportValue: (row: VendorListRow) =>
            row.vendor_category?.categories?.join(", ") || "",
        },
      },
      {
        // Keyed on `vendor_state`, not `vendor_address`, so the State facet below
        // actually filters: `convertTanstackFiltersToFrappe` builds the Frappe filter
        // from the COLUMN ID, never from `meta.facet.field`. Filtering on
        // `vendor_address` (a Link to the Address doctype) would match nothing.
        // A separate State column was the alternative, but it would only repeat what
        // this column already shows — and hidden columns render no header, so a facet
        // on one would be invisible until toggled on.
        id: "vendor_state",
        // accessorFn (not just `id`) so the column also shows up in the
        // "Toggle columns" menu — without it TanStack has no accessor and the
        // menu skips it, leaving Address as the one column that can't be hidden.
        accessorFn: (row: VendorListRow) =>
          [row.vendor_city, row.vendor_state].filter(Boolean).join(", "),
        header: ({ column }) => (
          <DataTableColumnHeader column={column} title="Address" />
        ),
        cell: ({ row }) => {
          const { vendor_city, vendor_state } = row.original;
          if (!vendor_city && !vendor_state)
            return <span className="text-xs text-muted-foreground">N/A</span>;
          return (
            <div className="font-medium text-sm">{`${vendor_city || ""}${
              vendor_city && vendor_state ? ", " : ""
            }${vendor_state || ""}`}</div>
          );
        },
        size: 200,
        enableSorting: false,
        enableColumnFilter: true,
        meta: {
          columnLabel: "Address",
          // The cell is DERIVED from vendor_city + vendor_state; with no accessorKey
          // and no exportValue the CSV column came out empty on every row.
          exportHeaderName: "Address",
          exportValue: (row: VendorListRow) =>
            [row.vendor_city, row.vendor_state].filter(Boolean).join(", "),
          facet: {
            field: "vendor_state",
            title: "State",
          } satisfies FacetDeclaration,
        },
      },
      {
        accessorKey: "creation",
        header: ({ column }) => (
          <DataTableColumnHeader column={column} title="Created On" />
        ),
        cell: ({ row }) => (
          <div className="font-medium whitespace-nowrap">
            {formatDate(row.getValue("creation"))}
          </div>
        ),
        size: 120,
        meta: { columnLabel: "Created On", exportHeaderName: "Created On" },
      },
      {
        accessorKey: "owner",
        header: ({ column }) => (
          <DataTableColumnHeader column={column} title="Created By" />
        ),
        cell: ({ row }) => {
          const ownerUser = userList?.find((entry) => row.original.owner === entry.name);
          return <div className="font-medium truncate">{ownerUser?.full_name || row.original.owner || "--"}</div>;
        },
        size: 160,
        enableColumnFilter: true,
        meta: {
          facet: { field: "owner", title: "Created By" } satisfies FacetDeclaration,
          exportHeaderName: "Created By",
          exportValue: (row: VendorListRow) => {
            const ownerUser = userList?.find((entry) => row.owner === entry.name);
            return ownerUser?.full_name || row.owner || "--";
          },
        },
      },
      // --- Optional columns: hidden by default, opt-in via the "Toggle columns" menu.
      // Whatever is visible here is exactly what the CSV export contains.
      {
        accessorKey: "payee_account_name",
        header: ({ column }) => (
          <DataTableColumnHeader column={column} title="Account Holder Name" />
        ),
        cell: ({ row }) => (
          <div className="font-medium text-sm whitespace-normal leading-tight">
            {row.original.payee_account_name || "--"}
          </div>
        ),
        size: 220,
        enableSorting: false,
        meta: { exportHeaderName: "Account Holder Name" },
      },
      {
        accessorKey: "payee_account_number",
        header: ({ column }) => (
          <DataTableColumnHeader column={column} title="Account Number" />
        ),
        cell: ({ row }) => (
          <div className="font-medium text-sm whitespace-nowrap">
            {row.original.payee_account_number || "--"}
          </div>
        ),
        size: 180,
        enableSorting: false,
        meta: {
          exportHeaderName: "Account Number",
          exportValue: (row: VendorListRow) => accountNumberCsvCell(row.payee_account_number),
        },
      },
      {
        accessorKey: "payee_ifsc",
        header: ({ column }) => (
          <DataTableColumnHeader column={column} title="IFSC Code" />
        ),
        cell: ({ row }) => (
          <div className="font-medium text-sm whitespace-nowrap">
            {row.original.payee_ifsc || "--"}
          </div>
        ),
        size: 140,
        enableSorting: false,
        meta: { exportHeaderName: "IFSC Code" },
      },
      {
        accessorKey: "payee_bank_name",
        header: ({ column }) => (
          <DataTableColumnHeader column={column} title="Bank Name" />
        ),
        cell: ({ row }) => (
          <div className="font-medium text-sm whitespace-normal leading-tight">
            {row.original.payee_bank_name || "--"}
          </div>
        ),
        size: 220,
        enableSorting: false,
        meta: { exportHeaderName: "Bank Name" },
      },
      {
        accessorKey: "payee_bank_branch",
        header: ({ column }) => (
          <DataTableColumnHeader column={column} title="Branch" />
        ),
        cell: ({ row }) => (
          <div className="font-medium text-sm whitespace-normal leading-tight">
            {row.original.payee_bank_branch || "--"}
          </div>
        ),
        size: 200,
        enableSorting: false,
        meta: { exportHeaderName: "Branch" },
      },
      {
        accessorKey: "vendor_gst",
        header: ({ column }) => (
          <DataTableColumnHeader column={column} title="GST Number" />
        ),
        cell: ({ row }) => (
          <div className="font-medium text-sm whitespace-nowrap">
            {row.original.vendor_gst || "--"}
          </div>
        ),
        size: 180,
        enableSorting: false,
        meta: { exportHeaderName: "GST Number" },
      },
      {
        accessorKey: "vendor_pan",
        header: ({ column }) => (
          <DataTableColumnHeader column={column} title="PAN Number" />
        ),
        cell: ({ row }) => (
          <div className="font-medium text-sm whitespace-nowrap">
            {row.original.vendor_pan || "--"}
          </div>
        ),
        size: 140,
        enableSorting: false,
        meta: { exportHeaderName: "PAN Number" },
      },
      {
        accessorKey: "tds_deduction_percentage",
        header: ({ column }) => (
          <DataTableColumnHeader column={column} title="TDS %" />
        ),
        cell: ({ row }) => (
          <div className="font-medium text-sm whitespace-nowrap">
            {/* `!= null` (not a truthiness test) so a deliberate 0% renders as
                "0%" rather than falling through to "--". */}
            {row.original.tds_deduction_percentage != null
              ? `${row.original.tds_deduction_percentage}%`
              : "--"}
          </div>
        ),
        size: 110,
        enableSorting: false,
        meta: { exportHeaderName: "TDS Deduction %" },
      },
      {
        accessorKey: "vendor_contact_person_name",
        header: ({ column }) => (
          <DataTableColumnHeader column={column} title="Contact Person" />
        ),
        cell: ({ row }) => (
          <div className="font-medium text-sm whitespace-normal leading-tight">
            {row.original.vendor_contact_person_name || "--"}
          </div>
        ),
        size: 200,
        enableSorting: false,
        meta: { exportHeaderName: "Contact Person" },
      },
      {
        accessorKey: "vendor_mobile",
        header: ({ column }) => (
          <DataTableColumnHeader column={column} title="Contact Number" />
        ),
        cell: ({ row }) => (
          <div className="font-medium text-sm whitespace-nowrap">
            {row.original.vendor_mobile || "--"}
          </div>
        ),
        size: 150,
        enableSorting: false,
        meta: { exportHeaderName: "Contact Number" },
      },
    ],
    [userList]
  );

  // Every Expense Vendor has the same Type, so its tab drops the column (and its facet).
  const columns = useMemo(
    () =>
      tab === "expense"
        ? allColumns.filter((col) => (col as { accessorKey?: string }).accessorKey !== "vendor_type")
        : allColumns,
    [allColumns, tab]
  );

  // The facet counts see only this tab's vendors, like the rows.
  const facetOverrides = useMemo(
    () =>
      Object.fromEntries(
        ["vendor_status", "vendor_category", "vendor_state", "owner"].map((id) => [
          id,
          { additionalFilters: tabConfig.filters },
        ])
      ),
    [tabConfig]
  );

  const {
    table,
    totalCount,
    isLoading: tableIsLoading,
    error: tableError,
    exportAllRows,
    isExporting,
    searchTerm,
    setSearchTerm,
    selectedSearchField,
    setSelectedSearchField,
  } = useServerDataTable<VendorListRow>({
    doctype: VENDOR_DOCTYPE,
    // Each row arrives with its Payee's bank columns (`payee_account_number`, …).
    apiEndpoint: VENDOR_LIST_API,
    columns: columns,
    fetchFields: VENDOR_LIST_FIELDS_TO_FETCH as string[],
    searchableFields: VENDOR_SEARCHABLE_FIELDS,
    defaultSort: "creation desc",
    additionalFilters: tabConfig.filters,
    urlSyncKey: tabConfig.urlSyncKey,
    enableRowSelection: false,
    // No server cache: it keeps a page for 5 minutes and nothing clears it, so a vendor just
    // created (or a Payee just changed) was missing from the list until it expired (#1420 walk C8).
    initialState: { columnVisibility: VENDOR_HIDDEN_COLUMNS },
  });

  const exportFileName = tabConfig.exportFileName;

  // Export mirrors the "Toggle columns" menu: only the columns visible right now
  // land in the CSV. The shared default export handler ignores visibility, so this
  // page supplies its own.
  const handleExport = useCallback(async () => {
    try {
      const visibleIds = new Set(
        table.getVisibleLeafColumns().map((col) => col.id)
      );
      const exportableColumns = columns.filter((col) => {
        const id = (col as { id?: string; accessorKey?: string }).id ??
          (col as { accessorKey?: string }).accessorKey;
        return !!id && visibleIds.has(id);
      });

      if (exportableColumns.length === 0) {
        toast({
          title: "Export",
          description: "No columns are visible to export.",
        });
        return;
      }

      if (totalCount > 5000) {
        const confirmed = window.confirm(
          `This will export ${totalCount.toLocaleString()} rows. This may take a moment. Continue?`
        );
        if (!confirmed) return;
      }

      const rowsToExport = await exportAllRows();
      if (!rowsToExport || rowsToExport.length === 0) {
        toast({ title: "Export", description: "No data to export." });
        return;
      }

      exportToCsv(exportFileName, rowsToExport, exportableColumns);
      toast({
        title: "Export Successful",
        description: `${rowsToExport.length} rows exported.`,
        variant: "success",
      });
    } catch (error) {
      console.error("Vendor export failed:", error);
      toast({
        title: "Export Error",
        description: "Could not generate CSV file.",
        variant: "destructive",
      });
    }
  }, [table, columns, exportAllRows, totalCount, exportFileName]);

  return (
    <div
      className={cn(
        "flex flex-col gap-2 overflow-hidden",
        totalCount > 10
          ? "h-[calc(100vh-80px)]"
          : totalCount > 0
          ? "h-auto"
          : ""
      )}
    >
      <VendorsOverallSummaryCard
        title={`Total ${tabConfig.label}`}
        count={total}
        isLoading={totalLoading}
        error={totalError}
      />

      <DataTable<VendorListRow>
        table={table}
        columns={columns}
        isLoading={tableIsLoading}
        error={tableError as Error}
        totalCount={totalCount}
        searchFieldOptions={VENDOR_SEARCHABLE_FIELDS}
        selectedSearchField={selectedSearchField}
        onSelectedSearchFieldChange={setSelectedSearchField}
        searchTerm={searchTerm}
        onSearchTermChange={setSearchTerm}
        facetDoctype={VENDOR_DOCTYPE}
        facetOverrides={facetOverrides}
        facetFilterOptions={tab === "po_wo" ? PO_WO_TYPE_FILTER : undefined}
        dateFilterColumns={VENDOR_DATE_COLUMNS}
        showExportButton={true}
        onExport={handleExport}
        isExporting={isExporting}
        exportFileName={exportFileName}
        showRowSelection={false}
        getRowClassName={getRowClassName}
      />
    </div>
  );
}

/**
 * The Vendors page: "PO/WO Vendors" and "Expense Vendors" for everyone who opens it (owner, 2026-12-05).
 * Whoever may list Expense bills (Admin, Accountants) also gets "Expense Vendors to clean up"
 * (#1824, spec #1812 story 39): the Expense Vendors no bill or Porter Invoice links, for a person to remove.
 * The open tab is kept in `?tab=`, so a refresh or Back stays on it.
 */
export default function VendorsPage() {
  const { role, user_id } = useUserData();
  const canSeeCleanup = role !== "Loading" && canActionInvoiceApprovals(role, user_id);
  const [searchParams, setSearchParams] = useSearchParams();
  const shown = vendorsViewFromParam(searchParams.get("tab"), canSeeCleanup);

  const setView = useCallback(
    (view: VendorsView) => {
      setSearchParams(
        (prev) => {
          const next = new URLSearchParams(prev);
          if (view === "po_wo") next.delete("tab");
          else next.set("tab", VIEW_PARAM[view]);
          return next;
        },
        { replace: true }
      );
    },
    [setSearchParams]
  );

  // One count request for the tab buttons and the tab's card; Add Vendor refreshes it (`vendorKeys.listCounts`).
  const { data: countsData, isLoading: countsLoading, error: countsError } = useCounts(VENDOR_COUNT_SPECS, vendorKeys.listCounts());
  const split = vendorCountSplit(countsData?.message);
  const tabCount: Partial<Record<VendorsView, number>> = split ? { po_wo: split.ordinary, expense: split.expense } : {};

  const options: { value: VendorsView; label: string }[] = [
    { value: "po_wo", label: VENDOR_LIST_TABS.po_wo.label },
    { value: "expense", label: VENDOR_LIST_TABS.expense.label },
    ...(canSeeCleanup ? [{ value: "cleanup" as const, label: "Expense Vendors to clean up" }] : []),
  ];

  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap gap-1.5" role="group" aria-label="Vendors view">
        {options.map((option) => (
          <button
            key={option.value}
            type="button"
            aria-pressed={shown === option.value}
            onClick={() => setView(option.value)}
            className={cn(
              "px-2.5 sm:px-3 py-1 sm:py-1.5 text-xs sm:text-sm rounded transition-colors flex items-center gap-1.5 whitespace-nowrap",
              shown === option.value ? "bg-sky-500 text-white" : "bg-gray-100 text-gray-700 hover:bg-gray-200"
            )}
          >
            {option.label}
            {/* The count beside the label, as on the Work Orders tabs (ServiceRequestsTabs). */}
            {typeof tabCount[option.value] === "number" && (
              <span className={cn("text-xs font-bold", shown === option.value ? "opacity-90" : "opacity-70")}>
                {tabCount[option.value]}
              </span>
            )}
          </button>
        ))}
      </div>
      {/* `key`: each tab is its own table, with its own search, filters and page. */}
      {shown === "cleanup" ? <UnlinkedExpenseVendorsTable /> : (
        <VendorsList
          key={shown}
          tab={shown}
          total={tabCount[shown]}
          totalLoading={countsLoading}
          totalError={countsError}
        />
      )}
    </div>
  );
}
