// src/routes.tsx
import { lazy, Suspense } from "react";
import { Navigate, RouteObject } from "react-router-dom";

// --- Import all necessary components used in routes ---
// import { ManPowerOverallSummary } from "@/components/ManPowerOverallSummary";
// import { ManPowerReport } from "@/components/ManPowerReport";
import { MainLayout } from "@/components/layout/main-layout";
import { NotificationsPage } from "@/components/nav/notifications";
import { LivePRTrackingTable } from "@/components/procurement-request/LivePRTrackingTable";
import ListPR from "@/components/procurement-request/list-pr";
import { EstimatedPriceOverview } from "@/components/procurement/EstimatedPriceOverview";
import NewMilestones from "@/components/updates/NewMilestones";
// import { SentBackSummary } from '@/components/procurement/sent-back-summary' // Example if needed

import ApprovedQuotationsPage from "@/pages/ApprovedQuotationsFlow/ApprovedQuotationsTable";
import DeliveryNote from "@/pages/DeliveryNotes/deliverynote";
import DeliveryNotes from "@/pages/DeliveryNotes/deliverynotes";
const ITMDeliveryNote = lazy(() => import("@/pages/DeliveryNotes/ITMDeliveryNote"));
// import ItemsTesting from "@/pages/Items/ItemsTableTesting";
import { RenderPurchaseOrdersTab } from "@/pages/ProcurementOrders/RenderPurchaseOrdersTab";
import { ReleasePOSelect } from "@/pages/ProcurementOrders/purchase-order/release-po-select";
import { NewCustomPR } from "@/pages/ProcurementRequests/NewPR/NewCustomPR";
// import { NewProcurementRequest } from "@/pages/ProcurementRequests/NewPR/new-new-pr";
import { ProcurementRequests } from "@/pages/ProcurementRequests/procurement-requests";
import { RenderProcurementRequest } from "@/pages/ProcurementRequests/render-procurement-requests";
import { RenderProjectPaymentsComponent } from "@/pages/ProjectPayments/RenderProjectPaymentsComponent";
import OrderPaymentSummary from "@/pages/ProjectPayments/order-payment-summary";
import { RenderSentBackComponent } from "@/pages/Sent Back Requests/RenderSentBackComponent";
import { RenderSRComponent } from "@/pages/ServiceRequests/RenderSRComponent";
import { ServiceRequestsTabs } from "@/pages/ServiceRequests/ServiceRequestsTabs";
const ApprovedSR = lazy(() => import("@/pages/ServiceRequests/service-request/approved-sr"));
import ListSR from "@/pages/ServiceRequests/service-request/list-sr";
const SelectServiceVendor = lazy(() => import("@/pages/ServiceRequests/service-request/select-service-vendor"));
import ForgotPassword from "@/pages/auth/forgot-password";
import Login from "@/pages/auth/Login";
// import Login from "@/pages/auth/old-login";
import NewCustomer from "@/pages/customers/add-new-customer";
import Customer from "@/pages/customers/customer";
import Customers from "@/pages/customers/customers";
import Dashboard from "@/pages/dashboard";
import { PDF } from "@/pages/pdf";
import { InFlowPayments } from "@/pages/inflow-payments/InFlowPayments";
import { NonProjectInflows } from "@/pages/non-project-inflows/NonProjectInflows";
import { ProjectForm } from "@/pages/projects/project-form/index";
import { NewProjectChoice } from "@/pages/projects/new-project/NewProjectChoice";
import { TenderingProjectForm } from "@/pages/projects/tendering/TenderingProjectForm";
import Projects from "@/pages/projects/projects";
import Roles from "@/pages/roles";
import EditUserForm from "@/pages/users/EditUserForm";
import { UserForm } from "@/pages/users/user-form";
import Profile from "@/pages/users/user-profile";
import Users from "@/pages/users/users";
import { NewVendor } from "@/pages/vendors/new-vendor";
import Vendors from "@/pages/vendors/VendorsPage";
import CreditsPage from "@/pages/credits/CreditsPage";
//---New Vendors-AQ2 Page
import VendorsAQ2 from "@/pages/vendors-wp-categories/vendors-aq2";
import WorkPackages from "@/pages/work-packages";
import { ProtectedRoute, UsersRoute, UserProfileRoute, InflowPaymentsRoute, NewProjectRoute, PricingRoute, OutflowImportRoute, RoleRoute, ExpenseRoute } from "@/utils/auth/ProtectedRoute";
import {
  BOQ_TEMPLATES_ACCESS,
  CHEQUE_ACCESS_PROFILES,
  CUSTOMERS_ACCESS,
  HOD_ACCESS,
  MTC_PAGE_PROFILES,
  NON_PROJECT_INFLOWS_ACCESS,
  PAYEE_MANAGE_PROFILES,
  PROJECT_INVOICES_ACCESS,
  RATE_MASTER_ACCESS,
  UPLOAD_BOQ_ACCESS,
} from "@/constants/roles";
import { ProjectManager } from "../layout/dashboards/dashboard-pm";
import InvoiceReconciliationContainer from "@/pages/tasks/invoices/InvoiceReconciliationContainer";
import { NewProcurementRequestPage } from "@/pages/ProcurementRequests/NewPR/NewProcurementRequestPage";
import ReportsIndex from "@/pages/reports/ReportsIndex";
// import ProcurementOrdersTesting from "@/pages/ProcurementOrders/testing/ProcurementOrdersTesting";
import ItemsPage from "@/pages/Items/itemsPage";
import AssetsPage from "@/pages/Assets/AssetsPage";
import { AssetsRoute } from "@/pages/Assets/AssetsRoute";
import AllProjectInvocies from "@/pages/ProjectInvoices/AllProjectInvoices";
import NonProjectExpensesPage from "@/pages/NonProjectExpenses/NonProjectExpensesPage";
import AllProjectExpensesPage from "@/pages/ProjectExpenses/AllProjectExpenses";
import ExpenseLayout from "@/pages/Expenses/ExpenseLayout";
import ExpenseRequestsPage from "@/pages/ExpenseRequests/ExpenseRequestsPage";
import ExpenseRequestPage from "@/pages/ExpenseRequests/ExpenseRequestPage";
import { ExpenseIndexRedirect } from "@/pages/Expenses/ExpenseIndexRedirect";
import AdminApprovedQuotationsTable from "@/pages/ApprovedQuotationsFlow/AdminApprovedQuotationsTable";
import { MilestonesSummary } from "@/pages/Manpower-and-WorkMilestones/MilestonesSummary";
import { MilestoneTab } from "@/pages/Manpower-and-WorkMilestones/MilestoneTab";
import MilestoneDailySummary from "@/pages/Manpower-and-WorkMilestones/MilestoneDailySummary";
import { DeliveryChallansAndMirs } from "@/pages/DeliveryChallansAndMirs";
import { TDSRepositoryMaster } from "@/pages/tds/TDSRepositoryMaster";
const TDSItemDetail = lazy(() => import("@/pages/tds/TDSItemDetail"));
// --- End component imports ---

