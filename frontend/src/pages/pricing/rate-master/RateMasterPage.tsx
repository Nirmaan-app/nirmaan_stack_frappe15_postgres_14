// Rate Master (RM-2) -- the read surface for the pricing helper's rate data.
//
// Owner ruling (option a): a Rate Master page beside hvac-/electrical-pricing in
// the Pricing module area, PricingRoute-guarded (UI gate; the endpoints' login
// requirement is the real enforcement). Registry-shaped disciplines (Electrical
// today). Two tabs: DATA VIEWER (the full item master) + DERIVATION (the rules
// listing -- ADP-4b, owner D8: the configurator and its figures are gone, the
// calculator prices; owner D9: the Pipelines tab is gone too).
//
// Lazy route module -- exports `Component` per the M1.59 lazy() contract.

import { useCallback, useEffect, useMemo, useState } from "react";
import { useFrappeGetCall, useFrappePostCall } from "frappe-react-sdk";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Button } from "@/components/ui/button";
import { ShieldCheck, ShieldOff } from "lucide-react";
import { useUserData } from "@/hooks/useUserData";
import { RATE_MASTER_DISCIPLINES, rateMasterPageEntry } from "./rateMasterRegistry";
import { RateMasterDataViewer } from "./RateMasterDataViewer";
// SLICE 12b(B): the impact panel and its two pure modules. The panel needs EVERY category's config,
// because a pricing input's reach is cross-category by nature (a switch/socket row is priced by three
// of them), so the page mounts the SHARED N-fetch children rather than minting a second fetcher.
import { PricingInputImpactPanel, VrfExtrasTables } from "./PricingInputImpactPanel";
import { computePricingInputReach, extrasSnapSizes } from "./pricingInputReach";
import { confirmedCandidateSkus } from "./pricingInputExact";
import { pricingInputUsedBy } from "./rateMasterSpec";
import { isPricingInputConfig } from "./rateMasterSpec";
import { RATE_MASTER_CONFIG_TARGETS, RateConfigFetcher, RateItemsFetcher, mergeItemsByName, useConfigsByCategory }
  from "@/pages/boq-wizard/rate-helper/rateHelperPlumbing";
import { exampleCrossTargets } from "./pricingInputExamples";
import type { RateMasterItem } from "./rateMasterTypes";
import { RateMasterDerivation, calculatorPageLabel } from "./RateMasterDerivation";
import { CALCULATOR_WORKBOOKS } from "../PricingCalculator";
import { isNirmaanAdmin, isDeveloperProfile } from "@/constants/roles";
import {
  FREEZE_COPY,
  UNFROZEN,
  canManageRateMasterFreeze,
  freezeBannerDetail,
  isRateMasterWriteBlocked,
  type RateMasterFreezeState,
} from "./rateMasterFreeze";
import { downloadBase64, type DownloadPayload } from "./rateMasterDownload";
import {
  DEFAULT_RATE_FILE_FORMAT, rateFileFallbackName,
  type RateFileFormat, type TwinDecision, type UploadPlan, type UploadResult,
} from "./rateMasterUpload";
import type { GetConfigResponse, GetItemsResponse } from "./rateMasterTypes";
import type { ItemUsage } from "./ItemUsageBox";
import {
  applyCsvPayload, createItemPayload, saveItemPayload,
  type CreateItemPayload, type SaveItemPatch, type SpecConfirmationReply, type SpecDecision,
} from "./rateMasterSpec";

