# Document Autofill (Gemini)

**Status:** Gemini-only as of 2026-06. Google Document AI was **fully removed** (too costly for ~150–200 pages/month).

**Invoice Autofill:** Opt-in only via InvoiceDialog. Never recreate `services/file_extractor.py` or the `DocumentSearch` page — both intentionally deleted.

## Why this exists

Indian invoices and payment receipts need a handful of fields keyed in every time (invoice no/date/amount; UTR/date/amount). A multimodal LLM extracts them from the uploaded PDF/image. Document AI (a custom-trained processor billed per page) was replaced by the **Gemini API**, which at this volume costs well under $1/month and needs no per-model retraining.

## Architecture

### Modular extraction seam — `nirmaan_stack/services/extraction/`

| File | Role |
|---|---|
| `base.py` | Contract: `extract(content, file_ext, settings, doc_kind) -> (text, entities)`; `doc_kind ∈ {"invoice","payment","customer_po","tds_challan","cheque","msme_certificate"}` (constants in `base.py`; each kind has its own field list and prompt in `gemini.py`); entity `{type, mention_text, normalized_text, confidence}`. The drop-in point for future providers. |
| `gemini.py` | `GeminiExtractor` — the only provider. Vertex/API-key client (cached), bounded retries on transient errors, `_safe_text` finish-reason guard, nullable/no-required schema, maps JSON → entities (placeholder `"null"`/`""`/omitted → absent). |
| `validation.py` | Deterministic verification: `validate_gstin` (mod-36 checksum), `reconcile_amounts`, `validate_date`. States VALID / INVALID / ABSENT. |
| `helpers.py` | Shared `pick_entity`, `get_file_doc_by_url`, `normalize_date/amount/utr` (de-duplicated from the two endpoints). |
| `files.py` | `fetch_file_content` (S3-aware), `SUPPORTED_EXTS`, `MIME_TYPES`, `get_extraction_settings()`, `get_gemini_api_key()`. |
| `__init__.py` | `extract(...)` dispatcher + provider registry (`{"gemini": GeminiExtractor}`). |

**The seam contract is the whole trick:** the extractor returns the same `(text, entities)` shape with the same entity `type` strings Document AI used, so the autofill endpoints, normalization, PO validation, persistence, and the 13-gate auto-approve are unchanged. Adding a provider later = one new module implementing `base.Extractor` + one registry entry.

### Endpoints (whitelisted, contract preserved)

- `api/invoice_autofill.extract_invoice_fields(file_url, docname=None, work_order=None)` → `extract(..., doc_kind="invoice")`, or `"invoice_with_signature"` for a `work_order` awaiting a signed copy (see *The signature question* below). Returns `invoice_no, invoice_date, amount, net_amount, supplier_gstin, receiver_gstin, confidence{}, entities[], min_confidence, processor_id (= gemini_model), validation{}`.
- `api/payment_autofill.extract_payment_fields(file_url)` → `extract(..., doc_kind="payment")`. Returns `utr, payment_date, transfer_amount, beneficiary_name (soft-check only), confidence{}, entities[], min_confidence, processor_id, validation{amount, vendor_match}`. See **Payment soft-checks** below.

