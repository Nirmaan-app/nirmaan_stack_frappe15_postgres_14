import React, { useEffect, useMemo, useRef, useState } from "react";
import ReactSelect from "react-select";
import { ColumnDef } from "@tanstack/react-table";
import { Pencil, Plus, Trash2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Label } from "@/components/ui/label";
import { DataTable } from "@/components/data-table/new-data-table";
import { DataTableColumnHeader } from "@/components/data-table/data-table-column-header";
import { FacetDeclaration } from "@/components/data-table/facetConfig";
import { useServerDataTable } from "@/hooks/useServerDataTable";
import { getSelectStyles } from "@/config/selectTheme";
import {
    STAKEHOLDER_TYPES,
    stakeholderTypes,
    namesWithAnyType,
    shouldReloadMissedFilter,
    withListTypes,
    type StakeholderType,
    type TdsStakeholder,
} from "@/utils/tdsStakeholders";
import { useStakeholderCustomerOptions, useTdsStakeholders } from "@/pages/projects/data/tds/useTdsStakeholders";
import { AddStakeholderDialog } from "@/pages/projects/TDSRepository/components/AddStakeholderDialog";
import { EditTdsStakeholderDialog } from "./EditTdsStakeholderDialog";
import { DeleteTdsStakeholderDialog } from "./DeleteTdsStakeholderDialog";
import { StakeholderTypeTag } from "./StakeholderTypeTag";

const STAKEHOLDER_DOCTYPE = "TDS Stakeholders";

interface TdsStakeholdersManagerProps {
    /** Admin and the Software Developer: edit and delete. Everyone else who sees it views the list and adds to it. */
    canManage: boolean;
}

// Logos are files, so "no logo" is a filter of its own rather than a facet (a facet would list file URLs).
const NO_LOGO_FILTER = ["logo", "is", "not set"];
// A company's Types are child rows, which the table's facets can't read: the Type filter keeps the companies the
// list says have that Type (by name).
const TYPE_OPTIONS = STAKEHOLDER_TYPES.map(t => ({ value: t, label: t }));

const SEARCHABLE_FIELDS = [
    { label: "Name", value: "stakeholder_name", default: true },
    { label: "ID", value: "name", placeholder: "Search by ID (e.g. TDS-STK-00003)..." },
];

/**
 * The TDS Stakeholders manager: the shared list of companies the six TDS setup boxes pick from, in the app's server
 * data table (search, Type and Customer facets, export). "Only companies with no logo" finds the ones to upload.
 * Anyone who sees it can add a company; Admin and the Software Developer can edit or delete one (the server's rule
 * too). A self-contained component, so it can be placed on any page; for now it is a tab of the TDS Repository page.
 *
 * Projects already set up keep the name and logo they copied, whatever is done here (ADR-0056).
 */
