# Technical Data Sheets (TDS): the TDS Repository and Project TDS

⚠️ **"TDS" HERE IS A TECHNICAL DATA SHEET**, a manufacturer's datasheet PDF. Tax deducted at source is a
separate family with its own doc (`payment-tds.md`). A grep for `tds` lands on both.

Vocabulary: root `GLOSSARY.md` § Technical Data Sheets (TDS Item, Repository Entry, Unlinked TDS Item,
Project Custom Item, Request Type). Decisions: `docs/adr/0023`–`0026`; ADR-0025 Amendment A covers Project
Custom Items. The `tds/phase-*.md` plans are build history, not current behaviour.

## Load-bearing invariants

- **Catalogue shape.** An Items SKU names its group in `Items.linked_tds_item`, the only membership store.
  A `TDS Items` group has one Repository Entry (`TDS Repository`) per make, unique on `(tds_item, make)`.
  The `members` child table is a display mirror written only by `api/tds/members.rebuild_group_members`.
- **Project rows are snapshots linked by value.** `Project TDS Item List.tds_item_id` and `tds_make` are
  Data fields. Approval and duplicate checks match them exactly against an entry's `(tds_item, make)`.
  Rows from before August 2026 hold legacy ids (`ITEM-`, `CUS-`) that match nothing; they render from
  their own frozen fields.
- **Stored `tds_status` has one meaning per value.** It is a Data field, so the convention is the only
  guard:
  - `New`: a New Make. Approval adds a Repository Entry.
  - `Pending`: every other waiting row: a pick, or a Project Custom Item (a `PCUS-` id).
  - `Approved`, `Rejected`.
  Request Type (From Repository / New Make / Project Custom) is derived, never stored, and holds only
  while a row waits.
- **One owner per rule.** The frontend reads every TDS request rule from `utils/tdsRequestRules.ts`
  (Request Type, Item Status, History status, the rejected-row match, the datasheet choice). The backend
  owns the stored values in `api/tds/submit.py` (`STATUS_*`, `PROJECT_CUSTOM_ID_PREFIX`) and
  `api/tds/approve.py` (`DATASHEET_CHOICES`, `WAITING_STATUSES`). A parity block in
  `tdsRequestRules.test.ts` pins the two together. Pages call these helpers; they never compare status
  literals.
- **Approved is shown as *Approved by Admin*** wherever a user sees a row's status (History badge and
  filter, both exports, Handover sources table and print). Screens read `historyStatusLabel`; the
  Handover print reads `api/tds/status_label.py`, pinned to it by the parity block. Stored values stay
  `Approved`, and the TDS report PDF keeps its own status pill.
- **Writes go through the endpoints**, each re-checking on the server:
  - `submit.submit_tds_request`: the send. All rows or none, under the project's advisory lock, which also
    issues the request id and `PCUS-` ids.
  - `approve.approve_tds_items` / `reject_tds_items`: Admin only, and only on a row waiting for
    approval (`WAITING_STATUSES`). Any other row is reported in `errors[]` and left unchanged, so an
    Admin rejection never lands on a row the client has answered.
  - `edit_request.edit_tds_request`: Admin edits of New Make and Project Custom rows, row-locked inside
    the project lock.
  - `edit_request.edit_tds_pick`: the Admin's "Edit TDS Item" of a From Repository row, the same way.
    The row stays a pick and takes its entry's datasheet. Both edits run the send's duplicate and
    replacement checks, and delete a replaced Rejected row only when the edit saves.
  - `edit_request.resolve_rejected_tds(doc_name, make, tds_attachment, custom)`: Resolve (GLOSSARY).
    Admin or PMO Executive; a Rejected row only, through the same `_save_edit`. Item + make must not
    be on the project at any status (`_refuse_duplicates` plus `_refuse_rejected_duplicate`). A
    Repository row switches only the make, to another Repository make of its TDS Item, and becomes a
    Pending pick with the entry's datasheet (`tds_attachment` and `custom` refused). A `PCUS-` row is
    edited like a request but stays Project Custom: `custom` carries name, Work Package, Category, BOQ
    line and description (`CUSTOM_RESOLVE_FIELDS`), the make must be in the Makelist when it changes,
    something must change, and a new datasheet is optional (the old upload is deleted when one is
    sent). Request id and `tds_rejection_reason` stay. TDS History offers it as the Resolve button on
    Rejected rows, whose delete lives in that dialog; the dialog reads `resolveMakeChoices`
    (Repository) and `customMakeChoices` / `customResolveCheck` (Project Custom,
    `TdsResolveCustomFields`). The approval page's `edit_tds_request` / `EditRequestItemModal` is a
    separate, Admin-only path for waiting rows and shares only the option lists and `submit.py` checks.
  - `client_status.set_client_status(doc_names, action, reason)`: the only writer of Client Status.
