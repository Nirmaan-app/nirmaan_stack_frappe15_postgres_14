import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import {
  OTHER_COMPANIES,
  STAKEHOLDER_TYPES,
  boxError,
  canAddAsNew,
  companyMenuMessage,
  stakeholderChanges,
  stakeholderTypes,
  withListTypes,
  logoFieldState,
  namesWithAnyType,
  isAddOption,
  shouldReloadMissedFilter,
  STAKEHOLDER_TYPE_COLORS,
  stakeholderTypeColor,
  stakeholderNameTaken,
  LIST_FAILED_MESSAGE,
  defaultMepContractor,
  foldStakeholderName,
  logoActionOf,
  logoWhenSaveFails,
  pickedBox,
  stakeholderOptionGroups,
  type StakeholderBox,
  type StakeholderType,
  type TdsStakeholder,
} from "./tdsStakeholders";

const list: TdsStakeholder[] = [
  { name: "TDS-STK-00003", stakeholder_name: "Made-up Glass Co", stakeholder_type: "GC Contractor", logo: null },
  { name: "TDS-STK-00001", stakeholder_name: "Made-up Builders", stakeholder_type: "Client", logo: "/private/files/b.png" },
  { name: "TDS-STK-00002", stakeholder_name: "Another Client Ltd", stakeholder_type: "Client", logo: null },
  { name: "TDS-STK-00004", stakeholder_name: "Nirmaan", stakeholder_type: "MEP Contractor", logo: "/private/files/n.png",
    types: ["Consultant", "MEP Contractor"] },
];

const SERVICE_PY = readFileSync(resolve(__dirname, "../../../nirmaan_stack/services/tds_stakeholders.py"), "utf-8");

describe("parity with services/tds_stakeholders.py", () => {
  it("the six Types are the backend's, in order", () => {
    expect(STAKEHOLDER_TYPES).toEqual(["Client", "Project Manager", "Architect", "Consultant", "GC Contractor", "MEP Contractor"]);
    const tuple = SERVICE_PY.match(/^STAKEHOLDER_TYPES = \(([^)]*)\)/m);
    expect(tuple).toBeTruthy();
    expect([...tuple![1].matchAll(/"([^"]+)"/g)].map(m => m[1])).toEqual([...STAKEHOLDER_TYPES]);
  });

  it("a name is folded the same way: extra spaces made one, trimmed, lower case", () => {
    expect(SERVICE_PY).toMatch(/return re\.sub\(r"\\s\+", " ", name or ""\)\.strip\(\)\.lower\(\)/);
  });
});

describe("foldStakeholderName", () => {
  it("ignores capitals and extra spaces, as services/tds_stakeholders.py does", () => {
    expect(foldStakeholderName("  Made-up   BUILDERS ")).toBe("made-up builders");
  });
});

