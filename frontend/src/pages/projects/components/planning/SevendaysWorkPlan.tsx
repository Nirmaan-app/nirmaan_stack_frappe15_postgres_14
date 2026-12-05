

import React, { useMemo, useState, useEffect } from "react";
import { useWorkPlanData, useProjectDocForWorkPlan, WorkPlanItem, WorkPlanDoc } from "@/pages/projects/data/work-plan/useWorkPlanQueries";
import { useDeleteWorkPlan } from "@/pages/projects/data/work-plan/useWorkPlanMutations";
import { format, addDays, startOfDay, parseISO } from "date-fns";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { AlertCircle, Loader2, ChevronDown, ChevronUp, Pencil, Trash2, Download, Play, Flag, Activity, TrendingUp, Target, Zap, MessageCircle, Search, X, ChevronsDownUp, ChevronsUpDown } from "lucide-react";
import { searchWords } from "@/utils/searchWords";
import { filterActivitiesBySearch } from "@/utils/workPlan/activitySearch";
import { allCollapsed, loadCollapsedHeaders, saveCollapsedHeaders, toggleAllHeaders, toggleHeader as toggleCollapsed } from "@/utils/workPlan/collapsedHeaders";
// ... (existing imports)


import { ProgressCircle } from "@/components/ui/ProgressCircle";
import { CreateWorkplantask } from "./CreateWorkplantask";
import { WorkPlanOverview } from "./WorkPlanOverview";
import { ProjectManagerEditWorkPlanDialog } from "./ProjectManagerEditWorkPlanDialog";
import { PlanningDurationFilter } from "./PlanningDurationFilter";
import { SimpleFacetedFilter } from "@/pages/projects/components/SimpleFacetedFilter";
import { WORK_PLAN_STATUSES, completedNeedsAllTime, filterActivitiesByStatus } from "@/utils/workPlan/activityStatusFilter";
import { parseStatusParam, statusParamOf } from "@/utils/statusFilterParam";
import { DateRange } from "react-day-picker";


import { useToast } from "@/components/ui/use-toast";
import { useUrlParam } from "@/hooks/useUrlParam";
import { urlStateManager } from "@/utils/urlStateManager";
import { Button } from "@/components/ui/button";
import { useUserData } from "@/hooks/useUserData";
import { EditMilestoneDialog } from "./EditMilestoneDialog";
import { downloadProjectPrintFormatPdf } from "@/pages/projects/data/tab/planning/useProjectPlanningDownloadApi";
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
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Checkbox } from "@/components/ui/checkbox";
import { ADMIN_PROFILE, DEVELOPER_PROFILE } from "@/constants/roles";

interface SevendaysWorkPlanProps {
    projectId: string;
    isOverview?: boolean;
    projectName?: string;
}

export { type WorkPlanItem, type WorkPlanDoc };

/** The Planned Activities Status filter's options. */
const STATUS_OPTIONS = WORK_PLAN_STATUSES.map((status) => ({ label: status, value: status }));

export const getColorForProgress = (value: number): string => {
    const val = Math.round(value);
    if (isNaN(val)) return "text-gray-500";
    if (val === 0) return "text-gray-400";
    if (val < 50) return "text-red-600";
    if (val < 75) return "text-yellow-600";
    if (val < 100) return "text-green-600";
    return "text-green-500";
};

// Format date as dd-MMM-yyyy (e.g., 15-Jan-2024)
const formatDate = (dateStr: string | undefined | null): string => {
    if (!dateStr) return '—';
    try {
        return format(new Date(dateStr), 'dd-MMM-yyyy');
    } catch {
        return dateStr;
    }
};

// Mobile Card Component for Milestone
const MilestoneCard = ({ item, onAddTask, onEditMilestone, isOverview, isProjectManager }: {
    item: WorkPlanItem,
    onAddTask: (item: WorkPlanItem) => void,
    onEditMilestone: (item: WorkPlanItem) => void,
    isOverview?: boolean,
    isProjectManager?: boolean
}) => {
    return (
        <div className="bg-white border border-gray-200 rounded-lg p-4 space-y-3">
            {/* Title Row */}
            <div className="flex items-start justify-between gap-2">
                <h4 className="font-semibold text-gray-900 text-sm leading-tight flex-1">
                    {item.work_milestone_name}
                </h4>
                {!isOverview && !isProjectManager && (
                    <button
                        className="flex-shrink-0 p-1.5 text-gray-400 hover:text-blue-600 hover:bg-blue-50 rounded transition-all"
                        onClick={() => onEditMilestone(item)}
                        title="Edit Milestone"
                    >
                        <Pencil className="h-3.5 w-3.5" />
                    </button>
                )}
            </div>

            {/* Status & Progress Row */}
            <div className="flex items-center justify-between">
                <span
                    className={`inline-flex items-center justify-center h-6 rounded-full px-2.5 text-[11px] font-medium whitespace-nowrap ${item.status === "Completed"
                        ? "bg-green-100 text-green-800 border border-green-200"
                        : item.status === "WIP" || item.status === "In Progress"
                            ? "bg-orange-100 text-orange-800 border border-orange-200"
                            : item.status === "Not Started"
                                ? "bg-red-100 text-red-800 border border-red-200"
                                : "bg-gray-100 text-gray-800 border border-gray-200"
                        }`}
                >
                    {item.status}
                </span>
                <div className="flex items-center gap-2">
                    <ProgressCircle
                        value={item.progress}
                        className={`size-9 ${getColorForProgress(item.progress)}`}
                        textSizeClassName="text-[9px]"
                    />
                </div>
            </div>

            {/* Dates Row */}
            <div className="flex items-center gap-4 text-xs">
                <div className="flex items-center gap-1.5">
                    <Play className="h-3 w-3 text-gray-400" />
                    <span className="text-gray-500">Start:</span>
                    <span className="font-semibold text-gray-700">
                        {item.expected_starting_date ? formatDate(item.expected_starting_date) : "NA"}
                    </span>
                </div>
                <div className="flex items-center gap-1.5">
                    <Flag className="h-3 w-3 text-gray-400" />
                    <span className="text-gray-500">End:</span>
                    <span className="font-semibold text-gray-700">
                        {item.expected_completion_date ? formatDate(item.expected_completion_date) : "NA"}
                    </span>
                </div>
            </div>

            {/* Add Task Button */}
            {!isOverview && !isProjectManager && (
                <button
                    className="w-full flex items-center justify-center rounded-md border border-gray-300 bg-gray-50 px-3 py-2 text-xs font-medium text-gray-700 hover:bg-gray-100 transition-colors"
                    onClick={() => onAddTask(item)}
                >
                    <span className="mr-1 text-lg leading-none">+</span> Add Task
                </button>
            )}
        </div>
    );
};

