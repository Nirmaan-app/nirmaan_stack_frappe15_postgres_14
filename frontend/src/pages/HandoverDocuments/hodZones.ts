// Zones of a handover document (ADR-0010 F4): the screen's one reader and writer of the zone-wise
// `form_data` shape. Mirrors `services/hod/zones.py`, which the PDF reads.
//
// Six documents can be filled once per ZONE of the site (Ground Floor, First Floor, ...), the way a
// Commission Report can. The zones live inside the row's existing `form_data`:
//
//   one zone (today's shape, and every document saved before zones existed)
//     { date, materials, locations }
//   two or more zones
//     { zoneWise: true, included, zones: [{ id, label, date, materials, locations }, ...] }
//
// ONE ZONE IS ALWAYS WRITTEN IN TODAY'S SHAPE, so an old document is never rewritten into a new shape and
// a document that never uses zones stays exactly as it is. `SHARED_KEYS` (the Maintenance Checklist's
// `included`, read at the top level by the binder and the library screen) are kept once for the whole
// document; every zone's form sees the same value.

import { isSaved } from "./hodRules";

/** The documents that take zones (`services/hod/index.DOCUMENTS` keys). */
export const ZONE_DOCUMENTS: ReadonlySet<string> = new Set([
  "inventory_list",
  "attic_stock_list",
  "key_list",
  "maintenance_checklist",
  "equipment_warranty",
  "completion_certificate",
]);

/** Keys that describe the whole document, not one zone. */
export const SHARED_KEYS: readonly string[] = ["included"];

/** The zone documents whose sheet prints a LOCATION row, so the dialog offers a Location box (owner
 *  2026-12-05: a zone can sit at another address than the project's). The Completion Certificate prints no
 *  address. Mirrors `zones.LOCATION_KEY` / `zones.zone_location`. */
export const LOCATED_DOCUMENTS: ReadonlySet<string> = new Set([
  "inventory_list",
  "attic_stock_list",
  "key_list",
  "maintenance_checklist",
  "equipment_warranty",
]);
const LOCATION_KEY = "location";

/** What the Location box shows: the zone's own text once someone has typed in it (even emptied), else
 *  the project's address. */
export function shownLocation(
  form: Record<string, unknown>,
  projectLocation: string,
): string {
  const typed = form[LOCATION_KEY];
  return typeof typed === "string" ? typed : projectLocation;
}

/** The form as it is stored: a location is kept ONLY when it differs from the project's address. Empty,
 *  or the project's own address, stores nothing -- so the sheet keeps following the project's address if
 *  that changes later, and an untouched document is stored exactly as before. */
export function withTidyLocation(
  form: Record<string, unknown>,
  projectLocation: string,
): Record<string, unknown> {
  const typed = form[LOCATION_KEY];
  const text = typeof typed === "string" ? typed.trim() : "";
  const out = omit(form, [LOCATION_KEY]);
  if (text && text !== projectLocation.trim()) out[LOCATION_KEY] = text;
  return out;
}

const ZONE_WISE_KEY = "zoneWise";
const ZONES_KEY = "zones";

/** One zone as the dialog edits it. `form` is what the document's form edits for that zone -- the same
 *  keys a document without zones keeps at its top level -- including the shared keys. */
export interface HodZone {
  id: string;
  label: string;
  form: Record<string, unknown>;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return !!value && typeof value === "object" && !Array.isArray(value);
}

function omit(
  data: Record<string, unknown>,
  keys: readonly string[],
): Record<string, unknown> {
  return Object.fromEntries(
    Object.entries(data).filter(([k]) => !keys.includes(k)),
  );
}

function pick(
  data: Record<string, unknown>,
  keys: readonly string[],
): Record<string, unknown> {
  return Object.fromEntries(
    Object.entries(data).filter(([k]) => keys.includes(k)),
  );
}

let zoneCounter = 0;
/** A new zone id, unique in the document; it never changes when the zone is renamed or moved. */
export function newZoneId(): string {
  zoneCounter += 1;
  return `z${Date.now().toString(36)}${zoneCounter}`;
}

