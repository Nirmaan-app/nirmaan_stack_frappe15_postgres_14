import { describe, expect, it } from "vitest";

import {
  isZoneWise,
  LOCATED_DOCUMENTS,
  matchingZone,
  readZones,
  shownLocation,
  withNewZones,
  withTidyLocation,
  withZoneForm,
  withZoneMoved,
  writeZones,
  zoneHasEntries,
  ZONE_DOCUMENTS,
  type HodZone,
} from "./hodZones";

// Sample entries, made up.
const INVENTORY = {
  date: "2026-11-20",
  materials: ["Detector", "MCP", "Hooter"],
  locations: [{ name: "Lobby", qty: ["6", "2", "1"] }],
};

const zoneWise = () => ({
  zoneWise: true,
  included: ["Panel"],
  zones: [
    { id: "z1", label: "Ground Floor", ...INVENTORY },
    { id: "z2", label: "First Floor", materials: ["Detector"], locations: [] },
  ],
});

describe("ZONE_DOCUMENTS", () => {
  it("names the same six documents as services/hod/zones.ZONE_DOCUMENTS", () => {
    expect([...ZONE_DOCUMENTS].sort()).toEqual([
      "attic_stock_list",
      "completion_certificate",
      "equipment_warranty",
      "inventory_list",
      "key_list",
      "maintenance_checklist",
    ]);
  });
});

describe("a document in today's shape", () => {
  it("reads as one zone holding the stored data", () => {
    const zones = readZones(INVENTORY);
    expect(zones).toHaveLength(1);
    expect(zones[0].label).toBe("Zone 1");
    expect(zones[0].form).toEqual(INVENTORY);
    expect(isZoneWise(INVENTORY)).toBe(false);
  });

  it("is written back unchanged when no zone is added", () => {
    expect(writeZones(readZones(INVENTORY))).toEqual(INVENTORY);
  });

  it("keeps today's shape after an edit", () => {
    const zones = withZoneForm(readZones(INVENTORY), 0, {
      ...INVENTORY,
      date: "2026-11-25",
    });
    expect(writeZones(zones)).toEqual({ ...INVENTORY, date: "2026-11-25" });
  });

  it("does not change the stored object", () => {
    const stored = structuredClone(INVENTORY);
    writeZones(withNewZones(readZones(stored), ["First Floor"]));
    expect(stored).toEqual(INVENTORY);
  });

  it("reads empty or odd form_data as one empty zone", () => {
    for (const value of [undefined, null, {}, [], "x", 3]) {
      const zones = readZones(value);
      expect(zones).toHaveLength(1);
      expect(zones[0].form).toEqual({});
    }
  });

  it("ignores zones stored without the zoneWise flag", () => {
    const data = { ...INVENTORY, zones: [{ id: "z1", label: "Ground Floor" }] };
    expect(isZoneWise(data)).toBe(false);
    expect(readZones(data)[0].form).toEqual(INVENTORY);
  });
});

describe("adding zones", () => {
  it("keeps the existing entries in the first zone and opens the new one empty", () => {
    const zones = withNewZones(readZones(INVENTORY), ["First Floor"]);
    expect(zones.map((z) => z.label)).toEqual(["Zone 1", "First Floor"]);
    expect(zones[0].form).toEqual(INVENTORY);
    expect(zones[1].form).toEqual({});
    expect(zones[0].id).not.toBe(zones[1].id);
  });

  it("writes two or more zones in the zone-wise shape", () => {
    const zones = withNewZones(readZones(INVENTORY), ["First Floor"]);
    zones[0] = { ...zones[0], label: "Ground Floor" };
    const out = writeZones(zones);
    expect(out.zoneWise).toBe(true);
    expect(out.zones).toEqual([
      { id: zones[0].id, label: "Ground Floor", ...INVENTORY },
      { id: zones[1].id, label: "First Floor" },
    ]);
    expect(out).not.toHaveProperty("date");
  });

  it("goes back to today's shape when deleted down to one zone", () => {
    const two = withNewZones(readZones(INVENTORY), ["First Floor"]);
    expect(writeZones(two.slice(0, 1))).toEqual(INVENTORY);
  });
});

