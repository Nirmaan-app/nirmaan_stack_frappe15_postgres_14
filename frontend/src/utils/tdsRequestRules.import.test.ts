import { describe, expect, it } from "vitest";
import {
  BOQ_REF_MAX_LENGTH,
  IMPORT_BLOCK_LABEL,
  importedCartRow,
  importRequestType,
  importSourceProjectOptions,
  importSourceStatusLabel,
  importVerdict,
  planImport,
  withBoqRef,
  type ImportSourceRow,
} from "./tdsRequestRules";

describe("withBoqRef", () => {
  const cart = [
    { tds_item_name: "Made-up Damper", tds_boq_line_item: "" },
    { tds_item_name: "Made-up Valve", tds_boq_line_item: "B-2" },
  ];

  it("sets the BOQ Ref of one cart row and leaves the others as they were", () => {
    const next = withBoqRef(cart, 1, "B-2.4 chilled water");
    expect(next.map(r => r.tds_boq_line_item)).toEqual(["", "B-2.4 chilled water"]);
    expect(next[0]).toBe(cart[0]);
    expect(cart[1].tds_boq_line_item).toBe("B-2");
  });

  it("keeps at most 500 characters, the send's limit", () => {
    expect(BOQ_REF_MAX_LENGTH).toBe(500);
    const next = withBoqRef(cart, 0, "x".repeat(501));
    expect(next[0].tds_boq_line_item).toHaveLength(500);
  });
});

// ── Import TDS from Other Project ────────────────────────────────────────────────────────────────

const source = (over: Partial<ImportSourceRow> = {}): ImportSourceRow => ({
  name: "SRC-1",
  tds_item_id: "TDS-ITEM-00010",
  tds_item_name: "Old Damper Name",
  tds_make: "MakeA",
  tds_status: "Approved",
  tds_request_id: "RQ-001-01",
  tds_work_package: "Old WP",
  tds_category: "Old Category",
  tds_description: "",
  in_repository: true,
  own_datasheet: false,
  item_name: "Made-up Damper",
  item_work_package: "HVAC",
  entry_attachment: "/files/entry.pdf",
  ...over,
});

const newMake = (over: Partial<ImportSourceRow> = {}) =>
  source({ tds_status: "New", in_repository: false, own_datasheet: true, ...over });

const custom = (over: Partial<ImportSourceRow> = {}) =>
  source({
    tds_item_id: "PCUS-000003",
    tds_item_name: "Made-up Sensor",
    tds_status: "Pending",
    tds_work_package: "Electrical",
    tds_category: "Sensors",
    tds_description: "wall mounted",
    in_repository: false,
    own_datasheet: true,
    item_name: null,
    item_work_package: null,
    entry_attachment: null,
    ...over,
  });

const ctx = (over: Partial<Parameters<typeof importVerdict>[1]> = {}) => ({
  canRequestNew: false,
  projectRows: [],
  cart: [],
  ...over,
});

