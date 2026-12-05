/**
 * Role-profile constants — the ONE owning module for "which role profiles count as X".
 *
 * ADR-0010 F1: a domain rule has one home. Before this file the procurement role
 * profile was written inline at ~90 call sites, which is why adding
 * `Nirmaan Procurement Lead Profile` (a real Role Profile with a real user, but a
 * string the frontend had never heard of) meant an empty sidebar and an empty
 * dashboard for that user.
 *
 * Mirrored server-side by `nirmaan_stack/services/role_profiles.py`. Keep the two
 * in sync — the backend is the enforcement boundary, this layer is UX.
 */

export const PROCUREMENT_EXECUTIVE_PROFILE = "Nirmaan Procurement Executive Profile";
export const PROCUREMENT_LEAD_PROFILE = "Nirmaan Procurement Lead Profile";
export const MATERIAL_PROCUREMENT_EXECUTIVE_PROFILE =
  "Nirmaan Material Procurement Executive Profile";
/**
 * A company-wide WO desk, like Estimates: NEVER assigned projects, sees all of them.
 * That rests on every piece agreeing -- no Assign button (`UserProjectsTab`), absent from
 * the project assignee picker (`ProjectOverviewTab`), outside `PROJECT_REQUIRED_PROFILES` (the app
 * access gate's no-project lock and the profile's Projects tab), plus the backend full-access lists
 * (`services/role_profiles.py` names them). One project assigned by mistake shrinks the
 * user's Frappe lists to that project while their counts still cover all projects.
 */
export const SERVICE_PROCUREMENT_EXECUTIVE_PROFILE =
  "Nirmaan Service Procurement Executive Profile";

/**
 * Procurement splits by WHAT IS BOUGHT, and the split is a VIEW split, not an
 * access boundary (owner ruling): a narrowed profile stops seeing the other
 * side's nav items, but its routes stay reachable and the server still answers.
 * Do not read these sets as security.
 *
 * Material = the PR -> PO chain and everything downstream of a material buy
 * (products, inventory, warehouse, transfers, delivery).
 * Service  = Work Orders, i.e. Service Requests, and the WO rate card.
 *
 * The two legacy profiles sit in BOTH sets on purpose:
 *   - Procurement Executive predates the split and keeps seeing everything, so
 *     the four existing users are untouched until they are migrated by hand.
 *   - Procurement Lead leads both sides.
 */
export const MATERIAL_PROCUREMENT_PROFILES: readonly string[] = [
  PROCUREMENT_EXECUTIVE_PROFILE,
  PROCUREMENT_LEAD_PROFILE,
  MATERIAL_PROCUREMENT_EXECUTIVE_PROFILE,
];

export const SERVICE_PROCUREMENT_PROFILES: readonly string[] = [
  PROCUREMENT_EXECUTIVE_PROFILE,
  PROCUREMENT_LEAD_PROFILE,
  SERVICE_PROCUREMENT_EXECUTIVE_PROFILE,
];

/**
 * Every profile carrying procurement access — the UNION, and the DEFAULT.
 *
 * This name and meaning are deliberately unchanged by the material/service
 * split: a shared surface (Projects, Vendors, Payments, Reports, BoQ upload)
 * belongs to every procurement person, and those call sites should keep reading
 * this set. Only material-only and service-only surfaces get narrowed.
 *
 * The direction matters. Defaulting to the union means a site someone forgets
 * to narrow shows one stray nav item -- it can never lock a user out of their
 * own job. Defaulting to a narrow set would fail the other way round.
 */
export const PROCUREMENT_PROFILES: readonly string[] = [
  PROCUREMENT_EXECUTIVE_PROFILE,
  PROCUREMENT_LEAD_PROFILE,
  MATERIAL_PROCUREMENT_EXECUTIVE_PROFILE,
  SERVICE_PROCUREMENT_EXECUTIVE_PROFILE,
];

/** Any procurement profile. The default for a SHARED surface. */
export const isProcurementProfile = (role?: string | null): boolean =>
  !!role && PROCUREMENT_PROFILES.includes(role);

/** Sees the material side (PR/PO and downstream). */
export const isMaterialProcurementProfile = (role?: string | null): boolean =>
  !!role && MATERIAL_PROCUREMENT_PROFILES.includes(role);

/** Sees the service side (Work Orders / Service Requests). */
export const isServiceProcurementProfile = (role?: string | null): boolean =>
  !!role && SERVICE_PROCUREMENT_PROFILES.includes(role);

export const BILLING_EXECUTIVE_PROFILE = "Nirmaan Billing Executive Profile";
export const BILLING_LEAD_PROFILE = "Nirmaan Billing Lead Profile";

/**
 * The billing desk. Distinct from Accountant (`Nirmaan Accountant Profile` /
 * `Nirmaan Accountant Lead Profile`), which owns the INVOICE side of a PO —
 * these two own the billing-document side.
 *
 * Note billing is otherwise a VIEW-ONLY profile on a PO: `PurchaseOrder.tsx`
 * folds Billing Executive into `estimatesViewing`, which hides Upload DC/MIR.
 * DC/MIR deletion is a deliberate exception (owner ruling) — billing is the
 * desk that catches a wrong or duplicate DC/MIR, so it must be able to remove
 * one without also gaining upload rights.
 */
export const BILLING_PROFILES: readonly string[] = [
  BILLING_EXECUTIVE_PROFILE,
  BILLING_LEAD_PROFILE,
];

/** Any billing profile. */
export const isBillingProfile = (role?: string | null): boolean =>
  !!role && BILLING_PROFILES.includes(role);

/** The Admin profile, and only it. */
export const ADMIN_PROFILE = "Nirmaan Admin Profile";
/**
 * The Software Developer profile. ADR-0055: it is allowed wherever Admin is, with no exceptions, and every check
 * names it next to `ADMIN_PROFILE` -- `[ADMIN_PROFILE, DEVELOPER_PROFILE, ...]`,
 * `isAdminProfile(role) || isDeveloperProfile(role)`, `isNirmaanAdmin(role, id) || isDeveloperProfile(role)` -- so
 * the reader sees it at the check. `roles.softwareDeveloper.test.ts` refuses a check that names Admin without it.
 * Server twin: `role_profiles.DEVELOPER_PROFILE`.
 */
