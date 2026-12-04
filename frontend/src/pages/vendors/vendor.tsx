import React, { Suspense, useCallback, useEffect, useMemo, useState } from "react";
import { useParams } from "react-router-dom";

import { useVendorData } from './hooks/useVendorData';
import { useVendorProjects, useVendorCategories, useVendorServiceRequestCounts } from './data/useVendorQueries';
import { Sheet, SheetContent } from "@/components/ui/sheet";
import { OverviewSkeleton2 } from "@/components/ui/skeleton";
import { AlertDestructive } from "@/components/layout/alert-banner/error-alert";
import { FilePenLine } from "lucide-react";
import { Button } from "@/components/ui/button";
import { EditVendor } from "./edit-vendor";
import { getUrlStringParam } from "@/hooks/useServerDataTable";
import { urlStateManager } from "@/utils/urlStateManager";
import LoadingFallback from "@/components/layout/loaders/LoadingFallback";
import { useUserData } from "@/hooks/useUserData";
import { canBulkDownloadVendor, canListVendorExpenseBills, CHEQUE_VIEW_PROFILES } from "@/constants/roles";
import { vendorHandlesMaterial, vendorHandlesService } from "@/utils/bulkDownload/bulkDownloadTypes";
import { VendorHoldBanner } from "@/components/ui/vendor-hold-banner";
import { VendorCreditManagementCard } from "./components/VendorCreditManagementCard";
import { VendorGstHoldCard } from "./components/VendorGstHoldCard";
import { VendorRenameFlow, type VendorRename } from "./components/VendorRenameFlow";
import { useVendorAccount } from "@/components/payees/vendorPayeeAccount";
import { renameNeedsPrompt } from "@/utils/payees/vendorAccount";
import { useVendorExpenseBillCount } from "./data/useVendorExpenseBills";
import { showsExpenseBillsTab } from "./utils/vendorExpenseBills";

const VendorOverviewCard = React.lazy(() => import("./components/VendorOverviewCard"));
const VendorAccountCard = React.lazy(() => import("./components/VendorAccountCard"));
const VendorMaterialOrdersTable = React.lazy(() => import("./components/VendorMaterialOrdersTable"));
const VendorDeliveryNotesTable = React.lazy(() => import("./components/VendorDeliveryNotesTable"));
const VendorPaymentsTabs = React.lazy(() => import("./components/VendorPaymentsTabs"));
const VendorApprovedQuotesTable = React.lazy(() => import("./components/VendorApprovedQuotesTable"));
const ApprovedSRList = React.lazy(() => import("../ServiceRequests/service-request/approved-sr-list"));
const FinalizedSRList = React.lazy(() => import("../ServiceRequests/service-request/finalized-sr-list"));
const AllSRList = React.lazy(() => import("../ServiceRequests/service-request/all-sr-list"));
import { cn } from "@/lib/utils";
const POVendorLedger = React.lazy(() => import("./components/POVendorLedger"));
const VendorQuotesTable = React.lazy(() => import("./components/VendorQuotesTable"));
const VendorRefundsTab = React.lazy(() => import("./components/VendorRefundsTab"));
const PoInvoices = React.lazy(() => import("../tasks/invoices/components/PoInvoices").then(m => ({ default: m.PoInvoices })));
const SrInvoices = React.lazy(() => import("../tasks/invoices/components/SrInvoices").then(m => ({ default: m.SrInvoices })));
const VendorExpenseBillsTable = React.lazy(() => import("./components/VendorExpenseBillsTable"));
const BulkDownloadPage = React.lazy(() => import("@/pages/BulkDownload/BulkDownloadPage"));

const ChequeTrackerTabs = React.lazy(() =>
    import("@/pages/cheque-tracker/components/ChequeTrackerTabs").then((m) => ({ default: m.ChequeTrackerTabs })),
);

const BULK_DOWNLOAD_TAB = "bulkDownload";
const VENDOR_CHEQUES_TAB = "vendorCheques";
const EXPENSE_BILLS_TAB = "expenseBills";

type MenuItem = { label: string; key: string };