describe("importVerdict", () => {
  it("imports a Repository pick for anyone, whatever its source status", () => {
    for (const tds_status of ["Pending", "Approved", "Rejected", "New"]) {
      expect(importVerdict(source({ tds_status }), ctx())).toEqual({ kind: "pick", block: null, replaces: undefined });
    }
  });

  it("skips rows with old ITEM- / CUS- ids", () => {
    expect(importVerdict(source({ tds_item_id: "ITEM-000123" }), ctx()).block).toBe("legacy");
    expect(importVerdict(source({ tds_item_id: "CUS-000004" }), ctx()).block).toBe("legacy");
    expect(importVerdict(source({ tds_item_id: "" }), ctx()).block).toBe("legacy");
  });

  it("greys out a pick whose TDS Item + Make is no longer in the Repository", () => {
    const verdict = importVerdict(source({ in_repository: false }), ctx({ canRequestNew: true }));
    expect(verdict.block).toBe("notInRepository");
    expect(IMPORT_BLOCK_LABEL.notInRepository).toBe("No longer in TDS Repository");
  });

  it("imports a New Make or Project Custom row only for Admin / PMO", () => {
    expect(importVerdict(newMake(), ctx()).block).toBe("adminOnly");
    expect(importVerdict(custom(), ctx()).block).toBe("adminOnly");
    expect(IMPORT_BLOCK_LABEL.adminOnly).toBe("Admin/PMO only");
    expect(importVerdict(newMake(), ctx({ canRequestNew: true }))).toMatchObject({ kind: "newMake", block: null });
    expect(importVerdict(custom(), ctx({ canRequestNew: true }))).toMatchObject({ kind: "custom", block: null });
  });

  it("treats a rejected New Make that still owns its sheet as a New Make", () => {
    const verdict = importVerdict(newMake({ tds_status: "Rejected" }), ctx({ canRequestNew: true }));
    expect(verdict.kind).toBe("newMake");
  });

  it("imports a New Make whose make has since been approved as a plain pick, for anyone", () => {
    expect(importVerdict(newMake({ in_repository: true }), ctx())).toMatchObject({ kind: "pick", block: null });
  });

  it("greys out a New Make or Project Custom row whose datasheet is missing", () => {
    expect(importVerdict(newMake({ own_datasheet: false }), ctx({ canRequestNew: true })).block).toBe("datasheetMissing");
    expect(importVerdict(custom({ own_datasheet: false }), ctx({ canRequestNew: true })).block).toBe("datasheetMissing");
    expect(IMPORT_BLOCK_LABEL.datasheetMissing).toBe("Datasheet missing");
  });

  it("blocks an item + make already live on this project, Rejected by Client included", () => {
    const live = { name: "ROW-9", tds_item_id: "TDS-ITEM-00010", tds_item_name: "x", tds_make: "MakeA" };
    for (const tds_status of ["Pending", "New", "Approved"]) {
      expect(importVerdict(source(), ctx({ projectRows: [{ ...live, tds_status }] })).block).toBe("onProject");
    }
    const clientRejected = { ...live, tds_status: "Approved", client_status: "Rejected by Client" };
    expect(importVerdict(source(), ctx({ projectRows: [clientRejected] })).block).toBe("clientRejected");
    expect(importVerdict(source({ tds_make: "MakeB" }), ctx({ projectRows: [clientRejected] })).block).toBeNull();
  });

  it("matches a Project Custom row by name (trimmed, any case) + make", () => {
    const live = { name: "ROW-7", tds_item_id: "PCUS-000001", tds_item_name: "  made-up SENSOR ", tds_make: "MakeA", tds_status: "Pending" };
    const verdict = importVerdict(custom(), ctx({ canRequestNew: true, projectRows: [live] }));
    expect(verdict.block).toBe("onProject");
  });

  it("blocks a row already in the cart, picked by hand or imported", () => {
    const cart = [{ tds_item_id: "TDS-ITEM-00010", tds_item_name: "Made-up Damper", make: "MakeA" }];
    expect(importVerdict(source(), ctx({ cart })).block).toBe("inCart");
    expect(IMPORT_BLOCK_LABEL.inCart).toBe("Already in cart");
    const customCart = [{ tds_item_id: "", tds_item_name: "MADE-UP sensor", make: "MakeA", is_project_custom: true }];
    expect(importVerdict(custom(), ctx({ canRequestNew: true, cart: customCart })).block).toBe("inCart");
  });

  it("names the Rejected (by Admin) row here that the import replaces on Send", () => {
    const rejected = { name: "ROW-3", tds_item_id: "TDS-ITEM-00010", tds_item_name: "x", tds_make: "MakeA", tds_status: "Rejected" };
    const verdict = importVerdict(source(), ctx({ projectRows: [rejected] }));
    expect(verdict).toMatchObject({ kind: "pick", block: null });
    expect(verdict.replaces?.name).toBe("ROW-3");
  });
});

describe("importSourceStatusLabel", () => {
  it("shows a source row's status as its own project does: the client's answer first, else the History label", () => {
    expect(importSourceStatusLabel(source({ client_status: "Rejected by Client" }))).toBe("Rejected by Client");
    expect(importSourceStatusLabel(source({ client_status: "Approved by Client" }))).toBe("Approved by Client");
    expect(importSourceStatusLabel(source())).toBe("Approved by Admin");
    expect(importSourceStatusLabel(source({ tds_status: "New" }))).toBe("Pending");
  });
});

