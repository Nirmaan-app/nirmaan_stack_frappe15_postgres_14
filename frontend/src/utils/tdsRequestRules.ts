/**
 * Project TDS (Technical Data Sheet) request rules: what a `Project TDS Item List` row asks for,
 * what state its catalogue datasheet is in, and the status TDS History shows. Vocabulary:
 * `GLOSSARY.md` § Technical Data Sheets. The approval screen, TDS History and the New Request cart
 * read these; nothing else re-derives them.
 *
 * Request Type is derived, never stored, and is only meaningful while a row waits for approval.
 */

import { format } from "date-fns";

/** Project-only id prefix of a Project Custom Item. Pinned to the backend by a parity test. */
export const PROJECT_CUSTOM_ID_PREFIX = "PCUS-";

/** Stored `tds_status` values. Pinned to `submit.py` by a parity test. */
export const STORED_STATUS = {
  pending: "Pending",
  /** A New Make: approval will add a Repository Entry. */
  newMake: "New",
  approved: "Approved",
  rejected: "Rejected",
} as const;

export type RequestType = "From Repository" | "New Make" | "Project Custom";
export const REQUEST_TYPES: RequestType[] = ["From Repository", "New Make", "Project Custom"];

export type ItemStatus = "Verified" | "Not Verified" | "--";
export const ITEM_STATUSES: ItemStatus[] = ["Verified", "Not Verified", "--"];

export type HistoryStatus = "Pending" | "Approved" | "Rejected";
export const HISTORY_STATUSES: HistoryStatus[] = ["Pending", "Approved", "Rejected"];

/** The fields of a Project TDS row the rules read. */
export interface TdsRequestRow {
  tds_item_id?: string | null;
  tds_status?: string | null;
}

/** The fields of the matching `TDS Repository` entry the rules read. */
export interface RepositoryEntryState {
  status?: string | null;
}

/** A Project Custom Item's row, at any status: its id carries the project-only prefix. */
export function isProjectCustomId(tdsItemId?: string | null): boolean {
  return (tdsItemId ?? "").startsWith(PROJECT_CUSTOM_ID_PREFIX);
}

/**
 * - a `PCUS-` id → Project Custom
 * - status New → New Make
 * - otherwise → From Repository
 *
 * A legacy New row with no TDS Item id (a "brand-new shared item" request from before #1377) is New
 * Make too: the server sends every New row down the New Make path, refuses it until an Admin edits it
 * into a New Make or a Project Custom item, and `isEditableRequest` opens that edit. Calling it From
 * Repository would promise a plain pick that approval can never make.
 */
export function requestTypeOf(row: TdsRequestRow): RequestType {
  if (isProjectCustomId(row.tds_item_id)) return "Project Custom";
  if (row.tds_status === STORED_STATUS.newMake) return "New Make";
  return "From Repository";
}

/**
 * A waiting request an Admin edits in the request edit dialog, where it can switch between New Make
 * and Project Custom: status New (with or without a TDS Item id), or a Project Custom row still
 * Pending. Every other Pending row is From Repository and keeps the "Edit TDS Item" dialog, which
 * saves through `edit_tds_pick`. The server edits exactly these rows as requests (`edit_request.py`
 * `_is_waiting_request`, pinned by a parity test).
 */
export function isEditableRequest(row: TdsRequestRow): boolean {
  return (
    row.tds_status === STORED_STATUS.newMake ||
    (row.tds_status === STORED_STATUS.pending && isProjectCustomId(row.tds_item_id))
  );
}

/** The fields of a New Request cart row (not yet sent, so no id or status) the rules read. */
export interface TdsCartRow {
  is_new_request?: boolean;
  is_project_custom?: boolean;
}

/** What a cart row will ask for once sent: a pick is From Repository, a Request New row is New Make or Project Custom. */
export function cartRequestTypeOf(row: TdsCartRow): RequestType {
  if (row.is_project_custom) return "Project Custom";
  return row.is_new_request ? "New Make" : "From Repository";
}

/** The longest BOQ Ref a row keeps (`Project TDS Item List.tds_boq_line_item`, as the form has always capped it). */
export const BOQ_REF_MAX_LENGTH = 500;

/**
 * The cart with row `index`'s BOQ Ref set to `text`, cut to `BOQ_REF_MAX_LENGTH`. Every cart row's BOQ Ref
 * stays editable until Send, whether it was picked by hand or imported from another project.
 */
export function withBoqRef<T extends { tds_boq_line_item?: string }>(rows: readonly T[], index: number, text: string): T[] {
  return rows.map((row, i) => (i === index ? { ...row, tds_boq_line_item: text.slice(0, BOQ_REF_MAX_LENGTH) } : row));
}

/**
 * Project Custom identity on a project: the name, trimmed and ignoring case, + the trimmed make. The
 * server folds the name the same way (`submit.py` `_name_key`, pinned by the parity test), so the
 * cart refuses exactly the duplicates the send would.
 */
export function customItemKey(name?: string | null, make?: string | null): string {
  return `${foldItemName(name)}|${(make ?? "").trim()}`;
}