export const DEVELOPER_PROFILE = "Nirmaan Software Developer Profile";
/** The Admin profile alone. Pure: the Administrator user is not a profile (see `isNirmaanAdmin`), nor is the developer. */
export const isAdminProfile = (role?: string | null): boolean => role === ADMIN_PROFILE;
/** The Software Developer profile alone. Pure, like `isAdminProfile`. */
export const isDeveloperProfile = (role?: string | null): boolean => role === DEVELOPER_PROFILE;
export const ACCOUNTANT_PROFILE = "Nirmaan Accountant Profile";
export const ACCOUNTANT_LEAD_PROFILE = "Nirmaan Accountant Lead Profile";
/** The accountants. Server twin: `role_profiles.ACCOUNTANT_PROFILES`. */
export const ACCOUNTANT_PROFILES: readonly string[] = [ACCOUNTANT_PROFILE, ACCOUNTANT_LEAD_PROFILE];
export const PMO_EXECUTIVE_PROFILE = "Nirmaan PMO Executive Profile";
export const HR_EXECUTIVE_PROFILE = "Nirmaan HR Executive Profile";
export const HR_LEAD_PROFILE = "Nirmaan HR Lead Profile";
export const PROJECT_LEAD_PROFILE = "Nirmaan Project Lead Profile";
export const PROJECT_MANAGER_PROFILE = "Nirmaan Project Manager Profile";

/**
 * User admins: the Users page, other people's profiles, Add New User, role profile changes, reset password, delete
 * (owner, 2026-12-03: HR Lead has everything HR Executive has). Server twin: `role_profiles.USER_ADMIN_PROFILES`,
 * the enforcement boundary for create / role change / reset; change the two together.
 */
export const USER_ADMIN_PROFILES: readonly string[] = [
  ADMIN_PROFILE,
  DEVELOPER_PROFILE,
  PMO_EXECUTIVE_PROFILE,
  HR_EXECUTIVE_PROFILE,
  HR_LEAD_PROFILE,
];

/** True when `role` (a role PROFILE) is a user admin. The Administrator user is checked by the caller. */
export const isUserAdminProfile = (role?: string | null): boolean => !!role && USER_ADMIN_PROFILES.includes(role);

/** HR Executive and HR Lead: HR Lead has everything HR Executive has (owner, 2026-12-03). */
export const HR_PROFILES: readonly string[] = [HR_EXECUTIVE_PROFILE, HR_LEAD_PROFILE];
export const isHrProfile = (role?: string | null): boolean => !!role && HR_PROFILES.includes(role);

/**
 * Profiles that can't use the app until a project is assigned (owner, 2026-10-22): while
 * `Nirmaan Users.has_project` is "false" the app access gate (`utils/appAccess.ts`) shows them only the
 * dashboard card. HR Lead and Billing Lead follow their Executives and are never locked for it; Service
 * Procurement is company-wide and never assigned projects.
 */
export const PROJECT_REQUIRED_PROFILES: readonly string[] = [
  PROJECT_MANAGER_PROFILE,
  PROJECT_LEAD_PROFILE,
  ...MATERIAL_PROCUREMENT_PROFILES,
];

/**
 * Client billing tracker (owner, 2026-10-03): Admin, PMO and billing profiles see
 * the project Billing tab and the Billing Tracker page, and may set up billing,
 * add or edit bills and log Supply DC. Mirrored server-side by
 * `role_profiles.PROJECT_BILLING_WRITE_PROFILES`, which is the ENFORCEMENT boundary.
 */
export const PROJECT_BILLING_PROFILES: readonly string[] = [
  ADMIN_PROFILE,
  DEVELOPER_PROFILE,
  PMO_EXECUTIVE_PROFILE,
  ...BILLING_PROFILES,
];

/** True when `role` (a role PROFILE) may use the client billing tracker. */
export const canUseProjectBilling = (role?: string | null, userId?: string | null): boolean =>
  userId === "Administrator" || (!!role && PROJECT_BILLING_PROFILES.includes(role));

/**
 * May edit a billing package's PO value and assigned users from its row on the project
 * Billing tab — Admin only for now (owner, 2026-10-03). UI-only: the setup endpoint still
 * accepts every billing writer, so this decides whether the ✏️ renders.
 */
export const canEditBillingPackage = (role?: string | null, userId?: string | null): boolean =>
  userId === "Administrator" || isAdminProfile(role) || isDeveloperProfile(role);

/**
 * May add, rename and delete packages in the Billing Packages tab (Admin Options →
 * Packages Settings). Mirrored server-side by `role_profiles.PROJECT_BILLING_PACKAGE_WRITE_PROFILES`,
 * checked by the package hooks, which is the ENFORCEMENT boundary; this only decides
 * whether the Add / Edit / Delete controls render.
 */
export const canManageBillingPackages = (role?: string | null, userId?: string | null): boolean =>
  userId === "Administrator" || isAdminProfile(role) || isDeveloperProfile(role) || role === BILLING_LEAD_PROFILE;

/**
 * May delete a DC / MIR (PO or ITM) — admin, PMO, procurement (they file them)
 * and billing (they catch the bad ones). Mirrored server-side by
 * `role_profiles.PDD_DELETE_PROFILES`, which is the ENFORCEMENT boundary;
 * this constant only decides whether the trash icon renders.
 */
export const PDD_DELETE_PROFILES: readonly string[] = [
  ADMIN_PROFILE,
  DEVELOPER_PROFILE,
  PMO_EXECUTIVE_PROFILE,
  ...PROCUREMENT_PROFILES,
  ...BILLING_PROFILES,
];

/** True when `role` (a role PROFILE) may delete a DC / MIR. */
export const canDeleteDeliveryDocument = (
  role?: string | null,
  userId?: string | null
): boolean =>
  userId === "Administrator" || (!!role && PDD_DELETE_PROFILES.includes(role));

/**
 * May upload, edit and delete a Material Test Certificate. Mirrored server-side by
 * `role_profiles.MTC_MANAGE_PROFILES`, which is the ENFORCEMENT boundary; this only
 * decides which buttons render.
 */
export const MTC_MANAGE_PROFILES: readonly string[] = [
  ADMIN_PROFILE,
  DEVELOPER_PROFILE,
  PMO_EXECUTIVE_PROFILE,
  ...PROCUREMENT_PROFILES,
];

/** True when `role` (a role PROFILE) may upload, edit any and delete an MTC. */
export const canManageMTC = (role?: string | null, userId?: string | null): boolean =>
  userId === "Administrator" || (!!role && MTC_MANAGE_PROFILES.includes(role));

