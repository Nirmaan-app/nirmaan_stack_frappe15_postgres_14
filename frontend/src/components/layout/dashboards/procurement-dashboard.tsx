import { useDocCountStore } from "@/zustand/useDocCountStore";
import { useCounts } from "@/hooks/useCounts";
import { VENDOR_COUNT_SPECS, vendorCountSplit, vendorSplitLabel } from "@/utils/vendorTypes";
import {
  LucideIcon,
  FileText,
  Clock,
  RotateCcw,
  SkipForward,
  XCircle,
  ListChecks,
  // PlayCircle / CheckCircle2: the icons of the two hidden Work Orders cards below.
  // Commented out only because `noUnusedLocals` is on -- restore them with the cards.
  // PlayCircle,
  // CheckCircle2,
  FileCheck,
  Truck,
  PackageCheck,
  Package,
  HardHat,
  Store,
  ShoppingCart,
  Search,
  ArrowUpRight,
} from "lucide-react";
import { Link } from "react-router-dom";
import { TailSpin } from "react-loader-spinner";
import { useMemo } from "react";
import { useUserData } from "@/hooks/useUserData";
import {
  isMaterialProcurementProfile,
  isServiceProcurementProfile,
} from "@/constants/roles";

export const BRAND_PRIMARY = "#D03B45";

// ============================================================================
// Types & Configuration
// ============================================================================

interface DashboardMetric {
  id: string;
  title: string;
  description: string;
  linkTo: string;
  Icon: LucideIcon;
  countKey?: string;
  doctype?: string;
}

interface DashboardSection {
  id: string;
  title: string;
  metrics: DashboardMetric[];
  /**
   * Which procurement side owns this section. ABSENT means shared -- shown to
   * every procurement profile. This is a VIEW split, not an access boundary:
   * the linked routes stay reachable either way.
   */
  side?: "material" | "service";
}

