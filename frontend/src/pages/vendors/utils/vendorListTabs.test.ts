import { describe, expect, it } from "vitest";

import { EXPENSE_VENDOR, VENDOR_TYPES } from "@/utils/vendorTypes";
import { PO_WO_TYPE_OPTIONS, VENDOR_LIST_TABS, VIEW_PARAM, vendorsViewFromParam } from "./vendorListTabs";

describe("VENDOR_LIST_TABS: what each Vendors tab lists", () => {
  it("PO/WO Vendors lists every type but Expense Vendor; Expense Vendors lists only that type", () => {
    expect(VENDOR_LIST_TABS.po_wo.filters).toEqual([["vendor_type", "!=", EXPENSE_VENDOR]]);
    expect(VENDOR_LIST_TABS.expense.filters).toEqual([["vendor_type", "=", EXPENSE_VENDOR]]);
  });

  it("carries the labels the owner named", () => {
    expect([VENDOR_LIST_TABS.po_wo.label, VENDOR_LIST_TABS.expense.label]).toEqual(["PO/WO Vendors", "Expense Vendors"]);
  });

  it("gives each tab its own URL state and export file, so one tab's search never leaks into the other", () => {
    const tabs = Object.values(VENDOR_LIST_TABS);
    expect(new Set(tabs.map((t) => t.urlSyncKey)).size).toBe(tabs.length);
    expect(new Set(tabs.map((t) => t.exportFileName)).size).toBe(tabs.length);
    expect(VENDOR_LIST_TABS.po_wo.exportFileName).toBe("po_wo_vendors");
    expect(VENDOR_LIST_TABS.expense.exportFileName).toBe("expense_vendors");
  });
});

describe("PO_WO_TYPE_OPTIONS: the PO/WO tab's Type filter", () => {
  it("offers Material, Service and Material & Service, never Expense Vendor", () => {
    expect(PO_WO_TYPE_OPTIONS.map((o) => o.value)).toEqual(["Material", "Service", "Material & Service"]);
    expect(PO_WO_TYPE_OPTIONS.some((o) => o.value === EXPENSE_VENDOR)).toBe(false);
  });

  it("follows the Vendor types list, so a new order type shows up here too", () => {
    expect(PO_WO_TYPE_OPTIONS.length).toBe(VENDOR_TYPES.length - 1);
    expect(PO_WO_TYPE_OPTIONS.every((o) => o.label === o.value)).toBe(true);
  });
});

describe("vendorsViewFromParam: the tab opened from ?tab=", () => {
  it("no tab, or an unknown one, opens PO/WO Vendors", () => {
    for (const param of [null, undefined, "", "all", "po_wo", "EXPENSE"]) {
      expect(vendorsViewFromParam(param, true)).toBe("po_wo");
    }
  });

  it("?tab=expense opens Expense Vendors for everyone", () => {
    expect(vendorsViewFromParam(VIEW_PARAM.expense, false)).toBe("expense");
    expect(vendorsViewFromParam(VIEW_PARAM.expense, true)).toBe("expense");
  });

  it("?tab=cleanup opens the clean-up list only for a user who may see it; anyone else gets PO/WO Vendors", () => {
    expect(vendorsViewFromParam(VIEW_PARAM.cleanup, true)).toBe("cleanup");
    expect(vendorsViewFromParam(VIEW_PARAM.cleanup, false)).toBe("po_wo");
  });
});