/** The fields of a stored project row a resubmit matches on. */
export interface TdsProjectRow extends TdsRequestRow {
  tds_item_name?: string | null;
  tds_make?: string | null;
}

/** The fields of a cart row a resubmit matches on. */
export interface TdsResubmitCandidate extends TdsCartRow {
  tds_item_id?: string | null;
  tds_item_name?: string | null;
  make?: string | null;
}

/**
 * The project's Rejected row that a cart row would replace on send, if any. Request Type is not
 * known once a row is rejected, so a pick or New Make matches on TDS Item + make, and a Project
 * Custom row on name (ignoring case) + make, whatever `PCUS-` id the rejected row holds. The server
 * checks the replacement the same way (`submit.py` `_check_replacements`).
 */
export function rejectedRowFor<T extends TdsProjectRow>(
  rows: readonly T[] | undefined,
  candidate: TdsResubmitCandidate
): T | undefined {
  return (rows ?? []).find(row => row.tds_status === STORED_STATUS.rejected && sameItemMake(row, candidate));
}

/**
 * The project's live row for the same item + make as a candidate, if any: one the server refuses a
 * duplicate of (`submit.py` `_refuse_duplicates`, pinned by the parity test). Every row but a
 * Rejected one is live: Pending, New, Approved, and a legacy blank status. Matches as `rejectedRowFor`.
 */
export function liveRowFor<T extends TdsProjectRow>(
  rows: readonly T[] | undefined,
  candidate: TdsResubmitCandidate
): T | undefined {
  return (rows ?? []).find(row => row.tds_status !== STORED_STATUS.rejected && sameItemMake(row, candidate));
}

/**
 * The project's *Rejected by Client* row for the same item + make as a candidate, if any. Such a row
 * stays live (its `tds_status` is Approved), so the make can't be picked again, but another make of
 * the item can. The server's duplicate refusal names this case (`submit.py` `_refuse_duplicates`,
 * pinned by the parity test). Matches as `rejectedRowFor`.
 */
export function clientRejectedRowFor<T extends TdsProjectRow & ClientStatusRow>(
  rows: readonly T[] | undefined,
  candidate: TdsResubmitCandidate
): T | undefined {
  return (rows ?? []).find(
    row =>
      row.tds_status !== STORED_STATUS.rejected &&
      row.client_status === CLIENT_STATUS.rejected &&
      sameItemMake(row, candidate)
  );
}

/** Why a Rejected row has no make to resolve to. */
export type ResolveBlock = "notInRepository" | "noOtherMake" | "allOnProject";

/**
 * The makes a Rejected row can be resolved to (GLOSSARY "Resolve"): its TDS Item's Repository makes,
 * minus its own and minus any make of the item already on the project at any status, Rejected
 * included. Empty with the reason when there is none; a Project Custom row has no Repository makes.
 * The server refuses the rest the same way (`edit_request.py` `resolve_rejected_tds`).
 */
export function resolveMakeChoices(
  row: TdsProjectRow & { name: string },
  repositoryMakes: readonly string[],
  projectRows: readonly (TdsProjectRow & { name: string })[] | undefined
): { makes: string[]; blocked: ResolveBlock | null } {
  if (isProjectCustomId(row.tds_item_id) || repositoryMakes.length === 0) {
    return { makes: [], blocked: "notInRepository" };
  }
  const others = repositoryMakes.filter(make => make !== row.tds_make);
  if (others.length === 0) return { makes: [], blocked: "noOtherMake" };
  const onProject = new Set(
    (projectRows ?? [])
      .filter(r => r.name !== row.name && r.tds_item_id === row.tds_item_id)
      .map(r => r.tds_make)
  );
  const makes = others.filter(make => !onProject.has(make)).sort((a, b) => a.localeCompare(b));
  return { makes, blocked: makes.length ? null : "allOnProject" };
}

/**
 * The makes a Rejected Project Custom row can be resolved to, while it is named `itemName`: every
 * Makelist make (`name`) but the ones another Project Custom row of the project already holds for
 * that name (ignoring case), at any status. The row's own make stays on offer.
 */
export function customMakeChoices<M extends { name: string }>(
  row: { name: string },
  itemName: string,
  makes: readonly M[],
  projectRows: readonly (TdsProjectRow & { name: string })[] | undefined
): M[] {
  const item = foldItemName(itemName);
  const taken = new Set(
    (projectRows ?? [])
      .filter(r => r.name !== row.name && isProjectCustomId(r.tds_item_id) && foldItemName(r.tds_item_name) === item)
      .map(r => (r.tds_make ?? "").trim())
  );
  return makes.filter(m => !taken.has(m.name));
}

/** A Rejected Project Custom row's fields as Resolve edits them (`custom` + `make` on the server). */
export interface CustomResolveDraft {
  tds_item_name: string;
  work_package: string;
  category: string;
  make: string;
  tds_boq_line_item: string;
  description: string;
}

/** The stored fields of a Project Custom row the draft starts from. */
export interface CustomResolveRow extends TdsProjectRow {
  name: string;
  tds_work_package?: string | null;
  tds_category?: string | null;
  tds_boq_line_item?: string | null;
  tds_description?: string | null;
}