describe("stakeholderOptionGroups", () => {
  it("lists every stakeholder: the box's own Type first under its role, the rest under Other companies, A to Z", () => {
    const groups = stakeholderOptionGroups(list, "Client");
    expect(groups.map(g => g.label)).toEqual(["Client", OTHER_COMPANIES]);
    expect(groups[0].options.map(o => o.label)).toEqual(["Another Client Ltd", "Made-up Builders"]);
    expect(groups[1].options.map(o => [o.label, o.types.join(" + ")])).toEqual([
      ["Made-up Glass Co", "GC Contractor"],
      ["Nirmaan", "Consultant + MEP Contractor"],
    ]);
  });

  it("lists a company with several Types first in the box of each of them", () => {
    const own = (box: StakeholderType) => stakeholderOptionGroups(list, box)[0];
    expect([own("MEP Contractor").label, own("MEP Contractor").options.map(o => o.label)]).toEqual(["MEP Contractor", ["Nirmaan"]]);
    expect([own("Consultant").label, own("Consultant").options.map(o => o.label)]).toEqual(["Consultant", ["Nirmaan"]]);
  });

  it("reads a company saved before Types by its one old Type", () => {
    expect(stakeholderTypes(list[1])).toEqual(["Client"]);
    expect(stakeholderTypes(list[3])).toEqual(["Consultant", "MEP Contractor"]);
  });

  it("drops an empty group", () => {
    expect(stakeholderOptionGroups(list, "Architect").map(g => g.label)).toEqual([OTHER_COMPANIES]);
  });

  it("searches as the app's fuzzy picker does: words in any order, part words, groups kept", () => {
    // Plain react-select matches only an unbroken piece of the label; "glass made" is not one. Like the app's
    // fuzzy picker, a company matching only some words still shows, ranked lower ("made": Made-up Builders).
    expect(stakeholderOptionGroups(list, "Client", "glass made").map(g => [g.label, g.options.map(o => o.label)]))
      .toEqual([["Client", ["Made-up Builders"]], [OTHER_COMPANIES, ["Made-up Glass Co"]]]);
    expect(stakeholderOptionGroups(list, "Client", "BUILD").map(g => [g.label, g.options.map(o => o.label)]))
      .toEqual([["Client", ["Made-up Builders"]]]);
  });

  it("ranks a company matching every word above one matching some, inside each group", () => {
    const groups = stakeholderOptionGroups(list, "GC Contractor", "made glass");
    expect(groups.map(g => [g.label, g.options.map(o => o.label)])).toEqual([
      ["GC Contractor", ["Made-up Glass Co"]],
      [OTHER_COMPANIES, ["Made-up Builders"]],
    ]);
  });

  it("lists nothing for a name no company has, so only '+ Add' is offered", () => {
    expect(stakeholderOptionGroups(list, "Client", "zzz")).toEqual([]);
  });
});

describe("pickedBox", () => {
  it("takes the stakeholder's name and logo, to copy for the project on save", () => {
    const box: StakeholderBox = { name: "", logo: null, enabled: true, stakeholder: null, logoFrom: "none" };
    expect(pickedBox(box, list[1])).toEqual({
      name: "Made-up Builders",
      logo: "/private/files/b.png",
      enabled: true,
      stakeholder: "TDS-STK-00001",
      logoFrom: "stakeholder",
    });
  });

  it("keeps a logo uploaded for this project when the company has none", () => {
    const upload = new File(["made-up logo"], "x.png");
    const box: StakeholderBox = { name: "", logo: upload, enabled: true, stakeholder: null, logoFrom: "upload" };
    expect(pickedBox(box, list[0])).toMatchObject({ logo: upload, logoFrom: "upload", stakeholder: "TDS-STK-00003" });
  });
});

describe("defaultMepContractor", () => {
  it("is the stakeholder named Nirmaan, any case", () => {
    expect(defaultMepContractor(list)?.name).toBe("TDS-STK-00004");
    expect(defaultMepContractor([{ ...list[3], stakeholder_name: " NIRMAAN " }])?.name).toBe("TDS-STK-00004");
    expect(defaultMepContractor(list.slice(0, 3))).toBeUndefined();
  });
});

describe("canAddAsNew", () => {
  it("offers a typed name as a new stakeholder only when no company in the list has it, ignoring capitals and spaces", () => {
    expect(canAddAsNew("Made-up Tiles", list)).toBe(true);
    expect(canAddAsNew("Made-up Builders", list)).toBe(false);
    expect(canAddAsNew("  made-up   BUILDERS ", list)).toBe(false);
    expect(canAddAsNew("   ", list)).toBe(false);
  });
});

