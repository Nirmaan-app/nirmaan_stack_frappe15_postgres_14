/**
 * HR Lead has everything HR Executive has (owner, 2026-12-03): the Users page and user admin, the HR dashboard,
 * the HR sidebar. The server twin is `services/role_profiles.USER_ADMIN_PROFILES`.
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

import {
  HR_EXECUTIVE_PROFILE,
  HR_LEAD_PROFILE,
  USER_ADMIN_PROFILES,
  canListVendorExpenseBills,
  isHrProfile,
  isUserAdminProfile,
} from "./roles";
import { getRoleColors, ROLE_OPTIONS } from "../utils/roleColors";

const SRC = join(__dirname, "..");
const read = (rel: string): string => readFileSync(join(SRC, rel), "utf8");

describe("isUserAdminProfile (the server's role_profiles.USER_ADMIN_PROFILES)", () => {
  it.each<[string | null | undefined, boolean]>([
    ["Nirmaan Admin Profile", true],
    ["Nirmaan Software Developer Profile", true],
    ["Nirmaan PMO Executive Profile", true],
    ["Nirmaan HR Executive Profile", true],
    ["Nirmaan HR Lead Profile", true],
    ["Nirmaan Project Lead Profile", false],
    ["Nirmaan Accountant Profile", false],
    ["Loading", false],
    ["", false],
    [null, false],
    [undefined, false],
  ])("role %j -> %s", (role, expected) => {
    expect(isUserAdminProfile(role)).toBe(expected);
  });

  it("matches the server list, profile for profile", () => {
    const py = read("../../nirmaan_stack/services/role_profiles.py");
    const line = py.split("\n").find((l) => l.startsWith("USER_ADMIN_PROFILES = ("));
    expect(line).toBeDefined();
    const names = line!
      .slice(line!.indexOf("(") + 1, line!.lastIndexOf(")"))
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);
    const constants: Record<string, string> = {
      ADMIN_PROFILE: "Nirmaan Admin Profile",
      DEVELOPER_PROFILE: "Nirmaan Software Developer Profile",
      PMO_EXECUTIVE_PROFILE: "Nirmaan PMO Executive Profile",
      HR_EXECUTIVE_PROFILE,
      HR_LEAD_PROFILE,
    };
    expect(names.map((n) => constants[n] ?? n).sort()).toEqual([...USER_ADMIN_PROFILES].sort());
  });
});

describe("isHrProfile", () => {
  it.each<[string | null | undefined, boolean]>([
    [HR_EXECUTIVE_PROFILE, true],
    [HR_LEAD_PROFILE, true],
    ["Nirmaan Admin Profile", false],
    [null, false],
  ])("role %j -> %s", (role, expected) => {
    expect(isHrProfile(role)).toBe(expected);
  });
});

describe("a Vendor's Expense Bills tab (the server's role_profiles.VENDOR_EXPENSE_BILL_PROFILES)", () => {
  it.each<[string, boolean]>([
    [HR_EXECUTIVE_PROFILE, true],
    [HR_LEAD_PROFILE, true],
    ["Nirmaan Project Lead Profile", false],
  ])("role %j -> %s", (role, expected) => {
    expect(canListVendorExpenseBills(role)).toBe(expected);
  });
});

describe("the HR Lead badge", () => {
  it("has a colour of its own: not Project Lead's, not HR Executive's, not the unknown-role grey", () => {
    const hrLead = getRoleColors(HR_LEAD_PROFILE);
    expect(hrLead.bg).toBe("bg-rose-100");
    for (const other of ["Nirmaan Project Lead Profile", HR_EXECUTIVE_PROFILE, "Nirmaan Admin Profile", "Some Unknown Profile"]) {
      expect(hrLead.bg).not.toBe(getRoleColors(other).bg);
    }
  });

  it("is offered in the role options", () => {
    expect(ROLE_OPTIONS).toContainEqual({ label: "HR Lead", value: HR_LEAD_PROFILE });
  });
});

describe("HR Lead is not left out by name (source)", () => {
  it.each([
    "pages/dashboard.tsx",
    "utils/auth/ProtectedRoute.tsx",
    "pages/users/user-profile.tsx",
    "pages/users/EditUserForm.tsx",
    "pages/users/components/UserRowActions.tsx",
    "pages/ProjectExpenses/config/projectExpensesColumns.tsx",
    "pages/NonProjectExpenses/config/nonProjectExpensesColumns.tsx",
  ])("%s names no HR Executive check of its own", (rel) => {
    expect(read(rel)).not.toContain('"Nirmaan HR Executive Profile"');
  });

  it("the sidebar gives HR Lead the same Users and Assets items", () => {
    expect(read("components/layout/NewSidebar.tsx")).toContain(
      "...([HR_EXECUTIVE_PROFILE, HR_LEAD_PROFILE].includes(role as string)",
    );
  });
});