- `api/vendor/msme_autofill.extract_msme_fields(file_url, vendor_name, vendor_id)` → `extract(..., doc_kind="msme_certificate")` (owner, 2026-11-19). Reads a vendor's Udyam (MSME) certificate; returns `msme_id` (only a well-formed Udyam number, else `""`), `autofill_all_entities_json` (EVERYTHING printed on the certificate: Udyam number, enterprise name / type, activity, social category, `official_address{}`, mobile, email, the dates as YYYY-MM-DD, the `units` / `nic_codes` / `classification_history` tables — arrays in the Gemini schema, JSON-string entities in between — the assistance offices, plus `file_url`, `read_on`, `model`; field list `gemini._MSME_FIELDS` / `_MSME_TABLES`, repeated in `msme_autofill._SCALARS` and pinned by a test) and `validation{is_udyam_certificate, id_read, id_valid, name_match, certificate_name, duplicates}`. **Persists nothing**; every check is a warning. The vendor form (`pages/vendors/components/VendorMsmeFields.tsx`) saves the ID, the certificate and the read data on the vendor (a certificate can be **Replaced** or **Removed**, owner 2026-11-30: Replace drops the old read data and refills the MSME ID only when the read finds one, else keeps the old ID with a warning that it is the previous certificate's; Remove clears the certificate, the ID and the read data together), where `Vendors.autofill_all_entities_json` is Long Text like the invoice doctypes' field of the same name. Udyam rules: `services/vendor_msme.py`, mirrored by `frontend/src/pages/vendors/utils/msme.ts`. A failed read (e.g. no API key) shows "The certificate could not be read. Type the MSME ID yourself."

Frontend dialogs consuming these (unchanged by the seam swap): InvoiceDialog, NewProjectInvoiceDialog, UpdatePaymentDialog, NewNonProjectExpense, NewInflowPayment. **Added 2026-07-22 — Project Expenses:** `ProjectExpenses/components/NewProjectExpenseDialog.tsx` consumes `extract_invoice_fields` (invoice → ref/date/amount), and `ProjectExpenses/components/UpdatePaymentDetailsDialog.tsx` consumes `extract_payment_fields` (receipt → payment ref/date) at Mark-as-Paid. See `.claude/context/domain/expenses.md` → "Project invoice/payment split".

### Payment soft-checks — amount + beneficiary (`payment_autofill.py`)

`extract_payment_fields` returns a `validation{}` with two **non-blocking, never-persisted** checks that `UpdatePaymentDialog` renders as amber banners (soft warnings; **Confirm Payment stays enabled**):

- **`amount`** — receipt `transfer_amount` vs the parent `Project Payments.amount`. Server returns `{expected, extracted, delta_threshold: 2.0}`; the **frontend** does the compare because effective expected = `amount − TDS` and TDS is typed *after* autofill, so the banner reacts as TDS changes.
- **`vendor_match`** (added 2026-07-23) — Gemini also extracts **`beneficiary_name`** (the credited payee, NOT the sender/remitter; a payment-branch prompt + `_PAYMENT_FIELDS` addition in `gemini.py`, so invoice/customer_po extraction is untouched). `_build_vendor_match` resolves `Project Payments.vendor → Vendors.vendor_name + account_name` and fuzzy-matches the beneficiary against **both**, matching if it hits **either** — the receipt shows the bank *account holder* (`account_name`), which is often not the display `vendor_name`. Returns `{expected_name, expected_account_name, extracted, match, by}` where `match ∈ {True, False, None}` and **None = can't verify** (no vendor set, or beneficiary unreadable → never a false mismatch). The dialog banners **only** on `match === false`. The matcher (`_names_match`: lowercase + strip non-alphanumerics → equal / substring / shared meaningful token, with a stopword list) is a **local copy in `payment_autofill.py`** — deliberately NOT hoisted into `helpers.py`, to keep the change scoped to the payment flow (`customer_po_autofill.py` keeps its own equivalent `_names_match`; a future consolidation into `helpers.names_match` is the obvious refactor if a third flow needs it).

### Trust is computed, not model-reported

A generative model self-reports ~100% confidence, so confidence isn't trusted. Present fields get `confidence = 1.0` (so the 0.70 gate populates them); absent fields are dropped → blank for manual entry. The **deterministic layer** decides real trust:

- **GSTIN** — 15-char format regex + **mod-36 checksum** (`_gstin_check_digit`).
- **Amount reconciliation** — `net + tax + round_off + other_charges + tcs ≈ total` within **₹5** (data-driven: worst real gap was ₹2.03). `round_off`/`other_charges`/`tcs_amount` are **validation-only** extracted fields (never populated into the form) so TCS/freight/round-off invoices still reconcile.
- **Date** — parseable + not future + not absurdly old.

