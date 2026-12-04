# Invoice Management Domain

Reference documentation for PO and SR invoice management with 2B reconciliation.

---

## Load-bearing invariants (owner-locked)

_Moved verbatim from `frontend/CLAUDE.md` when it was cut down to material every frontend task needs (CLAUDE.md restructure, pass 2). `frontend/CLAUDE.md` now carries a one-line pointer here._

Paths are as written in `frontend/CLAUDE.md`: relative to `frontend/` and to `src/pages/`.

- **Invoice Qty (`Purchase Order Item.invoice_qty`)**: derived "how much of each PO line is invoiced", recomputed from Vendor Invoice Line mappings on every invoice event. FULL architecture (recompute classifier EXACT/TRUSTED-FULL/ORDERED-FB/ZERO — partial/unmapped POs fall back to **ordered qty** (owner ruling); one-time backfill + Gemini extraction + cache, credit notes, Additional Charges, Resolve UI, gotchas) → **`../.claude/context/domain/invoice-qty.md`**. The frontend surfaces + who can use them:

  | Surface | File | Frontend gate | Backend gate |
  |---|---|---|---|
  | **Add Invoice/Credit** button on a PO, **Add Invoice** on a Work Order (one button; the PO form decides Invoice or Credit Note) | `invoices-and-dcs/DocumentAttachments.tsx` (PO + WO), `purchase-order/components/PODetails.tsx`, `POAttachments.tsx` (PO); `service-request/SRAttachments.tsx` (SR, **no credit notes**) | shown unless `isEstimatesExecutive` | `update_invoice_data` |
  | Edit invoice (pencil) | `DocumentAttachments.tsx` (`onEditEntry`) | `isAccountant` = Accountant · Accountant Lead · **Admin** | `update_invoice_data` |
  | Delete invoice (bin) | `DocumentAttachments.tsx` (`canDeleteInvoice`) → `InvoiceTable.tsx` confirm | Pending/Rejected: anyone shown it · **Approved: Admin only** (ADR-0014). A WO signed upload's invoice: the confirm adds "This also deletes generated invoice …" (`utils/generatedInvoices.generatedInvoiceDeleteNote`) | `delete_invoice_entry`; on_trash `delete_generated_invoice_with_it` deletes the generated invoice too (ADR-0040) |
  | WO **Generate Invoice** / Void / Upload signed / **Delete (Voided)** | `service-request/components/GeneratedInvoices.tsx`, opened from `DocumentAttachments.tsx` | Generate/Void/Upload: `can_generate` (Admin · PMO · Procurement · Project Lead); Delete: `can_delete` (**Admin**), Voided rows only | `api/service_requests/generated_invoices.py`; type by amount, RA never reused (ADR-0040) |
  | Edit AI mapping on an **Approved** PO invoice | `InvoiceDialog.tsx` (`canReExtract`) | Pending → anyone who can edit; **Approved → Nirmaan Admin only** (`isNirmaanAdmin`) | `_admin_can_rebuild` (Pending OR Nirmaan Admin) |
  | **Resolve Invoices** page `/resolve-invoices` | `pages/temp/ResolveInvoices.tsx` | route `AdminRoute` + in-page `isAdmin` (**Administrator \| Nirmaan Admin Profile**) | `temp_resolve._require_admin` (same set) |

