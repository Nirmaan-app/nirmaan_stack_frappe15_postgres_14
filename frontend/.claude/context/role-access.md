# Role-Based Access Control Reference

This document contains detailed page-level role access control mappings for the Nirmaan Stack frontend.

## Role Profiles

| Role Profile | Short Name | Color |
|---|---|---|
| `Nirmaan Admin Profile` | Admin | Red |
| `Nirmaan Software Developer Profile` | Software Developer | Orange |
| `Nirmaan PMO Executive Profile` | PMO Executive | Teal |
| `Nirmaan Project Lead Profile` | Project Lead | Amber |
| `Nirmaan Project Manager Profile` | Project Manager | Blue |
| `Nirmaan Procurement Executive Profile` | Procurement Executive | Emerald |
| `Nirmaan Accountant Profile` | Accountant | Purple |
| `Nirmaan Estimates Executive Profile` | Estimates Executive | Cyan |
| `Nirmaan Billing Executive Profile` | Billing Executive | Sky |
| `Nirmaan Billing Lead Profile` | Billing Lead | — (not in `utils/roleColors.ts`, so it cannot be assigned from the Users screens yet) |
| `Nirmaan Design Lead Profile` | Design Lead | Indigo |
| `Nirmaan Design Executive Profile` | Design Executive | Pink |
| `Nirmaan HR Executive Profile` | HR Executive | Lime |
| `Nirmaan HR Lead Profile` | HR Lead | Rose. Has everything HR Executive has, System Manager included (owner, 2026-12-03) |

**Special:** `Administrator` user (user_id) is hardcoded with Admin role access.

**Software Developer = Admin, everywhere** ([ADR-0055](../../../docs/adr/0055-software-developer-profile-mirrors-admin.md)): `Nirmaan Software Developer Profile` sees and does exactly what Admin does, with no exception, and is included wherever Admin is picked to receive work or a message. Wherever this document says **Admin**, read **Admin and Software Developer**. In code, `ADMIN_PROFILE` / `isAdminProfile` mean the Admin profile alone and `isNirmaanAdmin` the Administrator user or the Admin profile; every check names the developer beside them (`DEVELOPER_PROFILE`, `isDeveloperProfile`) in `src/constants/roles.ts`, mirrored by `services/role_profiles.py`. `roles.softwareDeveloper.test.ts` refuses an inline Admin or developer string, and any list or check naming Admin without the developer outside its exception list. Like Admin, it is never assigned a project and is not in `PROJECT_REQUIRED_PROFILES`. Its people go in the department Technology, which the patch `add_technology_department` creates on each site's migrate.

**Note:** PMO Executive Profile mirrors Admin Profile access in all areas **except**:
- **Project financials** *(owner, 2026-10-27 and 2026-10-28)*: PMO sees every Financials tile and sub-tab on the project page (including Project Value, Client Invoiced, Inflow and the Project Invoices / Inflow tabs), every financial column on the Projects list, the `/project-invoices` and `/in-flow-payments` pages (sidebar links + route guards), and every Reports → Projects report (Cash Sheet, Inflow, both Payments reports, Project Invoices, Project GST), and the Client Invoices card in every Bulk Download (project tab and Reports). PMO is **view-only** on client invoices and inflows everywhere: no Add Invoice / New Inflow, no invoice Edit/Delete, no inflow Actions menu. Rules: `canAddProjectInvoice`, `canAddInflow`, `canEditProjectInvoice`, `canActOnInflow`, `canDeleteInflow` in `src/constants/roles.ts`; `AllProjectInvoices` no longer counts PMO as Admin. Frontend only — the server already lets PMO read both doctypes.
- **TDS Approval:** PMO can see the "Pending Approval" tab (read-only) but cannot approve/reject TDS items
- **Project Payment Approval:** PMO can see the "Approve Payments" tab (read-only) but cannot approve/reject payments. (Editing a fulfilled payment no longer exists for anyone — see *Payments queue — edit & revert* below.)
- **PR Approval** *(2026-07-04 access review)*: PMO does **not** see the "Approve PR" tab and is blocked from the approve/reject view even by a direct/bookmarked `?tab=Approve PR` URL (redirected to New PR Request). Approver roles are **Admin + Project Lead** (`PR_ADMIN_ROLES` in `config/prTabs.constants.ts`). Unlike TDS/Payments, this is NOT a read-only tab — it is removed entirely. PMO keeps New PR Request / In Progress / Sent Back / All PRs.
- **New-item creation in the PR flow** *(2026-07-04 access review; widened 2026-10-16)*: PMO can only **request** a new item (ephemeral `REQ-…`), never create a master Item, in **every** category — the category's `new_items` flag does not matter for PMO. The PR approver (Admin / Project Lead) creates the item or swaps in an existing one on the Approve PR screen. Rule: `newItemRequestReason` in `src/utils/prNewItem.ts`. Frontend only: the PMO profile carries System Manager, which can still create Items in Desk. Does not affect the Items master table (PMO already could not create there; only edit).

---

## Billing Executive (view-only finance mirror) — [ADR-0015](../../../docs/adr/0015-billing-executive-role.md)

`Nirmaan Billing Executive Profile` is a **view-only mirror of Estimates Executive, MINUS Pricing (HVAC/Electrical/ELV) and MINUS BoQ.** The backend Role + Role Profile pre-existed in fixtures; this is frontend wiring + doctype permissions. The rule of thumb: everywhere the code reads `Nirmaan Estimates Executive Profile`, the Billing profile sits beside it **except** the two pricing gates and the BoQ surfaces.

