# Coding Standards — Nirmaan Stack

How code is written in this repo, for agents and humans. Each rule sits beside its reason. Jump to the
section for the task in hand:

- [Stack](#stack) — what the app is built on, and the limits on adding to it
- [Where code goes](#where-code-goes) — module map, lifecycle hooks, API modules, naming
- [Module residence (ADR-0010)](#module-residence-adr-0010) — which module owns a concept
- [Writing backend Python](#writing-backend-python) — transactions, endpoints, status transitions, rules about whether money may be paid, uploaded files (reading and deleting), Frappe gotchas, style
- [Writing raw SQL, `set_value` or a bulk write](#writing-raw-sql-set_value-or-a-bulk-write) — the `doc_events` bypass and PostgreSQL gotchas
- [Writing a migration or patch](#writing-a-migration-or-patch)
- [Changing a doctype schema](#changing-a-doctype-schema)
- [Writing frontend TypeScript](#writing-frontend-typescript) — pointer to `frontend/CODING_STANDARDS.md`
- [Writing tests](#writing-tests) — including the known failing tests
- [Don't touch](#dont-touch) — generated and append-only paths, and the sanctioned doctype-JSON exceptions
- [Before committing](#before-committing)
- [Commands](#commands)

Rules that belong to one domain (BoQ, Pricing Module, procurement, payments, …) live in that domain's doc;
root `CLAUDE.md` § Domain docs indexes them. Frontend-only rules (data access, state, forms, tables, effects,
dates, RBAC, F1–F5, vitest) live in [`frontend/CODING_STANDARDS.md`](frontend/CODING_STANDARDS.md). Code
examples (controller methods, error handling, realtime publishing, print formats) live in
`.claude/context/patterns.md`.

---

## Stack

- **Backend:** Frappe v15+, Python 3.10+, PostgreSQL 14.11 (never MariaDB), Redis, Socket.IO
- **Frontend:** React 18, TypeScript 5, Vite 5, React Router v6, `frappe-react-sdk 1.7`
- **UI:** shadcn/ui (primary) + Ant Design 5 (selective), TailwindCSS 3
- **State:** Zustand 5, React Hook Form + Zod, TanStack Table v8
- **Infra:** Firebase 10 (FCM push), GCP Document AI (invoice OCR), Sentry 10

Build within this stack: shadcn/ui + TanStack Table + Zustand + React Hook Form + Zod. A new UI library
needs the owner's ruling first — each one is another styling system and bundle cost the whole app carries.

---

## Where code goes

```
nirmaan_stack/
├── nirmaan_stack/doctype/   # custom doctypes — data models and JSON schemas
├── api/                     # @frappe.whitelist() endpoints (snake_case names)
├── integrations/
│   ├── controllers/         # ALL doc lifecycle hooks — after_insert, on_update, etc.
│   ├── firebase/            # FCM push notification dispatch
│   └── Notifications/       # In-app notification logic
├── services/                # Reusable business logic (document_ai.py, finance.py)
├── tasks/                   # Scheduled jobs: daily item status, 10 AM vendor credit cron
├── www/                     # Serves frontend.html (SPA entry) and boot API
├── patches/                 # DB migrations (append-only)
└── hooks.py                 # App wiring: doc_events, scheduled tasks, fixtures
```

Frontend lives in `frontend/src/`; its layout is in `frontend/CODING_STANDARDS.md` § Where code goes.

**Lifecycle hooks:** always in `integrations/controllers/<doctype>.py`, registered in `hooks.py` `doc_events`.
New doctypes put their controllers there too.
- **Doctype `*.py` files:** `autoname`, a simple `validate`, and `on_doctype_update` for the table's indexes. A
  method that § Sanctioned doctype-JSON exceptions names as the writer or guard of a field also lives here (for
  example `AssetManagement.mark_received`). No lifecycle hook (`on_update`, `after_insert`, `on_trash` and the like)
  and no business rule: those go in `integrations/controllers/` and `services/`. Some older doctype files still
  hold a lifecycle hook; do not copy them.

**API modules:** `snake_case` filenames under `api/<feature>/`, never hyphens (a hyphen cannot appear in the
dotted method path `nirmaan_stack.api.<module>.<method>`).
- Subdirectories under `api/<feature>/` are acceptable for sub-area grouping (e.g. `api/boq/wizard/upload_file.py`).

**File size:** split any file exceeding ~500 lines into focused submodules.

**Child tables vs JSON fields:**
- **Child Tables:** for relational, queryable data (items, payment terms, ledger entries).
- **JSON Fields:** for flexible, UI-driven data (category lists, RFQ metadata).

**Naming:**

| Thing | Convention | Example |
|---|---|---|
| Doctype name | Title Case with spaces | `Procurement Requests` |
| Doctype folder, Python module, API file | snake_case | `procurement_requests.py`, `get_service_requests.py` |
| Python function / API method | snake_case | `get_service_request_details` |
| Python class | PascalCase | `ServiceRequestController` |
| React component file | PascalCase for a new file. An older file keeps its kebab-case or lower-case name until a change renames it on purpose | `ServiceRequestList.tsx` |
| Hook | camelCase with `use` prefix | `useUserData.ts` |
| Utility | camelCase | `formatDate.ts` |
| Constant | UPPER_SNAKE_CASE | `API_ENDPOINTS` |
| Type | PascalCase | `ServiceRequest` |

Use `.tsx` for files containing JSX and `.ts` for files without.

---

## Module residence (ADR-0010)

Before writing backend code, consult the **residence map** in [ADR-0010](docs/adr/0010-module-residence-rules.md):
a concept has **one owning module**, never scattered across call sites. This complements the placement rules
above (folder vs owner):

- **Calculations/decisions the business names** (Benchmark, Loss %, awaiting-approval) → a **pure module** in `services/` (no `frappe.db`, no request ctx) — B1.
- **A JSON / child-table shape** → **one accessor** that parses + types + keys it — B2.
- **`workflow_state` / status** → **one deriver** `f(items, descendants)`, never written ad-hoc across endpoints — B3.
- **Whitelisted endpoints** hold **no business rule**: they load, call the rule, save and publish. A review rule, with no counter — B4.
- **A count/aggregate over many rows** → **the database** (`GROUP BY` / `EXISTS`), never a `get_doc`/row-loop in Python.

First worked proof: the `sidebar_counts` aggregate rewrite + the shared `services/procurement_approval.py`
predicate home. Frontend rules F1–F5 are stated in `frontend/CODING_STANDARDS.md`. Only B1 and B3 are counted by
`scripts/residence_check.py`; the other rules are review rules (ADR-0010 amendment, 2026-11-18).

Before creating a helper for an existing domain concept, consult the domain doc's **`## Residence — concept → owner`**
manifest (e.g. `.claude/context/domain/procurement.md`, `boq-backend.md`); an unassigned owner means ask the owner rather than
pick one ad-hoc. Enforcement: [Before committing](#before-committing).

---

## Writing backend Python

**Transactions:** `frappe.db.commit()` after any DML in whitelisted methods. Call it **before**
`publish_realtime()` to avoid race conditions: a client that reacts to the event must find the write already visible.

**Queuing a background operation:** start work the server finishes later with `services/background_ops.start`, and
let the screen follow it with `useBackgroundOperation` (`frontend/src/hooks/useBackgroundOperation.ts`), never with a
socket listener of its own ([ADR-0047](docs/adr/0047-a-screen-follows-a-background-operation-by-reading-its-status-record.md),
#1654). The module writes the status record only its owner reads, queues the work once the caller's transaction
commits (so the work finds the caller's writes), writes "finished" only after the work's own commit, keeps a finished
file privately for its owner, and refuses a second start of the same kind when `one_per_user` says so. A failure the
user can act on is a `frappe.throw` in the work; its words reach the screen. Residence check Q1 refuses a raw
`frappe.enqueue` (or `enqueue_doc`, or RQ's own `enqueue_call` / `get_queue(...).enqueue`) anywhere else, and L2
refuses a raw `socket.on` / `socket.off`, or a safe listener hook whose event is an operation's
(`background_op:…`, `READ_NOW_EVENT`), outside the shared hook, `frontend/src/lib/frappe.ts` and the tab's global
listeners (`frontend/src/services/socketListeners.ts`). Both freeze the old sites per file, each with
its one-line reason (`scripts/raw-enqueue-suppressions.json`, `frontend/socket-listener-suppressions.json`), so a new
one fails even where another file loses one. A named exception there (a cron job, a doc hook, the statement imports)
still queues so its job finds what it reads committed: where the writes are not yet committed (a doc hook,
`services/action_items/doc_hooks.py`), pass `enqueue_after_commit=True`; where the caller has just run its own
`frappe.db.commit()`, enqueue directly, since `enqueue_after_commit` waits for the next commit and a rollback before
it drops the job while the rows it was meant to process stay saved
(`api/outflow_import/card_import.queue_type_suggestion`, #1673).

**Endpoints:** `@frappe.whitelist()` RPC methods, called from the frontend as
`nirmaan_stack.api.<module>.<method>`. Restrict mutating methods with `methods=["POST"]`, keep them thin
(see B4 above), and raise user-facing errors with `frappe.throw(...)`. Document API endpoints with parameters,
responses, and examples.

**Status transitions:** an endpoint that moves a document from one status to another reads the document again
inside its lock (`frappe.get_doc(..., for_update=True)`, or after a lock that starts a fresh transaction) and
refuses every from-status it does not expect, naming the status it found. A check made before the lock, or no
check at all, lets two concurrent actions undo each other: an edit resets an approval, or an approve settles a
Rejected row. Worked examples: `api/tds/edit_request.py`, `api/tds/approve.py` `WAITING_STATUSES`.

**The server's verdict travels as data:** when the server can overrule a decision the browser made from its own
cached copy, the reply carries that outcome as a structured field the browser acts on (`approve_tds_items`
marks a row `needs_datasheet_choice` and returns the sheet to choose against), not only as error text. The
browser's copy may offer the choice up front, but the reply is what the next step reads.

**Rules about whether money may be paid:** a change that adds or changes a rule on whether a payment or an
expense may be paid (a hold, an *Ineligible* state, a "don't pay this" flag, a bank-file exclusion) enforces it
at every exit point listed in `.claude/context/domain/payees.md` § Ways money leaves: the Mark as Paid buttons,
the Fulfil and Record Payment dialogs, the bank-file export, the Bulk Import settle and create paths, cheque
clearing, and Desk. A rule enforced at some of them still lets money out through the others. The reviewer
checks the diff against that list, and a change that adds a new exit point adds its line there.

**Frappe framework gotchas:**
- **Child-table serialization depth:** `frappe.get_doc` / the REST resource API hydrate child tables one level deep only. A child-of-a-child (grandchild) Table field is NOT returned. When a doctype has a child table that itself has a child table, the grandchild needs an explicit read path (a whitelisted endpoint querying the grandchild doctype directly via `frappe.db.get_all`). Example: BoQ Sheet Draft.work_packages required `get_boq_work_packages` (`api/boq/wizard/update_sheet_draft.py`).
- **Child table filtering:** `frappe.get_all()` filters at the **parent** level — if any child row matches, all rows of that parent are returned. For row-level filtering, use SQL JOINs. See `api/credits/get_credits_list.py`.
- **A JSON field holds an object, never a bare list:** PostgreSQL hands a `json` column back as Python, and Frappe's `get_valid_dict` refuses a list in a non-table field on the next `save()` ("Value for X cannot be a list") -- so a list written once breaks every later save of that document (a Return on an assignment, an Edit of its asset). Wrap it: `{"answers": [...]}` (`api/assets/audits.submit_audit`).
- **JSON field filters:** `frappe.get_all()` cannot use `!=` or `is set` on JSON fields. Use raw SQL: `WHERE json_col IS NOT NULL` with double-quoted table names (`"tabDoctype"`).
- **rename_doc():** Only updates Link fields. Data fields storing document names need manual SQL.
- **Administrator user:** Name is the literal string `"Administrator"`, not an email. Handle explicitly in rename/delete logic (detail: `.claude/context/domain/users.md`).
- **Email ops:** Use `api/users.create_user` and `api/users.reset_password` — these decouple email from the core operation, so a mail failure cannot fail the user write.

**Storing bytes our code holds as a File (cloud storage):** only through `services/stored_files.store_file`,
which hands the bytes to a File doc so that the File writes them to disk once. Never Frappe's legacy
`frappe.utils.file_manager.save_file`: it writes the bytes to disk itself and then inserts a File whose own
`before_insert` writes them again under a suffixed name; `file_url` names only the second copy, so the storage
hook uploads and removes only it, and the first stays on the server's disk with no File row (1,301 orphans from
one Cashbook import, 2026-11-07). `services/test_stored_files_guard` refuses the legacy helper in any module.

**Reading uploaded file bytes (cloud storage):** never construct a local path from `file_url`. The storage
attachment app (`frappe_gcp_attachment`, S3-compatible) uploads in `File.after_insert`, replaces `file_url` with
an `/api/method/...` API URL and deletes the local copy, so a built path finds nothing and
`Frappe File.get_content()`, which reads local disk only, breaks. The same hook calls `frappe.db.commit()` inside
the request, so `store_file()` cannot be rolled back: parse and validate before saving. Two correct shapes:
- **In the request that received the upload:** capture the bytes before `store_file()`, write them to a
  `NamedTemporaryFile`, parse from that, and clean up in a `finally` block
  (`api/snags/file_io.write_bytes_to_tempfile`, `api/outflow_import/upload.py`). Read the werkzeug upload stream
  exactly once; it is consumed on read.
- **In a background worker:** re-fetch from durable storage by URL into a tempfile
  (`api/boq/wizard/sheet_preview._fetch_boq_file_to_tempfile`, used by the BoQ upload worker in
  `api/boq/wizard/upload_file.py`). Hand a worker the URL, never a local path: the web process and the RQ worker
  can run in separate containers with no shared `/tmp`.

**Deleting an uploaded File (cloud storage):** the storage app's `File` `on_trash` hook
(`frappe_gcp_attachment.controller.delete_from_cloud`) deletes the stored object keyed by `content_hash`, so
two File docs for the same PDF share one object, and trashing either through the document layer removes the
bytes the other still serves. Delete through the helper that removes only the File record when another File
shares its hash (`services/stored_files.delete_files`), and call it last, since no rollback restores storage.
The one sanctioned exception is a Project or Non-Project Expense's own Files, deleted with the expense: there
`delete_files` runs from `after_delete` (`integrations/controllers/expense_files.delete_attached_files`, which
must stay the last `after_delete` handler on both expense doctypes), the point at which Frappe's own
`remove_all` would trash them anyway, so it is no earlier than before. It differs from `remove_all` in one way:
it always keeps a Deleted Document row, even when the caller asked for `delete_permanently`. No other doctype
may call it mid-transaction.
The local site points at the production bucket (`nirmaan-attachments-prod`) with cloud deletes switched off:
an upload from local testing stays there for good, so seed test files as fake cloud URLs through the backend
(`api/tds/test_submit._cloud_url`) unless the user agrees to real uploads.

**Python style:** PEP 8. Match the file's indentation — hand-written modules use 4 spaces, Frappe-generated
doctype files use tabs. Group imports: standard library, third-party, Frappe, local application; sort
alphabetically within each group. Give public functions and classes docstrings.

---

## Writing raw SQL, `set_value` or a bulk write

**Raw SQL and `frappe.db.set_value` bypass the document lifecycle — no `doc_events` fire.** `doc.insert()` /
`doc.save()` / `frappe.delete_doc()` run the hooks; `frappe.db.sql("UPDATE ...")`, `frappe.db.set_value(...)` and
bulk DB writes do NOT. The Desk, bulk edit, Data Import and the REST API all go through the document layer, so a
human editing a record is safe -- **it is our own code that skips hooks, and `patches/` plus repair / backfill
scripts are the standing trap**, because they are exactly the code that reaches for raw SQL. Flipping a status or
an amount with `set_value` leaves every field derived from it stale, with no error anywhere and nothing on screen
looking wrong. Two rules:

1. When writing a raw `UPDATE` / `set_value` against a doctype that carries `doc_events`, say so at the call site and either invoke the affected recompute explicitly or state why skipping it is correct -- a `modified` / `modified_by`-only write is the usual safe case (`api/invoices/temp_resolve.py`, `patches/v3_0/backfill_invoice_qty.py`).
2. A derived field must be **recomputed from source, never incremented by a delta**, so that any later ordinary save repairs it exactly and a reconcile pass can always prove it.

A handler's **trigger conditions** are the other half of this: `Procurement Orders.amount_paid` drifted because
its controller only fires on a *status transition*, so re-pointing an already-Paid payment to a different parent
recomputed neither the old nor the new one -- a watched-field set must include the parent link, and must
recompute both sides when it changes.

**PostgreSQL gotchas** (the database is PostgreSQL 14, never MariaDB):
1. **Reserved keyword:** Always quote `"user"` in raw SQL.
2. **`SUBSTRING(x FROM y)` is overloaded, and a bound parameter picks the wrong overload — silently.** With an `INTEGER` it is the positional form; with `TEXT` it is the **POSIX-regex** form. A `%s` parameter arrives typed as text, so `SUBSTRING(col FROM %s)` with `27` is read as the pattern `/27/` — it matches the `27` inside `OFI-26-00271` and returns `27`. Nothing errors, the surrounding predicate just never matches. **Always cast: `SUBSTRING(col FROM %s::integer)`.**
3. JSON-field filters and row-level child-table filters need raw SQL — see the Frappe gotchas above.

---

## Writing a migration or patch

- **`patches/` is append-only migration history:** add a new patch module; never modify an existing file, because
  a site that already ran it will never run the edit.
- A patch is raw-SQL code by nature, so every rule in [Writing raw SQL](#writing-raw-sql-set_value-or-a-bulk-write)
  applies: name the skipped recompute at the call site, recompute derived fields from source.
- A column type change PostgreSQL cannot cast on its own (e.g. varchar → numeric) needs a `[pre_model_sync]`
  patch that casts first, refuses (naming every row) on a value that is not clean rather than coercing junk,
  and re-asserts row count + totals. Worked example: `patches/v3_0/project_inflows_amount_to_currency.py`
  (see the register under [Don't touch](#dont-touch)).

---

## Changing a doctype schema

Doctype JSON (`nirmaan_stack/nirmaan_stack/doctype/*/*.json`) is auto-generated by Frappe: edit it via the Desk
UI or bench tooling. The narrow hand-edits that are sanctioned are listed under [Don't touch](#dont-touch).

**After editing any doctype JSON:** always run `bench --site localhost migrate`. Tests use a separate test
database that auto-migrates, so **passing tests do not guarantee the runtime database has the new column**.
Verify with `frappe.db.has_column("DocType Name", "field_name")` in the bench console after migration.

---

## Writing frontend TypeScript

The frontend's rules — `frappe-react-sdk` data access, SWR keys, Zustand, forms and selects, tables, React
effects, `dd-MMM-yyyy` dates, realtime event naming, role checks, F1–F5, vitest and the build output — are in
[`frontend/CODING_STANDARDS.md`](frontend/CODING_STANDARDS.md). The rules in this file that bind it too: the
[Stack](#stack) limits, [Naming](#where-code-goes), [Don't touch](#dont-touch) and
[Before committing](#before-committing).

---

## Writing tests

- **Framework:** `frappe.tests.utils.FrappeTestCase` (Python unittest subclass) for a test that needs a site or
  the database. A pure module, one that imports no `frappe` when it loads, is tested with plain
  `unittest.TestCase`, so `scripts/devenv/devenv.sh unit <module>` runs it with no site. Some older tests that use
  the database also subclass plain `unittest.TestCase` (for example `api/payments/test_payment_split.py`); they
  stay as they are.
- **Location:** beside the module it tests, in the same package: `api/<feature>/test_<x>.py`,
  `services/<area>/test_<x>.py`. A doctype folder's `test_<name>.py` holds tests of that doctype's controller only.
  A ticket runs the test modules of each changed package (root `CLAUDE.md` § Session workflow, "affected"), so a
  test kept elsewhere can miss the change it guards.
- **Doctype stubs:** Frappe writes an empty `test_<name>.py` into each new doctype folder, and most doctype folders
  still hold only that stub. A doctype with no other test has nothing guarding it.
- **New code:** Pure-Python modules (parsers, services) must have real unit tests with fixture files. No stubs for logic-bearing code. Test both the accepted and the refused path.
- **Test data is invented.** The repo is public: every person, payee, customer, account and id in a fixture or
  test is made up, never cut from a real statement or export. `services/outflow_import/test_statement_fixtures_made_up`
  checks the name and id columns of the statement fixtures; free text (narrations, remarks) is the review's to read.
- **Bug fixes:** every fix comes with a test that fails without it. Run it both ways: revert the fix and see the
  test fail for the bug's reason, then restore the fix and see it pass.
- **Changing an existing test:** editing an existing assertion so a change passes is a red flag, because the old
  test may guard a real workflow. Change it only when the required behaviour itself changed, and say so in the
  commit message.
- **Repeatable:** a test's result never depends on a random value, on the order tests run, or on records another
  test left. A random suffix that only keeps a name unique (`frappe.generate_hash`) is fine. Logic that reads
  today's date runs with Frappe's clock stopped by patching `now_datetime`, as `api/payees/test_paid_to.py`
  (`_site_clock_at`) does. Not `self.freeze_time(...)`: it needs freezegun, which the dev bench does not install
  (#1607); `scripts/residence_check.py` rule T2 refuses it.
- **Data patches:** run a patch on a copy of the dev DB, never only on an empty test DB: an empty table migrates
  cleanly even when the patch is wrong. Run it twice; a patch must be safe to re-run.
- **Frontend tests** (vitest, node-only, run with `yarn typecheck` by the Frontend CI job; Cypress): `frontend/CODING_STANDARDS.md` § Writing a test.
- **Running:** use the bench runner, in-container; the exact invocation and the `python -m unittest` import
  failure are in root `CLAUDE.md` § Commands.
- **Known failing tests:** these fail on `master` for a reason unrelated to recent work. A red run that shows
  only these is not caused by your change. Remove an entry once its issue fixes it.
  None listed now.
- **A test that asserts the live rate-master catalogue after a load** first calls
  `skip_unless_live_hvac_at_least(self, <the newest load it reads>)` from `api/boq/test_live_catalogue_version.py`
  (#1785), so an env whose data predates that load skips it and names both versions instead of failing.

**A test removes every record it creates, and its clean-up must survive a poisoned transaction:** these suites
run against the live site database, so a stranded row is permanent dev data. The trap is not a missing
`tearDownClass` — it is that **a DB-level error aborts the PostgreSQL transaction** ("current transaction is
aborted, commands ignored until end of transaction block") and **`FrappeTestCase` has no per-test rollback**: its
only one is `addClassCleanup(_rollback_db)`, which runs *after* `tearDownClass`. So a purge written as one
unguarded block raises on its first delete and strands every record after it — **silently, while the run still
reports OK**. Correct shape: **roll back first**, then delete each scope inside its own `try`/`except`, commit per
scope, and report any failure rather than swallow it; a test that provokes a unique/PK violation on purpose also
wraps it in a `frappe.db.savepoint`. **Exception:** when the code under test itself calls `frappe.db.rollback()`
on the path a test provokes (the outflow-import Link refusals do, to read a holder committed after the request
began), a savepoint cannot survive it. The test commits its fixtures before the call, asserts the refusal, and
cleans up after each test with the suite's purge helper. Any other test that provokes a unique violation still
uses a savepoint. One purge helper per suite family, imported rather than copied — two copies
either side of a shared database can disagree about whether a scope was cleaned. Reference implementation:
`_purge_test_disciplines` in `api/boq/test_rate_master.py`, imported by `test_spec_reader.py`.

**A sweep over live records must not depend on residue being absent:** a test that asserts a property of *every*
live row — `test_27_live_configs_all_validate` validates every `active=1` config with no discipline filter, which
is the right scope — also reads whatever another test left behind, and then fails for a reason that has nothing
to do with the code and reproduces at every commit. **Do not narrow the sweep to dodge it** (that is the assertion
the sweep exists to make). Fix it at the source: a test that deliberately writes an invalid record removes it the
moment it ends (`addCleanup`), so it can never outlive its own test method.

**Single-doctype state:** a test that mutates a field on a Single doctype must capture the site's original value
and restore **that** — never a hardcoded restore constant. These suites run against the live localhost site, so a
hardcoded restore rewrites the owner's real setting whenever it differs. The failure is silent because
`frappe.db.set_single_value` bypasses the doc lifecycle and writes **no `Version` row**: a `track_changes` audit
cannot see it, so the setting appears to change by itself. Correct pattern: `test_ai_settings.py` (capture +
`addCleanup`) or a `setUpClass` capture restored in `tearDownClass`.

**A test on each side of a boundary is not a test of the boundary:** when a value crosses a seam (a service result
stored by a run and read by the frontend; a capture log beside a stored result), the producer's pin and the
consumer's pin can both be green while the join is broken -- the producer asserts what it returned, the consumer
asserts what it does with a hand-built input, and nothing asserts the value arrives. Only the rendered screen, or
a read of the stored artefact, tests the join; a slice that adds a cross-seam value is not done until one of those
has been observed.

**After editing doctype JSON**, migrate before trusting a green run — see [Changing a doctype schema](#changing-a-doctype-schema).

### Projects row fixture pattern

Tests that need a Projects row in `setUpClass` must satisfy the legacy `Projects.after_insert` hook (`generate_pwm` in `doctype/project_work_milestones/project_work_milestones.py`). The hook requires `project_start_date` + `project_end_date` in `"YYYY-MM-DD HH:MM:SS"` format and `project_scopes` as a dict with a `"scopes"` key.

Working pattern:

```python
@classmethod
def setUpClass(cls):
    super().setUpClass()
    cls.test_project = frappe.new_doc("Projects")
    cls.test_project.project_name = f"TEST_<feature>_{frappe.generate_hash(length=6)}"
    cls.test_project.project_start_date = frappe.utils.now()[:19]
    cls.test_project.project_end_date = frappe.utils.add_to_date(frappe.utils.now()[:19], years=1)[:19]
    cls.test_project.project_scopes = {"scopes": []}
    cls.test_project.insert(ignore_permissions=True)
    frappe.db.commit()

@classmethod
def tearDownClass(cls):
    # Delete child rows (BOQs etc.) first, then the project
    frappe.delete_doc("Projects", cls.test_project.name, force=True, ignore_permissions=True)
    frappe.db.commit()
    super().tearDownClass()
```

Why `[:19]` truncation: `frappe.utils.now()` returns microsecond-precision strings (e.g. `"2026-05-29 12:30:45.581159"`); `generate_pwm` calls `strptime(..., "%Y-%m-%d %H:%M:%S")` which rejects them. `add_to_date` return values need the same truncation. Empty `{"scopes": []}` makes `generate_pwm` run but produce zero milestones — correct for test isolation.

---

## Don't touch

Never hand-edit these paths; change the source or use the tool named:

| Path | Reason |
|---|---|
| `nirmaan_stack/nirmaan_stack/doctype/*/*.json` | Auto-generated by Frappe — edit via Desk UI or bench tooling only |
| `patches/` | Append-only migration history — never modify existing files |
| `www/frontend.html` | Auto-generated SPA shell |
| `frontend/src/components/ui/` | The shadcn/ui generated components here are updated via the shadcn CLI, never by hand. A file is generated when it is named after a shadcn registry component, so `npx shadcn@latest add <name>` writes it: `button.tsx`, `dialog.tsx`, `sidebar.tsx`, `toast.tsx` with `toaster.tsx` and `use-toast.ts`, and `radiogroup.tsx` (the registry's `radio-group`). Every other file here is a hand-written shared component and is edited by hand, whatever it imports: `wizard-steps.tsx`, `draft-indicator.tsx`, `segmented-control.tsx`, `vendor-hold-banner.tsx`, `simple-table.tsx`, `theme-provider.tsx` |
| `frontend/src/types/doctypes/` | Generated from the DocType JSON (ADR-0049) — run `python3 scripts/generate_doctype_types.py` after a DocType change; CI fails when it is stale |
| `nirmaan_stack/public/` | Compiled frontend assets — edit source in `frontend/src/` instead |
| `services/file_extractor.py` | Intentionally deleted — do not recreate (nor the `DocumentSearch` page) |

### Sanctioned doctype-JSON exceptions

Older as-built records cite this register as root `CLAUDE.md` § Don't Touch; it lives here now.

Each exception below is a deliberate, reviewed, committed edit followed by `bench --site localhost migrate`,
isolated to the minimum field diff and recorded here.

**`fieldtype` change**, when a schema constraint must be corrected (e.g. `source_file_url` Data->Small Text; `description` Data->Text on BOTH `Project Expenses` and `Non Project Expenses` — all four expense dialogs already rendered a `<Textarea>` against a `varchar(140)` column, so a >140-char description hard-failed the save with Frappe's `CharacterLengthExceededError`; `Project Payments.utr`, `Project Inflows.utr`, `Project Expenses.payment_ref`, `Non Project Expenses.payment_ref` and `Outflow Import Row.settlement_reference` Data->Text, #1254 — a bank-statement import stores the full ICICI narration as the reference, which outgrows 140 chars; screens render these through `components/common/TruncatedText`; `Project Inflows.amount` Data->Currency, #1255 — PostgreSQL cannot cast varchar->numeric without `USING` and Frappe's model sync emits none, so a plain migrate crashes: the `[pre_model_sync]` patch `patches/v3_0/project_inflows_amount_to_currency.py` casts it first, REFUSES (naming every row) on any value that is not a clean number rather than coercing junk to 0, and re-asserts row count + exact SUM; `Outflow Row Match.target_name` Dynamic Link->Data, ADR-0022 Amendment G — a Reversed match record must never block deleting the record it names, and Frappe's delete check cannot tell Reversed from live; both types are varchar, so no cast, and live ones are refused by the targets' own `on_trash`; a rename no longer follows a Data field, so `integrations/controllers/settled_targets.after_rename` carries the match records along). Any such change must be isolated to the minimum field diff and explicitly noted here. Also used for `Asset History.assigned_to` + `done_by` Link->Data (owner 2026-10-12): Frappe's delete check counts child-table links, so a Link in the append-only history blocked deleting anyone who ever held an asset or took an asset action; both are varchar(140) either way, so no column changes. A rename no longer follows them on its own: `services/asset_history.rename_person`, called from `api/users.rename_user_email`, moves them. Also used for five pasted-link fields Data->Small Text (#1680): `Design Tracker Task Child Table.file_link`, `Project Drive Link Child Table.drive_link`, `Customer PO Child Table.customer_po_link`, `Commission Report Task Child Table.file_link` and `Project Billing.bill_document_link`, through a DocType save in developer mode; a Drive link with its sharing parameters outgrows 140 characters, and stored values were found cut. varchar -> text needs no cast, no index or join reads them, and `test_url_fields` now guards them.

**The same exception covers a field's `description` text, on the same terms** (minimum diff, reviewed, committed, a migrate run afterwards) — owner-ratified, and not to be narrowed back to `fieldtype`-only by a later reader who reads the widening as drift. A description is what the next implementer reads before touching the field, so a stale one is a defect in the same class as a wrong `fieldtype` — and correcting it changes no column at all, which is exactly what makes it safe. Such a diff must stay description-only, verified by comparing the doctype JSON structurally with `description` stripped: identical field lists, identical everything else. Used on `Service Requests.amount_due` (#1451), to name the TDS withheld from the vendor that it takes off, and on `Service Requests.total_tds` + `amount_due` again (#1509, ADR-0034 Amendment A), once Amount Paid came to hold that tax.

**A doctype's `track_changes` flag may be turned ON the same way** (that one key, reviewed, committed, migrate afterwards) when an audit needs Version rows. Used on `Outflow Row Match`, so a reversed match record keeps its own history beside the payment it reverted. It adds no column. A save that must leave the Version row passes `ignore_version=False` explicitly: Frappe defaults it to `frappe.flags.in_test`, so without it the audit goes untested.

**A field the system alone writes may be made `read_only` the same way** (that one key, through a DocType save in developer mode, never a hand-edit; reviewed, committed, migrate afterwards). It adds no column and only takes the input off the Desk form: `set_value`, raw SQL and a server-side `doc.save()` still write the field. Used on `Procurement Orders.amount_paid` and `Service Requests.amount_paid` (#1454, ADR-0034; `amount_due` on both was already read-only), so nobody types Amount Paid by hand: its one writer is `services/amount_paid.write_amount_paid`. Pinned by `services/test_amount_paid_read_only`, which also proves the system writers still write. Also used on `Service Requests.is_finalized` + `total_amount` (#1539, spec #1528): the flag moves only through `api/sr_finalize` (Finalize / Revert Finalization, which set `flags.finalize_action`; the lifecycle guard refuses any other save that changes it), and the total only through `ServiceRequests.calculate_total_amount` (`set_value`); a Finalized WO's save that changes the total is refused too. Pinned by `doctype/service_requests/test_finalized_work_order`. Also used on `Project Payments.tds` (spec #1528 review, story 53), the legacy TDS box: a PO payment's tax counts from its deduction record, and a filled box marks the payment as stored gross, so a hand edit would change PO tax counting; its one writer now is the by-hand patch `v3_0.net_po_payments_with_tds`, which clears it. Pinned by `services/test_amount_paid_read_only`.

**A field's `reqd` may be turned OFF the same way, when the owner rules it** (`reqd` plus, where only some rows still need the field, a `mandatory_depends_on`, through a DocType save in developer mode; reviewed, committed, migrate afterwards). It changes no column: Frappe columns are nullable either way. Frappe v15 checks `mandatory_depends_on` only on the Desk form, so the server rule that still requires the field for the other rows must live in code. Used on `Cheques.cheque_date` (owner 2026-11-30): a Security Deposit cheque may have no Cheque/Payment Date, and a Payment cheque still needs one, required by `services/cheques/rules.header_problem` and pinned by `services/cheques/test_rules`.

**A single new field may be ADDED the same way, when the owner rules it** (one field entry + its `field_order` line, reviewed, committed, migrate afterwards). Each use is its own bullet below, one field or field group per bullet. Record a new use as a new bullet of its own, and keep existing bullets as they are, so two features never edit the same line.

- `Outflow Import Row.skip_kind` (a read-only Select): its options are pinned to `services/outflow_import/skip_kinds.SKIP_KINDS` by test, so the JSON and the code cannot drift.
- `Project Payments.mode_of_payment` (Select Online/Cheque) + `cheque_no` + `cheque_date`: three fields for one ruling, the mode read through `services/cheque_payments.is_cheque`. `mode_of_payment` was added `set_only_once`; spec #1407 dropped that flag (a Frappe-tooling save, not a hand-edit), because a payment changes mode through a Cheque: a Cheque save puts an Online payment on a Cheque, and the report's Edit takes it back off (Convert to Cheque and Switch to Online were removed by #1487). What guards the mode now is `services/cheques/payment_mode.validate_mode_change`, called from the Project Payments `validate` on every save (rule in `services/cheques/payment_rules.mode_change_problem`): Online -> Cheque only in the save that sets the `cheque` link, Cheque -> Online only once that Cheque is Cancelled, when the payment is on no Cheque, or when its line has come off that Cheque (the report's Edit takes it off an Issued Cheque, #1418). Spec #1407 also added `Project Payments.cheque` (read-only Link to Cheques) through the same tooling: the Cheque the payment is on, written only by the cheques service (`services/cheques/writer.link_payments`, and `writer.take_payment_off`, which clears it, for the report's Edit).
- Spec #1477 (#1478, ADR-0035) added `Cheques.cheque_type` (required Select Payment / Security Deposit, default Payment) + `issue_date` + `clearance_date` (read-only Date) + `cleared_by` (read-only Select By hand / Bank import) + `bank_line` (read-only Link to Outflow Import Row) + `old_type` (read-only Check), and the `Pending` option first in `Cheques.status`, through a DocType save in developer mode: six fields for one ruling, written only by the cheques service (`services/cheques/`); the Select options are pinned to `services/cheques/rules.CHEQUE_TYPES`, `CLEARED_BY` and `CHEQUE_STATUSES` by test, and `old_type` is set only by the patch `v3_0.cheque_types_pending_and_dates`. The `Cheques.status` default was moved from Issued to Pending the same way (a DocType save in developer mode, the one key): a new Payment cheque waits for its payments' approval, and a Security Deposit cheque sets Issued itself (`writer.add_deposit_cheque`); pinned by `services/cheques/test_rules`.
- Spec #1477 (#1486) added the option `Secured PO/WO` to `Cheque Line.line_type` (an options-only change, no column) through the same DocType save: a Security Deposit cheque's record-only line naming a PO or Work Order it secures, no payment and no amount, the only kind a deposit takes and a kind no other cheque takes (`services/cheques/rules.line_kind_problem`, run by the `validate` controller); pinned to `rules.LINE_TYPES` by test.
- Spec #1514 (#1515, ADR-0035 Amendment A) renamed the `Pending` option and default to `Approval Pending` the same way (options and default only, no column; the value is `rules.PENDING`), and the patch `v3_0.cheque_status_approval_pending` moved the stored statuses and their history rows. The same spec (#1520) relabelled `cheque_date` "Cheque/Payment Date" the same way (the paper date until the bank import clears a Payment cheque, then the day the bank paid; written there by `services/cheques/status.clear`), updated the `cheque_date` and `cleared_by` descriptions, and made `Cheques.clearance_date` a hidden field that no code writes or shows: it stays only because the patch `v3_0.cheque_types_pending_and_dates` selects it, so a site that first gets Cheques from this JSON would fail that patch without it (pinned by `services/cheques/test_rules`); the patch `v3_0.cheque_date_from_clearance_date` copied each Cleared cheque's clearance date into `cheque_date`.
- `Vendors.gst_hold` (a Check, ADR-0028): written by `tasks/vendor_gst_hold`, `api/vendor/gst_hold`, and by hand (editable; no backend role guard — access is controlled by which UI gets the control, owner ruling).
- `Project Payments.on_hold` (a Check): a FLAG, never a status, so no status-keyed figure moves; unlike `gst_hold` it IS role-guarded server-side — `services/payment_hold.validate_hold` refuses both a flag change outside `PAYMENT_SETTLE_PROFILES` and any save that moves a held payment out of `Approved`.
- `Vendor Invoices.invoice_base_amount` + `invoice_gst_amount` + `autofill_extracted_base_amount` + `autofill_extracted_gst_amount` (Currency, ADR-0030): deliberately NOT `reqd` (an older invoice stays approvable) — `update_invoice_data` requires the split on create, rules in `services/invoice_amounts`; Currency reads back 0 when unset, so 0 / 0 means never entered.
- `Project Payments.is_gst_payment` (a Check, `set_only_once`, ADR-0030): a GST payment is never taxed — `payment_tds.is_deductible` refuses it (every withholding route asks that first) and `payment_split.split_payment` copies it onto the leftover.
- `Service Requests.gst_invoiced` (read-only Currency, ADR-0030): a derived cache — SUM(`invoice_gst_amount`) over Approved invoices, recomputed from source in `_item_billing_sync.recompute_document_amount_invoiced` beside `amount_invoiced`, with `invoice_gst_amount` a watched field of the Vendor Invoices doc event.
- `Internal Transfer.proof` (read-only Attach, spec #1753, #1762), through a DocType save in developer mode: the bill a Move to Internal Transfer keeps as the transfer's proof. Its one writer is `api/outflow_import/rectify_transfer.move_to_internal_transfer` (`set_value` after the insert: the record refuses every save after insert), which also moves the bill's `File` onto the record.
- `BoQ Rate Master Item.item_notes` (Small Text, CAT-3, owner 2026-11-26 00:18), through a DocType save in developer mode: a fact about one catalogue row, shown on Rate Master and where the row prices. Its one writer is `api/boq/rate_master.save_rate_master_item_note` (Admin-only, gate first; audited in place, no supersede, no recompute); the loader, the exporter and the CSV round trip carry it. Left out of the catalogue stamp and the pricing step's served-catalogue version (`pricing_step._version_canon`), so a note edit moves no stamp and no price. No index.
- `Outflow Import Batch.repeats_not_saved` (read-only Int, ADR-0031): the count of exact repeats an upload left out — written ONCE at staging and never recomputed, because the rows it counts were never saved (the one other writer is the one-time patch `v3_0.delete_stored_exact_repeats`, which ADDS the count of the stored repeats it deletes).
- `Expense Bill.supplier_name` + `supplier_gstin` (Data) + `invoice_base_amount` + `invoice_gst_amount` (Currency), and the read-only `read_supplier_name` + `read_supplier_gstin` (Data) + `read_base_amount` + `read_gst_amount` (Currency) (spec #1812, #1814, owner 2026-12-03), through a DocType save in developer mode: what the bill holds beside its total, named as on Vendor Invoices (ADR-0045), and what the reader read. Every write of the bill's own four goes through `services/expense_bills/bill_details` (a person's values: `require_details` + `put_details`; the reader's: `fill_from_reading`, Matched and undecided only, where empty); the `read_*` four only through `reading.read_fields`. A Currency column holds 0, never NULL, so the base and GST are kept together or not at all, both 0 meaning not given (as on a Vendor Invoice, ADR-0030).
- `Expense Bill.vendor` (read-only Link to `Vendors`, indexed; spec #1812, #1819, owner 2026-12-03), through a DocType save in developer mode: the Vendor that holds the bill's supplier GSTIN, of any type. Found or created only by `services/vendor_by_gstin` (`resolve_vendor`, set with `put_vendor`); the bill reader sets it on a bill with none (`reading._link_vendor`). An Expense Vendor is created only from a trusted GSTIN (ADR-0056).
- `Project Expenses.vendor_from_bill` (read-only Check, default 0; spec #1812, #1823, owner 2026-12-03), through a DocType save in developer mode: set when a paid Project Expense's vendor came from its Expense bill, not from a person. Written only by `services/expense_bills/expense_vendor` (raw: `take_bill_vendor` from `put_vendor`, `take_vendor_on_paid` from the Project Expenses `on_update` when a save makes the Expense paid, `drop_bill_vendor` on a rejected or replaced bill; `release_bill_vendor` clears it on a save that changes the vendor).
- `Porter Invoice.vendor` (read-only Link to `Vendors`, indexed; spec #1812, #1822, owner 2026-12-03), through a DocType save in developer mode: the Vendor that holds the invoice's Porter GSTIN, of any type. Its one writer is `api/outflow_import/porter_validation.link_porter_vendor`, run by the Porter invoice check (each attempt) and once by the patch `v3_0.link_porter_invoice_vendors` for invoices checked before it, through `services/vendor_by_gstin.resolve_vendor` with the statement's GSTIN as trusted, so an Expense Vendor named after the statement's billing entity is created when none holds it. One Vendor per Porter GSTIN.
- `Outflow Import Batch.lines_before_cutoff` (read-only Int, #1707, spec #1711): how many lines of a Cashbook statement are dated before 1 Apr 2026 (`services/outflow_import/cashbook_cutoff`) and were left out, not saved. Added through a DocType save in developer mode. Written ONCE, at confirm, by its one writer `api/outflow_import/cashbook.py` (`_stage`, from `CashbookPlan.before_cutoff`), and never recomputed, because the rows it counts do not exist; blank (0) on every other batch. Read only by the import history (`api/outflow_import/review.py`, which turns it into `before_cutoff_note`).
- #1628 (owner, 2026-11-19) removed 8 options from `Outflow Import Row.skip_kind` (options only, no column): the kinds in `skip_kinds.RETIRED_SKIP_KINDS`, whose lines are Internal Transfers since spec #1619. Saved through a DocType save in developer mode on the task env, and committed as the one `options` line, because that save also reformatted unrelated keys. Stored values are untouched; production holds none of the 8.
- `Project Snag.attachment` (Attach) + `location` (Small Text): the snag's ONE photo and where it was taken (owner 2026-10-08) — Completed needs the photo, ruled in `services/snag_photo.photo_rule_violation` and enforced by the `before_save` controller (a bulk Completed skips a snag without one); `location` holds the DPR `CameraCapture` string and is cleared with the photo.
- `Vendor Refunds.status` (a required Select: Reconciliation Pending / Received / Cancelled, #1398, ADR-0032): its options are pinned to `services/vendor_refunds.REFUND_STATUSES` by test; no JSON default, so a creator that sets nothing gets Frappe's first option, Reconciliation Pending, which lowers no paid amount. Rows from before it were set Received by the patch `v3_0.set_vendor_refunds_received`.
- `PO Adjustment Items.vendor_refund` (a read-only Link to Vendor Refunds, #1399, ADR-0032): the Received refund a `Vendor Refund` ledger entry stands for; written only by the refund sync step `api/po_adjustments/refund_links.sync_po_refund_links`, which recomputes those entries from source, and such an entry creates no Project Payment and no payment term.
- `Non Project Expenses.gst_amount` (read-only Currency, spec #1613, ADR-0043, owner 2026-11-05): an Office Rent bill's 18% GST (bill − bill ÷ 1.18). Its one writer is `services/expense_tds.withhold_expense_tds`, in the same `db_set` that cuts the amount, once, at approval; `guard_withheld_amount` refuses any later change of it with the amount. 0 on every other expense, on rents split before it, and on import-made rows; no patch backfills it.
- `Vendor Refunds.waiting_created_by` (read-only Link User, #1400, ADR-0032): who recorded a waiting refund from Adjust Payments, set once by `api/vendor_refunds/waiting_refunds.record_waiting_refund`; while the refund waits only that user or an Accountant may change its amount or PO (`services/vendor_refunds.money_edit_problem`, enforced on every save by the `validate` controller).
- `Vendor Refunds.no_bank_line` (read-only Check) + `no_bank_line_by` (read-only Link User) + `no_bank_line_at` (read-only Datetime) + `no_bank_line_reason` (read-only Small Text), #1403, ADR-0032: four fields for one ruling, "Received with no bank line". All four are set by `services/vendor_refunds.no_bank_line_values` (the Admin endpoint `api/vendor_refunds/waiting_refunds.mark_received_without_bank_line`, and the #1404 migration); the Bulk Import match clears only `no_bank_line` and Unreconcile sets it back, so the flag is exactly "Received, no bank line matched yet" (the "No bank proof" badge) and by/at/reason stay as history. Pinned by `services/test_waiting_refund_exits`.
- `Outflow Import Row.suggested_refunds` (read-only JSON, #1402, ADR-0032): the waiting Vendor Refund(s) the match run suggests a bank credit line is, `{vendor, basis, refunds: [names]}` — a group, which `suggested_doctype` / `suggested_name` cannot hold, and kept off that pair because bulk confirm reads it. Written on every run (blank when none) by `review._persist_row_outcome` from the pure rule `services/outflow_import/refund_suggestion.suggest_waiting_refunds`; read back only through `api/outflow_import/refund_suggestions.shown_suggestions`, which drops it once a refund has stopped waiting.
- `Payment TDS Deduction.borne_by` (read-only Select Vendor/Company, default Vendor, #1451; owner ruling 2026-10-16, overriding 2026-09-17 'no new field'): who bears one deduction's tax, set once at creation by `services/payment_tds.record_deduction` / `write_deduction` from the category rule (`is_company_borne`) and never rewritten; every reader (a WO's Amount Paid via `payment_tds.borne_tds_by_order_sql`, the mismatch judge, `restate_deduction_on_amount_change`, the request caps, the WO page's Amount Paid hover) reads it instead of the categories. Rows from before it were set by the patch `v3_0.backfill_payment_tds_borne_by`. Its options are pinned to `payment_tds.BORNE_BY_VENDOR` / `BORNE_BY_COMPANY` by test. Pinned by `services/test_tds_borne_by`.
- `Vendors.payee` (a Link to `Payee`, spec #1420, ADR-0033): the Payee a vendor is paid into; every rule about it lives in the Payee module, `services/payees/` (`.claude/context/domain/payees.md`). No other record links to a Payee, and a Payee has no status field.
- `pay_to_account_name`, `pay_to_account_number`, `pay_to_ifsc`, `pay_to_bank_name`, `pay_to_bank_branch` (read-only Data) on `Expense Request`, `Project Expenses` and `Non Project Expenses` (#1436) and `Project Payments` (#1437), ADR-0033 decision 9, the spec's ruling: twenty fields for one ruling, a record's own pay-to account, a copy of a Payee's account written only through `services/payees/pay_to` (`copy_payee_account`, `copy_pay_to`, and the save hooks' `fill_from_vendor` and `fill_payment_from_vendor`); nothing links back to the Payee. A `Project Payments` copy is taken on insert (a split remainder carries its parent's) and replaced only by the vendor-account switch (`take_vendor_accounts`, ADR-0033 decision 9), never by hand.
- `Expense Type.payee_rule` (a Select, *Who gets paid*: Required / Optional / Not asked, default Not asked, #1429, ADR-0033): its options are pinned to `services/payees/expense_rules.PAYEE_RULES` by test. (`Expense Type` is not a fixture since 2026-11-02; a new site's types come from `services/expense_types_seed.json`.)
- `Asset Management.received` + `received_on` + `returned` + `returned_on` (read-only Check/Date pairs, owner 2026-10-13): never typed — `received` is ticked by `AssetManagement.mark_received` when a declaration arrives (signed or uploaded), `returned` by `api/assets/returns.request_return` (the holder) and cleared by `reject_return`; approving a return is the normal Unassign, which deletes the row, so the dates live on in Asset History. The same ruling added two options to `Asset History.event` (`Return Requested`, `Return Rejected`) — an options-only change, no column.
- The monthly asset audit (owner 2026-10-14, no new doctype): `Asset Category.audit_required` (a Check, default 0 — switched only by Admin (owner 2026-10-14; the Categories tab shows the column to Admin alone), guarded in `AssetCategory.validate` on a change and on a new category created with it on; ticking it opens the month's audits through the `asset_category.on_update` hook) and `Asset Management.audit_status` + `audit_month` + `last_audit_on` + `audit_proof` + `audit_overdue_since` (read-only; `audit_overdue_since` = first month of an unbroken run of misses, cleared when an audit is sent; `audit_month` is Data `MM/YYYY`: compared for equality, or as a date through `to_date(audit_month, 'MM/YYYY')`, never in text order) — written only by `services/asset_audit_open` (`open_due_audits`, the one rule for which assignments owe an audit, and `roll_missed_audits`) and `api/assets/audits.submit_audit`, and shown in an "Audit" column to the right of the details on the form (`audit_column`, a Column Break, layout only; owner 2026-10-14, moved beside the details 2026-10-15). The same ruling added `Audit Requested` / `Audit Fulfilled` / `Audit Missed` (the 7th records a month left unsent, then moves the open audit to the new month -- `services/asset_audit_open.roll_missed_audits`; the 28th opens next month's for those up to date) to `Asset History.event` and relabelled its `declaration` Attach "File" (label only, no column): an Audit Fulfilled row keeps the audit photo there, and the event says which file it is.
- Asset returns removed (owner 2026-10-26): the `Return Requested` / `Return Rejected` options were taken off `Asset History.event` through the same DocType save (options only, no column); the post-model-sync patch `v3_0.remove_asset_returns` deletes those rows. `Asset Management.returned` + `returned_on` stay as unused columns; nothing writes or reads them.
- `Asset Management.audit_answers` + `Asset History.audit_answers` (read-only JSON, owner 2026-10-15, one ruling): an audit's questions and the holder's answers -- the latest audit's on the assignment (replaced each month, gone on unassign), every month's on its Audit Fulfilled row -- each answer keeping the question and choice text as asked, so rewording a question never changes an old audit. Stored as `{"answers": [...]}`, never a bare list (see the JSON-field gotcha under Writing backend Python). Written only by `api/assets/audits.submit_audit` after `services/asset_audit.clean_answers` checks their shape; the questions live in the dialog only, `frontend/src/utils/assetAuditQuestions.ts` (one fixed set per category type, no doctype, owner 2026-10-15), and each answer arrives with its question text.
- Lost/Damaged (owner 2026-10-31, one ruling, no new doctype): `Asset Master.lost_damaged` (a read-only Check, default 0) and the `Asset Lost/Damaged` / `Asset Found/Repaired` options on `Asset History.event` (options only, no column), added through a DocType save on localhost. The flag is written only by `api/assets/lost_damaged.py` (Admin / HR; marking also ends the holder's assignment and writes the history row), and `AssetMaster.keep_lost_damaged_unchanged` refuses it changing on any save. Existing rows start at 0, so no patch.
- `Outflow Import Row.porter_invoice` (read-only Link, indexed) + `porter_line` (read-only JSON) + `placement_reason` (read-only Data) + `placement_strength` (read-only Select Strong/Check), spec #1442 / ADR-0032 (#1443): written only by the Porter Statement upload (`api/outflow_import/porter_upload.stage`), blank on every other source; `porter_line` is read only through `services/outflow_import/porter.statement_line`. The same slice added the `Porter Statement` option to `Outflow Import Batch.source` and `Porter order cancelled` to `Outflow Import Row.skip_kind` (both pinned by test), and created the new `Porter Invoice` doctype through `bench execute` (DocType insert in developer mode).
- `Project Expenses.porter_order` + `Non Project Expenses.porter_order` (read-only Link, indexed), spec #1442 / ADR-0032 (#1445): written only by the Porter Create job (`api/outflow_import/porter_create.py`), blank on every other expense; the same slice added the `porter statement` option to `Outflow Row Match.match_basis` (= `services/outflow_import/porter.MATCH_BASIS`, asserted by `test_porter_create`) and created the new `Porter Order` doctype the same way as `Porter Invoice` (DocType insert in developer mode).
- `Porter Invoice.validation_warnings` (read-only JSON, spec #1554 / #1559, a DocType save in developer mode): the figures the PDF read differently that do not fail the invoice (GSTINs, tax, invoice number), as `{"warnings": [...]}`, NULL when none; written only with the verdict by `api/outflow_import/porter_validation._move` from `services/outflow_import/porter_verdict.stored_warnings`.
- Spec #1477 (#1485, ADR-0035) added the `cheque number` option to `Outflow Row Match.match_basis` the same way (a DocType save in developer mode; options only, no column): the basis of a payment a bank-statement cheque line settled by clearing its Payment cheque, = `services/cheques/bank_import_rules.BANK_MATCH_BASIS`, pinned by `services/cheques/test_rules`.
- Spec #1494 (#1498) added `Expense Request.approved_on_submit` (read-only Check, "Approved on submit (no review)") the same way, set only by `api/expense_requests/convert.approve_request` (from `create`) for a raiser who records without review, and created the new single `Expense Settings` (its `records_without_review` table reuses the `Expense Type Role` child) through `bench execute` (DocType insert in developer mode). Pinned by `api/expense_requests/test_records_without_review`.
- Spec #1494 added `Expense Type.confirmed_as_request` (Check, "Confirmed as Expense Request", default 0; owner 2026-10-20) the same way: a label only that gates nothing, changed by Admin alone (`ExpenseType.validate` refuses anyone else, on every path). Pinned by `api/expense_requests/test_confirmed_marker`.
- Spec #1522 (#1523, 10% TDS on Office Rent) added `Payment TDS Deduction.non_project_expense` (Link to Non Project Expenses, UNIQUE) + `tds_section` (read-only Select 194C / 194-I, default 194C) + `deductee_name` + `deductee_pan` (read-only Data) through a DocType save in developer mode, and in the same save took `reqd` off `project_payment` (the one key; its unique index stays): four fields and one flag for one ruling, one tax record for both a Work Order payment and an Office Rent expense. A row names exactly one of the two links, refused otherwise on every save by the `validate` controller (rule `services/payment_tds.deduction_link_problem`); every Work Order / vendor / project reader joins through `project_payment`, so an expense row reaches none of them (`.claude/context/domain/payment-tds.md`). The section options are pinned to `payment_tds.TDS_SECTIONS` by `services/test_tds_record_shape`; rows from before it were set 194C by the patch `v3_0.backfill_payment_tds_section`. Pinned by `services/test_tds_expense_records`.
- Spec #1528 (#1532) added `Service Requests.approved_on` (read-only Datetime) + `approved_by` (read-only Data, the user id: a Link to User would block deleting that user) the same way (a DocType save in developer mode): two fields for one ruling, the Work Order's first approval, stamped by the approving save and carried over by every other save (`services/work_order_lifecycle.approval_record`, called from `integrations/controllers/service_requests.apply_approval`, first in the Service Requests `validate` hooks), so a REST or Desk save that sends them changes nothing. Rows from before it were filled from version history by the patch `v3_0.backfill_work_order_approval`.
- Spec #1528 (#1540) added `Nirmaan Versions.outcome` (read-only Select blank / Accepted / Reverted) the same way: an amendment snapshot's decision, blank while it waits, written only by `services/work_order_amendment.mark_snapshots` (values `ACCEPTED` / `REVERTED` there). Snapshots were deleted at the decision before it, so no old row needs filling.
- Spec #1528 (#1544) added `TDS Challan Attachment.tds_payment_expense` (a unique Link to Non Project Expenses) the same way: the TDS Payment expense that records a paid challan's deposit, linked by hand through `api/tds_challan/challan_expense` (the rule, one expense per challan and a TDS Payment expense only, is the challan's own `validate`); nothing creates the expense, and while the link is blank the challan list warns that the deposit is not in the expenses.
- ADR-0037 added the option `Selected` to `BOQs.status` (a DocType save in developer mode, appended after `Superseded`; options only, no column): a Won project's live-scope BoQ, written only by `integrations/controllers/boqs.py` (`select_project_boqs`, `before_insert`, `change_boq_selection`, `move_boqs_into_project`) and, once, the patch `v3_0.select_boqs_on_legacy_won_projects` (Draft -> Selected on Won projects with no Selected BoQ, `update_modified=False`); `Approved` and `Superseded` stay, unused.
- ADR-0038 added the option `Merged` to `Projects.tendering_status` and two read-only Links to Projects, `Projects.merged_into` (after `tendering_status`; shown only while `tendering_status` is Merged, `depends_on`) and `BOQs.merged_from` (after `project`), the same way (one ruling, owner 2026-10-21): written only by `api/projects/tendering_merge.py` (`merged_into`, via `set_value` like Mark as Lost) and `controllers/boqs.move_boqs_into_project` / `return_merged_boqs` (`merged_from`); `merged_from` is how Undo finds exactly the BoQs one merge moved.
- Spec #1565 (#1566, ADR-0039) added the `ICICI Credit Card Statement` option (last) to `Outflow Import Batch.source` and the `card statement` option to `Outflow Row Match.match_basis` (= `api/outflow_import/card_upload.MATCH_BASIS`), both options-only, through DocType saves in developer mode, and created the new `Credit Card Statement` doctype the same way as `Porter Invoice` (DocType insert in developer mode); its unique index on holder + period is its `on_doctype_update` (see below). Pinned by `services/outflow_import/test_sources`, `api/outflow_import/test_upload.TestSourceVocabulary` and `frontend/.../creditCardImport.test.ts`. The same spec (#1568) added `Non Project Expenses.credit_card_statement` (read-only Link to Credit Card Statement, indexed), written only by the card Create job (`api/outflow_import/card_create.py`, through `settle.create_expense_from_row(credit_card_statement=)`), blank on every other expense, and `Outflow Import Row.type_source` (read-only Select Earlier statement / AI / Fallback / Chosen on Review): where a card spend's `suggested_expense_type` came from, its options pinned to `services/outflow_import/card_types.TYPE_SOURCES` by `test_card_types`. Both through DocType saves in developer mode (the `Outflow Import Row` JSON reduced to the field entry, its `field_order` line and the `modified` stamp, because that file's hand-kept key order would otherwise be rewritten whole). The same spec (#1569) created the new `Card Merchant Memory` doctype (merchant key → expense type, last confirmed by and when; named by the merchant key) the same way as `Credit Card Statement` (DocType insert in developer mode), written only by `services/outflow_import/card_memory.remember`. The same spec (#1567) added `Card payment received`, `Card cashback` and `Card refund pair` to `Outflow Import Row.skip_kind` (options only, pinned to `skip_kinds.SKIP_KINDS` by `test_skip_kinds`) and the field `Outflow Import Row.card_refund_partner` (read-only Link to `Outflow Import Row`): the other line of a card refund pair, written only by the card upload (`api/outflow_import/card_upload.stage`) and cleared only by the pair's unskip (`api/outflow_import/card_refund_pairs`); blank on every other line. Both through one DocType save in developer mode, the JSON reduced the same way. The same spec (#1570, ADR-0039 ruling 8) added `Non Project Expenses.no_invoice_reason` (read-only Small Text) + `no_invoice_by` (read-only Link User) + `no_invoice_at` (read-only Datetime) through a DocType save in developer mode: three fields for one ruling, a card spend marked *No invoice*, written only by `api/expenses/card_invoices.mark_card_no_invoice` (Admin and Accountant Lead, a typed reason required; refusals in `services/card_invoices`), blank on every other expense. ADR-0039 Amendment B changed the `description` of `Credit Card Statement.company` (the description exception above: a DocType save in developer mode, description-only, owner-approved), which still said the upload refuses a statement not issued to Stratos Infra Technologies: the company is now shown on Review, never checked, and blank when the statement prints none.
- `Non Project Expenses.reimbursement` (read-only, indexed Link to Reimbursement, ADR-0040, owner 2026-10-23): the claim an expense was created from on approval, written only by `services/reimbursements/convert.create_expense` (and refused on any other insert or change by `expense_link.guard_link`); its index is in `services/index_manifest`. It was later made `no_copy` (the one key, through a DocType save in developer mode; code review 2026-10-23) so Desk's Duplicate drops the link. The same ruling added the `Paid` option to `Reimbursement.status` (options only, no column), set only from that expense turning Paid (`services/reimbursements/expense_link`) and pinned to `rules.STATUSES` by test.
- `Payee.payee_type` (read-only, `set_only_once` Select Users / Vendors / Others, default Others; owner 2026-10-23): where a Payee was created, set once by `services/payees/writer.create_payee`'s caller (`own_accounts.add_own_account` Users, `choosing.choose_payee` and `backfill_payee` Vendors, everyone else the default) and never changed; options pinned to `services/payees/rules.PAYEE_TYPES` by test. Payees from before it were typed once from their links by the patch `v3_0.backfill_payee_type` (`rules.payee_type_from_links`).
- `Cheques.credit_payment_cheque` (read-only Check, default 0; owner 2026-10-31): a cheque that pays a Credit PO payment term, ticked only by Request Payment (`api/payments/payment_cheque.mark_credit_payment_cheque`). A label for the Cheque Tracker; nothing keys on it, and the Credit Payments tabs read the payment's Mode of Payment instead, so older credit cheques need no backfill.
- `Payment TDS Deduction.payment_date` (read-only Date, label "Payment Paid On"; owner 2026-10-29): a copy of the source's `payment_date` while the source is Paid, cleared when it leaves Paid. Two writers, both `db.set_value` with no `modified`: `services/payment_tds.sync_payment_date` (Project Payments `on_update`; `write_deduction` also fills it at insert on an already-Paid payment) and `services/expense_tds.sync_expense_payment_date` (Non Project Expenses `on_update`, Office Rent only). Rows already Paid were filled once by the patch `v3_0.backfill_payment_tds_payment_date`. ⚠️ This one was added by hand-editing the JSON (one field entry, its `field_order` line, `modified`), not through a DocType save; the diff is that minimum and nothing else. Pinned by `services/test_tds_payment_paid_on`.
- Spec #1585 (#1592, ADR-0015 Amendment B decision 4) added `cashbook_batch` (read-only, indexed Link to Outflow Import Batch) to BOTH `Project Expenses` and `Non Project Expenses`, through DocType saves in developer mode: the Cashbook marker, the import that created a wallet spend, which is what puts it in Pending Invoices Upload -> Cashbook. Written only through `settle.create_expense_from_row(cashbook_batch=...)` by the Cashbook job (`cashbook._write_one`) and by a hand Create on a line the Cashbook Statement import staged (`cashbook_lines.hand_create_marker`, #1708: any such line, a Collect payment included); blank on every other expense and on expenses earlier Cashbook imports made. Read by `api/expenses/cashbook_invoices.py`.
- Spec #1585 (#1592) added `Project Expenses.no_invoice_reason` (read-only Small Text) + `no_invoice_by` (read-only Link User) + `no_invoice_at` (read-only Datetime) the same way, the three `Non Project Expenses` already had (#1570): one ruling, a wallet spend marked *No invoice*, written only by `api/expenses/cashbook_invoices.mark_cashbook_no_invoice` through `services/expense_invoices.save_no_invoice` (Admin and Accountant Lead, a typed reason required); blank on every other expense. The same ticket changed the `description` of `Non Project Expenses.no_invoice_reason` to name both writers (the description exception above).
- Spec #1753 (#1761, ADR-0039 Amendment F) added `Project Expenses.credit_card_statement` (read-only, indexed Link to Credit Card Statement), the field `Non Project Expenses` has had since #1568, through a DocType save in developer mode; its index is in `services/index_manifest`. Written only by a Move of a card spend to a Won project (`rectify_sources.CARD`, through `settle.create_expense_from_row(credit_card_statement=...)`); the card import still books every card spend Non Project. Blank on every other Project Expense. Every reader of the link reads both ledgers (`.claude/context/domain/outflow-import.md`, *A card spend is on either ledger*).
- Spec #1585 (#1590) added `Outflow Import Row.bill_links` (read-only JSON, `{"links": [...]}`, never a bare list) the same way: a Cashbook Statement line's bill links in the statement's order, written once at staging by `cashbook_lines.line_values`; blank on every other source.
- Spec #1585 (#1591) added `Outflow Import Row.bill_problem` (read-only Small Text) the same way: why a Cashbook line's bills were not copied, written only by the job's bill copy (`api/outflow_import/cashbook_bills._copy_onto`) and listed by `cashbook.get_cashbook_status` -> `bills_not_copied`; blank when the bills were copied or the line had none.
- Spec #1585 (#1595) added `Outflow Import Row.row_kind` (read-only Data) the same way: a Cashbook Statement line's Type as printed, written at staging by `cashbook_lines.line_values`. Set only on lines the Cashbook Statement import staged, so it also tells such a line from an older Cashbook line (`cashbook_lines.hand_create_marker`). Since #1708 the main table no longer reads it: a Collect payment is created like any spend, never left open.
- Spec #1585 (#1595) added `Outflow Import Row.stored_bill` (read-only Attach) the same way: an open Collect payment's bills, copied at import under the line's row lock; it became the invoice of an Expense created from the line. ⚠️ Since #1708 (spec #1711) it has NO writer: a Collect payment is created like any spend, and its bills go on its Expense. History only; its one reader is the one-time patch `v3_0.create_open_collect_payment_expenses`, which makes a still-open line's stored bill its new Expense's invoice.
- Spec #1637 (#1642) added `Outflow Import Row.bill_check` (read-only Select, the Expense bill's options) + `bill_check_reason` + `read_claimed_at` + `read_total` + `read_invoice_no` + `read_invoice_date` + `reader_output` (all read-only, named as on `Expense Bill`) through a DocType save in developer mode, trimmed to the field entries: an open Collect payment's stored bill's Bill check, written by the line's reading job. ⚠️ Since #1708 (spec #1711) these fields have NO writer and no reader (the writers and `services/expense_bills/line_check.py` were deleted with the open Collect payment): history only. The #1708 patch reads `stored_bill`, not these; the new Expense's bill is read afresh.
- Spec #1585 (#1594) added the option `Paired wallet refund` to `Outflow Import Row.skip_kind` the same way (options only, no column), pinned to `skip_kinds.SKIP_KINDS` by `test_skip_kinds`: both lines of a wallet refund that gives back a whole spend on the same statement.
- Spec #1585 code review (S1, S2) added `Outflow Import Batch.cashbook_bill_work` (read-only JSON, `{"late_bills": [...]}`, shaped only by `cashbook_bills.new_bill_work`; a batch confirmed before #1708 may also hold a `"collect"` list, which nothing reads any more) the same way (the JSON reduced to the field entry, its `field_order` line and the `modified` stamp): the bill copies a Cashbook import's job makes outside its own lines, kept so Resume can finish them. Written at confirm by `cashbook._stage` through `cashbook_bills.save_bill_work`; each entry marked done only by the job (`cashbook_bills.attach_late_bills`, with a late bill's problem); blank on every other batch. Its `description`, which still named the earlier `"reopened"` key, was set to that shape through the description exception above (a DocType save in developer mode, description-only, owner-approved).
- Spec #1585 (#1601) added `Outflow Row Match.source` (read-only Data; owner ruling 2026-11-03): a SNAPSHOT of the settled line's `Outflow Import Row.source`, set once at insert by every match-row writer and never recomputed. The one-Expense-per-Txn-Id index (`ofm_match_import_created_expense_unique`) reads it, because a partial index cannot join to the line: a Cashbook line's Link counts as the spend's one Expense. The index keys on the Txn Id alone, so a Cashbook Txn Id shared with another source's created Expense would also be refused; the owner accepted that reach (2026-11-03), as the sources' id formats differ (`OBO…`, `TID…`, `CRN…`) and dev data held 0 such Txn Ids. Backfilled by the patch `v3_0.outflow_match_one_expense_per_cashbook_txn`.
- `Outflow Row Match.line_identity` (read-only Data; owner ruling 2026-11-28), through a DocType save in developer mode: a SNAPSHOT of the settled line's identity as the upload reads it (`duplicates.row_identity`: Txn Id, amount, date, direction, remarks), stored as `duplicates.identity_key` (a SHA-256 in hex, because the remarks are a Text column and outgrow a Data field). Set only on a line of a source in `duplicates.WIDE_IDENTITY_SOURCES` (a bank passbook) and blank on every other. Its one writer is the match record's own `validate`, on insert (`OutflowRowMatch._snapshot_line_identity`, over `import_created_expense.line_identity_of`), so no writer of a match row can leave it out or choose it; frozen after insert like the rest of the record. The one-Expense index (`ofm_match_import_created_expense_unique`) keys such a line on it, because a partial index cannot join to the line: two different lines that share a Txn Id each take a created Expense, and one bank line staged in two batches takes one. Every row the index covers of such a source has one, so the index alone is the rule: `validate` refuses a passbook line that cannot be read, and the patch `v3_0.outflow_match_one_expense_per_passbook_line`, which backfilled the field, refuses a database where a covered row has none or has no `source`. The key falls back to the Txn Id on a blank value only so that no key is NULL. Pinned by `doctype/outflow_row_match/test_outflow_row_match` and `api/outflow_import/test_icici_one_expense_per_line`.
- Spec #1585 (#1602) added `Outflow Import Row.cashbook_refund_partner` (read-only Data; owner ruling 2026-11-04): on a Cashbook line skipped as a Paired wallet refund, the Txn Id of the other line of the pair, written when the import stages the line or re-opens it (`cashbook_lines.line_values`, through the Cashbook stage and the re-open path; a re-opened line is written blank first, then with its partner) and blank on every other line. The Skipped list reads it for its "Paired with" line instead of parsing the reason. It holds the partner's Txn Id (Data), the id the reason sentence names, where `card_refund_partner` links the partner row; either shape would work, and this one is written in the same staging write as the rest of the line. No back-fill: lines staged before it show the tag and its hover as before.
- Spec #1619 (#1620, ADR-0044) added the option `Internal Transfer` to `Outflow Import Row.row_status` (after `Settled`; options only, no column) through a DocType save in developer mode, the JSON reduced to that line and the `modified` stamp; pinned to `services/outflow_import/status.ROW_STATUSES` by `test_status`. The same spec (#1621) created the new `Internal Transfer` doctype the same way as `Porter Invoice` (DocType insert in developer mode): one record per Internal Transfer line, every field read-only, `import_row` a unique Link to `Outflow Import Row`; From / To options pinned to `services/outflow_import/internal_transfers.PLACES` by test. Inserted only by `api/outflow_import/internal_transfers.record_for_line` (the ICICI upload, the Cashbook import through `record_cashbook_move`, the card import, the hand mark and the patch `v3_0.internal_transfers_from_old_skips`); changed only by `internal_transfers.fill_zero_records`, which gives a ₹0 Cashbook record its amount from a re-uploaded statement's SUCCESS line (owner decision 2, #1619), its `amount` alone, by a raw `set_value`; and deleted only by Send back to Mismatched (#1626). Its `validate` refuses any other save after insert. DocPerm: read, report, export and print for Nirmaan Admin Profile, Accountant Lead and Accountant, and System Manager; no role may delete (the #1619 review, narrowed through a DocType save in developer mode, the JSON reduced to that line and the `modified` stamp); nobody creates or writes through Desk.
- Spec #1619 (owner decision 4, 2026-11-07) added the option `Unknown Cashbook type` to `Outflow Import Row.skip_kind` (options only, no column). ⚠️ It was added by hand-editing the JSON (the `options` line alone, `modified` unchanged), not through a DocType save. It is pinned to `skip_kinds.SKIP_KINDS` (`SKIP_KIND_CASHBOOK_UNKNOWN_TYPE`) by `test_skip_kinds`: a Cashbook Statement line whose Type the app does not know, skipped by the Cashbook import instead of guessed.
- Spec #1637's review round changed the `Expense Bill` doctype (created by #1639; ADR-0045) through DocType saves in developer mode: `bill_file` Attach -> Small Text, a plain URL, so Frappe mints no second File row per bill on the Expense's stored object (deleting either row would delete the object under the other); it was Data for one round, and the review's blocker was that a Data field is a varchar(140) while the cloud storage app's bill URLs run 200 to 270 characters (every Project Expenses bill link in the 2026-10-28 data), so `receive_bill` failed on real data; a text column holds any length, and PostgreSQL alters varchar to text (and the old Attach's text to text) without a cast, so no patch; added `rejected_by` (read-only Data) + `rejected_on` (read-only Datetime), who rejected a bill and when, written only by `services/expense_bills/approval.reject_bill`; made `status`, `approved_by`, `approved_on` and `rejection_reason` read-only beside the reading fields already so (`bill_check`, `bill_check_reason`, `read_claimed_at`, `read_total`, `read_invoice_no`, `read_invoice_date`, `reader_output`, `auto_approved`); and narrowed the DocPerm to System Manager full (the only delete) and `Nirmaan Accountant` / `Nirmaan Accountant Lead` read, report, export and print. Every write comes through `services/expense_bills` with `ignore_permissions`. Pinned by `nirmaan_stack/nirmaan_stack/doctype/expense_bill/test_expense_bill.py`.
- `Project Payments.rejection_reason` (read-only Small Text, `depends_on: eval:doc.status=="Rejected"`, not `reqd`; owner ruling 2026-11-12, decision D4 of the 30-day rule): why a PO / WO payment was rejected. Every reject writes it in the same save as the status: the approve dialog's single reject (L1 and CEO), `api/payments/bulk_actions._process_group`, `services/cheques/decide.reject_cheque` and the 30-day rule `services/stale_payment_reject`; the save hook `integrations/controllers/project_payments._add_rejection_comment` adds the matching "Rejected: …" timeline comment where the path does not write its own. Screens read it only through `frontend/src/pages/ProjectPayments/components/rejectionReason.rejectionReasonText`, which shows it only while the payment is Rejected. Deliberately not mandatory, so no existing path that sets Rejected (Desk, REST, an old cached screen) starts failing; no backfill, as no payment was Rejected when it came in. Added in the doctype JSON with its `field_order` line (the developer-mode DocType save was not available in that session; a later DocType save rewrites `modified`), column synced by a reload / migrate. Pinned by `api/payments/test_payment_rejection_reason`.
- Spec #1654 (#1718) added `BOQ Upload Review AI Settings.match_site_calls_at_once` (Int, "Calls at once, whole site", default 50) through a DocType save in developer mode, the JSON reduced to the field, its `field_order` line and the `modified` stamp: the most matching calls in flight at once across every operation on every worker of the site. Read by `api/boq/wizard/ai_settings.require_match_settings` (0 or empty reads the default, below 0 refuses) and enforced by `services/boq_rate_match/call_runner` through Redis leases in `services/boq_rate_match/site_ai_slots`; each operation's own `match_calls_at_once` stays its ceiling.
- Spec #1812 (#1817) added the option `Expense Vendor` (last) to `Vendors.vendor_type` through a DocType save in developer mode (options only, no column; the JSON diff is that line and the `modified` stamp): a Vendor the app makes from a bill's supplier GSTIN, named `VEN-Expense-####` and given its PAN from its GSTIN by `Vendors.validate` / `autoname`. Pinned to `services/vendor_types.VENDOR_TYPES` by `services/test_vendor_types`; never offered for an order (`frontend/src/utils/orderVendorTypes.ts`).
- `Vendors.vendor_code` (read-only Data, owner 2026-12-05), through a DocType save in developer mode: the Vendor's code read from its GSTIN (6th, 1st-2nd, 8th-11th, 13th characters, `C-29-4819-2`), blank with no GSTIN, not unique (owner ruling: two Vendors may share one). Its one rule is `services/vendor_code.vendor_code_from_gstin`, set on every save by `Vendors.validate` and once for older Vendors by the patch `v3_0.backfill_vendor_code`; shown on the Vendor overview card, the Vendors table, Reports -> Vendors and Reports -> Audit View, never on the Add / Edit Vendor forms.

**A doctype's naming may be switched to random (`autoname: hash`, `naming_rule: Random`) the same way, when its names are read by no one** (those keys plus Frappe's `modified` stamp, through a DocType save in developer mode, never a hand-edit; reviewed, committed, migrate afterwards). It adds no column, and existing rows keep their counted names. Spec #1654 ([ADR-0048](docs/adr/0048-rows-background-operations-write-get-random-names.md)) switched nine doctypes whose rows background operations write, after a search found no reader that orders, parses or shows their names: `BoQ Review Row` and `BoQ Row Category` (#1656), `BoQ Rate Suggestion Run` and `BoQ Rate Match Run` (#1657), `BoQ Cell Pricing` and `Project Action Item` (#1658), and `Outflow Row Match`, `Expense Bill` and `Nirmaan Attachments` (#1719; the last also lost its controller `autoname()`). #1652 switched four more the pricing screen writes, after the same search: `BoQ Cell Color`, `BoQ Cell Remark`, `BoQ Cell Dismissal` and `BoQ Cell Reconciliation Choice`. Residence check N1 (`BACKGROUND_WRITTEN_DOCTYPES` in `scripts/residence_check.py`) fails when one of them takes a counted name again.

**A role's DocPerm row may be widened the same way, when a spec rules it** (that role's `permissions` entry only, plus Frappe's `modified` stamp, through a DocType save in developer mode, never a hand-edit; reviewed, committed, migrate afterwards). It adds no column. Used for `Nirmaan PMO Executive` on `Project Expenses` and `Non Project Expenses` (#1475, spec #1470): `create` + `write` added beside its `read`, no `delete`, so a PMO records a Direct Expense on its own role instead of through the System Manager its profile also carries. A row may be **narrowed** on the same terms. Used for `Nirmaan Project Manager` on both ledgers (#1495, spec #1494): `create` removed, `read`/`write`/`delete` kept. Then for **every** role on both ledgers, `System Manager` included (#1506, spec #1494, ADR-0016 amendment 5): `create` removed from all nineteen rows (which also takes back the PMO Executive `create` of #1475), every other right kept. No person creates a `Project Expenses` or `Non Project Expenses` row through Desk, REST or data import; `Administrator` bypasses permissions. Every expense a person raises starts as an Expense Request, and the writers (the request intake `convert.create_ledger_row`, the outflow-import / cashbook / Porter creates in `settle.create_expense_from_row`, the PO-adjustment ad-hoc expense) insert with `ignore_permissions`. Pinned by `api/expense_requests/test_one_door` (one user holding every human role still has no create) and `api/expense_requests/test_expense_requests`. A DocPerm row may be NARROWED on the same terms. Used for `Nirmaan Accountant` and `Nirmaan Accountant Lead` on `Credit Card Statement` and `Card Merchant Memory` (spec #1565): read, report, print and export only (no create, write, delete, share or email), System Manager kept full, so only the card import's own code writes them (every write passes `ignore_permissions` or is raw: `api/outflow_import/card_upload.stage`, `card_import.discard_card_import`, `services/outflow_import/card_memory.remember`). Pinned by `api/outflow_import/test_card_import.TestDeskPermissions`.

**A doctype's `*.py` may declare `on_doctype_update()` to add an index** (one of the things
[Where code goes](#where-code-goes) lets a doctype `*.py` hold; reviewed, committed, migrate afterwards). Frappe runs it on every migrate, and the index name is explicit because Postgres index names are
schema-wide. Used by `Payee` (`doctype/payee/payee.py`, spec #1420): the unique index
`payee_normalized_account_ifsc_unique` on `(normalized_account, ifsc)`, the backstop under the `validate`
controller's duplicate refusal for two saves racing. Also used by `Credit Card Statement` (spec #1565, #1566):
`credit_card_statement_holder_period_unique` on `(holder, period_from, period_to)`, the backstop under the
card upload's same-holder-and-period refusal. And by `Outflow Row Match` (spec #1585 C, #1588):
`ofm_match_import_created_expense_unique`, a PARTIAL unique index on the Txn Id (`transfer_id`; on the line's
identity, `line_identity`, for a source in `duplicates.WIDE_IDENTITY_SOURCES`) over Settled Expense match rows
that the import created or that settle a Cashbook line (#1601), built by `ensure_one_import_created_expense_per_transfer`
(also called by the patches `v3_0.outflow_match_one_created_expense_per_transfer`,
`v3_0.outflow_match_one_expense_per_cashbook_txn`, which widened it, and
`v3_0.outflow_match_one_expense_per_passbook_line`, which keyed a bank passbook on the line's identity; each first
refuses a database that already breaks it); its name is how a refusal is recognised
(`services/outflow_import/import_created_expense`).

---

## Before committing

`.githooks/pre-commit` and `.githooks/pre-merge-commit` (a merge skips pre-commit) run `.githooks/checks.sh`;
`yarn install` in `frontend/` switches them on (`core.hooksPath`). It runs `python3 scripts/residence_check.py`
(from the app root), which ratchets per-rule violation counts against `scripts/residence_baseline.json` (fail on
increase; auto-tighten on decrease). Besides ADR-0010's B1 and B3 it counts files over 500 lines (S1) and rupee
formatters outside their two homes (R1), so a review need not hunt for those by hand, the frontend's `.json()`
calls (J1) and lint disable comments for an ADR-0049 rule (D1) against their frozen counts, and the raw job
enqueues (Q1) and raw socket listeners (L2) that are not background operations against theirs
([Writing backend Python](#writing-backend-python)). It then runs type-aware oxlint on the staged `.ts`/`.tsx` files under
`frontend/src` (here, or inside the dev container where oxlint's native binary does not load): `any` in frontend
code is oxlint's to count (ADR-0049). CI runs the same on every pull request, except ADR-0010's B1 and B3:
`residence_check.py --check --only ci` (`CI_SUBSET`), which never rewrites the baseline, `yarn lint`,
`scripts/lint_same_twice.mjs` (the type-aware lint twice: one result), and `yarn type-coverage`. Commit messages follow `type(scope): summary` (enforced by `.githooks/commit-msg`; see
`.claude/hooks/README.md`).

---

## Commands

Standard bench commands, run from the `frappe-bench` directory inside the container (test invocations and the
host-side DB recipe: root `CLAUDE.md` § Commands):

```bash
bench start                          # Backend :8000, Socket.IO :9000
bench --site localhost migrate        # Run pending patches
bench --site localhost clear-cache    # Flush Redis
bench build
bench new-doctype "Name"
```