- **One Add Invoice button; the PO form decides Invoice or Credit Note** (owner, 2026-12-02; the "Add Credit" button is gone). On a PO the button and the new-entry form title read **Add Invoice/Credit** (title turns **Add Credit Note** once it is a Credit Note); Work Orders and Edit keep "Add Invoice" / "Edit Invoice" (owner, 2026-12-03). Rule in `utils/invoiceCreditNote.ts`: the AI read a credit note → the form is a Credit Note with **no** Invoice / Credit Note choice (amber "Credit Note" note); the AI read an invoice or could not read the file → the **Invoice / Credit Note** choice shows at the top of the form. A Credit Note must answer **"Goods returned?"** (submit and Continue refuse until it is). The PDF's lines pre-pick the answer where they are clear (`pickCreditReason`; the user can still change it, and a note says why): charge lines (freight, round off, GST) skipped; every line mapped to a PO item at the PO rate (±5%) → **Yes**; every line below the PO rate (a qty at a lower rate is a discount, e.g. 130 × ₹10 on a ₹40 item), with no qty, or saying "rate difference" / "price difference" / "discount" → **No**; no lines, an unmapped line, a rate above the PO rate, or a mix → the form asks (owner, 2026-12-02). **Yes is offered only when a line is matched to a PO item** (`offersGoodsReturned`): with none (the read failed, found no item lines, or none matched) Yes is greyed out with a line saying why, and the answer is **No** (`settleCreditReason`), since Yes with no lines would save a counted entry with no lines that the recount's ORDERED-FB rule counts at the ordered qty (owner, 2026-12-03). Answers: **Yes** saves `is_credit_note = 0` with minus amounts and minus line qty (lowers Invoice Qty); **No, only price / discount** saves `is_credit_note = 1` with minus amounts (excluded from Invoice Qty) — exactly what the old Add Invoice + AI credit / Add Credit paths saved, so no stored data changes. Edit keeps the read-only Credit-Note indicator of the saved flag; **SR / Work Orders never offer the choice**. ⚠️ the autofill `useCallback` MUST list `invoiceData.is_credit_note` and `offersCreditNote` in deps (stale-closure else).
- **Resolve Invoices** is **Nirmaan Admin only** (PMO can reach the `AdminRoute` route but the page shows "Admin only" — `isAdmin` excludes PMO, matching the backend). Analyze (Gemini, read-only on the file) → correct mapping/qty → Save → optimistic card removal. Naming (`temp_resolve` / `pages/temp`) is legacy; the feature is permanent.
- **`LineItemMappingReview`** (`invoices-and-dcs/components/`): the SHARED invoice-line → PO-item review table (Add/Edit dialog **and** Resolve UI). Line qty editable via the opt-in **`editableQty`** prop. **Radix gotcha:** the portalled react-select menu needs `styles.menuPortal = { ...base, pointerEvents: "auto" }` — a modal Radix dialog sets `pointer-events:none` outside itself, so without it options are keyboard-only. Any `lazy()` route (like `/resolve-invoices`) MUST be wrapped in `<Suspense fallback={null}>` or it throws "component suspended while responding to synchronous input".

---

## Overview

Invoices are stored in the centralized **Vendor Invoices** doctype with dynamic links to:
- **PO Invoices** - Purchase Orders (material procurement)
- **SR Invoices** - Service Requests (work orders)

Both types support:
- Approval workflow (Pending/Approved/Rejected)
- GST 2B form reconciliation tracking

---

## Vendor Invoices Doctype

**Autoname:** `VI-.YYYY.-.#####` (e.g., `VI-2026-00001`)

### Key Fields

| Field | Type | Description |
|-------|------|-------------|
| `document_type` | Select | "Procurement Orders" or "Service Requests" |
| `document_name` | Dynamic Link | PO or SR document reference |
| `project` | Link | Project reference |
| `vendor` | Link | Vendor reference |
| `invoice_no` | Data | Vendor's invoice number |
| `date` | Date | Invoice date |
| `amount` | Currency | Invoice amount |
| `invoice_attachment_id` | Data | Attachment reference |

### Approval Fields

| Field | Type | Description |
|-------|------|-------------|
| `status` | Select | Pending / Approved / Rejected |
| `approved_by` | Data | User who approved/rejected |
| `approved_on` | Datetime | Approval timestamp |
| `rejection_reason` | Small Text | Reason for rejection |

### Reconciliation Fields

| Field | Type | Description |
|-------|------|-------------|
| `reconciliation_status` | Select | "" / "partial" / "full" / "na" |
| `reconciled_amount` | Currency | Amount matched in 2B |
| `reconciled_date` | Date | Reconciliation date |
| `reconciled_by` | Data | User who reconciled |
| `reconciliation_proof_attachment_id` | Data | Proof attachment |