Three states, never conflated: **VALID** / **INVALID** (a real problem) / **ABSENT** (nothing to check).

### GST: read the lines, derive the figure (#1336)

An Indian invoice shows GST in exactly one of three shapes: **IGST alone**, **CGST + SGST** (each half), or a **plain Tax line**. The invoice prompt asks the model to copy each printed line into `igst_amount` / `cgst_amount` / `sgst_amount` / `tax_amount` and never to add, halve or double them; `total_tax_amount` stays in the schema but only as a printed "Total Tax" figure. `validation.derive_gst` (pure) sums them and returns a verdict:

- **Confident** — IGST alone; CGST + SGST equal within ₹1; Tax alone; every printed component 0 (GST 0). A printed total-tax figure (or a Tax line beside a split) that disagrees by more than ₹1 makes it unsure.
- **Unsure** — CGST without SGST (the "half GST" misread seen in real data) or the reverse, CGST ≠ SGST, IGST mixed with CGST/SGST, or no component but a model `total_tax_amount`. The figure is then that `total_tax_amount` (possibly none).

`extract_invoice_fields` returns the derived `gst_amount` at confidence 1.0 when confident. Unsure → `gst_amount` blank, confidence `UNSURE_GST_CONFIDENCE` (0.40, below the 0.70 prefill floor) and a `gst_note` the dialog shows under the GST field while it is empty. A confident derivation also REPLACES the `total_tax_amount` entity in the returned (and persisted) entity list, so the reconciliation and auto-approve gate 5 read the derived GST; an unsure one leaves the model's own `total_tax_amount` exactly as before (so gate 5 behaves as it did, and a half figure is never written as the total). The components ride in the same entity list. Not done: a GST/base slab check (5/12/18/28%) — mixed-rate bills blend to off-slab rates.

### Behavior

- **Autofill:** populate present fields; failed deterministic checks render as soft amber warnings (submit NOT blocked). The existing GSTIN-vs-vendor-master *mismatch* hard-block is preserved.
- **Auto-approve (`api/invoices/_auto_approve.py`):** **gate 5** was redefined from "model confidence ≥ 0.80" to "deterministic validity passes" (`_intrinsic_validation_reasons`): GSTIN checksums valid + amounts reconcile. **ABSENT (can't verify) counts as a fail → stays Pending** (strict). Gate 5 owns checksum + reconciliation; gates 6/7 own GSTIN cross-match; gate 11 owns future/unparseable date — no reason token is emitted by two gates. Stricter than before: an invoice that shows only a grand total (can't reconcile) stays Pending; most formal GST invoices itemize, so reconciliation usually applies.
- **Gate 2 (Purchase Orders only) no longer turns Work Order invoices away (ADR-0050).** A WO invoice returns
  before the gates: it is judged by ADR-0050's rules 2 and 3 alone (`api/invoices/_wo_auto_approve.py`, rules in
  the pure `services/work_order_invoice_rules.py`), amounts only, none of the 13 gates, and its reasons are
  `wo_total_mismatch` / `wo_paid_mismatch` / `wo_base_paid_mismatch` with their figures, never
  `not_procurement_order`. PO invoices are untouched.
- **The signature question (ADR-0050 decision 1).** Asked only by the `invoice_with_signature` read
  (`services/extraction/base.INVOICE_WITH_SIGNATURE`): Add Invoice on a GST-off Work Order with a generated invoice
  still Generated (`invoice_autofill._awaits_signed_copy`, the dialog sending `work_order`). It returns
  `authorized_signature` (`signed` / `stamped` / `not_signed`, null when no such box is printed), kept in
  `autofill_all_entities_json` like every entity. Every other read (a PO invoice, an expense bill, a porter PDF) is
  the plain `invoice` read, without the question. Only Add Invoice of a generated invoice's copy uses the answer
  (`work_order_invoice_rules.signature_signed`): signed or stamped, the System approves the copy; not signed, rules 2
  and 3 decide, and while neither matches it stays Pending with `wo_generated_copy_not_signed` first.