const ITEMS_METHOD = "nirmaan_stack.api.boq.rate_master.get_rate_master_items";
const CONFIG_METHOD = "nirmaan_stack.api.boq.rate_master.get_rate_category_config";
// RM-4a: admin-only write endpoints (owner option (a) -- Estimates is READ-ONLY, controls HIDDEN).
// ADP-4b (owner D8 / D9): the Derivation inline parameter edit (`update_rate_config_param`) and the Pipelines tab's
// whole-config replace (`update_rate_config`) have no caller on this page any more; both endpoints stay server-side
// (D9 option A: `update_rate_config` one more slice).
const UPDATE_ITEM_METHOD = "nirmaan_stack.api.boq.rate_master.update_rate_master_item";
const CREATE_ITEM_METHOD = "nirmaan_stack.api.boq.rate_master.create_rate_master_item";
const DEACTIVATE_ITEM_METHOD = "nirmaan_stack.api.boq.rate_master.deactivate_rate_master_item";
// CAT-3 (R5 / R6): the Admin note edit and the "what stops working" list
const SAVE_NOTE_METHOD = "nirmaan_stack.api.boq.rate_master.save_rate_master_item_note";
const ITEM_USAGE_METHOD = "nirmaan_stack.api.boq.rate_master.rate_master_item_usage";
// SLICE 5: the two download surfaces. Both are ADMIN-gated server-side (_require_rate_admin) --
// hiding the buttons is UX; the endpoints are the boundary.
const EXPORT_CSV_METHOD = "nirmaan_stack.api.boq.rate_master.export_rate_master_csv";
const EXPORT_ASSET_METHOD = "nirmaan_stack.api.boq.rate_master.export_rate_master_asset";
// SLICE 6: the upload. TWO endpoints, never one -- the preview is READ-ONLY and the apply is the
// only writer, so a file can never be applied on arrival. Both are ADMIN-gated server-side.
const PREVIEW_CSV_METHOD = "nirmaan_stack.api.boq.rate_master.preview_rate_master_csv";
const APPLY_CSV_METHOD = "nirmaan_stack.api.boq.rate_master.apply_rate_master_csv";
// SLICE RMF-1: the deployment freeze. The two WRITES are admin-gated server-side. RM-ACCESS-1 (owner
// 2026-10-20): the READ is admin-gated server-side too, and this page calls it only for an admin.
const FREEZE_STATE_METHOD = "nirmaan_stack.api.boq.rate_master.get_rate_master_freeze";
const FREEZE_METHOD = "nirmaan_stack.api.boq.rate_master.freeze_rate_master";
const UNFREEZE_METHOD = "nirmaan_stack.api.boq.rate_master.unfreeze_rate_master";