/**
 * May upload an MTC on the PO page: the managers plus Project Manager and Project Lead (owner,
 * 2026-11-19). Mirrored server-side by `role_profiles.MTC_UPLOAD_PROFILES`; a PM / PL is also
 * held to their assigned projects there.
 */
export const MTC_UPLOAD_PROFILES: readonly string[] = [
  ...MTC_MANAGE_PROFILES,
  PROJECT_MANAGER_PROFILE,
  PROJECT_LEAD_PROFILE,
];

export const canUploadMTC = (role?: string | null, userId?: string | null): boolean =>
  userId === "Administrator" || (!!role && MTC_UPLOAD_PROFILES.includes(role));

/** May edit this MTC: a manager any; a Project Manager / Lead only one they uploaded. Never delete. */
export const canEditMTC = (role?: string | null, userId?: string | null, owner?: string | null): boolean =>
  canManageMTC(role, userId) || (!!userId && owner === userId && canUploadMTC(role, userId));

/**
 * The MTC list page and its dashboard card: Project Manager and Project Lead, each seeing
 * only the projects assigned to them. Mirrored server-side by
 * `role_profiles.MTC_PROJECT_SCOPED_PROFILES`.
 */
export const MTC_PAGE_PROFILES: readonly string[] = [
  PROJECT_MANAGER_PROFILE,
  PROJECT_LEAD_PROFILE,
];

/**
 * May remove a user from a project — the ✕ on the Project Overview "Assignees" card.
 * ADMIN ONLY, and deliberately narrower than assigning, which Admin / PMO / Project Lead
 * may do. Mirrors `role_profiles.is_nirmaan_admin`, which
 * `api/projects/assignees.remove_project_assignee` ENFORCES; this only decides whether
 * the ✕ renders.
 */
export const canRemoveProjectAssignee = (
  role?: string | null,
  userId?: string | null
): boolean => userId === "Administrator" || isAdminProfile(role) || isDeveloperProfile(role);

/**
 * May EDIT a Cashflow Plan row (PO / WO / Misc / Inflow) — Admin + PMO (owner ruling).
 * Narrower than who can SEE the Cashflow tab (Admin / PMO / Project Lead). UI-only: the
 * `Cashflow Plan` DocPerm still grants write/delete to every Nirmaan role, so this
 * decides whether the ✏️ renders, not what the server allows.
 */
export const canEditCashflowPlan = (
  role?: string | null,
  userId?: string | null
): boolean =>
  userId === "Administrator" || isAdminProfile(role) || isDeveloperProfile(role) || role === PMO_EXECUTIVE_PROFILE;

/**
 * May DELETE a Cashflow Plan row — Admin only; PMO may edit but not delete (owner
 * ruling). UI-only, same caveat as `canEditCashflowPlan`: decides whether the 🗑️ renders.
 */
export const canDeleteCashflowPlan = (
  role?: string | null,
  userId?: string | null
): boolean => userId === "Administrator" || isAdminProfile(role) || isDeveloperProfile(role);

/**
 * May act on the "Pending Invoice Approvals" queue — approve, reject, or re-run
 * the auto-approve gates on an invoice stuck behind a stale reason.
 *
 * Mirrored server-side by `role_profiles.INVOICE_APPROVAL_PROFILES`, which is
 * the ENFORCEMENT boundary; this constant only decides whether the controls
 * render. `InvoiceReconciliationContainer` reads the same predicate to gate the
 * Pending tab itself — a reviewer who cannot see the queue must not be offered a
 * button that sweeps it.
 *
 * PMO Executive was REMOVED on 2026-09-17 (PMO access review). Do not re-add PMO
 * without owner sign-off.
 */
const INVOICE_APPROVAL_PROFILES: readonly string[] = [ADMIN_PROFILE, DEVELOPER_PROFILE, ...ACCOUNTANT_PROFILES];

/** True when `role` (a role PROFILE) may action pending invoice approvals. */
export const canActionInvoiceApprovals = (
  role?: string | null,
  userId?: string | null
): boolean =>
  userId === "Administrator" ||
  (!!role && INVOICE_APPROVAL_PROFILES.includes(role));

/**
 * May see a Vendor's Expense bills: the Vendor page's Expense Bills tab (#1824, spec #1812 story 45). The invoice
 * approvers plus HR Executive, HR Lead and every procurement profile (owner rulings 2026-12-04 and 2026-12-05). Mirrors
 * `role_profiles.VENDOR_EXPENSE_BILL_PROFILES`, the tab's list endpoint's gate (pinned by `test_role_mirrors`). The
 * Vendors list's "Expense Vendors to clean up" view stays with `canActionInvoiceApprovals`.
 */
export const VENDOR_EXPENSE_BILL_PROFILES: readonly string[] = [
  ...INVOICE_APPROVAL_PROFILES,
  HR_EXECUTIVE_PROFILE,
  HR_LEAD_PROFILE,
  ...PROCUREMENT_PROFILES,
];

/** True when `role` (a role PROFILE) may see a Vendor's Expense Bills tab. */
export const canListVendorExpenseBills = (
  role?: string | null,
  userId?: string | null
): boolean =>
  userId === "Administrator" ||
  (!!role && VENDOR_EXPENSE_BILL_PROFILES.includes(role));

/**
 * May generate and void a GST-off Work Order's generated invoice, and upload its signed copy (#1546 /
 * #1547, spec #1528 story 89). Mirrored server-side by `role_profiles.WO_GENERATED_INVOICE_PROFILES`,
 * the enforcement boundary.
 */
export const WO_GENERATED_INVOICE_PROFILES: readonly string[] = [
  ADMIN_PROFILE,
  DEVELOPER_PROFILE,
  PMO_EXECUTIVE_PROFILE,
  PROJECT_LEAD_PROFILE,
  ...SERVICE_PROCUREMENT_PROFILES,
];

/** True when `role` (a role PROFILE) may generate, void or upload a Work Order's generated invoice. */
export const canGenerateWoInvoice = (role?: string | null, userId?: string | null): boolean =>
  userId === "Administrator" || (!!role && WO_GENERATED_INVOICE_PROFILES.includes(role));

/**
 * May use Match GST to vendor and see the GST mismatch list (#1538, ADR-0028 Amendment A).
 * Mirrored server-side by `role_profiles.MATCH_GST_TO_VENDOR_PROFILES`, the enforcement boundary.
 */
export const MATCH_GST_TO_VENDOR_PROFILES: readonly string[] = [ADMIN_PROFILE, DEVELOPER_PROFILE, ...ACCOUNTANT_PROFILES];