const MilestoneRow = ({ item, onAddTask, onEditTask, onDeleteTask, onEditMilestone, isOverview, isProjectManager }: {
    item: WorkPlanItem,
    onAddTask: (item: WorkPlanItem) => void,
    onEditTask: (plan: WorkPlanDoc, item: WorkPlanItem) => void,
    onDeleteTask: (planName: string) => void,
    onEditMilestone: (item: WorkPlanItem) => void,
    isOverview?: boolean,
    isProjectManager?: boolean
}) => {
    // Default to expanded for Project Managers
    const [isExpanded, setIsExpanded] = useState(isProjectManager || false);
    const workPlans = item.work_plan_doc || [];
    const hasWorkPlans = workPlans.length > 0;

    return (
        <>
            {/* Desktop Table Row - Hidden on mobile/tablet */}
            <tr className="hover:bg-gray-50/50 hidden lg:table-row">
                <td className="px-4 py-3 text-gray-700 border-b-0">
                    <div className="font-medium text-gray-900">{item.work_milestone_name}</div>
                </td>
                <td className="px-4 py-3 border-b-0 text-center">
                    <span
                        className={`inline-flex items-center justify-center h-6 min-w-[100px] w-fit rounded-full px-3 text-xs font-medium whitespace-nowrap ${item.status === "Completed"
                            ? "bg-green-100 text-green-800 border border-green-200"
                            : item.status === "WIP" || item.status === "In Progress"
                                ? "bg-orange-100 text-orange-800 border border-orange-200"
                                : item.status === "Not Started"
                                    ? "bg-red-100 text-red-800 border border-red-200"
                                    : "bg-gray-100 text-gray-800 border border-gray-200"
                            }`}
                    >
                        {item.status}
                        {!isOverview && !isProjectManager && (
                            <button
                                className="ml-2 p-1 text-gray-400 hover:text-blue-600 hover:bg-blue-50  transition-all inline-flex items-center"
                                onClick={(e) => {
                                    e.stopPropagation();
                                    onEditMilestone(item);
                                }}
                                title="Edit Milestone"
                            >
                                <Pencil className="h-3 w-3" />
                            </button>
                        )}
                    </span>

                </td>

                <td className="px-4 py-3 text-gray-700 border-b-0 text-center">
                    <div className="flex items-center justify-center gap-2">
                        <ProgressCircle
                            value={item.progress}
                            className={`size-10 ${getColorForProgress(item.progress)}`}
                            textSizeClassName="text-[10px]"
                        />
                    </div>
                </td>
                <td className="px-4 py-3 text-xs font-medium text-gray-700 border-b-0 text-center">
                    {item.expected_starting_date ? (
                        <span className="text-red-600 font-bold">{formatDate(item.expected_starting_date)}</span>
                    ) : "NA"}
                </td>
                <td className="px-4 py-3 text-xs font-medium text-gray-700 border-b-0 text-center">
                    {item.expected_completion_date ? (
                        <span className="text-red-600 font-bold">{formatDate(item.expected_completion_date)}</span>
                    ) : "NA"}
                </td>
                {!isOverview && !isProjectManager && (
                    <td className="px-4 py-3 border-b-0">
                        <button
                            className="flex items-center rounded-md border border-gray-300 bg-white px-3 py-1 text-xs font-medium text-gray-700 shadow-sm hover:bg-gray-50 transition-colors"
                            onClick={() => onAddTask(item)}
                        >
                            <span className="mr-1 text-lg leading-none">+</span> Add Task
                        </button>
                    </td>
                )}
            </tr>

            {/* Mobile/Tablet Card Row - Shown on mobile and tablet */}
            <tr className="lg:hidden">
                <td colSpan={(isOverview || isProjectManager) ? 5 : 6} className="p-2 border-b border-gray-100">
                    <MilestoneCard
                        item={item}
                        onAddTask={onAddTask}
                        onEditMilestone={onEditMilestone}
                        isOverview={isOverview}
                        isProjectManager={isProjectManager}
                    />
                </td>
            </tr>
            {hasWorkPlans && (
                <tr>
                    <td colSpan={(isOverview || isProjectManager) ? 5 : 6} className="pb-2 pt-0 m-0 p-0">
                        <div className="rounded-md border-b bg-blue-50/30">
                            <button
                                className="flex w-full items-center justify-between px-4 py-2 text-sm text-blue-800 hover:bg-blue-50"
                                onClick={() => setIsExpanded(!isExpanded)}
                            >
                                <div className="flex items-center gap-2 font-semibold">
                                    Planned Activities
                                    <span className="inline-flex items-center justify-center h-5 w-5 rounded-full bg-blue-700 text-white text-[10px] font-bold">
                                        {workPlans.length}
                                    </span>
                                </div>
                                {isExpanded ? <ChevronUp className="h-4 w-4" /> : <ChevronDown className="h-4 w-4" />}
                            </button>

                            {isExpanded && (
                                <div className="space-y-2 p-4">
                                    {/* Header Row */}
                                    {/* <div className="grid grid-cols-[1fr_1fr_2fr_auto] divide-x divide-gray-100 items-center rounded-t-lg bg-gray-50 border border-gray-200 text-[10px] font-bold text-gray-500 uppercase tracking-wider">
                                        <div className="p-3"></div>
                                        <div className="flex items-center justify-center gap-8 p-3">
                                            <span className="w-[80px] text-center">End Date</span>
                                            <span className="w-[80px] text-center">Start Date</span>
                                        </div>
                                        <div className="flex items-center justify-center gap-8 p-3">
                                            <span className="w-[70px] text-center">Status</span>
                                            <span className="w-[60px] text-center">Percentage</span>
                                            <span className="text-center">Estimated Completion Date</span>
                                        </div>
                                        <div className="p-3 text-center">Action</div>
                                    </div> */}
                                    {/* Data Rows - Enterprise Minimalist Cards with Labels */}
                                    {workPlans.map((plan) => {
                                        const progressNum = parseInt(String(plan.wp_progress || '0'), 10);

                                        return (
                                            <div
                                                key={plan.name}
                                                className="relative bg-white border border-gray-150 rounded-lg hover:border-gray-200 transition-colors"
                                            >
                                                {/* Two-row layout: Title row + Data row */}
                                                <div className="px-4 py-3 border-b border-gray-100 max-w-full overflow-hidden">
                                                    <h4 className="text-sm font-semibold text-gray-900 leading-tight break-words" title={plan.wp_title}>
                                                        {plan.wp_title}
                                                    </h4>
                                                    {plan.wp_description && (
                                                        <p className="mt-1.5 text-xs text-gray-500 leading-relaxed break-words whitespace-pre-line overflow-hidden">
                                                            <span className="font-medium text-amber-600">Note:</span>{" "}
                                                            {plan.wp_description}
                                                        </p>
                                                    )}
                                                </div>

                                                {/* Data Fields Row - Two Sections (Responsive: stack on mobile/tablet, horizontal on desktop) */}
                                                <div className="flex flex-col lg:flex-row lg:items-stretch">
                                                    {/* SECTION 1: Admin/Lead Defined - Planning Dates */}
                                                    <div className="flex flex-col lg:flex-row lg:items-center bg-blue-50/40 border-b-2 lg:border-b-0 lg:border-r-2 border-blue-100">
                                                        {/* Section Label - Horizontal on mobile/tablet, Vertical on desktop */}
                                                        <div className="hidden lg:block px-2 py-2.5 border-r border-blue-100/50">
                                                            <div className="text-[9px] font-semibold text-blue-600 uppercase tracking-wider whitespace-nowrap [writing-mode:vertical-lr] rotate-180">
                                                                Planned
                                                            </div>
                                                        </div>
                                                        {/* Mobile/Tablet Section Header */}
                                                        <div className="lg:hidden w-full px-3 py-1.5 border-b border-blue-100/50 bg-blue-100/30">
                                                            <span className="text-[10px] font-semibold text-blue-600 uppercase tracking-wider">
                                                                Planned
                                                            </span>
                                                        </div>

                                                        {/* Start & End Dates - Grid on mobile/tablet, Flex on desktop */}
                                                        <div className="flex-1 grid grid-cols-2 lg:flex lg:items-center">
                                                            {/* Start Date */}
                                                            <div className="px-3 lg:px-4 py-2 lg:py-2.5 text-center border-r border-blue-100/50">
                                                                <div className="flex items-center justify-center gap-1 text-[10px] font-medium text-blue-500 uppercase tracking-wider mb-1">
                                                                    <Play className="h-2.5 w-2.5" />
                                                                    <span>Start</span>
                                                                </div>
                                                                <div className="text-xs font-semibold text-gray-700 tabular-nums">
                                                                    {formatDate(plan.wp_start_date)}
                                                                </div>
                                                            </div>

                                                            {/* End Date */}
                                                            <div className="px-3 lg:px-4 py-2 lg:py-2.5 text-center">
                                                                <div className="flex items-center justify-center gap-1 text-[10px] font-medium text-blue-500 uppercase tracking-wider mb-1">
                                                                    <Flag className="h-2.5 w-2.5" />
                                                                    <span>End</span>
                                                                </div>
                                                                <div className="text-xs font-semibold text-gray-700 tabular-nums">
                                                                    {formatDate(plan.wp_end_date)}
                                                                </div>
                                                            </div>
                                                        </div>
                                                    </div>

                                                    {/* SECTION 2: Project Team Reported - Execution Status (Status-dependent colors) */}
                                                    {(() => {
                                                        // Status-based color scheme
                                                        const statusColors = {
                                                            'Completed': {
                                                                bg: 'bg-emerald-50/50',
                                                                border: 'border-emerald-200/50',
                                                                text: 'text-emerald-600',
                                                                mobileBg: 'bg-emerald-100/30',
                                                            },
                                                            'In Progress': {
                                                                bg: 'bg-amber-50/50',
                                                                border: 'border-amber-200/50',
                                                                text: 'text-amber-600',
                                                                mobileBg: 'bg-amber-100/30',
                                                            },
                                                            'Pending': {
                                                                bg: 'bg-red-50/50',
                                                                border: 'border-red-200/50',
                                                                text: 'text-red-600',
                                                                mobileBg: 'bg-red-100/30',
                                                            },
                                                            'Not Started': {
                                                                bg: 'bg-red-50/50',
                                                                border: 'border-red-200/50',
                                                                text: 'text-red-600',
                                                                mobileBg: 'bg-red-100/30',
                                                            },
                                                            'On Hold': {
                                                                bg: 'bg-gray-100/50',
                                                                border: 'border-gray-200/50',
                                                                text: 'text-gray-500',
                                                                mobileBg: 'bg-gray-100/50',
                                                            },
                                                        };
                                                        const colors = statusColors[plan.wp_status as keyof typeof statusColors] || statusColors['Pending'];

                                                        return (
                                                            <div className={`flex-1 flex flex-col lg:flex-row lg:items-center ${colors.bg}`}>
                                                                {/* Section Label - Vertical on desktop only */}
                                                                <div className={`hidden lg:block px-2 py-2.5 border-r ${colors.border}`}>
                                                                    <div className={`text-[9px] font-semibold ${colors.text} uppercase tracking-wider whitespace-nowrap [writing-mode:vertical-lr] rotate-180`}>
                                                                        Tracked
                                                                    </div>
                                                                </div>
                                                                {/* Mobile/Tablet Section Header */}
                                                                <div className={`lg:hidden w-full px-3 py-1.5 border-b ${colors.border} ${colors.mobileBg}`}>
                                                                    <span className={`text-[10px] font-semibold ${colors.text} uppercase tracking-wider`}>
                                                                        Tracked
                                                                    </span>
                                                                </div>

                                                                {/* Status, Progress, Est. Completion - Grid on mobile/tablet, Flex on desktop */}
                                                                <div className="flex-1 grid grid-cols-3 lg:flex lg:items-center">
                                                                    {/* Status */}
                                                                    <div className={`px-2 lg:px-4 py-2 lg:py-2.5 text-center border-r ${colors.border} lg:flex-1`}>
                                                                        <div className={`flex items-center justify-center gap-1 text-[9px] lg:text-[10px] font-medium ${colors.text} uppercase tracking-wider mb-1`}>
                                                                            <Activity className="h-2.5 w-2.5" />
                                                                            <span className="hidden sm:inline">Status</span>
                                                                        </div>
                                                                        <div className="flex items-center justify-center gap-1.5">
                                                                            <span className={`inline-flex items-center px-1.5 lg:px-2 py-0.5 text-[10px] lg:text-[11px] font-medium rounded ${plan.wp_status === 'Completed' ? 'bg-emerald-100 text-emerald-700' :
                                                                                    plan.wp_status === 'In Progress' ? 'bg-amber-100 text-amber-700' :
                                                                                        plan.wp_status === 'Pending' || plan.wp_status === 'Not Started' ? 'bg-red-100 text-red-700' :
                                                                                            plan.wp_status === 'On Hold' ? 'bg-gray-200 text-gray-600' :
                                                                                                'bg-red-100 text-red-700'
                                                                                }`}>
                                                                                {plan.wp_status || 'Pending'}
                                                                            </span>
                                                                            {plan.wp_status === 'On Hold' && plan.wp_remarks && (
                                                                                <Popover>
                                                                                    <PopoverTrigger asChild>
                                                                                        <div
                                                                                            className="flex-shrink-0 text-red-500 hover:text-red-600 flex items-center justify-center cursor-pointer p-1 rounded hover:bg-red-50 transition-colors"
                                                                                            onClick={(e) => e.stopPropagation()}
                                                                                        >
                                                                                            <MessageCircle className="h-3.5 w-3.5" />
                                                                                        </div>
                                                                                    </PopoverTrigger>
                                                                                    <PopoverContent
                                                                                        align="center"
                                                                                        sideOffset={8}
                                                                                        onClick={(e) => e.stopPropagation()}
                                                                                    >
                                                                                        <div className="space-y-2">
                                                                                            <p className="text-[10px] font-bold text-gray-600 uppercase tracking-wide pb-1.5 border-b border-gray-300">Remarks</p>
                                                                                            <p className="text-xs leading-relaxed font-normal break-words text-gray-700">{plan.wp_remarks}</p>
                                                                                        </div>
                                                                                    </PopoverContent>
                                                                                </Popover>
                                                                            )}
                                                                        </div>
                                                                    </div>

                                                                    {/* Progress */}
                                                                    <div className={`px-2 lg:px-4 py-2 lg:py-2.5 text-center border-r ${colors.border} lg:flex-1`}>
                                                                        <div className={`flex items-center justify-center gap-1 text-[9px] lg:text-[10px] font-medium ${colors.text} uppercase tracking-wider mb-1`}>
                                                                            <TrendingUp className="h-2.5 w-2.5" />
                                                                            <span className="hidden sm:inline">Progress</span>
                                                                        </div>
                                                                        <div className="flex items-center justify-center gap-1 lg:gap-2">
                                                                            <div className="w-6 lg:w-10 h-1.5 bg-gray-200 rounded-full overflow-hidden">
                                                                                <div
                                                                                    className={`h-full rounded-full ${progressNum >= 100 ? 'bg-emerald-500' :
                                                                                        progressNum >= 50 ? 'bg-amber-500' :
                                                                                            progressNum > 0 ? 'bg-sky-500' :
                                                                                                'bg-gray-300'
                                                                                        }`}
                                                                                    style={{ width: `${Math.min(progressNum, 100)}%` }}
                                                                                />
                                                                            </div>
                                                                            <span className="text-[10px] lg:text-xs font-bold text-gray-700 tabular-nums">
                                                                                {plan.wp_progress || '0'}%
                                                                            </span>
                                                                        </div>
                                                                    </div>

                                                                    {/* Est. Completion */}
                                                                    <div className="px-2 lg:px-4 py-2 lg:py-2.5 text-center lg:flex-1">
                                                                        <div className={`flex items-center justify-center gap-1 text-[9px] lg:text-[10px] font-medium ${colors.text} uppercase tracking-wider mb-1`}>
                                                                            <Target className="h-2.5 w-2.5" />
                                                                            <span className="hidden sm:inline">Est.</span>
                                                                        </div>
                                                                        <div className="text-[10px] lg:text-xs font-semibold text-gray-700 tabular-nums">
                                                                            {formatDate(plan.wp_estimate_completion_date)}
                                                                        </div>
                                                                    </div>
                                                                </div>
                                                            </div>
                                                        );
                                                    })()}

                                                    {/* Actions - Neutral Section (Full width on mobile/tablet) */}
                                                    {!isOverview && (
                                                        <div className="px-3 lg:px-4 py-2 lg:py-2.5 text-center bg-gray-50 border-t lg:border-t-0 lg:border-l border-gray-200">
                                                            <div className="hidden lg:flex items-center justify-center gap-1 text-[10px] font-medium text-gray-400 uppercase tracking-wider mb-1">
                                                                <Zap className="h-2.5 w-2.5" />
                                                                <span>Action</span>
                                                            </div>
                                                            <div className="flex items-center justify-center gap-2 lg:gap-1">
                                                                <button
                                                                    className="inline-flex items-center gap-1 px-3 lg:px-2 py-1.5 lg:py-1 text-[11px] font-medium text-white bg-blue-600 hover:bg-blue-700 rounded transition-colors"
                                                                    onClick={() => onEditTask(plan, item)}
                                                                    title="Update Task"
                                                                >
                                                                    <Pencil className="h-3 w-3" />
                                                                    Update
                                                                </button>
                                                                {!isProjectManager && (
                                                                    <button
                                                                        className="p-1 text-gray-400 hover:text-red-600 hover:bg-red-50 rounded transition-colors"
                                                                        onClick={() => onDeleteTask(plan.name)}
                                                                        title="Delete"
                                                                    >
                                                                        <Trash2 className="h-3.5 w-3.5" />
                                                                    </button>
                                                                )}
                                                            </div>
                                                        </div>
                                                    )}
                                                </div>
                                            </div>
                                        );
                                    })}
                                </div>
                            )}
                        </div>
                    </td>
                </tr>
            )}
            {/* Visual Separator between milestones */}
            <tr className="h-3 bg-transparent">
                <td colSpan={(isOverview || isProjectManager) ? 5 : 6} className="p-0 border-b-2 border-dashed border-gray-200/60" />
            </tr>
        </>
    );
};

