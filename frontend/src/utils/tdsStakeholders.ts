import { rankByTokenScore, type TokenSearchConfig } from "@/components/ui/fuzzy-search-select";
import type { TDSStakeholdersDocType } from "@/types/doctypes/TDSStakeholders";

/**
 * TDS Stakeholders: the shared list of companies the six TDS setup boxes pick from (GLOSSARY "TDS Stakeholder").
 *
 * A box takes only a picked stakeholder. The pick copies the name, and on save a new copy of the logo, into the
 * project's own Project TDS Setting fields (`api/tds/stakeholders.copy_stakeholder_logo`), so the project keeps
 * them whatever later happens to the stakeholder. A project set up before the list keeps its saved name and logo
 * until someone edits that box.
 */

/** The six setup boxes, in the dialog's order: each stakeholder's Type. Pinned to `services/tds_stakeholders.py`. */
export const STAKEHOLDER_TYPES = [
  "Client",
  "Project Manager",
  "Architect",
  "Consultant",
  "GC Contractor",
  "MEP Contractor",
] as const;
export type StakeholderType = (typeof STAKEHOLDER_TYPES)[number];

/**
 * Each Type's tag colour (Tailwind classes, written out whole so the build keeps them): the same in the TDS setup
 * boxes' menu and in the TDS Stakeholders manager.
 */
export const STAKEHOLDER_TYPE_COLORS: Record<StakeholderType, string> = {
  "Client": "bg-blue-100 text-blue-800",
  "Project Manager": "bg-purple-100 text-purple-800",
  "Architect": "bg-amber-100 text-amber-800",
  "Consultant": "bg-teal-100 text-teal-800",
  "GC Contractor": "bg-orange-100 text-orange-800",
  "MEP Contractor": "bg-green-100 text-green-800",
};

/** A tag's colour: its Type's, or grey for anything else (e.g. "Saved on this project"). */
export function stakeholderTypeColor(type: string): string {
  return STAKEHOLDER_TYPE_COLORS[type as StakeholderType] ?? "bg-gray-100 text-gray-600";
}

/** The group heading of every stakeholder whose Type is not the box's. */
export const OTHER_COMPANIES = "Other companies";

/** The company TDS setup fills MEP Contractor with on a new setup. */
export const DEFAULT_MEP_CONTRACTOR = "Nirmaan";

/** A `TDS Stakeholders` record, as the setup dialog reads it (the generated doctype type's fields it fetches). */
export type TdsStakeholder = Pick<TDSStakeholdersDocType, "name" | "stakeholder_name" | "stakeholder_type" | "logo"> &
  Partial<Pick<TDSStakeholdersDocType, "customer">> & {
    /** Every role the company has, in the setup dialog's order (`api/tds/stakeholders.get_stakeholders`). */
    types?: StakeholderType[];
  };

/**
 * A company's Types: its Types rows, or, for one saved before a company could have several, its one old Type
 * (owner, 2026-12-04).
 */
export function stakeholderTypes(stakeholder: TdsStakeholder): StakeholderType[] {
  if (stakeholder.types?.length) return stakeholder.types;
  return stakeholder.stakeholder_type ? [stakeholder.stakeholder_type as StakeholderType] : [];
}

/**
 * Where a box's logo came from, which decides what saving does with it:
 * - `stakeholder`: the picked stakeholder's, copied for the project on save;
 * - `upload`: a file chosen for this project only;
 * - `saved`: what the project already has, left alone;
 * - `none`: no logo (cleared on save).
 */
export type LogoSource = "stakeholder" | "upload" | "saved" | "none";

/** One setup box. `stakeholder` is the picked record; null for a name the project already had saved. */
export interface StakeholderBox {
  name: string;
  logo: File | string | null;
  enabled: boolean;
  stakeholder: string | null;
  logoFrom: LogoSource;
  /** The name the project had saved when the dialog opened (edit only): valid without a pick. */
  savedName?: string;
}

/** A name as the list compares it: extra spaces made one, trimmed, lower case (`fold_stakeholder_name`). */
export function foldStakeholderName(name?: string | null): string {
  return (name ?? "").replace(/\s+/g, " ").trim().toLowerCase();
}

/**
 * A row of the manager's server table with the company's Types from the full list. The table loads only the
 * company's own fields, not its Types (child rows), so without this an edit would open with the old single Type.
 */
export function withListTypes(row: TdsStakeholder, typesByName: ReadonlyMap<string, StakeholderType[]>): TdsStakeholder {
  const types = typesByName.get(row.name);
  return types?.length ? { ...row, types } : row;
}

