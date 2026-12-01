/**
 * boqAccess.ts -- WHO SEES WHAT on the BoQ surfaces, as pure predicates.
 *
 * One home for these rules (ADR-0010 F1) rather than a role-string literal at each render site:
 * they are two DIFFERENT populations that read almost identically, and a scattered copy of
 * either is the kind of thing that gets half-updated. The role strings are the canonical
 * `role_profile` values in `utils/roleColors.ts`.
 *
 * ⚠️ THESE ARE UI GATES ONLY. The wizard endpoints and the pricing API are the real enforcement
 * layer; hiding a button or a column is a convenience, never a permission. A determined reader
 * can still call the endpoint, so do not use these to protect anything that actually matters --
 * gate it server-side as well.
 *
 * `role` arrives as the literal "Loading" / "Error" from useUserData in those states. Both fall
 * through to false with NO special case, which is the behaviour we want: withhold until the role
 * is KNOWN, because appearing late is a smaller lie than appearing and then being taken away.
 *
 * `Administrator` is checked by USER ID rather than being listed as a profile. useUserData
 * already resolves that user to the Admin profile today, but the explicit check means these stay
 * right if that ever stops being true.
 */

import { isNirmaanAdmin, UPLOAD_BOQ_ACCESS, ADMIN_PROFILE, DEVELOPER_PROFILE, isDeveloperProfile } from "@/constants/roles";

/**
 * Admins + PMO + estimation + billing.
 *
 * ⚠️ THIS IS NO LONGER THE POPULATION `PricingRoute` ADMITS. PMO Executive was added here
 * (owner request) and that guard was deliberately left alone, so the Pricing Module stays
 * Admin + estimation. Do not "restore" the equivalence by editing either one to match.
 *
 * ⚠️ THE ROUTE GUARD MUST STAY A SUPERSET OF THIS SET. `UPLOAD_BOQ_ACCESS`
 * (`constants/roles.ts`) is what actually admits a user to `/upload-boq/*`; a profile listed
 * here but missing there gets a pencil that leads straight to an Access Denied screen -- an
 * affordance that promises something the very next click refuses. The two are edited together.
 */
const BOQ_WIZARD_PROFILES: ReadonlySet<string> = new Set([
  ADMIN_PROFILE,
  DEVELOPER_PROFILE,
  "Nirmaan PMO Executive Profile",
  "Nirmaan Estimates Executive Profile",
  "Nirmaan Billing Executive Profile",
]);

/**
 * The wizard set plus the people who bill against a sheet.
 *
 * PMO arrives here by the spread, not by being listed, and that is the intended reading: you
 * cannot author a priced sheet without seeing the figures you are pricing, so anyone admitted to
 * the wizard is admitted to the commercial columns by construction.
 *
 * ⚠️ THE TWO POPULATIONS NOW COINCIDE, and the redundancy is deliberate. Billing used to be the
 * one profile here and NOT in the wizard set -- the file's original claim was that "billing reads
 * a priced sheet, it does not author one". That claim was REVERSED by the owner, so billing is
 * now in the wizard set too and the explicit entry below adds nothing to the Set.
 *
 * The two predicates stay SEPARATE anyway, because they answer different questions -- may you
 * author, versus may you see the figures -- and the populations coinciding today is a fact about
 * the current roster, not a property of the design. Collapsing them into one predicate would make
 * the next divergence impossible to express without re-splitting them.
 */
const BOQ_COMMERCIALS_PROFILES: ReadonlySet<string> = new Set([
  ...BOQ_WIZARD_PROFILES,
  "Nirmaan Billing Executive Profile",
]);

/**
 * May reach the BoQ WIZARD from the project's BoQ list -- the Action column and its pencil.
 *
 * The ROW CLICK is deliberately NOT gated by this: it opens the read-only viewer, which writes
 * nothing. What the viewer SHOWS is narrowed by `canSeeBoqCommercials` instead.
 */
export function canOpenBoqWizard(role: string | undefined, userId: string | undefined): boolean {
  if (userId === "Administrator") return true;
  return !!role && BOQ_WIZARD_PROFILES.has(role);
}

