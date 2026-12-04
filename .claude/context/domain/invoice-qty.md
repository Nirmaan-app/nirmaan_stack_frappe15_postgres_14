# Invoice Qty — how much of each PO line has been invoiced

**Status:** production. **Owning field:** `Purchase Order Item.invoice_qty` (Float).
**One-line model:** `invoice_qty` is a **derived cache** — never edited by hand, always **re-derived from source** by `recompute_po_invoice_qty(po)` on every invoice event, so it can never drift.

This doc is the single reference for the whole feature: the derived field + its self-classifier, the AI line-item mapping, credit notes, the one-time backfill + Gemini extraction + cache, and the admin Resolve UI. Read it before touching any of the files in the [File map](#file-map).

---

## 1. TL;DR / mental model

- Each `Purchase Order Item` row carries `invoice_qty` = "how much of this ordered line has been invoiced so far."
- It is **derived**, not stored-and-incremented. One function — `recompute_po_invoice_qty(po_name)` — recomputes **every row of a PO from scratch** and is the **single source of truth**. It runs inside the transaction of every invoice create / approve / reject / edit / delete, and inside the backfill.
- The value comes from **Vendor Invoice Line** rows (the AI-extracted invoice lines mapped to PO items). When those aren't available yet, it falls back to an **estimate**.
- A one-time **backfill** seeds history: deterministic buckets for the easy cases, then a **Gemini extraction** pass (cache-first) for the under-invoiced ("MISMATCH") POs, with a browser **Resolve UI** to clear whatever the AI couldn't map.

---

## 2. Data model

| Field | Doctype | Meaning |
|---|---|---|
| `invoice_qty` | Purchase Order Item | Derived: invoiced quantity of this line. **The output.** |
| `quantity` | Purchase Order Item | Ordered quantity (the input / natural cap). |
| `category` | Purchase Order Item | `"Additional Charges"` rows are freight/P&F/etc → **always `invoice_qty = 0`**. |
| `line_mappings` (child = **Vendor Invoice Line**) | Vendor Invoices | Per-invoice extracted lines, each mapped to a PO row (`po_item_row`) with `match_status` ∈ Matched / Unmatched / Non-Item, `quantity`, `is_over_billed`. |
| `is_credit_note` (Check) | Vendor Invoices | 1 = credit note → **excluded** from `invoice_qty`; also stored with a **negative** `invoice_amount`. |
| `autofill_used` + `autofill_*` | Vendor Invoices | AI-autofill metadata (processor id, extracted no/date/amount, GSTINs, confidence/entities/line-items/line-match JSON). Set whenever the mapping was produced/verified via AI. |
| `status` | Vendor Invoices | `Pending` / `Approved` / `Rejected`. **Counted** = Pending + Approved. **Rejected is void** (ignored). |

**"Counted" invoices** (the billing exposure of a PO) = `status IN (Pending, Approved) AND is_credit_note = 0`.

---

## 3. The core: `recompute_po_invoice_qty` (self-classifying)

File: `nirmaan_stack/api/invoices/_item_billing_sync.py`.

Per PO it gathers its **counted** invoices (each with `n_lines` = its Vendor Invoice Line count, `status`, `invoice_amount`), then resolves **every PO row** by **trust level** to one of four states. `mapped` = counted invoices that have ≥1 line.

```
trusted_full = (every counted invoice Approved AND Σ amount ≥ po_total − TOL)  OR  project Completed
```

| # | State | Trust | Condition | invoice_qty |
|---|---|---|---|---|
| 1 | **EXACT** | full | **every** counted invoice is mapped | Σ **signed Matched** line qty per row (a return note's negative qty subtracts) |
| 2 | **TRUSTED-FULL** | full | `trusted_full` (all Approved & amount ≥ total, or Completed) | ordered `quantity` per row |
| 3 | **ORDERED-FB** | partial | has counted invoices, but **not** all mapped | ordered **`quantity`** per row (same figure as TRUSTED-FULL) |
| 4 | **ZERO** | none | no counted invoices and project not Completed | 0 |

Plus the wrapper rule: **Additional Charges rows are forced to 0 in every state** (short-circuit in the `_write` helper).

The checks run **in that order** — EXACT (complete line data) beats TRUSTED-FULL beats ORDERED-FB. Only EXACT runs the line-sum SQL (Σ Matched qty grouped by `po_item_row`); the other states read a single per-row field. (Since TRUSTED-FULL and ORDERED-FB both yield ordered qty, any PO with counted invoices that isn't fully line-mapped resolves to **ordered qty**.)

**Why self-classifying (re-derive, don't increment):** there is no stored intermediate, so nothing goes stale. A reject/delete of an old invoice, or an edit long after the backfill, just re-runs `recompute` and the PO re-derives correctly (e.g. rejecting an approved invoice on a TRUSTED-FULL PO drops it to the right value automatically). Writes use `frappe.db.set_value(..., update_modified=False)` so the PO's `on_update` controller does **not** fire — this is a cache write, not a PO edit.

### The trust ladder — why the partial fallback is ORDERED qty (important history)
The middle state has changed **three times**. It started **all-or-nothing**: EXACT only when *every* counted invoice was mapped, else the ordered-qty estimate. Then it briefly became **PARTIAL** — Σ the *mapped* invoices' matched qty, "growing to exact" as each was resolved. PARTIAL *undercounts* a **mixed** PO (unmapped invoices contribute 0 matched qty) — e.g. a PO **backfilled DIRECT** (fully billed → ordered qty, invoices never line-mapped) that is later **revised** and gets one new line-mapped invoice: PARTIAL would drop every old row to ~0. It then became **DELIVERED** — fall back to `received_quantity` — to avoid both the ordered-qty overcount and the mapped-only undercount.

**DELIVERED had its own defect → now ORDERED qty (owner decision, 2026-07-22).** An invoice is often raised *before* its delivery is recorded, so `received_quantity` sits at **0** and then **churns** every time delivery qty is later updated — a genuinely-invoiced PO reads as 0. So the partial fallback is now **ORDERED qty** (state **ORDERED-FB**, the same figure as TRUSTED-FULL): stable and non-zero the moment a PO is invoiced, with no dependency on delivery data. It still converges to **EXACT** the moment every invoice on the PO is line-mapped (resolve them all in the Resolve UI). **Trade-off accepted:** a partially-billed PO now reads as *fully* invoiced until it reaches EXACT — do not "fix" this back to delivered/proportional without owner sign-off. (Rejected alternative: proportional-by-amount `ordered × invoiced/total` — more accurate, no overcount, but the owner chose plain ordered qty.) See memory `project_invoice_qty_ordered_fallback`.

> This function is app-wide — it runs on **every** runtime invoice event, not only in the backfill. Any change to it changes both.

---

## 4. AI line-item mapping (how a Vendor Invoice Line gets a PO row)

- **`extract_invoice_fields(file_url, docname=po)`** (`api/invoice_autofill.py`) reads the invoice file (READ-ONLY — presigned GET / local `get_content`, never writes the file), calls Gemini, and returns `line_match` + `po_items` + scalars. The mapping is **fuzzy-first, Gemini-resolves-the-residue**, every model suggestion re-verified numerically (`api/invoices/_line_match.py`).
- **`build_line_mapping_rows(line_match_json, po_doc)`** (`api/delivery_notes/update_invoice_data.py`) converts the (user-verified) `line_match` into `Vendor Invoice Line` child rows, resolving each `po_row` index → the real `Purchase Order Item.name`.
- Freight/P&F/tax lines are classified **Non-Item** by the matcher (regex) and never force-matched → they don't add to any PO row's `invoice_qty`.
- **Frontend review surface:** `LineItemMappingReview.tsx` — the shared table (extracted line → PO-item dropdown + editable qty, over-billing flags). Reused by the Add/Edit Invoice dialog **and** the Resolve UI (via the opt-in `editableQty` prop).
  - **Radix modal gotcha:** the dropdown menu is portalled to `document.body`; a modal Radix dialog sets `pointer-events:none` outside itself, so the portalled menu needs `menuPortal: { pointerEvents: "auto" }` or options are only keyboard-selectable.

---

## 5. Credit notes & Additional Charges

**Credit notes** (`is_credit_note = 1`):
- Entered through the one **"Add Invoice"** button (`DocumentAttachments.tsx`; there is no "Add Credit" button since 2026-12-02). On a **new PO invoice** the form decides (`utils/invoiceCreditNote.ts`): the AI read a credit note → the form is a Credit Note and shows no Invoice / Credit Note choice; the AI read an invoice or could not read the file → the form shows the **Invoice / Credit Note** choice. A Credit Note must answer **"Goods returned?"**, and the two answers save exactly what the two old buttons saved. The PDF's lines pre-pick the answer where they are clear (`pickCreditReason`; the user can still change it, and a note says why): charge lines (freight, round off, GST) skipped; every line mapped to a PO item at the PO rate (±5%) → **Yes**; every line below the PO rate (a qty at a lower rate is a discount, e.g. 130 × ₹10 on a ₹40 item), with no qty, or saying "rate difference" / "price difference" / "discount" → **No**; no lines, an unmapped line, a rate above the PO rate, or a mix → the form asks (owner, 2026-12-02). **Yes is offered only when a line is matched to a PO item** (`offersGoodsReturned`): with none (the read failed, found no item lines, or none matched) Yes is greyed out with a line saying why, and the answer is **No** (`settleCreditReason`), since Yes with no lines would save a counted entry with no lines that the recount's ORDERED-FB rule counts at the ordered qty (owner, 2026-12-03). The answers:
  - **Yes, goods returned** → `is_credit_note = 0`, amounts negative, line qty **negative** (lowers `invoice_qty`; the old "Add Invoice" + Gemini credit path).
  - **No, only price / discount** → `is_credit_note = 1`, amounts negative, line qty as read (excluded from `invoice_qty`; the old "Add Credit" path).
- The Edit-mode checkbox is a **read-only indicator** of the saved flag. A Work Order invoice never offers the choice (Work Orders have no credit notes).
- Stored with a **negative `invoice_amount`** (forced on submit). `is_credit_note = 1` is **excluded** from `invoice_qty` (recompute filters `is_credit_note = 0`).
- **Sign logic** in the autofill handler: a new PO invoice keeps line qty as read until "Goods returned?" is answered (a PDF pick of Yes signs it minus at once), and the submit re-signs the lines from that answer. Edit / Work Order keep the older rule: saved `is_credit_note` → amount negative, qty unchanged; `is_credit_note = false` **+ Gemini detects a credit note** → amount **and** qty negative. The autofill callback **must** list `invoiceData.is_credit_note` and `offersCreditNote` in its deps (else it reads a stale value).

**Additional Charges** (`category == "Additional Charges"`): never a real quantity → **`invoice_qty = 0`** in both writers (recompute's `_write` + the backfill's `_write_bucket`). Always Non-Billable (see `additional_charges_non_billable`).

---

## 6. The one-time backfill + extraction

File: `nirmaan_stack/patches/v3_0/backfill_invoice_qty.py`. Scope = the module `PROJECT` constant (a project id = that project; **`None` = all projects** — set to `None` for prod).

**Wiring:** **NOT in `patches.txt`** — run it deliberately with `bench execute` (it calls Gemini, so it must never fire on a routine `bench migrate`). `bench migrate` only creates the `invoice_qty` / `is_credit_note` **columns**; it does not populate them.

**One command (does both steps):** `run()` = `execute()` (Step 1, deterministic) then `import_cache(apply=True)` (Step 2, Gemini) in a single pass:
```bash
bench --site <site> execute nirmaan_stack.patches.v3_0.backfill_invoice_qty.run
```
Or run the steps separately — `…backfill_invoice_qty.execute`, then `…import_cache --kwargs "{'apply': True}"` (import_cache defaults to `apply=False`, a dry preview that writes nothing).

- **`execute()` — deterministic, no AI.** Classifies every live PO (excl. Merged) via its **own** classifier `_po_bucket` and writes with `_write_bucket`:
  - `EXACT` (all counted mapped) → line sums · `COMPLETED` (project done) / `DIRECT` (all Approved & amount ≥ total−TOL) / **`MISMATCH` (under-invoiced / pending) → ordered qty NOW** · `ZERO` (no invoices) → 0. (MISMATCH is later refined to EXACT by the extraction step; matches `dry_run`'s choice-i.)
  - `_po_bucket`/`_write_bucket` are **independent of `recompute`** — do not assume they share code. (They stay consistent: EXACT↔EXACT, and DIRECT/COMPLETED/**MISMATCH**↔ordered qty (TRUSTED-FULL/ORDERED-FB); MISMATCH is further refined to EXACT by the recompute in `import_cache`.)
- **`import_cache(apply=True)` — extraction on the MISMATCH POs.** For each still-unmapped invoice: **HIT** (mapped entry in the cache) → replay, no AI; **FAIL** (failed entry) → skip, no retry; **MISS** (not cached) → Gemini reads it **once** → registers a `mapped` or `failed` entry. Then calls `recompute_po_invoice_qty(po)` per PO (→ EXACT once fully mapped, else ordered qty / ORDERED-FB). Non-interactive; **builds the cache as it goes**.

There is **no terminal fixing** — all human fixing is the Resolve UI.

### Running it (test → prod)

Command (in the dev container, prefix `docker exec -w /workspace/development/frappe-bench frappe_docker_devcontainer-frappe-1 …`):
```bash
bench --site <site> execute nirmaan_stack.patches.v3_0.backfill_invoice_qty.run
```

1. **Prereqs:** app deployed + `bench migrate` (creates the `invoice_qty` / `is_credit_note` columns — it does **not** run the backfill). Set `PROJECT` (a project id to pilot one project, `None` for the full run). Gemini/Document AI enabled — only cache **MISSES** call it.
2. **Test server:** `run()` builds `invoice_qty` **and** the cache (mapped + failed entries) in one pass. Fix the `failed` ones in `/resolve-invoices` (Analyze → correct → Save; each Save flips its cache entry `failed → mapped`). Repeat until no `failed` entries remain.
3. **Ship the cache:** it lives in the app dir, so it **travels with the app** to prod — deploy the app, or copy `extraction_cache.json` in. (`export_cache()` optionally re-snapshots mapped invoices from the DB, preserving `failed` entries.)
4. **Prod:** confirm `PROJECT = None`, deploy, `bench migrate` (columns only), then `run()` — cache **HITs replay with no Gemini**; any MISS gets one Gemini read; failures surface in prod's `/resolve-invoices`.

**Ops notes:**
- **Idempotent** — safe to re-run / interrupt (recompute re-derives from source; `execute` re-buckets). A failed invoice is Gemini'd **at most once**, then left for the UI.
- **Read-only on invoice files** — extraction only *reads* the bytes; never uploads / replaces / deletes.
- **Never bumps `modified`** — all writes use `update_modified=False` / modified-preserving saves.
- **Gemini cost** ≈ one call per MISMATCH invoice MISS. Failures → `logs/extraction_failures.log` (via `frappe.logger`) + the Frappe **Error Log** (traceback) for exceptions.
- **Rollback:** `invoice_qty` is derived — just re-run `run()` (or `execute()`); nothing destructive to undo.

---

## 7. The extraction cache (`extraction_cache.json`)

The durable record of every MISMATCH invoice's outcome — a `test → prod` bridge so prod replays without re-paying for Gemini.

- **Location:** the **app backend dir** (`apps/nirmaan_stack/nirmaan_stack/extraction_cache.json`) so it **travels with the app** to prod. (The failure **log** goes to `logs/extraction_failures.log` via `frappe.logger`, NOT the app dir.)
- **Entry shape:** `{invoice, po, invoice_no, status: "mapped"|"failed", content_hash, line_mappings[], autofill_*}`. A `mapped` entry replays the full mapping; a `failed` entry is an empty marker.
- **Keyed by `invoice`** = the Vendor Invoices **docname** (`VI-2026-04448`) — stable, unique, and identical across test↔prod (dev is a restore of the prod DB), so replay/upsert are fast and unambiguous. `_entry_key()` falls back to the legacy `(po, invoice_no)` composite for pre-docname entries; `_store()` upgrades them in place (no duplicates).
- **Self-building + write-once-Gemini:** `import_cache` writes entries as it runs. A `failed` invoice is Gemini'd **at most once**, then skipped on later runs (cheap) and surfaced in the Resolve UI.
- **UI writes back:** resolving in the browser flips the entry `failed → mapped` with the fixed data (best-effort) — so a fix done on test ships to prod with the cache.
- `export_cache()` is optional (re-snapshot mapped invoices from the DB, preserving `failed` entries).

---

## 8. Resolve Invoices UI (admin)

Browser tool to clear the invoices the AI couldn't map. **Nirmaan-Admin only** (route-guarded with `AdminRoute` + backend `_require_admin` + in-page `isAdmin`).

- **Route:** `/resolve-invoices` → `src/pages/temp/ResolveInvoices.tsx`. **Backend:** `nirmaan_stack/api/invoices/temp_resolve.py` (whitelisted: `get_unresolved_invoices`, `analyze_invoice`, `resolve_invoice`).
- **Population:** extraction-failed invoices only = active, non-credit-note invoices on a **MISMATCH** PO with **no** line mappings.
- **Flow per card:** **Analyze** (re-runs `extract_invoice_fields`, read-only on the file) → correct the mapping + qty in `LineItemMappingReview` → **Save** (`resolve_invoice`): writes `line_mappings` + full `autofill_*` (`_apply_autofill`, `modified` preserved) → `recompute` → flips the cache entry `failed → mapped`. The card is removed **optimistically** (the `get_unresolved_invoices` refetch is expensive).
- Naming note: the module/page still use the `temp_resolve` / `pages/temp` names (kept during development); the feature itself is permanent.

---

## 9. Admin editing an Approved invoice's mapping

Normally the Add/Edit dialog only shows the editable AI mapping for **Pending** PO invoices. A **Nirmaan Admin** may also edit it on **Approved** invoices:
- Frontend: `canReExtract = isEditMode && (status === "Pending" || (isNirmaanAdmin && status === "Approved"))` (`InvoiceDialog.tsx`).
- Backend mirror: `update_invoice_data` rebuilds `line_mappings` when `status == "Pending"` **OR** the caller is a Nirmaan Admin (`_admin_can_rebuild`). `recompute` runs after → `invoice_qty` resyncs.

---

## 10. Design decisions & rationale (the WHYs)

- **Derived, self-classifying, re-derive-not-increment** → no stale state; every event self-corrects (reject/delete/edit included). §3.
- **Trust ladder: EXACT → TRUSTED-FULL → ORDERED-FB → ZERO** → when line data is complete use it (EXACT); otherwise, whenever the PO has any counted invoice that isn't fully line-mapped, use **ordered qty** (TRUSTED-FULL when fully billed, ORDERED-FB when partial). Fallback history: all-or-nothing → PARTIAL (undercounted mixed POs) → DELIVERED/received qty → **ORDERED qty**. §3.
- **Ordered qty as the partial fallback (not delivered/proportional)** → owner decision 2026-07-22: an invoice can precede its delivery record, so a received-qty fallback reads **0** and churns as deliveries land later; ordered qty is stable + non-zero and converges to EXACT once every invoice is mapped. Overcount on a partial bill is the accepted trade-off; proportional-by-amount (`ordered × invoiced/total`) was rejected for simplicity. Memory: `project_invoice_qty_ordered_fallback`.
- **MISMATCH written as ordered qty by `execute()`** → the deterministic pass now gives it the ordered-qty fallback immediately (was: left unwritten, which stranded MISMATCH POs at stale values); Step 2 extraction/recompute later refines it to EXACT. This re-aligns the backfill with `dry_run`'s choice-i and the runtime recompute.
- **Cache in the app dir, self-building, Gemini-once** → test→prod replay without re-paying for AI; failures are remembered, not retried.
- **Credit notes = negative amount + `is_credit_note` + excluded** → a credit reduces billing; it must not add qty. Two exclusion paths agree (recompute uses the flag, the backfill's `_active_invoices` uses `amount ≥ 0`).
- **Additional Charges = 0** → not real quantities.

---

## 11. Gotchas / invariants (don't break these)

1. `recompute` is **shared** by runtime + backfill — changing it changes both.
2. `execute()`/`_po_bucket` are **separate** from `recompute` — keep them consistent, but they are not the same code.
3. `set_value(..., update_modified=False)` everywhere `invoice_qty` is written — never bump `modified`.
4. Credit-note **sign** logic depends on `invoiceData.is_credit_note` being in the autofill callback's deps (stale-closure bug otherwise).
5. `LineItemMappingReview` dropdown needs `menuPortal.pointerEvents:auto` inside the modal dialog (else click-dead).
6. Any `lazy()` route element **must** be wrapped in `<Suspense fallback={null}>` (React Router) — an unwrapped lazy route throws "A component suspended while responding to synchronous input."
7. `Purchase Order Item` reads that need `category` must include it in `fields=[...]` (it's not returned by default).
8. Additional Charges → 0 must live in **both** writers (recompute `_write` **and** backfill `_write_bucket`).

---

## 12. File map

| Concern | File |
|---|---|
| **Core deriver** (EXACT/TRUSTED-FULL/ORDERED-FB/ZERO) | `nirmaan_stack/api/invoices/_item_billing_sync.py` |
| One-time backfill + extraction + cache | `nirmaan_stack/patches/v3_0/backfill_invoice_qty.py` |
| Read-only classification/extraction PREVIEW | `nirmaan_stack/dry_run_invoice_qty.py` |
| Fuzzy+Gemini line matcher | `nirmaan_stack/api/invoices/_line_match.py` |
| AI extract endpoint (read-only) | `nirmaan_stack/api/invoice_autofill.py` |
| `build_line_mapping_rows`, create/edit invoice, admin-rebuild guard | `nirmaan_stack/api/delivery_notes/update_invoice_data.py` |
| Resolve UI backend (admin) | `nirmaan_stack/api/invoices/temp_resolve.py` |
| Resolve UI page | `frontend/src/pages/temp/ResolveInvoices.tsx` |
| Shared mapping review surface | `frontend/src/pages/ProcurementOrders/invoices-and-dcs/components/LineItemMappingReview.tsx` |
| Add/Edit Invoice dialog (+ Invoice / Credit Note choice, admin approved-edit) | `frontend/src/pages/ProcurementOrders/invoices-and-dcs/components/InvoiceDialog.tsx` |
| Add Invoice entry button | `frontend/src/pages/ProcurementOrders/invoices-and-dcs/DocumentAttachments.tsx`; the Credit Note rule: `frontend/src/utils/invoiceCreditNote.ts` |

---

## 13. Future / open items

- **"Too many re-renders" crash** in the Add-Invoice path (opening PO Attachments + Add Invoice) — not located statically; needs the browser console's component name to fix.
- **ORDERED-FB is a proxy, not the exact billed qty** — a partially-billed PO reads at its **ordered** qty until every invoice is line-mapped (then EXACT). Ordered qty **over**states a partial bill (accepted trade-off, owner 2026-07-22); it does NOT depend on delivery data. If a "provisional / % billed" indicator is wanted, it belongs in the read/display layer, not `recompute`.
- **`dry_run` and the backfill both give MISMATCH ordered qty; so does `recompute`** — Stage-1 preview (`_po_bucket`), the backfill (`_write_bucket`), and the runtime fallback (ORDERED-FB) now all resolve a not-fully-mapped PO to ordered qty, so the preview matches what actually gets written (it still doesn't model the *EXACT* refinement that lands after `import_cache` line-maps the invoices).
- **Resolve UI naming** (`temp_resolve` / `pages/temp`) could be promoted to a permanent name in one pass (backend module + page path + the 3 method strings + route) — deferred.