const PROCUREMENT_SECTIONS: DashboardSection[] = [
  {
    id: "pr-actions",
    side: "material",
    title: "PR and Sent Back Actions",
    metrics: [
      {
        id: "new-pr",
        title: "New PR Request",
        description: "Pending approval",
        linkTo: "/procurement-requests?tab=New+PR+Request",
        Icon: FileText,
        countKey: "pr.approved",
      },
      {
        id: "in-progress",
        title: "In Progress",
        description: "Currently processing",
        linkTo: "/procurement-requests?tab=In+Progress",
        Icon: Clock,
        countKey: "pr.in_progress",
      },
    ],
  },
  {
    id: "sent-back",
    side: "material",
    title: "Sent Back Actions",
    metrics: [
      {
        id: "sent-back",
        title: "Sent Back",
        description: "Rejected requests",
        linkTo: "/procurement-requests?tab=Rejected",
        Icon: RotateCcw,
        countKey: "sb.rejected.pending",
      },
      {
        id: "skipped-pr",
        title: "Skipped PR",
        description: "Delayed requests",
        linkTo: "/procurement-requests?tab=Delayed",
        Icon: SkipForward,
        countKey: "sb.delayed.pending",
      },
      {
        id: "rejected-po",
        title: "Rejected PO",
        description: "Cancelled orders",
        linkTo: "/procurement-requests?tab=Cancelled",
        Icon: XCircle,
        countKey: "sb.cancelled.pending",
      },
    ],
  },
  {
    id: "work-orders",
    side: "service",
    title: "Work Orders",
    metrics: [
      {
        id: "all-wos",
        title: "All WOs",
        description: "Total work orders",
        // The NEW tabbed WO module, "All WO" tab (SR_TABS.ALL). It used to point at
        // `/service-requests-list`, the retired list -- which also handed the top-bar
        // "Add New WO" button the OLD `:project/new-sr` wizard instead of NewWODialog.
        linkTo: "/service-requests?tab=all-sr",
        Icon: ListChecks,
        countKey: "sr.all",
      },
      // ── "In Progress WO" / "Approved WO" HIDDEN (owner, 25 Sep 2026) ──────────
      //
      // HIDDEN, NOT DELETED -- the house rule for a dashboard card, exactly like the
      // hidden tabs in ExpenseLayout and the payments tab strip. "All WOs" above lands
      // on the tabbed WO module, where both of these are a tab away: `?tab=choose-vendor`
      // is "Pending WO" and `?tab=approved-sr` is the "Approved WO" sub-tab of All WO
      // (see ServiceRequestsTabs). Two cards that duplicated one click.
      //
      // ⚠️ Their ROUTES are untouched, so the Estimates / Billing dashboards' own
      // "Approved WO" cards and any bookmark on those query strings keep working.
      // Restoring either card = uncommenting its block AND its icon import at the top.
      // The `sr.pending` / `sr.approved` counts need nothing: they come from the shared
      // `useDocCountStore`, which is populated whether or not a card reads them.
      //
      // {
      //   id: "in-progress-wo",
      //   title: "In Progress WO",
      //   description: "Awaiting vendor",
      //   linkTo: "/service-requests?tab=choose-vendor",
      //   Icon: PlayCircle,
      //   countKey: "sr.pending",
      // },
      // {
      //   id: "approved-wo",
      //   title: "Approved WO",
      //   description: "Ready for execution",
      //   linkTo: "/service-requests?tab=approved-sr",
      //   Icon: CheckCircle2,
      //   countKey: "sr.approved",
      // },
    ],
  },
  {
    id: "po-actions",
    side: "material",
    title: "PO Actions",
    metrics: [
      {
        id: "approved-po",
        title: "Approved PO",
        description: "Ready to dispatch",
        linkTo: "/purchase-orders?tab=Approved+PO",
        Icon: FileCheck,
        countKey: "po.PO Approved",
      },
      {
        id: "partially-dispatched-po",
        title: "Partially Dispatched",
        description: "Partial dispatch",
        linkTo: "/purchase-orders?tab=Partially%20Dispatched%20PO",
        Icon: PackageCheck,
        countKey: "po.Partially Dispatched",
      },
      {
        id: "dispatched-po",
        title: "Dispatched PO",
        description: "In transit",
        linkTo: "/purchase-orders?tab=Dispatched+PO",
        Icon: Truck,
        countKey: "po.Dispatched",
      },
      {
        id: "partially-delivered",
        title: "Partially Delivered",
        description: "Partial delivery",
        linkTo: "/purchase-orders?tab=Partially+Delivered+PO",
        Icon: PackageCheck,
        countKey: "po.Partially Delivered",
      },
      {
        id: "delivered-po",
        title: "Delivered PO",
        description: "Fully received",
        linkTo: "/purchase-orders?tab=Delivered+PO",
        Icon: Package,
        countKey: "po.Delivered",
      },
    ],
  },
  {
    id: "general",
    title: "General Actions",
    metrics: [
      {
        id: "projects",
        title: "Projects Assigned",
        description: "Active projects",
        linkTo: "/projects",
        Icon: HardHat,
        doctype: "projects",
      },
      {
        id: "vendors",
        title: "Total Vendors",
        description: "Supplier management",
        linkTo: "/vendors",
        Icon: Store,
        doctype: "Vendors",
      },
      {
        id: "products",
        title: "Total Products",
        description: "Item catalog",
        linkTo: "/products",
        Icon: ShoppingCart,
        doctype: "Items",
      },
      {
        id: "item-price",
        title: "Item Price Search",
        description: "Approved quotations",
        linkTo: "/item-price",
        Icon: Search,
        doctype: "Approved Quotations",
      },
    ],
  },
];

// ============================================================================
// Components
// ============================================================================