/** What each draft field is called in the "you changed …" note. */
export const CUSTOM_RESOLVE_FIELD_LABEL: Record<keyof CustomResolveDraft, string> = {
  tds_item_name: "item name",
  work_package: "work package",
  category: "category",
  make: "make",
  tds_boq_line_item: "BOQ line",
  description: "description",
};

/** The draft a Rejected Project Custom row's Resolve starts from: the row as stored. */
export function customResolveDraftOf(row: CustomResolveRow): CustomResolveDraft {
  return {
    tds_item_name: row.tds_item_name ?? "",
    work_package: row.tds_work_package ?? "",
    category: row.tds_category ?? "",
    make: row.tds_make ?? "",
    tds_boq_line_item: row.tds_boq_line_item ?? "",
    description: row.tds_description ?? "",
  };
}

/**
 * Whether a Rejected Project Custom row can be resolved with `draft` and, when `hasNewSheet`, a new
 * datasheet (GLOSSARY "Resolve"):
 * - `changed`: the draft fields that differ from the row, ignoring outer spaces;
 * - `complete`: a name, Work Package, Category and make;
 * - `clash`: another Project Custom row of the project with the draft's name (ignoring case) +
 *   make, at any status;
 * - `canSave`: complete, something changed (a field or the datasheet) and no clash.
 * A new datasheet is never required. The server refuses the same cases (`edit_request.py`
 * `_plan_custom_resolve`).
 */
export function customResolveCheck<T extends TdsProjectRow & { name: string }>(
  row: CustomResolveRow,
  draft: CustomResolveDraft,
  hasNewSheet: boolean,
  projectRows: readonly T[] | undefined
): { changed: (keyof CustomResolveDraft)[]; complete: boolean; clash: T | undefined; canSave: boolean } {
  const before = customResolveDraftOf(row);
  const fields = Object.keys(before) as (keyof CustomResolveDraft)[];
  const changed = fields.filter(f => draft[f].trim() !== before[f].trim());
  const complete = [draft.tds_item_name, draft.work_package, draft.category, draft.make].every(v => !!v.trim());
  const key = customItemKey(draft.tds_item_name, draft.make);
  const clash = (projectRows ?? []).find(
    r => r.name !== row.name && isProjectCustomId(r.tds_item_id) && customItemKey(r.tds_item_name, r.tds_make) === key
  );
  return { changed, complete, clash, canSave: complete && (changed.length > 0 || hasNewSheet) && !clash };
}

function sameItemMake(row: TdsProjectRow, candidate: TdsResubmitCandidate): boolean {
  if (candidate.is_project_custom) {
    return (
      isProjectCustomId(row.tds_item_id) &&
      customItemKey(row.tds_item_name, row.tds_make) === customItemKey(candidate.tds_item_name, candidate.make)
    );
  }
  return row.tds_item_id === candidate.tds_item_id && row.tds_make === candidate.make;
}

/** An item name folded for comparison: trimmed, ignoring case (`submit.py` `_name_key`). */
export function foldItemName(name?: string | null): string {
  return (name ?? "").trim().toLowerCase();
}

/**
 * Key of the Repository Entry a row matches: TDS Item + make, both exact. The backend finds the
 * entry the same way (`approve.py` `_find_entry`, `submit.py` picks), so a make differing only in
 * case or spaces is no match here either, and the screen never promises an entry approval won't find.
 * Build the lookup map with this, then pass the found entry (or undefined) to `itemStatusOf`.
 */
export function repositoryEntryKey(tdsItem?: string | null, make?: string | null): string {
  return `${tdsItem ?? ""}|${make ?? ""}`;
}

/**
 * The catalogue datasheet's state, from the matching Repository Entry (`undefined` = none):
 * - Project Custom → `--`
 * - New Make → the entry's status, otherwise Not Verified
 * - From Repository → the entry's status, otherwise `--`
 */
export function itemStatusOf(row: TdsRequestRow, entry: RepositoryEntryState | undefined): ItemStatus {
  const type = requestTypeOf(row);
  if (type === "Project Custom") return "--";
  if (entry) return entry.status === "Verified" ? "Verified" : "Not Verified";
  return type === "New Make" ? "Not Verified" : "--";
}

/** A New Make whose Repository Entry already exists: approval will ask which datasheet to keep. */
export function entryAddedSinceRequest(row: TdsRequestRow, entry: RepositoryEntryState | undefined): boolean {
  return requestTypeOf(row) === "New Make" && !!entry;
}

/**
 * A New Make whose Repository Entry already exists: which datasheet approval keeps. Pinned to
 * `approve.py` by a parity test.
 * - `repository`: keep the entry's sheet; the project row switches to it.
 * - `request`: the sheet sent with the request becomes the entry's sheet from now on.
 */
export const DATASHEET_CHOICE = {
  repository: "repository",
  request: "request",
} as const;
export type DatasheetChoice = (typeof DATASHEET_CHOICE)[keyof typeof DATASHEET_CHOICE];