/** One company in a setup box's menu: its name as the label, its record, and its Type tags. */
export interface StakeholderOption {
  value: string;
  label: string;
  types: string[];
  /** Null for the name a project saved before the list existed, shown until a company is picked. */
  stakeholder: TdsStakeholder | null;
}

/**
 * How a setup box searches company names: the app's fuzzy picker search (`FuzzySearchSelect`'s
 * `rankByTokenScore`), so words match in any order and as part words ("smart firm" finds "Firm S Smart Spaces").
 */
export const STAKEHOLDER_SEARCH: TokenSearchConfig = {
  searchFields: ["label"],
  partialMatch: true,
  minSearchLength: 1,
  minTokenLength: 1,
  minTokenMatches: 1,
};

/**
 * Every stakeholder, whatever its Types, for a box: those that have the box's role first under it, then the
 * rest under "Other companies". With no `query` each group runs A to Z; with one, each group keeps only the
 * companies it finds, best match first (`STAKEHOLDER_SEARCH`). An empty group is left out.
 */
export function stakeholderOptionGroups(
  stakeholders: readonly TdsStakeholder[],
  boxType: StakeholderType,
  query = ""
): { label: string; options: StakeholderOption[] }[] {
  const toOption = (s: TdsStakeholder): StakeholderOption => ({
    value: s.name,
    label: s.stakeholder_name,
    types: stakeholderTypes(s),
    stakeholder: s,
  });
  const byName = (a: StakeholderOption, b: StakeholderOption) => a.label.localeCompare(b.label);
  const search = (options: StakeholderOption[]) => rankByTokenScore(options, query, STAKEHOLDER_SEARCH);
  const has = (s: TdsStakeholder) => stakeholderTypes(s).includes(boxType);
  const own = search(stakeholders.filter(has).map(toOption).sort(byName));
  const others = search(stakeholders.filter(s => !has(s)).map(toOption).sort(byName));
  return [
    { label: boxType as string, options: own },
    { label: OTHER_COMPANIES, options: others },
  ].filter(group => group.options.length > 0);
}

/**
 * A box after picking `stakeholder`: its name, and its logo to copy on save. A logo already uploaded for this
 * project stays when the company has none of its own. The stakeholder itself is never changed by a pick.
 */
export function pickedBox(box: StakeholderBox, stakeholder: TdsStakeholder): StakeholderBox {
  const keepUpload = !stakeholder.logo && box.logoFrom === "upload";
  return {
    ...box,
    name: stakeholder.stakeholder_name,
    stakeholder: stakeholder.name,
    logo: keepUpload ? box.logo : stakeholder.logo ?? null,
    logoFrom: keepUpload ? "upload" : stakeholder.logo ? "stakeholder" : "none",
  };
}

/**
 * Whether a box offers "+ Add '<typed>' as a new stakeholder": only for a name no company in the list has, compared
 * as the server's uniqueness check compares (capitals and extra spaces ignored). A name already there must be picked.
 */
export function canAddAsNew(typed: string, stakeholders: readonly TdsStakeholder[]): boolean {
  const key = foldStakeholderName(typed);
  return !!key && !stakeholders.some(s => foldStakeholderName(s.stakeholder_name) === key);
}

/** What a setup box's menu says when the company list could not be loaded (not "No companies yet"). */
export const LIST_FAILED_MESSAGE = "Couldn't load the company list. Refresh the page; if it stays, tell an Admin.";

/**
 * What a setup box's menu says when it lists no company: that loading the list failed, or that the list is empty.
 * A failed load must not read as an empty list, or the failure stays hidden.
 */
export function companyMenuMessage(listFailed: boolean): string {
  return listFailed ? LIST_FAILED_MESSAGE : "No companies yet: type a name to add one";
}

/** The stakeholder named Nirmaan, which a new setup's MEP Contractor starts with, if the list has it. */
export function defaultMepContractor(stakeholders: readonly TdsStakeholder[]): TdsStakeholder | undefined {
  const target = foldStakeholderName(DEFAULT_MEP_CONTRACTOR);
  return stakeholders.find(s => foldStakeholderName(s.stakeholder_name) === target);
}

/**
 * Why Confirm is refused for a box, or null. An enabled box needs a picked stakeholder; a name the project
 * already had saved (set up before the list) stays valid until someone edits the box. A typed name is never a
 * pick, so it never reaches here as one.
 */
export function boxError(box: StakeholderBox): string | null {
  if (!box.enabled) return null;
  if (box.stakeholder && box.name.trim()) return null;
  if (box.savedName?.trim() && box.name === box.savedName) return null;
  return "Pick a company from the list, or add it";
}