/** Props for a dashboard metric card; shared with the Service Procurement dashboard. */
export interface MetricCardProps {
  title: string;
  description: string;
  linkTo: string;
  Icon: LucideIcon;
  count?: number | string;
  isLoading?: boolean;
  error?: unknown;
  /** A link-only card: render no number (not even "--"); the description says what it opens. */
  hideCount?: boolean;
  /** A small line beside the count, e.g. Total Vendors' ordinary / Expense split. */
  detail?: string;
}

/** A linked dashboard card with a large count; shared with the Service Procurement dashboard. */
export const MetricCard: React.FC<MetricCardProps> = ({
  title,
  description,
  linkTo,
  Icon,
  count,
  isLoading,
  error,
  hideCount,
  detail,
}) => {
  const renderContent = () => {
    if (hideCount) {
      return null;
    }
    if (isLoading) {
      return (
        <TailSpin
          visible={true}
          height="32"
          width="32"
          color={BRAND_PRIMARY}
          ariaLabel="metric-loading"
          radius="1"
        />
      );
    }
    if (error) {
      return <span className="text-sm text-gray-300">--</span>;
    }
    return count !== undefined ? count : "--";
  };

  return (
    <Link to={linkTo} className="group relative block">
      <div
        className="
          relative
          h-[140px]
          overflow-hidden
          rounded-xl
          border
          border-rose-100
          bg-white
          p-5
          transition-all
          duration-300
          ease-out
          hover:border-rose-200
          hover:shadow-[0_8px_30px_rgb(208,59,69,0.08)]
          dark:border-rose-900/30
          dark:bg-gray-900
          dark:hover:border-rose-800/50
        "
      >
        {/* Watermark Icon */}
        <div
          className="
            pointer-events-none
            absolute
            -bottom-6
            -right-6
            opacity-[0.06]
            transition-all
            duration-500
            ease-out
            group-hover:-bottom-4
            group-hover:-right-4
            group-hover:opacity-[0.12]
          "
        >
          <Icon
            className="h-32 w-32 text-rose-700 dark:text-rose-300"
            strokeWidth={1}
          />
        </div>

        {/* Content */}
        <div className="relative z-10 flex h-full flex-col justify-between">
          {/* Top Section */}
          <div className="flex items-start justify-between">
            <div className="space-y-0.5">
              <span
                className="
                  text-sm
                  font-medium
                  tracking-wide
                  text-gray-600
                  transition-colors
                  duration-200
                  group-hover:text-rose-700
                  dark:text-gray-400
                  dark:group-hover:text-rose-400
                "
              >
                {title}
              </span>
              <p className="text-xs text-gray-400 dark:text-gray-500">
                {description}
              </p>
            </div>
            <ArrowUpRight
              className="
                h-4
                w-4
                -translate-x-1
                translate-y-1
                text-gray-300
                opacity-0
                transition-all
                duration-300
                group-hover:translate-x-0
                group-hover:translate-y-0
                group-hover:text-rose-600
                group-hover:opacity-100
              "
            />
          </div>

          {/* Bottom Section - Count */}
          <div className="flex items-end justify-between">
            <span
              className="
                text-4xl
                font-semibold
                tabular-nums
                tracking-tight
                transition-colors
                duration-200
              "
              style={{ color: BRAND_PRIMARY }}
            >
              {renderContent()}
            </span>
            {detail && !isLoading && !error && (
              <span className="mb-1 text-xs text-gray-500 dark:text-gray-400">{detail}</span>
            )}

            {/* Subtle indicator line */}
            <div
              className="
                mb-2
                h-[2px]
                w-0
                rounded-full
                bg-rose-500
                transition-all
                duration-300
                group-hover:w-8
              "
            />
          </div>
        </div>
      </div>
    </Link>
  );
};

/** Props for a titled grid of metric cards. */
export interface SectionProps {
  title: string;
  children: React.ReactNode;
}