export const VendorView: React.FC<{ vendorId: string }> = ({ vendorId }) => {

    const { role, user_id } = useUserData()

    // --- Tab State Management ---
    const initialTab = useMemo(() => {
        // Determine initial tab based on role, default to "Approved PO" if not admin/lead
        const defaultTab = "overview";
        return getUrlStringParam("tab", defaultTab);
    }, []); // Calculate only once based on role

    const [currentTab, setCurrentTab] = useState(initialTab);
    const [editSheetOpen, setEditSheetOpen] = useState(false);
    const toggleEditSheet = useCallback(() => setEditSheetOpen(prev => !prev), []);
    // A rename just saved on the edit sheet asks what happens to the vendor's bank account (#1426),
    // decided here, in the handler, from the account the Account Details card reads too.
    const [rename, setRename] = useState<VendorRename | null>(null);
    const endRename = useCallback(() => setRename(null), []);
    const { account: vendorAccount } = useVendorAccount(vendorId);
    const holder = vendorAccount?.payee?.account_name ?? null;
    const handleRenamed = useCallback(
        (r: VendorRename) => {
            if (renameNeedsPrompt({ ...r, holder })) setRename(r);
        },
        [holder],
    );
    const [serviceOrderTab, setServiceOrderTab] = useState<"all" | "approved" | "finalized">("all");

    // Effect to sync tab state TO URL
    useEffect(() => {
        // Only update URL if the state `tab` is different from the URL's current 'tab' param
        if (urlStateManager.getParam("tab") !== currentTab) {
            urlStateManager.updateParam("tab", currentTab);
        }
    }, [currentTab]);

    // Bulk Download is for Admin, PMO, Accountant and procurement only (`canBulkDownloadVendor`).
    // A typed `?tab=bulkDownload` from anyone else is bounced too -- but only once the role has
    // loaded, or a correct deep link would be redirected before the role arrives.
    const canBulkDownload = role !== "Loading" && canBulkDownloadVendor(role, user_id);
    // The Cheques tab: everyone with a Vendors link (the cheque users and PMO, read-only), as the server's cheque
    // read endpoints allow (`CHEQUE_VIEW_PROFILES`).
    const canSeeCheques = user_id === "Administrator" || CHEQUE_VIEW_PROFILES.includes(role);
    // The Expense Bills tab (#1824): for a Vendor that Expense bills link, shown to the profiles the server's gate on
    // its list admits (Admin, Accountants, the HR Executive and Procurement).
    const canListExpenseBills = role !== "Loading" && canListVendorExpenseBills(role, user_id);
    const expenseBillCount = useVendorExpenseBillCount(vendorId, canListExpenseBills);
    const hasExpenseBillsTab = showsExpenseBillsTab(canListExpenseBills, expenseBillCount);
    useEffect(() => {
        if (currentTab === BULK_DOWNLOAD_TAB && role !== "Loading" && !canBulkDownloadVendor(role, user_id)) {
            setCurrentTab("overview");
        }
    }, [currentTab, role, user_id]);

    // Effect to sync URL state TO tab state (for popstate/direct URL load)
    useEffect(() => {
        const unsubscribe = urlStateManager.subscribe("tab", (_, value) => {
            // Update state only if the new URL value is different from current state
            const newTab = value || initialTab; // Fallback to initial if param removed
            if (currentTab !== newTab) {
                setCurrentTab(newTab);
            }
        });
        return unsubscribe; // Cleanup subscription
    }, [initialTab]); // Depend on `tab` to avoid stale closures

    // --- Main Vendor Data ---
    const { vendor, vendorAddress, isLoading: vendorLoading, error: vendorError, mutateVendor } = useVendorData(vendorId);

    // --- Supporting Data for Tables (fetch once here, pass as props) ---
    const { data: projects } = useVendorProjects();
    const projectOptions = useMemo(() =>
        projects?.map(p => ({ label: p.project_name, value: p.name })) || [],
        [projects]);

    const { data: allCategories } = useVendorCategories();


    const menuItems: MenuItem[] = useMemo(() => [
        { label: "Overview", key: "overview" },
        // (vendor?.vendor_type !== "Service") &&
        { label: "Vendor Ledger", key: "poVendorLedger" },
        vendorHandlesMaterial(vendor?.vendor_type) &&
        { label: "Material Orders", key: "materialOrders" },
        vendorHandlesMaterial(vendor?.vendor_type) &&
        { label: "Vendor Delivery Notes", key: "vendorDeliveryNotes" },
        vendorHandlesService(vendor?.vendor_type) &&
        { label: "Work Orders", key: "serviceOrders" },
        { label: "Payments", key: "vendorPayments" },
        canSeeCheques &&
        { label: "Cheques", key: VENDOR_CHEQUES_TAB },
        (vendor?.vendor_type !== "Service") &&
        { label: "Approved Quotes", key: "approvedQuotes" },
        vendorHandlesMaterial(vendor?.vendor_type) &&
        { label: "PO Invoices", key: "poInvoices" },
        vendorHandlesService(vendor?.vendor_type) &&
        { label: "SR Invoices", key: "srInvoices" },
        { label: "Vendor Quotes", key: "vendorQuotes" },
        { label: "Vendor Refunds", key: "vendorRefunds" },
        hasExpenseBillsTab &&
        { label: "Expense Bills", key: EXPENSE_BILLS_TAB },
        canBulkDownload &&
        { label: "Bulk Download", key: BULK_DOWNLOAD_TAB },
    ].filter(Boolean) as MenuItem[], [vendor?.vendor_type, canBulkDownload, canSeeCheques, hasExpenseBillsTab]);

    // --- SR Counts Data ---
    const { approvedSRs, finalizedSRs } = useVendorServiceRequestCounts(vendorId);

    const approvedCount = approvedSRs?.length || 0;
    const finalizedCount = finalizedSRs?.length || 0;

    const handleMenuClick = useCallback((key: string) => setCurrentTab(key), []);


    if (vendorLoading) return <div className="p-6"><OverviewSkeleton2 /></div>;
    if (vendorError) return <div className="p-6"><AlertDestructive error={vendorError} /></div>;
    if (!vendor) return <div className="p-6 text-center">Vendor not found.</div>;


    const renderTabContent = () => {
        switch (currentTab) {
            case "overview":
                return (
                    <div className="space-y-4">
                        <VendorOverviewCard
                            vendor={vendor}
                            vendorAddress={vendorAddress}
                            allCategories={allCategories}
                        />
                        {vendor?.vendor_status === "On-Hold" && (
                            <VendorHoldBanner />
                        )}
                        <VendorCreditManagementCard vendor={vendor} mutateVendor={mutateVendor} />
                        <VendorAccountCard vendor={vendor} />
                    </div>
                );
            case "materialOrders":
                return <VendorMaterialOrdersTable
                    vendorId={vendorId}
                    vendorName={vendor?.vendor_name || vendorId}
                    projectOptions={projectOptions}
                />;
            case "vendorDeliveryNotes":
                return <VendorDeliveryNotesTable
                    vendorId={vendorId}
                    vendorName={vendor?.vendor_name || vendorId}
                />;
            case "serviceOrders":
                return (
                    <div className="space-y-4">
                        {/* Tab Navigation - Custom Tailwind buttons */}
                        <div className="overflow-x-auto -mx-3 px-3 sm:mx-0 sm:px-0 scrollbar-thin">
                            <div className="flex gap-1.5 sm:flex-wrap pb-1 sm:pb-0">
                                {[
                                    { label: "All WO", value: "all", count: approvedCount + finalizedCount },
                                    { label: "Approved WO", value: "approved", count: approvedCount },
                                    { label: "Finalized WO", value: "finalized", count: finalizedCount }
                                ].map((tab) => {
                                    const isActive = serviceOrderTab === tab.value;
                                    return (
                                        <button
                                            key={tab.value}
                                            type="button"
                                            onClick={() => setServiceOrderTab(tab.value as "all" | "approved" | "finalized")}
                                            className={cn(
                                                "px-2.5 sm:px-3 py-1 sm:py-1.5 text-xs sm:text-sm rounded transition-colors flex items-center gap-1.5 whitespace-nowrap",
                                                isActive
                                                    ? "bg-sky-500 text-white"
                                                    : "bg-gray-100 text-gray-700 hover:bg-gray-200"
                                            )}
                                        >
                                            {tab.label}
                                            <span className={cn("text-xs font-bold", isActive ? "opacity-90" : "opacity-70")}>
                                                {tab.count}
                                            </span>
                                        </button>
                                    );
                                })}
                            </div>
                        </div>

                        {/* Tab Content */}
                        {serviceOrderTab === "all" && <AllSRList for_vendor={vendorId} vendorName={vendor?.vendor_name} />}
                        {serviceOrderTab === "approved" && <ApprovedSRList for_vendor={vendorId} vendorName={vendor?.vendor_name} />}
                        {serviceOrderTab === "finalized" && <FinalizedSRList for_vendor={vendorId} vendorName={vendor?.vendor_name} />}
                    </div>
                );
            case "vendorPayments":
                return <VendorPaymentsTabs
                    vendorId={vendorId}
                    projectOptions={projectOptions}
                />;
            case VENDOR_CHEQUES_TAB:
                if (!canSeeCheques) return role === "Loading" ? <LoadingFallback /> : null;
                return (
                    <div className="space-y-4">
                        <ChequeTrackerTabs tabParam="cheque_tab" vendorId={vendorId} />
                    </div>
                );
            case "approvedQuotes":
                return <VendorApprovedQuotesTable
                    vendorId={vendorId}
                    vendorName={vendor?.vendor_name || vendorId}
                />;
            case "poVendorLedger":
                return <POVendorLedger vendorId={vendorId} />
            case "poInvoices":
                return <PoInvoices
                    vendorId={vendorId}
                    vendorName={vendor?.vendor_name || vendorId}
                />;
            case "srInvoices":
                return <SrInvoices
                    vendorId={vendorId}
                    vendorName={vendor?.vendor_name || vendorId}
                />;
            case "vendorQuotes":
                return <VendorQuotesTable
                    vendorId={vendorId}
                    vendorName={vendor?.vendor_name || vendorId}
                />;
            case "vendorRefunds":
                return <VendorRefundsTab
                    vendorId={vendorId}
                    vendorName={vendor?.vendor_name || vendorId}
                />;
            case EXPENSE_BILLS_TAB:
                if (!hasExpenseBillsTab) return null;
                return <VendorExpenseBillsTable
                    vendorId={vendorId}
                    vendorName={vendor?.vendor_name || vendorId}
                />;
            case BULK_DOWNLOAD_TAB:
                if (!canBulkDownload) return role === "Loading" ? <LoadingFallback /> : null;
                // Keyed by vendor: moving to another vendor starts the wizard afresh, so a selection
                // never carries over into another vendor's download.
                return <BulkDownloadPage
                    key={vendorId}
                    scope={{ kind: "vendor", id: vendorId, name: vendor?.vendor_name, vendorType: vendor?.vendor_type }}
                />;
            default:
                return <div>Select a tab.</div>;
        }
    };

    return (
        <div className="flex-1 space-y-2 md:space-y-4">
            {/* Header with Vendor Name and Edit Button can be its own component */}
            <div className="flex items-center gap-1 mb-4">
                <div className="flex items-baseline gap-2 ml-4">
                    <h2 className="text-2xl md:text-3xl font-bold tracking-tight text-primary">
                        {vendor?.vendor_name || vendor?.vendor_nickname}
                    </h2>
                    {vendor?.vendor_nickname && (
                        <span className="text-sm md:text-base text-muted-foreground">
                            ({vendor?.vendor_nickname})
                        </span>
                    )}
                </div>
                {role !== "Nirmaan Project Manager Profile" &&
                    (<Button variant="ghost" size="icon" onClick={toggleEditSheet} aria-label="Edit Vendor Details">
                        <FilePenLine className="h-5 w-5 text-blue-500 hover:text-blue-700" />
                    </Button>)
                }
            </div>

            <VendorGstHoldCard vendor={vendor} mutateVendor={mutateVendor} onEditVendor={toggleEditSheet} />

            <div className="flex flex-wrap gap-1 overflow-x-auto border-b border-border">
                {menuItems.map((it) => (
                    <button
                        key={it.key}
                        type="button"
                        onClick={() => handleMenuClick(it.key)}
                        className={cn(
                            "-mb-px whitespace-nowrap border-b-2 px-3 py-2 text-sm font-medium transition-colors",
                            currentTab === it.key
                                ? "border-primary text-primary"
                                : "border-transparent text-muted-foreground hover:text-foreground"
                        )}
                    >
                        {it.label}
                    </button>
                ))}
            </div>

            <div className="mt-6">
                <Suspense fallback={<LoadingFallback />}>
                    {renderTabContent()}
                </Suspense>
            </div>

            <Sheet open={editSheetOpen} onOpenChange={setEditSheetOpen}>
                <SheetContent className="overflow-auto w-full sm:max-w-xl md:max-w-2xl"> {/* Responsive width */}
                    <EditVendor toggleEditSheet={toggleEditSheet} onRenamed={handleRenamed} />
                </SheetContent>
            </Sheet>

            {rename && <VendorRenameFlow vendor={vendor} rename={rename} onDone={endRename} />}
        </div>
    );
};

// Main export for the page
const VendorPage = () => {
    const { vendorId } = useParams<{ vendorId: string }>();
    if (!vendorId) return <div className="p-6 text-center text-destructive">Vendor ID is missing.</div>;
    return <VendorView vendorId={vendorId} />;
};
export const Component = VendorPage; // For file-based routing
export default VendorPage; // Default export