export const SevendaysWorkPlan = ({
    projectId,
    isOverview,
    projectName,
}: SevendaysWorkPlanProps) => {

    const { role } = useUserData();
    const isProjectManager = role === "Nirmaan Project Manager Profile";

    const canViewEmptyZones = useMemo(() => {
        const allowedRoles = [
            ADMIN_PROFILE,
            DEVELOPER_PROFILE,
            "Nirmaan PMO Executive Profile",
            "Nirmaan Project Lead Profile"
        ];
        return allowedRoles.includes(role || "");
    }, [role]);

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

    const [isBufferDialogOpen, setIsBufferDialogOpen] = useState(false);
    // Track which zone we are doing the buffer export for (undefined = All, string = specific zone)
    const [bufferTargetZone, setBufferTargetZone] = useState<string | undefined>(undefined);

    const [bufferDays, setBufferDays] = useState<number | string>("");
    const [addToStart, setAddToStart] = useState<boolean>(true);
    const [addToEnd, setAddToEnd] = useState<boolean>(true);
    const [isMainExpanded, _setIsMainExpanded] = useState(true);

    const { toast } = useToast();
    const { deleteWorkPlan } = useDeleteWorkPlan();

    // --- View Tab State (Activities | Work Milestones) ---
    const planningViewParam = useUrlParam("planningView");
    const activeView: "activities" | "milestones" =
        planningViewParam === "milestones" ? "milestones" : "activities";

    const handleViewChange = (view: "activities" | "milestones") => {
        urlStateManager.updateParam("planningView", view);
    };

    // The date and status filters belong to the Planned Activities view (Overview shows only that view).
    // The Milestones view lists every activity, so it is fetched without dates and never status-filtered.
    const showActivityFilters = isOverview || activeView === "activities";

    // --- Status Filter (Planned Activities; nothing picked = every status) ---
    const planningStatusParam = useUrlParam("planningStatus");
    const selectedStatuses = useMemo(
        () => new Set<string>(parseStatusParam(planningStatusParam, WORK_PLAN_STATUSES)),
        [planningStatusParam]
    );
    const handleStatusChange = (statuses: Set<string>) => {
        urlStateManager.updateParam("planningStatus", statusParamOf(statuses, WORK_PLAN_STATUSES));
    };
    const statusFilterActive = showActivityFilters && selectedStatuses.size > 0;

    // --- Search (Planned Activities view only: header, milestone, title, description, Note) ---
    // The input's own state is the source of truth, seeded once from the URL and written back to it
    // (`planningSearch`) so a searched link can be shared. It is not read back through useUrlParam, whose
    // on-mount re-read would restore a stale value after a remount.
    // Overview keeps its own search, off the URL: it neither picks up the Planning tab's search nor leaves one there.
    const [searchText, setSearchText] = useState(() => (isOverview ? "" : urlStateManager.getParam("planningSearch") ?? ""));
    const handleSearchChange = (value: string) => {
        setSearchText(value);
        if (!isOverview) urlStateManager.updateParam("planningSearch", value.trim() ? value : null);
    };
    // The search box sits with the activity filters (Planned Activities view, and Overview). The Milestones view
    // shows none, so it must not filter by a search left in the URL.
    const showSearch = showActivityFilters;
    const words = useMemo(() => (showSearch ? searchWords(searchText) : []), [showSearch, searchText]);
    const searchActive = words.length > 0;

    const { data: result, error, isLoading: loading, mutate } = useWorkPlanData(
        projectId,
        showActivityFilters && startDate ? format(startDate, "yyyy-MM-dd") : undefined,
        showActivityFilters && endDate ? format(endDate, "yyyy-MM-dd") : undefined
    );

    // What the screen shows: the fetched data, narrowed by the status filter and the search in the Planned
    // Activities view. Every count (zone badges, header badges, empty states) reads this, so they follow both.
    const workPlanData = useMemo(() => {
        const data = result?.message?.data;
        if (!data || !showActivityFilters) return data;
        return filterActivitiesBySearch(filterActivitiesByStatus(data, selectedStatuses), words);
    }, [result, showActivityFilters, selectedStatuses, words]);

    const { data: projectDoc } = useProjectDocForWorkPlan(projectId);
    const zones: string[] = useMemo(() => {
        if (!projectDoc?.project_zones) return [];
        return projectDoc.project_zones.map((z: any) => z.zone_name).sort();
    }, [projectDoc]);

    const zoneCounts = useMemo(() => {
        const counts: Record<string, number> = {};
        if (workPlanData) {
            Object.values(workPlanData).forEach((items) => {
                items.forEach((item) => {
                    const zone = item.zone;
                    const count = item.work_plan_doc?.length || 0;
                    if (count > 0 && zone) {
                        counts[zone] = (counts[zone] || 0) + count;
                    }
                });
            });
        }
        return counts;
    }, [workPlanData]);

    const urlZone = useUrlParam("planningZone");

    // Derived state from URL or fallback
    const [activeZone, setActiveZone] = useState<string>("");

    // Effect to sync local state with URL and handle defaults
    useEffect(() => {
        if (zones.length > 0) {
            // If URL has valid zone, use it
            if (urlZone && zones.includes(urlZone)) {
                setActiveZone(urlZone);
            }
            // If URL has no zone or invalid zone, default to first zone and update URL
            else if (!urlZone || !zones.includes(urlZone)) {
                const defaultZone = zones[0];
                setActiveZone(defaultZone);
                if (urlZone !== defaultZone) {
                    urlStateManager.updateParam("planningZone", defaultZone);
                }
            }
        }
    }, [zones, urlZone]);

    const handleZoneChange = (zone: string) => {
        setActiveZone(zone);
        urlStateManager.updateParam("planningZone", zone);
    };

    // Folded work headers, shared by both views and remembered per project in this browser.
    const [collapsedHeaders, setCollapsedHeaders] = useState<Set<string>>(() => loadCollapsedHeaders(projectId));
    const updateCollapsed = (next: Set<string>) => {
        setCollapsedHeaders(next);
        saveCollapsedHeaders(projectId, next);
    };
    const toggleHeader = (header: string) => updateCollapsed(toggleCollapsed(collapsedHeaders, header));
    // While searching every matching header stays open (a fold would hide the hit), so the arrows do nothing then.
    const isHeaderExpanded = (header: string) => searchActive || !collapsedHeaders.has(header);

    const [editMilestoneState, setEditMilestoneState] = useState<{
        isOpen: boolean;
        item: WorkPlanItem | null;
    }>({
        isOpen: false,
        item: null,
    });

    const [createTaskState, setCreateTaskState] = useState<{
        isOpen: boolean;
        data: {
            project: string;
            zone: string;
            work_header: string;
            work_milestone: string;
        } | null;
        docName?: string;
        initialData?: {
            wp_title: string;
            wp_status: string;
            wp_start_date: string;
            wp_end_date: string;
            wp_description: string;
        };
    }>({
        isOpen: false,
        data: null,
    });

    const [pmEditDialogState, setPmEditDialogState] = useState<{
        isOpen: boolean;
        docName: string;
        initialData: {
            wp_title: string;
            wp_status: string;
            wp_start_date: string;
            wp_end_date: string;
            wp_description: string;
            wp_progress?: number;
            wp_estimate_completion_date?: string;
            wp_remarks?: string;
        } | null;
    }>({
        isOpen: false,
        docName: "",
        initialData: null,
    });

    const [deleteDialogState, setDeleteDialogState] = useState<{
        isOpen: boolean;
        planName: string | null;
    }>({
        isOpen: false,
        planName: null,
    });

    const handleAddTask = (item: WorkPlanItem) => {
        setCreateTaskState({
            isOpen: true,
            data: {
                project: projectId, // specific field name from props
                zone: item.zone,
                work_header: item.work_header,
                work_milestone: item.work_milestone_name,
            },
            docName: undefined,
            initialData: undefined
        });
    };

    const handleEditTask = (plan: WorkPlanDoc, item: WorkPlanItem) => {
        if (isProjectManager) {
            setPmEditDialogState({
                isOpen: true,
                docName: plan.name,
                initialData: {
                    wp_title: plan.wp_title,
                    wp_status: plan.wp_status,
                    wp_start_date: plan.wp_start_date,
                    wp_end_date: plan.wp_end_date,
                    wp_description: plan.wp_description,
                    wp_progress: plan.wp_progress ? parseFloat(String(plan.wp_progress)) : 0,
                    wp_estimate_completion_date: plan.wp_estimate_completion_date,
                    wp_remarks: plan.wp_remarks
                }
            });
        } else {
            setCreateTaskState({
                isOpen: true,
                data: {
                    project: projectId,
                    zone: item.zone,
                    work_header: item.work_header,
                    work_milestone: item.work_milestone_name,
                },
                docName: plan.name,
                initialData: {
                    wp_title: plan.wp_title,
                    wp_status: plan.wp_status,
                    wp_start_date: plan.wp_start_date,
                    wp_end_date: plan.wp_end_date,
                    wp_description: plan.wp_description
                }
            });
        }
    };

    const handleDeleteTask = (planName: string) => {
        setDeleteDialogState({
            isOpen: true,
            planName: planName,
        });
    };

    const handleEditMilestone = (item: WorkPlanItem) => {
        setEditMilestoneState({
            isOpen: true,
            item: item,
        });
    };

    const confirmDelete = async () => {
        const planName = deleteDialogState.planName;
        if (planName) {
            try {
                await deleteWorkPlan(planName);
                toast({
                    title: "Success",
                    description: "Task deleted successfully",
                    variant: "success",
                });
                mutate();
            } catch (error: any) {
                toast({
                    title: "Error",
                    description: error.message || "Failed to delete task",
                    variant: "destructive",
                });
            } finally {
                setDeleteDialogState({ isOpen: false, planName: null });
            }
        }
    };

    const [isDownloading, setIsDownloading] = useState(false);
    const [isBufferDownloading, setIsBufferDownloading] = useState(false);

    // Downloads follow the Planned Activities filters: the date (as before) and the Status, read by both Work Plan
    // print formats as `wp_status`. Nothing picked sends nothing, so the PDF holds every status, as before.
    const downloadStatusParam = statusParamOf(selectedStatuses, WORK_PLAN_STATUSES) ?? "";

    // Refactored download logic to accept dates
    const performDownload = async (downloadStartDate: Date | undefined, downloadEndDate: Date | undefined, zone: string | undefined) => {
        setIsDownloading(true);
        try {
            await downloadProjectPrintFormatPdf({
                projectId,
                projectName: projectName || projectId,
                formatName: "Project Work Plan",
                startDate: downloadStartDate ? format(downloadStartDate, "yyyy-MM-dd") : undefined,
                endDate: downloadEndDate ? format(downloadEndDate, "yyyy-MM-dd") : undefined,
                zone,
                filePrefix: "WorkPlan",
                extraParams: { wp_status: downloadStatusParam },
            });
        } catch (error) {
            console.error("Download failed:", error);
            toast({
                title: "Download Failed",
                description: "Could not download the Work Plan PDF. Please check if the Print Format exists.",
                variant: "destructive",
            });
        } finally {
            setIsDownloading(false);
        }
    };

    const handleDownloadAll = (e: React.MouseEvent) => {
        e.stopPropagation();
        // Export ALL zones
        performDownload(startDate, endDate, undefined);
    };

    const handleDownloadZone = (e: React.MouseEvent) => {
        e.stopPropagation();
        // Export ACTIVE zone
        performDownload(startDate, endDate, activeZone);
    };

    const openBufferDialog = (e: React.MouseEvent, zone: string | undefined) => {
        e.stopPropagation();
        setBufferTargetZone(zone); // Store which zone (or All) we are exporting
        setBufferDays("");
        setAddToStart(true);
        setAddToEnd(true);
        setIsBufferDialogOpen(true);
    };

    const handleBufferDownload = async (start: Date | undefined, end: Date | undefined, days: number | string, toStart: boolean, toEnd: boolean) => {
        setIsBufferDownloading(true);
        try {
            await downloadProjectPrintFormatPdf({
                projectId,
                projectName: projectName || projectId,
                formatName: "Project Work Plan Buffered",
                startDate: start ? format(start, "yyyy-MM-dd") : undefined,
                endDate: end ? format(end, "yyyy-MM-dd") : undefined,
                zone: bufferTargetZone,
                filePrefix: "WorkPlan",
                extraParams: {
                    buffer_days: String(days),
                    add_to_start: String(toStart),
                    add_to_end: String(toEnd),
                    wp_status: downloadStatusParam,
                },
            });
        } catch (error) {
            console.error("Buffer download failed:", error);
            toast({
                title: "Download Failed",
                description: "Could not download the Buffer Work Plan PDF.",
                variant: "destructive",
            });
        } finally {
            setIsBufferDownloading(false);
            setIsBufferDialogOpen(false);
        }
    }

    const closeCreateTask = () => {
        setCreateTaskState((prev) => ({ ...prev, isOpen: false }));
    };

    if (loading) {
        return (
            <div className="flex h-40 w-full items-center justify-center">
                <Loader2 className="h-8 w-8 animate-spin text-primary" />
                <span className="ml-2 text-sm text-gray-500">Loading work plan...</span>
            </div>
        );
    }

    if (error) {
        return (
            <div className="rounded-md bg-red-50 p-4 text-sm text-red-500">
                <div className="flex items-center font-medium">
                    <AlertCircle className="mr-2 h-4 w-4" />
                    Error loading work plan
                </div>
                <div className="mt-1 pl-6">{error.message}</div>
            </div>
        );
    }

    let workHeaders = workPlanData ? Object.keys(workPlanData) : [];

    // Filter headers if isOverview is true OR if user is Project Manager
    if ((isOverview || isProjectManager) && workPlanData) {
        workHeaders = workHeaders.filter(header => {
            const items = workPlanData[header];
            // Keep header only if it has at least one item with planned activities
            return items?.some(item => item.work_plan_doc && item.work_plan_doc.length > 0);
        });
    }

    const hasData = workHeaders.length > 0;

    // For Project Managers, check if the selected zone has any plan activities
    let hasZoneData = hasData;
    if (isProjectManager && workPlanData && activeZone) {
        hasZoneData = workHeaders.some(header => {
            const items = workPlanData[header];
            return items?.some(item =>
                item.zone === activeZone &&
                item.work_plan_doc &&
                item.work_plan_doc.length > 0
            );
        });
    }

    let totalPlannedActivities = 0;
    if (workPlanData) {
        Object.values(workPlanData).forEach((items) => {
            const filteredItems = activeZone
                ? items.filter(item => item.zone === activeZone)
                : items;

            filteredItems.forEach((item) => {
                totalPlannedActivities += item.work_plan_doc?.length || 0;
            });
        });
    }

    // The milestones a header shows: in Overview, for a PM and in the Activities view only those with planned
    // activities; always only the active zone (the tabs enforce one; empty = every zone as a fallback).
    const itemsForHeader = (header: string): WorkPlanItem[] => {
        let items = workPlanData?.[header] || [];
        if (isOverview || isProjectManager || activeView === "activities") {
            items = items.filter(item => item.work_plan_doc && item.work_plan_doc.length > 0);
        }
        if (activeZone) {
            items = items.filter(item => item.zone === activeZone);
        }
        return items;
    };
    // The headers on screen now: what "Collapse all" / "Expand all" acts on.
    const shownHeaders = workHeaders.filter(header => itemsForHeader(header).length > 0);
    const everyShownCollapsed = allCollapsed(collapsedHeaders, shownHeaders);
    // The empty states' wording for the active filters ("… matching "duct" with the selected status").
    const filterPhrase =
        (searchActive ? ` matching "${searchText.trim()}"` : "") + (statusFilterActive ? " with the selected status" : "");

    // Completed activities never come back for a date range (`get_work_plan`), so picking Completed then needs a word.
    const showCompletedHint = showActivityFilters && completedNeedsAllTime(selectedStatuses, !!dateRange);

    return (
        <div className="space-y-4 md:space-y-6">
            <div className="overflow-hidden bg-white">
                {
                    <div
                        className="flex flex-col sm:flex-row sm:items-center justify-between bg-white py-2 gap-3"
                    >
                        <div className="flex items-center gap-3">
                            <h3 className="text-lg sm:text-xl font-bold text-gray-900">Work Plan</h3>
                        </div>
                        {/* GLOBAL EXPORT BUTTONS (ALL ZONES) */}
                        <div className="flex flex-col lg:flex-row items-stretch lg:items-center gap-2 pb-1 lg:pb-0">
                            <Button
                                variant="outline"
                                className="justify-center gap-2 h-9 text-sm border-red-200 text-red-600 hover:bg-red-50 hover:text-red-700 hover:border-red-300 border bg-white whitespace-nowrap"
                                onClick={(e) => openBufferDialog(e, undefined)}
                                disabled={isDownloading}
                                title="Client Export Buffered plan for ALL zones"
                            >
                                <Download className="h-4 w-4" />
                                <span>Client Download (All)</span>
                            </Button>
                            <Button
                                variant="outline"
                                className="justify-center gap-2 h-9 text-sm border-red-200 text-red-600 hover:bg-red-50 hover:text-red-700 hover:border-red-300 border bg-white whitespace-nowrap"
                                onClick={handleDownloadAll}
                                disabled={isDownloading}
                                title="Internal Export plan for ALL zones"
                            >
                                {isDownloading ? (
                                    <Loader2 className="h-4 w-4 animate-spin" />
                                ) : (
                                    <Download className="h-4 w-4" />
                                )}
                                <span>Internal Download (All)</span>
                            </Button>
                        </div>
                    </div>
                }
            </div>

            {zones.length > 0 && (
                <div className="border border-gray-200 rounded bg-[#F3F6F7] mb-4">
                    {/* Zone Tabs + Download Buttons — single row, wrap to next row when space runs out */}
                    <div className="flex flex-wrap items-start gap-x-4 gap-y-2 px-3 sm:px-4 py-2 sm:py-3">
                        {/* LEFT: Zone label + wrapping tabs */}
                        <div className="flex items-center gap-2 sm:gap-3 flex-1 min-w-0">
                            <span className="text-[10px] sm:text-xs font-medium text-gray-500 uppercase tracking-wide flex-shrink-0 self-start mt-1.5">
                                Zone
                            </span>
                            <div className="flex flex-wrap gap-1.5 flex-1">
                                {zones.filter(zone => (zoneCounts[zone] || 0) >= (canViewEmptyZones ? 0 : 1)).map((zone) => (
                                    <button
                                        key={zone}
                                        type="button"
                                        onClick={() => handleZoneChange(zone)}
                                        className={`px-2.5 sm:px-3 py-1 sm:py-1.5 text-xs sm:text-sm rounded transition-colors flex items-center gap-1.5 sm:gap-2 whitespace-nowrap ${activeZone === zone
                                            ? "bg-sky-500 text-white border border-sky-500"
                                            : "bg-white text-gray-700 border border-gray-200 hover:bg-gray-50"
                                            }`}
                                    >
                                        {zone}
                                        <span className={`flex h-4 w-4 sm:h-5 sm:w-5 items-center justify-center rounded-full text-[9px] sm:text-[10px] font-medium ${activeZone === zone
                                            ? "bg-white text-sky-600"
                                            : "bg-white text-gray-600"
                                            }`}>
                                            {zoneCounts[zone] || 0}
                                        </span>
                                    </button>
                                ))}
                            </div>
                        </div>

                        {/* RIGHT: Zone-specific Download Buttons — full row on mobile, side-by-side on larger screens */}
                        <div className="flex flex-col sm:flex-row flex-wrap gap-2 w-full lg:w-auto lg:flex-shrink-0">
                            <Button
                                variant="outline"
                                className="justify-center h-9 text-[10px] sm:text-xs lg:text-sm text-gray-600 gap-2 px-3 border-gray-300 w-full sm:w-auto sm:flex-1 lg:flex-initial min-w-0"
                                onClick={(e) => openBufferDialog(e, activeZone)}
                                disabled={isDownloading}
                                title={`Client Buffer Export ${activeZone}`}
                            >
                                <Download className="h-4 w-4 shrink-0" />
                                <span className="truncate">Client Download <span className="text-red-600 font-medium">{activeZone}</span></span>
                            </Button>
                            <Button
                                variant="outline"
                                className="justify-center h-9 text-[10px] sm:text-xs lg:text-sm text-gray-600 hover:text-blue-600 gap-2 px-3 w-full sm:w-auto sm:flex-1 lg:flex-initial min-w-0"
                                onClick={handleDownloadZone}
                                disabled={isDownloading}
                                title={`Internal Export ${activeZone} data`}
                            >
                                {isDownloading ? (
                                    <Loader2 className="h-4 w-4 animate-spin shrink-0" />
                                ) : (
                                    <Download className="h-4 w-4 shrink-0" />
                                )}
                                <span className="truncate">Internal Download <span className="text-red-600 font-medium">{activeZone}</span></span>
                            </Button>
                        </div>
                    </div>
                </div>
            )}

            {/* View Tabs (hidden in Overview) + the Planned Activities filters (date, status) on the right */}
            <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
            {!isOverview && (
                <div className="flex border rounded-md w-fit overflow-hidden border-[#D7D7EC] shadow-sm">
                    <button
                        type="button"
                        onClick={() => handleViewChange("activities")}
                        className={`inline-flex items-center gap-1.5 px-4 py-1.5 text-sm font-medium transition-colors border-r border-[#D7D7EC] ${activeView === "activities"
                                ? "bg-red-600 text-white"
                                : "bg-white text-gray-800 hover:bg-gray-50"
                            }`}
                    >
                        <Activity className="h-3.5 w-3.5" />
                        Planned Activities View
                    </button>
                    <button
                        type="button"
                        onClick={() => handleViewChange("milestones")}
                        className={`inline-flex items-center gap-1.5 px-4 py-1.5 text-sm font-medium transition-colors ${activeView === "milestones"
                                ? "bg-red-600 text-white"
                                : "bg-white text-gray-800 hover:bg-gray-50"
                            }`}
                    >
                        <Flag className="h-3.5 w-3.5" />
                        Milestones View
                    </button>
                </div>
            )}
            {(showActivityFilters || !isOverview) && (
                <div className="flex flex-wrap items-center gap-2 w-full sm:w-auto sm:ml-auto">
                    {showSearch && (
                        // On Overview a phone shares the line with the date + status filters, so the box adds no line.
                        <div className={isOverview ? "relative flex-1 min-w-[8rem] sm:flex-none sm:w-64" : "relative w-full sm:w-64"}>
                            <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-gray-400 pointer-events-none" />
                            <Input
                                value={searchText}
                                onChange={(e) => handleSearchChange(e.target.value)}
                                placeholder="Search task, milestone, note…"
                                aria-label="Search planned activities"
                                className="h-9 pl-8 pr-8 text-xs"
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
                    )}
                    {!isOverview && !searchActive && shownHeaders.length > 0 && (
                        <Button
                            type="button"
                            variant="outline"
                            size="sm"
                            className="h-9 gap-1.5 text-xs text-gray-700"
                            onClick={() => updateCollapsed(toggleAllHeaders(collapsedHeaders, shownHeaders))}
                        >
                            {everyShownCollapsed ? <ChevronsUpDown className="h-3.5 w-3.5" /> : <ChevronsDownUp className="h-3.5 w-3.5" />}
                            {everyShownCollapsed ? "Expand all" : "Collapse all"}
                        </Button>
                    )}
                    {showActivityFilters && (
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
                    )}
                </div>
            )}
            {showCompletedHint && (
                <p className="basis-full text-xs text-amber-700 sm:text-right">
                    Completed activities show only in All Time.
                </p>
            )}
            </div>

            {isMainExpanded && (
                <div className="p-2 space-y-4">
                    {/* Show different empty states based on role and zone */}
                    {isProjectManager && !hasZoneData ? (
                        <div className="rounded-lg border bg-blue-50 p-8 text-center text-gray-600">
                            <div className="text-lg font-medium mb-1">No Plan Activities</div>
                            <div className="text-sm">There are no planned activities{filterPhrase} available in <span className="font-semibold">{activeZone}</span> zone.</div>
                        </div>
                    ) : (showActivityFilters && totalPlannedActivities === 0 && (!isOverview || statusFilterActive || searchActive)) ? (
                        <div className="rounded-lg border bg-gray-50 p-8 text-center text-gray-500">
                            <div className="text-base font-medium text-gray-700 mb-1">
                                {searchActive
                                    ? `No activities match "${searchText.trim()}"`
                                    : statusFilterActive ? "No activities match the selected status" : "No activities here now"}
                            </div>
                            <div className="text-sm">No planned activities{filterPhrase} found{activeZone ? <> in <span className="font-semibold">{activeZone}</span> zone</> : ""}.</div>
                        </div>
                    ) : !hasData ? (
                        <div className="rounded-lg border bg-gray-50 p-8 text-center text-gray-500">
                            {result?.message?.reason || "No work plan items found."}
                        </div>
                    ) : (
                        workHeaders.map((header) => {
                            const items = itemsForHeader(header);
                            if (items.length === 0) return null;

                            const totalWeightage = items.reduce((sum, item) => sum + (item.weightage || 1.0), 0);
                            const totalWeightedProgress = items.reduce((sum, item) => sum + ((item.progress || 0) * (item.weightage || 1.0)), 0);

                            const avgProgress = totalWeightage > 0
                                ? Math.round(totalWeightedProgress / totalWeightage)
                                : 0;

                            const plannedActivitiesCount = items.reduce((acc, item) => acc + (item.work_plan_doc?.length || 0), 0);
                            const isExpanded = isHeaderExpanded(header);

                            if (isOverview || activeView === "activities") {
                                // Overview keeps each card's own fold; the planning page drives it (Collapse all, saved fold).
                                return (
                                    <WorkPlanOverview
                                        key={header}
                                        header={header}
                                        items={items}
                                        getHeaderStats={() => ({ avgProgress, plannedActivitiesCount })}
                                        isProjectManager={isProjectManager}
                                        onEditTask={handleEditTask}
                                        isExpanded={isOverview ? undefined : isExpanded}
                                        onToggle={isOverview || searchActive ? undefined : () => toggleHeader(header)}
                                    />
                                );
                            }

                            return (
                                <div key={header} className="overflow-hidden bg-white">
                                    {/* Work Header Row - Collapsible */}
                                    <div
                                        className={`flex cursor-pointer flex-col sm:flex-row sm:items-center justify-between gap-2 sm:gap-3 ${isExpanded ? "" : "border bg-gray-100/50 px-3 py-3 rounded-md"} py-2 sm:py-3 transition-colors`}
                                        onClick={() => toggleHeader(header)}
                                    >
                                        <div className="flex flex-col items-start gap-2 sm:flex-row sm:items-center sm:gap-3">
                                            <h4 className="font-bold text-gray-900 text-sm sm:text-base line-clamp-2 sm:line-clamp-none">{header}</h4>
                                            {/* Milestone count with border */}
                                            <span className="rounded border border-gray-400 bg-gray-50 px-2 py-0.5 text-[10px] sm:text-xs font-medium text-gray-700 whitespace-nowrap">
                                                {items.length} Milestones
                                            </span>
                                            {/* Planned Activities badge */}
                                            <span className="rounded-full bg-blue-100 px-2 py-0.5 text-[10px] sm:text-xs font-medium text-blue-700 border border-blue-300 whitespace-nowrap">
                                                {plannedActivitiesCount} Planned Activities
                                            </span>
                                        </div>
                                        <div className="flex items-center justify-end w-full sm:w-auto">
                                            <div className={`flex h-7 w-7 sm:h-8 sm:w-8 items-center justify-center ${isExpanded ? "" : "bg-blue-100 rounded border border-gray-200 shadow-sm"}`}>
                                                {isExpanded ? (
                                                    <ChevronUp className="h-4 w-4 text-gray-500" />
                                                ) : (
                                                    <ChevronDown className="h-4 w-4 text-gray-500" />
                                                )}
                                            </div>
                                        </div>
                                    </div>
                                    {isExpanded && (
                                        <div className="rounded-lg border bg-white shadow-sm mt-2 mx-0 sm:mx-2 border-[#D7D7EC]">
                                            <div className="p-0">
                                                <table className="w-full text-left text-sm">
                                                    {/* Table Header - Hidden on mobile/tablet, shown on desktop (lg+) */}
                                                    <thead className="bg-gray-100/50 hidden lg:table-header-group">
                                                        <tr>
                                                            <th className="px-4 py-3 font-semibold text-gray-900 w-[300px]">Work</th>
                                                            <th className="px-4 py-3 font-semibold text-gray-900 w-[140px] text-center">Status</th>
                                                            <th className="px-4 py-3 font-semibold text-gray-900 w-[100px] text-center">Progress</th>
                                                            <th className="px-4 py-3 font-semibold text-gray-900 w-[120px] text-center">Start Date</th>
                                                            <th className="px-4 py-3 font-semibold text-gray-900 w-[120px] text-center">End Date</th>
                                                            {!isOverview && !isProjectManager && (
                                                                <th className="px-4 py-3 font-semibold text-gray-900 w-[140px]">Admin Actions</th>
                                                            )}
                                                        </tr>
                                                    </thead>
                                                    {/* Mobile/Tablet: Cards layout via MilestoneCard | Desktop (lg+): Table rows */}
                                                    <tbody className="divide-y divide-gray-100 lg:divide-y-0">
                                                        {items.map((item, idx) => (
                                                            <MilestoneRow
                                                                key={idx}
                                                                item={item}
                                                                onAddTask={handleAddTask}
                                                                onEditTask={handleEditTask}
                                                                onDeleteTask={handleDeleteTask}
                                                                onEditMilestone={handleEditMilestone}
                                                                isOverview={isOverview}
                                                                isProjectManager={isProjectManager}
                                                            />
                                                        ))}
                                                    </tbody>
                                                </table>
                                            </div>
                                        </div>
                                    )}
                                </div>
                            );
                        })
                    )}
                </div>
            )}

            {/* Dialogs and Modals */}
            {createTaskState.isOpen && createTaskState.data && (
                <CreateWorkplantask
                    isOpen={createTaskState.isOpen}
                    onClose={closeCreateTask}
                    onSuccess={() => {
                        mutate();
                    }}
                    defaultValues={createTaskState.data}
                    docName={createTaskState.docName}
                    initialData={createTaskState.initialData}
                />
            )}

            {pmEditDialogState.isOpen && pmEditDialogState.initialData && (
                <ProjectManagerEditWorkPlanDialog
                    isOpen={pmEditDialogState.isOpen}
                    onClose={() => setPmEditDialogState(prev => ({ ...prev, isOpen: false }))}
                    onSuccess={() => mutate()}
                    docName={pmEditDialogState.docName}
                    initialData={pmEditDialogState.initialData}
                />
            )}

            {editMilestoneState.isOpen && (
                <EditMilestoneDialog
                    isOpen={editMilestoneState.isOpen}
                    onClose={() => setEditMilestoneState({ isOpen: false, item: null })}
                    item={editMilestoneState.item}
                    onSuccess={() => mutate()}
                />
            )}

            {/* Buffer Export Dialog */}
            <Dialog open={isBufferDialogOpen} onOpenChange={setIsBufferDialogOpen}>
                <DialogContent className="sm:max-w-[425px] p-0 overflow-hidden">
                    <DialogHeader className="px-6 pt-6 pb-4 border-b bg-gray-50/50">
                        <DialogTitle className="text-xl font-bold text-gray-900 leading-none">
                            Client Version Export
                            {bufferTargetZone ? ` (${bufferTargetZone === "All" ? "All Zones" : bufferTargetZone})` : ""}
                        </DialogTitle>
                    </DialogHeader>
                    <div className="grid gap-6 px-6 py-6">
                        <div className="grid grid-cols-[auto_1fr] items-center gap-4 pt-1">
                            <Label htmlFor="bufferDays" className="font-semibold whitespace-nowrap">Add Buffer Days:</Label>
                            <Input
                                id="bufferDays"
                                type="number"
                                value={bufferDays}
                                onChange={(e) => setBufferDays(e.target.value === "" ? "" : Number(e.target.value))}
                                className="w-full h-9"
                                placeholder="Enter days"
                            />
                        </div>
                        <div className="flex gap-6">
                            <div className="flex items-center space-x-2">
                                <Checkbox
                                    id="addToStart"
                                    checked={addToStart}
                                    onCheckedChange={(checked) => setAddToStart(checked as boolean)}
                                />
                                <Label htmlFor="addToStart" className="text-sm font-medium cursor-pointer">
                                    Add to Start Date
                                </Label>
                            </div>
                            <div className="flex items-center space-x-2">
                                <Checkbox
                                    id="addToEnd"
                                    checked={addToEnd}
                                    onCheckedChange={(checked) => setAddToEnd(checked as boolean)}
                                />
                                <Label htmlFor="addToEnd" className="text-sm font-medium cursor-pointer">
                                    Add to End Date
                                </Label>
                            </div>
                        </div>
                    </div>
                    <DialogFooter className="px-6 py-4 border-t bg-gray-50/50 flex items-center justify-end gap-3">
                        <Button
                            variant="outline"
                            onClick={() => setIsBufferDialogOpen(false)}
                            disabled={isBufferDownloading}
                            className="h-9 px-4 text-sm font-medium border-gray-300 hover:bg-gray-100 transition-colors"
                        >
                            Cancel
                        </Button>
                        <Button
                            onClick={() => handleBufferDownload(startDate, endDate, bufferDays, addToStart, addToEnd)}
                            disabled={(!addToStart && !addToEnd) || isBufferDownloading || bufferDays === ""}
                            className="h-9 px-4 text-sm font-medium transition-all"
                        >
                            {isBufferDownloading ? (
                                <><Loader2 className="h-4 w-4 animate-spin mr-2" /> Exporting...</>
                            ) : (
                                "Confirm"
                            )}
                        </Button>
                    </DialogFooter>
                </DialogContent>
            </Dialog>

            <AlertDialog open={deleteDialogState.isOpen} onOpenChange={(open) => setDeleteDialogState(prev => ({ ...prev, isOpen: open }))}>
                <AlertDialogContent>
                    <AlertDialogHeader>
                        <AlertDialogTitle>Are you absolutely sure?</AlertDialogTitle>
                        <AlertDialogDescription>
                            This action cannot be undone. This will permanently delete the task.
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