/**
 * May be SENT to the BoQ wizard hub -- i.e. would the router actually let them in.
 *
 * ⚠️ DERIVED FROM `UPLOAD_BOQ_ACCESS`, NOT A FOURTH HAND-LISTED SET. That constant IS the
 * route guard (`<RoleRoute allowed={UPLOAD_BOQ_ACCESS}>` on `/upload-boq/*`), so reading it
 * here makes drift between "we navigate them there" and "the router admits them" impossible
 * to express. Do not re-spell the membership as a local Set to save the import.
 *
 * WHY THIS EXISTS SEPARATELY FROM `canOpenBoqWizard`. That one answers "does this user get a
 * PENCIL", and is the narrower authoring set. This one answers "is a hub URL a place we may
 * send them at all", and is the wider route set -- procurement and Project Lead are in this
 * one and not that one. The pre-Won row click uses THIS: viewing a pre-Won stub is not
 * limited to the four wizard profiles, so an Accountant or Sales user can reach the BoQ list
 * on a stub, and navigating them to the hub would land them on Access Denied.
 */
export function canOpenBoqHub(role: string | undefined, userId: string | undefined): boolean {
  if (userId === "Administrator") return true;
  return !!role && UPLOAD_BOQ_ACCESS.includes(role);
}

/**
 * May add a BoQ to a WON project (owner ruling 2026-09-18): Admin only. Before Won, anyone the
 * page already offers the Upload button to may upload.
 *
 * Convenience only -- the server's `controllers/boqs.assert_can_add_boq` is the boundary (same
 * test: Administrator or the Nirmaan Admin Profile).
 */
export function canAddBoqToWonProject(role: string | undefined, userId: string | undefined): boolean {
  return isNirmaanAdmin(role, userId) || isDeveloperProfile(role);
}

/**
 * May act on a Won project's OTHER BoQs (the pencil) and move BoQs between Selected and Other
 * (the checkboxes, "Mark as Selected" / "Move to Draft") -- ADR-0037 D6/D7: Admin only. Everyone
 * else sees Other BoQs without a pencil; a row still opens the read-only viewer.
 *
 * The move itself is refused server-side for a non-Admin (`controllers/boqs.change_boq_selection`).
 * Editing an Other BoQ is NOT (ADR-0037 D8, screen only): hiding the pencil is all that stops it.
 */
export function canManageWonProjectBoqs(
  role: string | undefined,
  userId: string | undefined,
): boolean {
  return isNirmaanAdmin(role, userId) || isDeveloperProfile(role);
}

/**
 * May see a committed sheet's COMMERCIAL columns: every Rate column, every Amount column, and
 * the whole BCS cost block.
 *
 * ⚠️ WHY THESE THREE TRAVEL TOGETHER. Amount is Rate x Quantity, so a visible Amount column
 * beside a visible Quantity column DISCLOSES THE RATE by division -- hiding one without the
 * other reveals what it was meant to conceal. BCS is the internal cost, which is strictly more
 * sensitive than either. So this is ONE predicate, never three: splitting it would let a future
 * change grant Amount alone and quietly leak Rate.
 *
 * Billing is in this set and NOT in the wizard set: billing reads a priced sheet, it does not
 * author one.
 */
export function canSeeBoqCommercials(
  role: string | undefined,
  userId: string | undefined,
): boolean {
  if (userId === "Administrator") return true;
  return !!role && BOQ_COMMERCIALS_PROFILES.has(role);
}

/**
 * BCS-3 (owner R2 "1a", 24 Nov 13:54; BCS-D0 Q3 (a)): may see, type and switch on the BCS COST -- Admin (and the Software Developer, ADR-0055) and Estimates.
 *
 * NARROWER THAN `canSeeBoqCommercials`, ON PURPOSE (owner answer 1 "1a", 24 Nov 15:38): PMO and Billing see a sheet's rates and
 * amounts but not what the job costs us. The SAME population as the server's pricing-access set (`api/pricing/workbook.py`
 * `PRICING_ACCESS_SET`, which every BCS service now checks) and as `canDownloadBcsExport` -- a test pins the two client copies
 * equal on every profile, so they cannot drift. Like every predicate here it is a UI gate only; the server refuses the rest.
 * "Loading" / "Error" fall through to false: withhold until the role is known.
 */
const BCS_COST_PROFILES: ReadonlySet<string> = new Set([
  ADMIN_PROFILE,
  DEVELOPER_PROFILE,
  "Nirmaan Estimates Executive Profile",
]);

export function canSeeBcsCost(role: string | undefined, userId: string | undefined): boolean {
  if (userId === "Administrator") return true;
  return !!role && BCS_COST_PROFILES.has(role);
}
