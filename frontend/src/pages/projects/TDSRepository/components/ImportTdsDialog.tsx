import React, { useMemo, useState } from "react";
import ReactSelect from "react-select";
import { Loader2 } from "lucide-react";
import {
    Dialog,
    DialogContent,
    DialogDescription,
    DialogFooter,
    DialogHeader,
    DialogTitle,
} from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { FuzzySearchSelect } from "@/components/ui/fuzzy-search-select";
import { toast } from "@/components/ui/use-toast";
import { getSelectStyles } from "@/config/selectTheme";
import { getFrappeError } from "@/utils/frappeErrors";
import {
    IMPORT_BLOCK_LABEL,
    importSourceStatusLabel,
    importedCartRow,
    importRequestType,
    importSourceProjectOptions,
    importVerdict,
    planImport,
    type ClientStatusRow,
    type ImportCartEntry,
    type TdsProjectRow,
} from "@/utils/tdsRequestRules";
import { useCopyRowDatasheet, useImportSourceProjects, useImportSourceRows } from "../../data/tds/useTdsImport";
import { TdsRequestTypeBadge } from "./TdsRequestTypeBadge";

/** A cart row the dialog adds: `importedCartRow` plus, for a request, the copy of its datasheet. */
export type ImportedCartRow = ReturnType<typeof importedCartRow> & { uploadedUrl?: string };

interface ImportTdsDialogProps {
    open: boolean;
    onOpenChange: (open: boolean) => void;
    projectId: string;
    /** The target project's rows, for the duplicate and replace checks. */
    projectRows: readonly (TdsProjectRow & ClientStatusRow & { name: string })[] | undefined;
    cart: readonly ImportCartEntry[];
    canRequestNew: boolean;
    onAdd: (rows: ImportedCartRow[]) => void;
}

const PROJECT_SEARCH = {
    searchFields: ["label", "value"],
    partialMatch: true,
    minSearchLength: 1,
    minTokenLength: 1,
    minTokenMatches: 1,
    fieldWeights: { label: 2.0, value: 1.5 },
};

/**
 * Import TDS from Other Project: tick rows of ONE other project's TDS list and add them to the Create New
 * Request cart as new requests. Nothing is saved until the cart is sent. A New Make or Project Custom row's
 * datasheet is copied when it is added, so the cart keeps that version.
 */
