/** Audit View: the rows table (client mode of the shared data table). */
import { useEffect, useMemo, useRef } from "react";
import type { FilterFn, Row } from "@tanstack/react-table";

import { DataTable, SearchFieldOption } from "@/components/data-table/new-data-table";
import { fuzzyFilter } from "@/components/data-table/data-table-models";
import { useServerDataTable } from "@/hooks/useServerDataTable";

import { getAuditViewColumns } from "../columns/auditViewColumns";
import { AUDIT_BLANK_FACETS, AUDIT_TAB_META, AuditTab, AuditTableRow, auditFacetOptions, auditFilterBadges, auditIdMatches, auditKeepPickedOptions } from "../../utils/auditView";

const SEARCH_FIELDS: SearchFieldOption[] = [
  { value: "id", label: "ID", placeholder: "Search by ID, invoice no., project, vendor, vendor code...", default: true },
];

/** The shared search over every column, plus the row's record name: Against shows an expense's description, so its
 *  name (e.g. qs21qubbrb) is in no column (`auditIdMatches`). */
const auditSearch: FilterFn<AuditTableRow> = (row, columnId, value, addMeta) =>
  fuzzyFilter(row, columnId, value, addMeta) || auditIdMatches(row.original.id, value);

// ---------------------------------------------------------------------------------------------
// The table (client-side, the SRReports / outflow wiring). Keyed by tab by its parent, so a switch starts on a
// fresh table with that tab's own URL-synced filters.
// ---------------------------------------------------------------------------------------------

interface AuditViewTableProps {
  tab: AuditTab;
  rows: AuditTableRow[];
  /** Called with the rows the table shows after its filters and search (all pages), and one badge per active filter
   *  and the search, whenever they change: the summary cards above are worked out from them (owner 2026-12-02). */
  onShownRowsChange?: (rows: AuditTableRow[], filterBadges: string[]) => void;
}

/** Each filtered column's name on its badge above the cards (the same titles as the filters themselves). */
const FILTER_TITLES: Record<string, string> = {
  report_type: "Report Type", against: "Type", project: "Project", vendor_code: "Vendor Code", vendor: "Vendor",
  vendor_gst: "Vendor GST",
  vendor_pan: "Vendor PAN", billing_gst: "Nirmaan Billing GST",
};

/** No faceted rows (a column this tab does not have): one shared empty list, so the memo below stays stable. */
const EMPTY_ROWS: Row<AuditTableRow>[] = [];

/** Typical row height (names clamp to 2 lines): the row virtualizer's estimate, so the scrollbar tracks the rows. */
const AUDIT_ROW_HEIGHT = 57;