- **Client Status is its own four fields, never a `tds_status` value** (ADR-0025 Amendment B):
  `client_status` (Select: blank / *Approved by Client* / *Rejected by Client*), `client_status_by`
  (Link User), `client_status_on` (Datetime), `client_rejection_reason` (Small Text). `tds_status`
  stays `Approved`. `set_client_status` takes `action` `mark_approved` / `mark_rejected` (Admin or PMO
  Executive) or `clear` (Admin only), refuses per row anything not `tds_status = Approved`, re-stamps
  by + on at every mark or switch, keeps the reason on `mark_rejected` only, blanks all four on
  `clear`, and replies `{status, updated, errors[]}`. The stored values are top-level constants in
  `submit.py` (its duplicate check reads them) and the actions in `client_status.py`, mirrored by
  `CLIENT_STATUS` / `CLIENT_STATUS_ACTION` in `tdsRequestRules.ts` (parity block). TDS History's three
  tabs filter on it server-side (`historyTabFilters`: no Client Status / each answer), so every row
  sits in exactly one tab; ticks go only on `isClientStatusMarkable` rows, and any change of page,
  page size, search, filter or sort clears them (`resetRowSelectionOnViewChange`), so every tick is on
  screen when a mark or Export reads the selection. `clientStatusActionsFor` names each tab's actions: TDS History the two
  marks; a client tab the switch to the other answer, plus Clear for an Admin only.
