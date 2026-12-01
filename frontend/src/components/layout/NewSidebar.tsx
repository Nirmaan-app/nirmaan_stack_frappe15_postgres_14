import logo from "@/assets/logo-svg.svg";
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarHeader,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarMenuSub,
  SidebarMenuSubButton,
  SidebarMenuSubItem,
  SidebarTrigger,
  useSidebar
} from "@/components/ui/sidebar";
import {
  ArrowLeftRight,
  BlendIcon,
  ChevronRight,
  CircleDollarSign,
  ClipboardCheck,
  ClipboardMinus,
  HandCoins,
  PiggyBank,
  Banknote,
  BookUser,
  ReceiptText, FileUp,
  CreditCard,
  Dices,
  FileSpreadsheet,
  Landmark, PencilRuler, SquareStack,
  Warehouse,
  FileChartLine,
  PackageCheck,
  Tickets,
  Table2,
  TriangleAlert
} from "lucide-react";

import { messaging, VAPIDKEY } from "@/firebase/firebaseConfig";
import { PRICING_WORKBOOKS } from "@/pages/pricing/pricingWorkbooks";
import { NirmaanUsers } from "@/types/NirmaanStack/NirmaanUsers";
import { useNotificationStore } from "@/zustand/useNotificationStore";
import { getToken } from "firebase/messaging";
import {
  useFrappeGetDoc,
  useFrappeGetDocList,
  useFrappeUpdateDoc,
} from "frappe-react-sdk";
import { useDocTypeEventListener } from "@/lib/frappe";
import Cookies from "js-cookie";
import {
  BellRing,
  Calendar,
  LayoutGrid,
  List,
  Package,
  ReceiptIndianRupee,
  Shapes,
  ShoppingCart,
  SquareSquare,
  Store,
  UsersRound, Waypoints
} from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { UserNav } from "../nav/user-nav";
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from "../ui/collapsible";
import { Separator } from "../ui/separator";
import { useCountsBridge } from "@/hooks/useSidebarCounts";
import { useAppAccess } from "@/hooks/useAppAccess";
import { useExpenseAccess } from "@/hooks/useExpenseAccess";
import { showsExpenses } from "@/utils/expenseAccess";
import {
  ACCOUNTANT_LEAD_PROFILE,
  ACCOUNTANT_PROFILE,
  CHEQUE_ACCESS_PROFILES,
  HOD_ACCESS,
  HR_EXECUTIVE_PROFILE,
  HR_LEAD_PROFILE,
  MATERIAL_PROCUREMENT_PROFILES,
  NON_PROJECT_INFLOWS_ACCESS,
  PMO_EXECUTIVE_PROFILE,
  PROCUREMENT_PROFILES,
  PROJECT_LEAD_PROFILE,
  SERVICE_PROCUREMENT_PROFILES,
  canUseProjectBilling,
  isMaterialProcurementProfile,
  isNirmaanAdmin,
  isProcurementProfile,
  ADMIN_PROFILE,
  DEVELOPER_PROFILE,
  isAdminProfile,
  isDeveloperProfile,
} from "@/constants/roles";
import { payeesSidebarPlace } from "@/utils/payees/payeeRoutes";