- **Sidebar:** Dashboard, Projects, Item Price Search, Purchase Orders, Work Order Rate Card, TDS Repository, Billing Tracker. (No Pricing, no Upload BoQ, no BoQ Templates, no Admin Options.)
- **Two deliberate exclusions:** the Pricing sidebar spread (`NewSidebar.tsx`) + `PricingRoute` guard (so `/hvac-pricing` etc. 403 by direct URL). BoQ is likewise excluded on every surface (sidebar, BoQ-template authoring gates frontend+backend, all BoQ doctype perms, and the BoQ project tab).
- **Behaviour:** identical view-only treatment to Estimates on shared pages — it reuses the `isEstimatesExecutive` flag (`project.tsx`, `PurchaseOrder.tsx`, `approved-sr.tsx`, etc.). The **BoQ project tab is the one place they diverge**: a separate `isBilling` flag in `project.tsx` deletes `PROJECT_PAGE_TABS.BOQ` from the allowed set (it would 403 on `BOQs`).
- **Exception — the Billing Tracker is NOT view-only (owner, 2026-10-03).** Billing Executive (and Billing Lead) set up packages, edit PO values and managers in the Setup Packages dialog, and add bills and log Supply DC on the packages they manage. Exact list: **§ Billing Tracker** below.
- **Doctype permissions — mostly pre-existing, the changes are DB-ONLY (NOT in the repo).** Billing's baseline **read** perms were already seeded in fixtures on ~77 doctypes — and since Billing is view-only, read is all it functionally needs. The doctype-JSON edits made during this work were **deliberately reverted** (the "Don't Touch doctype JSONs" convention), so the repo carries no doctype-permission change for Billing. The 16 BoQ doctypes correctly have no Billing row.