describe("importedCartRow", () => {
  it("builds a pick from the TDS Item and Repository, not the source row's copy", () => {
    expect(importedCartRow(source({ tds_status: "Rejected" }), "pick")).toEqual({
      tds_item_id: "TDS-ITEM-00010",
      tds_item_name: "Made-up Damper",
      make: "MakeA",
      work_package: "HVAC",
      category: "",
      description: "",
      tds_attachment: "/files/entry.pdf",
      tds_boq_line_item: "",
      is_new_request: false,
      is_project_custom: false,
      previousDocName: undefined,
    });
  });

  it("brings a Project Custom row's name, Work Package, Category and description, with an empty BOQ Ref", () => {
    const row = importedCartRow(custom(), "custom", { name: "ROW-3" });
    expect(row).toMatchObject({
      tds_item_id: "",
      tds_item_name: "Made-up Sensor",
      work_package: "Electrical",
      category: "Sensors",
      description: "wall mounted",
      tds_boq_line_item: "",
      is_new_request: true,
      is_project_custom: true,
      previousDocName: "ROW-3",
    });
  });

  it("keeps a New Make's TDS Item and description as a new request", () => {
    expect(importedCartRow(newMake({ tds_description: "needs sheet" }), "newMake")).toMatchObject({
      tds_item_id: "TDS-ITEM-00010",
      tds_item_name: "Made-up Damper",
      work_package: "HVAC",
      description: "needs sheet",
      is_new_request: true,
      is_project_custom: false,
    });
  });
});

describe("planImport", () => {
  it("adds ticked rows in order and skips one the batch already added", () => {
    const first = source({ name: "SRC-1", tds_status: "Rejected" });
    const again = source({ name: "SRC-2", tds_status: "Approved" });
    const other = source({ name: "SRC-3", tds_make: "MakeB" });
    const plan = planImport([first, again, other], ctx());
    expect(plan.add.map(a => a.source.name)).toEqual(["SRC-1", "SRC-3"]);
    expect(plan.skipped).toEqual([{ source: again, block: "inCart" }]);
  });

  it("counts the rows that replace a Rejected row here", () => {
    const rejected = { name: "ROW-3", tds_item_id: "TDS-ITEM-00010", tds_item_name: "x", tds_make: "MakeA", tds_status: "Rejected" };
    const plan = planImport([source(), source({ name: "SRC-3", tds_make: "MakeB" })], ctx({ projectRows: [rejected] }));
    expect(plan.add.filter(a => a.replaces).map(a => a.replaces?.name)).toEqual(["ROW-3"]);
  });
});

describe("importSourceProjectOptions", () => {
  const settings = [
    { name: "MADEUP-PROJ-00003", tds_project_name: "Made-up Office" },
    { name: "MADEUP-PROJ-00002", tds_project_name: "Made-up Mall" },
    { name: "MADEUP-PROJ-00001", tds_project_name: "" },
  ];

  it("offers each project with a TDS setup, by its name, except the one being imported into", () => {
    expect(importSourceProjectOptions(settings, "MADEUP-PROJ-00002")).toEqual([
      { value: "MADEUP-PROJ-00003", label: "Made-up Office" },
      { value: "MADEUP-PROJ-00001", label: "MADEUP-PROJ-00001" },
    ]);
  });

  it("offers nothing when no other project has a TDS setup", () => {
    expect(importSourceProjectOptions([settings[1]], "MADEUP-PROJ-00002")).toEqual([]);
    expect(importSourceProjectOptions(undefined, "MADEUP-PROJ-00002")).toEqual([]);
  });
});

describe("importRequestType (the badge on an Import dialog row)", () => {
  it("names a Project Custom and a New Make row as the cart's badge does, and a pick as nothing", () => {
    expect(importRequestType("custom")).toBe("Project Custom");
    expect(importRequestType("newMake")).toBe("New Make");
    expect(importRequestType("pick")).toBeNull();
    expect(importRequestType(null)).toBeNull();
  });
});

describe("a row whose TDS Item was deleted (walk finding, 2026-12-04)", () => {
  it("greys a New Make row whose TDS Item no longer exists, instead of letting Send refuse the whole cart", () => {
    const gone = newMake({ tds_item_id: "TDS-ITEM-00203", item_name: null, item_work_package: null });
    expect(importVerdict(gone, ctx({ canRequestNew: true })).block).toBe("itemGone");
    expect(IMPORT_BLOCK_LABEL.itemGone).toBe("TDS Item no longer exists");
  });

  it("greys a pick whose TDS Item no longer exists the same way", () => {
    const gone = source({ tds_item_id: "TDS-ITEM-00204", item_name: null, in_repository: false });
    expect(importVerdict(gone, ctx()).block).toBe("itemGone");
  });

  it("leaves a Project Custom row alone: it has no TDS Item by design", () => {
    expect(importVerdict(custom(), ctx({ canRequestNew: true })).block).toBeNull();
  });
});