/**
 * May edit a Work Order invoice's number, date and amounts while it is Pending or Rejected (#1531,
 * ADR-0014 Amendment A); an Approved one only Admin. Mirrored server-side by
 * `role_profiles.WO_INVOICE_EDIT_PROFILES`, the enforcement boundary.
 */
export const WO_INVOICE_EDIT_PROFILES: readonly string[] = [ADMIN_PROFILE, DEVELOPER_PROFILE, ...ACCOUNTANT_PROFILES];

/**
 * Shown the Edit dialog on a Purchase Order invoice: Admin and the accountants, as before spec #1528, which
 * left PO invoice rules unchanged. A UI gate only: no server role check backs PO invoice edits.
 */
export const PO_INVOICE_EDIT_PROFILES: readonly string[] = [ADMIN_PROFILE, DEVELOPER_PROFILE, ...ACCOUNTANT_PROFILES];

/** True when `role` (a role PROFILE) may edit a Work Order invoice. */
export const canEditWoInvoice = (role?: string | null, userId?: string | null): boolean =>
  userId === "Administrator" || (!!role && WO_INVOICE_EDIT_PROFILES.includes(role));

/**
 * The L1 payment approvers (`canApprove` in `pages/ProjectPayments/config/paymentsTabSet.ts`), with the
 * Administrator user. Mirrored server-side by `role_profiles.PAYMENT_L1_PROFILES`, the enforcement boundary.
 */
export const PAYMENT_L1_PROFILES: readonly string[] = [ADMIN_PROFILE, DEVELOPER_PROFILE];

/** True when `role` (a role PROFILE) may use Match GST to vendor. */
export const canMatchGstToVendor = (role?: string | null, userId?: string | null): boolean =>
  userId === "Administrator" || (!!role && MATCH_GST_TO_VENDOR_PROFILES.includes(role));

/**
 * May see Financials > Project Ledger (owner, 2026-10-28): not Sales, Estimates or Billing, who keep
 * their other Financials sub-tabs. UI gate only: `api/projects/project_ledger` refuses anyone outside
 * `services/role_profiles.PROJECT_LEDGER_PROFILES`. Change the two together.
 */
export const PROJECT_LEDGER_PROFILES: readonly string[] = [ADMIN_PROFILE, DEVELOPER_PROFILE, PMO_EXECUTIVE_PROFILE, ...ACCOUNTANT_PROFILES];

/** True when `role` (a role PROFILE) may see the Project Ledger. */
export const canSeeProjectLedger = (role?: string | null, userId?: string | null): boolean =>
  userId === "Administrator" || (!!role && PROJECT_LEDGER_PROFILES.includes(role));

/**
 * May see the "Pending Invoices Upload" tab (orders still owed a vendor invoice).
 * Wider than the approval set: the invoice approvers plus PMO and every procurement
 * profile, who chase the missing invoices with vendors (owner ruling 2026-09-24).
 * The tab is a read-only report, so no approve/reject control rides on it. Mirrors
 * `role_profiles.PENDING_INVOICE_UPLOAD_PROFILES`, the Credit Card sub-tab's enforcement boundary (pinned by
 * `cardInvoiceAccessParity.test.ts`).
 */
export const PENDING_INVOICE_UPLOAD_PROFILES: readonly string[] = [
  ...INVOICE_APPROVAL_PROFILES,
  PMO_EXECUTIVE_PROFILE,
  ...PROCUREMENT_PROFILES,
];

/** True when `role` (a role PROFILE) may see the Pending Invoices Upload tab. */
export const canViewPendingInvoiceUploads = (
  role?: string | null,
  userId?: string | null
): boolean =>
  userId === "Administrator" ||
  (!!role && PENDING_INVOICE_UPLOAD_PROFILES.includes(role));

/**
 * May see the "Payment Summary" card atop the payments tables (Approve Payments,
 * Accountant tabs, All Payments) — Admin + Accountant + Accountant Lead (owner
 * ruling). UI-only: `get_payment_dashboard_stats` has no role check, so this
 * decides whether the card renders (and fetches), not what the server returns.
 */
const PAYMENT_SUMMARY_PROFILES: readonly string[] = [
  ADMIN_PROFILE,
  DEVELOPER_PROFILE,
  "Nirmaan Accountant Profile",
  "Nirmaan Accountant Lead Profile",
];

/** True when `role` (a role PROFILE) may see the Payment Summary card. */
export const canViewPaymentSummary = (
  role?: string | null,
  userId?: string | null
): boolean =>
  userId === "Administrator" ||
  (!!role && PAYMENT_SUMMARY_PROFILES.includes(role));

/**
 * May see Target Progress in the Work Report: the Target column beside Actual,
 * and the "With / Without Target Progress" choice in the DPR download dialog.
 *
 * Admin + PMO Executive + Project Lead. It was Admin-only; PMO was added first,
 * then Project Lead.
 *
 * PROJECT MANAGER IS DELIBERATELY OUT (owner ruling, corrected after it was
 * briefly included). A PM records the work actually done on site; the target
 * they are measured against is the Lead's view, not theirs. Do not add
 * `PROJECT_MANAGER_PROFILE` here on the assumption it was an oversight.
 *
 * The rule lived as THREE identical `isAdmin` copies -- one each in
 * `MilestonesSummary`, `MilestoneDailySummary` and `PDFDownloadButtons` -- which
 * had to change together or the Work Report would offer a Target column the
 * download dialog would not honour. One home now; do not re-inline it.
 *
 * SCOPE: Target Progress and nothing else. Every other permission on those
 * screens keeps its own gate (`canDeleteReport`, for one, already included PMO
 * and is untouched). Do not widen this predicate to stand for "is privileged".
 */
export const TARGET_PROGRESS_PROFILES: readonly string[] = [
  ADMIN_PROFILE,
  DEVELOPER_PROFILE,
  PMO_EXECUTIVE_PROFILE,
  PROJECT_LEAD_PROFILE,
];

/** True when `role` (a role PROFILE) may see Target Progress in the Work Report. */
export const canViewTargetProgress = (
  role?: string | null,
  userId?: string | null
): boolean =>
  userId === "Administrator" ||
  (!!role && TARGET_PROGRESS_PROFILES.includes(role));