/**
 * The file name a stored datasheet URL names, for display: the `file_name` query value of a
 * cloud-storage URL, else the last path segment. Blank for no URL.
 */
export function datasheetFileName(url?: string | null): string {
  if (!url) return "";
  const [path, query = ""] = url.split("?");
  const named = new URLSearchParams(query).get("file_name");
  if (named) return named;
  return decodeURIComponent(path.split("/").pop() ?? "");
}

/**
 * The status TDS History shows. New reads Pending. A blank status also reads Pending, as it always
 * has, though the Pending filter (`storedStatusesFor`) cannot match it: every send writes a status
 * (`submit.py`), and no stored row is blank.
 */
export function historyStatusOf(status?: string | null): HistoryStatus {
  if (status === STORED_STATUS.approved || status === STORED_STATUS.rejected) return status;
  return "Pending";
}

/**
 * The words a user sees for each History status. Approved reads "Approved by Admin" so it is never
 * mistaken for the client's decision (Client Status, ADR-0025 Amendment B). Filter state and stored
 * values keep the short `HistoryStatus`; only what is shown or exported goes through this. The
 * Handover print reads the same words from `api/tds/status_label.py`, pinned by a parity test.
 */
export const HISTORY_STATUS_LABEL = {
  Pending: "Pending",
  Approved: "Approved by Admin",
  Rejected: "Rejected",
} as const satisfies Record<HistoryStatus, string>;

/** What a row's stored `tds_status` reads as on screen and in exports. */
export function historyStatusLabel(status?: string | null): string {
  return HISTORY_STATUS_LABEL[historyStatusOf(status)];
}

/**
 * The stored `tds_status` values a History Status filter selection matches. Pending includes New.
 * The table's filter state holds these stored values, so the list fetch, the export and the other
 * facets' cross-filter all match New rows without knowing about this rule.
 */
export function storedStatusesFor(selected: string[]): string[] {
  return selected.flatMap(s =>
    s === STORED_STATUS.pending ? [STORED_STATUS.pending, STORED_STATUS.newMake] : [s]
  );
}

/** The shown statuses a stored-status filter value stands for, once each: the inverse of `storedStatusesFor`. */
export function historyStatusesIn(filterValue: unknown): HistoryStatus[] {
  if (!Array.isArray(filterValue)) return [];
  return [...new Set(filterValue.map(v => historyStatusOf(String(v))))];
}

// ── Client Status (ADR-0025 Amendment B) ────────────────────────────────────────────────────────
// The client's answer on an Admin-approved row, stored beside `tds_status` (which stays Approved).
// Written only by `api/tds/client_status.set_client_status`.

/** Stored `client_status` values; blank means the client has not answered. Pinned to `submit.py`. */
export const CLIENT_STATUS = {
  approved: "Approved by Client",
  rejected: "Rejected by Client",
} as const;
export type ClientStatus = (typeof CLIENT_STATUS)[keyof typeof CLIENT_STATUS];

/** The `action` argument of `set_client_status`. Pinned to `client_status.py`. */
export const CLIENT_STATUS_ACTION = {
  markApproved: "mark_approved",
  markRejected: "mark_rejected",
  clear: "clear",
} as const;
export type ClientStatusAction = (typeof CLIENT_STATUS_ACTION)[keyof typeof CLIENT_STATUS_ACTION];

/** The fields of a Project TDS row the Client Status rules read. */
export interface ClientStatusRow extends TdsRequestRow {
  client_status?: string | null;
}

/** A row's Client Status and its stamp: who marked it, when, and the client's reason. */
export interface ClientStatusFields {
  client_status?: string | null;
  client_status_by?: string | null;
  client_status_on?: string | null;
  client_rejection_reason?: string | null;
}

/**
 * Who marked a row's Client Status, as screens and exports name them: the user's full name from
 * `names` (user id → full name), else the stored user id; blank when nobody has marked it.
 */
export function clientStatusMarkedBy(
  row: Pick<ClientStatusFields, "client_status_by">,
  names: ReadonlyMap<string, string>
): string {
  const user = row.client_status_by;
  if (!user) return "";
  return names.get(user) || user;
}

/** A stored date-time (a Client Status stamp, a row's creation) as TDS screens and exports show it. */
export function formatTdsStamp(value?: string | null): string {
  return value ? format(new Date(value), "dd-MMM-yyyy HH:mm") : "";
}

/** The TDS History page's tabs. Every row sits in exactly one (`historyTabOf`). */
export type HistoryTab = "history" | "approvedByClient" | "rejectedByClient";
export const HISTORY_TABS: readonly { value: HistoryTab; label: string }[] = [
  { value: "history", label: "TDS History" },
  { value: "approvedByClient", label: CLIENT_STATUS.approved },
  { value: "rejectedByClient", label: CLIENT_STATUS.rejected },
];

/** The tab a row belongs to: its Client Status's tab, or TDS History while the client has not answered. */
export function historyTabOf(row: ClientStatusRow): HistoryTab {
  if (row.client_status === CLIENT_STATUS.approved) return "approvedByClient";
  if (row.client_status === CLIENT_STATUS.rejected) return "rejectedByClient";
  return "history";
}