## Configuration — `Document AI Settings` singleton (doctype name kept to avoid a rename migration)

| Field | Notes |
|---|---|
| `enabled` | master on/off |
| `provider` | `Gemini` (the future seam) |
| `gemini_model` | default `gemini-3.1-pro-preview` (a `-preview` id; will change at GA) |
| `gemini_thinking_level` | `low`/`medium`/`high` — Gemini 3.x param (NOT the legacy `thinking_budget`) |
| `gemini_media_resolution` | `low`/`medium`/`high` — `high` helps dense invoice tables |
| `gemini_auth_mode` | **`Vertex AI`** (default) or `API Key` |
| `gcp_project_id` / `gcp_location` | Vertex only; `gcp_location` default `asia-south1`. Credentials via **ADC** — **no secret in the DB** |
| `gemini_api_key` | API-Key mode only; encrypted `Password`; dev/test |

**Security:** the production Vertex+ADC path stores **zero secrets in the app DB**. Patch `v3_0.purge_document_ai_credentials` (registered) deleted the old DocAI `tabSingles` rows including the plaintext service-account key.

**Dependency:** `google-genai>=1.55,<1.56` — pinned because 1.56+ raises its google-auth floor to ≥2.48.1, conflicting with Frappe's `google-auth~=2.40.3`. 1.55.x supports the Gemini 3 APIs used (`thinking_level`, `media_resolution`, `vertexai`).

## Gemini call (gemini.py)

`client.models.generate_content(model, contents=[Part.from_bytes(data, mime), PROMPT], config=GenerateContentConfig(response_mime_type="application/json", response_schema=_schema(fields), temperature=0, thinking_config=ThinkingConfig(thinking_level=...), media_resolution=...))`.

Schema is **nullable, no `required`** — a required/non-nullable field makes controlled generation fabricate a value from training data when the field is unclear (defeats the anti-hallucination intent). Prompt instructs ISO dates and JSON `null` (not the string "null") for absent fields.

## What was removed (do not re-introduce)

- `services/document_ai.py` (+ its GCP imports, `extract_with_document_ai`, `resolve_processor_id`, service-account JSON field).
- `google-cloud-documentai` dependency.
- All Document-AI settings fields (processor IDs, location, target-doctype lists, service-account JSON).
- (Earlier) `services/file_extractor.py`, the `File Text Search Index` doctype, the `DocumentSearch` page, and the `File` doc_event — all already gone; the once-referenced `drop_file_text_search_index` patch **never existed**, do not look for it.

## Tests

`services/extraction/test_validation.py` — GSTIN checksum against real sample GSTINs (+ bad-checksum), reconciliation over real triples incl. a TCS case, date formats/future/absent, and the no-fabrication schema guard. Run: `env/bin/python -m unittest nirmaan_stack.services.extraction.test_validation`.

## Follow-up (not done)

Frontend display of the **new** deterministic soft-warnings (bad GSTIN checksum / non-reconciling amount) in the autofill dialogs. The backend already returns them in `validation.gstin_checksum` / `validation.amount_reconciliation`; the dialogs currently render the existing PO/GSTIN-match banners only. The core autofill works unchanged without this (fields populate as before).

## Key files

- `nirmaan_stack/services/extraction/` (package)
- `nirmaan_stack/api/invoice_autofill.py`, `nirmaan_stack/api/payment_autofill.py`
- `nirmaan_stack/api/invoices/_auto_approve.py` (gate 5)
- `nirmaan_stack/nirmaan_stack/doctype/document_ai_settings/`
- `nirmaan_stack/patches/v3_0/purge_document_ai_credentials.py`