describe("boxError", () => {
  const base: StakeholderBox = { name: "", logo: null, enabled: true, stakeholder: null, logoFrom: "none" };

  it("asks an enabled box for a pick", () => {
    expect(boxError(base)).toBe("Pick a company from the list, or add it");
  });

  it("accepts a pick, a disabled box, and a name the project already had saved", () => {
    expect(boxError({ ...base, name: "Made-up Builders", stakeholder: "TDS-STK-00001" })).toBeNull();
    expect(boxError({ ...base, enabled: false })).toBeNull();
    expect(boxError({ ...base, name: "Saved Before", savedName: "Saved Before" })).toBeNull();
  });

  it("refuses a name that is neither picked nor the one the project had saved", () => {
    expect(boxError({ ...base, name: "Typed In" })).not.toBeNull();
    expect(boxError({ ...base, name: "Typed In", savedName: "Saved Before" })).not.toBeNull();
  });
});

describe("logoActionOf", () => {
  it("copies a picked stakeholder's logo, uploads a replaced one, clears a removed one, and leaves a saved one", () => {
    const file = new File(["made-up logo"], "x.png");
    expect(logoActionOf({ name: "a", logo: "/l.png", enabled: true, stakeholder: "S1", logoFrom: "stakeholder" }))
      .toEqual({ kind: "copy", stakeholder: "S1" });
    expect(logoActionOf({ name: "a", logo: file, enabled: true, stakeholder: "S1", logoFrom: "upload" }))
      .toEqual({ kind: "upload", file });
    expect(logoActionOf({ name: "a", logo: null, enabled: true, stakeholder: "S1", logoFrom: "none" }))
      .toEqual({ kind: "clear" });
    expect(logoActionOf({ name: "a", logo: "/saved.png", enabled: true, stakeholder: null, logoFrom: "saved" }))
      .toEqual({ kind: "keep" });
  });

  it("leaves a switched-off box's logo alone: no copy of a picked logo, nothing cleared", () => {
    expect(logoActionOf({ name: "a", logo: "/l.png", enabled: false, stakeholder: "S1", logoFrom: "stakeholder" }))
      .toEqual({ kind: "keep" });
    expect(logoActionOf({ name: "a", logo: null, enabled: false, stakeholder: "S1", logoFrom: "none" }))
      .toEqual({ kind: "keep" });
  });
});

describe("logoWhenSaveFails", () => {
  it("clears a box whose picked company's logo could not be copied, so it never keeps another company's logo", () => {
    expect(logoWhenSaveFails({ kind: "copy", stakeholder: "S1" })).toEqual({ set: null });
  });

  it("leaves the saved logo when a replacement upload fails, or nothing was to change", () => {
    expect(logoWhenSaveFails({ kind: "upload", file: new File(["made-up logo"], "x.png") })).toEqual({ set: undefined });
    expect(logoWhenSaveFails({ kind: "keep" })).toEqual({ set: undefined });
  });
});