/**
 * The list filter that selects exactly one tab's rows on the server, the same rows `historyTabOf`
 * puts there. `is not set` matches NULL and blank, so rows from before Client Status existed land in
 * TDS History.
 */
export function historyTabFilters(tab: HistoryTab): [string, string, string][] {
  if (tab === "approvedByClient") return [["client_status", "=", CLIENT_STATUS.approved]];
  if (tab === "rejectedByClient") return [["client_status", "=", CLIENT_STATUS.rejected]];
  return [["client_status", "is", "not set"]];
}

/** One project's rows in one tab: the filter the tab's table and its count badge both send. */
export function projectHistoryTabFilters(projectId: string, tab: HistoryTab): [string, string, string][] {
  return [["tdsi_project_id", "=", projectId], ...historyTabFilters(tab)];
}

/**
 * A row that can take a Client Status: an Admin-approved one, answered or not (an answered row can
 * be switched). Pending, New and Rejected rows can't; the server refuses them the same way.
 */
export function isClientStatusMarkable(row: ClientStatusRow): boolean {
  return row.tds_status === STORED_STATUS.approved;
}

/**
 * A row the client has answered can't be deleted by anyone until an Admin clears its Client Status.
 * The server refuses it the same way (`Project TDS Item List` `on_trash`, parity-pinned).
 */
export function isDeleteLocked(row: ClientStatusRow): boolean {
  return !!row.client_status;
}

/**
 * The Client Status actions a tab's toolbar offers for ticked rows.
 * - TDS History: the two marks.
 * - A client tab: the switch to the other answer, then Clear (Admin only), which sends the rows back
 *   to TDS History.
 * `canMark` is Admin or PMO Executive (the server's `MARK_PROFILES`); `canClear` is Admin only. The
 * server re-checks both.
 */
export function clientStatusActionsFor(
  tab: HistoryTab,
  rights: { canMark: boolean; canClear: boolean }
): ClientStatusAction[] {
  if (!rights.canMark) return [];
  if (tab === "history") return [CLIENT_STATUS_ACTION.markApproved, CLIENT_STATUS_ACTION.markRejected];
  const clear = rights.canClear ? [CLIENT_STATUS_ACTION.clear] : [];
  if (tab === "approvedByClient") return [CLIENT_STATUS_ACTION.markRejected, ...clear];
  return [CLIENT_STATUS_ACTION.markApproved, ...clear];
}

// ── Download TDS PDF dialog ─────────────────────────────────────────────────────────────────────
// Shared by the project TDS page and Handover Documents. The user ticks statuses and packages in
// the order they should print; these helpers turn the ticks into the printed order.

/** The statuses the PDF dialog offers, in the order it lists them. *Rejected by Client* is never one. */
export const PDF_STATUS = {
  approvedByClient: CLIENT_STATUS.approved,
  /** Admin-approved, and the client has not answered yet. */
  approvedByAdmin: HISTORY_STATUS_LABEL.Approved,
  pending: "Pending",
} as const;
export type PdfStatus = (typeof PDF_STATUS)[keyof typeof PDF_STATUS];
export const PDF_STATUSES: readonly PdfStatus[] = [
  PDF_STATUS.approvedByClient,
  PDF_STATUS.approvedByAdmin,
  PDF_STATUS.pending,
];

/**
 * The one PDF status a row prints under, or null when the dialog never offers it. The buckets are
 * disjoint, so no row prints twice:
 * - *Approved by Client* → Approved by Client
 * - *Rejected by Client* → never
 * - Approved, no Client Status → Approved by Admin
 * - Rejected (by the Admin) → never
 * - anything else waiting (Pending, New, a legacy blank) → Pending, as TDS History shows it
 */
export function pdfStatusOf(row: ClientStatusRow): PdfStatus | null {
  if (row.client_status === CLIENT_STATUS.approved) return PDF_STATUS.approvedByClient;
  if (row.client_status === CLIENT_STATUS.rejected) return null;
  const shown = historyStatusOf(row.tds_status);
  if (shown === STORED_STATUS.approved) return PDF_STATUS.approvedByAdmin;
  if (shown === STORED_STATUS.rejected) return null;
  return PDF_STATUS.pending;
}

/**
 * The statuses ticked when the dialog opens, per caller.
 * - `tdsPage`: client-approved sheets only, the default PDF for the client.
 * - `handover`: both Approved choices, so saved ticks on Admin-approved rows stay visible and in the binder.
 */
export const PDF_DEFAULT_STATUSES = {
  tdsPage: [PDF_STATUS.approvedByClient],
  handover: [PDF_STATUS.approvedByClient, PDF_STATUS.approvedByAdmin],
} as const satisfies Record<string, readonly PdfStatus[]>;

/**
 * The item ticks the dialog opens with.
 * - nothing saved (`undefined`, the TDS page): every row the dialog offers
 * - saved ticks (Handover's `form_data.selected`): those whose row the dialog still offers, so a tick
 *   on a row the client later rejected, or the Admin rejected, is dropped
 */