// NEW COMMISSION REPORT PAGES
import CommissionReportList from '@/pages/CommissionReport/commission-report-list';
import BillingTrackerPage from '@/pages/ProjectBilling/BillingTrackerPage';
import BillingProjectPage from '@/pages/ProjectBilling/BillingProjectPage';
import ProjectCommissionReportDetail from '@/pages/CommissionReport/project-commission-report-details';
import CommissionReportWizard from '@/pages/CommissionReport/report-wizard';

// HOD Tracker — the cross-project handover list and its own detail page. The detail mounts the same
// `HandoverDocumentsTab` the project page does, so there is one screen, not two.
import HodTrackerList from "@/pages/HandoverDocuments/hod-tracker-list";
import HodTrackerDetail from "@/pages/HandoverDocuments/hod-tracker-detail";


//Design Tracker
import DesignTrackerList from "@/pages/ProjectDesignTracker/design-tracker-list";
import ProjectDesignTrackerDetail from "@/pages/ProjectDesignTracker/project-design-tracker-details";

// Snag List — the cross-project grid + its per-project frame. The frame mounts the
// SAME `SnagListTab` the Project page renders as a tab; there is no second table.
import SnagListPage from "@/pages/SnagList/snag-list";
import SnagListProjectDetail from "@/pages/SnagList/snag-list-details";
import { WOServicePackages } from "../wo-service-packages";

// PMO Dashboard
import PMODashboardList from "@/pages/PMODashboard/pmo-dashboard-list";
import PMOProjectDetail from "@/pages/PMODashboard/pmo-project-detail";
import { PackagesSettings } from "@/pages/PackagesSettings/PackagesSettings";

//Critical PO Tracker
import CriticalPOTrackerList from "@/pages/CriticalPOTracker/critical-po-tracker-list";
import CriticalPOTrackerDetail from "@/pages/CriticalPOTracker/critical-po-tracker-detail";

//Work Plan Tracker
import WorkPlanTrackerList from "@/pages/WorkPlanTracker/work-plan-tracker-list";
import WorkPlanTrackerDetail from "@/pages/WorkPlanTracker/work-plan-tracker-detail";

//Material Plan Tracker
import MaterialPlanTrackerList from "@/pages/MaterialPlanTracker/material-plan-tracker-list";
import MaterialPlanTrackerDetail from "@/pages/MaterialPlanTracker/material-plan-tracker-detail";

//Cashflow Plan Tracker
import CashflowPlanTrackerList from "@/pages/CashflowPlanTracker/cashflow-plan-tracker-list";
import CashflowPlanTrackerDetail from "@/pages/CashflowPlanTracker/cashflow-plan-tracker-detail";

//PR Tracker
import { PRTrackerList } from "@/pages/PRTracker";
import PRTrackerDetail from "@/pages/PRTracker/pr-tracker-detail";

import InventoryItemWisePage from "@/pages/inventory/InventoryItemWisePage";
import InventoryWarehouseLayout from "@/pages/inventory/InventoryWarehouseLayout";
import TDSApprovalList from "@/pages/tds/TDSApprovalList";
import TDSApprovalDetail from "@/pages/tds/TDSApprovalDetail";

// PO Revisions Approval
import PORevisionsApprovalDetail from "@/pages/PORevision/PORevisionsApprovalDetail";
import { PO_ADMIN_ROLES } from "@/pages/ProcurementOrders/purchase-order/config/poTabs.constants";

//Help Repository
import HelpRepositoryPage from "@/pages/help-repository/HelpRepositoryPage";
const ProjectGstPage = lazy(() => import("@/pages/ProjectGst/ProjectGstPage"));

// Internal Transfer Memos (ITM)
const InternalTransferMemosList = lazy(() => import("@/pages/InternalTransferMemos/InternalTransferMemosList"));
const CreateITMPage = lazy(() => import("@/pages/InternalTransferMemos/Create/CreateITMPage"));
const ITMDetail = lazy(() => import("@/pages/InternalTransferMemos/ITMDetail"));

// Warehouse
const WarehouseStockPage = lazy(() => import("@/pages/Warehouse/WarehouseStockPage"));
// TEMPORARY — Resolve Invoices admin tool (~1 week; delete this line + the route + the page when done)
const ResolveInvoices = lazy(() => import("@/pages/temp/ResolveInvoices"));