describe("a zone-wise document", () => {
  it("reads every zone with its own form and the shared keys", () => {
    const zones = readZones(zoneWise());
    expect(zones.map((z) => [z.id, z.label])).toEqual([
      ["z1", "Ground Floor"],
      ["z2", "First Floor"],
    ]);
    expect(zones[0].form).toEqual({ ...INVENTORY, included: ["Panel"] });
    expect(zones[1].form).toEqual({
      materials: ["Detector"],
      locations: [],
      included: ["Panel"],
    });
  });

  it("round-trips to the same stored data", () => {
    expect(writeZones(readZones(zoneWise()))).toEqual(zoneWise());
  });

  it("gives an unnamed zone a default label and an id", () => {
    const zones = readZones({ zoneWise: true, zones: [{}, { label: "  " }] });
    expect(zones.map((z) => z.label)).toEqual(["Zone 1", "Zone 2"]);
    expect(zones.every((z) => z.id)).toBe(true);
  });

  it("skips broken zone entries", () => {
    const data = zoneWise();
    (data.zones as unknown[]).push("x", null);
    expect(readZones(data)).toHaveLength(2);
  });

  it("an edit to one zone leaves the others alone", () => {
    const zones = withZoneForm(readZones(zoneWise()), 1, {
      materials: ["Detector"],
      locations: [{ name: "Office", qty: ["8"] }],
      included: ["Panel"],
    });
    expect(zones[0].form).toEqual({ ...INVENTORY, included: ["Panel"] });
    expect(zones[1].form.locations).toEqual([{ name: "Office", qty: ["8"] }]);
  });

  it("a shared key changed in one zone reaches every zone and is stored once", () => {
    const zones = withZoneForm(readZones(zoneWise()), 1, {
      ...readZones(zoneWise())[1].form,
      included: ["Panel", "Detectors"],
    });
    expect(zones.map((z) => z.form.included)).toEqual([
      ["Panel", "Detectors"],
      ["Panel", "Detectors"],
    ]);
    const out = writeZones(zones);
    expect(out.included).toEqual(["Panel", "Detectors"]);
    for (const z of out.zones as Record<string, unknown>[]) {
      expect(z).not.toHaveProperty("included");
    }
  });

  it("a new zone starts with only the shared keys", () => {
    const zones = withNewZones(readZones(zoneWise()), ["Basement"]);
    expect(zones[2].form).toEqual({ included: ["Panel"] });
  });

  it("moves a zone without touching its data", () => {
    const zones = withZoneMoved(readZones(zoneWise()), 1, 0);
    expect(zones.map((z) => z.id)).toEqual(["z2", "z1"]);
    expect(zones[1].form).toEqual({ ...INVENTORY, included: ["Panel"] });
  });
});

describe("zoneHasEntries", () => {
  const zone = (form: Record<string, unknown>): HodZone => ({
    id: "z",
    label: "Zone",
    form,
  });

  it("is true when a person entered something", () => {
    expect(zoneHasEntries(zone(INVENTORY))).toBe(true);
  });

  it("is false for an empty zone, and shared keys do not count", () => {
    expect(zoneHasEntries(zone({}))).toBe(false);
    expect(zoneHasEntries(zone({ included: ["Panel"], locations: [] }))).toBe(false);
  });
});

describe("matchingZone", () => {
  const zones = readZones({
    zoneWise: true,
    zones: [
      { id: "a", label: "Ground Floor", commissioning_date: "2026-11-01" },
      { id: "b", label: "First Floor", commissioning_date: "2026-11-05" },
    ],
  });

  it("finds the zone with the same name, ignoring case and spaces", () => {
    expect(matchingZone(zones, " first floor ")?.id).toBe("b");
  });

  it("falls back to the first zone", () => {
    expect(matchingZone(zones, "Basement")?.id).toBe("a");
  });

  it("is undefined when there are no zones", () => {
    expect(matchingZone([], "Ground Floor")).toBeUndefined();
  });
});

describe("a zone's location", () => {
  const PROJECT = "MG Road, Bengaluru-Karnataka-560001";

  it("is offered on the five zone documents that print a LOCATION row, not the Completion Certificate", () => {
    expect([...LOCATED_DOCUMENTS].sort()).toEqual(
      [...ZONE_DOCUMENTS].filter((k) => k !== "completion_certificate").sort(),
    );
  });

  it("shows the project address until someone types", () => {
    expect(shownLocation(INVENTORY, PROJECT)).toBe(PROJECT);
    expect(shownLocation({ ...INVENTORY, location: "Hosur" }, PROJECT)).toBe("Hosur");
    // Emptied by the user: the box stays empty (the help text says the project address prints).
    expect(shownLocation({ location: "" }, PROJECT)).toBe("");
  });

  it("stores a different address, trimmed", () => {
    expect(withTidyLocation({ ...INVENTORY, location: "  Plot 12, SIPCOT, Hosur " }, PROJECT)).toEqual({
      ...INVENTORY,
      location: "Plot 12, SIPCOT, Hosur",
    });
  });

  it("stores nothing for an untouched, emptied or unchanged box", () => {
    for (const location of [undefined, "", "   ", PROJECT, ` ${PROJECT} `, 12]) {
      const form = location === undefined ? { ...INVENTORY } : { ...INVENTORY, location };
      expect(withTidyLocation(form, PROJECT)).toEqual(INVENTORY);
    }
  });

  it("does not change the form it is given", () => {
    const form = { ...INVENTORY, location: PROJECT };
    withTidyLocation(form, PROJECT);
    expect(form.location).toBe(PROJECT);
  });

  it("is kept per zone when two zones are stored", () => {
    const zones = withNewZones(readZones(INVENTORY), ["Warehouse"]);
    const typed = withZoneForm(zones, 1, { ...zones[1].form, location: "Hosur" });
    const stored = writeZones(typed.map((z) => ({ ...z, form: withTidyLocation(z.form, PROJECT) })));
    const back = readZones(stored);
    expect(back.map((z) => shownLocation(z.form, PROJECT))).toEqual([PROJECT, "Hosur"]);
    expect((stored.zones as Record<string, unknown>[])[0]).not.toHaveProperty("location");
  });

  it("one zone keeps it at the top level, where the PDF reads it", () => {
    const stored = writeZones(readZones({ ...INVENTORY, location: "Hosur" }));
    expect(stored).toEqual({ ...INVENTORY, location: "Hosur" });
  });
});