export function pdfSeedTicks(rows: readonly PdfRow[], saved: readonly string[] | undefined): Set<string> {
  const offered = rows.filter(row => pdfStatusOf(row) !== null).map(row => row.name);
  if (saved === undefined) return new Set(offered);
  const keep = new Set(saved);
  return new Set(offered.filter(name => keep.has(name)));
}

/**
 * The statuses ticked when the dialog opens: the caller's `defaults`, then, in the dialog's order,
 * each other status a saved tick's row prints under. A saved tick on a Pending row (Handover) then
 * shows, and the next save or export keeps it instead of dropping it unseen.
 */
export function pdfSeedStatuses(
  rows: readonly PdfRow[],
  saved: readonly string[] | undefined,
  defaults: readonly PdfStatus[]
): PdfStatus[] {
  const keep = new Set(saved ?? []);
  const needed = new Set(rows.filter(row => keep.has(row.name)).map(pdfStatusOf));
  return [...defaults, ...PDF_STATUSES.filter(status => !defaults.includes(status) && needed.has(status))];
}

/**
 * Tick or untick one choice in an ordered checklist. A new tick goes last, so a choice's number
 * (index + 1) is the order it was ticked in; unticking moves the later ticks up one.
 */
export function toggleTick<T>(ticks: readonly T[], value: T): T[] {
  return ticks.includes(value) ? ticks.filter(t => t !== value) : [...ticks, value];
}

/** The fields of a Project TDS row the PDF ordering reads. */
export interface PdfRow extends ClientStatusRow {
  name: string;
  tds_work_package?: string | null;
  tds_category?: string | null;
  tds_item_name?: string | null;
}

/** One package's rows inside a status group of the PDF. */
export interface PdfPackageGroup<T> {
  package: string;
  rows: T[];
}

/** One ticked status's part of the PDF: its packages in print order. */
export interface PdfStatusGroup<T> {
  status: PdfStatus;
  packages: PdfPackageGroup<T>[];
}

/** The package a row prints under. */
export function pdfPackageOf(row: PdfRow): string {
  return row.tds_work_package || "Unknown";
}

const foldedField = (value?: string | null) => (value ?? "").toLowerCase();

/** Within a package: category, then item name, ignoring case, as the PDF has always printed. */
function byCategoryThenName(a: PdfRow, b: PdfRow): number {
  const cat = foldedField(a.tds_category).localeCompare(foldedField(b.tds_category));
  return cat || foldedField(a.tds_item_name).localeCompare(foldedField(b.tds_item_name));
}

/**
 * A non-Admin may only preview a PDF holding Pending sheets, so none is downloaded by mistake. An
 * Admin may always download.
 */
export function isPdfPreviewOnly(statuses: readonly PdfStatus[], isAdmin: boolean): boolean {
  return !isAdmin && statuses.includes(PDF_STATUS.pending);
}

/**
 * The empty state's one-click "Tick Approved by Admin": offered when Approved by Client is ticked
 * but the client has approved nothing, nothing else ticked has rows to print, and Approved by Admin
 * (not yet ticked) has rows. An older project starts here.
 */
export function offersTickApprovedByAdmin(rows: readonly PdfRow[], statuses: readonly PdfStatus[]): boolean {
  if (!statuses.includes(PDF_STATUS.approvedByClient) || statuses.includes(PDF_STATUS.approvedByAdmin)) return false;
  const printed = rows.map(pdfStatusOf);
  return (
    !printed.some(status => status !== null && statuses.includes(status)) &&
    printed.includes(PDF_STATUS.approvedByAdmin)
  );
}

/** The packages the dialog offers to tick: those the ticked statuses have rows in, A to Z. */
export function pdfPackagesFor(rows: readonly PdfRow[], statuses: readonly PdfStatus[]): string[] {
  const offered = rows.filter(row => {
    const status = pdfStatusOf(row);
    return status !== null && statuses.includes(status);
  });
  return [...new Set(offered.map(pdfPackageOf))].sort();
}

/**
 * The order the PDF prints in: the ticked statuses in tick order, each with its packages, each with
 * its rows. With no package ticked, a status prints every package it has, A to Z; otherwise only the
 * ticked packages it has, in tick order. A ticked status with nothing to print keeps its group with no
 * packages, so the dialog can say so. Each row lands in one status (`pdfStatusOf`), so none prints
 * twice; the rows go to the export in exactly this order.
 */
export function pdfPrintOrder<T extends PdfRow>(
  rows: readonly T[],
  statuses: readonly PdfStatus[],
  packages: readonly string[]
): PdfStatusGroup<T>[] {
  return [...new Set(statuses)].map(status => {
    const byPackage = new Map<string, T[]>();
    for (const row of rows) {
      if (pdfStatusOf(row) !== status) continue;
      const pkg = pdfPackageOf(row);
      byPackage.set(pkg, [...(byPackage.get(pkg) ?? []), row]);
    }
    const order = packages.length ? packages.filter(p => byPackage.has(p)) : [...byPackage.keys()].sort();
    return {
      status,
      packages: [...new Set(order)].map(pkg => ({ package: pkg, rows: byPackage.get(pkg)!.sort(byCategoryThenName) })),
    };
  });
}