export function RateMasterPage() {
  const [disciplineId, setDisciplineId] = useState(RATE_MASTER_DISCIPLINES[0]?.discipline ?? "");
  const discipline = useMemo(
    // SLICE 2 (owner ruling R1): the page reads ITEM categories only -- a message-only category
    // (`holds_items: false`) is fetched by the pricing surfaces but never listed here.
    () => rateMasterPageEntry(RATE_MASTER_DISCIPLINES.find((d) => d.discipline === disciplineId) ?? RATE_MASTER_DISCIPLINES[0]),
    [disciplineId]
  );
  const [categoryId, setCategoryId] = useState(discipline?.categories[0]?.category_id ?? "");

  // keep category valid when discipline changes
  const activeCategoryId = useMemo(() => {
    if (discipline?.categories.some((c) => c.category_id === categoryId)) return categoryId;
    return discipline?.categories[0]?.category_id ?? "";
  }, [discipline, categoryId]);

  const { data: itemsData, isLoading: itemsLoading, error: itemsError, mutate: mutateItems } = useFrappeGetCall<{ message: GetItemsResponse }>(
    ITEMS_METHOD,
    { discipline: disciplineId },
    disciplineId ? `rate-master-items-${disciplineId}` : null
  );
  const { data: configData, isLoading: configLoading, error: configError } = useFrappeGetCall<{ message: GetConfigResponse }>(
    CONFIG_METHOD,
    { discipline: disciplineId, category_id: activeCategoryId },
    disciplineId && activeCategoryId ? `rate-master-config-${disciplineId}-${activeCategoryId}` : null
  );

  const items = itemsData?.message?.items ?? [];
  // SLICE 12c FINISH (owner F4): which (item, rate) cells the RULES compute. It rides beside the
  // items from the SAME read, so the screen never re-derives the rule the file uses.
  const computedRateKeys = itemsData?.message?.computed_rate_keys ?? undefined;
  // SLICE 12d-2F (owner F1): the live figure those cells DISPLAY rides in its own map; `items[].rates`
  // is the stored catalogue and is what the impact panel (and every other pricing path) reads.
  const computedRates = itemsData?.message?.computed_rates ?? undefined;
  const config = configData?.message?.config ?? null;

  // RM-4a: admin gate (owner option (a)). `role` off the already-warm useUserData (the route guard warmed
  // it); the shared isNirmaanAdmin mirrors the server _is_nirmaan_admin. When false the tabs render
  // read-only (controls HIDDEN, not disabled). Server-authoritative regardless. RM-ACCESS-1: the route
  // now admits admins only, so a non-admin never reaches this page.
  // SLICE 12b(B) -- the impact panel. All configs for the discipline (the shared plumbing), the reach
  // walk memoised on [configs, items], and which input the panel is open on.
  const { configsByCategory, onConfigLoaded } = useConfigsByCategory();
  const allConfigs = useMemo(() => {
    const out: Record<string, (typeof configsByCategory) extends Map<string, infer V> ? V : never> = {} as never;
    for (const [cid, cfg] of configsByCategory) (out as Record<string, unknown>)[cid] = cfg;
    return out;
  }, [configsByCategory]);
  // VRF-3b CERT FIX (C11, 2026-11-05): the worked examples price through the product's compute, and VRF's extras read a
  // CROSS-DISCIPLINE target (the cable: Electrical wiring_cabling). Those configs and items are fetched into an
  // EXAMPLE-ONLY map: `allConfigs` / `items` (the reach walk, the badges, the used-by counts) never see them.
  const crossTargets = useMemo(() => exampleCrossTargets(allConfigs as never, disciplineId), [allConfigs, disciplineId]);
  const crossDisciplines = useMemo(() => Array.from(new Set(crossTargets.map((t) => t.discipline))).sort(), [crossTargets]);
  const { configsByCategory: crossConfigsByCategory, onConfigLoaded: onCrossConfigLoaded } = useConfigsByCategory();
  const [crossItems, setCrossItems] = useState<Map<string, RateMasterItem[]>>(() => new Map());
  const onCrossItemsLoaded = useCallback((disc: string, list: RateMasterItem[]) => {
    setCrossItems((prev) => {
      if (prev.get(disc) === list) return prev;
      const next = new Map(prev);
      next.set(disc, list);
      return next;
    });
  }, []);
  const exampleConfigs = useMemo(() => {
    if (!crossTargets.length) return allConfigs;
    const out: Record<string, unknown> = { ...allConfigs };
    for (const t of crossTargets) {
      const cfg = crossConfigsByCategory.get(t.categoryId);
      if (cfg && !(t.categoryId in out)) out[t.categoryId] = cfg;
    }
    return out as typeof allConfigs;
  }, [allConfigs, crossTargets, crossConfigsByCategory]);
  const exampleItems = useMemo(
    () => (crossDisciplines.length ? mergeItemsByName(items, ...crossDisciplines.map((d) => crossItems.get(d) ?? [])) : items),
    [items, crossDisciplines, crossItems],
  );
  const baseReach = useMemo(
    () => computePricingInputReach(allConfigs as never, items),
    [allConfigs, items],
  );
  /** the uid map the confirmer needs; the panel's own `itemsByUid` is declared further down */
  const itemsByUidForReach = useMemo(
    () => new Map(items.map((i) => [i.item_uid ?? "", i])),
    [items],
  );
  /**
   * SLICE 12c CERT FIX (U9/F3, 2026-10-05) -- the CONFIRMED untestable rows, folded into the reach so
   * the grid's `items` badge counts exactly the rows the panel lists. The confirmer runs the product
   * (one probe per candidate), which is why it lives here beside the reach memo and is memoised on
   * the same inputs: nothing else on this page can afford to recompute it per render.
   *
   * ⚠️ IT ADDS TO `distinctSkus`, NOT TO `columns`. A candidate has no stored rate column -- that is
   * what put it in the population -- so a synthetic column entry would be a fiction the exact pricer
   * would then try to read. The panel builds its own rows from `candidateSkus`.
   */
  const inputReach = useMemo(() => {
    const out: Record<string, (typeof baseReach)[string]> = {};
    for (const [id, r] of Object.entries(baseReach)) {
      const confirmed = confirmedCandidateSkus(r.candidateSkus, itemsByUidForReach,
                                               allConfigs as never, items, id);
      out[id] = confirmed.length
        ? { ...r, distinctSkus: Array.from(new Set([...r.distinctSkus, ...confirmed.map((c) => c.itemUid)])).sort() }
        : r;
    }
    return out;
  }, [baseReach, itemsByUidForReach, allConfigs, items]);
  // SLICE 12c: the DERIVED "used by", for an input whose item carries no stored copy. Computed HERE
  // because it needs EVERY category's config, exactly as `inputReach` does -- the viewer holds one.
  const derivedUsedBy = useMemo(
    () => pricingInputUsedBy(Object.values(allConfigs ?? {}) as never),
    [allConfigs],
  );
  // OWNER 2026-10-03: the used-by cell names the categories, so it needs each one's DISPLAY name --
  // built here for the same reason `derivedUsedBy` is: only the page holds every config.
  const categoryNameById = useMemo(() => {
    const out: Record<string, string> = {};
    for (const cfg of Object.values(allConfigs ?? {}) as Array<{ category_id?: string; category_display?: string }>) {
      if (cfg?.category_id) out[cfg.category_id] = cfg.category_display || cfg.category_id;
    }
    return out;
  }, [allConfigs]);
  const itemsByUid = useMemo(() => new Map(items.map((i) => [i.item_uid ?? "", i])), [items]);
  /** the pricing inputs themselves -- a flat adder prices against what the OTHERS leave behind */
  const pricingInputItems = useMemo(
    () => items.filter((i) => String(i.kind ?? "").endsWith("_pricing_input")),
    [items],
  );
  const [impactInputUid, setImpactInputUid] = useState<string | null>(null);
  const impactInput = useMemo(
    () => (impactInputUid ? items.find((i) => i.item_uid === impactInputUid) ?? null : null),
    [impactInputUid, items],
  );
  // close the panel when the category changes -- its input belongs to the category that was open
  useEffect(() => { setImpactInputUid(null); }, [activeCategoryId, disciplineId]);

  const { user_id: currentUser, role } = useUserData();
  const isAdmin = isNirmaanAdmin(role, currentUser) || isDeveloperProfile(role);
  // RMF-1: the freeze population IS the rate-master edit population (owner ruling R5), so this
  // DELEGATES to the same predicate rather than minting a second one that could drift.
  const canManageFreeze = canManageRateMasterFreeze(role, currentUser);

  const { call: callSaveItem } = useFrappePostCall(UPDATE_ITEM_METHOD);
  const { call: callCreateItem } = useFrappePostCall(CREATE_ITEM_METHOD);
  const { call: callDeactivateItem } = useFrappePostCall(DEACTIVATE_ITEM_METHOD);
  const { call: callSaveNote } = useFrappePostCall(SAVE_NOTE_METHOD);
  const { call: callItemUsage } = useFrappePostCall(ITEM_USAGE_METHOD);
  const { call: callExportCsv } = useFrappePostCall(EXPORT_CSV_METHOD);
  const { call: callExportAsset } = useFrappePostCall(EXPORT_ASSET_METHOD);
  const { call: callPreviewCsv } = useFrappePostCall(PREVIEW_CSV_METHOD);
  const { call: callApplyCsv } = useFrappePostCall(APPLY_CSV_METHOD);

  // ── RMF-1: the deployment freeze ────────────────────────────────────────────────────
  // NOT keyed on discipline: the freeze is SYSTEM-WIDE, so the same state governs every
  // discipline and category on this screen. A failed read degrades to UNFROZEN, which is
  // byte-identical to the pre-freeze screen -- the same fail-open direction the server takes,
  // and for the same reason (a transient error must not brick editing while naming a deployment
  // nobody is doing).
  // RM-ACCESS-1: a null SWR key fetches nothing, so a non-admin (refused server-side) never calls it.
  const {
    data: freezeData,
    mutate: mutateFreeze,
  } = useFrappeGetCall<{ message: RateMasterFreezeState }>(
    FREEZE_STATE_METHOD, undefined, isAdmin ? "rate-master-freeze" : null);
  const freezeState = freezeData?.message ?? UNFROZEN;
  const writesBlocked = isRateMasterWriteBlocked(freezeState);

  const { call: callFreeze } = useFrappePostCall(FREEZE_METHOD);
  const { call: callUnfreeze } = useFrappePostCall(UNFREEZE_METHOD);
  const [freezeBusy, setFreezeBusy] = useState(false);
  const [freezeErr, setFreezeErr] = useState<string | null>(null);
  const onToggleFreeze = useCallback(async () => {
    setFreezeBusy(true);
    setFreezeErr(null);
    try {
      // Read the CURRENT state to decide the direction, so a stale render cannot invert the
      // action. Both endpoints are idempotent server-side, so the worst case is a no-op.
      if (freezeState.frozen) await callUnfreeze({});
      else await callFreeze({});
      await mutateFreeze();
    } catch (e) {
      setFreezeErr(String((e as { message?: string })?.message ?? e));
    } finally {
      setFreezeBusy(false);
    }
  }, [callFreeze, callUnfreeze, freezeState.frozen, mutateFreeze]);

  // Each write refetches its collection so the viewer recomputes live (the persistence split then carries
  // edited rates into the next pricing-panel compute with no re-run).
  // SLICE 1d (owner ruling, the ONE permitted edit to these two wrappers): they RETURN the endpoint's
  // reply -- so a "needs confirmation" answer with the server's best match can reach the form -- and
  // FORWARD an optional spec_decision / spec_fingerprint. With those absent the request payload is
  // byte-identical to before (`saveItemPayload` / `createItemPayload` are pinned by test for that).
  const onSaveItem = useCallback(
    async (name: string, patch: SaveItemPatch): Promise<SpecConfirmationReply | undefined> => {
      const res = await callSaveItem(saveItemPayload(name, patch));
      await mutateItems();
      return (res as { message?: SpecConfirmationReply } | undefined)?.message;
    },
    [callSaveItem, mutateItems]
  );
  const onCreateItem = useCallback(
    async (payload: CreateItemPayload): Promise<SpecConfirmationReply | undefined> => {
      const res = await callCreateItem(createItemPayload(disciplineId, payload));
      await mutateItems();
      return (res as { message?: SpecConfirmationReply } | undefined)?.message;
    },
    [callCreateItem, disciplineId, mutateItems]
  );
  const onDeactivateItem = useCallback(
    async (name: string) => {
      await callDeactivateItem({ name });
      await mutateItems();
    },
    [callDeactivateItem, mutateItems]
  );

  // CAT-3 (R5): an Admin saves a row's note in place; the items refetch so the Notes column shows it
  const onSaveNote = useCallback(
    async (name: string, text: string) => {
      await callSaveNote({ name, item_notes: text });
      await mutateItems();
    },
    [callSaveNote, mutateItems]
  );
  // CAT-3 (R6): what stops working if a row goes (no `proposed`) or changes -- read-only, Admin-gated server-side
  const onItemUsage = useCallback(
    async (name: string, proposed?: Record<string, unknown>) => {
      const res = await callItemUsage({ name, ...(proposed ? { proposed_values: JSON.stringify(proposed) } : {}) });
      return (res as { message: ItemUsage }).message;
    },
    [callItemUsage]
  );

  // SLICE 5 -- the downloads. Both endpoints return the base64-in-JSON triple that
  // export_priced_workbook established, so ONE decoder serves both. `categoryId === null` is MODE B
  // (every category in one file). Nothing is mutated, so neither refetches.
  // SLICE 1e (owner X-a): EXCEL BY DEFAULT, CSV as the second option -- `fmt` rides to the server, which
  // builds the same columns and values either way; the server's filename wins, the fallback follows `fmt`.
  const onDownloadCsv = useCallback(
    async (categoryId: string | null, fmt: RateFileFormat = DEFAULT_RATE_FILE_FORMAT) => {
      const res = await callExportCsv({
        discipline: disciplineId,
        category_id: categoryId ?? undefined,
        fmt,
      });
      const payload = (res as { message: DownloadPayload }).message;
      downloadBase64(payload, rateFileFallbackName(categoryId, fmt));
    },
    [callExportCsv, disciplineId]
  );
  const onDownloadAsset = useCallback(
    async () => {
      const res = await callExportAsset({ discipline: disciplineId });
      const payload = (res as { message: DownloadPayload }).message;
      downloadBase64(payload, `rate_master_${disciplineId}.json`);
    },
    [callExportAsset, disciplineId]
  );
  // SLICE 6 -- the upload. The PREVIEW writes nothing, so it deliberately does NOT refetch; the
  // APPLY does, and its refetch is what makes the change visible immediately (the catalog is read
  // at runtime everywhere else too, so extraction values and helper dropdowns follow on their own
  // next read).
  // SLICE 1e: the file may be .xlsx or .csv (the server detects by content). `categoryId` is the
  // OPTIONAL hint that types a new row in a headers-only template; a file's own rows always win over
  // it server-side. Absent, the payload is byte-identical to before.
  const onPreviewCsv = useCallback(
    async (contentBase64: string, categoryId?: string | null) => {
      const res = await callPreviewCsv({
        discipline: disciplineId, content_base64: contentBase64,
        ...(categoryId ? { category_id: categoryId } : {}),
      });
      return (res as { message: UploadPlan }).message;
    },
    [callPreviewCsv, disciplineId]
  );
  const onApplyCsv = useCallback(
    async (
      contentBase64: string,
      expectedDigest: string,
      // SLICE 1d (owner ruling, the ONE permitted edit here): the user's per-row Accept / Reject answers
      // and the fingerprints of the accepted suggestions, BOTH OPTIONAL -- absent, the payload is
      // byte-identical to before (`applyCsvPayload` is pinned by test for that). The server re-derives
      // every suggestion and refuses an accept whose fingerprint is not the one the preview showed.
      decisions?: Record<number, SpecDecision>,
      acceptedFingerprints?: Record<number, string>,
      // SLICE 1e: the same optional category hint the preview sent (absent -> byte-identical payload).
      categoryId?: string | null,
      // SLICE 1f (payload channel only): the per-row Confirm / Decline answers to the duplicate warning and
      // the confirmed targets' fingerprints, BOTH OPTIONAL -- absent, the payload is byte-identical to before
      // (`applyCsvPayload` is pinned by test for that). The server re-derives every target and refuses a
      // confirm whose target differs from, or has changed since, the preview.
      twinDecisions?: Record<number, TwinDecision>,
      twinFingerprints?: Record<number, string>,
    ) => {
      // `expected_digest` is the preview's fingerprint. The server re-derives the plan and REFUSES when
      // the catalog moved underneath -- what the user confirmed is then no longer what would happen.
      const res = await callApplyCsv({
        ...applyCsvPayload(disciplineId, contentBase64, expectedDigest, decisions, acceptedFingerprints,
          twinDecisions, twinFingerprints),
        ...(categoryId ? { category_id: categoryId } : {}),
      });
      return (res as { message: UploadResult }).message;
    },
    [callApplyCsv, disciplineId]
  );
  const onUploadApplied = useCallback(() => {
    void mutateItems();
  }, [mutateItems]);

  const categoryLabel =
    config?.category_display ??
    discipline?.categories.find((c) => c.category_id === activeCategoryId)?.label ??
    activeCategoryId;
  /**
   * SLICE 12b(B) / OWNER RULING N-7 -- A CATEGORY ID MUST NEVER REACH THE SCREEN. The impact panel
   * groups by category, so it needs id -> human name for categories OTHER than the open one. Prefers
   * each config's own `category_display` (which the loaded configs carry), falls back to the registry
   * label, and only then to the id -- so a category the fetch has not returned yet degrades to
   * something readable rather than blank.
   */
  const categoryDisplayName = useCallback(
    (cid: string): string =>
      (configsByCategory.get(cid) as { category_display?: string } | undefined)?.category_display
      // ⚠️ `discipline.categories`, NEVER `RATE_MASTER_DISCIPLINES` directly. The page reads the
      // registry through `rateMasterPageEntry` ONLY (owner R1, slice 2) so a `holds_items: false`
      // category can never surface here, and `pricingCalculator.test.ts` pins that there is exactly
      // ONE raw `.find(` on the page. The filtered list is also SUFFICIENT: a message-only category
      // holds no items and no pipelines, so no pricing input can reach it.
      ?? discipline?.categories.find((c) => c.category_id === cid)?.label
      ?? cid,
    [configsByCategory, discipline],
  );

  const loading = itemsLoading || configLoading;
  const error = itemsError || configError;

  return (
    <div className="p-4 space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="text-xl font-semibold">Rate Master</h1>
        <div className="flex items-center gap-2">
          <span className="text-xs text-muted-foreground">Discipline</span>
          <Select value={disciplineId} onValueChange={setDisciplineId}>
            <SelectTrigger className="h-8 w-44"><SelectValue /></SelectTrigger>
            <SelectContent>
              {RATE_MASTER_DISCIPLINES.map((d) => (
                <SelectItem key={d.discipline} value={d.discipline}>{d.label}</SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
        <div className="flex items-center gap-2">
          <span className="text-xs text-muted-foreground">Category</span>
          <Select value={activeCategoryId} onValueChange={setCategoryId}>
            <SelectTrigger className="h-8 w-64"><SelectValue /></SelectTrigger>
            <SelectContent>
              {(discipline?.categories ?? []).map((c) => (
                <SelectItem key={c.category_id} value={c.category_id}>
                  {config?.category_id === c.category_id && config?.category_display ? config.category_display : c.label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
      </div>

      {/* ── RMF-1: the freeze CONTROL (admin-only; HIDDEN for everyone else, matching every other
          write affordance on this screen). It sits in the header row so it is reachable from ANY
          tab -- the writes it governs are on the Data Viewer (upload, row edits; ADP-4b: the Derivation and
          Pipelines config edits are gone). Approved UI item 1. */}
      {canManageFreeze && (
        <div className="flex flex-wrap items-center gap-2">
          <Button
            size="sm"
            variant={freezeState.frozen ? "outline" : "ghost"}
            className={freezeState.frozen ? "gap-1.5" : "gap-1.5 border"}
            disabled={freezeBusy}
            onClick={() => void onToggleFreeze()}
          >
            {freezeState.frozen ? <ShieldOff className="h-3.5 w-3.5" /> : <ShieldCheck className="h-3.5 w-3.5" />}
            {freezeBusy
              ? FREEZE_COPY.busy
              : freezeState.frozen
              ? FREEZE_COPY.unfreezeButton
              : FREEZE_COPY.freezeButton}
          </Button>
          {freezeErr && <span className="text-xs text-destructive">{freezeErr}</span>}
        </div>
      )}

      {/* ── RMF-1: the freeze BANNER (approved UI item 2) -- that it is on, since when as ELAPSED
          time, and who turned it on. TEAL + ShieldCheck is the product's established colour for a
          DELIBERATE, persistent, cross-user lock (SheetPricingPage's lock banner); amber there
          means transient concurrency, which this is not. Rendered for EVERY viewer of the page,
          not only admins: a read-only Estimates user seeing "frozen" is better served than one
          left to guess. Rate Master page only -- it appears nowhere else in the product. */}
      {freezeState.frozen && (
        <div className="flex items-center gap-2 px-3 py-2.5 rounded-md border border-teal-300 dark:border-teal-800 bg-teal-50 dark:bg-teal-950/40 text-sm">
          <ShieldCheck className="h-4 w-4 shrink-0 text-teal-700 dark:text-teal-300" />
          <p className="text-teal-900 dark:text-teal-100 flex-1">
            <span className="font-medium">{FREEZE_COPY.bannerTitle}</span>
            {freezeBannerDetail(freezeState) ? ` ${freezeBannerDetail(freezeState)}` : ""}
          </p>
        </div>
      )}

      {error && (
        <div className="rounded border border-destructive/40 bg-destructive/5 p-3 text-sm text-destructive">
          Failed to load rate master: {String((error as { message?: string })?.message ?? error)}
        </div>
      )}

      {loading && !error && <div className="text-sm text-muted-foreground">Loading rate master...</div>}

      {!loading && !error && !config && (
        <div className="text-sm text-muted-foreground">
          No active config found for {disciplineId} / {activeCategoryId}.
        </div>
      )}

      {!loading && !error && config && (
        <Tabs defaultValue="viewer">
          <TabsList>
            <TabsTrigger value="viewer">Data Viewer</TabsTrigger>
            <TabsTrigger value="derivation">Derivation</TabsTrigger>
          </TabsList>
          <TabsContent value="viewer" className="mt-3">
            {/* SLICE 12b(B): the hook-safe N-fetch children that load every category's config. They
                render no DOM; the reach walk needs all of them because a pricing input's reach is
                cross-category (a switch/socket row is priced by three). Their SWR keys are the shared
                ones, so a config another surface already fetched costs no request. */}
            {isPricingInputConfig(config)
              ? RATE_MASTER_CONFIG_TARGETS.filter((t) => t.discipline === disciplineId).map((t) => (
                  <RateConfigFetcher
                    key={`impact-cfg-${t.discipline}-${t.categoryId}`}
                    discipline={t.discipline}
                    categoryId={t.categoryId}
                    onLoaded={onConfigLoaded}
                  />
                ))
              : null}
            {/* VRF-3b CERT FIX (C11): the extras' cross-discipline targets, for the worked examples only */}
            {isPricingInputConfig(config)
              ? crossTargets.map((t) => (
                  <RateConfigFetcher
                    key={`example-cfg-${t.discipline}-${t.categoryId}`}
                    discipline={t.discipline}
                    categoryId={t.categoryId}
                    onLoaded={onCrossConfigLoaded}
                  />
                ))
              : null}
            {isPricingInputConfig(config)
              ? crossDisciplines.map((d) => <RateItemsFetcher key={`example-items-${d}`} discipline={d} onLoaded={onCrossItemsLoaded} />)
              : null}
            {/* ⚠️ A FLEX ROW, so the panel occupies REAL layout width and the table narrows instead of
                being covered (owner: "BESIDE the table, not covering it"). Same shape as the pricing
                editor's push panel -- never an overlay. */}
            {/* VRF-3b (U9, board 14): the extras' Pricing Inputs as the two tables they make -- read from the live rows below */}
            {isPricingInputConfig(config) ? <VrfExtrasTables configs={allConfigs as never} items={items} /> : null}
            <div className="flex items-start gap-3">
              <div className="min-w-0 flex-1">
                <RateMasterDataViewer
                  items={items}
                  config={config}
                  disciplineLabel={discipline?.label ?? disciplineId}
                  categoryLabel={categoryLabel}
                  isAdmin={isAdmin}
                  frozen={writesBlocked}
                  onDownloadCsv={onDownloadCsv}
                  onDownloadAsset={onDownloadAsset}
                  onPreviewCsv={onPreviewCsv}
                  onApplyCsv={onApplyCsv}
                  onUploadApplied={onUploadApplied}
                  onSaveItem={onSaveItem}
                  onCreateItem={onCreateItem}
                  onDeactivateItem={onDeactivateItem}
                  itemValues={configData?.message?.item_values}
                  onSaveNote={isAdmin ? onSaveNote : undefined}
                  onItemUsage={isAdmin ? onItemUsage : undefined}
                  inputReach={inputReach}
                  snapSizesFor={(id) => extrasSnapSizes(allConfigs as never, items, id)}
                  derivedUsedBy={derivedUsedBy}
                  categoryNameById={categoryNameById}
                  computedRateKeys={computedRateKeys}
                  computedRates={computedRates}
                  onOpenImpact={setImpactInputUid}
                  openImpactUid={impactInputUid}
                />
              </div>
              {impactInput ? (
                <PricingInputImpactPanel
                  input={impactInput}
                  reach={inputReach[String((impactInput.attributes ?? {}).item ?? "")]}
                  itemsByUid={itemsByUid}
                  allInputs={pricingInputItems}
                  allReach={inputReach}
                  allConfigs={allConfigs as never}
                  allItems={items}
                  exampleConfigs={exampleConfigs as never}
                  exampleItems={exampleItems}
                  categoryLabel={categoryDisplayName}
                  canEdit={isAdmin && !writesBlocked}
                  liveReading={config?.live_reading === true}
                  onClose={() => setImpactInputUid(null)}
                  onSave={async (patch) => {
                    await onSaveItem(impactInput.name as string, { rates_patch: patch });
                  }}
                />
              ) : null}
            </div>
          </TabsContent>
          <TabsContent value="derivation" className="mt-3">
            <RateMasterDerivation
              items={items}
              config={config}
              calculatorPage={calculatorPageLabel(disciplineId, CALCULATOR_WORKBOOKS)}
            />
          </TabsContent>
        </Tabs>
      )}
    </div>
  );
}

export { RateMasterPage as Component };
export default RateMasterPage;