export function NewSidebar() {
  const [role, setRole] = useState<string | null>(null);
  const location = useLocation();

  const navigate = useNavigate();

  const user_id = Cookies.get("user_id") ?? "";

  // While the app is locked (utils/appAccess.ts) -- or still being checked, so no item shows and then vanishes --
  // the menu is the Dashboard alone; the dashboard shows what to sort out first.
  const appAccess = useAppAccess();

  // * inside component body */
  // The badge counts are for menu items a locked person can't see: fetch them only once the app is open
  // (code review #12). A null user keeps the counts query off.
  useCountsBridge(appAccess.state === "open" ? user_id : null);
  const { access: expenseAccess } = useExpenseAccess();

  const [collapsedKey, setCollapsedKey] = useState<string | null>(null); // Tracks the currently open group

  const handleGroupToggle = useCallback((key: string) => {
    setCollapsedKey((prevKey) => (prevKey === key ? null : key));
  }, [collapsedKey]);

  const { toggleSidebar, isMobile, state } = useSidebar();

  const { data } = useFrappeGetDoc<NirmaanUsers>(
    "Nirmaan Users",
    user_id,
    user_id === "Administrator" ? null : undefined
  );

  useEffect(() => {
    if (data) {
      setRole(data.role_profile);
    }
  }, [data]);

  const { clear_notifications, add_all_notific_directly } =
    useNotificationStore();
  // const { db } = useContext(FrappeContext) as FrappeConfig;

  // Fetch all notifications that are unseen for the current user
  const { data: notificationsData, mutate: notificationsDataMutate } = useFrappeGetDocList(
    "Nirmaan Notifications",
    {
      fields: ["name", "creation", "description", "docname", "document", "event_id", "project", "recipient", "recipient_role", "seen", "sender", "title", "type", "work_package", "action_url"],
      filters: [["recipient", "=", user_id]],
      limit: 500,
      orderBy: { field: "creation", order: "desc" },
    }
  );

  // On initial render, segregate notifications and store in Zustand
  useEffect(() => {
    if (notificationsData) {
      clear_notifications();
      // notificationsData.forEach((notification: any) => {
      //   add_new_notification({
      //     name: notification.name,
      //     creation: notification.creation,
      //     description: notification.description,
      //     docname: notification.docname,
      //     document: notification.document,
      //     event_id: notification.event_id,
      //     project: notification.project,
      //     recipient: notification.recipient,
      //     recipient_role: notification.recipient_role,
      //     seen: notification.seen,
      //     sender: notification?.sender,
      //     title: notification.title,
      //     type: notification.type,
      //     work_package: notification.work_package,
      //     action_url: notification?.action_url,
      //   });
      // });

      add_all_notific_directly(notificationsData)
    }
  }, [notificationsData, user_id, clear_notifications, add_all_notific_directly]);

  const { updateDoc } = useFrappeUpdateDoc();



  useDocTypeEventListener("Nirmaan Notifications", () => {
    console.log("Refetching Notification data due to socket event...");
    notificationsDataMutate?.(); // Always refetch notifications for the current user
  });

  const requestNotificationPermission = async () => {
    if (user_id && data) {
      try {
        const permission = await Notification.requestPermission();
        if (permission == "granted") {
          const registration = await navigator.serviceWorker.ready;
          const token = await getToken(messaging, {
            vapidKey: VAPIDKEY,
            serviceWorkerRegistration: registration,
          });
          if (data?.fcm_token !== token) {
            console.log("running fcm token updating");
            // Update token if it's different from the stored one
            await updateDoc("Nirmaan Users", user_id, {
              fcm_token: token,
              push_notification: "true",
            });
            console.log("Updated FCM Token:", token);
          } else if (data?.push_notification !== "true") {
            await updateDoc("Nirmaan Users", user_id, {
              push_notification: "true",
            });
            console.log("FCM Token already up-to-date.");
          }
        } else {
          if (data?.push_notification === "true") {
            await updateDoc("Nirmaan Users", user_id, {
              push_notification: "false",
            });
          }
          console.log("Unable to get permission to notify.");
        }
      } catch (error) {
        console.error("Error getting notification permission:", error);
      }
    }
  };

  useEffect(() => {
    requestNotificationPermission();
  }, [user_id, data]);

  // Customers is Admin-only by owner ruling -- PMO Executive is deliberately NOT
  // included. Packages Settings and Project GST were briefly gated the same way
  // and were reverted; PMO sees both.
  //
  // Kept as an inline spread rather than a second grouped block so the Admin
  // Options items stay in their existing visual order.
  const isAdminOnly = isNirmaanAdmin(role, user_id) || isDeveloperProfile(role);
  const payeesPlace = payeesSidebarPlace(role, user_id);

  const items = useMemo(() => [
    { key: "/", icon: LayoutGrid, label: "Dashboard" },
    ...(user_id == "Administrator" || [ADMIN_PROFILE, DEVELOPER_PROFILE, "Nirmaan PMO Executive Profile"].includes(role as string)
      ? [
        {
          key: "/reminders",
          icon: BellRing,
          label: "Reminders Dashboard",
        },
      ]
      : []),
    ...(["Nirmaan Sales Executive Profile", "Nirmaan Sales Lead Profile"].includes(role as string)
      ? [
        {
          key: "/projects",
          icon: BlendIcon,
          label: "Projects",
        },
        {
          key: "/project-invoices",
          icon: FileUp,
          label: "Project Invoices",
        },
        {
          key: "/in-flow-payments",
          icon: HandCoins,
          label: "Project Inflows",
        },
      ]
      : []),
    ...(user_id == "Administrator" || [ADMIN_PROFILE, DEVELOPER_PROFILE, "Nirmaan PMO Executive Profile"].includes(role as string)
      ? [
        {
          key: '/pmo-dashboard',
          icon: SquareStack,
          label: 'PMO Dashboard',
        },
      ]
      : []),
    ...(user_id == "Administrator" || isAdminProfile(role) || isDeveloperProfile(role) || role == "Nirmaan PMO Executive Profile" || role == "Nirmaan Estimates Executive Profile"
      ? [
        {
          key: "admin-actions",
          icon: Shapes,
          label: "Admin Options",
          children: [
            ...(user_id == "Administrator" || isAdminProfile(role) || isDeveloperProfile(role) || role == "Nirmaan PMO Executive Profile"
              ? [
                { key: "/projects", label: "Projects" },
                { key: "/users", label: "Users" },
                { key: "/products", label: "Products" },
                { key: "/asset-management", label: "Assets" },
                { key: "/vendors", label: "Vendors" },
                ...(isAdminOnly ? [{ key: "/customers", label: "Customers" }] : []),
                // Payees (#1466): the Admin's sits here with the other masters (`payeesSidebarPlace`).
                ...(payeesPlace === "admin-options" ? [{ key: "/payees", label: "Payees" }] : []),
                { key: "/packages-settings", label: "Packages Settings" },
                { key: "/tds-repository", label: "TDS Repository" },
                { key: "/project-gst", label: "Project GST" },
                // { key: "/all-AQs", label: "Approved Quotations" },
                //  { key: "/vendors-aq2", label: "AQ2 Vendors" },
              ]
              : []),
            ...(user_id == "Administrator" || [ADMIN_PROFILE, DEVELOPER_PROFILE, "Nirmaan Estimates Executive Profile"].includes(role as string)
              ? [
                { key: "/upload-boq/templates", label: "BoQ Templates" },
              ]
              : []),
          ],
        },
      ]
      : []),
    ...(role == "Nirmaan HR Executive Profile"
      ? [
        {
          key: "/users",
          icon: UsersRound,
          label: "Users",
        },
        {
          key: "/asset-management",
          icon: Package,
          label: "Assets",
        },
      ]
      : []),
    // HR Lead has every asset permission HR Executive has (owner, 2026-10-15), so the Assets link too.
    ...(role == "Nirmaan HR Lead Profile"
      ? [
        {
          key: "/asset-management",
          icon: Package,
          label: "Assets",
        },
      ]
      : []),
    ...(role == "Nirmaan Project Lead Profile" || role == "Nirmaan Accountant Profile" || role == "Nirmaan Accountant Lead Profile" || isProcurementProfile(role) || role == "Nirmaan Project Manager Profile" || role == "Nirmaan Estimates Executive Profile" || role == "Nirmaan Billing Executive Profile"
      ? [
        {
          key: "/projects",
          icon: BlendIcon,
          label: "Projects",
        },
      ]
      : []),
    // Products is the MATERIAL item master; Vendors and Assets are shared across
    // both procurement sides. They were one block before the material/service
    // split and had to be separated.
    ...(isMaterialProcurementProfile(role)
      ? [
        {
          key: "/products",
          icon: ShoppingCart,
          label: "Products",
        },
      ]
      : []),
    ...(isProcurementProfile(role)
      ? [
        {
          key: "/vendors",
          icon: Store,
          label: "Vendors",
        },
        {
          key: "/asset-management",
          icon: Package,
          label: "Assets",
        },
      ]
      : []),
    ...(role == "Nirmaan Accountant Profile" || role == "Nirmaan Accountant Lead Profile"
      ? [
        {
          key: "/vendors",
          icon: Store,
          label: "Vendors",
        },
        {
          key: "/customers",
          icon: UsersRound,
          label: "Customers",
        },
      ]
      : []),
    // ...(["Nirmaan Project Lead Profile", "Nirmaan Admin Profile"].includes(
    //   role
    // ) || user_id == "Administrator"
    //   ? [
    //       {
    //         key: "pl-actions",
    //         icon: Building2,
    //         label: "Procurement Actions",
    //         children: [
    //           { key: "/prs&milestones", label: "PRs & Milestones" },
    // {
    //   key: "/approve-new-pr",
    //   label: "Approve PR",
    //   count:
    //     role === "Nirmaan Admin Profile" ||
    //     user_id === "Administrator"
    //       ? adminPrCounts.pending
    //       : prCounts.pending,
    // },
    // {
    //   key: "/approve-po",
    //   label: "Approve PO",
    //   count:
    //     role === "Nirmaan Admin Profile" ||
    //     user_id === "Administrator"
    //       ? adminPrCounts.approve
    //       : prCounts.approve,
    // },
    // {
    //   key: "/approve-amended-po",
    //   label: "Approve Amended PO",
    //   count:
    //     role === "Nirmaan Admin Profile" ||
    //     user_id === "Administrator"
    //       ? adminAmendPOCount
    //       : amendPOCount,
    // },
    // {
    //   key: "/approve-sent-back",
    //   label: "Approve Sent Back PO",
    //   count:
    //     role === "Nirmaan Admin Profile" ||
    //     user_id === "Administrator"
    //       ? adminNewApproveSBCount
    //       : newSBApproveCount,
    // },
    // {
    //   key: "/approve-service-request",
    //   label: "Approve Service Order",
    //   count:
    //     role === "Nirmaan Admin Profile" ||
    //     user_id === "Administrator"
    //       ? adminSelectedSRCount
    //       : selectedSRCount,
    // },
    // {
    //   key: "/approve-amended-so",
    //   label: "Approve Amended SO",
    //   count:
    //     role === "Nirmaan Admin Profile" ||
    //     user_id === "Administrator"
    //       ? adminAmendedSRCount
    //       : amendedSRCount,
    // },
    // ...(role !== "Nirmaan Project Lead Profile" ? [
    //   {
    //     key: "/approve-payments",
    //     label: "Approve Payments",
    //     count:
    //       role === "Nirmaan Admin Profile" ||
    //       user_id === "Administrator"
    //         ? adminPaymentsCount.requested
    //         : paymentsCount.requested,
    //   },
    // ] : []),
    //       ],
    //     },
    //   ]
    // : []),

    ...(user_id == "Administrator" || [ADMIN_PROFILE, DEVELOPER_PROFILE, "Nirmaan PMO Executive Profile", ...PROCUREMENT_PROFILES, "Nirmaan Estimates Executive Profile", "Nirmaan Billing Executive Profile", "Nirmaan Project Lead Profile", "Nirmaan Design Lead Profile", "Nirmaan Design Executive Profile"].includes(role as string)
      ? [
        {
          key: '/item-price',
          icon: Dices,
          label: 'Item Price Search',
        },
      ]
      : []),
    ...(user_id == "Administrator" || [ADMIN_PROFILE, DEVELOPER_PROFILE, ...PROCUREMENT_PROFILES, "Nirmaan Estimates Executive Profile", "Nirmaan Project Lead Profile"].includes(role as string)
      ? [
        {
          key: '/upload-boq',
          icon: FileSpreadsheet,
          label: 'Upload BoQ',
        },
      ]
      : []),
    // Pricing Module (PM-2 -> PW-1). ONE role gate, three flat items generated from
    // the PRICING_WORKBOOKS registry (the single source shared with the routes and
    // the page). Flat items, not a collapsible group -- the sidebar's only real
    // group is "Admin Options"; everything else here is top-level. Same access
    // strings as <PricingRoute />: Administrator + Admin / Estimates Executive profile.
    ...(user_id == "Administrator" || [ADMIN_PROFILE, DEVELOPER_PROFILE, "Nirmaan Estimates Executive Profile"].includes(role as string)
      ? PRICING_WORKBOOKS.map((w) => ({
        key: w.path,
        icon: Table2,
        label: w.label,
      }))
      : []),
    // Rate Master (RM-2) -- one static flat item beside the pricing workbooks. RM-ACCESS-1 (owner
    // 2026-10-20): ADMIN ONLY, narrower than the workbooks above -- the same check as its route guard.
    ...(isNirmaanAdmin(role, user_id) || isDeveloperProfile(role)
      ? [{ key: "/rate-master", icon: Table2, label: "Rate Master" },
        // AI Suggest Records (SRS-2): directly under Rate Master, the same Admin check as its route guard.
        { key: "/suggest-records", icon: Table2, label: "AI Suggest Records" }]
      : []),



    ...([
      ...MATERIAL_PROCUREMENT_PROFILES,
      ADMIN_PROFILE,
      DEVELOPER_PROFILE,
      "Nirmaan PMO Executive Profile",
      "Nirmaan Project Lead Profile"
    ].includes(role as string) || user_id == "Administrator"
      ? [
        {
          key: "/procurement-requests",
          icon: List,
          label: "Procurement Requests",
        },
      ]
      : []),
    ...(user_id == "Administrator" || [
      ...MATERIAL_PROCUREMENT_PROFILES,
      ADMIN_PROFILE,
      DEVELOPER_PROFILE,
      "Nirmaan PMO Executive Profile",
      "Nirmaan Project Lead Profile",
      "Nirmaan Accountant Profile",
      "Nirmaan Accountant Lead Profile",
      "Nirmaan Estimates Executive Profile",
      "Nirmaan Billing Executive Profile"
    ].includes(role as string)
      ? [
        {
          key: "/purchase-orders",
          icon: ShoppingCart,
          label: "Purchase Orders",
        },
      ]
      : []),
    ...(user_id == "Administrator" || ["Nirmaan Accountant Profile", "Nirmaan Accountant Lead Profile", ADMIN_PROFILE, DEVELOPER_PROFILE, "Nirmaan PMO Executive Profile", ...SERVICE_PROCUREMENT_PROFILES, "Nirmaan Project Lead Profile"].includes(role as string)
      ? [

        {
          key: "/service-requests",
          icon: SquareSquare,
          label: "Work Orders",
          // count: role === "Nirmaan Admin Profile" ||
          //         user_id === "Administrator"
          //         ? (adminPendingSRCount || 0) + (adminApprovedSRCount || 0)
          //         : (pendingSRCount || 0) + (approvedSRCount || 0),
        },

      ]
      : []),

    ...(user_id == "Administrator" || [ADMIN_PROFILE, DEVELOPER_PROFILE, "Nirmaan PMO Executive Profile", "Nirmaan Project Lead Profile", "Nirmaan Estimates Executive Profile", "Nirmaan Billing Executive Profile", ...SERVICE_PROCUREMENT_PROFILES].includes(role as string)
      ? [
        {
          key: '/work-order-rate-card',
          icon: Tickets,
          label: 'Work Order Rate Card',
        },
      ]
      : []),


    // ...(role == "Nirmaan Procurement Executive Profile" ||
    // user_id == "Administrator" ||
    // role == "Nirmaan Admin Profile"
    //   ? [
    //       {
    //         key: "/sent-back-requests",
    //         icon: SendToBack,
    //         label: "Sent Back Requests",
    //         count:
    //              role === "Nirmaan Admin Profile" ||
    //              user_id === "Administrator"
    //                ? (adminNewSBCounts.rejected || 0) + (adminNewSBCounts.cancelled || 0) + (adminNewSBCounts.delayed || 0)
    //                : (newSBCounts.rejected || 0) + (newSBCounts.cancelled || 0) + (newSBCounts.delayed || 0),
    //       },
    //     ]
    //   : []),
    // Bulk Import Transactions (S3; renamed from Bulk Import Outflow at B8a -- the module now
    // carries money IN as well as OUT). Owner ruling: Accountant / Accountant Lead / Admin.
    // The `user_id == "Administrator"` disjunct is NOT redundant -- this component skips the
    // Nirmaan Users fetch for Administrator, so `role` is null there (unlike useUserData(),
    // which fakes it to "Nirmaan Admin Profile"). Every entry in this file carries it.
    ...(user_id == "Administrator" || ["Nirmaan Accountant Profile", "Nirmaan Accountant Lead Profile", ADMIN_PROFILE, DEVELOPER_PROFILE].includes(role as string)
      ? [
        {
          key: '/bulk-import-transactions',
          icon: Landmark,
          label: 'Bulk Import Transactions',
        },
      ]
      : []),
    // HR Executive added 2026-09-17 (owner): HR gets VIEW-ONLY tabs there (Reconciliation
    // Pending, Payment Done, Payments Pending, Payment By Me, and All Payments since #1476) --
    // `paymentsTabSet` holds it to them. HR LEAD added #1476 (spec #1470): the same view-only
    // tabs, landing on "Payment Raised By Me".
    ...(user_id == "Administrator" || [ACCOUNTANT_PROFILE, ACCOUNTANT_LEAD_PROFILE, ADMIN_PROFILE, DEVELOPER_PROFILE, PMO_EXECUTIVE_PROFILE, PROJECT_LEAD_PROFILE, HR_EXECUTIVE_PROFILE, HR_LEAD_PROFILE, ...PROCUREMENT_PROFILES].includes(role as string)
      ? [
        {
          key: '/project-payments',
          icon: CircleDollarSign,
          // Renamed 2026-09-15: the screen is becoming the unified money-out queue,
          // carrying project + non-project EXPENSES alongside vendor payments.
          // ⚠️ The flat-nav Set below matches on this LABEL — both strings move together.
          // The ROUTE stays `/project-payments`: eight backend notification deep links
          // point at it, so renaming the key would 404 live and historical sends.
          label: 'Project Payment & Expense',
        },
      ]
      : []),
    // Cheque Tracker (#1483): it was Reports › Payment › Cheque Payment. Reads the same constant as the route
    // guard (routesConfig.tsx); every `api/cheques/` endpoint enforces it. Project Managers are not in it.
    // ⚠️ The flat-nav Set below matches on this LABEL — both strings move together.
    ...(user_id == "Administrator" || CHEQUE_ACCESS_PROFILES.includes(role as string)
      ? [
        {
          key: '/cheque-tracker',
          icon: Banknote,
          label: 'Cheque Tracker',
        },
      ]
      : []),
    // Expenses (spec #1494, #1506): shown to someone who can raise at least one expense type, or who
    // reviews -- the server's answer (`useExpenseAccess`, `access.opens_expenses`), read from the same
    // `Expense Type.allowed_roles` the request-creating call enforces, and the same answer the
    // `/expense` route guard (`ExpenseRoute`) reads. It replaced a fixed profile list that left out
    // Project Lead (who raises three types) and kept in profiles that could raise nothing.
    // ⚠️ The flat-nav Set below matches on this LABEL — both strings move together.
    ...(showsExpenses(expenseAccess)
      ? [
        {
          key: '/expense',
          icon: Landmark,
          label: 'Expenses',
        },
      ]
      : []),
    // Reimbursements (owner, 2026-10-22): every user claims back money they spent for work, so there is
    // no role gate -- the page shows each person their own tabs, and the server scopes every read
    // (`integrations/controllers/reimbursement.py`). The header's right action is "Raise Reimbursement".
    // ⚠️ The flat-nav Set below matches on this LABEL — both strings move together.
    {
      key: '/reimbursements',
      icon: ReceiptIndianRupee,
      label: 'Reimbursements',
    },
    // Payment TDS Deduction (Tax Deducted at Source) has NO sidebar item of its own -- the ledger
    // lives in the Reports hub under the "Payment" tab (pages/reports), gated there by
    // the same PAYMENT_TDS_ACCESS constant. Its old `/payment-tds-deductions` route was removed
    // (owner, 2026-10-07).
    // ── "Expense" HIDDEN from the sidebar (owner, 15 Sep 2026) ──────────────────
    //
    // Expenses are worked from "Project Payment & Expense": the unified queue lists all three
    // money-out ledgers. They are raised through New Expense on the Expenses page (spec #1494).
    // A second nav entry pointing at the same ledger records was two doors into one room.
    //
    // ⚠️ HIDDEN, NOT DELETED — exactly like PO Wise / All Payments on the payments tab
    // strip. `/expense/project` and `/expense/non-project` still RESOLVE
    // (routesConfig.tsx), so existing links, bookmarks and any deep link keep working;
    // only the nav button is gone. Restoring it is un-commenting this block.
    //
    // ⚠️ IF RESTORED, the label must ALSO go back into the flat-nav Set further down
    // (search: "Credit Payments") — that Set is matched by LABEL, and an entry missing
    // from it renders as a collapsible group with a chevron that swallows the click.
    //
    // HR Executive was in this gate. Since 2026-09-17 it is in the "/project-payments" gate
    // above instead, with four view-only tabs.
    // ...(user_id == "Administrator" || ["Nirmaan Accountant Profile", "Nirmaan Accountant Lead Profile", "Nirmaan Admin Profile", "Nirmaan PMO Executive Profile", ...PROCUREMENT_PROFILES, "Nirmaan HR Executive Profile"].includes(role as string)
    //   ? [
    //     {
    //       // Unified Expense module: Misc Project + Non-Project tabs. Links to the
    //       // default (Misc Project) tab; the tab strip handles switching.
    //       key: '/expense/project',
    //       icon: Landmark,
    //       label: 'Expense',
    //     },
    //   ]
    //   : []),
    ...(user_id == "Administrator" || ["Nirmaan Accountant Profile", "Nirmaan Accountant Lead Profile", ADMIN_PROFILE, DEVELOPER_PROFILE, "Nirmaan PMO Executive Profile", ...PROCUREMENT_PROFILES, "Nirmaan Project Lead Profile"].includes(role as string)
      ? [
        {
          key: '/credits',
          icon: CreditCard,
          label: 'Credit Payments',
        },

      ]
      : []),

    // PMO sees In-Flow Payments and Project Invoices view-only (owner, 2026-10-28).
    ...(user_id == "Administrator" || ["Nirmaan Accountant Profile", "Nirmaan Accountant Lead Profile", ADMIN_PROFILE, DEVELOPER_PROFILE, "Nirmaan PMO Executive Profile"].includes(role as string)
      ? [
        {
          key: '/in-flow-payments',
          icon: HandCoins,
          label: 'In-Flow Payments',
        },
      ]
      : []),
    // Non-Project Inflows (#1265) -- directly under In-Flow Payments. Reads the same constant as the
    // route guard (routesConfig.tsx) so the link and the route agree.
    ...(user_id == "Administrator" || NON_PROJECT_INFLOWS_ACCESS.includes(role as string)
      ? [
        {
          key: '/non-project-inflows',
          icon: PiggyBank,
          label: 'Non-Project Inflows',
        },
      ]
      : []),
    // Payees (spec #1420) for the Accountants; the Admin's is in Admin Options (#1466). Both read the
    // same constant as the route guard (routesConfig.tsx).
    ...(payeesPlace === "top-level"
      ? [
        {
          key: '/payees',
          icon: BookUser,
          label: 'Payees',
        },
      ]
      : []),
    ...(user_id == "Administrator" || ["Nirmaan Accountant Profile", "Nirmaan Accountant Lead Profile", ADMIN_PROFILE, DEVELOPER_PROFILE, "Nirmaan PMO Executive Profile", ...PROCUREMENT_PROFILES].includes(role as string)
      ? [
        {
          key: '/invoice-reconciliation',
          icon: ReceiptText,
          label: 'Vendor Invoice Recon',
        },
      ]
      : []),
    ...(user_id == "Administrator" || ["Nirmaan Accountant Profile", "Nirmaan Accountant Lead Profile", ADMIN_PROFILE, DEVELOPER_PROFILE, "Nirmaan PMO Executive Profile"].includes(role as string)
      ? [
        {
          key: '/project-invoices',
          icon: FileUp,
          label: 'Project Invoices',
        },
      ]
      : []),
    ...(user_id == "Administrator" || ["Nirmaan Accountant Profile", "Nirmaan Accountant Lead Profile", ADMIN_PROFILE, DEVELOPER_PROFILE, "Nirmaan PMO Executive Profile", ...PROCUREMENT_PROFILES, "Nirmaan Project Manager Profile", "Nirmaan Project Lead Profile"].includes(role as string)
      ? [
        {
          key: '/reports',
          icon: ClipboardMinus,
          label: 'Reports',
        },
      ]
      : []),
    ...(user_id == "Administrator" || [ADMIN_PROFILE, DEVELOPER_PROFILE, "Nirmaan PMO Executive Profile", "Nirmaan Project Lead Profile", "Nirmaan Project Manager Profile", ...MATERIAL_PROCUREMENT_PROFILES].includes(role as string)
      ? [
        {
          key: '/inventory',
          icon: Warehouse,
          // ⚠️ Matched by label in the flat-button set below: rename both together.
          label: 'Inventory / Warehouse',
        },
      ]
      : []),
    ...(user_id == "Administrator" || [ADMIN_PROFILE, DEVELOPER_PROFILE, "Nirmaan PMO Executive Profile", ...MATERIAL_PROCUREMENT_PROFILES, "Nirmaan Project Lead Profile", "Nirmaan Project Manager Profile"].includes(role as string)
      ? [
        {
          key: '/internal-transfer-memos',
          icon: ArrowLeftRight,
          label: 'Internal Transfer Memos',
        },
      ]
      : []),
    ...(user_id == "Administrator" || [ADMIN_PROFILE, DEVELOPER_PROFILE, "Nirmaan PMO Executive Profile", ...PROCUREMENT_PROFILES, "Nirmaan Estimates Executive Profile", "Nirmaan Billing Executive Profile", "Nirmaan Project Lead Profile"].includes(role as string)
      ? [
        {
          key: '/tds-repository',
          icon: Waypoints,
          label: 'TDS Repository',
        },
      ]
      : []),
    ...(user_id == "Administrator" || [ADMIN_PROFILE, DEVELOPER_PROFILE, "Nirmaan PMO Executive Profile", "Nirmaan Project Lead Profile", "Nirmaan Project Manager Profile"].includes(role as string)
      ? [
        {
          key: '/tds-approval',
          icon: ClipboardCheck,
          label: 'TDS Approval',
        },
      ]
      : []),
    ...(user_id == "Administrator" || ["Nirmaan Design Lead Profile", ADMIN_PROFILE, DEVELOPER_PROFILE, "Nirmaan PMO Executive Profile", "Nirmaan Design Executive Profile", "Nirmaan Project Lead Profile", "Nirmaan Project Manager Profile"].includes(role as string)
      ? [
        {
          key: '/design-tracker',
          icon: PencilRuler,
          label: 'Design Tracker',
        },
      ]
      : []),

   ...(user_id == "Administrator" || ["Nirmaan Design Lead Profile", ADMIN_PROFILE, DEVELOPER_PROFILE, "Nirmaan PMO Executive Profile", "Nirmaan Design Executive Profile", "Nirmaan Project Lead Profile", "Nirmaan Project Manager Profile"].includes(role as string)
      ? [
        {
          key: "/snag-list",
          icon: TriangleAlert,
          label: "Snag List",
        },
      ]
      : []),
    ...(canUseProjectBilling(role as string, user_id)
      ? [
        {
          key: '/billing-tracker',
          icon: FileChartLine,
          label: 'Billing Tracker',
        },
      ]
      : []),
    ...(user_id == "Administrator" || [ADMIN_PROFILE, DEVELOPER_PROFILE, "Nirmaan PMO Executive Profile", "Nirmaan Project Manager Profile"].includes(role as string)
      ? [
        {
          key: '/commission-tracker',
          icon: FileChartLine,
          label: 'Commission Report Tracker',
        },
      ]
      : []),
    // Handover Documents, across every project. The roles are the ones that WORK a handover --
    // the same four `Project HOD Document` grants write to (System Manager / PMO / Project Lead /
    // Project Manager). The `/hod-tracker` route guard reads the same list.
    ...(user_id == "Administrator" || HOD_ACCESS.includes(role as string)
      ? [
        {
          key: '/hod-tracker',
          icon: PackageCheck,
          label: 'HOD Tracker',
        },
      ]
      : []),
    ...(user_id == "Administrator" || [ADMIN_PROFILE, DEVELOPER_PROFILE, "Nirmaan PMO Executive Profile", "Nirmaan Project Lead Profile", "Nirmaan Project Manager Profile", ...MATERIAL_PROCUREMENT_PROFILES].includes(role as string)
      ? [
        {
          key: '/critical-po-tracker',
          icon: ClipboardCheck,
          label: 'PO Tracker',
        },
      ]
      : []),
    ...(user_id == "Administrator" || [ADMIN_PROFILE, DEVELOPER_PROFILE, "Nirmaan PMO Executive Profile", "Nirmaan Project Lead Profile", "Nirmaan Project Manager Profile"].includes(role as string)
      ? [
        {
          key: '/work-plan-tracker',
          icon: Calendar,
          label: 'Work Plan Tracker',
        },
      ]
      : []),
    ...(user_id == "Administrator" || [ADMIN_PROFILE, DEVELOPER_PROFILE, "Nirmaan PMO Executive Profile", "Nirmaan Project Lead Profile", "Nirmaan Project Manager Profile", ...MATERIAL_PROCUREMENT_PROFILES].includes(role as string)
      ? [
        {
          key: '/material-plan-tracker',
          icon: Package,
          label: 'Material Plan Tracker',
        },
      ]
      : []),
    ...(user_id == "Administrator" || [ADMIN_PROFILE, DEVELOPER_PROFILE, "Nirmaan PMO Executive Profile", "Nirmaan Project Lead Profile"].includes(role as string)
      ? [
        {
          key: '/cashflow-plan-tracker',
          icon: CircleDollarSign,
          label: 'Cashflow Plan Tracker',
        },
      ]
      : []),



  ], [user_id, role, isAdminOnly, payeesPlace, expenseAccess]);

  const allKeys = useMemo(() => new Set([
    "projects",
    "users",
    "products",
    "asset-management",
    "vendors",
    "customers",
    "packages-settings",
    "product-packages",
    "milestone-packages",
    "design-packages",
    "tds-repository",
    "project-gst",
    "critical-po-categories",
    "all-AQs",
    "item-price",
    // 'vendors-aq2', new tab ui-fix
    "prs&milestones",
    // "approve-new-pr",
    // "approve-po",
    // "approve-sent-back",
    // "approve-amended-po",
    // "approve-payments",
    "procurement-requests",
    "purchase-orders",
    "sent-back-requests",
    "service-requests",
    "service-requests-list",
    // "approve-service-request",
    // "approve-amended-so",
    // "choose-service-vendor",
    // "approved-sr",
    "notifications",
    "project-payments",
    "cheque-tracker",
    "credits",
    "in-flow-payments",
    "non-project-inflows",
    "payees",
    "reimbursements",
    'invoice-reconciliation',
    'project-invoices',
    'expense',
    'reports',
    'design-tracker',
    'snag-list',
    'hod-tracker',
    'critical-po-tracker',
    'work-plan-tracker',
    'material-plan-tracker',
    'cashflow-plan-tracker',
    'tds-approval',
    'inventory',
    'internal-transfer-memos',
    'warehouse',
    'help-repository',
    "work-order-rate-card",
    "pmo-dashboard",
    "reminders",
    'commission-tracker',
    // Billing Tracker; its /billing-tracker/:projectId page falls back to this first segment.
    'billing-tracker',
    "upload-boq",
    // Pricing Module (PW-1): one key per registry workbook.
    ...PRICING_WORKBOOKS.map((w) => w.path.slice(1)),
    // Rate Master (RM-2).
    "rate-master",
    // AI Suggest Records (SRS-2).
    "suggest-records",
    // Bulk Import Transactions (S3).
    "bulk-import-transactions",
    "upload-boq/templates",
  ]), [])

  const selectedKeys = useMemo(() => {
    const segs = location.pathname.slice(1).split("/");
    const twoSeg = segs.slice(0, 2).join("/");
    if (segs.length >= 2 && allKeys.has(twoSeg)) return twoSeg;
    const first = segs[0] ?? "";
    return allKeys.has(first) ? first : "";
  }, [location.pathname]);


  const groupMappings = useMemo(() => ({
    "admin-actions": ["users", "products", "asset-management", "vendors", "customers", "payees", "packages-settings", "tds-repository", "all-AQs", "project-gst", "upload-boq/templates"],
    "/asset-management": ["asset-management"],
    "/projects": ["projects"],
    "/products": ["products"],
    "/vendors": ["vendors"],
    "/customers": ["customers"],
    "/item-price": ["item-price"],
    "/procurement-requests": ["procurement-requests", "prs&milestones", "sent-back-requests"],
    "/service-requests": ["service-requests", "service-requests-list"],
    "/purchase-orders": ["purchase-orders"],
    "/project-payments": ["project-payments"],
    "/cheque-tracker": ["cheque-tracker"],
    "/credits": ["credits"],
    "/in-flow-payments": ["in-flow-payments"],
    "/non-project-inflows": ["non-project-inflows"],
    "/payees": ["payees"],
    "/reimbursements": ["reimbursements"],
    "/invoice-reconciliation": ["invoice-reconciliation"],
    "/project-invoices": ["project-invoices"],
    // Keyed on the module ROOT so every tab (requests / project / non-project) keeps the
    // sidebar entry highlighted -- they share the first path segment.
    "/expense": ["expense"],
    "/reports": ["reports"],
    '/design-tracker': ['design-tracker'],
    '/snag-list': ['snag-list'],
    '/hod-tracker': ['hod-tracker'],
    '/critical-po-tracker': ['critical-po-tracker'],
    '/work-plan-tracker': ['work-plan-tracker'],
    '/material-plan-tracker': ['material-plan-tracker'],
    '/cashflow-plan-tracker': ['cashflow-plan-tracker'],
    '/tds-approval': ['tds-approval'],
    // Warehouse is a tab of the "Inventory / Warehouse" entry (InventoryWarehouseLayout), so
    // /warehouse keeps that entry highlighted. 'warehouse' stays in allKeys for that match.
    '/inventory': ['inventory', 'warehouse'],
    '/internal-transfer-memos': ['internal-transfer-memos'],
    '/help-repository': ['help-repository'],
    '/commission-tracker': ['commission-tracker'],
    '/billing-tracker': ['billing-tracker'],
    '/pmo-dashboard': ['pmo-dashboard'],
    '/reminders': ['reminders'],
    '/work-order-rate-card': ['work-order-rate-card'],
    '/upload-boq': ['upload-boq'],
    // Pricing Module (PW-1): each registry workbook maps to its own single-segment
    // key, which is what drives the active-item highlight.
    ...Object.fromEntries(
      PRICING_WORKBOOKS.map((w) => [w.path, [w.path.slice(1)]])
    ),
    // Rate Master (RM-2): single-segment key drives the active-item highlight.
    "/rate-master": ["rate-master"],
    // AI Suggest Records (SRS-2): single-segment key drives the active-item highlight.
    "/suggest-records": ["suggest-records"],
    // Bulk Import Transactions: the deep-link route /bulk-import-transactions/:id falls back to the first
    // segment, so the item stays highlighted when a link scopes the table to one import. (The
    // /new child route went away at X4 -- uploading is a dialog on the same screen now.)
    "/bulk-import-transactions": ["bulk-import-transactions"],
  }), []);

  const openKey = useMemo(() => {
    // For roles with standalone menu items, prioritize standalone routes
    const standaloneRoles = ["Nirmaan Project Lead Profile", "Nirmaan Accountant Profile", "Nirmaan Accountant Lead Profile", ...PROCUREMENT_PROFILES];
    const isStandaloneRole = standaloneRoles.includes(role as string);

    // Check standalone routes first for standalone roles
    if (isStandaloneRole) {
      if (selectedKeys === "projects") return "/projects";
      if (selectedKeys === "products") return "/products";
      if (selectedKeys === "vendors") return "/vendors";
      if (selectedKeys === "customers") return "/customers";
      if (selectedKeys === "payees") return "/payees";
      if (selectedKeys === "asset-management") return "/asset-management";
    }

    for (const [group, keys] of Object.entries(groupMappings)) {
      if (keys.includes(selectedKeys)) return group;
    }
    return "";
  }, [selectedKeys, role, groupMappings]);


  // const defaultOpenKeys = useMemo(() => {
  //   return new Set(["admin-actions"]);
  // }, [openKey]);

  const handleCloseMobile = useCallback(() => {
    if (isMobile) {
      toggleSidebar();
    }
  }, [isMobile, toggleSidebar]);

  useEffect(() => {
    if (["admin-actions"].includes(openKey)) {
      setCollapsedKey(openKey)
    }
  }, [])

  const visibleItems = appAccess.state === "open" ? items : items.filter((item) => item.key === "/");

  return (
    <Sidebar collapsible="icon">
      <SidebarHeader className="h-14 min-h-[56px] flex flex-row items-center justify-between px-3 border-b border-border/40">
        {!isMobile ? (
          state === "expanded" ? (
            <Link to={"/"} className="flex items-center">
              <img src={logo} alt="Nirmaan" width="140" height="40" />
            </Link>
          ) : null
        ) : (
          <Link to={"/"} className="flex items-center">
            <img
              onClick={handleCloseMobile}
              src={logo}
              alt="Nirmaan"
              width="140"
              height="40"
            />
          </Link>
        )}
        <SidebarTrigger
          className={`${state === "expanded" ? "bg-gray-100" : "mx-auto"}`}
        />
      </SidebarHeader>
      <SidebarContent
        className={`scrollbar-container overflow-x-hidden group-data-[collapsible=icon]:overflow-y-auto ${state === "collapsed" ? "scrollbar-hide" : ""
          }`}
      >
        <SidebarGroup>
          <SidebarMenu>
            {visibleItems.map((item) => (
              <Collapsible
                key={item.key}
                open={collapsedKey === item?.key}
                // defaultOpen={defaultOpenKeys.has(item.key)}
                className="group/collapsible"
                asChild
              >
                <SidebarMenuItem>

                  {new Set(["Dashboard",
                    "Item Price Search",
                    "TDS Repository",
                    "Procurement Requests",
                    "Purchase Orders",
                    "Project Payment & Expense",
                    // Cheque Tracker (#1483): flat nav button, same trap as Non-Project Inflows below.
                    "Cheque Tracker",
                    "Credit Payments",
                    "Sent Back Requests",
                    "Projects",
                    "Work Orders",
                    "In-Flow Payments",
                    "Project Inflows",
                    // Non-Project Inflows (#1265): flat nav button. It was first shipped WITHOUT this
                    // label, so it rendered as an empty group -- a chevron and a click that went nowhere.
                    "Non-Project Inflows",
                    // Payees (spec #1420): flat nav button, same trap as Non-Project Inflows above.
                    "Payees",
                    "Vendor Invoice Recon",
                    "Reports",
                    "Design Tracker",
                    // Flat nav button, NOT a group -- it has no `children`. Omitting the
                    // label here drops the item into the collapsible branch below, which
                    // renders a chevron and swallows the click (see the note further down).
                    "Snag List",
                    "Commission Report Tracker",
                    // Flat nav button, NOT a group. Same trap as Snag List and Non-Project
                    // Inflows above: leave this label out and the item falls into the
                    // collapsible branch, rendering a chevron that swallows the click.
                    "HOD Tracker",
                    // Flat nav button (no children), like the trackers around it.
                    "Billing Tracker",
                    "PO Tracker",
                    "Work Plan Tracker",
                    "Material Plan Tracker",
                    "Cashflow Plan Tracker",
                    "Project Invoices",
                    "Expenses",
                    "Reimbursements",
                    "Users",
                    "Assets",
                    "Vendors",
                    "Customers",
                    "Products",
                    "TDS Approval",
                    "Work Order Rate Card",
                    "Inventory / Warehouse",
                    "Internal Transfer Memos",
                    "PMO Dashboard",
                    "Reminders Dashboard",
                    "Upload BoQ",
                    // Pricing Module (PW-1): flat nav buttons, one per registry workbook.
                    ...PRICING_WORKBOOKS.map((w) => w.label),
                    // Rate Master (RM-2): flat nav button.
                    "Rate Master",
                    // AI Suggest Records (SRS-2): flat nav button - leave this label out and it renders as an empty group.
                    "AI Suggest Records",
                    // Bulk Import Transactions (S3): flat nav button. OMITTING THIS LABEL would
                    // drop the item into the collapsible-group branch below and render it wrong.
                    // ⚠️ IT IS MATCHED BY LABEL, so the B8a rename had to move BOTH this string and
                    // the menu entry's `label` in one edit -- either alone renders the item wrong.
                    "Bulk Import Transactions"]).has(item?.label) ? (
                    <SidebarMenuButton
                      className={`${((!openKey && selectedKeys !== "notifications" && item?.label === "Dashboard") || item?.key === openKey)
                        ? "bg-[#FFD3CC] text-[#D03B45] hover:text-[#D03B45] hover:bg-[#FFD3CC]"
                        : ""
                        } tracking-tight relative`}
                      onClick={() => {
                        if (isMobile) {
                          toggleSidebar();
                        }
                        navigate(item?.label === "Dashboard" ? "/" : item?.key);
                      }}
                      selectedKeys={selectedKeys}
                      tooltip={item.label}
                    >
                      {item.icon && <item.icon />}
                      <span className="font-medium">{item.label}</span>
                      {'count' in item && (item as { count?: number }).count !== 0 && state === "expanded" && (
                        <span className="absolute top-2 right-4 text-xs font-medium tabular-nums text-sidebar-foreground h-4 w-4 flex items-center justify-center">
                          {(item as { count?: number }).count}
                        </span>
                      )}
                    </SidebarMenuButton>
                  ) : (
                    <CollapsibleTrigger asChild>
                      <SidebarMenuButton
                        className={`${openKey === item?.key
                          ? `text-[#D03B45]  hover:text-[#D03B45] !important ${state === "collapsed" &&
                          !isMobile &&
                          "bg-[#FFD3CC]"
                          }`
                          : ""
                          } tracking-tight`}
                        onClick={() => handleGroupToggle(item.key)}
                        selectedKeys={selectedKeys}
                        tooltip={item.children}
                      >
                        {item.icon && <item.icon />}
                        <span className="font-medium">{item.label}</span>
                        <ChevronRight className="ml-auto mr-2 transition-transform duration-200 group-data-[state=open]/collapsible:rotate-90" />
                      </SidebarMenuButton>
                    </CollapsibleTrigger>
                  )}
                  <CollapsibleContent
                    className={`${collapsedKey === item?.key ? "animate-collapse-down" : "animate-collapse-up"}`}
                  >
                    <SidebarMenuSub className="space-y-1">
                      {item?.children?.map((subitem) => (
                        <SidebarMenuSubItem
                          className="relative"
                          key={subitem.key}
                        >
                          <SidebarMenuSubButton
                            onClick={handleCloseMobile}
                            className={`${`/${selectedKeys}` === subitem.key
                              ? "bg-[#FFD3CC] text-[#D03B45] hover:text-[#D03B45] hover:bg-[#FFD3CC]"
                              : ""
                              } rounded-md ${isMobile ? "w-60" : "w-52"}`}
                            asChild
                          >
                            <Link to={subitem.key}>
                              <span className="text-xs">{subitem.label}</span>
                            </Link>
                          </SidebarMenuSubButton>
                          {/* {subitem?.count !== 0 && (
                            <span className="absolute top-2 -right-2 text-xs font-medium tabular-nums text-sidebar-foreground h-4 w-4 flex items-center justify-center">
                              {subitem.count}
                            </span>
                          )} */}
                        </SidebarMenuSubItem>
                      ))}
                    </SidebarMenuSub>
                  </CollapsibleContent>
                </SidebarMenuItem>
              </Collapsible>
            ))}
          </SidebarMenu>
        </SidebarGroup>
      </SidebarContent>
      <SidebarFooter className="overflow-y-auto overflow-x-hidden">
        <Separator />
        <UserNav />
      </SidebarFooter>
    </Sidebar>
  );
}