// ---------------------------------------------------------------------------
// Route-level access lists (RG-1)
//
// These routes had NO guard: plain `element:` entries under ProtectedRoute, so
// "logged in" was the entire check. Hiding a nav item hid the door, not the
// room -- a bookmark or a pasted URL still opened the page. `RoleRoute` in
// `utils/auth/ProtectedRoute` now gates each with the list below.
//
// Each list is the UNION across every sidebar entry that links to that route.
// Several are reachable from more than one entry with different role sets
// (Customers sits in Admin Options AND on the Accountant sidebar; Project
// Invoices sits in the Accountant block AND the Sales block). A route list is
// therefore WIDER than any single sidebar array by design -- narrowing it to
// one of them would lock out a role whose nav item still points here.
//
// The hardcoded "Administrator" user always passes and is never listed.
// UI gate only; no server-side role check backs these.
// ---------------------------------------------------------------------------

const ESTIMATES_EXECUTIVE_PROFILE = "Nirmaan Estimates Executive Profile";
const SALES_EXECUTIVE_PROFILE = "Nirmaan Sales Executive Profile";
const SALES_LEAD_PROFILE = "Nirmaan Sales Lead Profile";

/** `/customers` -- Admin Options entry plus the Accountant sidebar entry. */
export const CUSTOMERS_ACCESS: readonly string[] = [
  ADMIN_PROFILE,
  DEVELOPER_PROFILE,
  ACCOUNTANT_PROFILE,
  ACCOUNTANT_LEAD_PROFILE,
];

/**
 * May mark a card spend "No invoice" on Pending Invoices Upload -> Credit Card (ADR-0039 ruling 8):
 * Admin and Accountant Lead. Mirrors `role_profiles.CARD_NO_INVOICE_PROFILES`, the enforcement boundary
 * (pinned by `cardInvoiceAccessParity.test.ts`); this only decides whether the button renders. Declared
 * after `ACCOUNTANT_LEAD_PROFILE`, which a module-level array may not read before its declaration.
 */
export const CARD_NO_INVOICE_PROFILES: readonly string[] = [
  ADMIN_PROFILE,
  DEVELOPER_PROFILE,
  ACCOUNTANT_LEAD_PROFILE,
];

/** True when `role` (a role PROFILE) may mark a card spend No invoice. */
export const canMarkCardNoInvoice = (
  role?: string | null,
  userId?: string | null
): boolean =>
  userId === "Administrator" ||
  (!!role && CARD_NO_INVOICE_PROFILES.includes(role));

/**
 * May press Read again on an expense bill whose Bill check is Not read (#1645, spec #1637): Admin and Accountant
 * Lead. Mirrors `role_profiles.READ_AGAIN_PROFILES`, the enforcement boundary (pinned by
 * `cardInvoiceAccessParity.test.ts`); this only decides whether the button renders.
 */
export const READ_AGAIN_PROFILES: readonly string[] = [ADMIN_PROFILE, DEVELOPER_PROFILE, ACCOUNTANT_LEAD_PROFILE];

/** True when `role` (a role PROFILE) may read an expense bill again. */
export const canReadExpenseBillAgain = (role?: string | null, userId?: string | null): boolean =>
  userId === "Administrator" || (!!role && READ_AGAIN_PROFILES.includes(role));

/**
 * `/upload-boq` and its hub / revision / sheet children.
 *
 * PMO Executive and Billing Executive are both INCLUDED (owner request). This line used to read
 * "PMO excluded", and billing had no BoQ access at all.
 *
 * ⚠️ IT MUST STAY A SUPERSET OF `boq-wizard/boqAccess.BOQ_WIZARD_PROFILES` -- that set decides
 * who sees the pencil INTO these routes, so a profile with the pencil and no route entry lands
 * on Access Denied. The two are edited together.
 *
 * ⚠️ THIS NO LONGER MATCHES THE BACKEND WIZARD GATE, AND THE ONE PROFILE OF DIFFERENCE IS
 * BILLING. Adding PMO made the two agree exactly; adding Billing made this list a strict
 * SUPERSET of `create_from_template._WIZARD_ROLE_PROFILES`, which carries no billing entry. So
 * a Billing user reaches these screens and is refused by `create_from_template` specifically
 * ("You are not permitted to create a BoQ from a template"). Every other wizard path is open to
 * them. Widen the backend set if billing should author from a template.
 *
 * ⚠️ BILLING ALSO NEEDS A SERVER-SIDE GRANT THAT THIS LIST CANNOT PROVIDE. Their role profile
 * carries exactly one role, `Nirmaan Billing Executive`, which has NO permission row on the
 * `BOQs` doctype -- so the BoQ list 403s at the REST layer no matter what this guard says. READ
 * on `BOQs` is the whole requirement: every wizard WRITE goes through a whitelisted endpoint
 * using set_value / ignore_permissions, so no write permission is involved.
 */
export const UPLOAD_BOQ_ACCESS: readonly string[] = [
  ADMIN_PROFILE,
  DEVELOPER_PROFILE,
  PMO_EXECUTIVE_PROFILE,
  ...PROCUREMENT_PROFILES,
  ESTIMATES_EXECUTIVE_PROFILE,
  BILLING_EXECUTIVE_PROFILE,
  PROJECT_LEAD_PROFILE,
];

/**
 * `/upload-boq/templates`. NARROWER than UPLOAD_BOQ_ACCESS -- the templates
 * editor is Admin + Estimates only. It gets its own guard because it shares the
 * `upload-boq` path prefix: folding it into the wizard's wrapper would WIDEN it
 * to procurement and Project Lead, who have never had it.
 */
export const BOQ_TEMPLATES_ACCESS: readonly string[] = [
  ADMIN_PROFILE,
  DEVELOPER_PROFILE,
  ESTIMATES_EXECUTIVE_PROFILE,
];

/**
 * `/rate-master` -- the Rate Master page, its sidebar entry and its freeze read: Admin only, plus
 * the hardcoded Administrator (owner, 2026-10-20 11:29 / 12:09, RM-ACCESS-1). Estimates LOST the
 * read-only view they had under `PricingRoute`. The route guard reads this list; the sidebar entry,
 * edit and freeze controls and the freeze read ask `isNirmaanAdmin`, which admits the same population
 * and mirrors the server's `pricing._is_nirmaan_admin`.
 *
 * ⚠️ NARROWER THAN WHO PRICES. The pricing workbooks (calculator) stay on `PricingRoute` and the BoQ
 * pricing panel on `UPLOAD_BOQ_ACCESS`; both read the catalogue through `get_rate_master_items` /
 * `get_rate_category_config`, which stay open to every logged-in user. Never gate those on this list.
 */
export const RATE_MASTER_ACCESS: readonly string[] = [ADMIN_PROFILE, DEVELOPER_PROFILE];