/** What saving does with a box's logo. */
export type LogoAction =
  | { kind: "copy"; stakeholder: string }
  | { kind: "upload"; file: File }
  | { kind: "clear" }
  | { kind: "keep" };

/**
 * What saving does with a box's logo: copy a picked company's logo into the project, upload one replaced for this
 * project, keep the one the project already saved, or clear it. A switched-off box prints nothing, so its logo
 * field is left as it is: no copy is made for it and nothing is cleared.
 */
export function logoActionOf(box: StakeholderBox): LogoAction {
  if (!box.enabled) return { kind: "keep" };
  if (box.logoFrom === "upload" && box.logo instanceof File) return { kind: "upload", file: box.logo };
  if (box.logoFrom === "stakeholder" && box.stakeholder) return { kind: "copy", stakeholder: box.stakeholder };
  if (box.logoFrom === "saved" && box.logo) return { kind: "keep" };
  return { kind: "clear" };
}

/**
 * What a box's logo field is set to when its save step (`logoActionOf`) fails: a failed copy clears it, since the box
 * now names another company and must not keep the old company's logo; a failed upload leaves the saved logo
 * (`set: undefined` = leave the field alone).
 */
export function logoWhenSaveFails(action: LogoAction): { set: null | undefined } {
  return { set: action.kind === "copy" ? null : undefined };
}

// ── The TDS Stakeholders manager: list, edit and delete the shared list (owner, 2026-12-04) ─────────────────────

/**
 * The name of another company already called `name` (capitals and extra spaces ignored), or null. The edit dialog
 * says so before saving; the server's uniqueness check (`TDSStakeholders.validate`) refuses it either way.
 */
export function stakeholderNameTaken(
  name: string,
  stakeholders: readonly TdsStakeholder[],
  self: string
): string | null {
  const key = foldStakeholderName(name);
  return stakeholders.find(s => s.name !== self && foldStakeholderName(s.stakeholder_name) === key)?.stakeholder_name ?? null;
}

/** The fields the edit dialog edits besides the logo. */
export type StakeholderDraft = Pick<TdsStakeholder, "stakeholder_name"> & {
  types: StakeholderType[];
  customer: string | null;
};

/** `types` each once, in the setup dialog's order. */
export function inDialogOrder(types: readonly string[]): StakeholderType[] {
  return STAKEHOLDER_TYPES.filter(t => types.includes(t));
}

/** The fields of `draft` that differ from `original` (the name trimmed): what an edit saves. Empty when nothing changed. */
export function stakeholderChanges(original: TdsStakeholder, draft: StakeholderDraft): Partial<StakeholderDraft> {
  const changes: Partial<StakeholderDraft> = {};
  const name = draft.stakeholder_name.trim();
  if (name !== original.stakeholder_name) changes.stakeholder_name = name;
  const types = inDialogOrder(draft.types);
  if (types.join("|") !== stakeholderTypes(original).join("|")) changes.types = types;
  if ((draft.customer || null) !== (original.customer || null)) changes.customer = draft.customer || null;
  return changes;
}

/**
 * What the edit dialog's Logo field shows: the company's current logo, a newly chosen file (saved on Save), a logo
 * marked for removal (on Save), or none.
 */
export type LogoFieldState = "current" | "new" | "removed" | "none";

export function logoFieldState(current: string | null | undefined, chosen: File | null, removed: boolean): LogoFieldState {
  if (chosen) return "new";
  if (!current) return "none";
  return removed ? "removed" : "current";
}

/**
 * The manager's Type filter: the names of the companies that have any of `types` among their Types, or null when no
 * Type is picked (no filter).
 */
export function namesWithAnyType(stakeholders: readonly TdsStakeholder[], types: readonly StakeholderType[]): string[] | null {
  if (!types.length) return null;
  return stakeholders.filter(s => stakeholderTypes(s).some(t => types.includes(t))).map(s => s.name);
}

/**
 * Whether a setup box's menu row is the picker's own "+ Add '<typed>' as a new stakeholder" row (react-select's
 * creatable row, marked `__isNew__`), not a company. That row has no Types, so it is drawn on its own.
 */
export function isAddOption(option: unknown): boolean {
  return typeof option === "object" && option !== null && (option as { __isNew__?: unknown }).__isNew__ === true;
}

/**
 * The manager's table drops a load asked for while another is still running (`useServerDataTable` skips it), so a
 * Type picked quickly after another could leave the table on the first Type's result. The manager notes the filter it
 * asked for during a load (`missed`), and reloads once that load ends if the filter is still that one.
 */
export function shouldReloadMissedFilter(missed: string | null, current: string, isLoading: boolean): boolean {
  return !isLoading && missed !== null && missed === current;
}