export function AuditViewTable({ tab, rows, onShownRowsChange }: AuditViewTableProps) {
  const columns = useMemo(() => getAuditViewColumns(tab), [tab]);

  const {
    table,
    isLoading,
    error,
    searchTerm,
    setSearchTerm,
    selectedSearchField,
    setSelectedSearchField,
    exportAllRows,
    isExporting,
  } = useServerDataTable<AuditTableRow>({
    doctype: `AuditViewClientVirtual_${tab}`,
    columns,
    fetchFields: [],
    searchableFields: SEARCH_FIELDS,
    clientData: rows,
    clientTotalCount: rows.length,
    urlSyncKey: `audit_view_${tab}`,
    initialState: { sorting: [{ id: "date", desc: false }] },
    enableRowSelection: false,
  });

  // TanStack resets the page index by queueing a React state update from INSIDE its row-model calculation.
  // This table renders in the deferred (background) tab render, so that update could land before the
  // table mounted ("Can't perform a React state update on a component that hasn't mounted yet"). The
  // auto-reset is off (set before any row model is read below, and kept: useReactTable merges its options
  // over these) and the page is reset after mount instead: on a search or sort change here; the hook
  // already resets it on a column-filter change; a tab or date change remounts the table.
  table.setOptions((prev) => (prev.autoResetPageIndex === false ? prev : { ...prev, autoResetPageIndex: false }));
  // The hook passes `fuzzyFilter` on every render, so the record-name search is set back here, before any row
  // model below is read.
  table.setOptions((prev) => (prev.globalFilterFn === auditSearch ? prev : { ...prev, globalFilterFn: auditSearch }));
  const { sorting } = table.getState();
  const isFirstRun = useRef(true);
  useEffect(() => {
    if (isFirstRun.current) {
      isFirstRun.current = false; // keep the page restored from the URL on mount
      return;
    }
    table.setPageIndex(0);
  }, [searchTerm, sorting, table]);

  // The page count follows the FILTERED rows: useServerDataTable sets it from the unfiltered count on
  // every render, so it is set again here, in render, before the pager reads it (as outflowReportTable does).
  const filteredRowModelRows = table.getFilteredRowModel().rows;
  const filteredRowCount = filteredRowModelRows.length;
  // Hand the shown rows (and what filters them) up to the summary cards. TanStack memoizes the filtered rows, so this
  // runs only when a filter, the search or the data changes (never on a page or sort change). Never `table` as a
  // dependency. The badges are joined into one string so an equal list never re-runs the effect.
  const { columnFilters: activeFilters } = table.getState();
  const badgeKey = auditFilterBadges(activeFilters, FILTER_TITLES, searchTerm).join("\u0000");
  useEffect(() => {
    onShownRowsChange?.(filteredRowModelRows.map((r) => r.original), badgeKey ? badgeKey.split("\u0000") : []);
  }, [filteredRowModelRows, badgeKey, onShownRowsChange]);
  const { pageSize } = table.getState().pagination;
  const pageCount = pageSize > 0 ? Math.ceil(filteredRowCount / pageSize) : 1;
  if (table.getPageCount() !== pageCount) {
    table.setOptions((prev) => ({ ...prev, pageCount }));
  }

  // Each filter lists the values (and counts) of the rows every OTHER filter and the search leave: TanStack's faceted
  // row model for that column. So with Report Type = Project data, Type offers PO / WO / Project Expense only. A
  // value already picked stays listed (count 0) so it can be unticked. The faceted rows are memoized by TanStack, so
  // the memo below re-runs only when a filter, the search or the rows change.
  const { columnFilters } = table.getState();
  // Only columns this tab has: TanStack logs an error for an unknown column id (Orders has no Report Type, etc.).
  const columnIds = new Set(columns.map((c) => c.id));
  const facetRows = (id: string) => (columnIds.has(id) ? table.getColumn(id)?.getFacetedRowModel().rows ?? EMPTY_ROWS : EMPTY_ROWS);
  const reportTypeRows = facetRows("report_type");
  const typeRows = facetRows("against");
  const projectRows = facetRows("project");
  const vendorCodeRows = facetRows("vendor_code");
  const vendorRows = facetRows("vendor");
  const vendorGstRows = facetRows("vendor_gst");
  const vendorPanRows = facetRows("vendor_pan");
  const billingGstRows = facetRows("billing_gst");

  const facetFilterOptions = useMemo(() => {
    const anyRow = (r: AuditTableRow) => r as AuditTableRow & Partial<Record<string, string | null>>;
    const picked = (id: string) => (columnFilters.find((f) => f.id === id)?.value as string[] | undefined) ?? [];
    const options = (
      id: string, from: typeof EMPTY_ROWS, get: (r: AuditTableRow) => string | null | undefined,
    ) => auditKeepPickedOptions(auditFacetOptions(from.map((r) => r.original), get, AUDIT_BLANK_FACETS.has(id)), picked(id));
    const facets: Record<string, { title: string; options: { label: string; value: string }[] }> = {};
    // Invoices and Payments: Project data / Non Project data (Orders is project data only, no such column).
    if (tab !== "orders") {
      facets.report_type = { title: "Report Type", options: options("report_type", reportTypeRows, (r) => anyRow(r).report_type) };
    }
    // Type: PO / WO / Project Expense / Non-Project Expense.
    facets.against = { title: "Type", options: options("against", typeRows, (r) => r.against) };
    facets.project = { title: "Project", options: options("project", projectRows, (r) => anyRow(r).project_name || anyRow(r).project) };
    // Vendor Code, every tab, with an "N/A" choice for an empty cell (AUDIT_BLANK_FACETS).
    facets.vendor_code = { title: "Vendor Code", options: options("vendor_code", vendorCodeRows, (r) => anyRow(r).vendor_code) };
    facets.vendor = { title: "Vendor", options: options("vendor", vendorRows, (r) => anyRow(r).vendor_name || anyRow(r).vendor) };
    // Invoices: the vendor's GST / PAN, each with an "N/A" choice for an empty cell, and Nirmaan's billing GST, which is
    // never empty (Bengaluru fallback) and so has no empty choice (AUDIT_BLANK_FACETS).
    if (tab === "invoices") {
      facets.vendor_gst = { title: "Vendor GST", options: options("vendor_gst", vendorGstRows, (r) => anyRow(r).vendor_gst) };
      facets.vendor_pan = { title: "Vendor PAN", options: options("vendor_pan", vendorPanRows, (r) => anyRow(r).vendor_pan) };
      facets.billing_gst = { title: "Nirmaan Billing GST", options: options("billing_gst", billingGstRows, (r) => anyRow(r).billing_gst) };
    }
    return facets;
  }, [tab, columnFilters, reportTypeRows, typeRows, projectRows, vendorCodeRows, vendorRows, vendorGstRows, vendorPanRows, billingGstRows]);

  return (
    <DataTable<AuditTableRow>
      table={table}
      columns={columns}
      isLoading={isLoading}
      isExporting={isExporting}
      error={error}
      totalCount={filteredRowCount}
      searchFieldOptions={SEARCH_FIELDS}
      selectedSearchField={selectedSearchField}
      onSelectedSearchFieldChange={setSelectedSearchField}
      searchTerm={searchTerm}
      onSearchTermChange={setSearchTerm}
      facetFilterOptions={facetFilterOptions}
      showExportButton={true}
      onExport={"default"}
      onExportAll={exportAllRows}
      exportFileName={`Audit_View_${AUDIT_TAB_META[tab].title}`}
      showRowSelection={false}
      // Fills the capped box above (shrinks to it), so its own body scrolls: h-auto overrides its h-full.
      className="h-auto min-h-0 flex-1"
      estimatedRowHeight={AUDIT_ROW_HEIGHT}
    />
  );
}