/** `/project-invoices` -- Accountant block plus the Sales block. PMO excluded. */
export const PROJECT_INVOICES_ACCESS: readonly string[] = [
  ADMIN_PROFILE,
  DEVELOPER_PROFILE,
  ACCOUNTANT_PROFILE,
  ACCOUNTANT_LEAD_PROFILE,
  SALES_EXECUTIVE_PROFILE,
  SALES_LEAD_PROFILE,
  PMO_EXECUTIVE_PROFILE,
];

/**
 * Client money (Project Invoices, Project Inflows) -- who may change it, as opposed to
 * who may see it. PMO SEES all client money -- the project Financials tab (owner,
 * 2026-10-27), the `/project-invoices` and `/in-flow-payments` pages and the Reports ›
 * Projects money reports (owner, 2026-10-28) -- but is view-only on it, like Sales.
 * UI-only: the doctypes' DocPerms (and PMO's System Manager) still allow writes, so
 * these decide what renders.
 */
export const canAddProjectInvoice = (role?: string | null): boolean =>
  role !== SALES_EXECUTIVE_PROFILE && role !== SALES_LEAD_PROFILE && role !== PMO_EXECUTIVE_PROFILE;

/** The "New Inflow" button -- the same view-only set as invoices. */
export const canAddInflow = (role?: string | null): boolean => canAddProjectInvoice(role);

/** Edit / delete a client invoice row. */
export const canEditProjectInvoice = (role?: string | null): boolean => isAdminProfile(role) || isDeveloperProfile(role);

/** The inflow row's Actions menu (Edit). */
export const canActOnInflow = (role?: string | null): boolean =>
  isAdminProfile(role) || isDeveloperProfile(role) || ACCOUNTANT_PROFILES.includes(role ?? "");

/** Delete inside that menu. */
export const canDeleteInflow = (role?: string | null): boolean => isAdminProfile(role) || isDeveloperProfile(role);

/**
 * Reports > "Payment" tab — who may open the Tax Deducted at Source ledger (report "TDS Deduction").
 * (It had its own sidebar item and `/payment-tds-deductions` route until it moved
 * into the Reports hub; that path was removed on 2026-10-07.) The tab's other report,
 * "Cheque Payment", is gated by `CHEQUE_ACCESS_PROFILES` instead (spec #1407).
 *
 * Read through ONE helper, `paymentTabReports` (`pages/reports/config/paymentTab.config.ts`),
 * which the tab itself, its report-type list and its default all call — a second inline
 * copy of this list drifts the day one of them is edited.
 *
 * ⚠️ NARROWER THAN `/project-payments` ON PURPOSE, AND NOT A UX CHOICE. The
 * `Payment TDS Deduction` doctype grants read to `System Manager`,
 * `Nirmaan Accountant` and `Nirmaan Accountant Lead` only. PMO, Project Lead and
 * the procurement profiles can see Project Payments but hold none of those roles,
 * so the TDS Deduction report would land on a PermissionError for them. Admin Profile is in
 * because its role profile carries BOTH `System Manager` and `Nirmaan Accountant`.
 *
 * Widening this list without also widening the doctype's permissions produces a
 * visible link that cannot load.
 */
export const PAYMENT_TDS_ACCESS: readonly string[] = [
  ADMIN_PROFILE,
  DEVELOPER_PROFILE,
  ACCOUNTANT_PROFILE,
  ACCOUNTANT_LEAD_PROFILE,
];

/**
 * `/non-project-inflows` — company money received with no project or customer (#1265).
 *
 * Three sets because the three actions differ (ADR-0016 Amendment A): an Accountant creates
 * but does not edit, and only Admin deletes. Sales profiles are in none of them.
 *
 * ⚠️ THE SERVER IS THE ENFORCEMENT BOUNDARY; these only shape the UI. It enforces the same
 * three sets BY PROFILE (`services/role_profiles.NON_PROJECT_INFLOWS_*_PROFILES`, applied by
 * the doctype's `has_permission` / list hooks), because role rows cannot: `System Manager`,
 * the only role that deletes, also rides on PMO, Project Lead, Estimates, HR and Design Lead.
 * Change a set here only together with its server twin.
 */
export const NON_PROJECT_INFLOWS_ACCESS: readonly string[] = [
  ADMIN_PROFILE,
  DEVELOPER_PROFILE,
  ACCOUNTANT_PROFILE,
  ACCOUNTANT_LEAD_PROFILE,
];
export const NON_PROJECT_INFLOWS_EDIT: readonly string[] = [
  ADMIN_PROFILE,
  DEVELOPER_PROFILE,
  ACCOUNTANT_LEAD_PROFILE,
];
export const NON_PROJECT_INFLOWS_DELETE: readonly string[] = [ADMIN_PROFILE, DEVELOPER_PROFILE];

/** Reports > PO and Reports > WO: the "2B Reconcile Report". Admin and the Accountants. UI gate only. */
export const RECONCILE_2B_REPORT_PROFILES: readonly string[] = [
  ADMIN_PROFILE,
  DEVELOPER_PROFILE,
  ACCOUNTANT_PROFILE,
  ACCOUNTANT_LEAD_PROFILE,
];

/**
 * Reports > PO and Reports > WO: the "Amount Paid Mismatch" report and its Recount button (#1455,
 * ADR-0034). Admin and Accountant Lead only -- narrower than the 2B Reconcile report (no Accountant).
 *
 * UI gate only. The server is the enforcement boundary: both endpoints in
 * `api/reports/amount_paid_mismatch` refuse anyone outside
 * `services/role_profiles.AMOUNT_PAID_MISMATCH_PROFILES`. Change the two together.
 */
export const AMOUNT_PAID_MISMATCH_PROFILES: readonly string[] = [
  ADMIN_PROFILE,
  DEVELOPER_PROFILE,
  ACCOUNTANT_LEAD_PROFILE,
];

/**
 * Reports > Audit View: every order, approved invoice and paid payment in one date range (project and
 * non-project rows in one table). Admin, Accountant and Accountant Lead.
 *
 * UI gate only. Mirrored server-side by `role_profiles.AUDIT_VIEW_PROFILES`, the enforcement boundary:
 * both endpoints in `api/reports/audit_view` refuse anyone outside it. Change the two together.
 */
export const AUDIT_VIEW_PROFILES: readonly string[] = [
  ADMIN_PROFILE,
  DEVELOPER_PROFILE,
  ACCOUNTANT_PROFILE,
  ACCOUNTANT_LEAD_PROFILE,
];