export const ImportTdsDialog: React.FC<ImportTdsDialogProps> = ({
    open,
    onOpenChange,
    projectId,
    projectRows,
    cart,
    canRequestNew,
    onAdd,
}) => {
    const [sourceProject, setSourceProject] = useState<string | null>(null);
    const [search, setSearch] = useState("");
    const [workPackage, setWorkPackage] = useState("");
    const [ticked, setTicked] = useState<Set<string>>(new Set());
    const [isAdding, setIsAdding] = useState(false);

    const { data: settings } = useImportSourceProjects(projectId, open);
    const { data: rowsData, isLoading } = useImportSourceRows(open ? sourceProject : null);
    const copyRowDatasheet = useCopyRowDatasheet();

    // Only projects with a TDS setup, by name (owner, 2026-12-04).
    const projectOptions = useMemo(() => importSourceProjectOptions(settings, projectId), [settings, projectId]);

    const ctx = useMemo(() => ({ canRequestNew, projectRows, cart }), [canRequestNew, projectRows, cart]);

    // Rows with old ITEM- / CUS- ids (before August 2026) can't be imported and are not listed, only counted
    // (owner, 2026-12-04: no greyed old rows).
    const verdicts = useMemo(() => {
        const all = (rowsData?.message ?? []).map(row => ({ row, verdict: importVerdict(row, ctx) }));
        return {
            listed: all.filter(v => v.verdict.block !== "legacy"),
            legacyCount: all.filter(v => v.verdict.block === "legacy").length,
        };
    }, [rowsData, ctx]);

    const wpOptions = useMemo(
        () =>
            [...new Set(verdicts.listed.map(v => v.row.tds_work_package || "").filter(Boolean))]
                .sort()
                .map(wp => ({ value: wp, label: wp })),
        [verdicts]
    );

    const visible = useMemo(() => {
        const needle = search.trim().toLowerCase();
        return verdicts.listed.filter(({ row }) => {
            if (workPackage && row.tds_work_package !== workPackage) return false;
            if (!needle) return true;
            return [row.tds_item_name, row.tds_make, row.tds_request_id, row.tds_category]
                .some(v => (v ?? "").toLowerCase().includes(needle));
        });
    }, [verdicts, search, workPackage]);

    const tickable = visible.filter(v => !v.verdict.block);
    const allTicked = tickable.length > 0 && tickable.every(v => ticked.has(v.row.name));

    // Rows in list order, so a second row for one item + make is the one skipped.
    const tickedRows = verdicts.listed.filter(v => ticked.has(v.row.name)).map(v => v.row);
    const replaceCount = planImport(tickedRows, ctx).add.filter(a => a.replaces).length;

    const reset = () => {
        setSearch("");
        setWorkPackage("");
        setTicked(new Set());
    };

    const handleSourceChange = (value: string | null) => {
        setSourceProject(value);
        reset();
    };

    const toggle = (name: string) =>
        setTicked(prev => {
            const next = new Set(prev);
            if (next.has(name)) next.delete(name);
            else next.add(name);
            return next;
        });

    const toggleAll = () =>
        setTicked(prev => {
            const next = new Set(prev);
            tickable.forEach(v => (allTicked ? next.delete(v.row.name) : next.add(v.row.name)));
            return next;
        });

    const handleAdd = async () => {
        const plan = planImport(tickedRows, ctx);
        setIsAdding(true);
        const added: ImportedCartRow[] = [];
        const failed: string[] = [];
        try {
            // One copy at a time, as the form's own uploads go.
            for (const { source, kind, replaces } of plan.add) {
                const row: ImportedCartRow = importedCartRow(source, kind, replaces);
                if (kind !== "pick") {
                    try {
                        const url = await copyRowDatasheet(source.name);
                        row.tds_attachment = url;
                        row.uploadedUrl = url;
                    } catch (error) {
                        failed.push(`${source.tds_item_name} (${source.tds_make}): ${getFrappeError(error)}`);
                        continue;
                    }
                }
                added.push(row);
            }
        } finally {
            setIsAdding(false);
        }
        if (added.length) onAdd(added);
        const skipped = plan.skipped.length + failed.length;
        toast({
            title: added.length ? `${added.length} item${added.length === 1 ? "" : "s"} added to the cart` : "Nothing added",
            description: [
                skipped ? `${skipped} skipped.` : "",
                ...failed,
            ].filter(Boolean).join(" "),
            variant: added.length ? "default" : "destructive",
        });
        if (added.length) {
            reset();
            onOpenChange(false);
        }
    };

    return (
        <Dialog open={open} onOpenChange={(next) => { if (!isAdding) onOpenChange(next); }}>
            <DialogContent className="max-w-4xl max-h-[90vh] flex flex-col" data-testid="tds-import-dialog">
                <DialogHeader>
                    <DialogTitle>Import TDS from Other Project</DialogTitle>
                    <DialogDescription>
                        Tick rows of another project's TDS list to add them to this request as new requests. Nothing
                        is saved until you send the cart.
                    </DialogDescription>
                </DialogHeader>

                <div className="space-y-2">
                    <Label className="text-sm font-semibold text-gray-700">Source project</Label>
                    <FuzzySearchSelect
                        allOptions={projectOptions}
                        tokenSearchConfig={PROJECT_SEARCH}
                        value={projectOptions.find(o => o.value === sourceProject) ?? null}
                        onChange={(opt) => handleSourceChange(opt?.value ?? null)}
                        placeholder="Pick a project..."
                        isClearable
                        aria-label="Source project"
                    />
                </div>

                {sourceProject && (
                    <div className="flex flex-wrap items-end gap-3">
                        <Input
                            value={search}
                            onChange={(e) => setSearch(e.target.value)}
                            placeholder="Search item, make, Request ID..."
                            className="w-full sm:max-w-xs"
                            aria-label="Search source rows"
                        />
                        <div className="w-full sm:w-auto sm:min-w-[220px]">
                            <ReactSelect<{ value: string; label: string }>
                                options={wpOptions}
                                value={wpOptions.find(o => o.value === workPackage) ?? null}
                                onChange={(opt) => setWorkPackage(opt?.value ?? "")}
                                placeholder="All work packages"
                                isClearable
                                aria-label="Work Package filter"
                                styles={getSelectStyles()}
                                menuPortalTarget={document.body}
                                menuPosition="fixed"
                            />
                        </div>
                        <Button variant="outline" size="sm" onClick={toggleAll} disabled={!tickable.length}>
                            {allTicked ? "Untick all" : "Tick all"}
                        </Button>
                    </div>
                )}

                <div className="flex-1 overflow-auto rounded-md border border-gray-200 min-h-[120px]">
                    {!sourceProject ? (
                        <p className="p-6 text-sm text-gray-500">Pick the project to import from.</p>
                    ) : isLoading ? (
                        <p className="p-6 text-sm text-gray-500 flex items-center gap-2">
                            <Loader2 className="h-4 w-4 animate-spin" /> Loading its TDS list...
                        </p>
                    ) : verdicts.listed.length === 0 ? (
                        <p className="p-6 text-sm text-gray-500" data-testid="tds-import-empty">
                            This project has no TDS rows to import.
                        </p>
                    ) : visible.length === 0 ? (
                        <p className="p-6 text-sm text-gray-500">No rows match the search.</p>
                    ) : (
                        <table className="w-full min-w-[640px] text-sm">
                            <thead className="bg-gray-50 sticky top-0">
                                <tr className="text-left text-gray-600">
                                    <th className="w-10 p-2" />
                                    <th className="p-2">Item</th>
                                    <th className="p-2">Make</th>
                                    <th className="p-2">Work Package</th>
                                    <th className="p-2">Status there</th>
                                    <th className="p-2">Request ID</th>
                                </tr>
                            </thead>
                            <tbody>
                                {visible.map(({ row, verdict }) => {
                                    const blocked = !!verdict.block;
                                    return (
                                        <tr
                                            key={row.name}
                                            data-testid="tds-import-row"
                                            data-blocked={verdict.block ?? ""}
                                            className={`border-t border-gray-100 ${blocked ? "text-gray-400 bg-gray-50" : ""}`}
                                        >
                                            <td className="p-2">
                                                <Checkbox
                                                    checked={ticked.has(row.name)}
                                                    disabled={blocked}
                                                    onCheckedChange={() => toggle(row.name)}
                                                    aria-label={`Tick ${row.tds_item_name} (${row.tds_make})`}
                                                />
                                            </td>
                                            <td className="p-2">
                                                <div className="font-medium">
                                                    {row.tds_item_name}
                                                    <TdsRequestTypeBadge type={importRequestType(verdict.kind)} />
                                                </div>
                                                {blocked && verdict.block && (
                                                    <span className="text-xs italic">{IMPORT_BLOCK_LABEL[verdict.block]}</span>
                                                )}
                                                {!blocked && verdict.replaces && (
                                                    <span className="text-xs text-amber-700">Replaces a Rejected row here</span>
                                                )}
                                            </td>
                                            <td className="p-2">{row.tds_make}</td>
                                            <td className="p-2">{row.tds_work_package}</td>
                                            <td className="p-2">{importSourceStatusLabel(row)}</td>
                                            <td className="p-2">{row.tds_request_id || "--"}</td>
                                        </tr>
                                    );
                                })}
                            </tbody>
                        </table>
                    )}
                </div>

                {verdicts.legacyCount > 0 && (
                    <p className="text-xs text-gray-500" data-testid="tds-import-legacy-count">
                        {verdicts.legacyCount} row{verdicts.legacyCount === 1 ? "" : "s"} from before August 2026 can't be
                        imported and {verdicts.legacyCount === 1 ? "is" : "are"} not listed.
                    </p>
                )}
                {replaceCount > 0 && (
                    <p className="text-sm text-amber-800 bg-amber-50 border border-amber-200 rounded-md px-3 py-2" data-testid="tds-import-replace-count">
                        {replaceCount} ticked row{replaceCount === 1 ? "" : "s"} will replace{" "}
                        {replaceCount === 1 ? "a Rejected row" : "Rejected rows"} on this project when you send.
                    </p>
                )}

                <DialogFooter className="flex items-center justify-between gap-2 sm:justify-between">
                    <span className="text-sm text-gray-600" data-testid="tds-import-ticked-count">
                        {ticked.size} ticked
                    </span>
                    <div className="flex gap-2">
                        <Button variant="outline" onClick={() => onOpenChange(false)} disabled={isAdding}>
                            Cancel
                        </Button>
                        <Button
                            onClick={handleAdd}
                            disabled={isAdding || ticked.size === 0}
                            className="bg-red-600 hover:bg-red-700 text-white"
                        >
                            {isAdding && <Loader2 className="h-4 w-4 mr-2 animate-spin" />}
                            Add to cart
                        </Button>
                    </div>
                </DialogFooter>
            </DialogContent>
        </Dialog>
    );
};