describe("companyMenuMessage", () => {
  it("says the list failed to load, instead of 'No companies yet', when loading it failed", () => {
    expect(companyMenuMessage(true)).toBe(LIST_FAILED_MESSAGE);
    expect(LIST_FAILED_MESSAGE).toMatch(/Couldn't load the company list/);
    expect(companyMenuMessage(false)).toBe("No companies yet: type a name to add one");
  });
});

describe("stakeholderNameTaken", () => {
  it("finds another company with the name, capitals and extra spaces ignored, but not the one being edited", () => {
    expect(stakeholderNameTaken("  made-up   BUILDERS ", list, "TDS-STK-00003")).toBe("Made-up Builders");
    expect(stakeholderNameTaken("Made-up Builders", list, "TDS-STK-00001")).toBeNull();
    expect(stakeholderNameTaken("Made-up Tiles", list, "TDS-STK-00001")).toBeNull();
  });
});

describe("stakeholderChanges", () => {
  const original = { ...list[1], customer: null };

  it("sends only the fields that changed, the name trimmed", () => {
    expect(stakeholderChanges(original, { stakeholder_name: " Made-up Builders Pvt Ltd ", types: ["Client"], customer: null }))
      .toEqual({ stakeholder_name: "Made-up Builders Pvt Ltd" });
    expect(stakeholderChanges(original, { stakeholder_name: "Made-up Builders", types: ["GC Contractor", "Client"], customer: "CUST-0001" }))
      .toEqual({ types: ["Client", "GC Contractor"], customer: "CUST-0001" });
  });

  it("sends nothing when nothing changed", () => {
    expect(stakeholderChanges(original, { stakeholder_name: "Made-up Builders", types: ["Client"], customer: null }))
      .toEqual({});
  });
});

describe("Type tag colours", () => {
  it("gives each of the six Types its own colour, and anything else a plain grey", () => {
    const colours = STAKEHOLDER_TYPES.map(t => stakeholderTypeColor(t));
    expect(Object.keys(STAKEHOLDER_TYPE_COLORS)).toEqual([...STAKEHOLDER_TYPES]);
    expect(new Set(colours).size).toBe(STAKEHOLDER_TYPES.length);
    expect(stakeholderTypeColor("Saved on this project")).toBe("bg-gray-100 text-gray-600");
  });
});

describe("withListTypes (the manager's Edit gets the company's Types)", () => {
  it("adds the Types the full list has for a table row, which carries only the old single Type", () => {
    const row: TdsStakeholder = { name: "TDS-STK-00009", stakeholder_name: "Made-up Works", stakeholder_type: "GC Contractor", logo: null };
    const typesByName = new Map([["TDS-STK-00009", ["Project Manager", "GC Contractor"] as StakeholderType[]]]);
    expect(stakeholderTypes(withListTypes(row, typesByName))).toEqual(["Project Manager", "GC Contractor"]);
    expect(stakeholderTypes(withListTypes(row, new Map()))).toEqual(["GC Contractor"]);
  });
});

describe("logoFieldState (the edit dialog's Logo field)", () => {
  const file = new File(["made-up logo"], "new.png");

  it("shows the current logo, a newly chosen one, a removed one or none", () => {
    expect(logoFieldState("/logo.png", null, false)).toBe("current");
    expect(logoFieldState("/logo.png", file, false)).toBe("new");
    expect(logoFieldState(null, file, false)).toBe("new");
    expect(logoFieldState("/logo.png", null, true)).toBe("removed");
    expect(logoFieldState(null, null, false)).toBe("none");
    expect(logoFieldState(null, null, true)).toBe("none");
  });
});

describe("namesWithAnyType (the manager's Type filter, several Types)", () => {
  it("keeps the companies that have any of the picked Types; nothing picked keeps no filter", () => {
    expect(namesWithAnyType(list, ["Client"])).toEqual(["TDS-STK-00001", "TDS-STK-00002"]);
    expect(namesWithAnyType(list, ["GC Contractor", "Consultant"])).toEqual(["TDS-STK-00003", "TDS-STK-00004"]);
    expect(namesWithAnyType(list, ["Architect"])).toEqual([]);
    expect(namesWithAnyType(list, [])).toBeNull();
  });
});

describe("isAddOption (the box menu's '+ Add' row)", () => {
  it("tells the '+ Add' row the picker makes from what was typed apart from a company", () => {
    expect(isAddOption({ label: "+ Add 'Made-up Co' as a new stakeholder", value: "Made-up Co", __isNew__: true })).toBe(true);
    expect(isAddOption({ value: "TDS-STK-00001", label: "Made-up Builders", types: ["Client"], stakeholder: null })).toBe(false);
  });
});

describe("shouldReloadMissedFilter (the manager's Type filter, walk finding 2026-12-04)", () => {
  it("reloads once a load ends when the filter changed while it ran, which the table drops", () => {
    expect(shouldReloadMissedFilter('[["name","in",["A","B"]]]', '[["name","in",["A","B"]]]', false)).toBe(true);
    expect(shouldReloadMissedFilter('[["name","in",["A","B"]]]', '[["name","in",["A","B"]]]', true)).toBe(false);
    expect(shouldReloadMissedFilter(null, "[]", false)).toBe(false);
    expect(shouldReloadMissedFilter('[["name","in",["A"]]]', '[["name","in",["A","B"]]]', false)).toBe(false);
  });
});