export const TdsStakeholdersManager: React.FC<TdsStakeholdersManagerProps> = ({ canManage }) => {
    const [noLogoOnly, setNoLogoOnly] = useState(false);
    const [typeFilter, setTypeFilter] = useState<StakeholderType[]>([]);
    const [adding, setAdding] = useState(false);
    const [editing, setEditing] = useState<TdsStakeholder | null>(null);
    const [deleting, setDeleting] = useState<TdsStakeholder | null>(null);

    // The whole list, for the edit dialog's "name already in the list" warning.
    // The whole list with each company's Types: the Types column, the Type filter, and the edit dialog's
    // "name already in the list" warning.
    const { data: allStakeholders } = useTdsStakeholders(true);
    const typesByName = useMemo(() => {
        const map = new Map<string, StakeholderType[]>();
        (allStakeholders ?? []).forEach(s => map.set(s.name, stakeholderTypes(s)));
        return map;
    }, [allStakeholders]);
    const additionalFilters = useMemo(() => {
        const filters: unknown[] = [];
        if (noLogoOnly) filters.push(NO_LOGO_FILTER);
        const names = namesWithAnyType(allStakeholders ?? [], typeFilter);
        if (names) filters.push(["name", "in", names.length ? names : ["-"]]);
        return filters;
    }, [noLogoOnly, typeFilter, allStakeholders]);
    const { data: customers } = useStakeholderCustomerOptions(true);
    const customerLabel = useMemo(() => {
        const map = new Map<string, string>();
        (customers ?? []).forEach(c => map.set(c.name, c.company_name || c.name));
        return map;
    }, [customers]);

    const columns = useMemo<ColumnDef<TdsStakeholder>[]>(() => {
        const actionsColumn: ColumnDef<TdsStakeholder> = {
            id: "actions",
            size: 90,
            meta: { excludeFromExport: true },
            header: ({ column }) => <DataTableColumnHeader column={column} title="Actions" />,
            cell: ({ row }) => (
                <div className="flex items-center gap-2">
                    <Button
                        variant="ghost"
                        size="icon"
                        className="h-8 w-8 text-gray-600 hover:text-[#dc2626]"
                        onClick={() => setEditing(withListTypes(row.original, typesByName))}
                        title={`Edit ${row.original.stakeholder_name}`}
                    >
                        <Pencil className="h-4 w-4" />
                    </Button>
                    <Button
                        variant="ghost"
                        size="icon"
                        className="h-8 w-8 text-gray-600 hover:text-red-600"
                        onClick={() => setDeleting(row.original)}
                        title={`Delete ${row.original.stakeholder_name}`}
                    >
                        <Trash2 className="h-4 w-4" />
                    </Button>
                </div>
            ),
        };
        return [
        {
            accessorKey: "logo",
            size: 70,
            header: ({ column }) => <DataTableColumnHeader column={column} title="Logo" />,
            cell: ({ row }) =>
                row.original.logo ? (
                    <img
                        src={row.original.logo}
                        alt={`${row.original.stakeholder_name} logo`}
                        className="h-9 w-9 rounded border border-gray-200 object-contain bg-white"
                        loading="lazy"
                    />
                ) : (
                    <span className="text-xs text-amber-700">No logo</span>
                ),
            meta: { excludeFromExport: true },
        },
        {
            accessorKey: "stakeholder_name",
            header: ({ column }) => <DataTableColumnHeader column={column} title="Name" />,
            cell: ({ row }) => <div className="font-medium">{row.original.stakeholder_name}</div>,
            meta: { exportHeaderName: "Name" },
        },
        {
            id: "types",
            header: ({ column }) => <DataTableColumnHeader column={column} title="Types" />,
            cell: ({ row }) => (
                <div className="flex flex-wrap gap-1">
                    {(typesByName.get(row.original.name) ?? stakeholderTypes(row.original)).map(t => (
                        <StakeholderTypeTag key={t} type={t} size="md" />
                    ))}
                </div>
            ),
            meta: {
                exportHeaderName: "Types",
                exportValue: (row: TdsStakeholder) => (typesByName.get(row.name) ?? stakeholderTypes(row)).join(", "),
            },
        },
        {
            accessorKey: "customer",
            header: ({ column }) => <DataTableColumnHeader column={column} title="Customer" />,
            cell: ({ row }) => (
                <div className="text-gray-600">
                    {row.original.customer ? customerLabel.get(row.original.customer) || row.original.customer : "--"}
                </div>
            ),
            enableColumnFilter: true,
            filterFn: "arrIncludesSome",
            meta: {
                // Labelled by company name through the data table's `customer` link map.
                facet: {
                    field: "customer",
                    title: "Customer",
                    includeBlankBucket: true,
                    blankLabel: "No customer",
                } satisfies FacetDeclaration,
                exportHeaderName: "Customer",
                exportValue: (row: TdsStakeholder) => (row.customer ? customerLabel.get(row.customer) || row.customer : ""),
            },
        },
        ...(canManage ? [actionsColumn] : []),
    ];
    }, [canManage, customerLabel, typesByName]);

    const {
        table,
        totalCount,
        isLoading,
        error,
        searchTerm,
        setSearchTerm,
        selectedSearchField,
        setSelectedSearchField,
        refetch,
        exportAllRows,
        isExporting,
    } = useServerDataTable<TdsStakeholder>({
        doctype: STAKEHOLDER_DOCTYPE,
        columns,
        fetchFields: ["name", "stakeholder_name", "stakeholder_type", "logo", "customer"],
        defaultSort: "stakeholder_name asc",
        searchableFields: SEARCHABLE_FIELDS,
        urlSyncKey: "tds_stakeholders",
        additionalFilters,
    });

    // A filter changed while a load was running is dropped by the table: reload once that load ends (walk finding,
    // 2026-12-04: Architect + Consultant showed only the Architect companies).
    const filterKey = JSON.stringify(additionalFilters);
    const missedFilter = useRef<string | null>(null);
    useEffect(() => {
        if (isLoading) missedFilter.current = filterKey;
        // Only a filter change matters here, not every load.
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [filterKey]);
    useEffect(() => {
        if (shouldReloadMissedFilter(missedFilter.current, filterKey, isLoading)) {
            missedFilter.current = null;
            refetch();
        }
    }, [isLoading, filterKey, refetch]);

    return (
        <div className="space-y-4" data-testid="tds-stakeholders-manager">
            <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                    <h3 className="text-lg font-semibold text-gray-800">TDS Stakeholders</h3>
                    <p className="text-sm text-gray-500">
                        The companies TDS setup picks from. Changes here never touch projects already set up.
                    </p>
                </div>
                <div className="flex w-full flex-wrap items-center gap-3 sm:w-auto sm:gap-4">
                    <div className="w-full sm:w-auto sm:min-w-[240px]">
                        <ReactSelect<{ value: StakeholderType; label: string }, true>
                            isMulti
                            options={TYPE_OPTIONS}
                            value={TYPE_OPTIONS.filter(o => typeFilter.includes(o.value))}
                            onChange={(opts) => setTypeFilter(opts.map(o => o.value))}
                            placeholder="All Types"
                            isClearable
                            aria-label="Type filter"
                            styles={getSelectStyles()}
                        />
                    </div>
                    <Label className="flex items-center gap-2 text-sm font-normal text-gray-700">
                        <Checkbox checked={noLogoOnly} onCheckedChange={(v) => setNoLogoOnly(v === true)} />
                        Only companies with no logo
                    </Label>
                    <Button onClick={() => setAdding(true)} className="w-full bg-[#dc2626] text-white hover:bg-[#b91c1c] sm:w-auto">
                        <Plus className="h-4 w-4 mr-1.5" /> Add TDS Stakeholder
                    </Button>
                </div>
            </div>

            <DataTable
                table={table}
                columns={columns}
                isLoading={isLoading}
                error={error}
                totalCount={totalCount}
                searchTerm={searchTerm}
                onSearchTermChange={setSearchTerm}
                searchFieldOptions={SEARCHABLE_FIELDS}
                selectedSearchField={selectedSearchField}
                onSelectedSearchFieldChange={setSelectedSearchField}
                showExportButton={true}
                onExport="default"
                onExportAll={exportAllRows}
                isExporting={isExporting}
                facetDoctype={STAKEHOLDER_DOCTYPE}
                exportFileName="TDS_Stakeholders"
            />

            {adding && (
                <AddStakeholderDialog
                    open
                    onOpenChange={(open) => { if (!open) setAdding(false); }}
                    initialType={null}
                    initialName=""
                    onAdded={() => { setAdding(false); refetch(); }}
                />
            )}
            {canManage && (
                <>
                    <EditTdsStakeholderDialog
                        stakeholder={editing}
                        stakeholders={allStakeholders ?? []}
                        onClose={() => { setEditing(null); refetch(); }}
                    />
                    <DeleteTdsStakeholderDialog
                        stakeholder={deleting}
                        onClose={() => { setDeleting(null); refetch(); }}
                    />
                </>
            )}
        </div>
    );
};

export default TdsStakeholdersManager;
