import React, { useState, useMemo } from "react";
import { useProjectDocForMaterialPlan, useMaterialDeliveryPlans } from "@/pages/projects/data/material-plan/useMaterialPlanQueries";
import { useDeleteMaterialDeliveryPlan } from "@/pages/projects/data/material-plan/useMaterialPlanMutations";
import { format, addDays, startOfDay, parseISO } from "date-fns";
import { cn, safeFormatDateDD_MMM_YYYY } from "@/lib/utils";
import { Loader2, ChevronDown, Trash2, Download, Edit2, PlusCircle, Search, X } from "lucide-react";
import { Input } from "@/components/ui/input";
import { filterPlansBySearch, matchedItemIndexes } from "@/utils/materialPlan/planSearch";
import { searchWords } from "@/utils/searchWords";
import { planNumbersByPosition } from "@/utils/materialPlan/planNumbers";
import { PlanningDurationFilter } from "./PlanningDurationFilter";
import { SimpleFacetedFilter } from "@/pages/projects/components/SimpleFacetedFilter";
import { DELIVERY_STATUSES, filterPlansByDeliveryStatus } from "@/utils/materialPlan/deliveryStatusFilter";
import { parseStatusParam, statusParamOf } from "@/utils/statusFilterParam";
import { DateRange } from "react-day-picker";
import { useUrlParam } from "@/hooks/useUrlParam";
import { urlStateManager } from "@/utils/urlStateManager";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { AddMaterialPlanForm } from "./AddMaterialPlanForm";
import { EditMaterialPlanForm } from "./EditMaterialPlanForm";
import { WorkPlanReferencePanel } from "./WorkPlanReferencePanel";
import { useToast } from "@/components/ui/use-toast";
import { useUserData } from "@/hooks/useUserData";
import { downloadProjectPrintFormatPdf } from "@/pages/projects/data/tab/planning/useProjectPlanningDownloadApi";

import { isMaterialProcurementProfile, PMO_EXECUTIVE_PROFILE, isAdminProfile, isDeveloperProfile } from "@/constants/roles";

import {
    AlertDialog,
    AlertDialogAction,
    AlertDialogCancel,
    AlertDialogContent,
    AlertDialogDescription,
    AlertDialogFooter,
    AlertDialogHeader,
    AlertDialogTitle,
} from "@/components/ui/alert-dialog";

/** The Material Plan Status filter's options. */
const STATUS_OPTIONS = DELIVERY_STATUSES.map((status) => ({ label: status, value: status }));

interface SevenDaysMaterialPlanProps {
    projectId: string;
    isOverview?: boolean;
    projectName?: string;
}

// Helper to safely parse mp_items
const getMaterialItems = (plan: any): any[] => {
    try {
        const rawItems = plan.mp_items;
        if (!rawItems) return [];
        const parsed = typeof rawItems === 'string' ? JSON.parse(rawItems) : rawItems;
        const list = parsed?.list || parsed;
        return Array.isArray(list) ? list : (Array.isArray(parsed) ? parsed : []);
    } catch (e) {
        console.error("Failed to parse material items for plan:", plan.name, e);
        return [];
    }
};