/**
 * `/payees` — every bank account the company pays into (spec #1420, ADR-0033). Admin, Accountant and
 * Accountant Lead see the page and its actions (Add Payee; #1435 Edit and Delete on a Payee's page).
 * Procurement adds Payees only from the vendor screens, raisers only from an Expense Request.
 * Mirrors `services/role_profiles.PAYEE_MANAGE_PROFILES`, which is the ENFORCEMENT boundary.
 */
export const PAYEE_MANAGE_PROFILES: readonly string[] = [
  ADMIN_PROFILE,
  DEVELOPER_PROFILE,
  ACCOUNTANT_PROFILE,
  ACCOUNTANT_LEAD_PROFILE,
];

/** May open the Payees page and add a Payee there. The `Administrator` user always may. */
export const canManagePayees = (role?: string | null, userId?: string | null): boolean =>
  userId === "Administrator" || (!!role && PAYEE_MANAGE_PROFILES.includes(role));

/**
 * Who may set a vendor's bank account (its Payee) from the vendor screens (#1425/#1426): the vendor
 * page's Edit bank details, Use a different payee and Add bank details, and the rename prompt's Update the holder name (#1435). Mirrors `services/role_profiles.VENDOR_PAYEE_PROFILES`,
 * the ENFORCEMENT boundary.
 */
export const VENDOR_PAYEE_PROFILES: readonly string[] = [
  ADMIN_PROFILE,
  DEVELOPER_PROFILE,
  PMO_EXECUTIVE_PROFILE,
  PROJECT_LEAD_PROFILE,
  ...PROCUREMENT_PROFILES,
  ...PAYEE_MANAGE_PROFILES,
];

/** May change a vendor's bank account on the vendor page. The `Administrator` user always may. */
export const canSetVendorPayee = (role?: string | null, userId?: string | null): boolean =>
  userId === "Administrator" || (!!role && VENDOR_PAYEE_PROFILES.includes(role));

/**
 * Handover Documents -- the profiles that WORK a handover, and the ONLY ones that see it:
 * the `/hod-tracker` sidebar entry + route guard, and the project page's "Handover
 * Documents" tab (owner, 2026-10-07: "sidebar access", then "make those four profile only").
 *
 * UI gate only. `Project HOD Document` gives read to almost every role and full write to
 * `System Manager`, which also rides on Estimates, HR Executive and Design Lead -- the
 * server does not yet refuse them.
 */
export const HOD_ACCESS: readonly string[] = [
  ADMIN_PROFILE,
  DEVELOPER_PROFILE,
  PMO_EXECUTIVE_PROFILE,
  PROJECT_LEAD_PROFILE,
  PROJECT_MANAGER_PROFILE,
];

/** True when `role` (a role PROFILE) sees Handover Documents. */
export const canAccessHod = (
  role?: string | null,
  userId?: string | null
): boolean =>
  userId === "Administrator" ||
  (!!role && HOD_ACCESS.includes(role));

/**
 * Vendor page > Bulk Download tab -- the ONLY profiles that see it, a typed `?tab=bulkDownload`
 * included (owner, 2026-10-09: "only Admin, PMO, Accountant and procurement"). Accountant Lead
 * mirrors Accountant.
 *
 * UI gate only. Every list and download still runs with the user's own read permissions and
 * User Permissions on the server (`api/pdf_helper/bulk_download._reader`).
 */
export const VENDOR_BULK_DOWNLOAD_PROFILES: readonly string[] = [
  ADMIN_PROFILE,
  DEVELOPER_PROFILE,
  PMO_EXECUTIVE_PROFILE,
  ACCOUNTANT_PROFILE,
  ACCOUNTANT_LEAD_PROFILE,
  ...PROCUREMENT_PROFILES,
];

/** True when `role` (a role PROFILE) sees the vendor page's Bulk Download tab. */
export const canBulkDownloadVendor = (
  role?: string | null,
  userId?: string | null
): boolean =>
  userId === "Administrator" ||
  (!!role && VENDOR_BULK_DOWNLOAD_PROFILES.includes(role));

/**
 * Reports > Bulk Download (every project, Project and Vendor as table filters) -- Admin and
 * Accountant only (owner, 2026-10-28); Accountant Lead mirrors Accountant.
 *
 * NOT a UI-only gate: the server refuses everyone else on every all-scope call
 * (`services/role_profiles.REPORTS_BULK_DOWNLOAD_PROFILES`, keep the two in sync), so a typed
 * `?tab=bulk_download` shows nothing and fetches nothing.
 */
export const REPORTS_BULK_DOWNLOAD_PROFILES: readonly string[] = [
  ADMIN_PROFILE,
  DEVELOPER_PROFILE,
  ACCOUNTANT_PROFILE,
  ACCOUNTANT_LEAD_PROFILE,
];

/** True when `role` (a role PROFILE) sees the Reports page's Bulk Download tab. */
export const canBulkDownloadAllProjects = (
  role?: string | null,
  userId?: string | null
): boolean =>
  userId === "Administrator" ||
  (!!role && REPORTS_BULK_DOWNLOAD_PROFILES.includes(role));

/**
 * Reports > WO > Payment Voucher Uploads -- who may Upload / Delete a voucher (plus the
 * `Administrator` user, checked by the caller). Everyone else on the WO tab may still Gen /
 * download / view. SCREEN-ONLY: the write is `frappe.client.set_value`, and the WO page itself
 * still lets any non-Estimates role upload, so this is not a server lock.
 */
export const PAYMENT_VOUCHER_EDIT: readonly string[] = [
  ADMIN_PROFILE,
  DEVELOPER_PROFILE,
  ACCOUNTANT_PROFILE,
  ACCOUNTANT_LEAD_PROFILE,
];

/**
 * Who REVIEWS expense requests -- and therefore who sees the `Pending Approval` and
 * `All` tabs on `/expense/requests`. Everyone else gets `Expense Raised By Me` alone
 * (owner, 2026-09-23).
 *
 * ⚠️ MIRRORS THE SERVER SET, which is the real boundary:
 * `api/expense_requests/access.is_admin_profile | PM_REQUEST_REVIEWERS`. `guard_reviewer`
 * refuses an approve/reject from anybody outside it, so this constant only decides which
 * TABS render -- it grants nothing. Change the two together.
 *
 * HR LEAD IS IN, and needed a sidebar entry to go with it (owner, 2026-09-23): it was
 * already a valid reviewer server-side but had no nav item anywhere, so the right it held
 * was unreachable. The `/expense` sidebar item and route now open to a reviewer or anyone who
 * can raise a type (`access.opens_expenses`, spec #1494 #1506).
 *
 * NOT an access gate: it decides only the tabs. A raiser who reviews nothing lands on
 * `Expense Raised By Me`, which is the safe direction -- hence the predicate asks "is this a
 * reviewer", never "is this one of the narrowed roles". An unknown or new profile then
 * defaults to its own rows.
 */