- **A row the client has answered can't be deleted** by anyone, through any doc-layer path including
  REST: the `on_trash` hook (`integrations/controllers/project_tds_item_list.py`) refuses it while
  `client_status` is set. An Admin clears the Client Status first; the row then deletes under the usual
  rules. TDS History shows "Locked" in place of the delete button (`isDeleteLocked`, parity-pinned to
  the hook). Replace-on-resubmit and the edit paths delete only Admin-Rejected rows, which never carry
  a Client Status. A raw `frappe.db.delete` (fixtures, the browser walk's cleanup) skips the hook.
- **A *Rejected by Client* row keeps its item + make live.** Its `tds_status` is Approved, so
  `_refuse_duplicates` refuses the same TDS Item + make (Project Custom: folded name + make) with a
  message naming the case; another make of the item is free. The request form finds the row with
  `clientRejectedRowFor` (parity-pinned), tags that make "Rejected by Client" and explains the block
  in a popup instead of the toast.
- **The Download TDS PDF dialog prints in tick order**, and the dialog is shared by the TDS page and
  Handover. Its statuses are disjoint (`pdfStatusOf`): *Approved by Client*, *Approved by Admin* (Approved,
  no Client Status) and Pending (Pending or New); *Rejected by Client* and Rejected rows are never offered.
  `pdfPrintOrder` orders rows by ticked status, then ticked package (none ticked = A to Z), and the dialog
  sends them in that order, the TDS page and Handover both to `start_tds_export`, a background operation each
  follows by its status record (ADR 0047, `hooks/useBackgroundOperation`).
  Default ticks are `PDF_DEFAULT_STATUSES`; Handover's saved ticks pass through `pdfSeedTicks`, and the binder (`api/hod/tds_pack.report_items`) prints them in
  saved order and drops *Rejected by Client* rows. A non-Admin with Pending ticked only previews
  (`isPdfPreviewOnly`). The report template is unchanged.
- **Datasheet ownership.** A pick borrows its entry's File. A request owns its upload. Approving a New
  Make moves the File to the new entry; keeping the repository's sheet deletes the row's own upload
  through `submit.delete_row_datasheet`, which respects shared stored bytes (`CODING_STANDARDS.md`
  § Deleting an uploaded File).
- **Copies, never shared files.** Import and the stakeholder list hand out bytes through
  `services/stored_files.copy_file`, which makes a new File (its own bucket key) from `read_stored_bytes`;
  an unreadable source raises `StoredFileMissing`, shown as "Datasheet missing" or "The logo … can't be
  read". `import_rows.copy_row_datasheet` (Admin, Developer, PMO only) copies a New Make or Project Custom
  row's own datasheet into an unattached File the importer owns, which the send's `_claim_upload` claims;
  `stakeholders.copy_stakeholder_logo` copies a stakeholder's logo into the setting's logo field;
  `add_stakeholder` claims the adder's own unattached upload. No path points two records at one File,
  because deleting a File deletes its stored object. Locally Frappe stores identical bytes once, so a copy
  can show its source's `/private/files/…` URL while being a separate File row.
- **Import never writes a Project TDS row.** `import_rows.get_import_rows` reads the source;
  `tdsRequestRules.importVerdict` / `planImport` decide each row (legacy, TDS Item deleted, no longer in the Repository,
  datasheet missing, Admin/PMO only, in cart, on the project, Rejected by Client), and the cart is sent
  through `submit.submit_tds_request` with its checks unchanged. An old `ITEM-`/`CUS-` row is not listed (only
  counted); every other blocked row is greyed with its reason and can't be ticked.
- **The stakeholder list never touches a set-up project (ADR-0056).** `TDS Stakeholders` (`TDS-STK-#####`) has no
  doc_events and no link from `Project TDS Setting`: a setting keeps its own name text and its own logo File,
  copied at pick time, so editing, renaming or removing a stakeholder changes no project. A setting saved
  before the list keeps its typed name (`boxError` accepts the saved name until the box is edited).
  Uniqueness is `name_key` = `services/tds_stakeholders.fold_stakeholder_name` (capitals and extra spaces
  only), mirrored by `foldStakeholderName` (parity test); a box offers "+ Add" only for a name not in the
  list (`canAddAsNew`). The Nirmaan roles' DocPerm rows grant read and create only; write and delete sit on
  System Manager, which several non-Admin profiles also carry, so the `has_permission` hook
  (`integrations/controllers/tds_stakeholders.py`) refuses them per record to all but the Admin and Software
  Developer profiles (ADR-0055). In the app the list is managed by `pages/tds/stakeholders/TdsStakeholdersManager`
  (list, search, Type / no-logo filters, add; edit and delete for Admin and Developer), a self-contained component
  mounted for now as the TDS Repository page's "TDS Stakeholders" tab; the Frappe desk works too.
- **The seed is one patch, rerunnable.** `patches/v3_0/seed_tds_stakeholders` plans from every setting's
  six boxes (`plan_stakeholders`, pure): NA, blanks and the internal test project skipped, names as typed
  most, Type as used most, the newest project's logo copied; a name already listed is skipped. It never
  writes a Project TDS Setting.

## Known gaps

- Every role holds write and delete on `Project TDS Item List`, so the REST API bypasses the Admin-only
  approval and the delete rules. The one exception is the Client Status delete lock, which the server
  enforces for every caller.
- The PDF export prints the rows the browser sends. The Handover binder drops only *Rejected by Client*
  rows, so a saved tick on a Pending or Admin-rejected row still prints there.
- Request ids are `RQ-<last 3 chars of project>-NN`, so they collide from project #1000 on.

## Testing

Backend: `api/tds/test_submit.py`, `test_import_rows.py`, `test_stakeholders.py`, `test_approve.py`, `test_edit_request.py`, `test_tds_report.py`,
`test_status_label.py`, `test_client_status.py`, `test_client_status_lock.py`; the binder's
`api/hod/test_tds_pack.py`.
Frontend: `utils/tdsRequestRules.test.ts`, `tdsRequestRules.import.test.ts`, `tdsStakeholders.test.ts`; seed:
`services/test_tds_stakeholders.py`, `patches/v3_0/test_seed_tds_stakeholders.py`. Browser: `scripts/tds_walk/`
(see its README); the stakeholders and Import walk is the verify skill's `walk_tds_stakeholders.py`.