/** The label a zone gets when it has none: "Zone 1", "Zone 2", ... */
export function defaultZoneLabel(index: number): string {
  return `Zone ${index + 1}`;
}

function storedZones(data: Record<string, unknown>): Record<string, unknown>[] {
  if (!data[ZONE_WISE_KEY]) return [];
  const zones = data[ZONES_KEY];
  return Array.isArray(zones) ? zones.filter(isRecord) : [];
}

/** True when the stored form is in the zone-wise shape. Mirrors `zones.is_zone_wise`. */
export function isZoneWise(formData: unknown): boolean {
  return isRecord(formData) && storedZones(formData).length > 0;
}

/** The stored form as the zones the dialog edits. A document in today's shape is ONE zone ("Zone 1")
 *  holding the stored data itself. Mirrors `zones.zone_forms`; only the default label and id differ,
 *  because the screen needs a tab name and a key where the PDF needs none. */
export function readZones(formData: unknown): HodZone[] {
  const data = isRecord(formData) ? formData : {};
  const stored = storedZones(data);
  if (!stored.length) {
    return [
      {
        id: newZoneId(),
        label: defaultZoneLabel(0),
        form: omit(data, [ZONE_WISE_KEY, ZONES_KEY]),
      },
    ];
  }
  const shared = pick(data, SHARED_KEYS);
  return stored.map((zone, i) => ({
    id: typeof zone.id === "string" && zone.id ? zone.id : newZoneId(),
    label:
      (typeof zone.label === "string" ? zone.label.trim() : "") ||
      defaultZoneLabel(i),
    form: { ...omit(zone, ["id", "label"]), ...shared },
  }));
}

/** The zones back into the stored form. One zone is written in today's shape (its label is not kept);
 *  two or more as `{zoneWise, <shared keys>, zones}`, the shared keys taken from the first zone. */
export function writeZones(zones: HodZone[]): Record<string, unknown> {
  if (zones.length <= 1) return { ...(zones[0]?.form ?? {}) };
  return {
    [ZONE_WISE_KEY]: true,
    ...pick(zones[0].form, SHARED_KEYS),
    [ZONES_KEY]: zones.map((z) => ({
      id: z.id,
      label: z.label,
      ...omit(z.form, SHARED_KEYS),
    })),
  };
}

/** Replace one zone's form. A change to a shared key reaches every zone, so they never disagree. */
export function withZoneForm(
  zones: HodZone[],
  index: number,
  form: Record<string, unknown>,
): HodZone[] {
  const shared = pick(form, SHARED_KEYS);
  return zones.map((z, i) => ({
    ...z,
    form: i === index ? form : { ...omit(z.form, SHARED_KEYS), ...shared },
  }));
}

/** Add zones with these names after the others. Each opens as an empty form of the document, holding
 *  only the shared keys. */
export function withNewZones(zones: HodZone[], labels: string[]): HodZone[] {
  const shared = pick(zones[0]?.form ?? {}, SHARED_KEYS);
  return [
    ...zones,
    ...labels.map((label) => ({ id: newZoneId(), label, form: { ...shared } })),
  ];
}

/** Move the zone at `from` to `to` (drag-and-drop on the tabs). */
export function withZoneMoved(
  zones: HodZone[],
  from: number,
  to: number,
): HodZone[] {
  const next = [...zones];
  const [moved] = next.splice(from, 1);
  if (moved) next.splice(to, 0, moved);
  return next;
}

/** Does this zone hold anything a person entered? Drives the "Delete this zone?" question. Shared keys
 *  do not count -- they belong to the whole document, not to the zone. */
export function zoneHasEntries(zone: HodZone): boolean {
  return isSaved({ form_data: omit(zone.form, SHARED_KEYS) });
}

/** The Warranty zone a Completion Certificate zone borrows its commissioning date from: the one with
 *  the same name, else the first. */
export function matchingZone(
  zones: HodZone[],
  label: string,
): HodZone | undefined {
  const want = label.trim().toLowerCase();
  return zones.find((z) => z.label.trim().toLowerCase() === want) ?? zones[0];
}