/** A titled grid of metric cards; shared with the Service Procurement dashboard. */
export const Section: React.FC<SectionProps> = ({ title, children }) => (
  <div className="space-y-4">
    <h3 className="text-base font-semibold tracking-tight text-gray-700 dark:text-gray-300">
      {title}
    </h3>
    <div className="grid gap-4 grid-cols-2 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
      {children}
    </div>
  </div>
);

// ============================================================================
// Helper to get nested count from store
// ============================================================================

/** Read a dotted path (e.g. "sr.all") from the sidebar count store; undefined if absent. */
export const getNestedCount = (
  counts: Record<string, any>,
  path: string
): number | undefined => {
  const keys = path.split(".");
  let value: any = counts;
  for (const key of keys) {
    if (value && typeof value === "object" && key in value) {
      value = value[key];
    } else {
      return undefined;
    }
  }
  return typeof value === "number" ? value : undefined;
};

// ============================================================================
// Main Component
// ============================================================================

export default function ProcurementDashboard() {
  const { counts } = useDocCountStore();
  const { role } = useUserData();

  // Show only the sections this procurement side owns. An untagged section is
  // shared and always renders. Both legacy profiles (Executive, Lead) sit in
  // both sets, so their dashboard is unchanged.
  const sections = useMemo(
    () =>
      PROCUREMENT_SECTIONS.filter(
        (section) =>
          !section.side ||
          (section.side === "material" && isMaterialProcurementProfile(role)) ||
          (section.side === "service" && isServiceProcurementProfile(role))
      ),
    [role]
  );

  // Fetch doc counts for general actions — one batched round-trip via useCounts.
  const {
    data: countsData,
    isLoading: countsLoading,
    error: countsError,
  } = useCounts(
    [
      { key: "projects", doctype: "Projects" },
      ...VENDOR_COUNT_SPECS,
      { key: "items", doctype: "Items" },
      { key: "approvedQuotes", doctype: "Approved Quotations" },
    ],
    "dashboard-procurement-counts"
  );

  // Map doctype to fetched data
  const doctypeData: Record<
    string,
    { count?: number; isLoading: boolean; error?: unknown; detail?: string }
  > = {
    projects: {
      count: countsData?.message?.projects as number,
      isLoading: countsLoading,
      error: countsError,
    },
    Vendors: {
      count: countsData?.message?.vendors as number,
      isLoading: countsLoading,
      error: countsError,
      detail: vendorSplitLabel(vendorCountSplit(countsData?.message)),
    },
    Items: {
      count: countsData?.message?.items as number,
      isLoading: countsLoading,
      error: countsError,
    },
    "Approved Quotations": {
      count: countsData?.message?.approvedQuotes as number,
      isLoading: countsLoading,
      error: countsError,
    },
  };

  return (
    <div className="flex-1 space-y-8 p-6 md:p-8">
      {/* Header */}
      <div className="space-y-1">
        <h2 className="text-2xl font-semibold tracking-tight text-gray-900 dark:text-gray-100">
          Procurement Dashboard
        </h2>
        <p className="text-sm text-gray-500 dark:text-gray-400">
          Overview of procurement requests, orders, and actions
        </p>
      </div>

      {/* Sections */}
      {sections.map((section) => (
        <Section key={section.id} title={section.title}>
          {section.metrics.map((metric) => {
            // Determine count source
            let count: number | undefined;
            let isLoading = false;
            let error: unknown;
            let detail: string | undefined;

            if (metric.doctype && doctypeData[metric.doctype]) {
              const data = doctypeData[metric.doctype];
              count = data.count;
              detail = data.detail;
              isLoading = data.isLoading;
              error = data.error;
            } else if (metric.countKey) {
              count = getNestedCount(counts, metric.countKey) || 0;
            }

            return (
              <MetricCard
                key={metric.id}
                title={metric.title}
                description={metric.description}
                linkTo={metric.linkTo}
                Icon={metric.Icon}
                count={count}
                isLoading={isLoading}
                error={error}
                detail={detail}
              />
            );
          })}
        </Section>
      ))}
    </div>
  );
}