---

## Key Files

| Component | Location |
|-----------|----------|
| PO Invoices Table | `src/pages/tasks/invoices/components/PoInvoices.tsx` |
| SR Invoices Table | `src/pages/tasks/invoices/components/SrInvoices.tsx` |
| Pending Tasks Table | `src/pages/tasks/invoices/components/PendingTasksTable.tsx` |
| Task History Table | `src/pages/tasks/invoices/components/TaskHistoryTable.tsx` |
| Invoice Dialog | `src/pages/ProcurementOrders/invoices-and-dcs/components/InvoiceDialog.tsx` |
| Invoice Type | `src/types/NirmaanStack/VendorInvoice.ts` |
| Constants | `src/pages/tasks/invoices/constants.ts` |

---

## Backend APIs

| API | Purpose |
|-----|---------|
| `api/invoices/po_wise_invoice_data.py` | Fetch PO invoices |
| `api/invoices/sr_wise_invoice_data.py` | Fetch SR invoices |
| `api/invoices/approve_vendor_invoice.py` | Approve/reject invoices |
| `api/invoices/check_duplicate_invoice.py` | Duplicate detection |
| `api/invoices/get_vendor_invoice_totals.py` | Document totals aggregation |
| `api/invoices/update_invoice_reconciliation.py` | Update reconciliation status |

---

## Invoice ID Resolution

**CRITICAL:** Always use the actual Vendor Invoice `name` field (e.g., `VI-2026-00001`), NOT a generated composite key.

```typescript
// ❌ WRONG - Don't generate composite keys
return entries.map((entry, index) => ({
    ...entry,
    name: `${entry.procurement_order}-${entry.invoice_no}-${index}`
}));

// ✅ CORRECT - Use backend's name field
return entries; // Backend returns actual Vendor Invoice name
```

---

## Tab Styling Pattern

Invoice reconciliation tabs use custom buttons (not Ant Design Radio.Group):

```typescript
// constants.ts
export const INVOICE_TASK_TAB_OPTIONS = [
  { label: "Pending Invoice Approvals", value: "pending" },
  { label: "Invoice Action History", value: "history" },
] as const;

export const INVOICE_TYPE_TAB_OPTIONS = [
  { label: "SR Invoices", value: "sr_invoices" },
  { label: "PO Invoices", value: "po_invoices" },
] as const;
```

Button styling: Active `bg-sky-500 text-white`, Inactive `bg-gray-100 text-gray-700 hover:bg-gray-200`

---

## Reconciliation Status Types

```typescript
type ReconciliationStatus = "" | "partial" | "full" | "na";

// "" = Not Reconciled (pending)
// "partial" = Partially Reconciled (some amount matched)
// "full" = Fully Reconciled (complete match)
// "na" = Not Applicable (no 2B reconciliation needed)
```

---

## User Field Mapping

Backend returns `uploaded_by`, display as user's full name:

```typescript
// Interface field
uploaded_by: string;

// Lookup user full name
const getUserFullName = useMemo(() => memoize((userId: string) => {
    const user = userValues.find(u => u.value === userId);
    return user?.label || userId;
}), [userValues]);
```

---

## Access Control

| Action | Roles |
|--------|-------|
| View Invoices | All roles |
| Approve/Reject | Admin, PMO, Accountant |
| Reconciliation | Admin, PMO, Accountant |
| Create/Edit | Admin, PMO, Accountant, Procurement, Project Lead |

---

## Vendor-Specific Filtering

Invoice components accept optional `vendorId` prop for Vendor Overview:

```typescript
interface PoInvoicesProps {
    vendorId?: string;
}

// When vendorId provided:
// 1. Filter data client-side to vendor's invoices
// 2. Hide vendor column (redundant)
// 3. Use vendor-specific urlSyncKey for filter persistence
```