// ── Import TDS from Other Project ───────────────────────────────────────────────────────────────
// Rows ticked on another project's TDS list go into the Create New Request cart as new requests, and
// are sent through `submit_tds_request` with its usual checks. These rules decide which source rows
// can be imported and what cart row each becomes; the server re-checks every duplicate on Send.

/** A source project's row, as `api/tds/import_rows.get_import_rows` returns it. */
export interface ImportSourceRow {
  name: string;
  tds_item_id?: string | null;
  tds_item_name?: string | null;
  tds_make?: string | null;
  tds_status?: string | null;
  client_status?: string | null;
  tds_request_id?: string | null;
  tds_work_package?: string | null;
  tds_category?: string | null;
  tds_description?: string | null;
  /** The TDS Item + make has a Repository Entry today. */
  in_repository: boolean;
  /** The row owns its datasheet File (a New Make or Project Custom upload), so it can be copied. */
  own_datasheet: boolean;
  /** The TDS Item's current name and Work Package, and the entry's datasheet: what a pick takes. */
  item_name?: string | null;
  item_work_package?: string | null;
  entry_attachment?: string | null;
}

/** What an imported row is sent as. */
export type ImportKind = "pick" | "newMake" | "custom";

/** Why a source row can't be imported. */
export type ImportBlock =
  | "legacy"
  | "notInRepository"
  | "itemGone"
  | "datasheetMissing"
  | "adminOnly"
  | "inCart"
  | "onProject"
  | "clientRejected";

/** The words the dialog shows on a greyed-out row. An old (legacy) row is not listed at all. */
export const IMPORT_BLOCK_LABEL: Record<ImportBlock, string> = {
  legacy: "Old row (before Aug 2026)",
  notInRepository: "No longer in TDS Repository",
  itemGone: "TDS Item no longer exists",
  datasheetMissing: "Datasheet missing",
  adminOnly: "Admin/PMO only",
  inCart: "Already in cart",
  onProject: "Already on this project",
  clientRejected: "Rejected by Client on this project",
};

/** A cart row as the import rules compare it: picked by hand, requested, or imported. */
export interface ImportCartEntry {
  tds_item_id?: string | null;
  tds_item_name?: string | null;
  make?: string | null;
  is_project_custom?: boolean;
}

/** The target project's rows and cart, and whether the importer may request New Makes / Project Custom items. */
export interface ImportContext<T extends TdsProjectRow & ClientStatusRow & { name: string }> {
  canRequestNew: boolean;
  projectRows: readonly T[] | undefined;
  cart: readonly ImportCartEntry[];
}

/**
 * Whether one source row can be imported (`importVerdict`): what it imports as (`kind`, null when nothing), the
 * first reason it can't (`block`, null when it can), and the Rejected row it replaces on Send.
 */
export interface ImportVerdict<T> {
  kind: ImportKind | null;
  block: ImportBlock | null;
  /** The Rejected (by Admin) row of the target project the import replaces on Send. */
  replaces: T | undefined;
}

/** A row from before August 2026: its id is an old `ITEM-` / `CUS-` one (or none), which matches nothing. */
function isLegacyImportRow(row: ImportSourceRow): boolean {
  const id = row.tds_item_id ?? "";
  return !isProjectCustomId(id) && (!id || id.startsWith("ITEM-") || id.startsWith("CUS-"));
}

/**
 * What a source row imports as, whatever its status (which is never carried over):
 * - a `PCUS-` row → a Project Custom request;
 * - TDS Item + make in the Repository today → a pick (a New Make approved since is one too);
 * - otherwise a waiting New Make, or a row that still owns its sheet → a New Make request;
 * - otherwise no longer in the Repository (null).
 */
function importKindOf(row: ImportSourceRow): ImportKind | null {
  if (isProjectCustomId(row.tds_item_id)) return "custom";
  if (row.in_repository) return "pick";
  if (row.tds_status === STORED_STATUS.newMake || row.own_datasheet) return "newMake";
  return null;
}

function importCandidateOf(row: ImportSourceRow, kind: ImportKind): TdsResubmitCandidate {
  return {
    tds_item_id: kind === "custom" ? "" : row.tds_item_id,
    tds_item_name: row.tds_item_name,
    make: row.tds_make,
    is_project_custom: kind === "custom",
  };
}

function importKey(entry: ImportCartEntry): string {
  return entry.is_project_custom
    ? `custom|${customItemKey(entry.tds_item_name, entry.make)}`
    : `item|${entry.tds_item_id ?? ""}|${entry.make ?? ""}`;
}

/**
 * The request type an Import dialog row comes in as, for its badge (the cart's own badge: "Project Custom",
 * "New Make"); null for a Repository pick, which has none.
 */
export function importRequestType(kind: ImportKind | null): RequestType | null {
  if (kind === "custom") return "Project Custom";
  if (kind === "newMake") return "New Make";
  return null;
}

/** A project's TDS setup (`Project TDS Setting`, named by its project id) as the Import dialog's source list reads it. */
export interface ImportSourceSetting {
  name: string;
  tds_project_name?: string | null;
}