> ⚠️ **DB-ONLY permission changes — not in the repo (reapply on every new env).** These were applied at runtime and a fresh site / prod restore silently lacks them:
> - **`Nirmaan Item Units`** (read) and **`Material Delivery Plan`** (read) — carry **`Custom DocPerm`**, which *fully overrides* standard `DocPerm`, so a JSON/fixture grant is inert. `Nirmaan Item Units` was the original "No permission" error. **These two MUST be reapplied** — Role Permission Manager → add role `Nirmaan Billing Executive` (read) on each.
> - 8 transactional doctypes upgraded read→RWCD + Commission Report Template Snapshot read (via `reload_doctype`) — **parity-only** (view-only role doesn't need write); a `bench migrate` resets these. Reapply only if strict Estimates parity is wanted.
>
> See [ADR-0015](../../../docs/adr/0015-billing-executive-role.md).

**Key files:** `utils/roleColors.ts` (`ROLE_COLORS`/`ROLE_OPTIONS`), `components/layout/dashboards/billing-executive-dashboard.tsx`, `pages/dashboard.tsx`, `components/layout/NewSidebar.tsx`, `pages/projects/project.tsx` (`isBilling` BoQ-tab hide). Backend: doctype JSON `permissions`, `api/sidebar_counts.py`, `api/projects/tendering.py`.

---

## Billing Tracker (client billing) — who can do what

Checked against the code on 2026-10-05; the full version with the server rules is
`.claude/plans/billing-tracker-plan.md` §5. Billing users = Admin (and `Administrator`), PMO, Billing Lead,
Billing Executive. **Everyone else has no billing access at all**, read included, even with System Manager.

| What | Admin | PMO | Billing Lead | Billing Executive |
|---|:-:|:-:|:-:|:-:|
| Billing tab, Billing Tracker page, View Bills | ✓ | ✓ | ✓ | ✓ |
| Total Invoiced / Total Inflow on the Billing tab | ✓ | ✓ | ✓ | ✓ |
| Setup Packages: add packages to a project | ✓ | ✓ | ✓ | ✓ |
| Edit PO value / managers in the Setup Packages dialog | ✓ | ✓ | ✓ | ✓ |
| Edit PO value / managers with the ✏️ on a package row | ✓ | — | — | — |
| Remove a package from a project (trash icon on its tab) | ✓ | — | — | — |
| Add / edit bills | every package | packages they manage | packages they manage | packages they manage |
| Log Supply DC | every package | managed packages (project tab or My Bills) | managed packages (My Bills only) | managed packages (My Bills only) |
| Change / delete a saved Supply DC row (Desk) | ✓ | — | — | — |
| Billing Packages master (Admin Options → Packages Settings): view | ✓ | ✓ read only | ✓ by URL only | — |
| Add / rename / delete billing packages | ✓ | — | ✓ by URL only | — |

"Packages they manage" = packages where the user is one of the billing managers.

**Known gaps:** (1) the ✏️ is Admin-only on screen, but every billing user can still change a package's PO
value in the Setup Packages dialog and the server accepts it; (2) Billing Lead has no sidebar path to
Packages Settings (Admin Options is Admin / PMO only) and is not in `utils/roleColors.ts`, so it cannot be
assigned from the Users screens.

**Key files:** `constants/roles.ts` (`canUseProjectBilling`, `canEditBillingPackage`,
`canManageBillingPackages`, `isBillingProfile`), `services/role_profiles.py`
(`PROJECT_BILLING_WRITE_PROFILES`, `PROJECT_BILLING_PACKAGE_WRITE_PROFILES`),
`integrations/controllers/project_billing.py` (the hooks that enforce it).

---

## Key Files

- `src/hooks/useUserData.ts` - Fetches user role from `NirmaanUsers` doctype
- `src/utils/auth/ProtectedRoute.tsx` - Route guards (AdminRoute, LeadRoute, ManagerRoute, ProcuementExecutiveRoute, UsersRoute, UserProfileRoute)
- `src/utils/roleColors.ts` - Role color schemes and `ROLE_OPTIONS` constant
- `src/components/layout/NewSidebar.tsx` - Sidebar menu visibility by role

---

## Common Patterns

```typescript
// Admin check: the developer is named beside Admin (ADR-0055), never an inline profile string
isAdminProfile(role) || isDeveloperProfile(role)

// Administrator, Admin or developer
isNirmaanAdmin(role, user_id) || isDeveloperProfile(role)

// Multiple roles (Admin + developer + PMO)
[ADMIN_PROFILE, DEVELOPER_PROFILE, PMO_EXECUTIVE_PROFILE].includes(role)

// Admin + developer + PMO + Administrator bypass
user_id === "Administrator" || isAdminProfile(role) || isDeveloperProfile(role) || role === PMO_EXECUTIVE_PROFILE
```

---

## Sidebar Menu Access

HR Exec below means HR Executive and HR Lead: HR Lead has the same sidebar (owner, 2026-12-03).

| Feature | Admin | PMO | Proj Lead | Proj Mgr | Procurement | Accountant | Estimates | Design Lead | Design Exec | HR Exec |
|---------|:-----:|:---:|:---------:|:--------:|:-----------:|:----------:|:---------:|:-----------:|:-----------:|:-------:|
| Admin Options | Y | Y | - | - | - | - | - | - | - | - |
| Critical PO Categories | Y | Y | - | - | - | - | - | - | - | - |
| PO Tracker | Y | Y | Y | Y | Y | - | - | - | - | - |
| Projects (standalone) | - | - | Y | Y | Y | Y | - | - | - | - |
| Products (standalone) | - | - | - | - | Y | - | - | - | - | - |
| Vendors (standalone) | - | - | - | - | Y | - | - | - | - | - |
| Users (standalone) | - | - | - | - | - | - | - | - | - | Y |
| Item Price Search | Y | Y | Y | Y | Y | Y | Y | - | - | - |
| Procurement Requests | Y | Y | Y | - | Y | - | - | - | - | - |
| Purchase Orders | Y | Y | Y | - | Y | - | - | - | - | - |
| Work Orders | Y | Y | Y | - | Y | Y | - | - | - | - |
| Project Payments | Y | Y | Y | - | Y | Y | - | - | - | - |
| Credit Payments | Y | Y | Y | - | Y | Y | - | - | - | - |
| In-Flow Payments | Y | Y (view-only) | - | - | - | Y | - | - | - | - |
| Invoice Reconciliation | Y | Y | - | - | Y | Y | - | - | - | - |
| Project Invoices | Y | Y (view-only) | - | - | - | Y | - | - | - | - |
| Project Expenses | Y | Y | - | - | - | Y | - | - | - | - |
| Non-Project Expenses | Y | Y | - | - | - | Y | - | - | - | - |
| Reports | Y | Y | Y | Y | Y | Y | - | - | - | - |
| Design Tracker | Y | Y | Y | Y | - | - | Y | Y | - | - |
| Planning Tab | Y | Y | - | - | - | - | Y | - | - | - |
| Bulk Download | Y | Y | Y | Y | Y | Y | Y | Y | Y | Y |
| TDS Repository | Y | Y | - | - | Y | - | Y | - | - | - |
| Help Repository | Y | Y | Y | Y | Y | Y | Y | Y | Y | Y |
| Billing Tracker (also Billing Executive / Billing Lead) | Y | Y | - | - | - | - | - | - | - | - |
| Reminders Dashboard (`/reminders`; see § Reminders) | Y | Y | - | - | - | - | - | - | - | - |

---

## Dashboard Routing

Each role sees a different dashboard (`src/pages/dashboard.tsx`):
- Admin, Software Developer → Default Dashboard
- PMO Executive → Default Dashboard (mirrors Admin)
- Project Lead → Project Lead Dashboard
- Project Manager → Project Manager Dashboard
- Procurement Executive → Procurement Dashboard
- Service Procurement Executive → Service Procurement Dashboard (one card per sidebar item)
- Accountant → Accountant Dashboard
- Estimates Executive → Estimates Executive Dashboard
- Billing Executive → Billing Executive Dashboard (a copy of the Estimates dashboard, own `useCounts` cache key)
- Design Lead/Executive → Design Dashboard
- HR Executive, HR Lead → HR Dashboard

---

## Project Requirement

Only these profiles need a project (`PROJECT_REQUIRED_PROFILES` in `src/constants/roles.ts`; owner, 2026-10-22):
- Nirmaan Project Manager Profile
- Nirmaan Project Lead Profile
- Nirmaan Procurement Executive Profile, Procurement Lead Profile, Material Procurement Executive Profile
  (`MATERIAL_PROCUREMENT_PROFILES`)

While `Nirmaan Users.has_project` is "false" the **app access gate** locks the app for them: the sidebar shows only
Dashboard, every other page goes back to `/`, and `/` shows the "No project assigned" card with Log out. Every other
profile -- Admin, PMO, Estimates, Billing (Executive and Lead), Design, HR (Executive and Lead), Accountant, Sales,
Service Procurement -- is never locked for having no project. This replaced the dashboard's inline "You are not
Assigned to any project" alert (an exempt list that also caught HR Lead and Billing Lead).
The profile page uses the same list: only these 5 profiles get the Projects tab and project count on a person's
profile (`pages/users/user-profile.tsx`, code review #10). Everyone else's profile shows Overview and Assets only.

**The app access gate** (`src/utils/appAccess.ts`, read through `useAppAccess()`) is the one place that answers "may
this person use the app now". Each reason is one entry in its `RULES`: no project (above) and pending asset tasks
(`../../.claude/context/domain/assets.md`). `AppAccessGate` (in `main-layout.tsx`, around every routed page),
`NewSidebar`, `user-nav` and `AccessBlockedCard` only read its answer. A new reason is one more rule and one more card
section. Screens only: the APIs are unchanged. The `Administrator` login is never locked.
First load (code review #5, option A): the browser keeps the last real answer per person
(`localStorage["nirmaan:app-access:last"]`, only "open"/"locked" + user ID). A person who was open last time gets the
page at once while the check runs; if it now finds a lock, that page finishes under the amber bar and the lock applies
at the next page change. A remembered "locked", another person's note, or none: the "Checking access…" spinner.

**"All projects" is several pieces that must agree, not one switch.** A profile in this list
must also have zero `User Permission` rows on Projects (Frappe list queries filter only when a
row exists), sit in the full-access list of each project-scoped endpoint it uses
(`api/sidebar_counts.py`, `api/tds/get_tds_requests.py`, …), and be blocked from assignment
in the UI (`UserProjectsTab.isRestrictedRole`, the `ProjectOverviewTab` assignee picker). A
profile missing from an endpoint's list reads 0 there while its tables show everything.

---

## Page-Level Access Control

### Pages with Open Access (no role checks)
- `auth/` - Authentication at route level
- `ApprovedQuotationsFlow/`, `DeliveryNotes/`, `DeliveryChallansAndMirs/`
- `customers/`, `credits/`, `vendors-wp-categories/`
- `CriticalPOCategories/` - Sidebar-level access only
- `Reminders/` - Sidebar-level access only (Admin, PMO); the page is read-only for anyone else who opens the
  URL. Add / Edit / Delete are Admin-only (see § Reminders)
- `Manpower-and-WorkMilestones/` - No route checks. Per-action: delete today's Completed DPR = Admin / PMO /
  Project Lead; delete a Draft from its zone chip = Admin / PMO (see `domain/milestones.md` § Permission Checks)

### Users Page Access (Route-Level Guards)

| Page | Admin | PMO | HR Exec / HR Lead | Others | Own Profile |
|------|:-----:|:---:|:-------:|:------:|:-----------:|
| `/users` (list) | Y | Y | Y | - | - |
| `/users/:userId` (profile) | Y | Y | Y | - | Y |

**Route Guards:** `UsersRoute`, `UserProfileRoute` in `ProtectedRoute.tsx`, both reading `USER_ADMIN_PROFILES` (`constants/roles.ts`), the twin of the server's `role_profiles.USER_ADMIN_PROFILES`.

---

### Procurement Requests (`ProcurementRequests/`)

| Feature | Admin | PMO | Proj Lead | Procurement | Others |
|---------|:-----:|:---:|:---------:|:-----------:|:------:|
| Approve PR Tab | Y | - | Y | - | - |
| New PR/In Progress Tabs | Y | Y | Y | Y | - |
| Sent Back Tabs | Y | Y | Y | Y | - |
| Delete PR | Y | Y | Y | - | - |
| Create New Item (bypass category restriction) | Y | - | - | - | - |
| Create New Item in an open category (`new_items` not "false") | Y | - | Y | Y | Y (PM) |

> **PMO note (2026-07-04, 2026-10-16):** PMO removed from `PR_ADMIN_ROLES`, so no "Approve PR" tab and the approve view/list are guarded against direct-URL access. PMO is request-only for new items in **every** category, open ones included (2026-10-16); the PR approver creates the item.

**Key files:** `config/prTabs.constants.ts` (`PR_ADMIN_ROLES` — approver set), `render-procurement-requests.tsx` (approve-view URL guard → redirect), `procurement-requests.tsx` (tab visibility + pending-list guard), `src/utils/prNewItem.ts` (`newItemRequestReason` — the one create-vs-request rule, used by `NewPR/components/NewItemDialog.tsx` + `NewPR/components/ItemSelectorControls.tsx`)

---

### Purchase Orders (`ProcurementOrders/`)

**One PO detail page, gated by ROLE + STATUS only (2026-09-28).** Every PO detail URL renders
`PurchaseOrder.tsx` — `/purchase-orders/:id`, `/projects/:projectId/po/:poId`, `/vendors/:vendorId/:poId`,
the PR / DN routes, `/reports/po/:poId` and `/project-payments/:id`. The old entry-path flags
(`summaryPage`, `accountsPage`) are gone: a button must never depend on which URL opened the page. Do not
reintroduce a route-based prop — gate on `role` and `po.status`.

"Procurement" below = `MATERIAL_PROCUREMENT_PROFILES` (Procurement Exec, Procurement Lead, Material
Procurement Exec). Estimates includes Billing Exec / Lead (`estimatesViewing`).

| Feature | Admin | PMO | Proj Lead | Proj Mgr | Procurement | Accountant | Estimates |
|---------|:-----:|:---:|:---------:|:--------:|:-----------:|:----------:|:---------:|
| Approve PO Tabs | Y | - | Y | - | - | - | - |
| Status Tabs | Y | Y | Y | - | Y | - | Read-only |
| Request Payment | Y | Y | Y | - | Y | - | - |
| Edit Payment Terms | Y | Y | Y | - | Y | - | - |
| Edit GST for Billing & Notes | Y | Y | Y | - | Y | - | - |
| Update Delivery (new DN) | Y | Y | Y | Y | Y | - | - |
| Dispatch PO | Y | Y | Y | - | Y | - | - |
| Revert PO Status | Y | Y | Y | - | Y | - | - |
| Delete Custom PO | Y | Y | Y | - | Y | - | - |
| Merge POs | Y | Y | Y | - | Y | - | - |
| Cancel PO (PO Approved, not custom, no payments) | Y | Y | - | - | Y | - | - |
| Revise PO | Y | Y | - | - | Y | - | - |
| Mark Inactive | Y | Y | - | - | - | Y | - |
| Upload Test Certificate (MTC) | Y | Y | Y¹ | Y¹ | Y | - | - |
| Edit MTC | Y | Y | own¹ | own¹ | Y | - | - |
| Delete MTC | Y | Y | - | - | Y | - | - |

> ¹ **MTC for Project Manager / Project Lead (owner, 2026-11-19):** upload on POs of their **assigned projects** only,
> edit only MTCs **they uploaded**, never delete. Client gates `canUploadMTC` / `canEditMTC` / `canManageMTC`
> (`constants/roles.ts`); the server enforcement is the MTC controller — see
> `.claude/context/domain/material-test-certificates.md`. All MTC actions also follow the PO status rule (Billable,
> not Merged / Cancelled / Inactive).

> **PMO note (2026-09-17):** PMO removed from `PO_ADMIN_ROLES` — no Approve PO / Approve Sent Back PO / Approve PO Revision tabs; the approve lists (`release-po-select.tsx`), approve views (`RenderPurchaseOrdersTab.tsx`, redirect) and `/po-revisions-approval` (`RoleRoute` in `routesConfig.tsx`) are guarded against direct-URL access. PMO also lost payment-terms edit and Request Payment; GST for Billing & Notes stayed editable. **Request Payment was given back on 2026-09-24 and payment-terms edit on 2026-09-29 (owner)** — PMO now matches Procurement on the whole Payment Terms card (`POPaymentTermsCard.tsx`).

> **Cancel PO (owner, 2026-09-28):** Admin, PMO and material procurement only. It used to be "everyone except Accountant / Estimates", which let a PM, Sales, HR or Design user cancel. Frontend only — `handle_cancel_po` does not check roles.

**Approve screens open only on an explicit tab.** `RenderPurchaseOrdersTab` renders the PR / Sent Back
approval screens only for `?tab=Approve PO` / `?tab=Approve Sent Back PO`; any other tab, or none, opens the
PO. (It used to default to "Approve PO", so a bare `/purchase-orders/<PO>` link opened the PR approval
screen.) Its `React.lazy` components live at module level — created inside the component they remounted the
whole page on every URL change.

**What each role sees on the PO page** (hidden only for the roles marked):

| Section | Hidden for |
|---|---|
| Amounts (PO amount, invoiced, paid, delivered); Rate / Tax / Amount columns | Project Manager |
| Payment Details / Refunds; Invoices | Project Manager |
| "View Revision" link in the revision banner | everyone except Admin, PMO, Accountant, Accountant Lead |
| Revisions list (Revisions & Adjustments block) | everyone except Admin, PMO, Accountant, Accountant Lead, Procurement |
| "Apply to this PO" (vendor credit) | everyone except Admin, PMO, Procurement |

The PO routes have no route guard: Sales / HR / Design who open a PO link see amounts and payments.

**Payment delete (trash, Payment Details)** — owner 2026-09-29, one rule in
`TransactionDetailsCard.canDeletePayment`, same on every route:

| Role | Requested | Reconciliation Pending | Rejected | CEO Pending | Approved | Paid |
|---|:-:|:-:|:-:|:-:|:-:|:-:|
| Admin | Y | Y | Y | Y | Y | - |
| Accountant / Accountant Lead | - | - | - | - | **Y** | - |
| PMO, Project Lead, procurement (`PROCUREMENT_PROFILES`) | Y | Y | Y | - | - | - |
| Design, HR, Sales, Estimates, Billing, Project Manager | - | - | - | - | - | - |

Accountants match "Payment need to paid" (Approved rows), where they can delete too.

**Rejection reason (2026-11-12)** — no new access rule. A Rejected payment's reason shows to everyone who can see
the row: one line under Rejected in Transaction Details (`components/RejectionReasonNote.tsx`, whole text on hover),
the Reason column of All Payments and Payment Raised By Me, and Payment Raised By Me's Rejected view (own rows only,
every role that has the tab, PMO and HR included). Typing a reason is part of the reject itself, so it follows the
existing reject gates (L1 / CEO tier). A PO payment has **no edit** anywhere in the app (see "Payments
queue — edit & revert" below).

**Key files:** `RenderPurchaseOrdersTab.tsx`, `PurchaseOrder.tsx`, `components/PODetails.tsx`,
`components/POPaymentTermsCard.tsx`, `components/TransactionDetailsCard.tsx`,
`components/PORevisionsAndAdjustments.tsx`, `POAdjustment/VendorCreditSummaryCard.tsx`,
`PORevision/PORevisionWarning.tsx`.

---

### Service Requests (`ServiceRequests/`)

| Feature | Admin | PMO | Proj Lead | Proj Mgr | Procurement | Accountant |
|---------|:-----:|:---:|:---------:|:--------:|:-----------:|:----------:|
| Approve Tabs | Y | - | Y | - | - | - |
| Print SR | Y | Y | Y | - | Y | Y |
| Delete SR | Y | Y | Y | - | Y | Y |
| Record Payment | Y | - | - | - | - | Y |
| SR Link Clickable | Y | Y | Y | - | Y | Y |

> **PMO note (2026-09-17):** PMO removed from `SR_ADMIN_ROLES` — no Approve WO / Approve Amended WO tabs; the lists (`ServiceRequestsTabs.tsx`) and approve views (`RenderSRComponent.tsx`, redirect) are guarded against direct-URL access. PMO also lost Record Paid Entry (`SRPaymentsSection.tsx`).

> **WO lists — links and Vendor PDF (2026-11-19):** no new role rule. The All / Approved / Finalized WO lists show a
> Project and a Vendor link icon (`components/helpers/NameWithLinkIcon.tsx`) to everyone who sees the list, PMs
> included; inside a vendor's own page (`for_vendor`) the Vendor link is left out. The **Download PDF** button
> ("Vendor Work Orders" print format) appears only on the Vendor page's Work Orders tab, for whoever can open it.

**Key files:**
- `ServiceRequestsTabs.tsx:23,45`
- `sr-summary.tsx:175,184,190-191`
- `approved-sr.tsx:70`
- `SRPaymentsSection.tsx:149`

---

### Financial Pages

| Page | Feature | Admin | PMO | Accountant | Others |
|------|---------|:-----:|:---:|:----------:|:------:|
| ProjectPayments | Approve Tab | Y | Read-only | Read-only | Read-only* |
| ProjectPayments | New Payments + Reconciliation Pending Tabs | Y | - | Y | - |
| ProjectPayments | Edit Payment | Y | - | Y | - |
| ProjectPayments | GST Requests Tab (approve / reject / delete WO GST requests) | Y | - | Y (+ Accountant Lead) | - |
| ProjectPayments | Header "New Expense" button | Y | - | - | - |

*Read-only Approve tab visible to all roles with sidebar access (PL, Procurement Exec, etc.)
The header "New Expense" button on `/project-payments` is Admin profile + `Administrator` only (owner, 2026-10-31,
`renderRightActionButton.tsx`); `/expense/requests` still shows it to anyone `offersNewExpense` allows.
| ProjectExpenses | Add Expense | Y | Y | Y | - |
| ProjectExpenses | Delete Expense | Y | Y | - | - |
| NonProjectExpenses | Edit/Delete | Y | Y | - | - |
| ProjectInvoices | Add/Edit/Delete | Y | - (view-only) | - | - |
| InFlowPayments | Edit/Delete | Y | - (view-only) | Edit | - |
| InvoiceReconciliation | Pending Tab | Y | - | Y | - |

**Key files:**
- `RenderProjectPaymentsComponent.tsx:30,65,81`
- `AllPayments.tsx:124-125,357`
- `ProjectExpensesList.tsx:160,227`
- `NonProjectExpensesPage.tsx:240,249`
- `InFlowPayments.tsx:280`
- `InvoiceReconciliationContainer.tsx:23,51`

**Project page → Financials sub-tabs** (`ProjectFinancialsTab.tsx`). The Financials tab itself shows for Admin,
PMO, Accountant, Accountant Lead, Estimates, Billing and Sales Executive / Lead; Project Manager, Project Lead
and Procurement never see it. **Project Ledger** (first sub-tab, read-only) is for Admin, PMO, Accountant and
Accountant Lead only (owner, 2026-10-28): `PROJECT_LEDGER_PROFILES` / `canSeeProjectLedger` in
`src/constants/roles.ts`, and Financials opens on it for them. Estimates and Billing open on All Payments; Sales
is confined to `SALES_ALLOWED_TABS` (Project Invoices, Inflow, Client PO) and opens on Project Invoices. The server
enforces the ledger rule: `get_project_ledger_data` refuses a profile outside
`services/role_profiles.PROJECT_LEDGER_PROFILES` (Administrator passes) and a user who can't read the project
(User Permission). The customer ledger still has no server role check.

---

### Payees (`payees/`, spec #1420)

Admin, Accountant and Accountant Lead only (`PAYEE_MANAGE_PROFILES` in `constants/roles.ts`): the `/payees`
route guard, the sidebar link, the header's Add Payee button and a Payee page's Edit and Delete (#1435) all read it. The server enforces the same list
(`services/role_profiles.PAYEE_MANAGE_PROFILES`) in every `api/payees/` endpoint. Procurement adds Payees only from
the vendor screens, and raisers only from an Expense Request (later tickets of #1420).

---

### Cheque Tracker (`cheque-tracker/`, spec #1477)

Two role lists, one for using cheques and one for only looking at them:

| List (`constants/roles.ts`, mirrored in `services/role_profiles.py`) | Who | Used by |
|---|---|---|
| `CHEQUE_ACCESS_PROFILES` | Admin, Accountant, Accountant Lead, Procurement | The `/cheque-tracker` route guard and sidebar link; on the server, every `api/cheques/` endpoint that records or edits (`save_cheque`, `pickers`, through `assert_cheque_access`) |
| `CHEQUE_VIEW_PROFILES` | `CHEQUE_ACCESS_PROFILES` + PMO Executive (owner, 2026-11-20) | The Vendor page's Cheques tab; on the server, only the read endpoints `list_cheques.get_cheques`, `list_cheques.get_cheque_facets` and `cheque_detail.get_cheque` (through `assert_cheque_view_access`) |

Project Managers are in neither list. PMO can only VIEW: no Cheque Tracker page, and no row or detail buttons,
because the buttons come from the accounts list below, not from the view list. The two lists are pinned to their
server twins by `services/test_role_mirrors.py`.

Row buttons come from `utils/cheques/chequeRowActions.ts`: Cancel for Admin, Accountant and Accountant Lead only
(`CHEQUE_ACCOUNTS_PROFILES`; the server's `cheque_status` checks the same list). Nobody clears a cheque by hand: only
an imported bank line does (#1516). Edit as `canEditCheque` allows (accounts: any cheque; Procurement: only cheques it created,
an Approval Pending Payment cheque or an Issued Security Deposit, #1482). It was Reports › Payment › Cheque Payment until #1483; `/reports?report=Cheque Payment`
links redirect to it (`pages/reports/ReportsIndex.tsx`).

**Vendor page › Cheques tab** (`pages/cheque-tracker/components/ChequeTrackerTabs.tsx` with `vendorId`): the same
tabs, summary, rows and buttons as the Cheque Tracker, narrowed to one vendor (`utils/cheques/chequeTabs.chequeTabFiltersFor`),
with the Vendor / Payee column hidden. Shown to `CHEQUE_VIEW_PROFILES` and the Administrator user.

---

### Reports (`reports/`)

| Tab | Admin | PMO | Proj Lead | Proj Mgr | Procurement | Accountant |
|-----|:-----:|:---:|:---------:|:--------:|:-----------:|:----------:|
| Projects | Y | Y | Y | - | - | Y |
| Vendors | Y | Y | Y | - | - | Y |
| PO | Y | Y | Y | Limited* | Y | Y |
| WO (SR) | Y | Y | Y | - | Y | Y |
| Payment › TDS Deduction | Y | - | - | - | - | Y |
| Report Bulk Download† | Y | - | - | - | - | Y |
| Audit View‡ | Y | - | - | - | - | Y |

*Project Manager only sees "Dispatched for 1+ days" report

†Bulk Download (`canBulkDownloadAllProjects` in `constants/roles.ts`, Accountant Lead too; owner 2026-10-28) is
the project / vendor Bulk Download over every project, with Project and Vendor as table filters. Server-enforced
too: every all-scope call checks `services/role_profiles.REPORTS_BULK_DOWNLOAD_PROFILES`, so a typed
`?tab=bulk_download` from anyone else shows and fetches nothing.

‡Audit View (`AUDIT_VIEW_PROFILES` in `constants/roles.ts`, Accountant Lead too) lists every order, approved invoice
and paid payment in one date range, Report Type Projects Data / Non Projects Data (no Orders tab there).
Server-enforced: both `api/reports/audit_view` endpoints check `services/role_profiles.AUDIT_VIEW_PROFILES`;
`services/test_role_mirrors` pins the two lists together.

The Payment tab is gated by `pages/reports/config/paymentTab.config.ts` (`PAYMENT_TDS_ACCESS` for TDS Deduction).
Cheques are on their own page, the Cheque Tracker (above).

**Key files:** `ReportsContainer.tsx:49,130,136,144,150,183,185`

---

### Design Tracker (`ProjectDesignTracker/`)

| Feature | Admin | PMO | Design Lead | Design Exec | Proj Mgr | Proj Lead |
|---------|:-----:|:---:|:-----------:|:-----------:|:--------:|:---------:|
| Edit Structure (zones/categories) | Y | Y | Y | - | - | - |
| Edit All Tasks | Y | Y | Y | - | - | Y |
| Edit Assigned Tasks Only | - | - | - | Y | - | - |
| Switch Tabs | Y | Y | Y | Y | - | Y |
| View Only | - | - | - | - | Y | - |

**Key files:**
- `design-tracker-list.tsx:350-352,364`
- `project-design-tracker-details.tsx:629-631`

---

### Assets (`Assets/`)

The rules and the monthly audit: `../../../.claude/context/domain/assets.md`.

| Feature | Admin | PMO | HR Exec | HR Lead | Procurement | Others |
|---------|:-----:|:---:|:-------:|:-------:|:-----------:|:------:|
| Open `/asset-management` | Y | Y | Y | Y | Y | - |
| Add Asset | Y | Y | Y | Y | Y | - |
| Add / Edit / Delete Category; Edit / Delete Asset | Y | Y | Y | Y | - | - |
| Assign / Unassign; approve or reject a return | Y | Y | Y | Y | Project assets only | - |
| Switch a category's "Monthly audit required" | Y | - | - | - | - | - |
| Asset Audit tab (Pending / Fulfilled) | Y | Y | Y | Y | Y | - |
| History tab + history card on an asset | Y | - | Y | Y | - | - |
| Own assets: sign declaration, Return, Submit audit | holder | holder | holder | holder | holder | holder |

- "Admin" includes the `Administrator` user. HR Lead has every asset permission HR Executive has (owner,
  2026-10-15), including the sidebar's Assets link and seeing IT credentials on an asset. Since 2026-12-03 HR Lead
  has everything HR Executive has, the Users page included.
- The server enforces assign, history, the audit switch and every holder action. There is no declaration upload:
  everyone signs their own, Admin too (owner, 2026-10-15).

**Key files:**
- `pages/Assets/utils/permissions.ts` (`getAssetPermissions`; mirrors `services/role_profiles.py`)
- `pages/Assets/AssetsRoute.tsx` (route guard)
- `pages/users/components/UserAssetsTab.tsx` (holder actions)

---

### Reminders (`Reminders/`, Action Center)

Compliance reminders (GSTR, TDS, PF…). Rules and the Next Due Date: `../../../.claude/plans/reminders_plan.md`
§4a, ADR-0042; terms: root `GLOSSARY.md` § Reminders.

| Feature | Admin | PMO | Accountant Lead | Accountant | Others |
|---------|:-----:|:---:|:---------------:|:----------:|:------:|
| "Reminders Dashboard" sidebar link | Y | Y | - | - | - |
| Open `/reminders` (no route guard; read-only by URL) | Y | Y | URL | URL | URL |
| Add / Edit / Delete a reminder (page and top-nav "Add Reminder") | Y | - | - | - | - |
| Rename a reminder (`rename_reminder`) / delete (`delete_reminder`) — server | Y | - | - | - | - |
| Write in Desk (DocPerm create/write/delete) | Y | Y | Y | read | - |
| Action Center: see a reminder's cycles | targeted | targeted | targeted | targeted | targeted |
| Mark Done / Reopen a cycle | targeted | targeted | targeted | targeted | targeted |

- "Admin" includes the `Administrator` user, who is treated as the Admin profile for reminders.
- **Targeted** = the reminder lists the person's Role Profile. Every dashboard's Action Center has the reminders
  section; it is empty for a person no reminder targets. Mark Done / Reopen are scope-gated on the server
  (`_my_schedule_names`) and run with `ignore_permissions`, which is how a read-only Accountant can complete one.
- A deleted reminder's Done cycles can't be reopened: its role-profile rows go with it, so no one is targeted.
- ⚠️ PMO and Accountant Lead are read-only **on the page** (owner ruling) but keep Desk write through DocPerm.

**Key files:**
- `pages/Reminders/NewReminderDialog.tsx` (`canRenameReminder` — the one Admin gate for Add / Edit / Delete)
- `components/helpers/renderRightActionButton.tsx` ("Add Reminder", same gate)
- `components/layout/NewSidebar.tsx` (sidebar link)
- `components/layout/action-center/ActionCenter.tsx` (`sectionsForRole`: every role gets "reminders")
- `nirmaan_stack/api/reminders/write.py` (`_require_reminder_editor`, scope gate for Mark Done / Reopen)

---

### Projects/Users/Items/Vendors

HR Exec below means HR Executive and HR Lead (owner, 2026-12-03).

| Page | Feature | Admin | PMO | HR Exec | Proj Lead | Others |
|------|---------|:-----:|:---:|:-------:|:---------:|:------:|
| Projects | Edit Project | Y | Y | - | Y | - |
| Projects | Change Status | Y | Y | - | - | - |
| Projects | Assign Users | Y | Y | Y | Y | - |
| Users | Create New User | Y | Y | Y | - | - |
| Users | Manage (reset pwd, delete, rename) | Y | Y | Y | - | - |
| Users | Edit Role Profile | Y | Y | Y | - | Self only |
| Users | Assign Projects to Users | Y | Y | Y | - | - |
| Items | Add/Edit Products | Y | Y | - | - | - |
| Vendors | List tabs PO/WO Vendors and Expense Vendors (`VendorsPage.tsx`; no role check of its own) | Y | Y | Y | Y | Everyone who opens Vendors |
| Vendors | Expense Vendors to clean up tab (`canActionInvoiceApprovals`; a typed `?tab=cleanup` from anyone else opens PO/WO Vendors) | Y | - | - | - | Accountant, Accountant Lead |
| Vendors | Export Ledger | Y | Y | - | Y (Accountant) | - |
| Vendors | Bulk Download tab (`canBulkDownloadVendor`; a typed `?tab=bulkDownload` from anyone else is redirected) | Y | Y | - | - | Accountant, Accountant Lead, Procurement profiles only |
| Vendors | Payments tab (sub-tabs Paid / Cheque Pending / Other Pending Payments; no role check of its own, rows follow Project Payments read) | Y | Y | URL only | URL only | Accountant, Accountant Lead, Procurement (sidebar); other roles only by a link or typed URL |
| Vendors | Cheques tab (`CHEQUE_VIEW_PROFILES`; see Cheque Tracker) | Y | View only | - | - | Accountant, Accountant Lead, Procurement profiles |

**Key files:**
- `project.tsx:1045,1058`
- `ProjectOverviewTab.tsx:391`
- `user-profile.tsx:33`
- `EditUserForm.tsx:230`
- `UserRowActions.tsx:37`
- `renderRightActionButton.tsx:141,153`
- `itemsPage.tsx:173`
- `item.tsx:153`
- `POVendorLedger.tsx:53-54`

---

## Action Capabilities Summary

| Action | Admin | PMO | Proj Lead | Proj Mgr | Procurement | Accountant |
|--------|:-----:|:---:|:---------:|:--------:|:-----------:|:----------:|
| Create New PR | Y | Y | Y | - | Y | - |
| Approve/Reject PR | Y | - | Y | - | - | - |
| Create Item from PR (bypass category restriction) | Y | - | - | - | - | - |
| Create New Work Order | Y | Y | Y | - | Y | Y |
| Create Project/User/Vendor | Y | Y | - | - | - | - |
| Delete Project Expense | Y | Y | - | - | - | - |
| Add Project Expense | Y | Y | - | - | - | Y |
| Export Vendor Ledger | Y | Y | - | - | - | Y |
| Set or edit a vendor's Payee (Edit bank details, Use a different payee, Add bank details, the rename prompt's Update the holder name) | Y | Y | Y | - | Y | Y |
| Request Payments (PO) | Y | Y | Y | - | Y | - |
| Edit Design Tracker Structure | Y | Y | - | - | - | - |
| Edit User Role Profiles | Y | Y | - | - | - | - |
| Edit Items/Products | Y | Y | - | - | - | - |
| Edit Project Details | Y | Y | Y | - | - | - |

**Design Tracker specific:** Design Lead can edit structure; Design Executive can only edit assigned tasks; Project Manager is view-only.

**PMO Executive exceptions:** PMO Executive can view TDS Approval and Payment Approval tabs (read-only) but cannot approve/reject payments. PMO also **cannot approve/reject PRs** (no "Approve PR" tab; approvers = Admin + Project Lead) and **cannot create master Items from the PR flow** (request-only in restricted categories, like a Project Manager) — *2026-07-04 access review*. PMO further **cannot approve POs / Sent Back POs / PO Revisions / WOs / Amended WOs**, **cannot settle payments** (Mark as Paid, Mark Reconciled, Record Paid Entry), and **cannot approve/reject vendor invoices** (no Pending Invoice Approvals tab; `INVOICE_APPROVAL_PROFILES` in `src/constants/roles.ts`, mirrored server-side) — *2026-09-17 access review*. Requesting PO payments was restored on 2026-09-24 and editing PO payment terms on 2026-09-29, so PMO now matches Procurement on the Payment Terms card. In all other areas, PMO mirrors Admin.

**TDS History deletion**: one gate, `canManageTDS` (Admin **or** PMO) in `TdsHistoryTable`, shows the Actions column and a delete button on every row, at any status (owner ruling, replacing the earlier Pending/Rejected-only rule for PMO). ⚠️ **UI gate only** — delete goes straight through `deleteDoc("Project TDS Item List", …)` with no whitelisted endpoint and no permission check, and the doctype grants delete to all 18 role profiles.

---

## Read-Only Approval Tabs

Approval tabs are visible to all roles with sidebar access, but non-approvers see them in read-only mode (info banner, no action buttons, no row navigation to approval screens).

| Page | Approver Roles | Read-Only Roles | Non-Approver Behavior |
|------|---------------|-----------------|----------------------|
| TDS Approval | Admin (checked server-side in `api/tds/approve.py`) | PMO, Project Lead, Project Manager, others | See Pending tab, no row click, no actions, info banner |
| Project Payments | Admin | PMO, Accountant, PL, Proc Exec, others | See Approve Payments tab, no action buttons, info banner |

---

## Payments queue — edit & revert (2026-09-21)

One rule, `pages/ProjectPayments/config/queueRowActions.ts`, used by every queue tab and by the project /
customer Financials tables. Frontend gating; the revert endpoint re-checks the role server-side
(`services/role_profiles.PAYMENT_SETTLE_PROFILES`).

| Action | Rows | Admin | Accountant | Accountant Lead | Everyone else |
|---|---|:--:|:--:|:--:|:--:|
| Edit (pencil) | Project / Non-Project expense, any status except Rejected | Y | Y | Y | - |
| Revert to Approved | Project Payment at Reconciliation Pending | Y | Y | Y | - |
| Upload Inv / Edit Inv (2026-10-05) | **Non Project** expense, Paid, on "Payment Done / Reconciliation Done" only | Y | Y | Y | - |
| Edit | PO / WO payment, any status | - | - | - | - |

Upload / Edit Inv is `canUploadInvoiceRow`. A Project Expense never gets it (owner, 2026-10-05) — its invoice is
edited through the pencil. The dialog requires the invoice file AND its ref before Save enables.

On a **Paid** expense the edit dialogs keep Amount, Payment Date and Payment Ref read-only. That is a screen
rule only: the server locks nothing on a Paid record (owner, 2026-09-21), so Desk edits still go through.