export const SevenDaysMaterialPlan = ({ projectId, isOverview, projectName }: SevenDaysMaterialPlanProps) => {

    // --- Role gates ---
    const { role } = useUserData();
    const isAdmin = isAdminProfile(role) || isDeveloperProfile(role);
    const isPMO = role === PMO_EXECUTIVE_PROFILE;
    const canEditPlan = isAdmin || isPMO || isMaterialProcurementProfile(role);
    const canDeletePlan = isAdmin || isPMO;

    // --- Date/Duration State (Local) ---
    const activeDurationParam = useUrlParam("planningDuration");

    const activeDuration = useMemo(() => {
        if (activeDurationParam === "All") return "All";
        const num = Number(activeDurationParam);
        if (!isNaN(num) && [3, 7, 14].includes(num)) return num;
        if (activeDurationParam === "custom") return "custom";
        return "All";
    }, [activeDurationParam]);

    const startDateParam = useUrlParam("startDate");
    const endDateParam = useUrlParam("endDate");

    const dateRange = useMemo<DateRange | undefined>(() => {
        const today = startOfDay(new Date());

        if (activeDuration === "All") return undefined;

        if (typeof activeDuration === 'number') {
            return { from: today, to: addDays(today, activeDuration) };
        }

        if (activeDuration === 'custom') {
            if (startDateParam && endDateParam) {
                return { from: parseISO(startDateParam), to: parseISO(endDateParam) };
            }
            return undefined;
        }
        return undefined;
    }, [activeDuration, startDateParam, endDateParam]);

    const setDaysRange = (days: number | "All" | "custom", customRange?: DateRange) => {
        urlStateManager.updateParam("planningDuration", days.toString());
        if (days === "custom" && customRange?.from && customRange?.to) {
            urlStateManager.updateParam("startDate", format(customRange.from, 'yyyy-MM-dd'));
            urlStateManager.updateParam("endDate", format(customRange.to, 'yyyy-MM-dd'));
        } else {
            urlStateManager.updateParam("startDate", null);
            urlStateManager.updateParam("endDate", null);
        }
    };

    const startDate = dateRange?.from;
    const endDate = dateRange?.to;

    // console.log("Material Plan Project Name ",projectName)
    // State for Material Plans Form
    const [materialPlanForms, setMaterialPlanForms] = useState<number[]>([]);
    const [editingPlan, setEditingPlan] = useState<any>(null); // State for Edit Modal
    const [expandedPlans, setExpandedPlans] = useState<string[]>([]); // State for Collapsible Rows

    const { toast } = useToast();
    const { deleteMaterialPlan } = useDeleteMaterialDeliveryPlan();

    const [deleteDialogState, setDeleteDialogState] = useState<{
        isOpen: boolean;
        planName: string | null;
    }>({
        isOpen: false,
        planName: null,
    });

    const confirmDelete = async () => {
        if (deleteDialogState.planName) {
            try {
                await deleteMaterialPlan(deleteDialogState.planName);
                toast({
                    title: "Success",
                    description: "Plan deleted successfully",
                    variant: "default", // Using default as successful green variant might not be defined in toast types
                });
                refreshPlans();
            } catch (error: any) {
                toast({
                    title: "Error",
                    description: error.message || "Failed to delete plan",
                    variant: "destructive",
                });
            } finally {
                setDeleteDialogState({ isOpen: false, planName: null });
            }
        }
    };

    const addPlanForm = () => {
        setMaterialPlanForms(prev => [...prev, Date.now()]);
    };

    const removePlanForm = (id: number) => {
        setMaterialPlanForms(prev => prev.filter(formId => formId !== id));
    };

    const togglePlan = (planName: string) => {
        setExpandedPlans(prev =>
            prev.includes(planName)
                ? prev.filter(p => p !== planName)
                : [...prev, planName]
        );
    };

    const [isDownloading, setIsDownloading] = useState(false);

    const handleDownload = async (e: React.MouseEvent) => {
        e.stopPropagation();
        setIsDownloading(true);
        try {
            await downloadProjectPrintFormatPdf({
                projectId,
                projectName: projectName || projectDoc?.project_name || projectId,
                formatName: "Project Material Plan",
                startDate: startDate ? format(startDate, "yyyy-MM-dd") : undefined,
                endDate: endDate ? format(endDate, "yyyy-MM-dd") : undefined,
                filePrefix: "MaterialPlan",
                // The Status filter, read by the print format; nothing picked sends nothing (every status).
                extraParams: { delivery_status: statusParamOf(selectedStatuses, DELIVERY_STATUSES) ?? "" },
            });
        } catch (error) {
            console.error("Download failed:", error);
            toast({
                title: "Download Failed",
                description: "Could not download the Material Plan PDF. Please check if the Print Format exists.",
                variant: "destructive",
            });
        } finally {
            setIsDownloading(false);
        }
    };

    // 1. Fetch Project Document
    const { data: projectDoc } = useProjectDocForMaterialPlan(projectId);

    const docListFilters = useMemo(() => {
        const filters: any[] = [["project", "=", projectId]];

        if (startDate && endDate) {
            filters.push([
                "delivery_date",
                "Between",
                [format(startDate, "yyyy-MM-dd"), format(endDate, "yyyy-MM-dd")]
            ]);
        }

        return filters;
    }, [projectId, startDate, endDate]);

    // 2. Fetch Existing Material Delivery Plans
    const { data: existingPlans, isLoading: isLoadingPlans, mutate: mutatePlanList } = useMaterialDeliveryPlans(projectId, docListFilters);

    const refreshPlans = () => {
        mutatePlanList();
    };

    // --- Delivery Status Filter (nothing picked = every status) ---
    const materialStatusParam = useUrlParam("materialStatus");
    const selectedStatuses = useMemo(
        () => new Set<string>(parseStatusParam(materialStatusParam, DELIVERY_STATUSES)),
        [materialStatusParam]
    );
    const handleStatusChange = (statuses: Set<string>) => {
        urlStateManager.updateParam("materialStatus", statusParamOf(statuses, DELIVERY_STATUSES));
    };
    const statusFilterActive = selectedStatuses.size > 0;

    // --- Search (item name, PO, task, category, remarks) ---
    // The input's own state is the source of truth, seeded once from the URL and written back to it
    // (`materialSearch`) so a searched link can be shared. It is not read back through useUrlParam, whose
    // on-mount re-read would restore a stale value after a remount.
    // Overview keeps its own search, off the URL: it neither picks up the Planning tab's search nor leaves one there.
    const [searchText, setSearchText] = useState(() => (isOverview ? "" : urlStateManager.getParam("materialSearch") ?? ""));
    const handleSearchChange = (value: string) => {
        setSearchText(value);
        if (!isOverview) urlStateManager.updateParam("materialSearch", value.trim() ? value : null);
    };
    const words = useMemo(() => searchWords(searchText), [searchText]);
    const searchActive = words.length > 0;

    // The fetched plans (newest first) narrowed by the status filter. "Plan N" is the position in this list, as on
    // develop and in the Material Plan PDF downloaded with the same filters.
    const statusFilteredPlans = useMemo(
        () => filterPlansByDeliveryStatus(existingPlans, selectedStatuses),
        [existingPlans, selectedStatuses]
    );
    const planNumbers = useMemo(() => planNumbersByPosition(statusFilteredPlans), [statusFilteredPlans]);

    // What the list shows: those plans narrowed by the search, which only hides cards and never renumbers them.
    // The counts read this too.
    const visiblePlans = useMemo(
        () => filterPlansBySearch(statusFilteredPlans, words, getMaterialItems),
        [statusFilteredPlans, words]
    );

    // console.log("existingPlans",existingPlans)
    // Extract unique packages from child table for Options
    const projectPackages = useMemo(() => {
        if (!projectDoc?.project_wp_category_makes) return [];
        const pkgs = new Set<string>();
        projectDoc.project_wp_category_makes.forEach((row: any) => {
            if (row.procurement_package) pkgs.add(row.procurement_package);
        });
        pkgs.add("Custom");
        return Array.from(pkgs).sort();
    }, [projectDoc]);

    // The search box + date + status filters: on the "Saved Material Plans" row (the list they narrow); Overview has
    // no such row, so there they sit in its title row (the search beside the title on a phone, so it adds no line).
    const searchBox = (className: string) => (
            <div className={cn("relative", className)}>
                <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-gray-400 pointer-events-none" />
                <Input
                    value={searchText}
                    onChange={(e) => handleSearchChange(e.target.value)}
                    placeholder="Search item, PO, task, category…"
                    aria-label="Search material plans"
                    className="h-8 pl-8 pr-8 text-xs"
                />
                {searchText && (
                    <button
                        type="button"
                        onClick={() => handleSearchChange("")}
                        className="absolute right-2 top-1/2 -translate-y-1/2 p-0.5 text-gray-400 hover:text-gray-700 rounded"
                        title="Clear search"
                        aria-label="Clear search"
                    >
                        <X className="h-3.5 w-3.5" />
                    </button>
                )}
            </div>
    );
    const planFilters = (
        <>
            <PlanningDurationFilter
                dateRange={dateRange}
                activeDuration={activeDuration}
                setDaysRange={setDaysRange}
            />
            <SimpleFacetedFilter
                title="Status"
                triggerLabel="Status"
                options={STATUS_OPTIONS}
                selectedValues={selectedStatuses}
                onSelectedValuesChange={handleStatusChange}
            />
        </>
    );

    return (
        <div className="space-y-6">
            {/* Material Plan Intro / Actions Header */}

            {!isOverview ? (
                <div className="bg-white shadow-sm">
                    <div className="flex flex-wrap justify-between items-start mb-2 gap-3">
                        <div className="flex items-center gap-2">
                            <h3 className="text-xl font-bold text-gray-900">Material Plan</h3>
                            {visiblePlans && visiblePlans.length > 0 && (
                                <Badge variant="secondary" className="bg-blue-700 text-white hover:bg-blue-800 h-6 w-6 p-0 flex items-center justify-center rounded-full text-[12px]">
                                    {visiblePlans.length}
                                </Badge>
                            )}
                        </div>
                        <div className="flex flex-wrap items-center justify-end gap-2">
                            <Button
                                variant="outline"
                                size="sm"
                                className="gap-2 h-9 text-xs border-red-200 text-red-600 hover:bg-red-50 hover:text-red-700 hover:border-red-300 border bg-white"
                                onClick={handleDownload}
                                disabled={isDownloading}
                            >
                                {isDownloading ? (
                                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                                ) : (
                                    <Download className="h-3.5 w-3.5" />
                                )}
                                {isDownloading ? "Downloading..." : "Download"}
                            </Button>
                            <button
                                onClick={addPlanForm}
                                disabled={materialPlanForms.length > 0}
                                title={materialPlanForms.length > 0 ? "Finish or cancel the current plan first" : undefined}
                                className="inline-flex items-center gap-1.5 bg-red-600 hover:bg-red-700 text-white font-medium h-9 px-3 rounded transition-colors text-xs disabled:bg-gray-300 disabled:text-gray-500 disabled:cursor-not-allowed disabled:hover:bg-gray-300"
                            >
                                <PlusCircle className="h-3.5 w-3.5" />
                                Add Material Plan
                            </button>
                        </div>
                    </div>
                    <p className="text-sm text-gray-600 mb-4">
                        Materials must already exist inside an existing PO. New POs should only be created if materials are not available in existing POs.
                    </p>

                    {/* Reference: Existing Work Plan Tasks for this project */}
                    <WorkPlanReferencePanel projectId={projectId} />
                </div>
            ) : (
                <>
                    <div className="flex flex-wrap items-center justify-between gap-2 mb-4 mt-4">
                        <div className="flex items-center gap-2">
                            <h3 className="text-xl font-bold text-gray-900">Material Plan</h3>
                            {visiblePlans && visiblePlans.length > 0 && (
                                <Badge variant="secondary" className="bg-blue-700 text-white hover:bg-blue-800 h-6 w-6 p-0 flex items-center justify-center rounded-full text-[12px]">
                                    {visiblePlans.length}
                                </Badge>
                            )}
                        </div>
                        {searchBox("flex-1 min-w-[8rem] sm:flex-none sm:w-64 sm:ml-auto")}
                        <div className="flex flex-wrap items-center justify-end gap-2">
                        {planFilters}
                        <Button
                            variant="outline"
                            size="sm"
                            className="gap-2 h-8 text-xs border-red-200 text-red-600 hover:bg-red-50 hover:text-red-700 hover:border-red-300 border bg-white"
                            onClick={handleDownload}
                            disabled={isDownloading}
                        >
                            {isDownloading ? (
                                <Loader2 className="h-3.5 w-3.5 animate-spin" />
                            ) : (
                                <Download className="h-3.5 w-3.5" />
                            )}
                            {isDownloading ? "Downloading..." : "Download"}
                        </Button>
                        </div>
                    </div>
                </>
            )}

            {/* Render Active Forms */}
            {materialPlanForms.length > 0 && (
                <div className="space-y-4">
                    {materialPlanForms.map((id, index) => (
                        <AddMaterialPlanForm
                            key={id}
                            planNumber={index + 1}
                            projectId={projectId}
                            projectPackages={projectPackages}
                            onClose={() => {
                                removePlanForm(id);
                                refreshPlans(); // Refresh list after closing/submitting
                            }}
                        />
                    ))}
                </div>
            )}

            {/* Render Edit Form Modal */}
            {editingPlan && (
                <EditMaterialPlanForm
                    plan={editingPlan}
                    projectId={projectId}
                    onClose={() => setEditingPlan(null)}
                    onSuccess={() => {
                        refreshPlans();
                        // setEditingPlan(null); // Closed by onClose already
                    }}
                />
            )}

            {/* Section Divider — separates Drafts (above) from Saved Plans (below), with the list's date + status
                filters. Always shown: a filter that matches nothing must not hide the filters that undo it. */}
            {!isOverview && (
                <div className="flex flex-wrap items-center gap-3 pt-2">
                    <div className="flex items-center gap-2 shrink-0">
                        <h4 className="text-sm font-semibold text-gray-700">Saved Material Plans</h4>
                        <Badge variant="secondary" className="bg-gray-200 text-gray-700 hover:bg-gray-200 rounded-full px-2 py-0 text-[10px] font-semibold">
                            {visiblePlans?.length ?? 0}
                        </Badge>
                    </div>
                    <div className="hidden sm:block flex-1 h-px bg-gray-200" />
                    <div className="flex flex-wrap items-center gap-2">
                        {searchBox("w-full sm:w-64")}
                        {planFilters}
                    </div>
                    <span className="text-[10px] text-gray-400 uppercase tracking-wider shrink-0">
                        Sorted by latest
                    </span>
                </div>
            )}

            {/* List Existing Plans */}
            <div className="space-y-3">

                {isLoadingPlans && (
                    <div className="text-gray-500 text-sm">Loading plans...</div>
                )}

                {!isLoadingPlans && (!visiblePlans || visiblePlans.length === 0) && (
                    <div className="text-gray-500 text-sm italic">
                        {searchActive
                            ? `No material plans match "${searchText.trim()}".`
                            : statusFilterActive
                                ? "No material delivery plans match the selected status."
                                : "No material delivery plans found."}
                    </div>
                )}

                {visiblePlans?.map((plan: any) => {
                    const itemsList = getMaterialItems(plan);
                    const itemsCount = itemsList.length;
                    const planNum = planNumbers.get(plan.name);
                    // Materials the search hit: their plan opens by itself and the chips are highlighted.
                    const hitItems = matchedItemIndexes(plan, itemsList, words);
                    const isExpanded = isOverview || hitItems.size > 0 || expandedPlans.includes(plan.name);
                    const isMissingCriticalInfo = (plan.po_type === "Existing PO" || plan.po_type === "New PO") && (!plan.critical_po_category || !plan.critical_po_task);
                    const isDelivered = plan.delivery_status === "Delivered";
                    const isPartiallyDelivered = plan.delivery_status === "Partially Delivered";

                    return (
                        <div
                            key={plan.name}
                            className={`border rounded-lg bg-white shadow-sm overflow-hidden transition-all hover:shadow-md ${isMissingCriticalInfo ? "border-red-200" : "border-gray-200"
                                }`}
                        >
                            {/* Top Row: Plan Badge + View Material List Toggle */}
                            <div className="flex items-center justify-between px-3 md:px-4 pt-3 pb-2 border-b border-gray-100 bg-gray-50/40">
                                <div className="flex items-center gap-2 min-w-0 flex-1">
                                    <span className="block w-2 h-2 bg-red-500 rounded-full shrink-0" />
                                    <Badge
                                        variant="secondary"
                                        className="bg-blue-50 text-blue-700 hover:bg-blue-100 rounded px-2 py-0.5 text-[11px] font-medium shrink-0"
                                    >
                                        Plan {planNum ?? "…"}
                                    </Badge>
                                    {plan.remarks && (<span className="text-gray-300 shrink-0">|</span>)}
                                    {plan.remarks && (
                                        <span
                                            className="inline-flex items-center gap-1 px-2 py-0.5 text-[11px] font-medium truncate min-w-0"
                                            title={plan.remarks}
                                        >
                                            <span className="font-semibold text-amber-700 shrink-0">Remarks:</span>
                                            <span className="truncate text-gray-900">{plan.remarks}</span>
                                        </span>
                                    )}
                                </div>
                                {!isOverview && (
                                    <button
                                        onClick={() => togglePlan(plan.name)}
                                        className="flex items-center gap-1 text-xs font-medium text-blue-600 hover:text-blue-800 transition-colors"
                                    >
                                        View material list
                                        <ChevronDown className={`w-4 h-4 transition-transform duration-200 ${isExpanded ? "rotate-180" : ""}`} />
                                    </button>
                                )}
                            </div>

                            {/* Data Row: Column Header + Value */}
                            <div className="flex flex-col md:flex-row md:flex-wrap lg:flex-nowrap items-stretch px-3 md:px-4 py-3 gap-x-4 gap-y-3">
                                {/* TASK */}
                                <div className="flex flex-col gap-0.5 w-full md:w-[45%] lg:flex-[2] min-w-0">
                                    <span className="text-[10px] text-gray-400 uppercase font-bold tracking-wider">Task</span>
                                    <span className="font-semibold text-gray-900 text-sm break-words">
                                        {plan.critical_po_task || plan.package_name || "Untitled Task"}
                                        {plan.critical_po_sub_category && (
                                            <span className="text-gray-500 font-normal text-xs ml-1">({plan.critical_po_sub_category})</span>
                                        )}
                                    </span>
                                </div>

                                {/* CATEGORY */}
                                <div className="flex flex-col gap-0.5 w-full md:w-[45%] lg:flex-1 min-w-0">
                                    <span className="text-[10px] text-gray-400 uppercase font-bold tracking-wider">Category</span>
                                    <span className={`text-sm font-medium truncate ${!plan.critical_po_category ? "text-red-500" : "text-gray-700"}`}>
                                        {plan.critical_po_category || "—"}
                                    </span>
                                </div>

                                {/* PO — heading shows the actual PO link */}
                                <div className="flex flex-col gap-1 w-full md:w-[45%] lg:flex-[1.5] min-w-0">
                                    <span className="text-[10px] text-gray-400 uppercase font-bold tracking-wider truncate" title={plan.po_link || "--"}>
                                        {plan.po_link || "--"}
                                    </span>
                                    <div className="flex items-center gap-1.5 flex-wrap">
                                        <Badge
                                            variant="outline"
                                            className={`px-1.5 py-0 text-[10px] font-normal ${plan.po_type === "Existing PO"
                                                ? "bg-blue-50 text-blue-700 border-blue-100"
                                                : "bg-yellow-50 text-yellow-700 border-yellow-100"
                                                }`}
                                        >
                                            {plan.po_type || "--"}
                                        </Badge>
                                        <Badge variant="outline" className="text-[10px] px-1 py-0 h-4 font-medium bg-gray-50 text-gray-600 border-gray-200">
                                            {itemsCount} Items
                                        </Badge>
                                    </div>
                                </div>

                                {/* DELIVERY DATE */}
                                <div className="flex flex-col gap-0.5 w-full md:w-[45%] lg:flex-1 min-w-0">
                                    <span className="text-[10px] text-gray-400 uppercase font-bold tracking-wider">Delivery Date</span>
                                    <span className="font-semibold text-gray-900 text-sm">
                                        {safeFormatDateDD_MMM_YYYY(plan.delivery_date)}
                                    </span>
                                </div>

                                {/* STATUS */}
                                <div className="flex flex-col gap-0.5 w-full md:w-[45%] lg:flex-1 min-w-0">
                                    <span className="text-[10px] text-gray-400 uppercase font-bold tracking-wider">Status</span>
                                    <span
                                        className={`inline-flex items-center w-fit px-2 py-0.5 rounded text-[11px] font-medium border ${isDelivered
                                            ? "bg-emerald-50 text-emerald-700 border-emerald-200"
                                            : isPartiallyDelivered
                                                ? "bg-amber-50 text-amber-700 border-amber-200"
                                                : "bg-red-50 text-red-700 border-red-200"
                                            }`}
                                        title={isPartiallyDelivered && plan.remarks ? plan.remarks : undefined}
                                    >
                                        {plan.delivery_status || "Not Delivered"}
                                    </span>
                                </div>

                                {/* ACTIONS — Edit: Admin + PMO + Procurement, Delete: Admin + PMO */}
                                {!isOverview && (canEditPlan || canDeletePlan) && (
                                    <div className="flex items-center gap-1 shrink-0 self-start lg:self-center w-full md:w-auto justify-end border-t md:border-0 border-gray-100 pt-2 md:pt-0 mt-1 md:mt-0">
                                        <span className="hidden md:block w-px h-6 bg-gray-200 mr-1" aria-hidden="true" />
                                        {canEditPlan && (
                                            <button
                                                onClick={(e) => { e.stopPropagation(); setEditingPlan(plan); }}
                                                className="p-1.5 text-blue-600 hover:text-blue-700 transition-colors hover:bg-blue-50 rounded-md"
                                                title="Edit Plan"
                                            >
                                                <Edit2 className="w-4 h-4" />
                                            </button>
                                        )}
                                        {canDeletePlan && (
                                            <button
                                                onClick={(e) => { e.stopPropagation(); setDeleteDialogState({ isOpen: true, planName: plan.name }); }}
                                                className="p-1.5 text-red-600 hover:text-red-700 transition-colors hover:bg-red-50 rounded-md"
                                                title="Delete Plan"
                                            >
                                                <Trash2 className="w-4 h-4" />
                                            </button>
                                        )}
                                    </div>
                                )}
                            </div>

                            {/* Expanded Content: Materials List */}
                            {isExpanded && (
                                <div className="bg-gray-50/50 border-t p-4 pl-4 md:pl-6 pt-2 pb-6 flex flex-col md:flex-row md:items-start gap-4 animate-in slide-in-from-top-2 duration-200">
                                    <span className="text-xs font-bold text-gray-800 shrink-0 mt-1.5">
                                        Materials ({itemsCount}):
                                    </span>
                                    <div className="flex flex-wrap gap-2">
                                        {itemsList.map((item: any, i: number) => (
                                            <div
                                                key={i}
                                                className={`text-xs px-2.5 py-1 rounded-md font-medium ${hitItems.has(i)
                                                    ? "bg-yellow-200 text-gray-900 ring-1 ring-yellow-500"
                                                    : "bg-[#EBE9F8] text-gray-700"
                                                    }`}
                                            >
                                                {item.item_name}
                                            </div>
                                        ))}
                                    </div>
                                </div>
                            )}
                        </div>
                    );
                })}
            </div>

            <AlertDialog open={deleteDialogState.isOpen} onOpenChange={(open) => setDeleteDialogState(prev => ({ ...prev, isOpen: open }))}>
                <AlertDialogContent>
                    <AlertDialogHeader>
                        <AlertDialogTitle>Are you absolutely sure?</AlertDialogTitle>
                        <AlertDialogDescription>
                            This action cannot be undone. This will permanently delete the Material Plan.
                        </AlertDialogDescription>
                    </AlertDialogHeader>
                    <AlertDialogFooter>
                        <AlertDialogCancel>Cancel</AlertDialogCancel>
                        <AlertDialogAction onClick={confirmDelete} className="bg-red-600 hover:bg-red-700">
                            Delete
                        </AlertDialogAction>
                    </AlertDialogFooter>
                </AlertDialogContent>
            </AlertDialog>
        </div>
    );
};