/**
 * The Import dialog's source projects: every project with a TDS setup except the one being imported into, shown by
 * its project name (its id when the setup has no name), in the order given (owner, 2026-12-04).
 */
export function importSourceProjectOptions(
  settings: readonly ImportSourceSetting[] | undefined,
  currentProject: string
): { value: string; label: string }[] {
  return (settings ?? [])
    .filter(s => s.name !== currentProject)
    .map(s => ({ value: s.name, label: s.tds_project_name || s.name }));
}

/** A source row's status as its own project shows it in the Import dialog: the client's answer when there is one. */
export function importSourceStatusLabel(row: ImportSourceRow): string {
  return row.client_status === CLIENT_STATUS.approved || row.client_status === CLIENT_STATUS.rejected
    ? row.client_status
    : historyStatusLabel(row.tds_status);
}

/**
 * Whether a source row can be imported into this project's cart, and what it replaces. Blocks, first that
 * applies: an old id; no longer in the Repository; a request whose datasheet is missing; a request when the
 * importer is not Admin / Developer / PMO Executive; the same item + make already in the cart; already live on
 * this project (any status but Rejected, *Rejected by Client* named apart). A Rejected (by Admin) row here for
 * the same item + make is replaced on Send, as a resubmit is.
 */
export function importVerdict<T extends TdsProjectRow & ClientStatusRow & { name: string }>(
  row: ImportSourceRow,
  ctx: ImportContext<T>
): ImportVerdict<T> {
  const blocked = (block: ImportBlock, kind: ImportKind | null = null): ImportVerdict<T> => ({
    kind,
    block,
    replaces: undefined,
  });
  if (isLegacyImportRow(row)) return blocked("legacy");
  // A row whose TDS Item was deleted since (the server sends no current name for it). Send would refuse the whole
  // cart ("TDS Item … not found"), so it is greyed here. A Project Custom row has no TDS Item by design.
  if (!isProjectCustomId(row.tds_item_id) && row.item_name === null) return blocked("itemGone");
  const kind = importKindOf(row);
  if (!kind) return blocked("notInRepository");
  if (kind !== "pick" && !row.own_datasheet) return blocked("datasheetMissing", kind);
  if (kind !== "pick" && !ctx.canRequestNew) return blocked("adminOnly", kind);
  const candidate = importCandidateOf(row, kind);
  const key = importKey(candidate);
  if (ctx.cart.some(entry => importKey(entry) === key)) return blocked("inCart", kind);
  const live = liveRowFor(ctx.projectRows, candidate);
  if (live) return blocked(live.client_status === CLIENT_STATUS.rejected ? "clientRejected" : "onProject", kind);
  return { kind, block: null, replaces: rejectedRowFor(ctx.projectRows, candidate) };
}

/** The cart row an importable source row becomes, before any datasheet copy: a new request with an empty BOQ Ref. */
export function importedCartRow(row: ImportSourceRow, kind: ImportKind, replaces?: { name: string }) {
  const isPick = kind === "pick";
  const isCustom = kind === "custom";
  return {
    tds_item_id: isCustom ? "" : row.tds_item_id ?? "",
    // A pick or New Make takes the TDS Item's name and package today; the server stores them from it too.
    tds_item_name: (isCustom ? row.tds_item_name : row.item_name ?? row.tds_item_name) ?? "",
    make: row.tds_make ?? "",
    work_package: (isCustom ? row.tds_work_package : row.item_work_package ?? row.tds_work_package) ?? "",
    category: isCustom ? row.tds_category ?? "" : "",
    description: isPick ? "" : row.tds_description ?? "",
    tds_attachment: isPick ? row.entry_attachment ?? "" : undefined,
    tds_boq_line_item: "",
    is_new_request: !isPick,
    is_project_custom: isCustom,
    previousDocName: replaces?.name,
  };
}

/**
 * The ticked rows in tick order: the ones to add (each with its kind and the Rejected row it replaces) and the
 * ones skipped, checked one after another so a second row for an item + make the batch already added is
 * skipped as already in the cart.
 */
export function planImport<T extends TdsProjectRow & ClientStatusRow & { name: string }>(
  ticked: readonly ImportSourceRow[],
  ctx: ImportContext<T>
): {
  add: { source: ImportSourceRow; kind: ImportKind; replaces: T | undefined }[];
  skipped: { source: ImportSourceRow; block: ImportBlock }[];
} {
  const cart = [...ctx.cart];
  const add: { source: ImportSourceRow; kind: ImportKind; replaces: T | undefined }[] = [];
  const skipped: { source: ImportSourceRow; block: ImportBlock }[] = [];
  for (const source of ticked) {
    const verdict = importVerdict(source, { ...ctx, cart });
    if (verdict.block || !verdict.kind) {
      skipped.push({ source, block: verdict.block ?? "notInRepository" });
      continue;
    }
    add.push({ source, kind: verdict.kind, replaces: verdict.replaces });
    cart.push(importCandidateOf(source, verdict.kind));
  }
  return { add, skipped };
}