export const EXPENSE_REQUEST_REVIEW_PROFILES: readonly string[] = [
  ADMIN_PROFILE,
  DEVELOPER_PROFILE,
  ACCOUNTANT_PROFILE,
  ACCOUNTANT_LEAD_PROFILE,
  HR_EXECUTIVE_PROFILE,
  HR_LEAD_PROFILE,
];

/** True when `role` (a role PROFILE) reviews expense requests, so sees all three tabs. */
export const reviewsExpenseRequests = (
  role?: string | null,
  userId?: string | null
): boolean =>
  userId === "Administrator" ||
  (!!role && EXPENSE_REQUEST_REVIEW_PROFILES.includes(role));

// ---------------------------------------------------------------------------
// Vendor Refunds (#1396, ADR-0032). Mirrored server-side by `services/role_profiles.py`, which is the
// ENFORCEMENT boundary (`api/vendor_refunds/waiting_refunds`); these only decide which controls render.
// ---------------------------------------------------------------------------

/**
 * The Administrator user or the Admin profile: the server's `role_profiles.is_nirmaan_admin`. Not the developer: a
 * check that admits it says so with `|| isDeveloperProfile(role)`, as `pricing._is_nirmaan_admin` does. False
 * while `useUserData` still reports the role as "Loading", so an admin-only control never flashes in. Decides
 * only what renders: every admin-only endpoint re-checks on the server, which is authoritative.
 */
export const isNirmaanAdmin = (role?: string | null, userId?: string | null): boolean =>
  role !== "Loading" && (userId === "Administrator" || isAdminProfile(role));

/** `REFUND_ACCOUNTANT_PROFILES`: "an Accountant" for a waiting refund. Besides its creator, may correct its
 *  amount or PO while it waits, or cancel it. */
export const REFUND_ACCOUNTANT_PROFILES: readonly string[] = [ACCOUNTANT_PROFILE, ACCOUNTANT_LEAD_PROFILE];

/** `ADJUST_PAYMENTS_PROFILES`: may open "Adjust Payments" on a PO and record a waiting refund from it. */
export const ADJUST_PAYMENTS_PROFILES: readonly string[] = [
  ADMIN_PROFILE,
  DEVELOPER_PROFILE,
  PMO_EXECUTIVE_PROFILE,
  ...MATERIAL_PROCUREMENT_PROFILES,
];

/** `REFUND_PAPERWORK_PROFILES`: may complete a refund's proof, UTR and description at any status. */
export const REFUND_PAPERWORK_PROFILES: readonly string[] = [
  ...ADJUST_PAYMENTS_PROFILES,
  ...REFUND_ACCOUNTANT_PROFILES,
];

/** `REFUND_DELETE_PROFILES`: may delete a Cancelled Vendor Refund (an Admin or material Procurement). */
export const REFUND_DELETE_PROFILES: readonly string[] = [ADMIN_PROFILE, DEVELOPER_PROFILE, ...MATERIAL_PROCUREMENT_PROFILES];

/**
 * Cheques (spec #1407). Mirrors `services/role_profiles.CHEQUE_ACCOUNTS_PROFILES` /
 * `CHEQUE_ACCESS_PROFILES`; the server is the enforcement boundary (every `api/cheques/` endpoint).
 *
 * `CHEQUE_ACCESS_PROFILES`: open the Cheque Tracker (`/cheque-tracker`), view Cheques, add a Payment or a
 * Security Deposit cheque, and edit their own while its status allows (`utils/cheques/chequeEdit.canEditCheque`).
 * Project Managers are not in it. Not tied to the Payment TDS Deduction read permission.
 * `CHEQUE_ACCOUNTS_PROFILES`: also edit any Cheque, and clear or cancel one by hand
 * (`utils/cheques/chequeRowActions`). No one sets a Cheque's status otherwise: payment approval and the bank
 * import move it.
 */
export const CHEQUE_ACCOUNTS_PROFILES: readonly string[] = [ADMIN_PROFILE, DEVELOPER_PROFILE, ACCOUNTANT_PROFILE, ACCOUNTANT_LEAD_PROFILE];
export const CHEQUE_ACCESS_PROFILES: readonly string[] = [...CHEQUE_ACCOUNTS_PROFILES, ...PROCUREMENT_PROFILES];
/**
 * Who may VIEW cheques (owner, 2026-11-20): the Vendor page's Cheques tab, for everyone with a Vendors link in the
 * sidebar, so PMO too. Read-only for PMO: its rows offer no Edit or Cancel (`chequeRowActions`). Mirrors
 * `services/role_profiles.py::CHEQUE_VIEW_PROFILES`, which the read endpoints in `api/cheques/` enforce.
 */
export const CHEQUE_VIEW_PROFILES: readonly string[] = [...CHEQUE_ACCESS_PROFILES, PMO_EXECUTIVE_PROFILE];

// ---------------------------------------------------------------------------
// Reimbursements (owner, 2026-10-21/22). Mirrored server-side by `REIMBURSEMENT_*` in
// `services/role_profiles.py`, which with `integrations/controllers/reimbursement.py` is the ENFORCEMENT
// boundary; these only decide which tabs and buttons render. Who decides a claim is a rule, not a list:
// `utils/reimbursements/rules.ts`.
// ---------------------------------------------------------------------------

/** HR, who decide a claim of any amount raised outside HR (above the monthly limit it also needs L1). */
export const REIMBURSEMENT_HR_PROFILES: readonly string[] = [HR_EXECUTIVE_PROFILE, HR_LEAD_PROFILE];

/** See every claim, and work the Approved (tick + Export) and Rejected tabs. */
export const REIMBURSEMENT_VIEW_ALL_PROFILES: readonly string[] = [
  ADMIN_PROFILE,
  DEVELOPER_PROFILE,
  HR_EXECUTIVE_PROFILE,
  HR_LEAD_PROFILE,
  ACCOUNTANT_PROFILE,
  ACCOUNTANT_LEAD_PROFILE,
];