const RemindersPage = lazy(() => import("@/pages/Reminders/RemindersPage"));
// Payees (spec #1420): every bank account the company pays into.
const PayeesPage = lazy(() => import("@/pages/payees/PayeesPage"));
const PayeePage = lazy(() => import("@/pages/payees/PayeePage"));
// Cheque Tracker (spec #1477, #1483): every cheque the company writes. It was Reports › Payment › Cheque Payment.
const ChequeTrackerPage = lazy(() => import("@/pages/cheque-tracker/ChequeTrackerPage"));
const ReimbursementsPage = lazy(() => import("@/pages/Reimbursements/ReimbursementsPage"));
// Document Search

export const appRoutes: RouteObject[] = [
  // --- Public Routes ---
  { path: "/login", element: <Login /> },
  { path: "/forgot-password", element: <ForgotPassword /> },

  // --- Protected Routes ---
  {
    path: "/",
    element: <ProtectedRoute />, // Authentication Wrapper
    children: [
      {
        path: "/", // Matches the parent "/", layout applied here
        element: <MainLayout />, // Main application layout
        children: [
          // --- Dashboard ---
          { index: true, element: <Dashboard /> },

          // Resolve Invoices — Admin tool (lazy → MUST be wrapped in Suspense, like every other lazy route)
          { path: "resolve-invoices", element: <Suspense fallback={null}><ResolveInvoices /></Suspense> },

          // Reminders — compliance reminder schedules (lazy → Suspense-wrapped)
          { path: "reminders", element: <Suspense fallback={null}><RemindersPage /></Suspense> },

          // --- PRs & Milestones Section ---
          {
            path: "prs&milestones",
            children: [
              { index: true, element: <ProjectManager /> },
              {
                path: "procurement-requests",
                children: [
                  { index: true, element: <ListPR /> },
                  {
                    path: ":projectId",
                    children: [
                      // { path: "new-pr", element: <NewProcurementRequest /> },
                      { path: "new-pr", element: <NewProcurementRequestPage /> },
                      { path: "new-custom-pr", element: <NewCustomPR /> },
                    ],
                  },
                  {
                    path: ":prId",
                    children: [
                      {
                        path: "resolve-pr",
                        element: <NewProcurementRequestPage resolve={true} />,
                      },
                      {
                        path: "resolve-custom-pr",
                        element: <NewCustomPR resolve={true} />,
                      },
                      {
                        path: "edit-pr",
                        element: <NewProcurementRequestPage edit={true} />,
                      },
                      { index: true, lazy: () => import("@/components/pr-summary") },
                      {
                        path: ":poId",
                        lazy: () => import("@/components/POSummary"),
                      },
                      {
                        path: "dn",
                        children: [
                          { path: ":dnId", element: <DeliveryNote /> },
                          { path: ":dnId/:poId", lazy: () => import("@/components/POSummary") } // Check if this path makes sense
                        ]
                      }
                    ],
                  },
                ],
              },
              {
                path: "delivery-notes",
                children: [
                  { index: true, element: <DeliveryNotes /> },
                  {
                    path: "itm/:itmId",
                    element: <Suspense fallback={null}><ITMDeliveryNote /></Suspense>,
                  },
                  {
                    path: ":dnId",
                    children: [
                      { index: true, element: <DeliveryNote /> },
                      {
                        path: ":prId",
                        children: [
                          { index: true, lazy: () => import("@/components/pr-summary") },
                          { path: ":poId", lazy: () => import("@/components/POSummary") }
                        ]
                      }
                    ],
                  },
                ],
              },
              // {
              //   path: "man-power-report",
              //   children: [
              //     { index: true, element: <ManPowerReport /> },
              //     { path: ":projectId", element: <ManPowerOverallSummary /> },
              //   ],
              // },
              {
                path: "milestone-report",
                children: [
                  { index: true, element: <MilestonesSummary /> },
                  { path: ":projectId", element: <MilestoneTab /> },
                  { path: "daily-summary", element: <MilestoneDailySummary /> },
                ],
              },
              {
                path: "delivery-challans-and-mirs",
                element: <DeliveryChallansAndMirs />,
              },
              {
                // Project Manager + Project Lead only (owner ruling Q26). The server also limits
                // them to their assigned projects (`mtc_api.mtc_allowed_projects`).
                path: "material-test-certificates",
                element: <RoleRoute allowed={MTC_PAGE_PROFILES} what="Material Test Certificates" />,
                children: [{ index: true, lazy: () => import("@/pages/MaterialTestCertificates") }],
              },
              {
                path: "update-inventory",
                lazy: () => import("@/pages/remaining-items"),
              },


            ],
          },

          // --- Service Requests Section ---
          {
            path: "service-requests-list",
            children: [
              { index: true, element: <ListSR /> },
              {
                path: ":srId",
                children: [
                  // Consolidated: ApprovedSR now handles all statuses with role-based feature visibility
                  { index: true, element: <Suspense fallback={null}><ApprovedSR summaryPage={true} /></Suspense> },
                  { path: "resolve-sr", element: <Suspense fallback={null}><SelectServiceVendor /></Suspense> },
                ],
              },
            ],
          },
          {
            path: "service-requests",
            children: [
              { index: true, element: <ServiceRequestsTabs /> },
              { path: ":srId", element: <RenderSRComponent /> },
              {
                path: "new/:projectId",
                lazy: async () => {
                  const { SRFormWizard } = await import("@/pages/ServiceRequests/sr-form");
                  return { Component: SRFormWizard };
                },
              },
              {
                path: ":srId/amend",
                lazy: async () => {
                  const { SRAmendPage } = await import("@/pages/ServiceRequests/sr-form/amend");
                  return { Component: SRAmendPage };
                },
              },
            ]
          },


          // --- Procurement Requests (Vendor Quotes Selection View?) ---
          {
            path: "procurement-requests", // Duplicate path? Ensure unique top-level paths or nest appropriately. Assuming this is different view.
            children: [
              { index: true, element: <ProcurementRequests /> },
              { path: ":prId", element: <RenderProcurementRequest /> },
            ],
          },

          // --- Purchase Orders ---
          {
            path: "purchase-orders",
            children: [
              { index: true, element: <ReleasePOSelect /> },
              // { index : true, element: <ProcurementOrdersTesting />},
              { path: ":id", element: <RenderPurchaseOrdersTab /> }, // :poId might be clearer if it's always PO ID
            ],
          },
          {
            path: "po-revisions-approval",
            // Same approver set as the "Approve PO Revision" tab. The approve/reject calls behind
            // this screen carry no role check, so the route itself is the gate (PMO out, 2026-09-17).
            element: <RoleRoute allowed={PO_ADMIN_ROLES} what="PO revision approvals" />,
            children: [
              { path: ":id", element: <PORevisionsApprovalDetail /> },
            ],
          },
          {
            path: "invoice-reconciliation",
            element: <InvoiceReconciliationContainer />
          },

          // --- Sent Back Requests ---
          {
            path: "sent-back-requests",
            children: [
              // No index route defined in original?
              {
                path: ":sbId",
                children: [
                  { index: true, element: <RenderSentBackComponent /> }
                  // Nested routes like update-quote were commented out in original
                ]
              },
            ],
          },

          // --- Estimate Overview ---
          {
            path: "estimate-overview",
            children: [
              { index: true, element: <EstimatedPriceOverview /> },
            ],
          },
          // --- Expenses: the request list (New Expense) plus the old ledger pages ---
          // Open only to someone who can raise at least one type, or who reviews (spec #1494,
          // #1506): `ExpenseRoute`, the same server answer as the sidebar item.
          {
            path: "expense",
            element: <ExpenseRoute />,
            children: [
              {
                element: <ExpenseLayout />,
                children: [
                  // Index lands on Requests for every role: the Misc Project / Non-Project tabs are
                  // hidden (ExpenseLayout), but their routes below still resolve for deep links.
                  { index: true, element: <ExpenseIndexRedirect /> },
                  { path: "requests", element: <ExpenseRequestsPage /> },
                  { path: "requests/:requestId", element: <ExpenseRequestPage /> },
                  { path: "project", element: <AllProjectExpensesPage /> },
                  { path: "non-project", element: <NonProjectExpensesPage /> },
                ],
              },
            ],
          },
          // Legacy path -> redirect into the unified module (keeps old bookmarks working)
          {
            path: "project-expenses",
            element: <Navigate to="/expense/project" replace />,
          },
          // Client billing tracker (Project Wise / Bill Wise / My Bills).
          { path: "billing-tracker", element: <BillingTrackerPage /> },
          // One project's bills ("View Bills" on Project Wise).
          { path: "billing-tracker/:projectId", element: <BillingProjectPage /> },
          // ======================================================
          // --- START: COMMISSION REPORT SECTION ---
          // ======================================================
          {
            path: "commission-tracker",
            children: [
              // 1. List View
              { index: true, element: <CommissionReportList /> },

              // 2. Detail View
              {
                path: ":id",
                element: <ProjectCommissionReportDetail />,
              },

              // 3. Report Wizard (Phase 4 — template-driven Fill/View/Edit)
              {
                path: ":id/task/:childRowName/fill",
                element: <CommissionReportWizard />,
              },
            ],
          },
          // ======================================================
          // --- END: COMMISSION REPORT SECTION ---
          // ======================================================
          // ======================================================
          // --- START: HOD TRACKER SECTION ---
          // ======================================================
          // Same shape as the Design Tracker below: a list, and a detail page of its own rather
          // than a redirect into the Project page. The detail mounts the very same
          // `HandoverDocumentsTab` the project page mounts, so the two cannot drift.
          // Guarded to the sidebar's profiles (`HOD_ACCESS`): the doctype's own read/write
          // rows are far wider, so without it a typed URL let Estimates / HR / Design Lead in.
          {
            path: "hod-tracker",
            element: <RoleRoute allowed={HOD_ACCESS} what="the HOD Tracker" />,
            children: [
              // 1. List View (e.g. /hod-tracker)
              { index: true, element: <HodTrackerList /> },

              // 2. Detail View (e.g. /hod-tracker/KOLKATA-PROJ-00102)
              { path: ":projectId", element: <HodTrackerDetail /> },
            ],
          },
          // ======================================================
          // --- END: HOD TRACKER SECTION ---
          // ======================================================
          // ======================================================
          // --- START: NEW DESIGN TRACKER SECTION ---
          // ======================================================
          {
            path: "design-tracker",
            children: [
              // 1. List View (e.g., /design-tracker)
              { index: true, element: <DesignTrackerList /> },

              // 2. Detail View (e.g., /design-tracker/DT-2024-0001)
              {
                path: ":id",
                element: <ProjectDesignTrackerDetail />
              },
            ],
          },
          // ======================================================
          // --- END: NEW DESIGN TRACKER SECTION ---
          // ======================================================

          // ======================================================
          // --- START: SNAG LIST SECTION ---
          // ======================================================
          {
            path: "snag-list",
            children: [
              // 1. Cross-project grid (e.g. /snag-list)
              { index: true, element: <SnagListPage /> },

              // 2. One project's snag list (e.g. /snag-list/PROJ-0001).
              //    `:id` is the PROJECTS id — a snag list has no document of its own.
              { path: ":id", element: <SnagListProjectDetail /> },
            ],
          },
          // ======================================================
          // --- END: SNAG LIST SECTION ---
          // ======================================================

          // ======================================================
          // --- START: CRITICAL PO TRACKER SECTION ---
          // ======================================================
          {
            path: "critical-po-tracker",
            children: [
              // List View (e.g., /critical-po-tracker)
              { index: true, element: <CriticalPOTrackerList /> },
              // Detail View (e.g., /critical-po-tracker/PROJ-0001)
              { path: ":projectId", element: <CriticalPOTrackerDetail /> },
            ],
          },
          // ======================================================
          // --- END: CRITICAL PO TRACKER SECTION ---
          // ======================================================

          // ======================================================
          // --- START: WORK PLAN TRACKER SECTION ---
          // ======================================================
          {
            path: "work-plan-tracker",
            children: [
              // List View (e.g., /work-plan-tracker)
              { index: true, element: <WorkPlanTrackerList /> },
              // Detail View (e.g., /work-plan-tracker/PROJ-0001)
              { path: ":projectId", element: <WorkPlanTrackerDetail /> },
            ],
          },
          // ======================================================
          // --- END: WORK PLAN TRACKER SECTION ---
          // ======================================================

          // ======================================================
          // --- START: MATERIAL PLAN TRACKER SECTION ---
          // ======================================================
          {
            path: "material-plan-tracker",
            children: [
              // List View (e.g., /material-plan-tracker)
              { index: true, element: <MaterialPlanTrackerList /> },
              // Detail View (e.g., /material-plan-tracker/PROJ-0001)
              { path: ":projectId", element: <MaterialPlanTrackerDetail /> },
            ],
          },
          // ======================================================
          // --- END: MATERIAL PLAN TRACKER SECTION ---
          // ======================================================

          // ======================================================
          // --- START: CASHFLOW PLAN TRACKER SECTION ---
          // ======================================================
          {
            path: "cashflow-plan-tracker",
            children: [
              // List View (e.g., /cashflow-plan-tracker)
              { index: true, element: <CashflowPlanTrackerList /> },
              // Detail View (e.g., /cashflow-plan-tracker/PROJ-0001)
              { path: ":projectId", element: <CashflowPlanTrackerDetail /> },
            ],
          },
          // ======================================================
          // --- END: CASHFLOW PLAN TRACKER SECTION ---
          // ======================================================

          // ======================================================
          // --- START: PR TRACKER SECTION ---
          // ======================================================
          {
            path: "pr-tracker",
            children: [
              // List View (e.g., /pr-tracker)
              { index: true, element: <PRTrackerList /> },
              // Detail View (e.g., /pr-tracker/PROJ-0001)
              { path: ":projectId", element: <PRTrackerDetail /> },
            ],
          },
          // ======================================================
          // --- END: PR TRACKER SECTION ---
          // ======================================================

          // --- Projects Section ---
          {
            path: "projects",
            children: [
              { index: true, element: <Projects /> },
              {
                // New-project flow: choice screen, then Won wizard or Tendering form.
                // Guarded to Admin / PMO Executive / Administrator.
                path: "new-project",
                element: <NewProjectRoute />,
                children: [
                  { index: true, element: <NewProjectChoice /> },
                  { path: "won", element: <ProjectForm /> },
                  { path: "tendering", element: <TenderingProjectForm /> },
                  // Convert an existing Tendering stub -> Won (same wizard, convert mode).
                  { path: "convert/:projectId", element: <ProjectForm /> },
                ],
              },
              { path: ":projectId", lazy: () => import("@/pages/projects/project") },
              { path: ":projectId/po/:poId", lazy: () => import("@/components/POSummary") },
              {
                path: ":projectId/:prId", // This nesting might conflict if prId is not unique across projects?
                children: [
                  { index: true, lazy: () => import("@/components/pr-summary") },
                  { path: ":poId", lazy: () => import("@/components/POSummary") },
                  {
                    path: "dn",
                    children: [
                      { path: ":dnId", element: <DeliveryNote /> }
                    ]
                  }
                ]
              }
            ],
          },


          // --- Reports Section ---

          {
            path: "reports",
            children: [
              // ReportsIndex sends an old Cheque Payment report link to the Cheque Tracker (#1483).
              { index: true, element: <ReportsIndex /> },
              // A PO opened from a report stays under Reports (see `orderDetailPath`).
              { path: "po/:poId", lazy: () => import("@/components/POSummary") },
            ],
          },
          // --- Project Invoices Section ---

          {
            element: <RoleRoute allowed={PROJECT_INVOICES_ACCESS} what="Project Invoices" />,
            children: [
              {
                path: "project-invoices",
                children: [
                  { index: true, element: <AllProjectInvocies /> },
                ],
              },
            ],
          },
          // Legacy path -> redirect into the unified Expense module
          {
            path: "non-project",
            element: <Navigate to="/expense/non-project" replace />,
          },
          // --- Cheque Tracker (#1483) --- Admin, Accountants and Procurement. The sidebar item reads the same
          // constant; every `api/cheques/` endpoint enforces it.
          {
            element: <RoleRoute allowed={CHEQUE_ACCESS_PROFILES} what="the Cheque Tracker" />,
            children: [
              { path: "cheque-tracker", element: <Suspense fallback={null}><ChequeTrackerPage /></Suspense> },
            ],
          },
          // --- Reimbursements (2026-10-22) --- every user, so no RoleRoute: the page gives each person their
          // own tabs and the server scopes every read (`integrations/controllers/reimbursement.py`).
          { path: "reimbursements", element: <Suspense fallback={null}><ReimbursementsPage /></Suspense> },
          // --- Project Payments ---
          {
            path: "project-payments",
            children: [
              { index: true, element: <RenderProjectPaymentsComponent /> },
              { path: ":id", element: <OrderPaymentSummary /> } // Consider :paymentId or :orderId for clarity
            ]
          },
          // --- Project Payments ---
          {
            path: "credits",
            children: [
              { index: true, element: <CreditsPage /> },
            ]
          },
          {
            path: "in-flow-payments",
            element: <InflowPaymentsRoute />,
            children: [
              { index: true, element: <InFlowPayments /> },
            ]
          },
          // --- Non-Project Inflows (#1265) --- company money-in with no project / customer.
          // Narrower than In-Flow Payments: no Sales, no Project Lead. The sidebar item reads the
          // same constant, so the link and the guard cannot drift apart.
          {
            element: <RoleRoute allowed={NON_PROJECT_INFLOWS_ACCESS} what="Non-Project Inflows" />,
            children: [
              {
                path: "non-project-inflows",
                children: [{ index: true, element: <NonProjectInflows /> }],
              },
            ],
          },
          // --- Payees (spec #1420) --- Accountant, Accountant Lead and Admin. The sidebar item and the
          // header's Add Payee button read the same constant.
          {
            element: <RoleRoute allowed={PAYEE_MANAGE_PROFILES} what="Payees" />,
            children: [
              {
                path: "payees",
                children: [
                  { index: true, element: <Suspense fallback={null}><PayeesPage /></Suspense> },
                  // One Payee (#1423): every link to a Payee is built by `utils/payees/payeeRoutes.payeeHref`.
                  { path: ":payeeId", element: <Suspense fallback={null}><PayeePage /></Suspense> },
                ],
              },
            ],
          },

          // --- Users Section ---
          {
            path: "users",
            children: [
              // UsersRoute guards only list and new-user (Admin/PMO/HR only)
              {
                element: <UsersRoute />,
                children: [
                  { index: true, element: <Users /> },
                  { path: "new-user", element: <UserForm /> },
                ],
              },
              // UserProfileRoute guards profile routes independently (Admin/PMO/HR OR own profile)
              {
                path: ":userId",
                element: <UserProfileRoute />,
                children: [
                  { index: true, element: <Profile /> },
                  { path: "edit", element: <EditUserForm /> },
                ],
              },
            ],
          },

          // --- Items/Products Section ---
          {
            path: "products",
            children: [
              // { index: true, element: <ItemsTesting /> },
              { index: true, element: <ItemsPage /> },
              { path: ":productId", lazy: () => import("@/pages/Items/item") },
            ],
          },

          // --- Assets Section ---
          // Guarded like the sidebar: the list and category pages need an asset role (AssetsRoute);
          // one asset's page also lets its current holder in (guarded inside AssetOverview), so an
          // employee can open their own asset from their profile and sign the declaration.
          {
            path: "asset-management",
            children: [
              {
                element: <AssetsRoute />,
                children: [
                  { index: true, element: <AssetsPage /> },
                  { path: "category/:categoryId", lazy: () => import("@/pages/Assets/AssetCategoryView") },
                ],
              },
              { path: ":assetId", lazy: () => import("@/pages/Assets/AssetOverview") },
            ],
          },

          // --- Vendors Section ---
          {
            path: "vendors",
            children: [
              { index: true, element: <Vendors /> },
              { path: "new-vendor", element: <NewVendor /> },
              {
                path: ":vendorId",
                children: [
                  { index: true, lazy: () => import("@/pages/vendors/vendor") },
                  { path: ":poId", lazy: () => import("@/components/POSummary") },
                ],
              },
            ],
          },
          // --- Vendors AQ2 Section ---
          {
            path: "vendors-aq2",
            children: [
              { index: true, element: <VendorsAQ2 /> },
              // { path: "new-vendor", element: <NewVendor /> },
              // {
              //   path: ":vendorId",
              //   children: [
              //     { index: true, lazy: () => import("@/pages/vendors/vendor") },
              //     { path: ":poId", lazy: () => import("@/components/POSummary") },
              //   ],
              // },
            ],
          },


          // --- Customers Section ---
          {
            element: <RoleRoute allowed={CUSTOMERS_ACCESS} what="Customers" />,
            children: [
              {
                path: "customers",
                children: [
                  { index: true, element: <Customers /> },
                  { path: "new-customer", element: <NewCustomer /> },
                  {
                    path: ":customerId",
                    children: [
                      { index: true, element: <Customer /> },
                      { path: ":poId", lazy: () => import("@/components/POSummary") },
                    ]
                  },
                ],
              },
            ],
          },

          // --- Notifications ---
          {
            path: "notifications",
            children: [
              { index: true, element: <NotificationsPage /> },
            ],
          },

          // --- Roles ---
          {
            path: "roles",
            children: [
              { index: true, element: <Roles /> },
            ],
          },

          // --- Approved Quotes / Debug ---
          {
            path: "all-AQs",
            children: [
              { index: true, element: <AdminApprovedQuotationsTable /> },
              { path: ":poId", lazy: () => import("@/components/POSummary") },
            ],
          },
          {
            path: "item-price", // Keep separate from debug or merge?
            children: [
              { index: true, element: <ApprovedQuotationsPage /> },
              { path: ":poId", lazy: () => import("@/components/POSummary") },
            ],
          },
          {
            path: "debug",
            children: [
              { index: true, element: <ApprovedQuotationsPage /> }, // Same component as approved-quotes?
              { path: ":poId", lazy: () => import("@/components/POSummary") },
            ],
          },

          // --- Live PR Tracking ---
          {
            path: "live-pr-tracking",
            children: [
              { index: true, element: <LivePRTrackingTable /> },
            ],
          },

          // --- Other Top-Level Routes within MainLayout ---
          { path: "wp", element: <WorkPackages /> },
          { path: "packages-settings", element: <PackagesSettings /> },
          { path: "product-packages", element: <Navigate to="/packages-settings?tab=product-packages" replace /> },
          { path: "milestone-packages", element: <Navigate to="/packages-settings?tab=milestone-packages" replace /> },
          // PR headers were retired (PR packages now come from the items): old links land on the settings page.
          { path: "pr-header-packages", element: <Navigate to="/packages-settings" replace /> },
          { path: "design-packages", element: <Navigate to="/packages-settings?tab=design-packages" replace /> },
          { path: "commission-packages", element: <Navigate to="/packages-settings?tab=commission-packages" replace /> },
          { path: "work-order-rate-card", element: <WOServicePackages /> },
          { path: "pmo-packages", element: <Navigate to="/packages-settings?tab=pmo-packages" replace /> },
          { path: "critical-po-categories", element: <Navigate to="/packages-settings?tab=critical-po-categories" replace /> },
          { path: "tds-repository", element: <TDSRepositoryMaster /> },
          { path: "tds-repository/item/:id", element: <Suspense fallback={null}><TDSItemDetail /></Suspense> },

          // ======================================================
          // --- START: PMO DASHBOARD SECTION ---
          // ======================================================
          {
            path: "pmo-dashboard",
            children: [
              { index: true, element: <PMODashboardList /> },
              { path: ":projectId", element: <PMOProjectDetail /> },
            ],
          },
          // ======================================================
          // --- END: PMO DASHBOARD SECTION ---
          // ======================================================
          { path: "help-repository", element: <HelpRepositoryPage /> },
          { path: "project-gst", element: <Suspense fallback={null}><ProjectGstPage /></Suspense> },

          // BoQ Templates admin screen (ADR-0013 A1 / A-T8). Admin + Estimates only
          // (server also gates). Its OWN guard, narrower than the wizard group below:
          // both are literal, distinct path strings, so each matches exactly one route
          // and the two wrappers never compete.
          {
            element: <RoleRoute allowed={BOQ_TEMPLATES_ACCESS} what="BoQ Templates" />,
            children: [
              { path: "upload-boq/templates", lazy: () => import("@/pages/boq-wizard/TemplateEditorPage") },
            ],
          },

          // The BoQ wizard. A PATHLESS layout route so the guard covers the whole
          // group without altering a single path string -- these are deep-linked from
          // the hub, the project BoQ tab and saved links, so the paths are load-bearing.
          {
            element: <RoleRoute allowed={UPLOAD_BOQ_ACCESS} what="the BoQ wizard" />,
            children: [
              // BoQ Upload Wizard entry point (M1.59).
              // ?project=<id> pre-selects the project in the picker.
              { path: "upload-boq", lazy: () => import("@/pages/boq-wizard/BoqPickerPage") },


              // BoQ Hub (Module 2b) -- sheet mapping screen.
              // boqId is the BOQs docname; read from URL so the hub survives refresh.
              { path: "upload-boq/hub/:boqId", lazy: () => import("@/pages/boq-wizard/BoqHubPage") },

              // Revised-BoQ sheet-mapping screen (ADR-0014 D3, S3). Always shown for a revision
              // between upload and hub; the hub redirects an unconfirmed revision here.
              { path: "upload-boq/revision/:boqId/map", lazy: () => import("@/pages/boq-wizard/RevisionMappingPage") },

              // BoQ per-sheet spoke (Module 3 Slice 3b-ii).
              // sheetName is encodeURIComponent(sheet_name); React Router v6 auto-decodes
              // useParams values, so the spoke receives the verbatim original sheet_name.
              { path: "upload-boq/hub/:boqId/sheet/:sheetName", lazy: () => import("@/pages/boq-wizard/SheetSpokePage") },

              // BoQ per-sheet review screen (Slice B1).
              // sheetName is encodeURIComponent(sheet_name); React Router v6 auto-decodes.
              { path: "upload-boq/hub/:boqId/review/:sheetName", lazy: () => import("@/pages/boq-wizard/SheetReviewPage") },

              // BoQ per-sheet pricing screen (Phase 5 Slice 3a) -- read-only committed pricing.
              // sheetName is encodeURIComponent(sheet_name); React Router v6 auto-decodes.
              { path: "upload-boq/hub/:boqId/pricing/:sheetName", lazy: () => import("@/pages/boq-wizard/SheetPricingPage") },

              // BoQ per-sheet READ-ONLY viewer -- the tab strip + the table, no editing
              // affordances. Landing target of the project BoQ tab's row click; the pencil
              // in that list still goes to the wizard hub.
              { path: "upload-boq/hub/:boqId/view/:sheetName", lazy: () => import("@/pages/boq-wizard/SheetViewPage") },
            ],
          },

          // Pricing Module (PM-2 -> PW-1) -- one generic page module serving every
          // workbook in the PRICING_WORKBOOKS registry (pages/pricing/pricingWorkbooks.ts);
          // the page resolves which workbook it is from its own route path. Each
          // workbook is a SEPARATE route object on purpose: switching between them
          // must fully unmount the page so the Luckysheet singleton is destroyed and
          // the server-side checkout lock is released. All guarded by PricingRoute
          // (Admin + Estimates Executive profile); the page module exports Component
          // per the M1.59 lazy() contract. Keep these paths in sync with the registry.
          {
            path: "hvac-pricing",
            element: <PricingRoute />,
            children: [
              { index: true, lazy: () => import("@/pages/pricing/PricingWorkbookPage") },
            ],
          },
          {
            path: "electrical-pricing",
            element: <PricingRoute />,
            children: [
              { index: true, lazy: () => import("@/pages/pricing/PricingWorkbookPage") },
            ],
          },
          {
            path: "elv-pricing",
            element: <PricingRoute />,
            children: [
              { index: true, lazy: () => import("@/pages/pricing/PricingWorkbookPage") },
            ],
          },

          // Rate Master (RM-2) -- the pricing helper's catalogue screen (viewer + derivation).
          // Lazy + Suspense per the admin-tool convention; the page is registry-shaped
          // (rate-master/rateMasterRegistry.ts) for more disciplines.
          // RM-ACCESS-1 (owner 2026-10-20): ADMIN ONLY. It left PricingRoute, so Estimates lost
          // their read-only view; the calculator and the BoQ pricing panel keep pricing (they
          // never route here). RATE_MASTER_ACCESS admits the population `isNirmaanAdmin || isDeveloperProfile` does.
          {
            path: "rate-master",
            element: <RoleRoute allowed={RATE_MASTER_ACCESS} what="the Rate Master" />,
            children: [
              { index: true, lazy: () => import("@/pages/pricing/rate-master/RateMasterPage") },
            ],
          },

          // AI Suggest Records (SRS-2, owner QR-WHERE (a) 2026-11-27): every AI Suggest run's rows with their AI input,
          // reply, final values and suggested rates. ADMIN ONLY (and the Software Developer, ADR-0055) --
          // Rate Master's own guard; the server checks too.
          {
            path: "suggest-records",
            element: <RoleRoute allowed={RATE_MASTER_ACCESS} what="the AI Suggest Records" />,
            children: [
              { index: true, lazy: () => import("@/pages/suggest-records/SuggestRecordsPage") },
            ],
          },

          // Bulk Import Transactions -- ONE screen (slices X3 + X4): a master table of every staged
          // transfer, with the summary of a chosen import above it and the upload in a dialog.
          // Guarded to Accountant / Accountant Lead / Admin; the backend gate in
          // api/outflow_import/permissions.py is the real boundary. Single top-level segment, which
          // is what the sidebar's active-item matching keys on.
          //
          // ⚠️ BOTH ROUTES RENDER THE SAME PAGE, and ":id" is KEPT for exactly one reason: every
          // link and bookmark written before X3 points at a batch. It now lands on the master table
          // pre-scoped to that import rather than 404ing. The "new" route is GONE -- the upload is
          // a dialog on the master screen, so there is nowhere for it to go.
          //
          // ⚠️ RENAMED FROM `bulk-import-outflow` AT B8a, AND THERE IS DELIBERATELY NO REDIRECT
          // (owner ruling Q27, option a). The module now carries money IN as well as OUT, so the
          // screen is "Bulk Import Transactions"; existing bookmarks on the old path 404, and that
          // was accepted rather than mitigated. Do NOT add a redirect route back -- it would be a
          // reversal of the ruling, not a tidy-up.
          //
          // ⚠️ THE FOLDER, THE BACKEND MODULES AND ALL FIVE DOCTYPES KEEP THEIR `outflow_import`
          // NAMES (owner ruling Q1). A doctype rename is a migration with dynamic links and a
          // unique index riding on it and buys nothing; a user-facing name and an internal module
          // name do not have to match.
          {
            path: "bulk-import-transactions",
            element: <OutflowImportRoute />,
            children: [
              { index: true, lazy: () => import("@/pages/outflow-import/OutflowMasterPage") },
              { path: ":id", lazy: () => import("@/pages/outflow-import/OutflowMasterPage") },
            ],
          },

          { path: "pdf", element: <PDF /> }, // Should PDF rendering be a route? Or triggered differently?
          { path: "milestone-update", element: <NewMilestones /> },
          // Commented out routes from original:
          // { path: "delayed-pr", element: <DelayedPRSelect /> },
          // { path: "delayed-pr/:id", element: <DelayedPR /> },
          // --- Inventory + Warehouse: one sidebar entry, two tabs (InventoryWarehouseLayout) ---
          // Pathless layout: each tab keeps its own URL; the layout draws the tab strip.
          {
            element: <InventoryWarehouseLayout />,
            children: [
              { path: "inventory", element: <InventoryItemWisePage /> },
              { path: "warehouse", element: <Suspense fallback={null}><WarehouseStockPage /></Suspense> },
            ],
          },
          // The old "Request from Warehouse" page is now the New Transfer page with that
          // direction preselected; this keeps old bookmarks working.
          {
            path: "warehouse/request",
            element: <Navigate to="/internal-transfer-memos/create?type=warehouse-to-project" replace />,
          },

          // ======================================================
          // --- START: TDS APPROVAL SECTION ---
          // ======================================================
          {
            path: "tds-approval",
            children: [
              { index: true, element: <TDSApprovalList /> },
              { path: ":id", element: <TDSApprovalDetail /> },
            ],
          },
          // ======================================================
          // --- END: TDS APPROVAL SECTION ---
          // ======================================================

          // ======================================================
          // --- START: INTERNAL TRANSFER MEMOS SECTION ---
          // ======================================================
          {
            path: "internal-transfer-memos",
            children: [
              { index: true, element: <Suspense fallback={null}><InternalTransferMemosList /></Suspense> },
              { path: "create", element: <Suspense fallback={null}><CreateITMPage /></Suspense> },
              { path: ":id", element: <Suspense fallback={null}><ITMDetail /></Suspense> },
            ],
          },
          // ======================================================
          // --- END: INTERNAL TRANSFER MEMOS SECTION ---
          // ======================================================
        ],
      },
    ],
  },
];
