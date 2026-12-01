# BoQ Rate Master - full reference

**What this file holds.** Every load-bearing rule for the **BoQ Rate Master** (the priced-item
catalog, its category configs, the derivation-pipeline interpreter, the asset export/import round
trip, retirement, the CSV round trip, and the deployment freeze) and for **BoQ Rate Suggestion**
(the AI attribute-extraction engine and the pricing helper that consumes it).

**Why it exists.** Root `CLAUDE.md` loads into every session before any code is read. It is being
trimmed to a **router**: it will keep the stable conventions and point here for rate-master detail.
**This file is the full record.**

**Provenance.** Every block below was copied **VERBATIM** from root `CLAUDE.md` at commit
`30822d2b`, in source order, with only topic headings inserted between blocks. Nothing was
reworded, summarised, merged or corrected during the copy - verbatim copy is what makes the
losslessness provable, and it is what makes the later deletion from `CLAUDE.md` safe.

**Corrections owed.** Some content copied here is known to be stale - most notably the blocks
describing **goldens as ORACLES that must never be recomputed from our own interpreter**. The owner
retired the pricing sheet on 2026-08-19 and reclassified goldens as **regression canaries**,
re-banked mechanically; **Deployment Mode v1.1 is the authority.** Those blocks were copied
unchanged on purpose. Corrections ride a later slice - see the plan doc entry for this slice for
the full corrections-owed list.

---

## Load-bearing invariants (owner-locked) — current

_Moved verbatim from root `CLAUDE.md` when it was cut down to material every task needs (CLAUDE.md restructure, pass 2). CLAUDE.md now carries a one-line pointer here._ Where a rule below differs from an older copy further down this file, **this section
is current**: it is the text root `CLAUDE.md` carried until the move, after pass 1 pruned it.

**EVERY ROW AN AI SUGGEST PASS READS IS KEPT, ADMIN ONLY, ONE YEAR (SRS-1, 2026-11-27).** Owner R-BCS-138 / 139 (25 Nov 23:30 -
23:35), R5 (27 Nov 13:30, AI Suggest only). The Suggest run store keeps, per (boq, sheet_name, committed_version, excel_row), what
was sent, what came back and the final values; a re-read replaces the record, a carried row is never written, a new committed
version gets its own records. It is written from the ONE runner (`run_extraction(store_cb=...)`), never fails or slows a run,
is readable only by Administrator, the Admin profile or the Software Developer profile (ADR-0055), and is purged daily after 365 days. **`rates_status` is the ONLY truth
for "priced"**: the four rate fields read 0 until it says priced (Frappe Currency is NOT NULL DEFAULT 0), so no screen, report
or download may show a 0 as a price. Details: § BoQ Rate Suggestion (RM-3) -> The Suggest run store.

**EVERY STORED ROW GETS ITS SUGGESTED RATES FROM THE SERVER PRICING STEP, IN A FOLLOW-UP JOB (SRS-2, 2026-11-27).** Owner R1 (25
Nov 23:30), QR-RATES (a) / QR-WHERE (a) (27 Nov 12:50). After every Suggest pass that wrote store rows, one background operation
prices them with `pricing_step.price_rows` (the panel's own code, never a Python copy) and writes "priced" / "not priced:
<reason>" / "rates not computed: <reason>"; it never touches the run, and an older job never overwrites a row a later pass
re-read. THE SAME CALL also gives the SUGGESTED BCS supply (BCS-FX, owner R-BCS-182 "Rate at the run"): the step's
`rec.bcs_supply` (the panel's `result.bcs.values.supply_rate`) is stored in the same UPDATE - `bcs_supply_rate` and, always,
`rates_detail.bcs = {"supply_rate": <figure or null>}` - never the row's saved BCS figure. Readers (`records.shown_bcs`) read
`rates_detail.bcs` first: the figure; "-" for none or while pending; "not recorded (run before BCS)" for a record priced before
BCS-FX - never recomputed by the readers (SRS-2's Admin reprice, no button, re-prices the whole record, BCS included). The records
are read on the Admin-only "AI Suggest Records" page (`/suggest-records`, under Rate Master) and its two Excel downloads.
Details: the same section.

**THE CATALOGUE DECIDES WHAT EVERY SCREEN AND THE AI OFFER; NOTHING TYPES A CATALOGUE NAME (CAT-1 / CAT-1b / CAT-2 / CAT-3 / CAT-3b, 2026-11-26/29).** The owner's
words, verbatim: 2026-11-24 18:42 - 19:38 (the mechanism: lists rebuilt from the catalogue, linked by reference); 2026-11-26 00:06 /
00:10 (full coverage); 00:14 "also we need to put guards that future builds cant bypass these again" / "and the build follows this
principle everytime"; 01:47 "a a a ok" (QR-C-1 (a): the fill mechanism and gate in CAT-1, the TypeScript fill and the wording
conversion in CAT-1b; QR-S (a); QR-TEAM (a): C1 scoped to the BoQ / rate-master folders and the prompt files); 10:37 "2 ok. allowed"
(the C1 baseline line); 11:15 "a" (QR-C-2 (a): whole-value texts stay typed).
- **The lists.** Every choice list of a linked discipline (HVAC; Electrical joins in CAT-3) is REBUILT from the active catalogue
  (`services/boq_rate_master/catalogue_lists.py`: `build`, a stamp over items + configs, the cache written after commit) at the two
  write choke points (the loader's end, `loader.recompute_derived_after_write`) and MERGED at the two read points through ONE helper:
  `extraction._load_active_configs` (every Suggest request; the stamp checked each call) and `rate_master.get_rate_category_config`
  (panel, Calculator, Rate Master, rules page, the server pricing step; checked at most once a minute). The exporter reads the RAW
  config. A value no SKU stocks is offered only when DECLARED (`unstocked_answers`, e.g. Valve operation On-Off); a SKU value never
  offered is declared in `catalogue_excludes`.
- **The wording.** Config wording names a catalogue value as `{{cat:<attr>=<value>}}` (`|lower`, `|trim` when the text writes it so)
  and an item as `{{item:<item_uid>}}` / `{{item:<item_uid>:<attr>}}`; both read points fill it in the same merge. From HVAC v90 the
  HVAC wording is placeholders (494 in 228 texts); from Electrical v76 (CAT-3b) the Electrical wording too (40 texts / 45 placeholders,
  4 of them copied into the BCS cost pipelines by `bcs_derive` from their price step). The CSV export's column notes read the wording
  through the same fill (`csv_exporter._load_configs`: the fill only, never the list merge). Left as typed words, on purpose: a text that IS a value (a family-list entry, a
  label equal to a value, `category_display` - a reference the gate checks, and read raw by the CSV export and the load validators),
  a mixed-case mention of a longer value (QR-MIXED), a category name that only contains a value ("DB and Switchgear", "Industrial
  Socket": QR-WHOLE (b), 2026-11-29 - a fill would tie a category's name to another category's family), and a BCS cost line
  `bcs_derive` writes from a Pricing Input's name (converting it breaks `bcs_derive.drift`). A placeholder that does not resolve is REFUSED at load, its place named; a
  catalogue change by a route with no gate (Desk, console) prints the value as written, never braces.
- **The gate** (`catalogue_gate.reference_problems`, called by both loader paths through
  `config_validation.validate_catalogue_references`): every value, item and placeholder a config names resolves on the catalogue as
  it will stand, or the load is refused with the place named. That includes every Pricing Input a config names (CAT-3b, owner R2):
  a key named `input` / `*_input`, a `ref {kind: <x>_pricing_input, item: <id>}` (pipeline `rate_ref` steps, BCS `bcs_default_margin`
  entries) and a `summary_inputs[]` entry - each must be an ACTIVE Pricing Input of that kind ("... names Pricing Input '<id>' - no
  active Pricing Input has that id"); the Deactivate list names those uses too. Pinned cases (goldens, `impact_examples`) are listed
  as INFO, never refused.
- **The code targets (CAT-2, HVAC v91; owner 00:10 / 01:16 R1; QR-FORM ruled 2026-11-27).** A catalogue value a code rule picks as
  ONE target is named in the config, never typed in code: `list_spec.code_targets.<role>` = `{attr, value}` or `{attr, values: [...]}`
  (a short named list), plus `section` when the target is a SKU of a delegated section's category. A typed value the gate checks, not
  an item_uid: the rules pick a FAMILY / type that many SKUs carry. The code reads the role (`itemListPricing.codeTarget` /
  `codeTargetRef` / `codeTargetValues`, carried in by `itemListPricingSpec`); a config without the role leaves that rule OFF, never a
  typed fallback. The gate checks every role STRICTLY (`catalogue_gate.code_target_refs`: the value carried by an active SKU of the
  scope, the attribute one those SKUs carry, the section delegated) and refuses the load naming the place, e.g.
  `hvac_valve_package > list_spec.code_targets.pibcv.value`; it also checks `list_spec.pricing.paint_row.family`. On v91: Valve
  Package 13 roles (the review-net families PIBCV, NRV, Pressure Gauge, Ball / Sluice for the gauge, Air Vent, Ball, Strainer, 2-Way,
  Balancing, Test Plug, Thermometer; Modulating on `operation`; Dual Plate on `nrv_type`), VRF 2 (`frame_families`,
  `onoff_controller`), Insulation 1 (`gi_framework`), Piping 2 (`cpvc`, `pvc`); the rules page reads the same roles and
  `paint_row.family`. Stays typed on purpose (R2): BoQ-wording patterns and note sentences, attribute names, the rules-page heading
  word "Switch" (display wording). An ATTRIBUTE-mode config (no `list_spec`: every Electrical config) names its roles at the TOP
  level, `code_targets.<role>`, in the same shape (no `section`), read by the same `codeTarget(c, role)` and checked by the same
  strict gate (CAT-3b, QR-BUSBAR (a): earthing `busbar` = type "Bus bar", the rules page's two earthing lines; a list_spec config's
  top-level block is refused). Older-asset test readers get the newest file's blocks through `codeTargetsOverlay.harness`. A NEW
  single-target rule adds a role to its config (a new rate file) and reads it; it never types the value.
- **Labels (CAT-3; owner 2026-11-26 00:11 R1, 00:53 R2).** A code rule that recognises a GROUP of SKUs that grows with the catalogue
  names a LABEL, never a catalogue spelling. ONE rule (`services/boq_rate_master/catalogue_labels.py` `LABEL_RULES`: scope kinds, the
  attribute read, regex cases, total / partial) makes each row's labels from its OWN values: conductor (`al` / `cu`), armour, poles
  (1 / 2 / 3 / 4, and the dormant 1+N / 3+N that keep the poles-plus-neutral ladder's rung 1), cloth_cladding, cladding_gauge. A label
  value is never a catalogue word (so C1 never counts it). NOTHING IS STORED: labels are computed on every read (the LAST step of
  `get_rate_master_items`, `_serve_items`, after any role filter; Python readers call `label_of_value`), emitted by the exporter, and
  verified by the loader (G-LABEL: a file whose labels differ is refused; a file without labels loads). A row the rule cannot read on a
  TOTAL label is SAVED AND PRICED AS BEFORE and flagged (`label_flags`, the amber Rate Master chip) - never refused. Readers name a
  label value through `lv` (Python) / `labelValue` (TypeScript), and find the SKUs' own spelling with `valueCarrying` (one distinct
  value, else not stocked). The browser never computes a label. A screen shows a label in the ROW'S OWN words ("Conductor: Aluminium",
  ANSWER 2), never the internal value. Moved here from code lists: the cable conductor / armour words (readCableKindWords, the
  extraction corroborator, the rules-page armour gate), the breaker poles of the ladder, the insulation cloth claddings.
  EVERY pricing reader is handed SERVED items: the browser feeds and the server pricing step read `get_rate_master_items`;
  an instrument or harness that dumps items labels them the same way (`scripts/_instruments/ac5_dump.py`); a raw row prices
  every label group as missing (PF2 showed 49 rows move). `test_cat3_pricing_feed_labels` guards the feeds.
- **Item notes (CAT-3; owner 00:18 R5).** `BoQ Rate Master Item.item_notes` holds a fact about ONE row; Admin edits it in place
  (`save_rate_master_item_note`, gate first; audited, no supersede, no recompute); everyone with Rate Master access reads it. Carried
  by the loader, the exporter (emitted only when set) and the CSV round trip (a last `item_notes` column only in a file where a row
  carries a note; an absent column keeps the notes). Left OUT of the catalogue stamp and of the pricing step's served-catalogue
  version (`pricing_step._version_canon`): a note edit moves no stamp and no price. Config wording shows a note through
  `{{note:<item_uid>}}`, filled by the same served fill (the gate refuses a reference to no active item or an empty note). On v92 two
  one-item facts live there (the Automatic Air Vent's single price, the Pressure Gauge's own fittings); a fact about a GROUP of rows
  stays in the config (QR-NOTE-2).
- **The safety net never blocks an edit (CAT-3; owner 00:10 R6).** `rate_master_item_usage(name, proposed_values=None)` (Admin, read-only;
  `item_usage.py`) is a DIFFERENCE of the reference gate before / after a deactivate or an edit: what will stop working (a plain line
  and the raw place), what still works, pinned examples naming it. Rate Master's Deactivate and Edit show it and go ahead on
  "Deactivate anyway" / "Save anyway"; the CSV preview lists "Values no row will carry after this upload". Only a rate-file LOAD refuses.
- **The Add-row lists** read `item_values`, served BESIDE the config by `get_rate_category_config` (every value the category's grid
  items carry; brand from the row) - the config itself is byte-identical, so the panel and the rules page never move.
- **`item_values` never carries a row the cost withholding drops (BCS-M1 K-F1, enforcing R-BCS-107).** For a user outside
  Admin + Estimates, `get_rate_category_config` withholds cost (BCS-3) and THEN rebuilds `item_values` over only the rows
  `_items_without_cost` keeps (`_item_values_without_cost` in `api/boq/rate_master.py`; the same rule, read from
  `_cost_only_inputs`, no second list), so the summary-only Electrical Pricing Input (`elec_bcs_install_per_sqft`) shows no id,
  name or remark there. Admin, Estimates and server-side Python callers get `item_values` unchanged; where nothing is withheld it is
  returned as served. Tests: `test_bcs3_role_check.py` (one positive, two negative). Known limit: the served cache (at most a minute
  per worker) can still hand a no-cost user the row's values right after an Admin deactivates it.
- **The "Change to..." family picker** (`familyChoices(spec, items)`, CAT-2 P1): with the served catalogue a family is offered only
  when an SKU of the block's kinds carries it; an offered alias follows its target.
- **The guards** (each green on the tree, red on one injected typed value in a new place): **C1** (`scripts/residence_check.py`, in
  the commit hook since CAT-1b, pass mark 0; the suite twin `test_catalogue_guards.TestC1CommitGuard`) - a string literal or prompt
  word equal to a catalogue value in the BoQ / rate-master code folders or the rate-master prompts; **G-PROSE** (`test_catalogue_guards`,
  listed by the gate) - config wording naming a multi-word catalogue value outside a placeholder; the prompt-word guard; the
  spec_reader ADP family guard; **G2** - every builder reads the borrowed sections through the merge.
- **Declaring an exception.** A typed word that must stay goes in `scripts/catalogue_allowlist.json` (C1: per file, per literal,
  count + reason + ruling) or `services/boq_rate_master/catalogue_prose_allowlist.json` (G-PROSE: per config path, per value, count).
  Counts only go DOWN; a lower count is lowered in the same commit, and an entry at 0 is removed.
- **Test readers of a rate FILE** read it filled: TypeScript through `readJsonFixture` (`calculatorPanelParity.harness.ts`, which
  calls `rate-helper/catalogueFill.harness.ts`), Python through `cat1b_fill_support.read_asset`; a placeholder that does not resolve
  throws there. `catalogueFill.parity.test.ts` + `test_cat1b_wording` hold TS fill == Python fill byte for byte. The replay dump
  (`scripts/_instruments/ac5_dump.py`) reads the served configs. A series test that reads the RAW live config undoes v90's edits
  through `cat1b_undo_support.as_v89`, and v91's through `cat2_undo_support.as_v90` (TypeScript: `cat2Edits.harness.undoCat2`, first in
  the `undoVav2c3d` chain), and v92's through `cat3_undo_support.as_v91` / `cat3Edits.harness.undoCat3`. An older test that drives a
  code-target rule on a PRE-v91 asset wraps that asset's load in `codeTargetsOverlay.harness.withNewestCodeTargets` (the role blocks
  read from the newest asset; QR-COMPAT (a)). `readJsonFixture` also attaches the served `labels` to a raw rate file's items
  (`labelsOverlay.harness.ts`, from `__fixtures__/catalogueLabels.json`, which `test_catalogue_labels` proves equal to the rule;
  regenerate it after a mint).
- **K3 correction.** CAT-1's K3 (d43f84bc6) message says "HVAC wording as placeholders"; v89 converted none (owner 01:47 QR-C-1 (a));
  the conversion is CAT-1b's v90.

**EVERY RULE A CATEGORY PRICES BY IS ON ITS RATE MASTER DERIVATION TAB, BEFORE IT DEPLOYS (owner 2026-11-15 13:30-13:41,
verbatim: "going forwrad we need to add a derivation coverage check before deployment to ensure all rules (model + code+ anywhere
else) are captured in the dderivation tab for that category in the rate master").** The tab lives on Rate Master > <discipline> >
<category> only. `frontend/src/pages/pricing/rate-master/derivationCoverage.ts` is the check: MISSING (a config key whose removal does
not move the tab; a code rule registered in `CODE_RULES` for the category's item kind with no declared line; a borrowed section
without its own lines nested), ORPHAN (a declared line naming no registered rule), UNREASONED (a category with `derivation_reasons`
whose line has none) must all be 0. Rules written in CODE are stated by `list_spec.pricing.rule_lines` [{rule, title, detail?}]
(display only, never sent to the model); a new code rule is registered in `CODE_RULES` in the same commit. The guard test
`derivationCoverage.latest.test.ts` holds every category in GUARDED (Valve Package, Misc, Ducting) to 0 / 0 / 0 on the newest asset.
WRONG WORDING is the owner's read, not a machine check.

**THE ROW TOTAL'S SUPPLY / INSTALL / COMBINED EACH CARRY THE SAME COPY ICON AS THE BOQ-RATES LINES, ON THE PANEL AND THE CALCULATOR,
FOR EVERY CATEGORY (owner 2026-11-15 14:42-14:45, R2).** Built once in RateHelperPanel's row total (DU-1 A1); the final-value box
beside "Use this value" stays on every helper (R1). New category builds carry `_relay/DU-1/HVAC_Helper_Feature_Standard_v1_1.md`
(the FEAT-0 feature list) as acceptance lines.

**HISTORICAL MATCHING'S MODEL NAMES LIVE IN THE AI SETTINGS, NEVER IN CODE (owner BUILD REQUIREMENTS; DEV2-B1 open
item 4).** The card model and the judge model are `match_card_model` / `match_judge_model` on `BOQ Upload Review AI
Settings`, read through `ai_settings.get_boq_match_settings` / `require_match_settings`, with NO code fallback and no
doctype default: an empty field refuses with a plain message. The same holds for their prices; the calls-at-once, the
reply caps (both 32000: the judge model reasons before its short reply, DEV2-S8 J10h median 2,583 output tokens -
owner answer 1 to DEV2-B3 Q1) and the size guard (`match_max_request_tokens`, 100000: a request whose chars / 2
estimate passes it is not sent, reason `too_large`, the run goes on) are settings with doctype defaults. A LIMIT
STORED AS 0 OR EMPTY READS ITS DOCTYPE DEFAULT (DEV2-B8, owner 2026-11-06 12:42; production's go-live Single had the
8 Int fields saved as "0": a Single that already holds a row loads a missing Int as blank and a form save writes 0):
`ai_settings.MATCH_ZERO_IS_DEFAULT` = the 7 Int limits other than `match_retry_wait_s` (whose 0 means "retry without
waiting") - a READ-TIME fallback in `get_boq_match_settings`, never a patch, logged in one line naming the filled
fields; the two switches, the models and the prices are never defaulted (a blank model still refuses). A model string
in `services/boq_rate_match/` is a defect. (The older `model` field, its `claude-sonnet-4-6` fallback and
`_DEFAULT_MODEL` serve Suggest / classification and are deliberately left alone, G8.)

**NO RATE TOOL OFFERS OR TARGETS A MERGED ROW (spec #1773, ticket #1777).** A merged row is priced on its top row, so
`extraction._rate_editable_excel_rows` (the Suggest population and the match-card set) and `pool.rate_editable` (the
historical pool) subtract it by #1774's rule, `persist.merged_into_row_by_node`, never by a check of their own. A
selected-row Suggest run naming one is refused in `_guard_only_rows` before the population check, naming each merged
row and its top row ("Row 8 is merged with row 7 in the client's file. Price it on row 7."). A row a Suggest run stored
before the merged-rows job marked it is not priced by the store's rates job: its `rates_status` reads "not priced: a
merged row (merged with row N in the client's file)". On data with no merged rows the population and the pool are
unchanged.

**THERE IS NO COST CAP IN THE PRODUCT (owner 2026-11-02 23:23, amending R-H2AD: "that $5 limit was just for our
purpose...a guideline...it should not be a part of the code or setting").** $5 a BoQ is a design guideline the slices
measure and report; it is never a setting, a constant or a refusal (DEV2-B3 removed B1's `match_cost_cap_usd`, the
runner's reservation and the cards' BoQ cap). Spend is still RECORDED per call (tokens, USD, seconds) and per run. A
paid slice's caps are test budgets in its own plan lines (h2_bench.py's `--max-*` flags), not product code.

**THE JUDGE IS DEV2-S8 J10h, BYTE FOR BYTE, AND ITS RESULT IS COLOURED (owner R-H2AH; G13 / build requirement 3).**
`services/boq_rate_match/judge.py` sends one request per target: `judge_prompt.txt` (J10h's prompt at 20 candidates;
the count enters by its three phrases), the target and each candidate as `{"c", "text": the whole Suggest payload,
"unit", "card": the spec card + "values after the pricing rules"}`, shuffled by `random.Random(f"{seed}|j8|{id}")`
with the seed recorded. Never reword, trim or reorder the prompt or a block without re-running the bench: DEV2-B3
proved 660 / 660 requests byte-equal to J10h's archive and 660 / 660 N1b orders equal to S8's. A reply that does not
give every candidate exactly one verdict and every number once in "order" is NO VERDICT for that target - never
guessed. N1b (`judge_n1b.py`) then turns a SAME into CLOSE when the pricer's own reading (rule a), or for an
unconfigured target the row's own numbers (rule b), or a number the rules read (rule c) differs. The panel's colour:
SAME after N1b = green, UNCLEAR = amber, CLOSE = red, DIFFERENT not shown; colour is never the only signal (each match
carries its verdict word and its N1b note).

**THE H2 BENCH IS THE STANDING CHECK; RUN IT BEFORE ANY MODEL OR PROMPT SWITCH (owner build requirement 2; DEV2-B3).**
`scripts/_instruments/h2_bench.py` runs the app's lanes, judge and N1b on the 300 bench + 100 held-out + 260 traps and
scores them exactly as DEV2-S8's X1 (GO: bench top 5 >= 177 and first >= 156 of 199; held-out top 5 >= 63 and first
>= 54 of 68). Its data lives in the site's private folder `private/boq_rate_match/bench/` (manifest.json with every
file's sha256; the script refuses a missing or changed file; client BoQ text never enters the repo); copy that folder
to a site to run it there. Run it, at the settings' prices (about 660 calls, ~11M tokens), before switching the judge
or card model, changing judge_prompt.txt / card_prompt.txt, the lanes or N1b - and compare with the last table. `--dry`
prints the PLAN (calls, tokens, $) with no call; `--archive` keeps every request and raw reply; `--selfcheck <orders>`
re-scores a saved run; `--stored-cards` (DEV2-B6, the app path) builds the bench pool with the site's stored spec cards
(`pool.StoredCards`, the product's reader) in its own file `bench_pool_stored_v<N>.pkl`. Never build a pool (the
bench's or production's) while a Python suite runs: test_rate_master's re-save moves the pricing stamp mid-build. THE
TEST-BUDGET GUARD (`scripts/_instruments/h2_recording_client.py`, re-exported by h2_bench; owner answer 2 to DEV2-B5):
a call in flight reserves chars / 2 + the MEASURED p90 reply of its kind (`P90_REPLY_TOKENS`: judge 3,920 / card 13,819
tokens, from 3,889 archived replies in DEV2-B6), never more than its max_tokens; the caps stay HARD on the REAL totals -
once a real total reaches a cap no further call is sent (`RecordingClient.reached`, table.json `budget_reached`). A call
over the budget is SKIPPED - named in table.json `budget_skipped`, the run goes on (DEV2-B4: the wrapper raises
`call_runner.CallerRefused`, which the runner records as `caller_refused` and never reads as a connection error). `--extra-verdicts <file>...` adds later verdict files by path (the bench folder's manifest stays as
it is). THE GATE SITS INSIDE THE JUDGE'S OWN SPREAD: the judge model answers the same request differently run to run
(DEV2-B4: 24 of the 26 targets whose result moved sent a byte-identical request; about +/-3 on top 5), so read a NO-GO
by its cause - compare the requests and lists with the last run before blaming a change. DEV2-B6 measured the spread
(837 byte-identical repeated judge requests: per-pair flip rate 0.111; a target-level re-run model from 252 bench /
held-out targets with identical inputs in two runs): sd bench top 5 2.7, first 3.7, held-out top 5 1.5, first 2.0, and
PROPOSED (not applied; an owner decision) a variance-aware gate: a line is missed for real only below line -
ceil(1.645 x sd), i.e. bench top 5 >= 172, first >= 149, held-out top 5 >= 60, first >= 50.

**THE PRICE-DRIVING RULE: A READING DRIVES THE PRICE WHEN BLANKING IT CHANGES THE PRICE ON >= 10 % OF THE ROWS IT WAS
TESTED ON AND ON >= 5 ROWS (owner 2026-11-03 01:56 "this rule needs to be updated for sure"; 10:59 "ok": DEV2-B3 F2b
rule (iii)).** `serverPricingStep.measureDrivingFields` blanks each read field alone on EVERY stored row (no sample) and
re-prices: withheld OR priced at other values both count as "changed price"; a field that meets the rule is "needed";
else one whose pair-blank withholds on as many is "either-or"; else it is not a driver. The old 50 % rule counted only
withheld and dropped hvac_adp neck_mm / size_mm; do not bring it back, and do not sample (DEV2-B2's 400-row sample moved
lists with the row order). DEV2-B4 proved the lists = F2b's rule (iii) lists on 21 / 21 categories (119 fields); a pool
build now spends ~245 s on the measure.

**HISTORICAL MATCHING RUNS AFTER A COMPLETE SUGGEST RUN, AS ITS OWN JOB (owner SEQUENCE G1, 2026-11-02 16:13).**
`rate_master._suggest_worker` hands a COMPLETE run - after its own commit, before it returns its result - to
`api/boq/rate_match.start_after_suggest`, which queues ONE `BoQ Rate Match Run` (queued -> running -> complete / failed /
halted) as its own **background operation** (kind `boq_rate_match`, ADR 0047, #1667): the server makes its id, the
Suggest operation's result names it (`match: {queued, run, op_id}`), and the screen follows it through its own status
record (queued until a worker takes it). The per-sheet "already running?" marker `boq_match_marker` stays (#1660),
with the same derived clocks as Suggest's (job timeout 1800 < stale 2100 < the claim's one-day TTL). No per-sheet
status key holds either outcome: Suggest (kind `boq_rate_suggest`, started by `start_suggest` with a browser-made
`op_id`) and match each end in their own record, so an older or duplicate run cannot replace the one a screen shows. A halted or failed Suggest
run starts no match; a live match run on the sheet blocks a second. With `match_enabled` OFF the trigger reads only that
one stored value (straight from the database, `cache=False` - a meta / cache read once read a mocked cache as ON) and
the Suggest payload is byte for byte as before; ON, the payload gains `match: {queued, run | reason}`. The trigger and
the job never touch the Suggest run: a failure marks the MATCH run failed with its reason. The job
(`services/boq_rate_match/match_run.py`): the POOL RULE `match_run.job_pool` (below), targets = the Suggest run's own rows with their
readings (their v1 from the pool's measured driving fields), cards reuse-first (`cards.card_sheet`), lanes on
`match_lane_workers` (setting, default 2) FORKED processes sharing one loaded pool, judge + N1b, results stored, spend
recorded (cards and judge apart; never capped). A selected-row Suggest run matches those rows only and CARRIES every
other row from the previous active match run at the same committed version; a resume matches the rows not yet
matched. COMPLETE -> active=1, the prior active run retired (kept). NEVER TOUCH FRAPPE ON THE CALL RUNNER'S THREADS: the
judge runs on its own thread and the job's thread reports progress (S4 attempt 1 died on "object is not bound").
ONE SITE-WIDE LIMIT ON CALLS IN FLIGHT (#1718): every call the runner sends (judge and cards, every run, every worker)
holds a lease slot in the site's cache Redis (`site_ai_slots`, setting `match_site_calls_at_once`, default 50); a
run's own `match_calls_at_once` stays its ceiling. The slots' key is read from the site once, when the run starts, so
the judge thread runs in a copy of the job thread's context (`match_run._judge_with_progress`); the call threads use
only the process-wide `frappe.cache`, never `frappe.local` or the database.
`tasks/match_run_healer.py` (*/5) halts a queued / running run past its clocks with no live job ("stale - worker
gone"); both healers also recognise a live job queued as the background-operation wrapper (`background_ops.run`,
#1667). Endpoints: `get_match_settings` (OFF -> `{match_enabled: false}` only, ON -> the paces) and
`get_match_results` (the active run).
A TEST THAT DRIVES THE REAL SUGGEST WORKER MUST PIN THE SWITCH (patch `rate_match.match_enabled`): with dev2's
switch ON the trigger otherwise enqueues a real match job for the test's fixture (DEV2-B4's full set did; it failed
closed) and an exact payload-key pin reads the live setting (test_rate_master test_81, inverted in C4b; test_rate_suggest's
test_07 and `_run_worker_with` pinned in DEV2-B5; test_rate_master's resume driver at :4954 still reads the live switch -
its trigger only reads, finds no run and writes nothing - open).

**THE POOL IS BUILT ONLY BY THE 06:00 JOB (OR BY HAND, AFTER HOURS); A USER'S MATCH RUN NEVER BUILDS IT AND NEVER
QUEUES A REBUILD (DEV2-B8, owner 2026-11-06 12:41 "can we also do this at 6Am everyday rather than run time" / 12:42;
REPLACES DEV2-B6's "one background rebuild": production runs ONE worker for every queue and a build there takes ~20
minutes - 1,213.4 s on 2026-11-06 - so a daytime rebuild held every background job).** `match_run.job_pool`: a cached
pool file is USED as it is - a STALE one too (its pricing stamp is no longer current, or it is older than 24 h): the
run notes `pool stale: <why>` with `stamp_used` / `stamp_current` in `usage.pool`; `rebuild_queued` is always false.
With NO usable file (missing, unreadable, another format) the run builds nothing and asks nothing (no card call, no
judge call, no client): every row in scope stores `status "no verdict"` with `no_verdict = "pool not ready: ..."`
(the page's plain words: "Earlier BoQs are being prepared. Try again in a few minutes."), carried rows stay, and the
run ends COMPLETE (active=1, the prior active run retired), never halted; `usage.pool.not_ready` holds the reason.
The run never touches the pool's file lock, so a 06:00 build in progress cannot make it wait. DEV2-B6's
`rate_match.queue_pool_rebuild` is REMOVED (it had no other caller); the 06:00 job (`daily_pool_rebuild` ->
`pool.rebuild_pool` on `long`, id `boq_match_pool_daily_rebuild`) and the manual `bench --site <site> execute
nirmaan_stack.services.boq_rate_match.pool.rebuild_pool --kwargs "{'force': True}"` (force: past the migrate mark, #1741) are unchanged; `pool.ensure_pool` stays for h2_bench's own
bench pool. A stale pool's rows carry the old pricing stamp's rule values until the 06:00 build; targets are always
read live. Tests: `test_match_run_pool` (B6's "one queued" pins inverted), `test_rate_match.TestQueuePoolRebuild`.
DEV2-B9 adds ONE more automatic build, only for a MISSING pool (the auto-build after a deploy, below).

**THE POOL OFFERS ONLY ROWS WHOSE SHEET WAS COMMITTED IN THE LAST 6 CALENDAR MONTHS - A HARD CUT-OFF (DEV2-B9; owner
R-H2B 2026-10-30 00:53 "lets keep the cutoff as 6 months"; 2026-11-10 "Hard cut-off", "committ date", answer 2 to
B9-Q1 "option D").** `pool.POOL_MAX_AGE_MONTHS = 6`; the rule is `services/boq_rate_match/pool_age.py`, applied once
in `pool.build_pool` right after the KEPT set is made (R-H2S / near copies / test projects first). A row is offered
only if its OWN SHEET's CURRENT `BoQ Sheet.committed_at` (written by the commit pipeline once per sheet commit; a
re-commit writes a new current version, so it resets that sheet only) is on or after the cut-off date: the build
moment's date in Asia/Kolkata, 6 calendar months back, a missing day clamped to the month's end (31 Aug -> 28 / 29
Feb; 30 Nov -> 30 May), on-the-day kept. Stored datetimes and `now_datetime()` are read in the system time zone and
converted to Asia/Kolkata before the day is taken. Hard: an aged row leaves KEPT and is never a 2X extra
(`Pool.extra_for` subtracts `pool.aged`); no fallback. A sheet with no commit date counts as too old
(`rows_without_commit_date`). Sheets of one BoQ age out on different days. Rows stay in the file and the index (the
index statistics do not move); revision families: R-H2S picks the version, then each of its rows is aged by its own
sheet. The pool records `aged` (row keys) and `age`; `rebuild_pool()`'s summary adds `cutoff_date`,
`max_age_months`, `rows_left_out_by_age`, `sheets_left_out_by_age`, `boqs_left_out_by_age`,
`rows_without_commit_date` (KEPT rows only). A row ages out at the next build; its spec card stays, unused;
`fill_spec_cards.py` still reads `pool._corpus` (not the cut-off). POOL_FORMAT is unchanged on purpose: a pre-B9 file
is used as it is until the next build (a new format name would leave no usable file after a deploy). Tests:
`test_pool_age`.

**THE POOL REBUILDS BY ITSELF WHEN THERE IS NO USABLE POOL FILE (DEV2-B9; owner 2026-11-10 "Auto-build after deploy";
answer 3 to B9-Q2 "H").** Production's deploy removes the sites volume and the pool file is not restored (2.11.56,
2026-11-07: Abhishek rebuilt it by hand). `services/boq_rate_match/pool_autobuild.autobuild_pool`, called by the
existing 5-minute match healer (`tasks/match_run_healer.heal_stale_match_runs`, after its own work; a failure on
either side never stops the other): with NO usable file (missing, unreadable, another format - `job_pool`'s test), the
build lock free, the job neither queued nor running, and its last failure older than this try's wait, it enqueues ONE `pool.rebuild_pool` on `long` with the 06:00
job's timeout and FIXED id `boq_match_pool_daily_rebuild`, deduplicated, and logs one line. It NEVER fires while a
usable pool exists, stale or not (B8's 06:00-only rule for those stands), and a user's run still never builds. An
existing file is fully loaded once per (size, mtime) and remembered in the cache for two days; every other check is a
stat and a lock probe. NO new hooks.py line on purpose: Frappe turns a hooks.py cron line into a Scheduled Job Type
row only in `sync_jobs` (migrate / install), and the fix release has no migrate. Tests: `test_pool_autobuild`.
RETRIES (PR #1681 review F1; Nitesh 2026-11-10 "the pool should exist in production"): a failed build leaves no file,
so the check retries until a file is usable, waiting 10 min, 30 min, 1 h, 2 h, then every 6 h after each failure
(`RETRY_WAITS_SEC`), never every 5 minutes (each try can hold production's one worker for up to 3600 s and writes an
Error Log). The failure time is RQ's record of the fixed id (`ended_at`, else `enqueued_at`), so a failed 06:00 build
counts too; the try count is the cache key `boq_match_pool_autobuild_tries` (read with `expires=True`), cleared when a
usable file is seen. A failure that repeats (a data error) never fixes itself: its Error Log is the signal.

**NO POOL BUILD UNTIL A MIGRATE HAS FINISHED ON THIS DATABASE; THE BUILD RUNS ON A CLOCK (#1741; owner 2026-11-25
"go").** On the 2026-11-24 deploy the scheduler fired mid-restore (the dump's tabSingles carries enable_scheduler=1),
the check above queued a build, and its read locks on `tabBoQ Row Category` held the restore's ADD PRIMARY KEY for 16
minutes. THE MIGRATE MARK (`private/boq_rate_match/migrated.json`, beside the pool file) holds the Postgres oid of the
database the last migrate finished on; a restore recreates the database, so the oid changes. `pool_autobuild.site_ready`
is None only when the mark holds the live oid (any read error refuses). `pool_autobuild.before_migrate` (the
`hooks.before_migrate` entry) writes a "migrating" mark at the start of EVERY migrate, which also refuses: a migrate
on a database that already holds a matching mark (no restore) closes the gate too, and a FAILED migrate leaves it
closed (no build, the 06:00 one included, until a migrate succeeds; the pool then goes stale). THE POOL ALARM
(#1794, `pool_alarm.check_pool_alarms`, run by the 5-minute healer after the check, each guarded on its own; never on a
dev site) writes ONE Error Log row, no notification, per episode: a "migrating" mark whose `at` is over 60 minutes old
("Match pool: a migrate has held the pool gate closed since <at>"), and a pool file whose mtime is over
`POOL_MAX_AGE_SEC` (1 day) old ("Match pool: the pool file is more than 1 day old (built <mtime>)"). The 1-day line is
the owner's (2026-11-28), kept knowing that the 06:00 build is the only refresh: a morning whose build lands later than
the day before's gets a row while it runs. The episode is
the title itself (the mark's `at`, the file's mtime): a row with that title already present means no new row, so it
writes nothing but that row. A build
already running when a migrate starts is not stopped. The 5-minute check, `daily_pool_rebuild` (returns
False) and the job body `pool.rebuild_pool` (`pool_job.rebuild`: builds nothing, takes no lock; it asks again once it holds
the build lock, after a wait of up to `REBUILD_WAIT_SEC`) refuse until then; by hand
it is `rebuild_pool(force=True)`. `pool_autobuild.after_migrate` (the LAST `hooks.after_migrate` entry) writes the mark
once post_schema_updates commits (`frappe.db.after_commit`), then - not when `nirmaan_env == "dev"`, and only when the
`long` queue's Redis answers a ping - runs the 5-minute check, with `in_migrate` cleared (frappe.enqueue runs a job INLINE
when Redis fails inside a migrate). `build_pool` ROLLS BACK its read transaction after the `inputs` stage, before the
node steps (no caller holds writes there). THE POOL BUILD CLOCK (`pool_job.BuildClock`) starts first thing in the job
with the RQ job's own timeout as its limit (none by hand): the driving-field step gets the time left minus 900 s, is
skipped under 60 s, and a timeout or skip saves the pool with driving unavailable plus one WARNING and one Error Log row
"Match pool built without driving fields"; past 50 % of the limit, one WARNING and one Error Log row (both committed at
once). The `boq_rate_match` logger is set to INFO (Frappe's default off the dev server is ERROR): one line per stage as
it ends, one summary line. TIMES: production 2026-11-25 (e2-standard-4) `secs` corpus 92.6, inputs 77.2, pricing_step
103.1, driving_fields 2599.8 (86 %), readings_view 1.4, selection_index 139.7, total 3013.9. The pricer speed-up
(catalogue memo, machine read, pair skip; output byte-identical, `scripts/_instruments/pricer_identity.py`) measured on
r7 over the 2026-11-17 data (23,835 stored rows): driving over all rows 763.0 s -> 331.7 s (43 %), the 60-per-category
sample 140.9 s -> 53.0 s (38 %, 3 runs each). One full build there by hand after it: corpus 40.9, inputs 39.1,
pricing_step 21.4, driving_fields 324.6, readings_view 0.2, selection_index 72.3, total 498.4 s (36,886 rows).

**THE SHOWN MATCHES ARE IN DISPLAY ORDER: GREEN, THEN AMBER, THEN RED; WITHIN A COLOUR THE JUDGE'S OWN ORDER (owner
2026-11-03 11:06 "yes").** `match_run.display_order` - not `judge.ordered` (SAME > CLOSE > UNCLEAR puts red before
amber). DIFFERENT is never stored as shown. Each stored match carries the candidate's key (boq / sheet / excel_row),
verdict, colour, N1b note, its supply / install / total rate AS STORED in BoQ Cell Pricing (`combined_rate` is the
total; nothing is derived), unit and date priced; each row also keeps the judge's raw order.

**THE WAIT IS DISCLOSED BEFORE THE RUN AND THE PROGRESS SHOWN DURING IT (owner G1; 2026-11-03 11:11 "total estimate -
suggest rate + historical rates - with splits - give a safe number").** With matching ON the Suggest confirm dialog
carries ONE line: total + split, each phase rounded UP to whole minutes (`rate_match.PACES`, served by
`get_match_settings`): Suggest = 13 s + 53 s x ceil(rows / 20) (DEV2-B5: a p90 quantile fit on 189 stored complete runs,
the per-batch part raised once 48 -> 53 so that EVERY size band - 1-20 / 21-100 / 101-300 / >300 rows - is covered in
>= 90 % of runs; `rate_match.estimate_coverage` + the 189-run fixture in test_rate_match prove it); matching = 65 s +
0.45 s a row (DEV2-B4 S4, re-checked on B5 S1: 12 / 12 runs covered). `RateSuggestProgressModal.matchWaitEstimate` and
`rate_match.suggest_estimate_minutes` are pinned equal. Re-fit when Suggest's batching or model changes; a completed
selected-row run stores no pass size (scope_rows is cleared), so size it from the capture log or leave it out. The
progress modal follows the Suggest phase with "Matching with previously priced BoQs - x of y rows", elapsed and time
left, ending "done" / "failed: <reason>". Switch OFF: neither appears (the modal proved DOM-equal to the pre-B4 one).
THE CONFIRM BOX'S MATCHING PART COUNTS THE ROWS THAT NEED A NEW SPEC CARD (DEV2-B8, owner 2026-11-06 12:42; production's
watched run BOQ-26-00344: 81 rows, 38 new cards, 142 s against a shown 2 minutes). Matching = 49 s + 0.40 s a row +
2.0 s a row with no valid card (`PACES.estimate_match_*`; a p90 per term, DEV2-B4's method, on the 16 stored dev2 match
runs + that production run: covered 16 / 17 = 94.1 %, the watched run 157.4 s -> 3 min), rounded up to whole minutes.
The page asks `rate_match.count_rows_without_card(boq, sheet_name, excel_rows)` (READ ONLY: `cards.plan_sheet` with
the settings' card model - the same planner the run's card step uses) in the confirm box's open handler for the rows
the press will read (`RateSuggestProgressModal.suggestReadRows`); until it answers, or if it fails, every row counts
as needing a card (the safe side). `matchWaitEstimate(rows, paces, rowsWithoutCard)` and
`rate_match.match_estimate_minutes` are pinned equal (the same cases in vitest and `test_match_estimate`, whose
17-run fixture proves the coverage); the sentence is unchanged, only its numbers. A card step is waves of parallel
calls, so a sheet where EVERY row needs a card is over-estimated (361 rows: 16 min against ~3) - cards at commit and
the one-time fill-in keep that rare. The RUNNING modal's time left still uses B4's 65 s + 0.45 s a row (unchanged).

**THE "PREVIOUSLY PRICED" CARD SHOWS MATCHES, NEVER A VALUE TO USE (owner R-H2AI 2026-11-02 15:21, mockup 15:23; COLOURS
16:13; G4 (a) / G13 / G14 (a); DEV2-B5).** The page builds the helper as a closure over `get_match_results` (only while
matching is ON; otherwise the static stub, reference-identical) and it returns a DECLINE that carries `matches`
(`rateHelperTypes.NoSuggestion.matches`), so it can never badge or "Use". The card: the rate range = min - max of the
shown matches' TOTAL (supply + install where split, else the combined rate), leaving out not-a-match ones and ones in
another unit (`normUnit` folds spellings - "Nos." = "Each", "RM" = "Mts." = "Metre"; an unknown unit is never "other");
up to 5 matches in the stored display order; each dot carries its words as title + aria-label ("Likely the same" /
"Check - a spec is stated on one side only" / "Close - a spec differs"); greyed states "Matching not run yet" /
"Matching ..." / "No earlier match found", and a failed row or run in PLAIN WORDS (DEV2-B6, owner 22:55):
`rateHelperRegistry.plainMatchFailure` maps every stored reason - "Couldn't check earlier BoQs for this row. Run
Suggest again to retry." for not sent / refused / call failed / every unreadable reply / a stopped run / ANY unknown
reason (never raw text); "Earlier BoQs are being prepared. Try again in a few minutes." for `pool not ready`; own words
for too_large, switched off and a changed Suggest run - and the stored technical reason is ONLY the greyed card's hover
title (`NoSuggestion.detail` -> the panel's `title`, owner answer 3). THE OPENING ICON (DEV2-B6, owner 23:02 / answer 2):
on a row with a rate-helper result (a badge on any rate cell, or "Previously priced" matches - the page's
`matchResultRows` prop) every rate cell shows a 16 px sparkle visible without hover ("Open rate suggestions", tooltip +
aria) beside its badge / tick (`PricingGrid.rateHelperOpenerKind`); a row with no result keeps the faint opener. A RATE
column's default width is 150 px (`RATE_COL_SEED_PX`, owner answers 4 / 5) so that line never spills into the column to
the left; every other column keeps its seed and a dragged width wins. THE POP-UP MOVES (owner 23:22): dragged by its top
bar, no dimming overlay, `clampDrag` keeps it inside the window (the top bar never leaves the screen), once dragged it is
anchored by its top-left corner (a taller match never moves its top bar), centred again on the next open; close / Esc as
before; a click on the page behind does not close it; Radix keeps focus in it. The pop-up reads `get_match_detail` (only a
SHOWN match): the matched row's payload rebuilt by the pool's builder (`cards.sheet_items` -> `extraction._ai_item`),
`can_open` = frappe read permission on that BoQ AND (client) `boqAccess.canOpenBoqHub`. The pricing route reads
`?row=<excel_row>` (`rowParamOf`): clears the view filters and scrolls there once. The pre-run panel list carries the
closure too (`buildHelperList(preRunHelper, previouslyPricedHelper)`, pinned in pricingSheetHelper.test - owner answer 3),
so a row before any Suggest run shows "Matching not run yet".

**"NOT A MATCH" IS APPEND-ONLY FEEDBACK (owner R-H2AI: captured to improve matching later, with Undo; DEV2-B5).**
Doctype `BoQ Rate Match Feedback`: one row per action (`not_a_match` / `undo`), reason from a fixed Select (Different
spec / item / unit / scope / Other), optional note, user, time; never edited or deleted (the controller refuses both).
The current flag of a (row, match) at a committed version = its LATEST row (`rate_match.current_flags`). Mark / undo
check that the run SHOWS that match on that row and that the user can price the sheet (current version = the run's,
not deliberately locked, the single-editor lock free / theirs / stale - READ, never taken). Its `user` column is a
Postgres reserved word: quote it in any raw SQL. Nothing reads the feedback into matching yet (a later slice).

**CARDS MADE ELSEWHERE ARE LOADED ONLY UNDER R-H2W (owner 2026-11-01; DEV2-B5, B6 reuses it).**
`scripts/_instruments/load_spec_cards.py` reads a KEYED cards file `{key, payload_sha256, prompt_version, model, card}` and
loads a card only when the sha equals the row's CURRENT payload sha, the prompt version the current card prompt's, and
the model the settings' card model; it never overwrites a stored card of any status; `--dry` uses a read-only
connection. DEV2-S8's `haiku_cards_all.jsonl` has no key: B5 proved each card's sha / prompt / model from S8's (and
S6 / S7's) archive into `s8_cards_keyed.jsonl` (27,681 / 27,681). The pool reads cards at BUILD time: rebuild the pool
after a load. `scripts/_instruments/export_spec_cards.py` (DEV2-B6) writes every OK card of a site as exactly that keyed
file (key = where the card was made; `card` = card_json parsed, so a re-load stores the same text) with a summary (rows,
distinct keys / shas, prompt versions, models, bytes, sha256); read-only connection. THE FILE HOLDS CLIENT BoQ TEXT: it
lives in the site's private folder or a slice folder, never in the repo. dev2's export loads back as all skip-exists
(27,372 / 27,372), and `test_export_spec_cards.TestLoaderRehearsal` deletes and re-loads one BoQ's cards inside a
rolled-back transaction (byte-equal, count unchanged).

**GO-LIVE OF HISTORICAL MATCHING (DEV2-B6 prepared and rehearsed it on dev2; the owner / Abhishek deploy).** The pack is
`H2_GoLive_Checklist_2026-11-03.md` (the DEV2-B6 slice folder). In short: deploy the branch the usual way (production's
`bench build` also builds the server pricing step, Node 18) -> migrate (three new doctypes `BoQ Row Spec Card`,
`BoQ Rate Match Run`, `BoQ Rate Match Feedback` + the AI settings' "Historical matching" fields; no patches) -> confirm
`match_enabled` = 0 -> fill the card / judge model (`claude-haiku-5-5`) and prices -> read the pricing step's stamp ->
load the dev2 cards file with `load_spec_cards.py --dry`, then without (a skip-mismatch share = rows changed since the
dev copy) -> build the pool once by hand (`pool.rebuild_pool(force=True)`, ~8 min) -> check the 06:00 entry -> the owner switches
`match_enabled` ON and `match_cards_at_commit` ON -> one watched real run -> AFTER GO-LIVE, outside working hours, the
ONE-TIME CARD FILL-IN (below; checklist v4 section 7: `fill_spec_cards.py --dry`, the real run, then `pool.rebuild_pool(force=True)`).
Checks first (read-only): worker Node 18.x, a worker on `long`, System
Settings time_zone Asia/Kolkata, the scheduler on, ~6 GB free for a pool build, the Anthropic key present, no rate-master
asset in the diff (Deployment Mode does not apply). ROLLBACK: untick `match_enabled` (instant; Suggest unaffected); a
code revert only if needed; the new doctypes are inert; nothing to undo in the rate master. LIVE ON PRODUCTION since
2026-11-06 (release 2.11.55, develop -> main; Abhishek's go-live answers to checklist v4). Checklist v5
(`H2_GoLive_Checklist_2026-11-06_v5.md`, the DEV2-B8 slice folder) records what production met - the image holds no
git (read the image version label), Node 22.23.4 (byte-equal), ONE worker for every queue, all 16 settings typed,
a pool build ~20 minutes - and its section 8 is the B8 fix release: code only, no migrate, no setting; the check after
deploy is that a stale-pool daytime run queues no rebuild.

**THE ONE-TIME CARD FILL-IN CARDS EVERY EARLIER PRICED ROW THAT HAS NO VALID CARD, NEWEST BoQs FIRST, WITH CARD CALLS
ONLY (owner 2026-11-04 12:40-12:45: "build the spec cards of existing BoQs at once without triggering its suggest
rates"; "a one time exercise which we will do after deployment"; DEV2-B7).** `scripts/_instruments/fill_spec_cards.py
--site <site> [--dry] [--limit N] [--boq B]... [--no-newest-first] [--report f.json]`, run in the bench container from
frappe-bench. THE ROW SET is the pool's own corpus (`pool._corpus`: every current committed sheet's priced,
rate-editable rows) minus test projects (`pool.is_test_project`) - not today's KEPT subset, which moves as versions
settle. VALID = an ok card for the row's CURRENT payload sha + `cards.prompt_version()` + the settings'
`match_card_model` (R-H2W; `match_index.StoredCards`' own lookup); a row with only an older card (stale) or a
malformed / failed card of its current key is carded, the older card STAYS, an ok card is never overwritten. It cards
through `cards.card_sheet(boq, sheet, excel_rows=...)` per sheet - the commit job's function (payload, sha, prompt,
<= 20 rows a request, the call runner's limits, parse, store): NO card logic of its own, no Suggest, no matching run, no
setting; it writes only `BoQ Row Spec Card` rows (their tokens / USD are the spend record). A row whose payload equals
an earlier row's in the run is left to that card (cards are shared by sha). ORDER: BoQs by their latest sheet commit,
newest first (so a stopped run has done the recent BoQs), then sheet, then Excel row. `--dry` uses a read-only
connection, builds no client and projects from `cards.plan_sheet` (calls, chars / 2 in, 495 out tokens a row, 31.6 s a
call wave, sheets one after another). SAFE TO STOP AND RE-RUN: a sheet's cards are committed as soon as its calls come
back; a re-run skips what is valid; a malformed / failed / refused row is listed with its reason and not retried in that
run; a 429, usage limit, burst, error or Ctrl+C stops cleanly with the summary (exit code 1). It never rebuilds the pool:
it prints `bench --site <site> execute nirmaan_stack.services.boq_rate_match.pool.rebuild_pool --kwargs "{'force': True}"`. CARDS AT COMMIT
(`match_cards_at_commit`, go-live step 3.10) card every rate-editable row of a sheet committed after go-live, priced or
not (the payload holds no rate, so pricing never stales a card); what only the fill-in covers is the go-live gap, rows of
a pre-go-live sheet priced after the fill-in ran, and a commit card that failed - hence one re-run about a week after
go-live. dev2 (DEV2-B7): 30,766 pool rows, 1,387 test-project rows skipped, 27,703 valid, 1,676 none (1,621 distinct
payloads), 0 stale; the dry run projected 132 calls / ~1.96M tokens / ~$0.52 / ~44 min; the capped trial is in the
DEV2-B7 plan entry. Tests: `test_fill_spec_cards`. TRAINING BoQs STAY OUT OF MATCHING AND THE FILL-IN ONLY UNDER A
TEST-PROJECT NAME (owner answers 1 / 2 to DEV2-B7: BOQ-26-00366 / -00369 / -00371 / -00386 are practice BoQs): the only exclusion is
`pool.is_test_project` ("testproject" in the project name, spaces removed), so a confirmed training BoQ's PROJECT is renamed
(prefix `Test Project - `; go-live checklist v4 step 3.5b, before the card load and the pool build) - never a new rule
in code, never a data change from dev.

**THE SERVER PRICING STEP IS BUILT FROM THE BROWSER'S PRICING SOURCE ON EVERY DEPLOY; IT IS NEVER COPIED, AND ITS PARITY
VITEST RUNS WHENEVER A PRICING FILE CHANGES (owner G2 option A, DEV2-B2).** Historical matching's RULES lane, the values
after the rules and the readings view come from `services/boq_rate_match/pricing_step.py`, which runs
`_build/pricing_step.mjs` under `node`. That file is git-ignored; `frontend/scripts/build_pricing_step.mjs` builds it from
`rate-helper/serverPricingStep.ts` (re-exports of the pricing functions + `priceRowsForMatching` + `measureDrivingFields`,
NO pricing logic), and the frontend `build` script runs it - so production's `bench build` rebuilds it from source on
every deploy, for Node 18. Never port, copy or snapshot pricing logic or pricing knowledge into Python or a committed
file: not the rules, not their output, not a list of the fields that drive a price (W1's driving fields are MEASURED by
the pricer at every pool build - owner answer 3 to DEV2-B2 Q4); never edit the built file. Each value carries a stamp
(the bundle's input-source hash + the asset version: latest snapshot + the served catalogue's hash); a stale stamp is
recomputed. A missing bundle / bad stamp / no `node` / an error makes the RULES lane "unavailable" with the reason (and
the readings view empty); the other lanes run on. `serverPricingStep.parity.test.ts` (Parity 1: source vs the
deploy-built bundle, both exports, the latest assets) joins every targeted set that touches a pricing file, and the
asset-pin search lists it after every mint (a [prefix] reader). The catalogue it prices with is the BROWSER's:
`get_rate_master_items` (brand projected into attributes) + `get_rate_category_config`, merged in the page's order -
NOT the replay dump's raw rows (they differ on brand-reading rows: 7 LMS rows price only with the projection, DEV2-B2
Parity 2).
DEPLOY NOTE (DEV2-B2): the frontend build produces the bundle (`yarn build` -> `node scripts/build_pricing_step.mjs`;
no migrate), and the worker that builds the pool or runs matching needs `node` on its PATH (production's image: Node
18.18.2 on every service; the bundle targets node18 and builds byte-equal under 18.18.2). The pool rebuild is ONE call,
`pool.rebuild_pool()` (`pool_job.rebuild`, under the pool's FileLock; `force=True` by hand, #1741). THE 06:00 REBUILD (owner 2026-11-02 21:41, DEV2-B4):
hooks.py cron "0 6 * * *" -> `rate_match.daily_pool_rebuild`, which ENQUEUES `pool.rebuild_pool` on `long` with a
3600 s timeout - never point the cron at rebuild_pool itself: Frappe runs a "Cron" job on `default` at 300 s and a
build takes ~450 s. Frappe's cron reads the SYSTEM time zone (now_datetime -> System Settings time_zone): dev2 holds
Asia/Kolkata; PRODUCTION MUST HOLD Asia/Kolkata for 06:00 to be IST, and its scheduler must be on. `ensure_pool`'s 24 h
age check stays as the fallback; a suite that re-saves a rate-master item makes the cached pool stale (rebuilt on next
use).

**LMS PRICING IS INVERTED RELATIVE TO ITS OWN FIRST DESIGN, AND THE FACTOR IS 1.3 EITHER WAY
(owner ruling, asset v55).** For `lighting_mgmt_system`: **BCS = the catalogue `rate`
EXACTLY AS STORED, unrounded; BoQ = `roundup(rate x 1.3, tens)`.** The original design said the
opposite (rate AS the BoQ rate, BCS = rate / 1.3) and the hand-priced data falsified it -- most
matched rows land EXACTLY on 1.25 or 1.30 ABOVE the catalogue rate, so the rate is the COST basis. ⚠️ **Because the factor is 1.3 in both readings, a build with the division
restored looks arithmetically correct and is systematically wrong (~23% under-quoted). IT WOULD
SURVIVE REVIEW** -- which is why it is pinned from both sides: `test_lms_01`/`02`/`04` (config) and
the `LMS: the inversion` block in `ratePipelineInterpreter.test.ts` (arithmetic). Worked example:
Lutron 24,500 -> BoQ 31,850, BCS 24,500; the direction proof is 2,250 -> **2,930** (never 2,920).
⚠️ **LIMIT: a wrong description pick yields a confident, plausible, wrong price with NOTHING
downstream to check it** -- the pick IS the price. AI confidence and the panel's rendering of the
chosen description are ADVISORY ONLY; neither gates anything.

**A RATE-MASTER ITEM HASH USED AS A STABILITY GUARD MUST EXCLUDE `name`.** `load_rate_master(
replace=True)` flips prior rows `active = 0` and INSERTS new ones, so `name` regenerates by design
(freeze-and-supersede) and a raw hash ALWAYS moves across an import while nothing about the data
changed. Hash the CONTENT (kind/brand/unit/attributes/rates/item_uid/source). `BoQ Cell Pricing`
remains the unchanged-price guard.
**AND THAT GUARD MUST ORDER BY A TOTAL KEY -- `ORDER BY name`, or hash the SORTED row set.** The
same class of defect, one level down: an `ORDER BY` on non-unique columns (`boq, sheet_name,
excel_row, col_letter, pricing_version`) lets PostgreSQL return tied rows in ANY physical order, so
three consecutive runs produce three different hashes with ZERO database change. **A guard that reports a change when nothing changed is
worse than no guard** -- it burns the trust that makes the real signal actionable.

**SCOPE A SLICE BY WHAT IT CHANGES, NOT BY THE FILES YOU EXPECT TO TYPE IN (owner ruling,
after repeated occurrences).** **WHEN A SLICE CHANGES BEHAVIOUR, EVERY TEST THAT PINS THAT
BEHAVIOUR IS IN ITS BLAST RADIUS AND BELONGS IN ITS SCOPE** -- including every phrase pin on rule
text it rewords, wherever that pin's file lives. Retire such a pin by INVERTING it -- assert the new
truth (for a wording change: the old wording is ABSENT and the surviving claims are PRESENT) and keep
it failing for anything else -- never by deleting it: a deleted pin checks nothing.

**READ-TIME COLUMN PROJECTION -- a `BoQ Rate Master Item` COLUMN can behave like an ATTRIBUTE
(owner-chosen option (C)).** A column named in `extraction.PROJECTED_ITEM_COLUMNS`
(today: `brand`) is copied into the item's `attributes` map at READ TIME, at exactly **TWO
chokepoints and no others**: the three `extraction.py` catalogue readers (via the shared
`_row_attributes` / `_item_read_fields`) and `api/boq/rate_master.get_rate_master_items` -- the ONE
`items` array that feeds every frontend dropdown reader AND all 13 `ratePipelineInterpreter.ts`
matcher sites. **NOTHING IS STORED**: no write, no migration, no backfill, no asset mint, so every
row past and future behaves identically and a historical row self-heals. Adding another column is
**ONE word in that ONE tuple** -- the api site reads it from `extraction.py` (api -> service, the
legal direction), so the two sites can never drift; a second copy is exactly the disagreement-at-the-
worst-moment the BCS import-direction law forbids. A STORED attribute always WINS over the
projection, and a blank column contributes NO KEY (never `""`, never `None`).
**THE LOAD-BEARING INVARIANT: nothing may read a projected item and write its `attributes` back**
-- that would PERSIST the projection and recreate the duplication this design was chosen to avoid;
guarded by `test_rate_master.TestBrandColumnProjection.test_bp_07_a_write_path_never_persists_the_projection`.
**A derived key now sits in a map whose other keys are stored, deliberately** -- precedent:
`commit_pipeline._derive_attached_notes`, *"DERIVED, not carried"*.
⚠️ **Two rejected alternatives, recorded so neither is re-proposed:** WRITING brand into the stored
`attributes` breaks the CSV round trip (`csv_exporter._keys_for` derives columns from OBSERVED item
keys while `LEAD_COLUMNS` already holds `brand` -> two `brand` headers -> `classify_columns` refuses
the whole file, for the whole discipline) and reaches only new uploads; WIDENING the dropdown readers
to a column whitelist is HALF-EXTENSIBLE, because the readers and the matchers are disjoint code
(3 vs 13 sites, one of them dot-indexed) -- it would ship a picker selecting a value no pipeline can
match on.

**AN EXTRACTION RULE CANNOT BE EDITED IN ISOLATION (owner-locked, measured).** Every
`rules` entry of a rate-master category config is injected into ONE `ESTIMATOR_RULES` block in the
extraction prompt, so **a phrase quoted inside one rule is visible to every other question the
payload asks** and the model will match it wherever it fits. Nothing in the config shape hints at
this -- a rule reads like a private instruction and is not one. **THE CONVENTION: a rule STATES ITS
TEST; it does NOT quote corpus text.** A stated test leaves no string for another question to
collide with. Measured: an R12 rewrite that quoted corpus text fixed its own field and silently
flipped a DIFFERENT rule's verdict (R13, circuit inclusion) on the rows carrying that string.
`test_pw_cs_19` enforces the convention mechanically for R12 by asserting the guidance quotes
no corpus text; **the same guard now covers R9 and R13** (`test_pw_cs_30`), and must be extended
again when rewording any other rule.

**THE GATE THAT COMES FIRST — FACT TO READ, OR CALCULATION TO APPLY? (owner-locked).**
**Before writing ANY extraction wording, ask which it is. A CALCULATION DOES NOT GO IN THE PROMPT AT
ALL.** The model READS FACTS; every substitution, ladder and conversion belongs in deterministic code
or config -- the `extraction.py` corrector layer (`point_type_of`, `force_absent_dependents`,
`correct_four_pole_mcb_picks`, `apply_conductor_floor`) exists for exactly this, and carries the
doctrine in its own docstrings: *the prompt sentence is guidance; this is the enforcement.* Writing
the point-wiring conductor floor as prose in R9 caused repeated cross-talk failures; moving the
arithmetic into `apply_conductor_floor` stabilised the reads. **A rule may say how to READ a spec; it may not say what to COMPUTE from it.**

**THE ATTRIBUTE `type` IS AN INSTRUCTION THE MODEL OBEYS OVER THE SHARED BLOCK -- A `number`
ATTRIBUTE CANNOT BE ASKED FOR A TOKEN "AS WRITTEN" (measured on the bare-box size read).** Told in
`ESTIMATOR_RULES` to write a box's module count "exactly as the text writes it", the model still
CONVERTED: a written "9/8M" came back as the number 9 and a written "1/2 module" as 1 or null, never as
the token. The projected `{id, label, type}` is a stronger channel than any sentence beside it. So a design
that needs the raw token for a CODE pick must give the attribute a text-capable type (the api validator
refuses a value-less `choice`), or accept that the model performs the pick; a `number` type plus a code
parse only LOOKS like "as written, code picks" -- on a written range the model has already chosen.

**A `module_fit` LADDER HAS TWO READ SITES, AND A LADDER KEY WIRED ON ONE ALONE SHIPS HALF
(owner-locked).** The floor branch (rows with a plate or contents) and the zero branch (a
bare box) are SEPARATE reads of the same ladder spec; `on_zero_from` is read only on the zero branch by
design, `floor_from` only on the floor branch. A key that must reach the pricer on every row --
`pick_from`, the pricer's pick -- is read at BOTH, through ONE shared reader (`readPick`) so the two
sites cannot disagree. **Confine such a key by KEY PRESENCE, never by a category name in code**:
point_wiring and popup_boxes carry the same ladder shape and no `pick_from`, and stay byte-identical.
**Every ladder key that names an attribute is `_ref`-guarded in `_validate_config`** -- an unguarded
`on_zero_from` typo once read silently as "assumed 3M".

**A CONFIG ATTRIBUTE ADDED AFTER A RUN REFUSES EVERY OLDER ROW OF THAT CATEGORY -- A RECURRING DEFECT,
AND THE READ SIDE IS NOW TOLERANT, NOT THE CAUSE (owner ruling: "Treat a never-asked field as
answered").** A stored run row carries only the keys asked at ITS extraction; the panel gate walks the CURRENT
config's list, so every later, panel-visible, non-derived attribute reads blank on every older row.
`pricingSheetHelper` distinguishes **KEY
ABSENT** (never asked -> the config default: `extraction_defaults` scalar / `requires_named`-on-a-filled-item,
or `allow_none` -> "None"; badged `defaulted`, no confidence shown, a trace line naming it) from
**PRESENT-NULL** (asked and blank -> a real read failure, still refuses). **The distinction holds ONLY because
`extraction._extract_batch` writes a cell for EVERY asked attribute, null when unanswered -- an extractor that
stops doing that silently turns every read failure into a "never asked" default.** A field with no sensible
default (`face_mm`) keeps refusing by design; a `{default, text_overrides}` spec is not reproduced at read
time. **The hazard, owner-accepted: a row that genuinely has a third socket now prices LOW with nothing
downstream to catch it; the badge is the only guard.** A new visible attribute without a default or
`allow_none` will break every older row again -- give it one, or accept the refusals knowingly.

**THE SHARED AI-REPLY PARSER RETURNS THE FIRST BALANCED SPAN THAT PARSES AS A LIST OF DICTS -- NOT
THE FIRST LIST.** `boq_category.ai_voter._extract_json_array`
serves THREE callers by identity -- the classifier voter (`ai_voter._ai_batch`), the certified harness
(`harness/electrical_classification_harness.py`) and the rate extractor (`boq_rate_master.extraction`,
imported at module top) -- so a change there reaches all of them and both users must be proven unchanged.
A whole-sheet rate run once halted because the model prefaced its answer with prose quoting its allowed
values (a bracketed list of numbers) and the parser took that list as the reply. **The model was not misbehaving** -- any reply that
reasons out loud and happens to contain a bracketed list trips the same wire, on any category, at random --
so **the fix lives in the parser, never in a prompt**: a balanced span whose elements are not all dicts is
skipped and the scan continues; a reply holding ONLY such a list still ends in the loud `ValueError`. Do not
re-narrow it to "first list", and do not add a prompt sentence asking the model not to explain itself.

**A DEF'S `type` IS BOTH THE SCREEN AND THE MODEL'S INSTRUCTION (owner-locked, v61).**
`extraction.build_attribute_defs` projects `{id, label, type, values}` into the prompt, and a `number_choice` -- the
on-screen dropdown type -- reaches the model as a CLOSED LIST that the prompt tells it to pick from; `_coerce_value_ex`
then nulls anything off the list. Shown the ten stocked tray widths, the model returned 50 for an "80 x 50mm" tray and
a live row priced wrong. **`extract_as: "number"` on a def is the split: the panel keeps its dropdown (the frontend
keys on `type`), the model is asked for a FREE number with no `values`, and the ladder / the SWG map fit it code-side
afterwards.** It is honoured at ONE chokepoint (the projection; the coercer reads the projected def, so it follows by
construction) and guarded by `rate_master._KNOWN_DEF_KEYS` -- attribute definitions had no key allowlist, so a
misspelled key would have shipped the closed-list behaviour silently. Only defs whose document number can
legitimately be off-list carry it (cabletray `width_mm`, `thickness_mm`); for a catalogue pick or a Yes/No the closed
list is right. **STORED DATA CANNOT PROVE THIS CLASS** -- stored verdicts showed nothing moved while the defect was live,
because stored values never pass through the coercer again; only a fresh read (spend, on a live sheet) catches it.
Where a stated value has no stocked match the field is left BLANK with the `no_match` note (never a snapped value).

**AN ATTRIBUTE THE MODEL IS ASKED FOR IS NOT THEREBY READ AT PRICING TIME (owner rulings, v62).**
`popup_boxes.has_modules` ("Includes modules") was an extraction instruction (rule P1) that no pricing step read, so a
row priced identically with the switch at Yes AND at No. **A Yes/No switch that must change the price needs a DECLARED
STEP KEY that ONE reader interprets** -- here `module_fit.params.include_when: {attr, equals}` and
`ratePipelineInterpreter.moduleFitGateVerdict` (equal -> today's path byte-identical; blank -> refuse; anything else ->
every term item, ladder bind and blank bind takes the None sentinel in `fitLabels`, so the existing `none_skips` lines
zero and the selection is never written -- the picks stay on screen, uncharged). **Confined by KEY PRESENCE, never by a
category name**: `module_fit` is shared, and a step without the key is pinned byte-identical per category. Four config
mechanisms were measured unable to do this and must not be re-tried for it: `if_attr` on a qty (loses the stated
quantity, leaves `module_fit` ungated), `conditions` (dead on the assembly shape), `absent_when` (absent from
`module_fit` / `component_ref`), `map_attribute` (cannot override a stated value). The validator `_ref`-guards `attr`,
checks `equals` against the def's `values` (a typo would exclude every Yes row) and requires `none_when` on every term;
**the loader does not run the validator, so an asset typo passes at import.**

**A UNIT CONVERSION BELONGS IN CODE, BUT AS THE VOCABULARY THE CATALOGUE SPEAKS, NEVER AS ARITHMETIC (owner-locked).**
A conduit written in inches converts through a TRADE-SIZE table (`inch_trade_mm` on the def: three-quarter inch is
20, one inch is 25, one-and-a-quarter is 32, one-and-a-half is 40, two inch is 50), applied by the extraction corrector
`apply_inch_trade_size` on the `apply_conductor_floor` precedent. **Multiplying by 25.4 is wrong in a way that survives
review**: 25.4 overshoots the 25 rung so a next-higher ladder buys 32, and 50.8 sits above the top rung so a stocked
two-inch conduit refuses -- and the model, asked for a free number, converts arithmetically on EVERY sheet (measured on
fresh reads of both sheets), so the table is the only thing that lands the value on a rung. The table may name an
UNSTOCKED trade size (one-and-a-half is 40): that is correct, the `catalog_fit` ladder then buys 50. Confine such a
corrector by KEY PRESENCE on the def, never by a category name -- the corpus's many non-conduit inch tokens sit on rows
whose defs carry no table. ⚠️ A `catalog_fit` `bind` is a LABEL SLOT and a `where` "@" reference may name a
`map_attribute` TARGET (industrial_sockets): the validator reference-guards neither as a plain definition, and
re-tightening that refuses a shipped config.

**A CONFIG KEY THAT VALIDATES BUT NEVER EXECUTES IS WORSE THAN ONE THAT DOES NEITHER (owner-locked).**
It reads as live to the next author, and it is how a wrong price hides: `conditions` on an assembly-shape
`component_ref` passed the validator and was never read; `qty.if_attr` naming a non-existent attribute passed and
priced the row WITHOUT the component, silently. Three rules follow. **(1) The validator REFUSES a key the interpreter
cannot run on that shape, by name -- it does not implement it** (the legacy semantics bind `cond.params` into a
`formula`; assembly has neither, so there is no meaning to execute). **(2) Every name a step READS is checked in the
NAMESPACE it reads from:** an attribute id through `_ref_or_map` (a `map_attribute` target needs no definition);
`qty.from_fit` reads the RUN SCOPE, so it is checked against the ctx binds DECLARED BY AN EARLIER STEP of the same
pipeline -- a plain `_ref` there refuses every shipped use (most read a module_fit `blanks.bind`, not a circuit_fit
bind). **(3) The ONE predicate runs at BOTH writers:** it lives in `services/boq_rate_master/config_validation.py`
(moved DOWN so the loader can import it without a service reaching into `api/`; `api/boq/rate_master.py` re-imports
every name) and the loader runs it over the config AS STORED (`_loaded_config`: discipline stamped, goldens merged)
BEFORE the first write. Before switching such a gate on, sweep every asset on disk plus the live rows (the one
known refusal, v12 `point_wiring.switch_item`, a `choice` with no values, is a real defect in a retired asset).
**A test that loads a historical asset through the loader is in the gate's blast radius** -- repair the fixture in memory and pin the untouched file as REFUSED; never add a `validate=False`.

**EVERY HVAC RATE-MASTER ITEM KIND IS PREFIXED `hvac_`, AND AN ITEM KIND IS NEVER SHARED ACROSS DISCIPLINES
(owner-locked).** The interpreter's `matchMasterRow` filters items by KIND and attributes, never by discipline, so
one kind name used by two disciplines lets one discipline's rows into the other's matches with nothing on screen
saying so. The mint gate's `--latest` mode proves the latest files of every series disjoint, and
`test_rate_master` pins the prefix and the disjointness; a new HVAC category adds kinds under the prefix, never a
bare or Electrical-shaped name.

**EACH DISCIPLINE'S ASSET IS VERSIONED, MINTED, MERGED AND LOADED ON ITS OWN; ONLY THE DISCIPLINE THAT CHANGED
MOVES (owner ruling).** The HVAC series is `rate_master_hvac_all_v<N>.json` with its OWN N, unrelated to
Electrical's; a change to one discipline never mints, copies, edits or re-pins the other's asset file, and the
handover names both versions in one line. The mint gate walks each series' history INDEPENDENTLY and, for a FIRST
version, reports the removal check as NOT APPLICABLE rather than passed (a first file has no predecessor to lose
atoms against; what it checks instead is the discipline stamp, the contents, and the kind disjointness). Snapshot
versions were already per discipline (`write_snapshot` counts within the discipline) and are unrelated to N.

**FOR A CATEGORY THAT DECLARES SPEC-DERIVED ATTRIBUTES, ITEM NAME AND ITEM DETAIL ARE THE SOURCE OF TRUTH;
ATTRIBUTES ARE NEVER HAND-EDITED (owner-locked).** A category opts in with the config key
`attributes_from_spec: true`; its items carry `item_name` / `item_detail` verbatim and every other attribute is
READ from them by the deterministic `services/boq_rate_master/spec_reader.py` -- no AI, no fuzzy match, a spec
either fits a rule or is stored flagged (`spec_status` / `spec_note` inside the attributes JSON) with the exact
reason, never guessed. The CSV omits the derived columns and a typed derived value is refused; the screen shows
them read-only ("read from spec"); the manual add / edit endpoints accept the two text keys only and run the SAME
reader. A category without the key is byte-identical to before (`spec_categories` is empty for Electrical), so
the fix for a wrong attribute is always the text or the reader's rules, never the cell. A flagged item must never
match in pricing.

**A CATALOGUE ITEM KEEPS THE SHEET'S OWN ITEM TEXT, VERBATIM, AS A DECLARED ATTRIBUTE (owner 2026-10-10, slice 12e-1b:
"it should be kept exactly as per the excel file. we cant drop it").** The Rate Master grid and the rate file show an
attribute ONLY when the category config declares it in `attribute_definitions`, so the key and its definition travel
together: Insulation keeps its column A as `type`, ADP as the spec-read `item_name`, and Piping (HVAC v35) as a plain
`item_name` declared FIRST -- rendered after brand and unit, before the other attributes; in the all-categories file a
plain `item_name` shares ADP's text column (one column, told apart by `category`). The key is mandatory on every Piping
item (`test_piping_v34.test_07`; no loader validator checks declared attributes against items).

**A SPEC SUGGESTION IS STORED ONLY AFTER A USER CONFIRMS IT; A CONFIRMED ITEM RECORDS WHO AND WHEN (owner-locked,
T-a / T-b).** When the exact read refuses, `spec_reader.suggest_spec` offers ONE best match by FIXED RULES -- the synonym
table, a one-letter correction of a word of five or more letters to a UNIQUE family word, the exact rules re-run --
never AI, never a size invented, none when a word is ambiguous. Nothing writes a suggestion on its own: the CSV apply
and the manual create / edit endpoints store it only with an explicit `accept` whose fingerprint matches the one that
was previewed ("Suggestion out of date" otherwise), as `spec_status = "confirmed"` plus `spec_confirmed_by` /
`spec_confirmed_at`; a reject, or no match, stays flagged exactly as before. A confirmed row re-uploaded with the same
wording is not asked again; changed wording is a fresh read. A plan row the reader must ask about or flags is `major`
(shown in full) -- the question box renders only in the expanded group and "Accept all shown" acts on every
suggestion, so a collapsed question would be accepted unseen; the expansion rule stays on the server.

**A RATE FILE CARRIES NO SYSTEM-GENERATED COLUMN EXCEPT `item_uid`, `discipline` AND `category`; `kind`
APPEARS ONLY FOR A MULTI-KIND CATEGORY; THE SYSTEM FILLS THE REST ON UPLOAD (owner-locked).** The editable
rate file (`csv_exporter`, both formats, both modes) holds `item_uid`, then
`discipline` and `category` (filled on download, the category as its ID, both TEXT cells -- the only
non-edited columns beside the id), `brand`, `unit`, every column a person edits and the rate / markup columns --
and nothing else the system fills. **The upload REFUSES a file whose discipline / category do not describe the
page it is uploaded on**, naming the rows (a foreign discipline is refused by its rows BEFORE the column check;
a category that is not the discipline's, or a single-category file on another category's page, by row); an
EXISTING item is never moved by editing these cells (a kind claimed by two configs belongs to both); a NEW row
with the cells blank takes the one category the file's rows agree on, else the page's selection when no row says
anything (and the preview's "Uploading into" banner says so); an older file without the columns uploads exactly
as before. The mode ("one category" / "all categories") is decided by the file's VALUES, never by which columns
it has. A hand-added item is minted an `item_uid` through the ONE mint `csv_importer.mint_item_uid`, so it round-trips like an uploaded row; the loader never mints (it carries the asset's uid). `source_sheet` / `source_row` are never written and, on an
OLD file that still carries them, are IGNORED (never an error, never applied). `kind` is written only when the
file holds a category whose config lists more than one item kind (Electrical wiring_cabling, db_switchgear,
popup_boxes; every Electrical all-categories file); for a single-kind category the upload fills it from the
category, and a blank kind on a new multi-kind row is refused by a message naming the kinds. The all-categories
file keeps its `category` column for the same reason. EXCEL IS THE DEFAULT FORMAT and CSV the second option: a
CSV carries no cell types and Excel rewrites "1:6" as a time; the .xlsx marks every
text column TEXT ("@") at cell and column, rates as numbers. Upload accepts both, detected by CONTENT (`PK\x03\x04`),
through ONE row pipeline (`csv_importer.read_upload`); the .xlsx and the .csv of the same content give the same
preview and the same digest. The asset JSON path (exporter / loader / mint) never read the rate file's columns and
is untouched. A same-meaning row is governed by the twin rule below.

**TWO ACTIVE ITEMS THAT MEAN THE SAME ARE NEVER CREATED; A SAME-MEANING ROW UPDATES THE EXISTING
ITEM'S RATES ONLY AFTER THE USER CONFIRMS (owner-locked, HVAC AND Electrical).** "The same" is the
MEANING, never the wording: for a spec-read category (HVAC) the reader-derived attributes plus unit and
brand (a not-understood item has no meaning and never counts; a confirmed one counts like a read one);
for any other category kind, brand, unit and EVERY attribute -- two items differing only in brand are
NOT the same. ONE definition, `csv_importer.twin_identity`, serves the upload preview, the upload apply
(which RE-DERIVES the target and refuses a confirm whose fingerprint is not the one previewed) and both
manual endpoints; do not write a second. It fires ONLY for a new row or an edit whose identity CHANGED --
never for a rates-only edit or an unchanged row, so a re-upload of any file stays zero changes, zero
warnings even where twins exist today. Confirm = the existing item takes the row's rates and markups and
keeps its uid, wording, attributes and spec status (on an edit the OTHER item is updated and the edited
one is not touched); decline = that row is skipped; unanswered = the apply is refused; two new rows that
mean the same are an ERROR. A manual entry may carry no `item_uid` (older entries) and is still an
existing item: the index keys it by document name.

**A CATEGORY WITH NOTHING TO PRICE DECLARES ITS MESSAGE AND ITS PENDING MARK IN CONFIG, NEVER IN CODE
(owner-locked; the HV-10 rule applied to messages).** A rate-master category config may carry two top-level keys:
`helper_message` -- what the rate-helper panel and the calculator show instead of the generic "coming soon" when the
config is not eligible for pricing (e.g. the HVAC vendor-quote categories AHU / DX Unit / Panels / Pumps say
"Take Vendor Quotation") -- and `pending_label` -- the amber mark every EMPTY or ZERO rate cell of a row in that
category shows until a non-zero rate is typed (a visible mark, NOT a submission block). Both are read from the config
at ONE site each (`pricingSheetHelper.declineReasonFor`; the page-built `pendingLabelByCategory` map into the grid's
per-row `pendingLabel` primitive); no category id and no message text appears in frontend code, and a test greps for
both. Such a MESSAGE-ONLY config has empty `attribute_definitions`, empty `pipelines` and empty `item_kinds` -- the
loader admits an empty definitions list ONLY beside empty pipelines -- so it is never eligible for pricing or
extraction, holds no items, and is kept OFF the Rate Master page by the registry flag `holds_items: false`
(`rateMasterPageEntry` is the ONE filter; the fetch targets and the calculator picker read the full list). Before a
suggestion run, a row's decline card shows ONLY when the row's DISCIPLINE has nothing to price (no eligible config
among that discipline's fetched configs, `disciplineHasNothingToPrice`); a discipline with an eligible config
(Electrical) keeps its before-run panel exactly as it was, and the decline-only helper feeds the panel alone, never
the badge map.

**A CATEGORY MAY DECLARE `alias_of`; ITS ROWS RESOLVE TO THE TARGET DISCIPLINE'S CONFIG, ITEMS AND CATALOGUE --
NOTHING IS EVER COPIED BETWEEN DISCIPLINES (owner-locked: "all logic all pricing must be same exactly"; stored ONCE,
shared at lookup, because production edits rates by CSV and a copy would drift).** A rate-master category config may
carry `alias_of: {discipline, category_id}`. Such a config holds NO items, NO pipelines and NO attribute definitions of
its own (the validator refuses any of those beside the key, and a self-alias); every consumer resolves it ONE HOP --
`extraction.resolve_alias` (called by `config_is_eligible(cfg, configs)`, `assemble_population` and `_group_context`,
with `load_configs_with_alias_targets` pulling the target discipline's configs alongside) and the frontend
`pricingSheetHelper.resolveAliasConfig` (used by the helper's `resolveConfig` AND the calculator's layout reads). A
target that is missing, or itself an alias (a chain), has nothing of its own and is NOT eligible: the row shows the
coming-soon card, never an error. An aliased row's extraction context and assembled prompt are BYTE-IDENTICAL to the
target's (pinned), and the calculator gives the SAME figures for the same picks (pinned per golden). Because the
calculator fetches configs and items PER DISCIPLINE, it also fetches each alias target's config and each target
discipline's items (`aliasTargetConfigs` / `aliasTargetDisciplines`, merged behind its own items and deduplicated by
item name -- a shared name would let the own discipline's row win silently, pinned); the BoQ page already fetches every
registry target and Electrical items. Alias entries sit in the registry with `holds_items: false` (calculator-listed,
never on the Rate Master page). **The pre-run rule keys on a discipline having NO eligible config OF ITS OWN
(`disciplineHasNothingToRun`) -- an alias never counts as its own, whatever its target -- and such a discipline's
before-run panel is the REAL helper over an EMPTY extraction map, so vendor / coming-soon cards stay as they were and an
aliased row shows its fields; a discipline with an own eligible config (Electrical) keeps today's before-run panel.**
No discipline or category id is named in code for any of this. The pending mark (`pending_label`) is drawn ONLY in the
grid's editable rate branch -- a heading / preamble row that cannot take a rate shows nothing.

**A RATE-MASTER CATEGORY MAY ASK THE MODEL FOR A LIST OF ITEMS PER ROW (`matching_mode: "item_list"` +
`list_spec`), AND ITS ANSWER HAS THREE STATES THAT CODE MUST KEEP APART (owner-locked).** A VALUE means
the text (row or ancestors) states it; the string `"None"` means NOT MENTIONED and is allowed only on an
`allow_none` def -- it is what lets CODE apply the owner's default later; an ABSENT / null value means COULD NOT
TELL and prices nothing. A row is COMPOSITE only when THAT ROW pays for more than one thing; a part built into a
priced variant (a motorised damper's actuator) is never a second item. Sizes, torques and area bands come back AS
STATED in `text` defs and are never parsed by the model; a `values_by_family` choice is enforced in the parse; a
def's `note` is projected into ITEMS_SPEC (catalogue facts reach the model that way -- the item WORDING does not,
the model picks from the family list). Two checks ride the batch: the TEXT CHECK flags an as-stated string absent
from the row's own payload and NEVER drops it; the SECOND OPINION (`list_spec.second_opinion`, OFF unless declared)
is one review call per row that only FLAGS -- it never rewrites, never drops, never halts, and its cost is counted
apart. A batch drawn across many BoQs collides on `excel_row` (replies are keyed by it)
-- a real batch is one sheet, so never measure with mixed-BoQ batches without ordering them collision-free.

**A ROW MAY PRICE A LIST OF ITEMS; EVERY DEFAULT, LADDER AND CONVERSION IS CODE, NEVER THE MODEL; ONE
UNPRICEABLE ITEM MEANS THE ROW HAS NO PRICE (owner rulings R1-R21 on ADP, owner-locked).** An `item_list` category's
pricing rules live in `list_spec.pricing` (validated by `config_validation._validate_list_pricing`) and are executed
by the PURE frontend module `rate-helper/itemListPricing.ts` through the interpreter's EXISTING steps -- the block
sits INSIDE `list_spec` precisely because both eligibility predicates read `pipelines`, so a category can carry its
whole pricing rule set while staying NOT eligible. Each item is priced on its own and the row is the SUM; the three
states are kept apart in code: a STATED value is used as stated, `"None"` (not mentioned) takes the config default
and is MARKED `defaulted` (the amber mechanism), an ABSENT value refuses with a reason in the owner's language
("no torque stated", "neck 525 is above the largest size on the sheet (450)", "no unit on this row"). Ladders are
next-size-up and refuse above the largest; a range reads as its top; several values refuse; a diffuser matches on
its NECK, never the outer size -- which falls out of ONLY THE NEEDED FACTS reaching the matcher. The catalogue's
`unit` is projected at READ TIME into a copy (`attributes.unit_class`, the brand-projection precedent -- nothing is
written back) so a family's SQM row and its Nos rows are distinct SKUs; a per-number or per-metre row against a
per-sq.m SKU converts by a config `convert` option (W x H, an area band's MAXIMUM, height) on BOTH sides BEFORE the
ROUNDUP(cost x (1 + markup), 0) markup. Derived SKUs (cross-talk sizes, the 750 x 150 x 350 mixing boxes) read their
base per-sq.m row LIVE through `component_ref`, so a CSV edit flows through. ⚠️ **The stored replies return
`ul` as ABSENT on most actuator rows that say nothing about UL, where the prompt asked for "None". OWNER RULING S6
(ADP live) REVERSED the earlier stance FOR UL ONLY: an absent UL answer is read as NOT MENTIONED and the non-UL
default fires -- declared in config (`defaults.ul.absent_as_none`), and the prompt asset was fixed in the same change
so the rule is not covering a prompt defect. ⚠️ **THE "damper and insulation keep absent = blank" HALF OF S6 IS
SUPERSEDED BY OWNER RULING F-1: `absent_as_none` now sits on `damper`, `insulated` AND `variant` beside `ul`, and
on nothing else.** The owner asked for exactly the widening the old line forbade, on measured evidence, so do not
"restore" it. WHAT MADE IT SAFE, and what any further widening must reproduce: a hand read of a seeded sample of
omitted slots found every one of them on a row that genuinely does not state the fact; `VALUE` answers were
unchanged across the corpus, so the model is not reading LESS, it is answering the WRONG ONE of the two silent
states; and `ul`, the one attribute already carrying the key, sat at zero omission while the three did not. **A
widening to any FURTHER attribute still needs its own ruling and its own measurement** -- the evidence, and the
replay that priced the recovered rows without losing any, are in the plan doc.**

**A UNIT MAY BELONG TO A CLASS AND STILL BE A DIFFERENT UNIT OF IT -- AND THE TWO ARE DECLARED IN DIFFERENT
PLACES (owner-locked).** A `list_spec.pricing.unit_classes` spelling is a SYNONYM: the same unit written
differently, nothing scaled. A square foot is not that -- it is an area the catalogue does not quote in, so it is
declared in `unit_factors` as `{class, factor, word}` and **the factor converts the RATE, never the BoQ's
quantity**, before today's ROUNDUP. ⚠️ **Putting such a unit in `unit_classes` instead is the failure that
survives review**: the row matches the class's SKUs and takes their rate unscaled, so the figure is wrong by the
conversion and nothing on screen says so. The validator therefore refuses a `factor` of 1 by name (that is a
synonym, and it belongs in `unit_classes`) and refuses a spelling that already appears in `unit_classes`, so a
unit is declared in ONE place only; `unitClassOf` resolves a factor spelling to its class and `unitFactorOf`
returns null for any spelling a class already holds. ABSENT `unit_factors` is byte-identical to before it existed.

**A ROW THAT STATES NO UNIT, OR A RATE-ONLY SPELLING, IS PRICED IN THE CATALOGUE'S UNIT FOR ITS ITEM;
SEVERAL UNITS REFUSES, NAMING THEM (owner-locked).** No unit at all, or `R/O` / `RO` / `R.O.` / `Rate Only`
(one key -- case and every non-alphanumeric character dropped, so a BoQ may punctuate it how it likes), is
priced in the item's unit WITH A NOTE SAYING SO; where the item is priced in MORE THAN ONE unit it REFUSES and
names them, because there is no default and a guess is a silent wrong price. ⚠️ **This supersedes R12's "no unit
-> refuse" FOR A MISSING OR RATE-ONLY UNIT ONLY**: a unit that IS a unit but is wrong for the item (a spigot row
per metre, an actuator row per sq.m) still refuses -- the BoQ said something and it was wrong, which is a
different fact from the BoQ saying nothing. ⚠️ **"MORE THAN ONE" IS DECIDED ON UNIT CLASSES, NEVER SPELLINGS,
through the SAME `familyUnitClasses` the calculator's picker reads** -- so the rule inherits `units_not_offered`
and every declared `convert` and cannot drift from the picker; counting SPELLINGS would refuse every ADP row,
because `sqm` and `sqft` are two spellings of the one area class. Across a row's items it is the INTERSECTION (a
row prices in ONE class). ⚠️ `unitClassOf` is consulted FIRST, so a real unit can never be read as "rate only",
and a category that declared a unit spelled that way would keep it. The rule names no discipline or category and
lives where the row unit is actually consulted -- a path that never reads the unit has nothing to fix.

**AN UPLOAD MESSAGE NAMES THE PHYSICAL EXCEL ROW (owner-locked).** The number a refusal, a preview or an
apply puts in front of a pricer is the row they see when they open the file: the header is row 1, the
formula/explanation row is row 2 where present, data starts at row 3. ⚠️ **IT IS FIXED WHERE THE NUMBER IS
BORN -- the two readers (`csv_importer.parse_csv_text`, `xlsx_io.read_xlsx`), through a named
`PHYSICAL_FIRST_DATA_ROW` -- AND NEVER BY ADDING ONE AT THE MESSAGE SITES.** A dozen sites render a row number,
so a per-site correction is a dozen chances to miss one, and the provenance stamped on a hand-added row would
still disagree with the message that referred to it; one definition of "the row" is what keeps the preview, the
apply, every refusal and the stored `source_row` from saying different things. The constant is declared in BOTH
modules because `csv_importer` imports `xlsx_io` (sharing it the other way is a cycle) and a test pins them
equal. It shifts the plan digest harmlessly, since preview and apply both derive it through the same reader, and
a client's per-row answers are keyed by the numbers the preview showed. ⚠️ A docstring once claimed the messages
"account for" the header offset; they did not -- believe a measurement on a real download, not the comment.

**A VALUE WRITTEN AS AN ALTERNATIVE TAKES THE HIGHER; A LIST AND A TOLERANCE ARE NOT ALTERNATIVES
(owner-locked).** Exactly TWO numbers joined by a BARE slash are a pair, and the higher is taken with a note
naming it. The gap must carry no sign, because `25 +/- 2 mm` is a TOLERANCE, not a choice; three values and a
comma list are not pairs either, and all three keep refusing by name. The rule lives in the one number reader, so
it reaches a size axis, a ratio, a diameter and a torque alike -- the owner's own examples spanned a size and a
panel ratio, so it is a rule about a VALUE, not about a size.

**A DAMPER NAMED AS PART OF A GRILLE OR DIFFUSER IS THAT ITEM'S DAMPER, NEVER A SECOND ITEM (owner-locked,
R19 applied one level down).** A row buying the damper ITSELF still returns a damper item -- that half is the
negative pin, and losing it would suppress every row that genuinely buys dampers alone. The instruction sits in
the item-list prompt beside R19; the worked shapes sit in the `family` and `damper` DEF NOTES, never in the shared
rule (the cross-talk convention: a shared rule states its test and quotes no corpus text).

**THE RATE-HELPER PANEL SHOWS THE UNIT A FIGURE IS A RATE IN, AND THE LABEL IS OPT-IN PER CALL SITE
(owner-locked).** `FiguresRow` is THE ONE renderer of the three figures and the NON-item-list surface mounts it
too -- which is what Electrical renders. The unit is therefore a prop the two ITEM-LIST call sites pass and the
third does not; **making it a property of the component would change Electrical's panel**, so it must stay opt-in.
The label is the ROW's own unit as the BoQ writes it, never a class name, and it rides IN ADDITION to the
conversion working, never instead of it.

**AN ITEM OR AN ATTRIBUTE COMES FROM THE ROW, OR FROM A HEADING DESCRIBING THIS ROW'S ITEM -- NEVER FROM A
HEADING THAT NAMES ANOTHER SECTION (owner A-3).** A BoQ's ancestor chain carries the row's own
heading beside its NEIGHBOURS' headings, and the model cannot tell them apart unless it is told the test: does
this ancestor describe the thing this row pays for, or does it head a different part of the bill? Only the first
kind contributes. Measured: a `Collar Damper` section heading standing over rows that say *without VCD* made the
model answer `damper: with`, and diffuser rows gained a plenum box that no text in the row or its own ancestors
mentions. **The row's own text always wins over any heading.** ⚠️ **THE RULE MUST BE
READ AFTER THE THREE-STATES RULE, NOT BEFORE IT, AND MUST SAY SO IN ITS OWN WORDS** -- placed above it, a
restriction on WHERE a value may come from reads as licence to OMIT, and an omission means *could not tell* (the
row refuses) where `"None"` means *not mentioned* (the ruled default fires and the row prices). The prompt
therefore ends the rule with *finding no licence for a value is NOT "could not tell": if the attribute is marked
allow_none, the answer is "None"*. ⚠️ **AND A RATE MEASURED ON ROWS SELECTED FOR FAILING THAT RATE IS NOT A
RATE** -- this rule was nearly reverted over an apparent "drift" in omissions that a seeded, unselected sample
showed was an artefact of how the rows had been chosen. Re-measure on an unbiased draw before attributing a
regression to wording.

**A LIST-MODE ROW PRICES A LIST OF ITEMS; THE PANEL SHOWS ONE BLOCK PER ITEM; EDITS ARE SESSION-ONLY AND RECORDED
AT USE (owner rulings S1-S9 on ADP, owner-locked).** The pricing-sheet helper's item-list path prices the model's
items overlaid with the panel's session edits -- ONE override key (`__items__`, a JSON edit state; `__row_unit__`
where no row supplies a unit) that the helper decodes -- and shapes them into `ItemListSuggestion.itemList`, which the
panel renders as one block per item (family, model-identified or user-added, its fields with the same blank / default
/ edited tones as every other field, a quantity per row unit, its own working and figures or its own refusal), with
"Change item" and "+ Add item" drawn from the CONFIG's families and a remove control per block. A changed or added
item starts BLANK. All or nothing: `values` is filled and "Use this value" enabled ONLY when every item priced. Nothing
is written to the row; re-opening the panel shows the model's answers again; the Use event carries `items` on BOTH
sides of the existing JSON fields (what the model returned, what was on screen) -- no doctype change. **A list-mode
category is eligible by the SAME two facts as every other** (non-empty `pipelines` and definitions): its `pipelines`
hold the shared per-item default that every unit block without pipelines of its own runs, so the switch is real code
path, never an inert key. **The second opinion is OFF for every category, building and testing included** (owner
2026-11-09 18:52: "from now onwards we will keep it off even for testing new categories"; slices up to VRF-5 ran it ON while
building). The pre-run panel rule is PER ROW (`rowUsesPreRunHelper`): a row with nothing to run
of its own (no config, an alias, a message-only config) keeps the pre-run helper even when its discipline has something
to run -- but ONLY in a discipline that DECLARES before-run cards (`disciplineDeclaresPreRunCards`: some fetched config
of it is an alias or not eligible). That opt-in is load-bearing and names no discipline: HVAC declares cards, so a
vendor-quote, alias or no-config row's card never changes because a sibling category went live; Electrical declares
none, so its no-config rows keep the plain before-run panel they always had. Widening the rule to every no-config row
changes Electrical (`panels`, `ups`, `light_fixtures` rows); narrowing it to configs-that-exist drops HVAC's coming-soon
cards -- both were measured live. `rateHelperTypes.ts` and `rateSuggestionModel.ts` were deliberately NOT widened for
this: the unit, the items and the item-list view ride as optional extensions declared in the helper. **Two seams the
live cert broke on, both now pinned: (a) `extraction._row_result` runs TWICE on the same batch-output entry (the SR-1
checkpoint, then the final envelope) and must NEVER mutate its input -- popping `__items__` in place emptied every
list-mode row before the envelope and the api layer's final write overwrote the checkpointed rows
(`test_rate_suggest.TestItemListRowsSurviveTheCheckpoint`); (b) the BoQ pricing page must hold EVERY registry
discipline's rate-master items (`RATE_MASTER_ITEM_DISCIPLINES` + the shared `RateItemsFetcher` / `mergeItemsByName`
in `rateHelperPlumbing.tsx`), because a list-mode category prices from ITS discipline's SKUs -- with the default
discipline's items alone every pick reports "no SKU".**

**AN ATTRIBUTE WHOSE VALUES COME FROM THE CATALOGUE IS A DROPDOWN BUILT FROM THE SKUs; THE CONTROL IS DECLARED IN
CONFIG AND NEVER REACHES THE MODEL (owner rulings V1-V7 on ADP, owner-locked).** A list-mode category declares
`list_spec.pricing.panel_controls` -- one entry per attribute the panel can show (every `numbers` key, every
`choice_attrs` entry, the family attribute, each `derive_when_none` source), each `dropdown` or `text`; the validator
refuses an incomplete or foreign map, and ABSENT is today's controls. A dropdown's options are derived at READ TIME
from the ACTIVE SKUs of the block's family, narrowed by the block's other answered dropdown attributes exactly as the
ladder narrows its rungs (`fieldOptionsFromSkus`), so a new SKU is a new option with no code change; an attribute no
SKU carries takes the definition's vocabulary. A dropdown SIZE field shows THE LADDER RESULT with the note naming the
stated size; above the largest it shows no pick and keeps the refusal. **The block sits inside `list_spec.pricing`,
which `extraction.build_items_spec` never reads, so the model's instructions cannot change** -- the "80 x 50mm" -> 50
defect is exactly what a def-level type change would reopen; `test_il_14` pins the assembled call byte-identical.
The same family may appear as several blocks on one row (blocks are keyed by INDEX, never by family), and a block's
quantity means HOW MANY OF THAT ITEM ARE IN ONE UNIT OF THE ROW -- the row's own quantity is not an input the module
has.

**A PER-ITEM QUANTITY THE PRICER HAS NOT TYPED IS AN ASSUMPTION, AND THE PANEL MARKS IT AS ONE; NOTHING
READS A COUNT FROM THE ROW (owner-locked).** On a list-mode row every block carries a quantity meaning how many
of that item make ONE UNIT of the row, and it is **the only field that never refuses** -- a blank attribute
stops the row, but 1 is a real number, so a row needing 2 of something prices low and looks complete. The
assumed 1 therefore carries the amber fill and the same "default" tag every other assumed value carries. The
mechanism is the edit state, not config: an edit holds a `qty` ONLY when the pricer typed one (exactly as
`attrs` does), so an absent quantity is the assumption and the module has always priced an absent quantity as
1 -- **the marking changes no rate anywhere**. A typed 1 is the pricer's and is not marked.
**The model IS asked for the count, and a returned number is READ -- but the default is what the corpus
actually exercises.** The question is the EXISTING optional `list_spec.qty_attribute_id` plus one `number` /
`allow_none` definition, so it needs no new config key and no `extraction.py` change; a positive number becomes
the block's quantity and is shown unmarked, while "None", an unreadable answer and no answer at all all leave
code's 1, marked. **The corpus states no per-item count on any row classified `hvac_adp`:** the rows that
carry a count-like phrase are every one something else -- a panel's CAPACITY ("up to 5 Nos of dampers",
"distribution for 10 no damper actuators", four "For N no. fire dampers" VARIANTS of one control-panel row), a
SLOT COUNT ("Plenum Box for 3 Slot Linear Diffuser") or a FEATURE ("with 2 air flow outlets"). Asking was
therefore measured before it shipped: over those rows the model answered "None" every time, inventing no count,
and read every count on invented count-stating rows onto the right item. **So the question is
INSURANCE for BoQ styles that state counts, not something today's corpus exercises** -- and every one of those
rows is a test fixture, so a later prompt change cannot quietly start reading capacities or slot
counts as quantities. **Re-measure rather than assume before changing any of it:** a count is never to be
inferred from a gauge, a thickness, a size, a slot count, a neck, a torque, an area band, a product's capacity
or the row's own quantity.

**A CATEGORY MAY DECLARE AN OVERRIDE ATTRIBUTE AND A SOLD-PER-PIECE STANDARD LENGTH — BOTH IN CONFIG,
NEVER IN CODE (owner M-b / M-c).** `list_spec.pricing.override_when` carries the SAME five keys as
`derive_when_none` (`attr` / `families` / `when` / `then` / `rule`) deliberately; what differs is WHEN it fires
— `derive_when_none` only fills a value the row left unsaid (`"None"`), an **override REPLACES a value the row
DID state** (HVAC: `ul = yes` forces the fire damper's `variant` to `UL`, so a row mentioning UL takes the UL
555 SKU whatever variant it also names). Three properties are load-bearing. **(1) It fires ONLY when it
CHANGES something** — that is what keeps a row already on that value byte-identical, trace included, and it
drops any `defaulted` record it supersedes so the panel never claims a default that no longer applies.
**(2) The CONDITION reads the POST-DEFAULT value, not the raw answer**, so a ruled default can never be
overridden by a fact nobody stated (an absent UL reads as the non-UL default under S6 and does not fire).
**(3) A sold-per-piece length is a CONVERSION, not a new key**: the family declares `convert.<row unit>` to the
unit its SKUs are sold in, and the length rides as a NAMED numeric `scale` param (`standard_length_m`) in that
option's pipelines — the interpreter has always bound a plain numeric param into a `scale` formula's env, so
this needed no engine change at all. ⚠️ **THE ROUNDING MUST STAY LAST** (match → × the length → markup →
ROUNDUP): rounding the per-metre rate first and multiplying afterwards yields a different, entirely plausible
number that no test on either side of the seam would question.
⚠️ **AND THE `or []` IDIOM SWALLOWS AN EMPTY DICT.** `pr.get(key) or []` reads `"override_when": {}` as absent
and ships a silently inert rule — the exact failure the closed allowlists exist to prevent. A new list-valued
config key must test PRESENCE before the idiom (`if key in pr and not isinstance(pr[key], list)`), which is
what `override_when` does; the older sibling keys still carry the gap.

**A DERIVED COST IS GENERATED FROM THE CONFIG'S OWN CROSS-ROW REFERENCE, FLATTENED AT MINT,
MARKED, REFUSED ON UPLOAD, AND CHANGED ONLY BY MINTING (owner I-2..I-8).** A rate-master
cell whose value comes from ANOTHER catalogue row is declared in the config key `derived_rates`
(`{item_uid: {rate_key: [{from:{item_uid, rate_key}, multiplier, constant}]}}` -- a LIST, because one
row can read two rows in two columns). It is **DESCRIPTIVE, never authoritative**: the price still
comes from the pipeline, so if the two disagree the PIPELINE wins and the mint is wrong -- which is
why `config_validation.derived_rates_from_pipelines` GENERATES it and no author writes it.
**THE BOUNDARY IS A STEP TYPE:** a cell is derived iff a pipeline OVERWRITES A STORED RATE KEY OF THE
MATCHED ROW with a value that entered through a `component_ref`. ⚠️ **"the pipeline carries a
`component_ref`" is NOT the rule and would over-mark badly: half of Electrical's pipelines carry one**
-- they build an ASSEMBLY total (`supply` / `install` / `bcs_supply`), which no item stores, so
Electrical declares nothing BY CONSTRUCTION; and ADP's own-cost pipelines sit in `convert` blocks
whose match is re-pointed. `_validate_derived_rates` enforces FLATTENING (no `from` pointing at a cell
that is itself declared derived) whichever generator produced the map -- a category with NO pipelines
(`hvac_insulation`) is generated from its SOURCE WORKBOOK'S formulas and is held to the same contract.
⚠️ **A DERIVED RATE IS RECOMPUTED ON EVERY WRITE OF ITS BASE, ON EVERY WRITE PATH; A DECLARATION THAT
IS RECORDED BUT NOT RECOMPUTED IS A DEFECT (owner R1/R5).** The pure rule is
`config_validation.recompute_derived_values` / `derived_rate_updates` (chain order, loud refusal on a
missing base or a cycle); the single write is `loader.recompute_derived_after_write`, called by the
upload apply, the grid edit, the manual create, the twin-confirmed write and the deactivate, while the
LOAD path verifies instead of repairing. ⚠️ **AN ABSENT DECLARED CELL IS NEVER WRITTEN**: the key
serves two populations -- a STORED figure nothing recomputes (Insulation) and a cell the pipeline
fetches live through a `component_ref` (ADP's cross-talk cells, which store nothing). The
discriminator is whether the cell is stored, never a category name; without it an Insulation upload
writes ADP.
⚠️ **A DERIVED CELL IS EXPORTED EMPTY, and that is correctness, not tidiness:** openpyxl serialises a
float into at most 17 CHARACTERS, so a figure like `291.43125000000003` returns as `291.43125` and the
type-strict guard called an untouched cell an edit. Nothing may re-export the figure; the row's
`supply_formula` / `install_formula` carries it, and names the row it comes from. The narrow relative
tolerance in `csv_importer._same_rate` exists ONLY for a pre-12a file that still carries it.
**Every rate file (BOTH disciplines) carries two read-only columns `supply_formula` / `install_formula`
and, directly UNDER THE HEADER, a FORMULA ROW** explaining each computed rate column -- generated from
the category's own pipelines, its `rate_composition` and its `derived_rates`, plus a note on each
markup column (`BoQ rate = cost x (1 + markup), rounded up.`). **The header MUST stay row 1** --
`csv_importer.parse_csv_text` and `xlsx_io.read_xlsx` both read row 1 as the headers. All three are
INERT on upload: the columns go in the `ignored` bucket and the row is dropped by
`csv_exporter.FORMULA_ROW_MARKER`, so blanked, overwritten and DELETED behave identically.
⚠️ **The explanation renderer is DUPLICATED ACROSS THE LANGUAGE BOUNDARY** (`csv_exporter` for the
file, `rateMasterSpec.ts` for the screen, which cannot call an exporter for one cell) and the two are
pinned to byte-identical output on ONE shared fixture -- `test_rate_master.FORMULA_FIXTURE` +
`rateMasterFormula.test.ts`. Change one side without the other and a suite goes red; that pin IS the
mechanism.
⚠️ **A DERIVED CELL CARRIES THREE SIGNALS AND EACH ONE ALONE WAS FOUND INSUFFICIENT (owner).** An EMPTY cell already means not-applicable, not-filled-in AND not-editable, so it signalled nothing: the cell now carries a GREY FILL with a border, the WORD `derived` (so it is never empty), and SHEET PROTECTION with no password and every other cell unlocked. **The CSV carries neither colour nor protection, so there the WORD carries it alone** -- do not remove it as redundant. The word and a blank BOTH read as UNTOUCHED on upload; a number there is still refused. Sorting, filtering and row/column insert-delete stay ALLOWED (`SheetProtection`'s flags are INVERTED -- True means blocked). The formula row is 3 standard rows tall and every DATA row carries an EXPLICIT standard height, because a wrapped cell with no explicit height makes Excel auto-fit and every row grew to three-plus lines.
⚠️ **ROWS AND COLUMNS FOLLOW THE SOURCE WORKBOOK, AND THAT IS PRESENTATION ONLY.** Rows ascend by (source SHEET, source row) -- sheet first, because two categories draw from two sheets each; columns follow the sheet only where the category DECLARES an order (`rate_composition`), so every other category is byte-identical. A file with rows AND columns fully shuffled uploads as zero changes with an IDENTICAL digest: the importer matches columns by NAME and rows by `item_uid`.
⚠️ **A COLUMN NOTE CARRIES THE PLAIN-ENGLISH EXPLANATION ONLY, AND ITS LENGTH CAP IS PER LINE.** The internal pipeline name and the step expression help nobody maintaining a rate. Capping the WHOLE note kept only the first line and dropped every other.

**A BUSINESS NUMBER LIVES IN THE PRICING INPUTS CATEGORY, AND BOTH MULTIPLIERS ARE DERIVED, NEVER
STORED (owner-locked, Electrical v64).** A discount, a markup, a wastage, a BCS ratio or
an installation share is a rate-master ITEM in `<discipline>_pricing_inputs` that a pipeline READS
with a `rate_ref` step — never a literal in a config. There are no "factors": every number names what
it is and, for a markup, which leg it is on. `BoQ multiplier = (1 − discount) × (1 + markup)` and
`BCS multiplier = (1 − discount) × (1 + wastage)` are COMPUTED from the two editable numbers by a
preamble `scale`; storing the product is what a **fold** was, and folds were unfolded because
a pre-multiplied number cannot be edited by the person who owns either half of it.
⚠️ **THE PREAMBLE IS APPENDED AND HOISTED, AND THAT IS NOT A STYLE CHOICE.** `rate_ref` steps are
APPENDED so every original `steps[N]` index in the asset survives — PREPENDING them shifted the
indices and broke unrelated tests (conduit trade sizes, back-box ladders), which would then have carried a permanent assertion about where a pricing-input step sits. The interpreter's
`hoistRateRefs` moves the preamble to the front at run time, which is sound ONLY because every
shipped `rate_ref` was MEASURED to carry zero `@` binds and so cannot observe any earlier step.
⚠️ **THE PREAMBLE IS TWO STEP SHAPES AND HOISTING ONLY ONE SHIPS A SILENTLY DEAD CATEGORY:** a
`scale` that derives a multiplier must carry `pricing_input: true` to hoist with the refs, or it lands
after its consumers and every one of them refuses for a missing input — the category stops pricing
with nothing on screen saying why. An ordinary `scale` reads a running value and must NEVER carry the
flag; `_validate_config` refuses it on any other step type, by name. A ref that cannot resolve
REFUSES naming the bind — an input that did not load is not an input of 1.
⚠️ **ZERO IS A LEGITIMATE VALUE** (some inputs are 0% by ruling); negative and non-numeric are
refused. A Pricing Inputs category declares no pipelines and no attribute definitions, so it is never
eligible to price a row and never reaches extraction — and its items are kept OUT of the
all-categories rate file. Full record:
`frontend/.claude/plans/boq-upload-plan.md` § "Build slice 12b(A)".

**A RATE COLUMN'S KIND IS DERIVED FROM HOW THE RULES USE IT, NEVER FROM ITS NAME; A COLUMN THE
RULES DO NOT SETTLE IS LEFT UNLABELLED (owner-locked, Electrical v65).** `csv_exporter`
walks each category's pipelines to decide whether a stored rate column is a **List price**, a **BCS
price** or a **BoQ price**, and whether it carries `(install)`. ⚠️ **IT MUST BE A PROVENANCE WALK** —
`(kind, rate_key) → component → sum_components → scale/roundup → output` — because an assembly's
multiplier lands on the SUM, so a walk reading only the step that touches the column reports nothing
for every assembly. A name-based guess is the failure this replaces: `install_base_per_mtr` is a BCS
price and `lug_list` is a List price, and neither says so. **Silence is a verdict**: where the rules
do not settle a column it is left unlabelled rather than guessed, and the formula row can say so.
Gated on the DISCIPLINE (`RATE_LABEL_DISCIPLINES`) with an INDEPENDENT second gate on the `rate_ref`
vocabulary — HVAC produces zero labels and its headers are byte-identical; a discipline opts in
deliberately, never by acquiring a pipeline shape. The TypeScript mirror in `rateMasterSpec.ts` is
pinned to the Python, like the `FORMULA_FIXTURE` pair. **Since BCS-W2 (2026-11-25, owner Question 1 "1a / 2a") the label is
shown in the DOWNLOAD only** (the Excel / CSV header cell `key [Label]`; the upload strips the brackets and matches by name): the
Data Viewer's column headers no longer carry the grey word, whose "BCS" was this older meaning and clashed with the FORMULA row's
BoQ / BCS sections. The TypeScript mirror stays as the pinned twin; no screen reads it.

**THE PRICING-INPUT IMPACT PANEL PRICES THROUGH THE PRODUCT'S OWN PIPELINE, NEVER THROUGH A SECOND
IMPLEMENTATION OF IT (owner-locked).** It used to price a SKU as `stored rate x the
multiplier the input contributes`. That is the same arithmetic the pipeline performs for a PAIR input
with no rounding in the way, so it agreed to the rupee there and looked right — and it computed
something else for the other two shapes: an INSTALLATION SHARE read 13 -> 32.5 where the product quoted
10 -> 30 (the pipeline applies the share to the COMPUTED SUPPLY rate, then rounds UP TO TENS), and a
FLAT ADDER read +44 where the product quoted +64 (the addend sits in the sum the markup multiplies).
**`pricingInputExact` runs `runPipeline` over the catalogue as it stands and over the catalogue with the
edited input patched in**, so the panel cannot drift from the product — a change to a pipeline, an order
of operations or a rounding is picked up for free. **Do NOT re-derive pricing rules there; that is the
bet that already failed once.** A pure ROUNDING difference of a rupee or two is acceptable; a different
BASE, a different ORDER or a missing ROUNDING STEP is not. **EVERY output that moves is reported, not
only the input's own leg** — a conduit DISCOUNT moves the install rate too, because install is a share
OF supply, and a rate that moves unmentioned is how a pricer is surprised. Two traps that make the exact
path look wired while doing nothing: a `no_match` is NORMAL (an input is read by pipelines spanning
several kinds, and only one prices any given SKU), and the NEUTRAL branch test is **"every LITERAL is
zero", not "every param is a literal"** — the cable-tray `cover` off-branch is a zero beside a ctx bind,
and the stricter test left `cover` unset, so the pipeline never resolved and the panel silently fell
back to the approximate arithmetic on every tray. The figure shown is the SKU's own rate, never a row
total; the rounded row-level range stays the group summary.

**AN ITEM-LIST CATEGORY KEEPS ITS PIPELINES INSIDE `list_spec`, SO ANY CODE THAT WALKS
`cfg["pipelines"]` IS BLIND TO THEM -- AND REPORTS ZERO RATHER THAN FAILING (owner-locked).** That
shape is deliberate (it is what lets a category carry a complete rule set while staying NOT eligible),
and it broke three independent readers at once: `csv_exporter.pricing_input_used_by` reported every
HVAC input as read by NOTHING, so the rate file's used-by column read *"not used"* while they priced 204
rows and `refuse_if_in_use` would have allowed a DELETE; and `pricingInputReach` /
`pricingInputImpact` reported no SKUs on the impact panel. **Every such walk goes through ONE resolver**
-- `pricingInputReach.pipelinesOf` on the frontend, a recursive `steps` walk in `csv_exporter` -- and the
NESTED id carries family and unit class, because a per-category map keyed on the pipeline id merges two
families' `supply` pipelines otherwise. **The resolver that PRODUCES an id and the one that resolves it
BACK must be the same function**, or the panel silently falls back to its approximate arithmetic.

**AND THE PANEL PRICES AN ITEM-LIST SKU THROUGH `priceItemList`, THE RATE-HELPER PANEL'S OWN PRICER
(owner acceptance 23, 2026-09-30) -- never by running one of its nested pipelines.** `priceItemList`
resolves the unit class, the family, the block, the facts it needs, the defaults, the overrides and the
PER-ROW conditions BEFORE running the pipeline that combination selects, so running a pipeline directly
re-implements all of it -- the bet that already failed once. **It would also be wrong in a specific,
plausible way:** a cladding component with six branches keyed on the row's own value cannot be resolved
by `conditionsFor`, which picks ONE enabling branch, so every row would be priced as though it carried
the input's own cladding -- plausible figures and a row count of 224 where 68 move. The branch conditions
are therefore NOT passed on that path: each SKU's branch comes from its own attributes, which is what
makes the moved COUNT fall out of the product rather than a guess.

**A FAMILY'S OWN PIPELINE REACHES THAT FAMILY'S SKUs, AND THE REACH WALK FILTERS, IT DOES NOT RE-KEY (12e-2b, the
12e-2 cert's finding 2).** An item-list family's pipeline matches its row with the family bound from the ROW, which
the walk's `literalWhere` rightly drops -- so "Piping accessories - Copper", read by the Copper pipeline alone,
listed all 40 pipes where 13 move. `pricingInputReach` records, per (input, column), WHICH FAMILY'S pipeline read
the input, and drops a row whose family attribute names a family none of whose pipelines did: copper 13, MS 13, PVC
8, CPVC 6. ⚠️ Putting the family into the column's `where` gave the same SKUs in a different ORDER on every
Insulation input; the filter leaves every other input's record byte-identical, and a column any un-owned pipeline
read (a config's own `pipelines`: every Electrical category, ADP's shared default) is OPEN and never filtered.
`PricingInputImpactPanel.test.ts` pins all 46 inputs of both disciplines by id. The panel's row label names an
ITEM-LIST SKU's facts by the panel field's label ("Pipe size 15.9", "Thickness (mm) 25"), applied in the panel
(`plainSkuLabel`); Electrical rows and the shared `skuLabel` are untouched (owner 2026-10-10: "HVAC item-list rows").
A value box keeps the TEXT as typed (`typeIntoField`): bound to the parsed number, "0.4" typed key by key became 4.

**A LADDER'S `label_attr` IS A CORRECTNESS KEY, NOT A DISPLAY ONE.** `buildModuleLadder` SKIPS any row
whose label attribute is missing, so pointing it at an attribute the SKUs do not carry builds an EMPTY
ladder and refuses EVERY row with *"no SKU for this combination"* -- naming a size, never the display
field that actually caused it. It is declared in `list_spec.pricing.label_attr`; ABSENT means
`item_detail` (what ADP carries), and the validator refuses an attribute no definition declares.

**A COMPOSITION CARRIES AT LEAST TWO LAYERS, AND `max_layers < 2` IS REFUSED BY NAME (owner Q8).** One
layer is what the ordinary ladder already is, so a one-layer "composition" is that ladder wearing the
tolerance as a disguise -- able to shave a stated value DOWN, which the ladder never does. A first
implementation allowed it and turned a stated 26 into a single 25, the exact exception the owner refused.
The tolerance applies ONLY when composing; letting it reach the exact / next-size-up rules makes 26 -> 25
legal again by the back door. `size_match` is its sibling: a stated value and a rung that are the SAME
size written to different precision resolve to the rung, and a rounding depth that is NOT collision-free
over the rungs is SKIPPED rather than resolved arbitrarily (otherwise the rung chosen depends on
catalogue row order). ⚠️ Half-up rounding needs an explicit epsilon: 7/8" is `22.224999999999998`, so
`toFixed(2)` drops it off its own 22.23 rung.

**A PRICING-INPUT VALUE COLUMN IS A PERCENTAGE BY DEFAULT, SO A NON-PERCENTAGE ONE MUST BE NAMED.**
`PRICING_INPUT_NON_PERCENT_COLUMNS` (`amount`, `rate`, `factor`) is a DENY-LIST for that reason: a column
added without a thought renders 450 as `45000%`. The sense each column carries is a MAP
(`PRICING_INPUT_COLUMN_SENSE`), not a two-way "percentage else rupees" -- that form labelled a 1.25
overlap factor as rupees and stayed invisible until a discipline actually carried the column. The
blank-column filter in `csv_exporter.build_category_rows` and `RateMasterDataViewer.rateCols` is KEPT
(owner Ruling 1): a discipline whose inputs carry neither column never sees them, which is what keeps
Electrical's file and page byte-identical. ⚠️ `factor` does NOT contradict *"there are no factors"*: that
rule is about FOLDS, and this is a KIND-OF-NUMBER column like `amount` -- the MEANING lives in the item.

**THE RATE MASTER SCREEN FOLLOWS THE RATE FILE, AND THE TWO ORDERINGS ARE ONE RULE IN TWO LANGUAGES.**
`csv_exporter.column_order_for` and `rateMasterSpec.columnOrderForFile` (plus `_source_order` /
`sourceOrder`) are pinned to identical output on ONE shared fixture -- the `FORMULA_FIXTURE` idiom, and
the pin IS the mechanism, because the screen cannot call an exporter for one header. A category that
declares no `rate_composition` keeps the SORTED order, which is what leaves every other discipline's file
and screen byte-identical; inventing a sheet order for it would reorder files nobody asked about. SHEET
comes before ROW in the row order, because two categories draw from two sheets each and a row-only sort
interleaves them. ONE documented exception: a SPEC-DRIVEN category omits its derived attribute columns
from the file (slice 1c) while the screen shows them read-only, so there they differ BY DESIGN.

**A FLAT ADDER MOVES EVERY PRICE IN ITS PIPELINE; `isFlatAdder` MEANS "THIS INPUT ADDS RATHER THAN
SCALES" (owner-locked).** An ADDITIVE `component` carries no `target` and no `bands`, so a reach walk
keyed on the target records nothing and reports zero — which is measuring what an input MULTIPLIES,
not whose PRICE MOVES. Such a step inherits the columns accumulated so far, exactly as
`install_as_ratio` does. The flag must NOT be re-derived as "reaches no SKU": that was a symptom, it
is false once the adders correctly reach their SKUs, and it cannot express the ruling that a markup ON
an adder (`tray_cutting`, which carries only an `installation_markup`) shares the adder's panel and its
condition. A flat adder is ONE row per SKU, never one per rate column — an addend lands once on the
sum, so per-column rows read as double the money — and the enabling condition branch is the one that
ADDS something, never one picked by name.

**A DELIBERATE REMOVAL FROM AN ASSET IS DECLARED, NEVER ARGUED WITH — AND THE MINT GATE NOW SEES
ITEM RATE KEYS (owner ruling).** `scripts/mint_completeness_check.py` reports every ATOM that
disappears between two asset versions, and a removal counts as DECLARED when the new asset SAYS SO:
`retired_category_ids`, `retired_kinds`, and now **`retired_rate_keys`** (entries `"<kind>:<rate_key>"`,
or `"*:<rate_key>"` across every kind; a retired KIND cascades to its whole rate space, exactly as a
retired category cascades to everything beneath it). ⚠️ **THE GATE WAS STRUCTURALLY BLIND TO ITEM DATA
UNTIL v66**: from an item it read only `kind:<k>`, so `cable_tray.with_cover_list` vanished from every
row while it reported *"No atoms disappeared"*. There is now a **`rate:<kind>:<key>`** atom — keyed by KIND, because a
column is a property of the kind: one row missing it is data, every row missing it is a schema change —
and a `retrate:` atom so losing a DECLARATION is itself reported. **⚠️ NEVER WEAKEN OR BYPASS THE GATE TO
LET ONE CHANGE THROUGH** (owner: *"a gate quietly relaxed to let one change through stops guarding every
change after it"*); declare the removal instead, and prove a new atom BOTH WAYS — undeclared must refuse,
declared must pass — because **an atom that has never been seen to refuse is not a guard**.

**A NEGATIVE PIN AIMED AT A SPECIFIC FUTURE NAME HAS A SHELF LIFE OF ONE MINT.** `test_h07`'s "no
Electrical asset exists at a newer version" probe was hardcoded to `v64`, went stale at v65, was re-aimed
at **v66 precisely because v66 could not exist** — and the very next slice minted v66. Derive such a probe
(one past the highest N on disk), never name a future version. The same rule explains why a removal must be
normalised on the OLD side of a cross-version comparison rather than by editing the pin: a pin claiming
*"every other item is byte-equal to v59"* is a statement about THAT mint, and must not start failing for a
removal made three mints later that it never spoke to. `_without_pricing_input_items` /
`_without_with_cover_list` / `_without_wcl_note` in `test_rate_master` are that idiom.

**A PANEL FIELD HAS TWO VALUES AND THEY ANSWER DIFFERENT QUESTIONS — "what will be priced" vs
"what did you enter" (owner-locked, 2026-10-04).** `ItemFieldView.value` is the RESOLVED size (the
ladder result, or blank where nothing fits — rule X3) and `typedValue` is the raw entry. Binding the
`dropdown_or_other` typed box to `value` made a size IMPOSSIBLE TO TYPE: every keystroke was
rewritten to the rung it resolved to, or erased (`3` → `13`, `32` → blank). The box's visibility keyed
on the same field, so a typed 16 resolved to the stocked 19 and **the box vanished mid-entry while the
select jumped to a size nobody chose** — the controlled-select trap in `frontend/CLAUDE.md` reached
from the other side. The ONE predicate `RateHelperPanel.otherMode` keys on `typedValue`; the
resolution still shows in the select beside it and in the note beneath (C-R4).

**A COMPOSED ROW'S BLOCK MUST SUM ITS OWN LAYERS, AND `priced.items[i]` IS NOT THAT BLOCK'S ITEM.**
A composition expands ONE user block into several priced layers, so `priced.items` and the edit
state's items stop being one-to-one — the index then lands in whichever block the count reaches.
Group by the `sourceIndex` the pricer stamps. ⚠️ **THIS CLASS HIDES BEHIND A COINCIDENCE OF SHAPE:
block sum and row total AGREE on every uncomposed row**, so the existing `rowTotals` test passed
before and after the defect that showed **219 where the row cost 474**, under a box labelled "Row
total", beside a headline already reading 474. `rowTotals` reads the ROW's own totals (`view.totals`,
the same figures the headline uses); the block sums its layers; the working names each layer with its
money so the figure adds up on screen — which is also what makes the cladding's carrying layer
visible.

**THE PANEL NAMES THE RATE IT SHOWS: `BoQ rates`, NEVER BCS (owner-locked).** The working ends
`ROUNDUP(BCS supply, 0)` then `BCS cost x (1 + markup)`, so the last words before the figure are "BCS
cost" — while the figure is the BoQ rate, what the CLIENT is charged. ONE constant drives both
headings, written at the two CALL SITES and never inside `FiguresRow`, the same opt-in rule the
`unit` label follows — which is what keeps the non-item-list (Electrical) surface byte-identical.

**A NOTE IS REQUIRED ON A FIELD THAT IS TYPED **AND** RENDERS **AND** IS MANDATORY — AND THE RULE
LIVES IN THE FRONTEND BECAUSE IT HAS TO (owner-locked, final form 2026-10-04).** `itemFieldDefs`
decides what renders and the PRICER decides what is mandatory; the Python validator can read neither,
so re-deriving them server-side would be a SECOND LIST free to drift from the panel — which is how a
field loses its note silently. `panelFieldAudit` measures all three by asking the product (rendering
from the call the panel makes; mandatory by pricing with the field blank), and names no attribute,
category or discipline. Python keeps the SHAPE checks only: a note must name a real typed control and
say something; a note on a dropdown is refused by name. **A note that cannot be read is worse than
none** — ADP's `face_h_mm` / `depth_mm` / `area_sqm` notes were removed because those fields render
nowhere, and `face_w_mm` keeps the one that does.

**AND A NOTE MUST NOT PROMISE WHAT THE READER REFUSES — THE NOTE AND ITS "How is this matched?"
HELP ARE TWO SENTENCES ABOUT ONE BEHAVIOUR AND MUST CHANGE TOGETHER.** The thickness note said "Two
layers may be written out" while the reader refuses `13+13`; correcting the CONFIG note left the same
claim alive in the GENERATED HELP, which is code. Only a runtime read of the screen found the second
one. The refusal is correct and stays: hand-written layers would bypass the C-R1 ordering (fewest
layers → closest → cheapest) entirely.

**A CONFIG-DECLARED `calculator_only: true` ADMITS A CATEGORY TO THE CALCULATOR ONLY, AND THE
SLICE THAT MAKES THAT CATEGORY ELIGIBLE MUST REMOVE IT IN THE SAME CHANGE (owner ruling FA7).** Read
at ONE site (`pricingSheetHelper.admitCalculatorOnly`, passed by `PricingCalculator` alone and never
by the BoQ page), no discipline or category named in code. Once `pipelines` is non-empty the ordinary
predicates admit the category by themselves, so leaving the key in place would be a SECOND on/off
switch for one thing — two switches that can disagree about whether a category prices.

**A DROPDOWN OFFERS ONLY VALUES THAT CAN STILL PRICE WITH THE ANSWERS ALREADY GIVEN (owner S1,
2026-10-06).** One rule per vocabulary and no category named in code: `fieldOptionsFromSkus` narrows a
family's SKUs, `attributeOptions` narrows a `values_from` kind. An answer no row CARRIES cannot narrow,
and an answer that would EMPTY the list is SKIPPED — so narrowing can only ever remove options no SKU
supports, never the last one. ⚠️ **THE TEST MUST INCLUDE `dropdown_or_other`, WHICH IS THE CONTROL EVERY
SIZE FIELD USES**; an `=== "dropdown"` test excludes exactly the fields that most need narrowing, and
Tubular PUF offered all four thicknesses at every pipe size while each pipe stocks ONE — pipe 100 with
thickness 25 priced as 65. ⚠️ **AND `selection` CANNOT BE THE SOURCE OF THE ANSWERS**: it is filled one
need at a time and RETURNS at the first missing one, so a row refusing for a missing thickness carries no
pipe size. `ItemPriceResult.readValues` publishes every resolved fact for OPTIONS AND DISPLAY ONLY —
nothing from it reaches `match_master_row`, so no price can move.

**A TWO-WAY FIELD ALWAYS OFFERS BOTH VALUES, AND IS NEVER NARROWED OR CLEARED (owner, 2026-10-10, slice 12e-2b).**
The ruling: *"for attributes whose options are yes/no, with/without type both values must be shown in the dropdown
else it becomes confusing ... valid for all disciplines all categories all attributes"*; a picked pair the catalogue
does not stock refuses with a line naming it. **D1 (a): "two-way = any choice field whose list FOR THIS FAMILY has
exactly two values - worked out from the list, no config key, no category or attribute named in code."** It is the
ONE exemption to S1 above, and it lives in ONE function, `itemListPricing.twoWayValues` (the definition's `values`,
or `values_by_family[family]`, of length two): `itemFieldDefs` offers those two in the definition's order and skips
`fieldOptionsFromSkus`, which removes all three ways a value used to be hidden at once -- another pick, a ruled
default acting as a pick, and the row's unit class. Because the stale-pick rule asks `itemFieldDefs`, a picked
two-way value is never cleared; the two helper sites that read the SKU list directly (the model-value match and the
unshowable-value check in `pricingSheetHelper`) ask `twoWayValues` first, so they can never disagree with the field.
On HVAC v36 it selects exactly `ul`, `damper` and `insulated` on ADP and nothing on Insulation or Piping; Electrical's
two-valued attributes are static config lists and were always shown in full. **Every other field keeps narrowing**
(torque still narrows under UL). ⚠️ **"UL WINS" ON BOTH PATHS (D2):** a hand-picked UL "yes" beside any variant
prices the UL 555 SKU through the SAME `override_when` the model path uses (slice 8 M-b) -- it is NOT a refusal; the
variant field then shows what priced ("UL 555", with the rule) whenever its own list can no longer show the pick.
⚠️ **D4 (a)** (⚠️ ADP-2 H5, below: where the AIR STREAM is stated, it decides a damper not mentioned -- supply -> with, so a
per-sq.m slot diffuser on supply air now prices; the default below holds only where no air stream is stated):
a slot diffuser per sq.m / per number keeps the ruled default "damper not mentioned -> without" and
REFUSES by name (only "with" is stocked at those units); the calculator and the panel now say the same sentence, so
the one sweep divergence that was awaiting a ruling is gone. The model's instructions are untouched: the choice lists
sent to the model are built in Python from the definitions and always carried both values.

**AN UNSTOCKED COMBINATION REFUSES "No SKU for <family>: <facts> - price this row by hand" (owner D3, Decision 1
"option a", Decision 2 "a colon form", 2026-10-10).** EVERY HVAC item-list refusal that used to read `no SKU for this
combination (...)` -- Insulation included -- is built by `plainEnglish.noSkuSentence` from labels that already exist
(a choice definition's label, a number reader's name): a with / without value reads before its label ("without
damper"), every other fact reads "<label> <value>" with the label's first letter lowered unless its first word is all
capitals ("UL listed no", "variant UL", "width 600"), two-way facts first, comma-joined. No config key carries the
wording. Electrical's sentence ("No ... rate row matches ...") is left as it is, by ruling.

**A PICK THE LATER ANSWERS NO LONGER STOCK IS CLEARED, NEVER SUBSTITUTED — AND THE RULE IS BOUNDED BY
THREE CONDITIONS, TWO OF WHICH WERE LEARNED BY BREAKING THEM.** (1) Only a value the PRICER picked from a
list: one typed through "Other…" must still ladder (composition and next-size-up exist for unstocked
sizes) and one the MODEL supplied is evidence about the row, not a choice. (2) A field with NO options is
exempt — it cannot have offered anything, and without this guard a correctly priced cladding-only row had
both its sizes cleared and stopped pricing. (3) The test is **DIRECTIONAL, down the config's own `ladders`
order**, because an unstocked pair is unstocked BOTH ways round and a symmetric check wipes the answer the
pricer just gave.

**BUT A PICK ON A FIELD THAT HAS A LADDER IS LADDERED, NOT CLEARED (owner, 2026-10-10, slice 12e-2b: "this should
also follow the ladder mechanism with correct note ... this is the general ladder rule we have").** The rule above
now holds for fields WITHOUT a ladder -- a choice such as cladding, variant or the family: cleared, "choose again",
never refilled by a default (12d-8 R1 stands). For a field named in `list_spec.pricing.ladders` (Insulation pipe size
and thickness; ADP diameter, neck, torque, panel ratio, plenum thickness; Piping size) `unstockedPicks` leaves the
pick on the item, so the pricer resolves it with that field's own ladder EXACTLY as it resolves the same value typed
or model-read -- the same cell, the same function, nothing copied: next size up, the smallest, a composition where
the field composes, above the largest -> the refusal naming it. The field shows the value USED and the line reads
"<picked> is not stocked with <the other answer> -> priced as <used> (<reason>)" -- "6 nm is not stocked with UL
listed yes -> priced as 8 nm (next size up)"; a composition's line is the working's own, re-opened with the pick's
words. The answer named is each earlier answer that, alone, takes the pick off the list. `slice12e2b.test.ts` sweeps
every reachable case (41 on v36: torque under UL, Insulation thickness under pipe size) and fails if a laddered pick
prices differently from the same value typed. ⚠️ **A FAMILY CHANGE STILL STARTS THE BLOCK BLANK (owner S1, re-ruled
2026-10-10: "Keep S1, in-family only")** -- so a pick is never carried across a change of material or pipe type, and
Piping, whose block holds one ladder field and no other answer, has no in-block case.

**A DELEGATED SECTION PRICES THROUGH THE DELEGATED CATEGORY'S OWN CONFIG, CATALOGUE AND PRICING INPUTS — NO COPY
(owner D1, 2026-10-08; D1a, 2026-10-11; slice 12e-3a, HVAC v37).** Owner D1: the insulation section on a Piping row
*"prices through the Insulation category's own spec, catalogue and inputs - no second copy of any Insulation rule."*
D1a: *"the insulation section for piping will behave same as the insulation category except the pipe size
mirror/overwrite rule i mentioned and the yes/no toggle."* The mechanism is `list_spec.sections` (a sibling of
`pricing`): exactly one entry without a `category_id` is the config's own items (a Piping row's pipes); every other
entry names another item-list category of the same discipline. `pricingSheetHelper.computeItemList` prices such a
section by calling `computeItemListOwn` -- the function the delegated category's own rows and its calculator tab go
through -- with THAT category's config object (resolved from the helper's own config map), its spec and the same
items, for ONE item. Nothing of the section's own is read, defaulted, laddered or worded anywhere else: its material
default, cladding, thickness, quantity box, refusals, lines and "Change item" list are the delegated category's.
Exactly two things are added, both declared in config and neither named in code:

* **`include_when {attr, equals}`** (the key name Electrical's `popup_boxes.has_modules` gate uses; the SHAPE of
  `point_wiring.circuit_wire_included`. Those are row-level attribute / pipeline-step features an item-list config does
  not have, so the gate itself is item-list code): a per-item two-value choice of THIS config ("Insulated" Yes / No)
  that opens the section directly under its item. It is in no `needs` list, no `match_attrs` and no `choice_attrs`
  (the validator refuses a toggle the pricing reads), so it can never move or refuse the item. `absent {value, line}`
  is what it shows when nothing was read: amber with the line on a row the model read, plain on an item the pricer
  added. Picking the closing value drops that section's edits in the same operation.
* **`mirror {from, to, tag, line}`**: one number of the item pre-fills a number reader of the delegated category until
  the pricer edits it there. What is mirrored is the size the item was READ as (owner D3b: *"for pricing we consider
  1 NB = 1 mm and should be matched with the catalog as per that only"*): the stated number (5/8" -> 15.875, MS 100
  -> 100), or the second inch conversion where that is the one the item priced on (4 inch -> 100). It enters the
  delegated category as a value typed into its own "Other..." box would -- the same cell, reader and ladder -- and is
  never resolved by the owner. The field carries the tag ("from pipe") and the delegated category's own line with
  ONLY its lead changed ("From pipe: 15.875 mm -> priced as 15.88 mm ...", never "You typed" --
  `plainEnglish.mirroredLead`). A hand edit is kept when the item's size later changes, the tag goes, and the line
  reads "you chose 19.05 (pipe is 15.875)". The section never writes to its item.

A section may also be added on its own ("+ Add insulation", owner 13:42): it belongs to no item, mirrors the first
item with a readable number, keeps its own remove control, and no toggle adds or removes it. **Totals (owner D4 /
Q2a):** every item and every section is a LINE, each rounded by its own rules; the row total is the sum of the lines;
any refused line means no total and "n of m items need a person", priced lines keeping their figures. An attached
section prices on its own even where its item refuses; a row with no item and a priced independent section totals
that section. **The model's answer (owner Q3 / Q4; the sorting REPLACED by owner D-2, 12e-4b -- see the paragraph on
the section marker below):** a section item is the one whose `section` equals the section's id; the k-th one attaches
to the k-th item of the answer,
extras are independent; facts present mean the toggle reads open even where the model said otherwise. **Session
state:** an attached section's edits live ON its item's edit entry (`ItemEdit.sections`), so removing or changing the
item (owner S1: a changed item starts blank) takes them with it; independent ones sit beside the items
(`ItemListEditState.sections`). ⚠️ **The proof that nothing is copied is a parity sweep, not a reading:**
`slice12e3a.test.ts` prices every Nitrile Rubber / Tubular Puf SKU x three pipe sizes (exact, laddered, refused) as a
Piping section and through Calculator -> Insulation and compares figures, state, reason, working lines and every
field, the mirrored field's lead excepted by name. ⚠️ **A helper that cannot resolve the delegated category refuses
the section** ("Insulation cannot be priced here - its rules are not loaded; price it by hand") -- it never prices it
by any other rules.

**IN THE CALCULATOR A SECTION OPENS WITH NO MATERIAL PICKED; ON A BoQ ROW THE DELEGATED CATEGORY'S DEFAULT STAYS
(owner D1b, 2026-10-12 "option a"; slice 12e-3b).** A section the toggle opens used to be handed to the delegated
category with no family, so its "not mentioned" rule priced it as its default material with a "not mentioned" line --
on a screen that has no BoQ. In the calculator (the helper's one test for it: no row supplies the unit) such a
section is returned as `pickFamily: true`: the heading, the kinds the section offers, "Choose the insulation
material", no items, not priced -- the same list "+ Add insulation" opens. A pick is the section's own
`change_family`, after which every field behaves as the delegated category's own calculator does. On a BoQ row --
model-read or opened by the pricer -- the delegated category's default is unchanged (Nitrile, amber, its own line).

**NO RULE TAG REACHES A PRICER'S SCREEN, AND A UNIT KEY READS AS THE UNIT (block 38; owner Q13; "Strip them too",
2026-10-12; slice 12e-3b).** `plainEnglish.plainSentence` drops a tag written with hyphens -- "(R-M-b)", "(R-M-c)" in
config, "(A-4)", "(A-5)" written by the pricer's own code -- beside the numbered ones it always dropped
(`HYPHEN_TAG`: one capital of R / A / D / T / S / Q, then one or two hyphenated parts of at most two characters, so
"(UL-555)" and "(M-10)" are kept). `plainPricerText` then gives a number followed by an all-lower-case unit its
standard spelling from `UNIT_SPELLINGS` ("6 nm" -> "6 Nm"); the table names units, never a category, and a unit the
BoQ wrote in its own capitals is kept. ⚠️ Both live at the VIEW boundary only: the config keeps its tags and its
`unit: "nm"`, and the pure pricer's working keeps them, so a test of `priceItemList` still reads "(R-M-b)".

**A PER-NUMBER ROW WAITING FOR ITS SIZE SHOWS THE KIND'S RULED DEFAULTS (owner Q12 "option a"; "Accept the 7 rows",
2026-10-12; slice 12e-3b).** Where a kind is priced per number through a conversion and the fact that picks the
conversion is missing, the refusal carries the ruled defaults of the kind's OWN needs (never a conversion's), so the
fields show them amber exactly as the same kind shows them on a row priced in its own unit. General by construction:
fire damper (Variant, UL listed), slot diffuser (Damper), mixing box (Insulated). No figure and no refusal sentence
changes.

**AN ATTACHED SECTION'S QUANTITY IS ITS ITEM'S UNTIL THE PRICER TYPES THEIR OWN (owner F10, 2026-10-12; slice
12e-3c).** Owner: *"its should be one only"*; *"for insulation under pipe keep the box and link it to pipe but the user
can change it if they want"*. A section that sits under an item (opened by that item's toggle) is handed the quantity
the item's own box shows -- typed, model-read or the assumed 1 -- as its own, and its block carries `qtyMirrorTag` (the
section's `mirror.tag`, "from pipe") with `qtyDefaulted` false. It follows the item until the section's stored edit
holds a `qty`; from then on that value stays, whatever the item does. A count the MODEL read on the section's own item
does not break the link (owner: "The pipe's"). A section that belongs to no item keeps its own box (1, amber). The
quantity enters the delegated category exactly as a quantity typed in its own box, so each line is still rounded by
its own rules. No config key: the rule rides on the section being ATTACHED (`include_when`), and the Derivation tab
says it from that.

**A FIELD MARKED "default" ALWAYS SHOWS ITS VALUE (owner F11, 2026-10-12: "Something marked as defaulted should also
show its value"; slice 12e-3c).** A ruled default that the ladder turns into a stocked size is shown as that size.
Where the ladder cannot run (the row refused earlier, e.g. on its pipe size) the value is still the ruled one, and
the field shows it: in its "Other..." box where the field allows one (thickness 9 -- owner: "Show 9"), or listed in a
plain dropdown's options where the catalogue does not stock it ("Cladding Only" per sq.m, cladding not mentioned ->
No). `value` is unchanged in both cases -- only what the control can display moves -- so nothing that prices or
matches reads a different thing. Never an amber tag beside "- select -".

**IN THE CALCULATOR AN UNFILLED CHOICE READS "pick a <field>", AND A FIELD ID NEVER REACHES A LINE (owner F4 / F7,
2026-10-12; slice 12e-3c).** The pure pricer says "could not tell <field>" for a choice it has no answer to; on a BoQ
row the model read, that is the right sentence and stays. In the calculator -- no row supplies the unit, or the
section pass sets `noRow` on the context it hands a delegated category -- the same refusal is reworded at the view
boundary to "pick a cladding", built from the config's choice fields and their labels (no field is named in code).
The same boundary function (`say`, in `computeItemListOwn`) hands the category's own field labels to
`plainPricerText`, which writes a field id spelled with an underscore as its label ("thickness not mentioned -> 9",
never "thickness_mm ..."). An id with no underscore cannot be told from a word and is left -- except at the START of a default's line, where 12e-4b (owner G3) reads it as its label (BEFORE: "item not mentioned ->
..."). ⚠️ Item-list categories only: HVAC Raceway and HVAC Cables are priced by Electrical's row-level engine and keep
its lines until the Electrical retrofit (owner 2026-10-12: "Leave for the retrofit").

**A DELEGATED SECTION'S QUESTIONS ARE ASKED FROM THE DELEGATED CONFIG, AND ITS ITEM CARRIES A MARKER (owner D-2,
2026-10-13: a Piping row "is also asked Insulation's OWN questions for a second, marked item, built from
Insulation's config at asking time - NO second copy"; slice 12e-4b).** `extraction.build_items_spec(cfg, configs,
discipline)` attaches each delegated section under `"sections"` as `{id, label, items_spec}`, where `items_spec` is
that same function's result for the delegated config -- the very object a row of that category is asked with, built
when the request is assembled and written nowhere. A config with no delegated section, a call without the config
map and a section whose category is not loaded all return the object exactly as before, so every other category's
request is byte-identical (pinned against the pre-slice code, run side by side from `git show`). One paragraph,
`SECTION_ITEMS_GUIDANCE`, tells the model how the second kind is returned; it lives in the wrapper (like SYNONYMS
and DEFAULTS) and is appended only to a request whose spec carries sections, so the shared item-list prompt asset
is untouched. The model returns a section item as a SEPARATE element marked `"section": "<id>"`.
`parse_item_list` coerces a marked element by THAT section's definitions and family attribute and stores
`{"attributes": {...}, "section": "<id>"}`; an unmarked element is stored exactly as before (no new key); a marker
the config does not declare is recorded in `drops["items_unknown_section"]` and the element is kept as a main item,
so it shows as a blank block that needs a person (owner decision 6: visible beats silent). The text check and the
second opinion read a marked item by its own section's definitions, and the reviewer is shown the marker and the
same paragraph. ⚠️ **THE PANEL SORTS BY THE MARKER AND BY NOTHING ELSE** (`pricingSheetHelper.computeItemList`): an
item is a section's when `item.section` equals that section's id. The 12e-3a test -- an item NOT carrying the
owner's family key -- could never be true of a stored item, because the parser stores every definition of the
row's category on every item. A category that declares no section never reads the key.

**THE FAMILY "AS WRITTEN" IS READ BY THE ONE READER A TYPED WORD GOES THROUGH (owner D-3, 2026-10-13; decisions 2 /
3 / 4; slice 12e-4b, HVAC v38).** The Pipe type dropdown stays the four stocked types; a text definition
(`pipe_type_as_written`) carries the BoQ's own word, from the row or else its headings. `list_spec.pricing.
family_text.from_attr` names it (the key name `unstocked_materials.from_attr` uses; the validator requires a `text`
definition of the category that the pricing does not match on, and allows it in `panel_readonly`). The pricer's
order: (1) an ANSWERED family is used and the word does not decide it -- a dropdown answer wins over a disagreeing
word; where the MODEL answered the family and the word reads as that SAME family (uPVC beside PVC, GI beside MS,
"MS / GI" beside MS) the word's own line still shows ("BoQ says uPVC -> priced as PVC"), exactly as when the word
decides (owner, 2026-10-14: "fix"; slice 12e-4d AC1); a word that reads as ANOTHER family, refuses or reads as nothing
changes nothing -- the conflict case is not ruled and is pinned as it is; a family the pricer picked starts from the
pick alone, so no word is read;
(2) else the row's OWN words (`from_row`, unchanged); (3) else the as-written word becomes the family answer;
(4) else "no pipe type could be told". Step 3 and a word typed in the family's "Other..." box go through ONE
function, `itemListPricing.readFamilyWord`: the exact spelling of a stocked, mapped or refused family
(`readFamilyText`, unchanged: uPVC -> PVC with its line, SS -> its sentence); then a word holding several names
through the row-text rule ("MS / GI" -> MS, "uPVC/ CPVC" refuses naming both); then a refused word inside a longer
text ("SS 304"); else the caller refuses by name. "Stainless steel" is a second entry of the config's refuse list,
not code. The word is shown read-only and ONLY where it differs from the family priced (decision 2). ⚠️ On a
refusal the typed word heads the block (it sits in the type box) while the as-written word sits on its read-only
line -- the one named difference between the two paths; type, line, refusal, figures and working are equal
(`slice12e4b.test.ts`, the parity set).

**ONE AXIS MAY DECLARE THE NEAREST-SIZE RULE FOR ITSELF, AND INSULATION'S PIPE SIZE DOES (owner F-1, 2026-10-13:
"insulation should get the original pipe size read by BoQ and then will match/ ladder independently based on
insulation logic" + "option B"; slice 12e-4b, HVAC v38).** `numbers.<axis>.near` is `size_match.near` for that
ladder alone; the axis key wins over the category one. Insulation declares `numbers.pipe_size_mm.near: 0.1`, so a
pipe read as 22.3 is the sheet's 22.23 instead of the next size up (28.58), in the Insulation category and in a
Piping section alike -- the section is still handed the size AS READ (22.3, "from pipe") and Insulation's own rule
lands it. Where the axis key is what matched, the working says so: "pipe size 22.3 is 22.23 on the sheet (within
0.1 mm)". ⚠️ It is deliberately NOT `size_match.near` on Insulation: that key is category-wide (the thickness ladder
would take 13.05 as 13 instead of the next size up) and it switches every hop's line to the "declared rung" wording.
The validator refuses the key on an axis that is not a ladder.

**A TRAILING FULL STOP NEVER STOPS A SIZE FROM READING (owner F-2, 2026-10-13: "fix"; slice 12e-4b).**
`itemListPricing.withoutTrailingPunctuation` drops a full stop, comma, semicolon or colon at the very END of a text
before the three tests that anchor on the end look at it: whether a typed entry is one size (`isOneSizeEntry`),
which size a slash list takes (`severalSizesPick`: "19/25 mm." -> 25) and whether a typed thickness is a single
number. The text as written is still what every line quotes. `readNumber` itself is not changed: no reading inside
it was stopped by a trailing mark. (Known and left: ADP's plenum-thickness reader does not recognise "26G." as a
gauge because of the dot; reported in 12e-4b, not ruled.)

**A BARE NUMBER THAT COULD BE AN INCH SIZE REFUSES (owner F-3, 2026-10-13: "this should refuse pricing if we cant
determine the size/ unit correctly"; ruled in the run; slice 12e-4b).** On a size axis that reads inches two ways
(`inch_mm_alt`) and rules below-the-smallest (`size_match.below_smallest`) -- Piping's, and no other -- a number
written with NO unit that is below the smallest stocked size of its family refuses "size N has no unit - price this
row by hand" when N x 25.4 OR N x `inch_mm_alt` falls within the family's stocked range (smallest to largest). The
same number with its unit ("1 inch", "1 mm"), a number at or above the smallest size, and a small number whose inch
reading is out of range (MS 15: 381 / 375 mm) price exactly as before. The size TAKEN from a pair or list written
with no unit ("8/7" -> 8) goes through the same check; an inch fraction ("3/4") is already inches and never a bare
number. The test reads the ANSWER -- what the pricer typed or the model returned -- never the row or its headings:
a heading's "6mm nitrile rubber insulation" must not make a bare "1" priceable. The Pipe size note tells the model
to take a bare size's UNIT (never the size) from a heading or the neighbouring rows of the same list and to write
it with the size, else to return the number bare. No config key: the rule rides on the two keys above.

**A SECTION NEVER PRICES A SIZE ITS PIPE REFUSED TO READ (owner, 2026-10-14: "fix"; slice 12e-4d AC2).** When an item
refuses on the READING of a number axis -- "size N has no unit", "... - pick one" (several sizes), "no number in
'...' for pipe size", "Type one pipe size, in mm or inches", a cleared pick -- `priceOneItem` names the axis on the
result (`sizeRefused`); `mirroredNumber` mirrors nothing from it; and a section whose `mirror.from` is that axis,
whose own size box the pricer has not typed in, refuses with the item's own sentence and shows no figure (its size
field reads "From pipe: <sentence>", its box open and empty). A size the pricer TYPES in the section's box prices the
section exactly as before ("the user can change it if they want"). An item refused for anything else -- SS, an
unknown type, a size above the largest -- leaves its section as it was: nothing read, nothing mirrored, the section
reads its own cell (SS) or refuses with its own sentence (above the largest). BEFORE: row 108's section priced the
bare 1 as 1 mm (191 / 14), and a pipe size the model could not read let the section price the model's own section
cell.

**A SECTION REFUSING AT ITS MIRRORED SIZE SHOWS THE 'None' DEFAULTS ITS ITEM HAD READ (owner, 2026-10-14; slice 12e-5
AC1, filed as a domain invariant at 12e-5b AC8c).** A section that refuses over its pipe's size keeps what the AI read
for it: a cladding answered "None" shows as "No" with its amber default line, exactly as Insulation shows it on a
priced row; a value with no dropdown word shows as before; no figure and no "priced as" line is shown.

**AN INCH SIZE WITH ITS MM IN BRACKETS IS ONE SIZE (owner R6, 2026-10-15: "we need to fix"; slice 12e-5b AC1).**
'1/2" (12.7mm)', '1 1/8" (28.6mm)', '1/4 " dia (6.4 MM)': where the bracketed mm equals the inch value's conversion
within 0.5 mm (`INCH_MM_ECHO_MM`), the bracket is dropped and the inch value is read exactly as an inch value always
was -- on every Piping / Insulation size reader, model-read and typed (`inchWithMmEcho`). Where they disagree by more
the size refuses "the size is written two different ways (X and Y) - price this row by hand", and the size box shows
no figure (the R-B option match skips the text, and the field clears with the refusal as its note) -- the box never
shows a value the row then refuses on. A typed inch size followed by "dia" is still refused by the 12e-4b one-size
forms; that rule is unchanged.

**A COMPOSED INSULATION CARRIES ONE CLADDING, OVER THE OUTER SURFACE (owner R7, 2026-10-15: "the dia is 50+2*32=114
mm"; slice 12e-5b AC2).** Composition itself is unchanged: two to four stocked layers within `compose.tolerance`
(2.0 mm), fewest layers first, the cladding on the outer layer only (`outer_only`). The outer layer's cladding girth
is 3.14 x (the pipe size AS READ + 2 x the TOTAL thickness) / 1000; where no size was read, the matched size, said so
in the working line ("cladding: ONE wrap over the outer surface -- pipe size as read 50 + 2 x 32 (the total
thickness) = 114 mm"). Config, not code: `compose.outer_surface` names the run-only attribute (`cladding_od_mm`) and
carries its own `girth_step`, which the pricer swaps in for the step producing the same result on that ONE layer.
The config's own girth step is never edited: the Derivation tab, the impact panel, `pricingInputExact` and
`cladding_cost.py` run it over catalogue rows, which carry no outer diameter. A one-layer item now runs the same step too
(12e-5b2 R6, below).

**A CLADDING THE CATALOGUE DOES NOT STOCK IS READ AS WRITTEN AND MAPPED BY CONFIG (owner R2, 2026-10-15: "should read
as 26G GI cladding and mapped to aluminium as we dont have gi cladding. if in future we have GI cladding sku, it
should map to it"; slice 12e-5b AC3).** The model leaves the cladding choice out and copies the words into "Cladding
as written" (`cladding_as_written`, read-only; the panel shows it as "Cladding as written (BoQ): ...", so the label
never carries "(BoQ)" itself -- v39 did, and showed it twice; v40 fixed the label). `list_spec.pricing.choice_text` maps an UNANSWERED choice (absent
or "None") whose as-written words hold one of its `words` to the stocked option of its gauge (`to_by_gauge`; no gauge
-> `default_to`) with the amber line "BoQ says 26 G GI cladding -> priced as 26G Aluminium". A gauge the table does not
list refuses with `unlisted_line` -- never the "No" default, which would price the row without the cladding it asked
for. An answered cladding always wins. A GI cladding SKU later is a config / catalogue change, never code. "GI
Framework with perforated Al sheet" (a frame, or a perforated sheet) is unchanged.

**CLOSED CELL POLYETHYLENE PRICES AS NITRILE, AND ONLY CLOSED CELL (owner R5, 2026-10-15: "this also prices thermal
nitrile"; scope "option a"; slice 12e-5b AC4).** `list_spec.pricing.material_text`: a family answered as one of
`when_family` ("none of these") whose material as written hits EVERY `all_of` group (closed / close / closed-cell AND
polyethylene / PE, whole words) prices as `to_by_unit_class` -- Nitrile Rubber Insulation per metre (a pipe), Thermal
Nitrile Insulation per sq.m (a duct or sheet) -- with the amber family line "BoQ says closed cell polyethylene ->
priced as <family>". Plain polyethylene, PE foam and XLPE keep refusing by name (`unstocked_materials`).

**A SUGGEST RUN READS EXACTLY THE SELECTED ROWS, FIRST RUN INCLUDED (owner 2026-11-16 10:34, 2026-11-17 13:09, QR-1
"option a" 14:33, QR-2 "2a 3a" 14:50, SR-1 QR-1 Q1 / Q2 (a) 20:17; slice SR-1).** Rows ticked -> only those rows are read;
nothing ticked -> the whole sheet. It REPLACES the 12e-5b rule (a selected run also read never-read rows; retired).
- What a selected run carries (`rate_master._selected_carry_source`): the complete active run at the current committed
  version ("live"), else the newest PARTIAL run at that version ("partial", QR-2 Q3 (a): nothing already paid for is
  lost), else nothing (a FIRST run: starts empty, scope = the selection). Version-pinned; carried rows byte-identical.
- No "Nothing to carry forward" refusal any more; `_guard_only_rows` keeps resume/selection exclusive, AI on, rows inside
  the population.
- Completion (`rate_master.run_is_complete`, recon D4 C4 way 1): a selected run (or its resume) is complete when THIS
  PASS attempted every row of its scope -- a carried row never completes it; a whole-sheet run keeps the population test;
  a halted pass stays partial and resumable. So a live run may now cover only PART of a sheet.
- A partial is superseded (`_partial_is_superseded`) iff a newer complete run at the same version attempted every row
  the partial still had pending, OR holds every row the partial read (it carried them; QR-1 Q1 (a)). An explicit resume
  by run id is still allowed.
- `get_active_suggestion_run.never_read_rows` is INFORMATION ONLY: eligible rows the run a selected pass would carry has
  not read (every eligible row when there is none); additive `carry_source` = "live" / "partial" / null drives the
  confirm copy. `start_suggest` echoes `never_read_added: []` (kept one release). The done payload adds
  `first_selected_run` (fresh selected run, nothing carried).
- A row nobody has read shows no badge and the faint opener; ticking it and pressing Suggest reads it.

**A THICKNESS WRITTEN AS SEVERAL VALUES TAKES THE HIGHEST (owner R4, 2026-10-15, within "several values -> the
higher"; Q4: "a thickness written as any list of values joined by 'or', '/' or brackets takes the highest"; slice
12e-5b2 AC4).** On the reader that declares `several: "highest"` (Insulation's thickness, which is also the reader
of a Piping row's insulation section): numbers joined only by "/" or "or", plus every bracket holding ONE number
(with mm / thk at most) -- "6mm thk (9MM)", "6 or 9 mm", "13/19 or 25", "6 (9) (13)" -- read as their highest, with
the line "states two values -- the higher, 9, is taken" (three or more: "several values -- the highest"). A bracket
of words ("(Class O)") is still a qualifier; a comma list and a "+" list are unchanged (refusal / layers); a pure
slash list keeps the 12d-1b path. A TYPED thickness stays one number (12d-6 U4). Every other reader is byte-identical.

**A COMPOSED FIELD SHOWS ITS TOTAL; THE CHOOSER IS C-R1 (owner R5, ruled in the 12e-5b2 run: "C-R1 (2026-10-04) is
the full ruleset ... Leave ladderResolution.ts out of scope and unchanged"; slice 12e-5b2 AC5).** The composition is
chosen by `composeSize` / `betterThan`: two to four stocked layers within +-2.0 mm, FEWEST layers -> CLOSEST to the
stated thickness -> lowest MATERIAL cost (`compose.cost_key`, `cost_insulation`) -> fewest distinct sizes ->
lexicographic. The thickness field of a composed block shows the TOTAL of its layers ("24" for 9 + 15), with the
composition line as its note -- never the first layer's ("9"); a field the row refused on stays blank and red.

**CLADDING IS MEASURED ON THE PIPE SIZE AS READ, EXCEPT A NOMINAL BORE (owner R6, 2026-10-15: "use the original size
everywhere"; Q1 (b) / Q2, 2026-10-15; slice 12e-5b2 AC6).** A single layer's cladding girth is 3.14 x (the pipe size
AS READ + 2 x its thickness) / 1000, as a composition's outer layer already was (12e-5b R7) -- on a Piping section
and an Insulation-category row alike -- wherever the size as read differs from the matched size by more than 0.1 mm;
the working line names both ("cladding: measured on the pipe size as read 31.8 (not the 34.93 it was priced at) + 2
x 19 (the thickness) = 69.8 mm"). It runs the config's `compose.outer_surface.girth_step` (no new key). WHERE THE
SIZE IS WRITTEN AS A NOMINAL BORE ("50NB", "50 N.B."), the cladding stays on the MATCHED size, single layer and
composition alike: an NB is not the pipe's outside diameter (50 NB steel is about 60 mm), and the insulation was
already matched up under the "50 NB keeps 53.98" ruling (option B). An exact match, a spelling-only match, a row
without cladding and every catalogue-row computation (Derivation tab, impact panel, `pricingInputExact`,
`cladding_cost.py`) are byte-identical.

**A REPLY ELEMENT WITHOUT A ROW ID IS DROPPED BY NAME (owner R3, 2026-10-15: "ok"; slice 12e-5b2 AC3).**
`extraction._reply_row_id` reads the id as `int(el["id"])` always did, or None (absent, null, not a whole number);
such an element is recorded in `drops["items_no_id"]` and skipped, the rest of the batch kept -- no KeyError, no
transient retry. An id not sent stays in `ids_not_in_batch`. `_TRANSIENT_MARKERS` is untouched.

**COPIED BoQ WORDS ARE ONE CONTINUOUS PIECE, NEVER SHORTENED; A COPY NOT FOUND IN THE ROW IS FLAGGED AND KEPT (owner R1,
2026-10-15; slice 12e-5c AC3, HVAC v42).** Every `type: text` attribute of the Piping and Insulation configs (Piping:
`pipe_type_as_written`, `size_mm`, `pipe_class`; Insulation: `cladding_as_written`, `thickness_mm`, `pipe_size_mm`,
`brand`, `material_as_written`) ends its note with: "Copy the words exactly as the BoQ writes them, as one continuous
piece; never shorten, never join pieces with '...' or any other mark; if the words are long, copy the shortest continuous
piece that holds the value." A new copied-text attribute carries the same sentence. `extraction.apply_row_text_check`
compares each copied value with THAT row's own payload (its text, notes and ancestors): a value not found there is
recorded in `drops["items_not_in_row_text"]` and flagged for a person - **the value is kept, never dropped** (owner
ruling 2, 2026-09-23). Measured on the 12e-5c Stage B read (508 replies): 0 values with "..."; the 16 flagged values were
a heading written as a sibling row (a structure shape, not shortening).

**MM = NB AND NB = MM: A PIPE SIZE IN MM OR NB IS ONE SIZE, AND THE CLADDING IS MEASURED ON THE MATCHED SIZE (owner R7,
STANDING, 2026-10-16: "for pricing purpose we are assuming mm = NB and NB = mm. I have ruled this so many times"; restates
D3b 2026-10-11; slice 12e-6 AC1).** "50 mm", "50 mm dia", "50 NB" and "50 mm NB" get ONE treatment: the cladding girth is on
the MATCHED insulation size (it supersedes 12e-5b2 R6 for every such size). Only a size AS READ that is an OUTSIDE DIAMETER keeps
the size as read: written "OD" / "O.D." / "outer dia", an inch size, or a COPPER pipe (copper is sized by its outside diameter;
VRF / refrigerant = Copper). `itemListPricing.sizeIsOutsideDiameter` reads the text; the section pass hands the pipe's family and
size to its insulation (`odHint`); an Insulation row of its own reads its own words (`COPPER_WORDS`). 20 NB / 20 mm still
ladders to the next stocked size.

**INSULATION MATERIALS: THE DEFAULT, ALTERNATIVES, XLPE AND THE ROW KIND (owner 2026-10-16; slice 12e-6 AC2 / AC5 / AC6).**
(a) 12d-1a: a material the BoQ does not NAME takes the row-kind default (Nitrile Rubber per metre, Thermal Nitrile per sq.m,
Acoustic for acoustic / lining), amber with its line -- also where the model answered "none of these" with nothing copied as
the material and no unstocked word (XLPE included, whatever the config lists) in the row or its headings; "none of these" stays
a refusal by name wherever a material is named. (b) R1: an unstocked material offered beside a stocked one ("nitrile
rubber/XLPE", "rockwool/glasswool") prices the stocked one with "BoQ says <as written> -> priced as <family>"; R3: two stocked
ones ("open-cell acoustic foam / 32 kg fiberglass board") price the LOWER cost for the row's size and thickness, with "BoQ
allows ... the lower cost". (c) R8 / R5: "cross linked", "XPE", "FR-XPE" and a "co-extruded" jacket or covering ARE XLPE and
refuse by name, before closed cell polyethylene can map to nitrile. (d) AC5: a row-kind family on the other row kind (Nitrile
Rubber per sq.m, Thermal Nitrile per metre) prices as the family `family_when_none.by_unit_class` names for the row's unit,
"priced as ... (row is per ...)". (e) R9 (v43 note): closed cell nitrile on a duct is Thermal Nitrile even under an
"acoustic" heading. (f) R11: "48 kg density elastomeric rubber" is nitrile as written.

**CLADDING WORDS: A COATING WITH NO GLASS CLOTH REFUSES BY NAME; A CLOTH FACING IS THE GLASS CLOTH; A FIXING IS NO CLADDING
(owner R4 / R6, 2026-10-16; slice 12e-6 AC4 / AC6 e, HVAC v43).** R4: a cladding as written that is a coating or paint with no
glass cloth, sheet or foil ("polyshield coating", "fire retardant coating") refuses "No SKU in the catalogue for <the coating as
written> - price this row by hand" -- ONLY where the cladding was not answered: a cladding the model DID answer stands, because
the copy may be the shortest piece of a coating that IS sandwiched with glass cloth (measured: 00086 High side, 21 rows). R6: a
factory-laminated or reinforced glass / fibre cloth facing IS the glass cloth cladding (Glass Cloth with paint, on nitrile).
AC4: "cladding named in this row but not read" fires only on a word that names a cladding; fixings and duct material ("GI strip",
"GI grid", a "C" shape GI frame, bolts, clamps, channels, angles, "aluminium and GI duct") are masked first
(`withoutFixingWords`). OPEN (12e-6b): a coating a heading limits to exposed / outdoor / terrace pipes is NOT handled yet -- a
model copy of it refuses by R4 on a row that does not meet the condition. HVAC v44 tried a note for it and was REVERTED (owner
option 3, 2026-10-16): the model also dropped conditional glass cloth and read "between indoor & outdoor" as a condition.

**TWO STOCKED PIPE TYPES FOR ONE PIPE (owner R2, amended 2026-10-16 14:22: "when both CPVC and PVC or uPVC pipes are mentioned
together then we should quote for CPVC. this overrides my earlier rule for lesser price item selection"; slice 12e-6 AC7).**
CPVC named with PVC or uPVC prices as CPVC ("BoQ allows CPVC or uPVC -> priced as CPVC"); any other two stocked types price the
LOWER cost for the row's size. The person switches it with the family control; a PICK is never second-guessed, and a word typed
naming two types reads exactly as the same word read off the BoQ ("You typed ..."). A row with two pipes stays two items.

**A DRAIN PIPE WHOSE BoQ NAMES NO MATERIAL PRICES AS CPVC (owner R1, 2026-10-16 23:43: "for drain pipes consider CPVC if no
material is mentioned"; slice 12e-6b).** A pipe the BoQ calls a drain (drain pipe, condensate drain, drain piping; in the row or a
heading) with NO pipe material named anywhere in its payload is priced as CPVC, with the amber line "drain pipe, no material stated
-> priced as CPVC"; the person can change the dropdown. A drain that names a material keeps the rules above (uPVC / HDPE -> PVC,
GI -> MS, CPVC with PVC -> CPVC). Code: `itemListPricing.drainPipeDefault`, reached only where the pipe type was neither answered
nor picked -- an answered type is never overridden, and the text it reads is the panel's (the row, its headings' descriptions, its
own notes). The calculator has no row text, so it never fires there. HVAC v45's Piping `pipe_type` note tells the model to leave
such a pipe's type out (do not guess); the code prices it as CPVC.

**A THICKNESS RANGE TAKES THE HIGHER (owner R10, 2026-10-16: "ok"; slice 12e-6 AC8).** "25-50 mm" (hyphen or en dash) on a
thickness reader (`several: "highest"`) reads "'25-50mm' states a range - the higher, 50, is taken"; a pipe size range keeps
its own line.

**"INSULATED: YES" WITH NO INSULATION FACTS OPENS THE SECTION ON INSULATION'S DEFAULTS (owner D1b / D5b; slice 12e-6 AC3).**
On a BoQ row the model opened with no insulation item, the section is priced by Insulation's own "not mentioned" path: the
material by the row-kind default, the ruled thickness then the ladder (the thickness priority ends at 9 mm, 12d-2), cladding
"No" -- each amber with its line. The calculator keeps "choose the material" (D1b).

**INSULATION'S TYPED PIPE SIZE FOLLOWS PIPING'S ONE-SIZE RULE; `typed_entry` NEVER CHANGES THE WORDING (owner U1, 2026-10-18:
"ok" + "make typed_entry control only the typed one-size rule, not the 12e-2 wording"; slice 12e-6c, HVAC v46).** A pipe size the
pricer TYPES on Insulation (Calculator -> Insulation, or a panel block's own box) is one size, exactly as on Piping: "40-50" and
"50 mm O.D." refuse "Type one pipe size, in mm or inches". The MODEL's reading is unchanged (a range takes its top value). HVAC v46
carries Piping's own key on Insulation's `pipe_size_mm`; `itemListPricing`'s `declares` no longer counts `typed_entry`, so the
12e-2 size wording still comes only from `inch_mm_alt` / `size_match.near` / `size_match.below_smallest` -- the stored rows'
words are pinned unchanged on both categories (`slice12e6c.test.ts`). A section's size mirrored from its pipe is a number the pipe
already read, so the rule never refuses a mirror.

**F-3 IS THE RULE OF EVERY AXIS THAT READS INCHES (owner U2, 2026-10-18: "apply F-3 ... to every axis with inches: true, testing
x25.4 / x25 as ruled. No config key, no wording change, no second conversion"; slice 12e-6c).** A bare number with no unit, below
the smallest stocked size, whose reading in inches (x 25.4 or x 25) falls within the stocked range refuses "size N has no unit -
price this row by hand" -- on Insulation's `pipe_size_mm` as on Piping's `size_mm` (`f3InchAlt`; the x25 is a test, never a
ladder conversion). A test pins the covered axes (exactly those two today) and fails if the set changes. As ruled, the range is
the TYPE's own: a bare "4" on Nitrile (101.6 / 100 mm, above its 53.98) still takes the smallest size, while an MS pipe "4"
refuses and its section follows the pipe. ⚠️ **The Nitrile "4" half is SUPERSEDED by ADP-1 F1 (owner 2026-10-19, below): a bare
number whose inch readings are both ABOVE the largest stocked size now refuses too.**

**A FIXING IS NEVER A CLADDING, ALSO TO THE GI MAP (owner O3, 2026-10-18: "fix it"; slice 12e-6c).** `choiceTextFor` masks the
fixing and duct words (`withoutFixingWords`) before R2's GI words are looked for, so "GI strip at 1 m grid" names no cladding;
"26 G GI cladding" still prices as 26G Aluminium (12e-5b R2).

**A COPIED CLOTH FACING IS THE GLASS-CLOTH CLADDING, IN CODE TOO (owner O4, 2026-10-18: "ok" -- "aluminium + cloth with no
gauge -> 26G Aluminium with Glass Cloth; cloth alone -> the glass-cloth cladding; an answered cladding is never overridden";
slice 12e-6c).** The code backstop of 12e-6 R6: with the cladding UNANSWERED and a glass / fibre cloth copied as written
("factory laminated fire resistant fibre cloth fabric", "reinforced glass cloth", "FR fabric"), `clothFacingCladding` prices it as
"Glass Cloth with paint", or "<gauge> Aluminium with Glass Cloth" where aluminium is named too (no gauge: 26G; a gauge the
catalogue does not stock refuses with R2's sentence), amber: "BoQ says <words> -> priced as <cladding>". A sheet row still
refuses glass cloth (D9b). Word lists in code, as R8 / R4; no config key.

**RPUF WITH NO MATERIAL ANSWERED PRICES AS TUBULAR PUF (owner R, ruled 2026-10-15 14:24 "accept", code ruling 2026-10-18 "ok";
slice 12e-6c).** With nothing answered, "not mentioned" or a no-SKU answer by the model, "RPUF" (or "rigid PUF") in the row's own
text or the material as written prices as the category's PUF family for the row's unit -- the ladders then take the next stocked
thickness up exactly as for a picked Tubular PUF (the stored 00321 / 15 figure, 9,459 / 1,904, both ways); 30 mm on a small pipe
still refuses. An answered material is never overridden; a per-sq.m row has no PUF rule and is read as before. NBR is nitrile
(owner 2026-10-16 13:53) and needed no change. ⚠️ **"A per-sq.m row is read as before" is SUPERSEDED by ADP-1 F4 (owner
2026-10-19, below): RPUF on a per-sq.m Insulation row now refuses by name.**

**ADP-1 F1: A BARE NUMBER WHOSE INCH READING IS ABOVE THE LARGEST REFUSES (owner 2026-10-19 09:57 "agree on all F1 to F4", 10:16
"ride along with ADP retrofit"; HVAC v47).** On an axis with `inches: true` and `bare_above_largest: "refuse"` (Insulation's
`pipe_size_mm` today), a number with no unit, below the smallest stocked size, whose readings in inches (x 25.4 and x 25) are
BOTH above the largest stocked size refuses "size N has no unit - price this row by hand" (Nitrile "4"). It sits beside F-3
(within the range) and never replaces it; "2" and "4" on Tubular PUF and F2's "2 inch" under a pipe (604 vs 607) are unchanged.
⚠️ **A section's size MIRRORED from its pipe is exempt** (the cell carries `mirrored: true`, passed through `decodeItemEdits`):
the pipe already read it in mm, and without the exemption a mirrored "6.24" refused on 2 stored Piping rows in the first
replay. The calculator, which has no pipe to mirror from, is never exempt.

**ADP-1 F3: A GI FRAME WITH PERFORATED ALUMINIUM SHEET PRICES AS THE GI FRAMEWORK OPTION (owner 2026-10-19; HVAC v47).** With
the cladding UNANSWERED, "GI frame / framework" with "perforated Al / aluminium sheet" -- in the cladding as written, else the
row's own text, else a heading -- prices as `GI_FRAMEWORK_CLADDING` ("GI Framework with perforated Al sheet"), amber "BoQ says
<words> -> priced as GI Framework with perforated Al sheet". It is read BEFORE O3's fixing mask (which would hide "frame") and
BEFORE the GI map and O4's cloth facing (`giFrameworkCladding ?? choiceTextFor ?? clothFacingCladding`). A cladding the model
answered stands. Word lists in code; no config key.

**ADP-1 F4: RPUF ON A PER-SQ.M INSULATION ROW REFUSES BY NAME (owner 2026-10-19; HVAC v47).** Where the category stocks no PUF
family at the row's unit (per sq.m today), R's RPUF reading refuses "No SKU in the catalogue for RPUF - price this row by hand"
instead of falling to the row-kind default -- only where no material was answered; an answered material stands. Scoped to
INSULATION: an ADP double-skin plenum "RPUF injected panel" row prices from its own SKU, unchanged (BOQ-26-00312 / 27 4,785 / 640,
00234, 00273, 00171 proved). The day a PUF sheet is stocked per sq.m, the refusal stops by itself (the test reads the families'
units, not a word list).

**ADP-1 H3: SLOT DIFFUSERS MATCH ON SLOTS AND DAMPER; PER NUMBER = THE PER-METRE SKU x THE PIECE LENGTH (owner 2026-10-19
14:15 / 14:24 / 14:34; HVAC v47).** Per sq.m: the damper only (slots never asked); "without" -- stated or the ruled default --
refuses "No SKU for a slot diffuser per sq.m without damper - price this row by hand" (only "with" is stocked per sq.m; D4 (a)
holds there). Per metre: slots + damper; a slot count the catalogue does not stock (1, 4) refuses "No SKU for a N-slot
diffuser" (`not_stocked`). Per number: the per-metre SKU (slots + damper) x the piece length in metres, on supply and install
before the markup (`convert` with `show_numbers`); no slot count refuses naming it (`name_missing`). Because per number now
reads the per-metre SKUs, which stock both damper values, D4 (a)'s per-number refusal of "without" no longer applies. The
fields shown are only the unit's (owner 15:56): per sq.m Damper; per metre Damper + Slots; per number Damper + Slots + "Piece
length (m)"; "Size (as written)" and "Area band (as written)" are gone from slot diffusers; the quantity box stays.

**ADP-1 THE PIECE LENGTH (owner 2026-10-19).** `numbers.piece_length_m` is `typed_only` (the model is never asked) with
`length_from: size_mm`. Typed wins (mm / cm converted, with a line). Else, from the size as written: the side labelled as the
length ("1500 mm long"); else the LONGEST side of "a x b" or "a x b x c" ("1000x150" -> 1 m); else a single unlabelled number
>= `PIECE_LENGTH_MIN_MM` (300) mm IS the length; below 300 it is a slot width and is not read. Nothing read -> 1 m, amber,
"no piece length stated - priced at 1 m" (H3 (d)). The field shows the value actually used with how it landed there.

**ADP-1 H4: A PER-NUMBER MIXING BOX / LP PLENUM IS 2 x (LB + BH + LH) / 10^6 x THE PER-SQ.M RATE, + THE ADDER ON SUPPLY (owner
2026-10-19 14:34 / 14:41; HVAC v47).** This supersedes the 2026-10-05 ruling "without dimensions -> a fixed rate". Per-number
rows (Nos / each / no-unit priced per number) convert the per-sq.m SKU by the surface area of W x H x D; the mixing-box supply
adder is added to SUPPLY only, before the round-up and the supply markup, exactly where S7 put it (never to install). A missing
dimension REFUSES naming each one ("per-number row: no width and height stated to convert the per-sq.m rate") -- including a
slot-diffuser plenum that gives only a length (BOQ-26-00087 rows 72-74). Per-sq.m plenum rows keep per-sq.m pricing.
⚠️ **The refusal sentence and the W x H x D reading are SUPERSEDED by ADP-2 H7 (below): an area is a second way to price, the
sides are read L x W x H as their own fields, and the refusal offers both ways. The formula, its + 150 and its position stand.**
⚠️ **THE TWO PER-NUMBER PLENUM SKUs ARE RETIRED, NOT DELETED (owner Q1, 2026-10-19 15:50).** rmi-4184735331c3 and
rmi-a23b43d34447 were deactivated through the product's per-SKU path (`deactivate_rate_master_item`: active = 0, every row and
its history kept), v47 was exported from the database after that and proved equal to it by content. Reason, as recorded: H4 --
"use this logic to price all low pressure plenums / mixing box"; the formula makes the Nos SKUs redundant (they were never
matched by any stored row). ⚠️ **The mint gate cannot see this:** `mint_completeness_check.py` has no item atoms, so a
removed SKU passes it silently -- an item retirement is proved by the uid diff, never by the gate.

**ADP-1 A4: THE THREE ADP LITERALS ARE HVAC PRICING INPUTS (owner 2026-10-19 14:24 "yes"; HVAC v47).** Mixing box supply adder
150 (amount, Rs per number), cross-talk assumed depth 300 (factor, mm), flexible duct length per piece 2.5 (factor, m per piece),
`shared_by: adp`, read through a `rate_ref` step + `<x>_from_ctx` exactly as Insulation's. The move changed ZERO figures (the
A4-alone replay: 139 ADP rows changed working lines only). The 150 stays BEFORE the markup (owner Q2b). ⚠️ **Reach (owner Q2
"ok"):** `pricingInputReach` walks `convert` options too; a conversion records "used by ADP" with NO SKU columns, so the impact
panel shows 0 SKUs for the 150 and the 2.5 m (they act only when a per-number row converts) and the 6 cross-talk Nos SKUs for
the 300. A per-number row's supply moves by exactly the edit x (1 + markup) (AC0 (d): 150 -> 200 moved 00186 / 58 2,233 ->
2,306).

**ADP-2 H5: THE AIR STREAM DECIDES A DAMPER NOT MENTIONED, ON EVERY GRILLE AND DIFFUSER WITH A DAMPER CHOICE (owner 2026-10-19
14:34 / 14:41; HVAC v48).** Four `derive_when_none` rules on the six families whose SKUs carry a with / without damper (curved,
floor, linear grille; round, slot, square diffuser): supply air -> with; return, exhaust, fresh air -> without. They fire ONLY
over a damper "None" or not answered, so a damper the row states (with or without) always wins; no air stream stated keeps R1's
"without". "Supply and return both" cannot be answered (`air` is one value); where the model answers one stream anyway, fix (a)
below decides. They
REPLACE R13 (linear grille, supply -> with), whose effect they include. A default a stated fact decided carries that fact
(`DefaultedAttr.when`) and its line names it: "supply air, damper not mentioned -> with damper" (U3); the Air stream field now
shows on all six families because it decides the damper (v47: the linear grille only). Measured on the 17,914 stored rows: 51
rows change figures -- 49 from H5 (square diffuser 32, slot 12, curved grille 5 -- every one supply air, damper not mentioned),
e.g. BOQ-26-00087 r54 2,187 -> 2,866, and 2 from fix (a) (below); an explicit "without" under supply air stays (BOQ-26-00231
r238, 1,044 / 400).

**ADP-2 H5 FIX (a): A ROW NAMING SUPPLY AND RETURN AIR LEAVES THE DAMPER AS READ (owner 2026-10-20, after the H5 payload audit;
code only, every config).** The model sometimes answers one stream for a row that names both (BOQ-26-00247 r80 "Supply / Return
air diffuser", answered supply at 0.7). Where a `derive_when_none` rule's fact is an AIR STREAM (its values hold supply and
return): (1) the row's OWN text (description + own notes) naming exactly one stream -> that stream decides, as built (a row
saying "supply air diffuser" under a heading naming both stays "with"); (2) else, the own text naming both, or naming none under
a heading (any ancestor description) naming both -> the stream does NOT decide: the damper is the model's own value, not
mentioned -> the ruled default "without", with the line "BoQ names supply and return air -> damper as read (not mentioned ->
without)"; (3) else as built. ⚠️ **Only words used FOR the air count** (`airStreamsNamed`: "supply air", "Supply / Return air",
"supply & return air"): the BoQ's everyday "Supply and installation of ..." names no stream, nor does "SUPPLY LINEAR SLOT
DIFFUSER MAKE: AIR MASTER". ⚠️ **It reaches every damper rule reading the air stream, R13 included** (owner "(i) ACCEPT":
H5 replaces R13), so the Derivation line "A row naming supply and return air leaves the damper as read" generates on v33 / v38
/ v47 too, and the two R13 linear grilles "for supply & return air" (BOQ-26-00234 and BOQ-26-00273 "(CHW BOQ) AHU & Low Side"
r571) moved 9,628 / 2,800 -> 4,829 / 880. 00247 r80 (1,813 / 400) and 00103 r41 (1,668 / 400, heading "Supply & return air
diffusers") stay at their pre-ADP-2 figures. The calculator has no row text; fed the panel's damper it agrees.

**ADP-2 H7: A PER-NUMBER PLENUM / MIXING BOX HAS FOUR FIELDS -- AREA, LENGTH, WIDTH, HEIGHT -- AND PRICES BY AREA, ELSE BY ITS
THREE SIDES, ELSE REFUSES (owner 23:13 / 23:18 / 23:19, Q2 / Q3 2026-10-20; HVAC v48).** The four are typed-only boxes
(`numbers.plenum_area_sqm`, `plenum_length_mm`, `plenum_width_mm`, `plenum_height_mm`), shown in the panel and the calculator
under one plain group label, "Area, or all three of Length, Width, Height" (generated from their labels; ADP-3's marker replaces
it); there is no combined "Size (as written)" box on a per-number plenum. With nothing typed they are FILLED from the model's
existing answers -- the model's question is unchanged (stub proof: identical): the sides from the size as written by
`readBoxSides` (the reader key `box_side`), in the order LENGTH x WIDTH x HEIGHT, height last as the stored BoQs write it ("550
x 550 x 400 mm Ht"), a written label winning (L / long / length -> length; W / B / width -> width; H / Ht / high / depth ->
height; "3000 mm Length" -> length 3000); the area from "Area band (as written)" at its LARGEST value ("up to 0.5 sqm -> priced at
0.5 sq.m (the largest value)"). Each field shows the value used with that line. ⚠️ **This is NOT `splitSizePhrase`**, whose axes
are a face's (width, height, depth, "Length" -> depth); `box_side` exists because no older key can say "this side of a box".
(a) An area -> area x the per-sq.m rate, supply and install, NO adder (23:18: "we just use the rate from it"); it wins when the
sides are stated too. (b) Else length + width + height -> ADP-1's formula, + the adder on supply, unchanged. (c) Else refuse,
offering both ways and naming what the nearest one lacks: "mixing box / LP plenum needs an area, or length + width + height -
width and height not stated - price this row by hand" (several conversions that EACH declare `name_missing` refuse together;
a family with one keeps ADP-1's sentence). DISPLAY ONLY for stored rows: the formula is symmetric, so the fill order moves no
figure -- 0 of the 17,914 rows changed figures from H7 (185 wording). No stored plenum carries an area band (0 of 204 stored plenum items).

**ADP-2 B3: THE NECK DROPDOWN OFFERS "OTHER..." (owner 2026-10-19 14:24 "ok"; HVAC v48).** ADP's `panel_controls.neck_mm` is
`dropdown_or_other` (owner FA8's control, already Insulation's and Piping's): the stocked necks (300 / 375 / 450, the square
diffuser only) plus a typed box; a typed unstocked neck takes the next stocked size up with its line ("225 mm -> priced as 300
mm"), above the largest (450) it refuses. A stored neck the catalogue does not stock now opens the field in "Other..." showing the
BoQ's words, at the same laddered price (30 rows, wording only); no figure moved -- the ladder already applied to the model's
value. The Derivation line is keyed to a `square` size reader, so Insulation's and Piping's tabs are unchanged.

**ADP-2 MOVED OUT (owner 2026-10-20 00:24): F-ADP1 (the butterfly-damper warning on spigots) -> ADP-5**, because only the model
can tell whether the heading's damper is priced in the spigot row or separately ("if it is seprate then no warning hsould be
there"); measured: 9 stored spigot items whose heading names a butterfly damper and whose row carries no damper item.
**A6 (the Derivation tab priced through the panel's entry point) -> ADP-4**: the tab has no row unit, so it cannot price a
converted row (VCD 550X300: 7,830 / 1,920 per sq.m on the tab vs 1,292 / 317 per number on the panel). SUPERSEDED by ADP-4b D8:
the tab prices nothing; the calculator is where a row is priced.

**ADP-3a H1: THE "*" IS THE GATE'S OWN CONDITION, BUILT ONCE (owner 2026-10-20; every discipline).** A field carries `required`
(the "*" after its label, `aria-required`, one "* needed to price" note per panel / calculator) exactly when a blank in it
withholds the price: on an item list, the family's / unit block's / single conversion's needs minus a need a default fills on a
BLANK (`absent_as_none`, `number_defaults`) -- a default that fires only on "not mentioned" (Insulation's cladding) still
refuses a blank, so it is starred; on an attribute row, the gate's own sets (not derived, or a blank self-fit bind, or an
unfillable derived one), never a disabled field. Never a second list: a starred blank field on a priced row is 0 over every
stored row. A field in an either-or group carries no "*"; the group heading does.

**ADP-3a H2: SEVERAL WAYS TO PRICE ONE FAMILY ON ONE UNIT ARE ONE GROUP ON SCREEN.** The heading is generated from the fields
(`waysLabel`, the refusal's own helper): "Size (W x H), or Area band", "Area, or all three of Length, Width, Height", "Neck
size, or Outer size" (the square diffuser's outer size is SHOWN as its own field). The group's fields sit together where the
first of them sits (cert C3: a field read between them drew the heading twice). With neither way stated the row refuses
naming the group: "<kind> needs <ways> - neither stated - price this row by hand", every box it names outlined.

**ADP-3a B6: A NO-SKU SENTENCE NAMES ONLY WHAT THE KIND'S PRODUCTS VARY ON.** A fact the products do not carry, or carry with
one shared value the row agrees with, is left out ("No SKU for fire damper: UL listed no, variant UL"); a shared value the row
CONTRADICTS stays (the one access door is 450 x 450, so "No SKU for access door: width 600, height 600"). The same rule on the
attribute path ("... matches these answers.").

**ADP-3a UNIT REFUSALS (owner 13:35).** A kind not stocked in the row's unit, or a unit the catalogue does not know ('Lot',
'Nos/Ro'), refuses as "<kind> is not stocked per <unit> (stocked per <units>) - price this row by hand". The code sentence
supersedes the config's `unit_refusal` on the item-list path; the key stays the fallback where no family is known.

**ADP-3a U3 / U6: EVERY MISSING FIELD IS NAMED, EVERY USED VALUE IS SAID.** "Missing to price: A, B -- fill them to compute a
rate." (panel) / "Fill to price: A, B." (calculator); an item list names every missing need ("could not tell cladding; no pipe
size stated"); the outline is keyed to the field the refusal is about (`refusedFor`), not to the sentence. A value the
pricing landed on says how, under its field: W x H read from Size, the area band at its largest, the neck behind an outer
size, the area multiplied, the sq.ft rate before and after, and on attribute rows the `landed` note (fitted / mapped / worked
out / module fit; a stocked size given as asked is "As given - a stocked size").

**ADP-3a U7: THE CALCULATOR ASKS WHAT THE SERVER WOULD (calculator only; a BoQ row is untouched).** A controller's
`absent_when_value` (circuit wiring included = No) sets each BLANK `absent_dependents` field to None, exactly the server's
`force_absent_dependents`; a stated value is never overwritten. A computed item's quantity (the face plate, `requires_named`)
takes its `extraction_defaults` value once the item is NAMED, shown as a default -- never before.

**ADP-3a U8: EVERY CONTROL IS NAMED BY ITS OWN LABEL.** `<label htmlFor>` with a `useId` prefix per mounted panel; no control
inside a wrapping label (an undo button inside one took the field's name, and a wrapping label made a select's name run on into
its whole option list). Proved in jsdom (`adp3a.dom.test.tsx`: every category's calculator, 0 unnamed).

**ADP-3a DERIVATION LINES, LAST ON EACH TAB.** The unit refusal (every item-list tab); the unstocked combination (only where
the category has a choice attribute -- not Piping); ADP's per-number either-or, titled by the GROUP, never the kinds (they
change between catalogue versions). Old pins read a tab with these set aside (`withoutAdp3aLines`).

**ADP-3b B1: A FACE SIZE IS TWO BOXES, WIDTH AND HEIGHT (owner B1, 2026-10-11 / 2026-10-19; HVAC v49).** `face_w_mm` /
`face_h_mm` are `typed_only` readers with `length_from: size_mm` and `face_side` (width / height) -- their ids are the SKU
attributes, so needs, conversions, the SKU match and pipelines are untouched, and the model is still asked for the size as
written (`size_mm`, unchanged). An empty box is filled from that size by `readFaceSides` with its value-used line ("BoQ says
550X300 -> width 550 mm"); a typed value always wins ("You typed 600 -> width 600 mm"). Text the reader cannot split is read
WHOLE as the width, exactly as the width axis read it before. Two boxes as one way read "Width + Height" (the group and the
refusal: "<kind> needs Width + Height, or Area band - ... - price this row by hand"). A face that gave no side is named by the
size ("Size '1500 mm long' gives no width or height (1500 mm long named as a length - not used)").

**ADP-3b D1: THE FACE IS THE FIRST TWO PARTS (owner 2026-10-20 22:25).** A label (W / wide / width; H / Ht / hgt / high /
height) decides only between the first two parts; a third part never displaces them and is said on the width's line ("450 mm
Height (the third part) - not used as the face"); a part labelled as a length or a depth is named and not used ("600(L) named
as a length - not used").

**ADP-3b D2: A HEIGHT-ONLY KIND SIZED BY ONE WIDTH (owner 2026-10-20 22:25).** Where a family's rule reads the HEIGHT alone (the
per-metre grilles) and the size is ONE part written as a width ("150mm width"), it is the height: "BoQ says 150mm width ->
height 150 mm (the grille's narrow dimension)". An unlabelled single number stays the width (refuses, as before). This moved one
stored row: BOQ-26-00247 "BOQ" r102, refused -> 725 / 132 / 857.

**ADP-3b D3: THE SQUARE DIFFUSER'S OUTER SIZE IS TWO BOXES (owner 2026-10-20 22:25).** "Outer width (mm)" / "Outer height (mm)"
in the "Neck size, or Outer size" group, read wherever the neck is (a `typed_only` reader is otherwise read only where the
family's rule needs it); the refusal names the size as written when the boxes are empty.

**ADP-3b D4: NO DEPTH AXIS (owner 2026-10-20 22:25; HVAC v49).** `numbers.depth_mm`, `match_attrs` depth_mm,
`panel_controls.depth_mm` and its "Add the depth ..." note are retired (read by nothing; cross-talk's depth is the Pricing Input
`crosstalk_assumed_depth_mm`). The catalogue-column definition stays (0 items carry it).

**ADP-3b FIX (2): A PLENUM WITH NOTHING STATED NAMES NEITHER WAY AND OUTLINES EVERY BOX (owner 2026-10-20 21:57).** "mixing box /
LP plenum needs an area, or length + width + height - neither stated - price this row by hand", Area outlined with Length /
Width / Height; with something stated, the nearest way's gaps as before.

**ADP-3b FIX (3): A FIELD ITS CONTROLLER DECLARES ABSENT CARRIES NO "*" (owner 2026-10-20 21:57).** While `circuit_wire_included`
= No (its `absent_when_value`), the six circuit-wire fields (`absent_dependents`) are not marked needed -- on the panel and the
calculator alike. Display only: the gate is unchanged.

**ADP-3c: A TWO-PART SIZE ON A WIDTH + HEIGHT ITEM IS THE FACE, WHATEVER ITS PARTS ARE CALLED (owner 2026-10-21 01:31 /
01:55; no asset).** Where a block reads BOTH `face_side` readers (width and height) of the same size, a size of EXACTLY two
readable parts fills both boxes: a width or height label decides that side and the other part takes the other side (L /
length / long / D / deep / depth no longer mean "not used" there -- "BoQ says 600(L)X150mm width -> height 600 mm (the other
part of a two-part size)"); with no width / height label, or both parts labelled the same side (owner (2)), first = width,
second = height ("the first / second part of a two-part size"). D1's "named and not used" still holds for three-part sizes
and for single-side readers; D2, the plenum, one-part sizes and inches / lists / ranges are unchanged. Order matters on the
face-matched kinds (cross-talk, access door, square diffuser outer); calculator = panel. ADP Derivation line LAST. An EMPTY
row unit is NOT priced per number on the page (`row.unit ?? ""` -> "set the unit" on a multi-unit kind); the replay
harnesses pass null -- an open finding (ADP-3c plan entry), not a rule.

**ADP-4a D1: EVERY ADP DERIVATION LINE ENDS WITH ITS REASON (owner 2026-10-21 14:41; HVAC v50).** Each line's detail ends
" -- why: <reason>": a ruling the owner gave, quoted as one sentence with its date, from `DERIVATION_RULINGS` in
`itemListRuleOrder.ts`, keyed by the catalogue's ITEM KIND (`hvac_adp_item`) and the line key -- never written from what the
code does; a line (or a fact inside a merged line) with no ruling says "reason not recorded". Insulation and Piping carry
no reasons. A new ADP line must get a key and either a ruling or "reason not recorded".

**ADP-4a D2 / D3: ONE LINE PER RULE ON ADP's TAB (owner 2026-10-21).** Merged: the damper / defaults lines into one (the
air stream's rule inside it); the five fitting lines and the neck "Other..." line into "Fitting the stated diameter, neck
size, torque, panel ratio or plenum thickness to the catalogue" (each value's stocked list named); the boxes / face /
two-part lines into "The sizes are typed in their own boxes, else read from the size as written"; line 5 (unit not
offered) into the unit-refusal line. Lines for rules the config always ran are generated (the conversions, cross-talk,
'1:N', gauge, square feet, m / cm), each with a positive and a negative reachability case. Generic fixes on all three
tabs: full lists (never "and N more"), "amber" derived cells, line 30's units / factor / rounding. Insulation and Piping
change ONLY those lines (U6: Insulation 23 / 24 / 39 / 40 / 42, Piping 13 / 17).

**ADP-4a AC2: NO INTERNAL TEXT ON ADP's PANEL OR CALCULATOR (plain item wording = a category declaring shared
`default_pipelines`, i.e. ADP).** The working drops "item supply:" leads, ROUNDUP (folded into its line as "rounded up to
the rupee"), H-codes / R-tags, "(amount) / (factor) / (rate)", "10^6" (written 1,000,000), "sum components", "SQM row";
labels drop "(as written)" (a multi-source reader is named by its reader: "Plenum thickness (mm)"); "none of these" /
"grille, type not stated" show as "Not in the catalogue" / "Grille (type not stated)" -- display only, the value is
unchanged. The air stream offers no "None"; a stored "None" shows the empty choice worded "not stated" (U5) -- ONLY on a
field whose None no ruled default maps (the air stream); UL / damper / insulated keep their display.

**ADP-4a AC3: A FACT STATED ON A FIELD IS NOT REPEATED IN THE WORKING (owner D5, 2026-10-21; ADP and Insulation, an
Insulation block the same wherever it sits).** `withoutRestatements` rebuilds each restating working line EXACTLY from the
record it was written from (a default, the family's decider, an override, an alias, a reader's line, a ladder hop) and
drops it ONLY when the field (or heading) stating it is on screen; a fact with no field stays in the working. Scope: a
category with `defaults` / `number_defaults`; Piping's own working is untouched byte for byte. Reachability pins read the
field's note for a reader's words (F-2 holds through the note, built from the same pricer result).

**ADP-4a AC4: DIAMETER, TORQUE, PANEL RATIO, PLENUM THICKNESS AND SLOT COUNT ARE "DROPDOWN OR OTHER..." (owner D6; HVAC v50).**
`panel_controls` + one `panel_notes` entry each -- nothing `build_items_spec` reads (the model's request is byte-identical on
v49 and v50: ADP dcbe3a2e..., Insulation c335f2b8..., Piping 757f2ba4...). The parity fixture's ADP part is v50: 0 ADP
sweep divergences (asserted with its count); the corpus keeps the 3 accepted C rows and 7 rows of cause E
(`E_outer_size_quote`, the quoted outer size, pre-existing since v49) awaiting a fix (owner 2026-10-21 "List the 7, fix later").
Fixed in ADP-4b (below): the corpus keeps the 3 accepted C rows only.

**ADP-4b D8: THE DERIVATION TAB IS THE RULES LISTING -- NO SECOND PRICING PATH ON IT (owner 2026-10-21 14:41 / 14:49; every
discipline and category).** "the calculator already serves the same function. so the derivation tab just becomes the rules
listing." The tab shows `itemListRuleOrder`'s "How a row is priced" where the category has one; otherwise ONE line
(`derivationNoticeLine`): "This category's rules are not listed yet. To see how a row is priced, open <pricing page> ->
Calculator." (the page from `CALCULATOR_WORKBOOKS` + `PRICING_WORKBOOKS`, passed in by the page -- the panel imports
`RateMasterDerivation.tsx` for `derivedQtyValue`, so that file must never import the calculator), and on a Pricing Inputs
category the owner's line about shared numbers (PA1-R). The extraction "Rules" card (`config.rules`, the AI's guidance) stays
where the config carries rules; its "No rules configured" empty state is not drawn beside the line. ⚠️ **No attribute
box, figure, pipeline step card or inline parameter edit may return to this tab**: the retired grid ran `runAllPipelines`
with no row unit and showed figures the panel did not (ADP-R4 R4: 7685 / 1600 for a per-number square diffuser the panel
prices 1972 / 576) -- a figure is seen in the calculator, which prices through the panel's own entry point. A category's
retrofit builds its rules list; until then it shows the line.

**ADP-4b D9: THE PIPELINES TAB IS REMOVED; A CONFIG'S STRUCTURE CHANGES ONLY BY A NEW ASSET VERSION (owner 2026-10-21 13:26,
option A; every category).** "whatever needs to be edited from there becomes a part of the pricing input sheet or individual
category catalogs." Business numbers live in Pricing Inputs, dropdown values in the catalogue, and attribute definitions,
steps, conditions, bands and goldens change only through a minted asset (developer-only). The editor-only helpers went with it
(`cloneConfig`, `evaluateGoldens`, `goldenDeltas`, `referencedAttrIds`, `blankAttributeDefinition`, `blankPipeline`); the
goldens stay config DATA for the mint gate, the loader and the exporter. **ADP-5a (owner D9: "kept one slice, then
removed"): `update_rate_config` and `update_rate_config_param` are REMOVED**, with the frontend helpers only they served
(`rateMasterEdit.matchedConditionIndex` / `isEditableParam`). The validator they wrapped (`config_validation._validate_config`,
`validate_delegated_sections`) keeps one product caller, the import loader (`loader.py`), and is tested directly; the
re-import block in `rate_master.py` stays for the tests that reach it through the api module. Rate Master write endpoints
are now four: `update_rate_master_item`, `create_rate_master_item`, `deactivate_rate_master_item`, `apply_rate_master_csv`.

**ADP-5a: A SPIGOT WITH A BUTTERFLY DAMPER IS ONE "BUTTERFLY DAMPER WITH SPIGOT", AT THE SPIGOT'S DIAMETER (owner 2026-10-22
10:43-10:49: "the model correctly returned spigot and butterfly damper...so these cases should be matched with spigot with
butterfly damper"; "Spigot Smaper is spigot with butterfly damper"; "only the dia of the spigot matters"; the SKU's 0 install
"is ok").** Config key `list_spec.pricing.family_merge` (SCOPE-5a-1; shape check `config_validation._validate_family_merge`):
an item of `family` prices as ONE item of `into` when the row also carries an item of a family in `absorbs` (that item is the
same thing and is DROPPED -- its own answers, its size included, are not read) or when the row's text, a heading or the note
of the heading directly above names one of `words` at a word start; `at` is the number kept (the spigot's diameter, then the
standard ladder: the stated size, else the next stocked size up, refusing above the largest). ADP v51: spigot -> butterfly
damper, absorbs butterfly damper, words "butterfly damper" / "spigot damper" / "spicot damper". `applyFamilyMerge` runs in the
panel helper RIGHT AFTER the items are assembled, so the absorbed item leaves the EDIT STATE too (a block's position is its
edit index on the panel), and the calculator gets the same one item from the same two. It applies whoever chose the family
(model or pricer). The item says "spigot with butterfly damper named -> priced as one Butterfly Damper With Spigot, <size>
mm". A spigot with no damper named stays a spigot. 93 stored rows moved (28 with both items, 9 under a butterfly heading, 56
"spigot / spicot damper"), e.g. BOQ-26-00341 r103 1,311 -> 1,015.

**ADP-5a: A CURVED GRILLE TAKES A DAMPER UNLESS THE BoQ SAYS WITHOUT (owner 2026-10-20 12:51: "curved grills are supply
only..so they should price with damper only"; "always with damper unless the row says 'without'").** `defaults.damper` is
per family (`by_family`: curved grille "with", the other five damper families "without") with the curved grille's own line
(`rule_by_family`, SCOPE-5a-2: a family named there says that line; every other family keeps `rule` word for word); curved
grille is out of the return / exhaust / fresh `derive_when_none` rules. A stated "without" (the model's answer, which reads a
heading's "without") wins. 5 stored rows moved (6,390 -> 13,530 x4; 576 -> 1,218).

**ADP-5a: "SUPPLY CUM RETURN AIR" AND "SA / RA" NAME BOTH AIR STREAMS; THE NOTE OF THE HEADING DIRECTLY ABOVE COUNTS (owner
2026-10-22 10:49 item 3; HN-2 / HN-3).** `airStreamsNamed` reads "cum" among the joining words and "SA / RA" (capitals) as both
streams -- in code; the model's question is unchanged. The panel's row context carries `headingNotes` -- the notes of the
heading DIRECTLY above the row (`rateSuggestionModel.rowHeadingNotes`) -- read ONLY by the both-streams check and
`family_merge`'s words; every other text rule reads what it always read. A farther heading's note (a section-wide
specification) is not read (HN-3: on BOQ-26-00341 it would have moved six undeclared rows). 4 stored rows moved
(12,428 -> 5,709).

**ADP-5a CERT-C5 / C5c: THE PAGE BUILDS A HEADING'S NOTES FROM ITS COMMITTED ROWS (owner 2026-10-22).** The page's rows carry
NO `attached_notes` field: an attached note reaches the page as its OWN committed row, `effective_classification` "note"
(`NOTE_CLASSIFICATION` = `review_screen._NOTE_CLS`), whose effective parent is the heading. `rowHeadingNotes` builds the list as
`commit_pipeline._derive_attached_notes` does: the heading's `append_notes_raw` values, its `row_notes`, then its note rows in
row order, each trimmed, blanks dropped (= the BOQ Nodes tree). The replay rig uses the SAME function on the page rows
`ac5_dump.py` exports (`ac5_page_rows.json`), so the replay sees what the page sees; the dump keeps the payload's view
(`extraction._note_block` on the stored `attached_notes`) as `payloadHeadingNotes`, REFERENCE ONLY, and both harnesses REPORT
the comparison (`hn_differ_<label>.txt`), never stop. At ADP-5a: equal on 17,680 / 17,914 rows, differ on 234 -- all on 17
sheets whose stored `attached_notes` blob is stale (finding F-1, below); no stored row prices differently under either source.
The owner's standing view: the payload structure is the standard and the panel should see what the model sees -- a follow-up
slice moves the panel onto the server's payload builder. **F1-a (owner O3, 2026-10-22):** the row's OWN notes are built the
same way -- `rowOwnNotes(row, rows)`: its `row_notes` (as before), then its own child note rows in row order, trimmed; the
`attached_notes` field it used to read is never on the page and is no longer read. Screen only; neither payload changes. The
rig builds `ownNotes` with it too and REPORTS the comparison with the dump's saved-copy view (`on_differ_<label>.txt`; 35
rows at F1-a); the replay stayed `e45102ef` / `e4fe5588`.

**F-1 CLOSED FOR THE PRICING PAYLOAD (F1-a, 2026-10-22; owner 18:21 / 18:25 / 18:27, O1, V2).** The pricing payload
(`extraction._ai_item`, and the deterministic readers `row_own_text_fragments` / `point_type_of`) reads a node's attached
notes ONLY from `derived_attached_notes`, which `context_builder.build_sheet_context` builds per row and per ancestor from the
nodes it already loads by the COMMIT'S OWN rule (`commit_pipeline._derive_attached_notes`, imported, never re-implemented):
the node's child nodes of row_class "note", in sort_order. Where the saved copy is right -- every commit since the derive
reached production (2026-08-11 05:22 IST) -- the payload is byte-identical by construction; only where it is stale (165
sheets, all committed before then; the cause was the pre-derive pass 3 copying the review row's own carried copy, which a
re-commit could carry forward) does it change. The EA-7 tiers are untouched (the lean tier still carries no attached notes).
Proven over all 899 committed sheets / 73,158 rows: exactly the 6,429 rows with a stale node at distance 0-2 differ, only in
attached-note text inside the full tier; 0 rows on the 734 sheets whose saved copy is right; the classifier's input
byte-identical everywhere. A Suggest run that meets a stale saved copy writes ONE `frappe.logger("boq_rate_extraction")`
warning line per sheet (heading nodes and counts, never the text; no DB write). Nothing stored is rewritten (D5).
- **The classifier still reads the saved copy (O1, 18:28 / 18:32).** Its rules feed, voter payload and `_notes_text` are
  unchanged; moving it is a separate, measured decision (F1-R Q5: 7,313 inputs / 922 rule verdicts would move on a re-run).
- **THE STAND-IN ADAPTER (owner V2, 2026-10-22) and its blind spot.** The commit writes a node's description as
  `description or sl_no_value or "(untitled)"` (`commit_pipeline._build_node_pass1`) but derived the saved copy from the
  REVIEW description, where an empty one contributes "". So `context_builder._commit_note_text` hands the derive "" for a
  note node whose text is exactly "(untitled)" or its own code -- pinned to the commit's expression by
  `test_f1a_derived_notes`. **Blind spot:** a note whose REAL description equals its own sl_no_value is indistinguishable
  from the stand-in and contributes "" too -- 0 such note rows across all 899 sheets at F1-a (all 178 matching nodes are
  stand-ins: 153 code, 25 "(untitled)").
- **O2 -- DEFERRED, the rule recorded in the owner's words (18:31):** "an empty-description note row contributes only text
  from the captured columns (description parts, appended notes, row notes), never a fallback, a row number or
  '(untitled)'." Until it is built, an empty-description note contributes exactly what it did before F1-a (nothing to the
  payload); the PAGE still shows the stand-in text, so page and payload differ on those rows only (F1-a: 3 stored rows'
  heading notes, BOQ-26-00292 r58-60; 9 rows' own notes).
- **O4 -- OPEN: six "pass-3 absent" sheets** (BOQ-26-00106 ELECTRICAL BOQ, 00173 FAPA, 00181 FAPA, 00221 BOQ 2025-GF and
  BOQ 2025- (Basement), 00260 Electrical BOQ): no node carries any pass-3 JSON field (no `attached_notes`, no
  `description_parts_raw`) although the review rows do; 4 were committed after the derive deployed, which today's
  reconciliation would have refused. Cause unknown read-only; a separate read-only look, then the owner's call. The payload
  already reads their tree.

**ADP-5b: ADP's "none of these" refusal NAMES THE ITEM AS WRITTEN (owner R1, 2026-10-22 10:49; HVAC v52).** ADP asks a text
answer `item_as_written` ("Item as written", asked last; its note asks for the BoQ's own shortest continuous words, and only
when the family is "none of these") and `list_spec.pricing.no_sku_named_by: "item_as_written"` -- the Insulation mechanism
(12d-1b T5), used with NO code change: ADP declares none of the keys the pricer's other `no_sku_named_by` readers need
(`unstocked_materials`, `family_when_none`, `material_text`, `choice_text`, a PUF or fiberglass family), so the answer only
ever reaches `namedMaterialRefusal`: "No SKU in the catalogue for Hit & Miss Damper - price this row by hand". The pricing
never reads it, no panel box shows it, and an answer without it keeps the R18 sentence (pinned: `adp5b.test.ts`,
`test_adp5b_question.py`).

**ADP-5b: A CLADDING NAMED "WHERE REQUIRED" STILL APPLIES (owner R2, 2026-10-22 10:49; HVAC v52).** The Insulation `cladding`
note's conditional sentence reads: "A cladding a heading names with 'where required', 'if required', 'as required' or 'as
directed' still applies to every row under that heading: answer it. Only a condition that names WHERE the item is (pipes
exposed to sun or atmosphere, outdoor, exposed areas) limits the cladding to rows that meet that condition." **Piping asks it
too:** Piping's question carries the Insulation question whole as its delegated section (12e-3a, owner D-2 "no second copy"),
so an Insulation note change ALWAYS changes the Piping items spec, only inside that section (owner, ADP-5b STOP 1 option 1).
A stub proof for an Insulation question change must expect the Piping sha to move.

**ADP-5b: THE MODEL-FACING DAMPER DEFAULT SAYS "without (curved grille: with)" (owner R5, HVAC v52)** -- the ADP-5a per-family
default in the words the model reads; figure-neutral.

**ADP-5b PAID RE-READ (2026-10-23): a question change MOVES ANSWERS IT DID NOT TARGET.** 185 rows on 34 sheets re-read
(47 calls): the targets landed (00087 r28 / r29 price with Aluminium Foil, 712 / 581; 19 of 25 "none of these" rows name their
item), but on payloads identical to the stored answers' the model also moved 8 rows (a spigot to "none of these", two
"Z TYPE BAFFLE" rows to actuator, two louver dampers to VCD at 9,750, a transfer duct to cross-talk, an Insulation control
Acoustic -> Thermal, a Piping probe's cladding left out) and 2 F1 rows unexplained by their note change. Row list, payloads
and both replies: the plan doc's ADP-5b entry and the Desktop `2026-10-23_ADP-5b_Rows.xlsx`. Rows NOT selected kept their
stored answers byte-for-byte (34 / 34 sheets).

**ADP-5c: WORK ON EXISTING ITEMS -- REMOVAL x1, REMOVAL AND REFIXING x2 (owner 2026-10-23 12:07 / 12:08; HVAC v53).**
`list_spec.pricing.existing_work` (ADP only for now): a list of entries `{words, install_times, line, rule}`, tried IN ORDER;
the first entry with a phrase at a word start in the row's OWN text (description + own notes -- never a heading, owner Q1 (b))
wins. The SKU is matched the normal way (family + size ladder; a no-size cross-talk takes the 300 x 300 default below); a row
with no SKU match refuses as before. Then step (6c) of `priceOneItem` sets supply 0 and install = the matched install x
`install_times`, with the plain working line "removal and refixing of existing -> supply 0, install 2 x 288 = 576 (the row's
own text says 'Refixing of Existing')". Phrases live in config, never in code: x2 "refixing (of) existing", "re-fixing (of)
existing", "shifting (of) existing" (listed first, so "Removing and Refixing of Existing" reads as x2); x1 "removing (of)
existing", "removal (of) existing". A bare "removing" never matches ("removable core" is on 36 priced rows). The calculator
has no row text, so the rule never fires there. Validator: `_validate_existing_work` (a phrase in two entries is refused).
**OPEN (owner Q1 (b), 2026-10-23): the phrases on the PARENT heading.** The ruling said "the row's own text and its parent
heading"; `priceOneItem` sees the parent heading only inside the joined `rowText`, so passing it needs one optional argument
from `pricingSheetHelper.ts` -- deferred. 0 of the 11 stored matches come from a heading.

**ADP-5c: A CROSS-TALK SILENCER WITH NO SIZE PRICES AS 300 x 300 (owner 2026-10-23 10:14 / 12:08; HVAC v53).**
`number_defaults.face_w_mm` / `face_h_mm` = 300 for family `cross-talk` (the ADP-1 mechanism, no code): 836 / 288 / 1,124,
marked as assumed; a stated size always wins; a removal row with no size takes it too (then existing_work applies). The
families list keeps every other per-number family's refusal ("no width and height stated") unchanged. This SUPERSEDES the
earlier "option 3 now, option 4 later" record of the same day.

**ADP-5c: THE ADP QUESTION (owner 2026-10-23 10:46; HVAC v53).** The family note gains, word for word: "A row that buys
something returns at least one item: an item outside the list is 'none of these' with 'Item as written' -- never an empty
list." (C3); in ALTERNATIVE NAMES "a spigot damper is 'spigot' (code prices it as the Butterfly Damper With Spigot); a
multi-blade louver damper is 'VCD'. A Z-piece, a Z type baffle, a Z baffle or a cross talk silencer is 'cross-talk' (owner
2026-10-23), also under a heading that names another family (a Z type baffle under an ACTUATORS heading is 'cross-talk')."
(C4 / C1 / C5); and after "both items are returned." "A PLENUM'S ACCESSORIES ARE PART OF IT (owner 2026-10-23): where the row's
item is a 'double-skin plenum' or a 'mixing box / LP plenum' itself, an access door or any other accessory the row names with
it (hangers, cut-outs, openings) is not a second item -- return the plenum alone; its rate includes them." (C6; a canvas
connection is NOT an accessory and stays its own item -- the sentence does not name it).

**ADP-5c: VCD ALUMINIUM (owner 2026-10-23 10:21 / 10:23 / 12:03; HVAC v53).** One SKU, "Volume control Damper (VCD)" /
"Aluminium", SQM, cost_supply 5,940 TYPED (= GI Rectangular's 5,400 x 1.10, not a formula or a link), install 1,200, markups
0.45 / 0.6: 8,613 + 1,920 = 10,533 per sq.m; every other field from rmi-4f4585c07dd2. `spec_reader`'s VCD rule reads the detail
"Aluminium" to variant "aluminium" (attributes are READ, never hand-typed). The variant (values, `values_by_family.VCD`, the
catalogue values) gains "aluminium"; the note: "A VCD is 'aluminium' ONLY where the row or its headings say the damper is
aluminium (aluminium, aluminum, Al.) (owner 2026-10-23); a VCD that does not say aluminium is answered as before and takes the
default. A motorised aluminium VCD is 'motorised'." (D8 (a)). Every dropdown that offers the variant is driven by the SKUs or
the config -- no code. Aluminium hit & miss dampers stay named refusals (D10).

**ADP-5c: A COATING IS NEVER A CLADDING, AND IT IS SHOWN (owner C7, 2026-10-23 10:51; HVAC v53).** The Insulation `cladding`
note's coating sentence reads: "A paint or coating ('polyshield coating', 'fire retardant coating', 'protective coating', a UV
coating, a lacquer) is not a cladding and never changes the price (owner 2026-10-23): where it is the only covering the text
names, with no glass cloth, answer 'None' -- never 'Glass Cloth with paint' -- and leave it out of 'Cladding as written'. A
cladding named beside it (an aluminium sheet, a foil) is answered as that cladding. Where the coating IS sandwiched with or
applied over glass cloth, it is the paint of 'Glass Cloth with paint': copy the words up to and including the glass cloth into
'Cladding as written'." The model copies the coating's own words into the text answer `coating_as_written` (asked last);
`panel_readonly` shows it and a `read_notes` rule (every Insulation family, the whole text) adds the line "Coating (as in BoQ):
<text>. Coating price is not included - adjust the price if appropriate." -- the pipe-class mechanism, by config. Piping's
insulation section is priced with the Insulation config, so the line reaches it. Known: a COMPOSED row (two layers) shows the
line once per layer (the existing `read_notes` mechanism). A coating sandwiched with glass cloth is the glass-cloth cladding
(BOQ-26-00086 "High side": "sandwiched with 10 Mil Class E Glass Cloth" -> Glass Cloth with paint, owner Q2 (a)).

**ADP-5c BROAD RE-READ (2026-10-23, HVAC v53): 453 rows on 54 sheets, 81 calls.** EXPECTED 375 / NEUTRAL 50 / QUESTION-EFFECT 22
/ UNEXPLAINED 6; rows NOT selected kept their stored answers byte-for-byte (54 / 54). **OPEN for the owner:** BOQ-26-00087 r28 /
r29 now read "aluminum cladding / reinforced foil facing" as 24G Aluminium with Glass Cloth and refuse (were Aluminium Foil,
712 / 581) -- the v53 note moved a 0.4-confidence answer; 00302 r53's canvas connection is dropped as a plenum "accessory"
(C6 reached it, against the canvas ruling); 00231 r214-216 motorised VCDs no longer return their control panel / actuator as
items and now price. Rows, payloads and both replies: the plan doc's ADP-5c entry and the Desktop `2026-10-23_ADP-5c_Rows.xlsx`.
**RESOLVED in ADP-5d (HVAC v54):** 00087 r28 / r29 712 / 581, 00302 r53 4,514, 00231 / 00243 r214-216 the motorised VCD alone
with the "not included" line.

**ADP-5d: THE DAMPER A ROW'S AIR STREAM CANNOT DECIDE (owner R6b 2026-10-23 23:24; ring fence Q1 (B) 2026-10-24; HVAC v54).**
`list_spec.pricing.stream_heading_default` ({attr, streams_attr, families, words, line, rule}, ADP only). A MODEL damper answer
that differs from the family's ruled default (`defaults.damper.by_family`) is set aside for that default, recorded as an
override, so the field shows the value priced with the line "heading names supply and return air, this row names neither ->
damper as default (without)". It applies ONLY when all of these hold:
- the row's OWN text (description + own notes) names neither supply nor return air (`airStreamsNamed`) and no damper word;
- the heading DIRECTLY above (HN-3: the last heading + its notes) names both streams;
- that heading's damper sentences name no sentence with BOTH streams and at least one with exactly one. A heading naming no
  damper qualifies; "supply & return air grilles with vcd" and "damper should be operable" do not.

A grandparent naming both streams never counts. A pricer's pick and a "not mentioned" answer are untouched, and the
calculator never fires it. Movers: 00066 r638 and 00148 6.HVAC r65 / r70 -> 5,709; 00073 r15 -> 6,195.

**ADP-5d: A RETURN AIR BAFFLE IS A Z-PIECE PLUS ONE GRILLE (owner R4 2026-10-23 23:28 / 23:29; Q3; HVAC v54).** The question
answers 'cross-talk'. `list_spec.pricing.companion_items` ({families, words, unit_class, item, line, rule}) then adds, where
the row's OWN text names "return air baffle", one linear grille (without damper, return, 300 x 300), priced through
`priceOneItem` on the `count` path (sq.m rate x W x H = 435 + 80 = 515) and added to the item's supply and install, one per
row unit. That gives 2,320 + 435 / 800 + 80 = 3,635 per sq.m (the owner accepted 3,635 over 3,634: each half is rounded up), or
per number 1,124 + 515. A companion that does not price leaves a line saying so.

**ADP-5d: LINES DRAWN FROM THE ROW'S TEXT (owner R9 / R13; Q4; HVAC v54).** `list_spec.pricing.text_notes` ({families,
from_text "headings" | "own_and_headings", pattern, unit_classes?, when {attr, equals}?, line, rule}) adds a working line;
display only. It is deliberately NOT inside `read_notes`, whose every entry the Rate Master Derivation tab turns into a line.
- R9: a VCD with variant 'motorised' under a heading naming a control panel gets "control panel, actuator and cabling named
  in the heading: not included - add by hand". Reach is tight: the heading must name a control panel, which today means
  00231 / 00243 r214-216.
- R13: a square diffuser on an AREA row whose texts do not settle the shape (no shape word, or round and square both) gets
  "shape not stated (or round/square offered): priced as square diffuser - change if round". The question answers 'square
  diffuser' there (R13). A per-number row never gets it.

**ADP-5d: THE FLOOR GRILLE'S 300 x 300 (owner R21 2026-10-23 23:43; Q5 (b); HVAC v54).** `number_defaults.face_w_mm` /
`face_h_mm` families gain 'floor grille', with `rule_by_family` (new, the `defaults` precedent): "size not stated: priced at
300 x 300 - change if different". The cross-talk rows keep their own line byte for byte. 00315 / 00215 PAC WORKS r42 -> 1,824.

**ADP-5d: THE WORDING (owner R1 / R2 / R4 / R9 / R12 / R13 / R17-R19 / R21; Q7; HVAC v54).** The exact old -> new texts are in
`test_adp5d_question.py` and the plan doc.
- ADP family note: a canvas connection is NOT a plenum accessory (its own item); a return air baffle is 'cross-talk'; a
  motorised VCD's heading control panel / actuator / cabling are not items; on a per-sq.m row an unsettled diffuser shape is
  'square diffuser'; a double deflection grille is 'linear grille' (a curved grille stays curved); a grille damper is
  'collar damper'; a floor tile / rigid floor / rigid tile grille is 'floor grille'; a discrete grille is 'grille, type not
  stated'; a size-only row buys its heading's item.
- Insulation cladding note: a FOIL facing is 'Aluminium Foil', never glass cloth, and aluminium cladding / foil facing
  offered as alternatives is 'Aluminium Foil' (R2). "Exposed insulation material with <cladding>" describes the insulation's
  own face, not a place, and Al Foil / GC cloth is 'Aluminium Foil' (R12). Piping's insulation section moves with it.
- R22 needs no wording: chilled water = MS and refrigerant = Copper already live in the Piping pipe_type note. R23 needs none
  either: the stocked alternative is already priced (12e-6 R1).

**ADP-5d OPEN: THE TREE DEFECT (owner Q2 (a) / Q9 (a)).** Sub-headings committed as NOTE rows under one sheet-level parent give
the payload a flat list of every sub-heading. The model cannot place the row:
- 00140 "HVAC Lowside Works " r542-546 (GI class B drain) and r550 (CPVC drain), under r421 "Chilled Water Cassette Unit";
- 00247 "BOQ" r78, under row 8 "HVAC SYSTEM".

They stay refusals until a separate tree slice. 00140 PAC Works r68 and 00231 r211 keep their stored ruled answers (2,056 /
10,533; their B4 re-sends flipped 1 in 3).

**ADP-5a: "A x B-C depth" IS THREE BOX SIDES (owner 2026-10-22 10:49 item 6).** `readBoxSides` splits a two-part size whose
second part is "B-C" followed by a height label ("1200x150-300 depth", "600x600-300 depth") into length A, width B, height C.
A plenum does NOT borrow its diffuser's face size (R6, owner 2026-10-19 23:13). 2 stored rows price (2,306 / 2,787 supply).
The dead top-level `depth_mm` catalogue column definition is gone from v51 (declared `attr:hvac_adp:depth_mm`; not
model-facing; `spec_reader`'s LP-plenum branch still writes the key for an "A X B X C" detail -- inert, 0 of 93 SKUs).

**ADP-4b D7: THE ADP DATA VIEWER SHOWS WHAT DOWNLOADS (owner 2026-10-21 14:41).** On a spec-driven grid (`attributes_from_spec`)
the default columns are the download's (`csv_exporter.build_category_rows`): item id, discipline, category, [kind], brand,
unit, the text pair, the rates, the two formula columns -- in that order, each header a plain label with the file's column
id beneath (`rateMasterGridColumns.gridColumnKeys` / `fileColumnId`); the admin actions column stays first. "Show spec
details" (off by default) adds the spec verdict and the "read from spec" columns after the text pair and the source sheet /
row before the formulas. A "read from spec" column no item fills is not shown (display only; the definition stays -- it is
part of the model's question). The Category cells show the display name (owner 2026-10-21, N-7), the file the id. This
supersedes the slice-1c U3 order (the text pair first) on that grid; Insulation and Piping are unchanged.

**ADP-4b FIXB-1: A UNIT A FAMILY IS NOT OFFERED IN IS NEITHER PRICED NOR STOCKED (owner 2026-10-21; fix (b) + AC5 "same rule
everywhere").** Where a family declares `units_not_offered` for a class it reaches only by a CONVERSION, the conversion does
not run and the row refuses "<family> is not stocked per <unit> (stocked per <units>)" -- `priceOneItem`, `stockedUnitsWords`
and every Derivation line that lists conversions read the same rule. This knowingly reverses the 12c-S S10 reading ("a row
that arrives in a hidden unit still prices") FOR THE DOUBLE-SKIN PLENUM ONLY -- its per-number price ignored depth (1723 / 231
at every depth); 0 stored rows. S10 stands for every other family: a unit a family prices ITSELF (`units`) and hides from the
picker still prices (pinned "S10 kept").

**ADP-4b fix (a): A RULED DEFAULT THE ROW'S UNIT REFUSES FILLS NOTHING, SO ITS FIELD CARRIES THE "*" (owner 2026-10-21).**
`itemFieldDefs` exempts a default-filled need from the "*" unless `refuse_on_unit_class` refuses that very default on the
family and unit -- the per-sq.m slot diffuser's Damper (blank -> "without" -> refused). The "*" stays a per-family-and-unit
marker: it shows on every per-sq.m slot diffuser, whatever its value (owner U5-R, 15 stored items).

**ADP-4b AC6 / AC7: ONE WORDING FOR THE BOX FORMULA; A SET-ASIDE OUTER SIZE IS QUOTED AS READ.** The box surface reads
"2 x (L x W + W x H + L x H)" on the Derivation line, its reason and the working (`plainBoxSurface`, display only -- the
config's rule and step text are unchanged; the fields are Length / Width / Height, owner 2026-10-19 23:19). A square
diffuser's outer size that matched no SKU is quoted by the sides read ("outer size 450 x 450 could not be used ..."), the
same from the BoQ's words and the typed boxes (owner "Both quote the read sides"); a size that gave no sides keeps its words.

**A DEFAULT IS NAMED AS THE DEFAULT, SAID ONCE, BY ITS FIELD'S LABEL (owner G1 / G2 / G3, 2026-10-12 "yes"; slice
12e-4b).** G1: a number nobody stated (the ruled default) heads its field note "Default 9 mm -> priced as 13 mm
(the smallest size)" (12e-4d AC3: below the smallest stocked size the field's line and the working both say "(the
smallest size)", between two sizes both "(next size up)"), in the calculator and on a BoQ row alike; a value the BoQ stated keeps "BoQ says", one the pricer
typed "You typed". G2: the pricer writes a default as "<field> not mentioned -> <value> (<rule>)" and the rule is
usually that same statement, so `plainEnglish.onceOnly` keeps only what the rule ADDS ("thickness not mentioned ->
9 mm, then the ladder"; "damper not mentioned -> without"; "cladding not mentioned -> No (without cladding)"). G3:
at the START of such a line a field id with no underscore is known to be the field and reads as its label
("insulation material not mentioned -> ...", "UL listed not mentioned -> no (non-UL)"); anywhere else such an id
cannot be told from a word and is left. All three are at the view boundary: the pure pricer's working is unchanged.

**THE SECTION DECLARATION IS CHECKED IN TWO HALVES, AND THE CROSS-CATEGORY HALF RUNS AT EVERY WRITE (12e-3a, owner
2026-10-11: "Add loader.py to scope"; the config editor's save also runs it).** `_validate_list_sections` (inside
`_validate_config`, so import AND editor) checks the shape: closed key lists, exactly one own section, a two-value
toggle the pricing does not read, `absent.value` the value that does NOT open the section, `mirror.from` one of the
config's number readers. `validate_delegated_sections(configs, items)` checks what one config cannot know: the
category exists in the discipline, is an item-list config with pricing rules, is not the owner and does not keep its
family in the owner's family attribute; every family offered is priceable in the section's unit class THERE and has
an active SKU there; `mirror.to` is one of ITS number readers. It is called ONCE by `loader._load_multi` over the
payload's configs and items BEFORE the first write, by the single-config load path (`load_rate_master` with a
singular `category_config`; owner F9 "fix", 12e-3c) with the same arguments, and (until ADP-5a removed it) by `update_rate_config` before
`doc.save` -- EVERY config load path runs it; both read whatever
stays active outside the write from the database, so a write is checked against the catalogue AS IT WILL STAND and an
edit to the DELEGATED category that would break another config's section is refused on its own save. The pure half is
`delegated_section_problems`. ⚠️ The check does not decide WHICH families a section should offer: "Cladding Only" is
priced and stocked per metre and would pass; it is absent from Piping's section because the owner ruled the two
families.

**A TYPED FIELD'S NOTE IS GENERATED FROM WHAT THE PRICING READS, NOT WRITTEN PER FAMILY (owner S3/S4/S5,
2026-10-06).** A `panel_notes` entry may be a LIST OF CLAUSES, each conditioned on a fact about the block
being drawn — `when_reads` (that SKU attribute is among the family's needs for this unit class) and
`when_stocked` (the field has rungs to choose between). **The WORDING stays in config; only the CONDITION
is code**, so no attribute English lives in the frontend. A plain string is still a note and is
byte-identical, which is what keeps every frozen asset valid. This exists because a shared note lies
family by family: the ADP size note invited "plus depth where the BoQ gives one" on `double-skin plenum`,
whose pricing reads W and H and DISCARDS the depth, and the Insulation thickness note promised automatic
layering to `Cladding Only`, which stocks no sizes at all. ⚠️ **A NOTE REMOVED ON THE GROUND THAT ITS FIELD
"RENDERS NOWHERE" MUST BE MEASURED, NOT ASSUMED** — `area_sqm` was dropped for that reason and renders on
**12 of 25** ADP families, typed, mandatory in the alternative, and setting the price linearly.

**A FAMILY MAY DECLARE `units_not_offered`, AND IT CHANGES NO PRICE (OWNER RULING S10, 2026-10-06).**
The generic rule is that a family is offered every unit class it can be priced in — its own `units`
pipelines PLUS any declared `convert` — and `familyUnitClasses` subtracts what the family declares hidden.
⚠️ **`convert` BELONGS IN THAT UNION**: twelve ADP families are quoted per sq.m and priced on a per-number
row by converting a stated W × H or an area band, and that conversion is the ONLY path on which their Size
and Area band fields render at all. The key exists because **`VCD` and `double-skin plenum` are identical
on every axis a generic rule could key on** (area SKUs, an area pipeline, a count conversion), so the
difference between them is knowledge about the product and has to be DECLARED; only `double-skin plenum`
declares one. It is read at ONE site, by a control only the calculator and a unit-less row ever show — a
BoQ row arriving in a hidden unit prices exactly as it always did.

**THE GUIDANCE ON A FIELD DOES NOT STOP BEING TRUE WHEN THE ROW PRICES.** A note and its "How is this
matched?" help were gated on the field NOT holding a stocked value, so both existed only while the row was
broken and vanished at the moment the pricer had a figure to check. A line REPORTING something that
happened is different: it is shown whenever the value USED is not the value ENTERED — which includes a
precision match, where the stated size resolves onto the rung BEFORE the ladder runs, the ladder then fits
exactly, and a test on `exact` sees nothing. Compare `requested` with `fitted`, never `exact`. And a
refusal belongs to the FIELD IT IS ABOUT: composed from the row's state instead, one field's complaint
appears under another's name.

**A GREEN SUITE OVER AN ASSET FILE SAYS NOTHING ABOUT WHAT THE SITE IS SERVING.** The live
Insulation config sat at v21 while the asset, the spec and 216 passing tests all described v22's inch
reading — so `3/4"` would have been refused on the real screen. Before certifying a rate-master
change, READ THE LIVE CONFIG, not the asset; and remember a host edit does not fire the container's
inotify, so vite serves stale modules until it is restarted with `node_modules/.vite` purged.

**A MODEL-READ VALUE PRICES ONLY THROUGH THE DROPDOWN OPTION IT MATCHES; NO MATCH -> REFUSE
(owner R-B, 2026-10-06).** A controlled `<select>` can display only its own options, so a row priced
from anything else is a figure whose provenance the screen CANNOT STATE -- the 12c-P cert photographed
exactly that: a blank Slots select above a row priced 1160/352/1512 from the string `"2 slot"`. The
value the model read is therefore matched to the option it MEANS, before anything prices, by
`itemListPricing.matchStatedToOption` -- same text (trimmed, whitespace-collapsed, case-insensitive),
else same number **read with the SAME `readNumber` the pricing uses**. ⚠️ **IT DEFINES NO SECOND
PARSER**: `readNumber` is already how the pricing understood `"2 slot"`, which is why the row priced
while the field sat blank; a private parser could read a value the pricing does not, and the field
would then show a number the rate was not computed from -- the same defect inverted. ⚠️ **IT NEVER
INVENTS**: an unstocked size matches nothing and is left for the LADDER, which still buys the next
rung and still shows it; matching and laddering are different questions. ⚠️ **A VALUE THE PRICER TYPED
IS NEVER REWRITTEN** -- an "Other..." entry is deliberately unstocked. The refusal half
(`pricingSheetHelper.fieldCannotShowValue`) asks only of a PRICED row, and **three mechanisms answer
it first because each SUPPLIES the shown value: a ladder hop, a ruled default, a config override** --
the first draft lacked that and refused four rows for `Damper: None`, where `"None"` is POSITIVE
ABSENCE that the defaults turn into `without`. **The test is what the field will DISPLAY, never what
the model wrote.** No pricing function is touched: the match runs on the assembled attributes, the
refusal is read off the result. ⚠️ **AND THE CALCULATOR OFFERS THE UNITS THE PRICING CAN CONVERT INTO
ONE THE ITEM IS SOLD IN** (owner R-C + option A): a `unit_factors` spelling rides beside the class it
converts into, ONE spelling per unit -- it adds a SPELLING, never a CLASS, so `units_not_offered`
stays the only thing deciding classes (a plenum gains sq.ft and still offers no Nos, because the
ruling is "priced by area, never by number").

**EVERY CATEGORY SHIPS WITH A CALCULATOR = PANEL PARITY TEST OVER BOTH REAL PATHS, AND NEVER ONE
PATH COMPARED WITH ITSELF (owner P1, standing: the two must always give the same price for the same
inputs; any divergence is a failure).** The two paths are the SAME `pricingSheetHelper.compute` entered
through different branches — the PANEL through a POPULATED `extractionByRow` (never-asked defaults,
stored cells, the model's items), the CALCULATOR through `PricingCalculator`'s empty map plus
`admitCalculatorOnly`, every value arriving as an OVERRIDE. A test that builds one of them twice proves
nothing, which is why `calculatorPanelParity.test.ts` pins that it is driving two branches before it
compares anything. **"The same inputs" means what the panel SHOWS, read through each control's own
binding** — a select and a plain text box are bound to the RESOLVED value (`f.value`), only an open
"Other…" box to what was typed (`f.typedValue`); feeding the raw typed value everywhere loses every
ruled default and every ladder hop. A fact the calculator has no control for — a `panel: false`
attribute, or an item answer the chosen family's block does not render — is an input-surface
difference, to be COUNTED and REPORTED, never quietly supplied or quietly dropped. **A found divergence
is listed BY NAME as awaiting the owner's ruling and the suite passes only if exactly those differ**, so
a new one fails and so does a listed one that stops differing. ⚠️ **A big JSON fixture is READ at
runtime, never `import`ed** — `tsc` infers a structural type for the whole file and dies on a few MB.
⚠️ **And in the browser, a screenshot coordinate is NOT a DOM coordinate**: the CSS viewport is wider
than the capture frame (measured 2071×1092 vs 1512×797, a factor of 0.730), so every
`getBoundingClientRect()` must be scaled before it is clicked or the click lands a row away and reads
as an unresponsive control.

**A DEFAULT APPLIES ONLY TO "NOT MENTIONED"; A MENTIONED-BUT-UNMAPPABLE VALUE STAYS BLANK; AND THE
ROW KIND OF A SILENT MATERIAL IS DECLARED, NEVER NAMED IN CODE (owner rulings R1-R9 on Insulation,
owner-locked).** Three config mechanisms carry this, each with its own validator shape, each consumed
at ONE site in `itemListPricing.priceOneItem`: `defaults` fires over the model's `"None"` (not
mentioned) and, with `absent_as_none` OFF, never over an answer the model LEFT OUT (mentioned, could
not map -- a UV coating, an RP tissue, an odd gauge), so such a row refuses "could not tell" instead of
pricing a default; `family_when_none` supplies a family ONLY when the family answer is absent or
`"None"`, by UNIT CLASS first and then by declared WORDS tested at a word start, case-insensitive, over
the row's own text and its HEADINGS (the panel's row context now carries `headings`, built from the
priced rows' parent chain; the calculator has none and a pricer picks there), and it is MARKED amber
like every other assumed value; `value_map` turns a STATED choice value into another value of the same
attribute for named families (foil on a pipe is 26G) or REFUSES with a reason (foil on an acoustic
row) -- the one case neither `defaults` (fires over "None") nor `override_when` (cannot be conditioned
on the attribute it sets) can express -- and it runs LAST, over what the pricing believes after the
defaults. A stated family, `"none of these"` included, is never overridden; `"none of these"` refuses
legibly through `no_sku_families`. The family refusal speaks the family definition's LABEL (`no
insulation material could be told …`, `no item family …`), never a category name. `panel_readonly`
declares text definitions the model answers and the panel SHOWS but nothing matches (a brand); the
validator refuses any attribute the pricing reads. **Nitrile Rubber pipe SKUs stop at 53.98 mm and a
larger pipe REFUSES by ruling** -- do not widen the ladder or alias it to PUF.

**A STATED VALUE IS READ BEFORE ANY DEFAULT, AND AN UNREADABLE STATED VALUE REFUSES (owner T1,
owner-locked).** In `priceOneItem`'s needs loop the `unreadable` refusal comes BEFORE `number_defaults`
is consulted: a thickness the row DID state but code cannot read ("as per specification", a comma
list, a typed "13+13") refuses by name; the 9 mm default fires only when NOTHING is mentioned, then the
ladder. The order was the other way round and, with the default scoped to one family, the defect was
latent -- widening the default to every family is what made it bite. **"Several" is a reader option,
never a reader default:** `numbers[attr].several = "highest"` takes the highest of a BARE slash list of
any length; absent, two values take the higher and three refuse, so a category that does not declare it
is byte-identical. **A thickness the MODEL writes as layers ("a + b", "a x N", "N layers of a") rides
the EXISTING composition path** (`composeInto` + `outer_only`: each layer at the row's pipe size, the
cladding on the outer layer only) -- nothing new is priced -- and **a value the PRICER typed is never
parsed as layers**: `assembleItems` marks a pricer's entries `typed: true` and the layers parse reads
only model cells, which is what keeps the calculator's single-number entry as it is (owner T6, "let it
be for now"). A row that states layers but no pipe size refuses per layer, exactly as before. **A
schedule in a heading (thickness keyed to pipe size) is a FACT THE MODEL READS** for this row's size
(the thickness note); "take the highest" is CODE for the case with no schedule. **A `no_sku_families`
refusal may NAME the material as written** through `no_sku_named_by` (a text def the pricing never
reads): "No SKU in the catalogue for XLPE - price this row by hand"; without the key, or with the answer
absent / "None" / blank, the R18 sentence stands. ADP uses the same key since HVAC v52 (`item_as_written`, ADP-5b R1). **A pipe-size field holding a slash list is not an
inch fraction** -- a fraction is ONE slash between TWO numbers (or a mixed number).

**A CATEGORY IS ELIGIBLE WHEN IT CARRIES PRICING RULES THAT RUN -- top-level `pipelines`, OR an
item-list block whose EVERY unit block and convert option carries its own -- AND definitions; the
`calculator_only` admission is RETIRED (owner S1, 2026-10-07).** The ONE predicate is
`extraction.has_runnable_pricing_rules` / `pricingSheetHelper.hasRunnablePricingRules`, read on every
surface (the BoQ panel, the calculator, the pre-run rules, the extraction population). ⚠️ **Do NOT make
such a category eligible by adding a top-level `pipelines` entry**: Insulation's 7 unit blocks all carry
their own, so a top-level entry would validate and NEVER execute -- the owner-locked defect class -- which
is exactly why the predicate reads the block instead; Insulation's `pipelines` stays honestly `{}`. "Run"
carries the weight: a block with un-piped units and no default (ADP at v7) is NOT runnable. The retired
key is refused by the validator as unknown; the frozen v18..v28 files still carry it and are repaired
IN MEMORY by their tests, never edited. Consequence, by design: there is no staging switch any more --
a category is on the day its rules are complete.

**THE ROW'S OWN THICKNESS BEATS A HEADING'S, AND THE PROMPT STATES THE ORDER WITHOUT THE ARITHMETIC
(owner S3, 2026-10-08).** The thickness note reads: (1) the row's OWN value (description or attached
note) always wins, even where a heading says otherwise; (2) else the heading SCHEDULE read for THIS
row's pipe size; (3) else a list copied AS WRITTEN; (4) else left out. "The highest" (`several`) and the
9 mm default (`number_defaults`) are CODE and never appear in the prompt -- a calculation does not go in
the prompt, and naming them would prime the model to pick or invent. Measured on the paid sample: 25 of
25 rows obeyed the order (the pipe rows read the schedule per size; every sheet row used its own number).

**THE SENTINEL "None" IS NOT OFFERED WHERE A RULED DEFAULT MAPS IT TO A CATALOGUE VALUE (owner S4).**
`ruledDefaultValue(spec, attr, family)` is the ONE reader of `defaults[attr]` (`value` / `by_family`),
shared by the pricing and by `itemFieldDefs`; where it answers, the dropdown drops "None" and the field
shows the default's value amber with its line. An `allow_none` attribute with NO ruled default keeps
"None" first (the air stream), and the Electrical row-level surface ("MCB 2: None") is untouched.
**"You typed" is said ONLY of a cell the pricer typed** (the 12d-1b `typed` marker); a model-read value
reads "BoQ says" on every line, the composition line included. **A no-unit / rate-only row's note says
"unit taken as <unit>" while it refuses and "priced per <unit>" once it prices**, and the figures' label
reads the catalogue's word (`rateUnit`), never "per R/O".

**PRICING NEVER READS A VALUE COMPUTED FOR DISPLAY, AND PRICING IS TESTED FROM THE SERVED PAYLOAD
(owner F1, 12d-2F, owner-locked).** `get_rate_master_items` returns the ONE `items` array every pricing
path consumes (the rate-helper panel, the calculator, the impact panel), so `items[].rates` is the
STORED catalogue byte-for-byte and a figure the grid shows but the catalogue does not store rides in
its own map (`computed_rates`, read by the greyed cell alone). The failure this closes was invisible to
every pure suite: the 12c FINISH live cladding figure was written INTO `rates`, and the three area
families' `cladding` component reads that cell as `base` and ADDS the GI framework it computes live, so
a Fiberglass + GI framework row priced the framework twice on the live page while every fixture carried
the stored 0 -- except `parityMaster.json`, which was snapshotted from the served endpoint and so proved
the two surfaces agreed on the wrong number. Two standing rules follow. **(1)** a read-time projection
may add an ATTRIBUTE (brand, unit_class) because matchers read attributes; it may never write a RATE,
because pipelines read rates as money. **(2)** the pricing proof runs over the served payload AND the
stored catalogue and asserts they price identically (`servedVsStoredPricing.test.ts` +
`test_rate_master.TestServedRatesAreStored`); a fixture captured from the endpoint is re-captured after
any change to what the endpoint serves, never hand-edited.

**A VALUE NAMED IN THE ROW'S OWN TEXT NEVER FALLS TO A DEFAULT; A HEADING NEVER TRIGGERS THE
RULE; A LISTED UNSTOCKED MATERIAL REFUSES BY NAME EVEN WHEN THE MODEL PICKED A STOCKED FAMILY (owner
rulings D3 / D7 / D9b on the 12d-3 Insulation audit, owner-locked, 2026-10-08).** The R1 defaults fire over
the model's `"None"` -- *not mentioned* -- and the audit found 9 rows where the row's OWN description
named a cladding (FRP wrapping, glass cloth, a GI strip, foil) while the model answered `"None"`, so the
cheapest cladding priced silently. Three config keys in `list_spec.pricing` carry the rulings, each
consumed at ONE site in `itemListPricing.priceOneItem` and each a closed shape the validator checks:
`named_in_row` (an `allow_none` attribute + the WORDS; `"None"` beside a word-start hit in the row's own
text REFUSES with the configured sentence), `unstocked_materials` (words tested on the row's own text
AND on the copied `material_as_written`; a hit refuses "No SKU in the catalogue for <material>" BEFORE
the family is consulted, so EPDM priced as Thermal Nitrile can no longer happen), and
`refuse_on_unit_class` (a unit class + an attribute value fragment, or the same words over `"None"`:
glass cloth on a SHEET row refuses, on a pipe row it still prices). ⚠️ **"OWN TEXT" IS THE DESCRIPTION
PLUS THE ROW'S OWN NOTES AND NEVER ITS HEADINGS** -- the pricer receives `rowText` (description |
headings, for `family_when_none`) AND a separate `ownText` (`RateHelperRowContext.ownNotes`, built by
`rateSuggestionModel.rowOwnNotes`), because a `Collar Damper` heading over a row that says *without VCD*
is exactly the false trigger the owner excluded; three 00140 rows carrying the framework only in the
PARENT heading's note are therefore NOT D3 rows, by ruling. The calculator has no row text, so these
rules cannot fire there -- a row the panel refuses under them while the calculator prices is a NEW,
named parity class (`F_row_text_not_an_input`), listed by row and not a defect. **A REFUSAL ORDER IS A
RULING TOO (D11):** on a row with no unit, the named-material refusal is shown FIRST, before "no unit on
this row", because it is the one the pricer can act on. **The matcher is `wordStartHit` -- one function
for `family_when_none` and all three keys**; do not write a second word test. A rate-only unit may carry
the real unit after it (`QRO - Sqm.`, D10, `splitRateOnlyUnit`): the remainder is the unit, with a note
saying so. ⚠️ A `"N mm thick - 2 Layers"` suffix IS a double layer (D4, `readLayers`), beside the
prefix forms; `"25 +/- 2"` and comma lists still refuse. ⚠️ **A SERVED-FIXTURE RE-SNAPSHOT REFRESHES
ITEMS AND COMPUTED CELLS ONLY; CONFIGS STAY AS THE FIXTURE HELD THEM** (`parityMaster.json`, the 12d-2F
and 12d-4a precedent) -- `servedVsStoredPricing.test.ts` prices through the ASSET's config, and the
corpus parity test's configs are a dated snapshot by design; every count pin on that fixture (331
items, 219 cells, 3 GI rows, 229 SKUs ...) is in the blast radius of a mint that adds SKUs and is
INVERTED with its before/after lines, never deleted.

**THE DERIVATION TAB IS DERIVED FROM THE CONFIG, NEVER A SECOND LIST -- AND IT NAMES NOTHING BY AN
INTERNAL NAME (owner C5 / 5d, 2026-10-08).** `itemListRuleOrder(config, items)` writes the "How a row is priced"
card from the config ALONE: a line exists iff the config key that carries the rule is present, in the order the
pricing applies it, in the owner's language -- the ruled VALUES (cladding not mentioned -> No; thickness -> 9 mm,
then the ladder), the refusal WORDS, the families a rule names, the ladders' size-match / composition /
refuse-above-largest, the live cross-row reads, the derived cells. ⚠️ **A hand-written rule list beside the
config is the defect this replaces**: since 12c the tab listed only the MECHANISMS the shape implied and
"No rules configured", while every Insulation ruling lived in `list_spec.pricing` where no reader looked, so a
pricer could not read the rules anywhere in the product. The pin is STRUCTURAL VACUITY -- delete any one key from
the config and its line must be GONE -- beside a NEGATIVE pin that no config key, no `[RDTS]-nn` code, no
`(owner ...)` tag and NO snake_case token reaches the screen, with the items supplied and without. A Pricing
Input is named by the LABEL its Pricing Inputs row carries (`GI framework sheet factor`), never its item id; the
label lives on the ITEM, so the tab receives the discipline's items; pipeline ids are written as plain words. A
config message's `(R4)` / `(owner ...)` tag is stripped by `plainSentence` at render, so a config may keep its
provenance without it reaching a pricer. The same mechanism lists ADP's rules (owner-approved); alias and vendor-quote
tabs stay EMPTY and are pinned so. An Electrical (attribute-path) category's list is `attributeRuleOrder`, see ELR-1 below; point wiring, switches & sockets and pop-up boxes list theirs through `assemblyRuleOrder`, see ELR-4a below, and so do the other eight Electrical categories, see ELR-4b below.

**EVERY PRICER-FACING LINE PASSES THROUGH THE ONE PLAIN-ENGLISH FUNCTION (owner P1 / P2, 2026-10-08,
slice 12d-5).** `frontend/src/pages/pricing/rate-master/plainEnglish.ts` holds `plainSentence`, the
Pricing-Input label resolver and `plainPricerText`; the Derivation tab, the rate-helper PANEL and the
CALCULATOR all read through it, and `pricingSheetHelper` applies it ONCE, where the item-list view is built,
to every DISPLAY string (a field's rule / note / match help, a block's reason / SKU line / working lines /
family rule, the row's reason / unit note / derivation). A config keeps its provenance -- `R14 / slice 11`,
`(owner 2026-10-07)`, `(R15)`, `gi_sheet_rate`, `item_supply:` -- and the pricer never sees it. ⚠️ **DISPLAY
STRINGS ONLY**: a value the pricing or a control MATCHES on (`value`, `typedValue`, option values, the edit
state) is never touched -- a cleaned value stops matching its option (the controlled-select trap).
⚠️ **IT KEEPS A LINE'S INDENTATION AND NORMALISES NOTHING BUT ITS OWN REMOVALS**: a layer's steps sit
indented under their layer line, and a family name may begin with a space (` Fiberglass Rigid Board
Insulation, Density 48Kg/m3`); the first draft trimmed both and the no-other-change sweep caught it as a
2,842-line "other" class. ⚠️ **THE NON-ITEM-LIST (ELECTRICAL) PATH NEVER REACHES IT** -- its lines are the
Electrical retrofit, by owner ruling P3 -- and the sweep pins Electrical byte-identical. A second
cleaner beside this one, or a cleaned string written back into a config, is how one screen drifts from
another; the NEGATIVE pin (`plainEnglish.test.ts`) runs every Insulation and ADP case of the 12c-S sweep
through both paths and refuses any code, `slice N`, `(owner` or snake_case token on any display string.

**A PIPE'S PRICE IS TWO ROUNDUPS, AND THE ACCESSORIES SHARE IS A PRICING INPUT PER FAMILY, NEVER A FOLDED
RATE (owner "option b, yes", 2026-10-10, slice 12e-2).** HVAC Piping stores the sheet's **BCS Pipe** (column G) as
`cost_supply`; the sheet's "BCS Accessories" column is FOUR `hvac_pricing_input` items (`Piping accessories -
Copper` 0.30; `- MS`, `- PVC`, `- CPVC` 0.60), each read by ONE family's per-metre pipeline through a `rate_ref`;
`supply = ROUNDUP(ROUNDUP(BCS pipe x (1 + accessories)) x (1 + the SKU's supply markup))` and
`install = ROUNDUP(BCS install x (1 + the SKU's install markup))`. ⚠️ **THE INNER ROUNDUP IS NOT OPTIONAL**: the
sheet's Total BCS Supply is already a rounded figure and the BoQ markup applies to IT -- fold the two steps and
copper 15.9 reads 1297.5 -> 1298 either way today but the identity `ROUNDUP(G x (1 + acc)) == I` that every
other row rests on is gone (`test_piping_v34.test_09` pins it on all 40). The input is per FAMILY because the sheet
states one share per family; a per-SKU share would be a stored figure nobody edits. Piping is an ITEM-LIST config
(families keyed by `pipe_type`, one `length` block each, no top-level `pipelines` -- the Insulation shape), so it
is live on the calculator AND on a BoQ row the day its rules run (owner S1: there is no staging switch);
`item_name` keeps its definition for the Rate Master under ADP's two flags and is never asked of the model.

**A STATED PIPE SIZE LANDS ON A RUNG BY A DECLARED LADDER, AND EACH RUNG IS A CONFIG KEY (owner Q14 / Q14a / Q17
/ Q11, 2026-10-10).** The order is: mm at 2 dp -> 1 dp (`size_match.dp`) -> the inch read x 25.4 at the same
depths -> the SECOND conversion x 25 (`numbers.<axis>.inch_mm_alt`, carried as an ALTERNATIVE read beside the
exact one, never instead of it) -> the nearest stocked size within `size_match.near` (0.1 mm: 1-1/4" = 31.75 is
the sheet's own 31.7) -> below the smallest -> the smallest (`size_match.below_smallest: "smallest"`, a
DECLARATION of what the ladder has always done, which is what lets the line say "the smallest size") -> between
-> the next size up -> above the largest -> refuse naming it. ⚠️ **Every rung is confined by key presence**:
Insulation and ADP declare none of the four, and `resolveSize` itself never reads `near`, so their every hop and
line is byte-identical. A value the PRICER types on a `typed_entry: "one_size"` axis must be ONE size (a number
in mm, or an inch form whose fraction has a power-of-two denominator); "40/50" and "two inch" refuse with one
message. ⚠️ **TWO OR MORE SIZES ON THIS AXIS PRICE THE HIGHER, AND A SLASH IS AN INCH FRACTION ONLY BY THE RULED TEST
(owner 2026-10-11, slice 12e-3b; REPLACES 12e-2b's "40/50 refuses").** Owner: *"its two sizes in such case if the
model can determine the specific size for the row use it else use the higher size. like what we did for insulation"*;
*"Highest of any list"*. An inch fraction is a top number of 16 or less over 2, 4, 8, 16, 32 or 64, with or without a
whole number (7/8, 15/16, 1-1/4, 1 1/4) -- `itemListPricing.isInchFraction`; a top number carrying its own inch mark
is a size, so `1"/2"` is a pair. Any other slash list states sizes: a pair prices the higher ("25/32" -> 32, where it
used to read as 25/32 of an inch), three or more the highest, on the MODEL path and the typed path alike, with the
line "pipe size states two sizes (25 / 32) - the higher, 32, is taken" in the working and "You typed / BoQ says 25/32:
states two sizes ..." under the field (`slashSizes`, `severalSizesPick`, `severalSizesTaken`, `LadderHop.several`). The
parts are compared as the reader reads them, so an inch size and an mm size compare in mm; a unit written once at the
end is the unit of the bare parts before it. ⚠️ NOT RULED, SO NOT GUESSED: a list holding an inch fraction
(`3/4" / 1"`) and a part that is not one size keep the "- pick one" refusal. The model's own choice of a row's size is
whatever it returns as ONE size (the Pipe size note says so since HVAC v38, 12e-4b). The delegated section mirrors the read that LANDED, so
it takes the taken size (owner D3b). The test is confined by the same `typed_entry` key, so Insulation's pipe-size
reader, which shares `readNumber`, is byte-identical -- it still reads "25/32" as an inch fraction. A family answer written as the BoQ writes it is
read by ONE reader (`family_text`: GI -> MS, uPVC / HDPE -> PVC with the line, SS refuses with its sentence, any
other spelling refuses by name), shared by the calculator's typed "Other..." pipe type and the model's "Pipe type as written" (12e-4b: `readFamilyWord`, above).


**A LIVE-SITE RATE TEST LEAVES THE MASTER'S PROVENANCE AS IT FOUND IT (CU-B, 2026-10-18).** A test that writes through the live grid path (`update_rate_master_item`) re-mints the derived rows in a NEW batch on every edit and every restore (`loader.recompute_derived_after_write`), so restoring the VALUES is not enough: `test_piping_v34` `test_live_01` records the active MS 300 / 250 rows before its edit and afterwards reactivates exactly those rows, deletes the rows it minted and the Version rows its saves wrote, and pins that the active row and the uid's row set are as before. Before this, every run left the live rows in a test batch (CU-0: 140 two-row batches, one live; the live pair was swapped back to v45's own batch `rmbulk-c7b9569bd0e8` in CU-B AC4). A new live-write test does the same.

**THE RATE MASTER PAGE, ITS SIDEBAR ENTRY AND THE FREEZE READ ARE ADMIN-ONLY; THE PRICING READS ARE NOT
(owner 2026-10-20 11:29 / 12:09, RM-ACCESS-1).** Admin = Administrator or `Nirmaan Admin Profile`. Estimates
users lost the read-only view they had under `PricingRoute`. Who sees what:
- **Frontend: one check.** The shared `constants/roles.isNirmaanAdmin` admits the same population as
  `RATE_MASTER_ACCESS` read through `roleRouteState` (pinned in `rmAccess1.test.ts`). It gates the sidebar item, the edit and freeze controls and the freeze read's caller (a null
  SWR key for anyone else). The route is `<RoleRoute allowed={RATE_MASTER_ACCESS} />`, so a non-admin who types
  `/rate-master` gets the app's "Access Denied" page. No other in-app link to the page exists; `rmAccess1.test.ts`
  sweeps `src/` by name, so a new link must be gated with the same check.
- **Server.** `get_rate_master_freeze` calls `_require_rate_admin` (`pricing._is_nirmaan_admin`), so a non-admin
  gets PermissionError (`test_rmf_16` to `test_rmf_19`). This is the admin GATE on a read, not the freeze GUARD in
  the gate; RMF-1 still forbids the guard there (`test_rmf_14`).
- **Pricing stays open.** The calculator stays on `PricingRoute` (Admin + Estimates) and the BoQ pricing panel on
  `UPLOAD_BOQ_ACCESS`. Both price through `get_rate_master_items` and `get_rate_category_config`, which stay
  login-only (`test_rmf_18`); never gate them on the Rate Master list.
- **Not changed (owner 2026-10-26 23:55):** `start_suggest` is login-only (F2), the System Manager Desk / REST
  door (F3, R8), the catalogue reads are open (F4), and the stray whitelist on `_resolve_spec_write` (F1).
**ELR-1: THE ATTRIBUTE PATH RENDERS A DEFINITION'S `note`, AND THE FIELD AUDIT MEASURES IT (owner R-NOTES-RULE; R-SCOPE 5,
2026-10-27).** A category priced from row-level attributes (every Electrical category, HVAC Raceway / Cables by alias)
shows an attribute definition's `note` on the panel and the calculator as the field's `typedNote`, in the SAME blue box
and the SAME class (`RateHelperPanel.TYPED_NOTE_CLASS`) the item-list path uses for its typed notes. `panelFieldAudit`
has an ATTRIBUTE branch: renders = the attributes `compute` returns for a stored row; typed = a field drawn with no
options; mandatory = with every other field answered and this one asked-and-blank the gate withholds the price and marks
it "*". It names no attribute, category or discipline. It ENFORCES for EVERY Electrical category since ELR-2 (the
expected-missing list in `panelFieldAudit.test.ts` is EMPTY; a config that loses a note is refused by name). A note
never reaches the model: attribute-mode `build_attribute_defs` projects `{id, label, type, values}` only (proved
byte-identical on v66 -> v67 and v67 -> v68 for every Electrical group).

**ELR-1: THE NO-UNIT / RATE-ONLY NOTE IS ON BOTH PATHS (owner R-UNIT, 12c-U carried; Q1 ruling 2026-10-27).** A PRICED
attribute-path BoQ row whose unit is blank or rate-only (`isRateOnlyUnit` / `splitRateOnlyUnit`, the item-list
predicates) carries `workings.unitNote`, drawn in the item-list path's amber box (`UnitNoteBox`): the 12c-U lead, then
"-> priced per <the matched catalogue row's unit>, the catalogue's unit for this item", or, for an ASSEMBLY, "-> priced
as one <category display name> item". Assembly = a primary pipeline that sums two or more components of the category's
OWN item kinds, or a category with no own item kind (point wiring); else the `match_master_row` row's unit; else one
own-kind component whose rows share one unit (an industrial socket). Decided from the config and the priced result,
never by a category name. Display only: no figure moves, a refusing row and the calculator carry none, and the attribute
path still never refuses on a unit.

**ELR-1: A NON-SPEC SKU GRID AND EVERY PRICING INPUTS GRID SHOW THE DOWNLOAD (owner R-ELR0 "7 ok"; Q2 / Q3 rulings
2026-10-27).** `rateMasterGridColumns.followsFileLayout`: every Pricing Inputs grid (both disciplines, one rule -- no
discipline is named) and every SKU grid that is neither spec-driven (ADP keeps ADP-4b's own layout) nor priced as a list
of items (Insulation, Piping keep theirs) shows the download's columns in the download's order: item_uid, discipline,
category, [kind], brand, unit, the OBSERVED attribute keys (a declared definition no item fills is not a column; a key
the items carry with no definition is), the rates, the two formula columns -- each header a plain label with the file's
column id beneath; the admin actions (and the Pricing Inputs "items" control) stay. A Pricing Inputs grid lists the
inputs by name, the remark in its own column, `used_by` as the file DERIVES it, `shared_by` blank where empty. The
Category cell shows the display name (N-7). Proved cell for cell against the exporter's own CSV and Excel
(`RateMasterDataViewer.file.dom.test.tsx`), with Insulation, Piping, ADP and the empty-state grids hash-identical to
before. point_wiring and every item-kind-less category keep the empty-state line, unchanged (Q2).

**ELR-1: THE DOWNLOAD WRITES A WHOLE NUMBER AS AN INTEGER, EVERY DISCIPLINE (owner R-NUM B, 2026-10-27 23:00).**
`xlsx_io.integral_number` is the one rule: the CSV text and the Excel cell of a whole-number float are the integer
("1200", never "1200.0"); a fractional value is written as stored. The importer reads "1200" and "1200.0" as one value,
so an unchanged file still previews 0 changes (proved on every category of both disciplines, CSV and Excel).

**ELR-1: AN ATTRIBUTE-PATH CATEGORY'S DERIVATION RULES LIST IS WRITTEN FROM ITS PIPELINES; A CATEGORY WITH A LIST DRAWS NO
EXTRACTION RULES CARD (owner R-DERIV 2026-09-27; R-ELR0 "1 ok"; Q4 ruling 2026-10-27).** `itemListRuleOrder.
attributeRuleOrder` lists the BoQ pipelines' rules in run order (BCS not listed), each line's numbers from the step's own
parameters, Pricing Inputs by their Pricing Inputs name, and its reason from `DERIVATION_RULINGS[category_id]` or
"reason not recorded". Only a category with an entry there gets a list (wiring_cabling as of ELR-1); the other eleven
keep the pointer line and their extraction card. ELR-4 adds them by entries and lines. Where a list exists the
extraction "Rules" card (raw ids, `applies_to`, guidance naming fields) is not drawn; the guidance stays in the config.

**ELR-2: AN ATTRIBUTE-PATH WORKING LINE READS THE PRICING INPUT'S OWN NAME AND THE FIELD'S LABEL, NEVER AN INTERNAL KEY
(owner R-WORD "6 ok" and R-MISC, 2026-10-27; the Phase A answer, 2026-10-28).** Every line in a section's `matchedRows`
on the attribute path (panel and calculator, HVAC Raceway / Cables by alias) is built by ONE function,
`attributeWorkingLines.attributeWorkingLine`. A `rate_ref` line is "<the Pricing Input row's own `name`, its trailing
column words swapped for this line's column word> = <value>": a percentage column as % ("Switchgear discount = 70%"),
an amount as "<name> (<unit>) = Rs <value> per metre". The name is read from the items, never from a list in code, so a
rename on the Rate Master page shows on the next price. A `component_ref` line is "<label>: <item> x <qty> = <amount>",
where the label is the step's `display_label` in the asset, else the label of the field its catalogue item is bound to
(`ref.item: "@<field>"`). `display_label` exists ONLY for a component that binds no single field (wires, circuit wires,
point-wiring conduit and back box, blanks, switches & sockets' back box, the industrial socket); a new such component
needs one, or its line is "(unnamed input) = <value>". The quantity is the trace's structured `qty` (display-only),
never the "rate R x qty Q" prose. A formula component with no quantity shows "<item> = <amount>" ("Bus bar = 0").
Amounts in Indian grouping, at most 2 decimals. `plainPricerText` is NOT used here (it garbles these lines); the
item-list path keeps it.

**ELR-2: THE PERMANENT NO-INTERNAL-NAME SWEEP.** `attributeWorkingLines.test.ts` runs, on panel AND calculator, a
fixture of real stored rows chosen to reach every Electrical-engine working-line kind
(`pricing/__fixtures__/elr2WorkingLines.json`), plus every catalogue SKU of every Electrical category and both HVAC
aliases. Every line must match a NAMED approved template ("other" = 0), and no shown line (matched rows or section
derivation) may carry snake_case. A new Pricing Input subject or component label is added to the template table in the
same change that ships it.

**ELR-2: NOTES ARE ENFORCED FOR EVERY ELECTRICAL CATEGORY.** Every typed + rendered + mandatory field carries its
owner-approved note (v68: the 28, the Runs note since v67). Point-wiring and circuit-wire run notes state the
three-conductor rule (owner R9, 2026-08-07, and the conductor floor, 2026-09-03). That floor is applied only at
EXTRACTION (`extraction.apply_conductor_floor`); the calculator applies none, which is an open rule gap for ELR-R2.

**ELR-3a: A STEP THAT BUILDS AN ASSEMBLY READS A PRICING INPUT THROUGH FOUR ARMS, AND ONLY THOSE (owner R-9, R-R1 Q1-Q8,
2026-10-27 / 28).** `map_attribute` may carry `table_from_ctx` ({source value: ctx key}) and `default_from_ctx` (a ctx
key); `derive_attribute` `constants_from_ctx` ({constant: ctx key}); `circuit_fit` `usable_from_ctx` ({conduit type:
[one ctx key per size]}). Each REPLACES its literal (`table`, `default`, `constants`, `usable`): a step carrying both is
refused by the validator at save and by the interpreter at run, never merged. The ctx keys are `rate_ref` results
(`pi_<item>_<target>`) the mint APPENDS; the hoist runs them first. A key no `rate_ref` of the pipeline loads is refused
at save naming it; a key never computed refuses the row naming it. `default_from_ctx` is resolved BEFORE the None-pick
test reads the default (a stated "None" stretch is still kept). Any other `_from_ctx` on these three step types stays
refused by name. The registry is `ASSEMBLY_CTX_ARMS` (interpreter) = `_ASSEMBLY_CTX_ARMS` (config_validation), pinned
equal. First users: point_wiring's 15 / 5 / 30 and six conduit fills (Electrical v69).

**ELR-3a: AN ASSEMBLY-ONLY INPUT ADDS NO WORKING LINE, AND A DERIVED NOTE SHOWS THE NUMBER PRICING USED (owner Q1 a / Q2 a,
2026-10-28).** A `rate_ref` whose result a pipeline reads ONLY through the four arms (`assemblyOnlyCtxKeys`) is left out
of the section's `matchedRows` on the BoQ panel and the calculator -- the bill reads exactly as it did while the number
was a literal. A key also read anywhere else keeps its line. The "Worked out: 15 + (2 - 1) x 5 = 20 m" note substitutes
the constants the interpreter BOUND (`derivedAttr.constants`, display-only, present only for `constants_from_ctx`), and
the map note tests a `table_from_ctx`'s KEYS, so neither shows a ctx key nor goes stale when the input is edited.

**ELR-3a: THE ASSEMBLY-ONLY PANEL SHAPE AND THE WORKED EXAMPLES (owner R-9, R-18, Q5, Q7).** An input READ by a category's
rules that reaches no SKU, no candidate SKU and is not a flat adder takes the impact panel shape `assembly_only` (HVAC's
flexible duct length per piece and the nine point-wiring inputs, as of v69 / v54). Its panel says "This number moves no
SKU's own rate. It changes how <category> builds its price" (+ " - worked examples below." where the category has
examples), replacing the pair shape's "open a SKU" sentence. The examples live in the category config as
`impact_examples` [{id, name, source?, attrs, no_change_reason?}] -- real stored row shapes, minted with the asset, every
attr a declared attribute (validated by name). Before and after are BOTH `makePricingSheetHelper(...).compute` of the
example (after = the catalogue with the edited value patched in, `itemsWithInput`), recomputed as the value is typed,
before Save; the change and % come from `exampleLegChange`. No arithmetic in `pricingInputExamples.ts` or the panel's
example list (source-pinned). `pricingInputExamples.test.ts` pins each example's before figures and fails by name if one
stops pricing or illustrates nothing.

**ELR-3a: AN ASSEMBLY-STEP INPUT HAS A RANGE, DERIVED FROM THE ARM THAT READS IT (owner R-R1 Q4).** A length (read by a
map / derive arm) must be more than 0, with no upper limit; a conduit fill (read by `usable_from_ctx`) more than 0 and
at most 1. `config_validation.pricing_input_ranges(configs)` derives it -- no list of ids. It is enforced at the Rate
Master save (update AND create, `_guard_pricing_input_values`) and on file upload (`build_plan`), in ONE wording
(`csv_importer.validate_pricing_input_value(value, label, value_range)`, "<name> (<column>): a length must be more than
0 (got 0)."); the panel shows the same sentence before Save and disables Save; the interpreter refuses a fill outside
(0, 1] naming the input. Every other input keeps the general rule (zero allowed, negative refused).

**ELR-3a: A WHOLE-NUMBER PRICING INPUT IS STORED AS A FLOAT (15.0, not 15).** The upload reads a cell back as a float, so a
value stored as an integer previews as a change ("15" -> "15.0") on an untouched file. The HVAC factor convention (2.5,
300.0) already held. The guard is the live round trip (`test_elr3a_assembly_inputs` TestElr3aLive: the real Electrical
Pricing Inputs download previews 44 unchanged / 0 changed); a future mint of a whole-number input stores a float. The
download still writes the integer text (ELR-1).

**ELR-3a: v69 REACHES PRODUCTION ONLY BY DEPLOYMENT MODE (owner R-PI).** v69 ADDS nine Electrical Pricing Inputs that
production does not hold and changes none. A load supersedes wholesale per kind, so a v69 built from dev's catalogue
would restore every production edit to the 35 existing inputs (and every SKU) made since that copy. The route is:
freeze production, export it, build the asset from that export + this slice's declared change (the nine items, the 12
arms, the 27 rate_refs, the prose, `impact_examples`), load. No deploy happened in ELR-3a.

**ELR-3b: THE PLATE-QUANTITY DEFAULT IS THE SERVER'S CASE (b), ON THE PANEL AND THE CALCULATOR, THROUGH ONE FUNCTION (owner
R-8; R-V1 2026-10-27 "2 v1"; R-V1b / R-V1c 2026-10-29).** `computedPlateQtyDefaults(config, valueOf)` in
`pricingSheetHelper.ts` mirrors `extraction.fill_paired_slot_defaults` case (b) and `paired_fill_plan`, read from the
config and never from a name. An item is COMPUTED when it is the `requires_named` item of an `extraction_defaults` spec
with a `default` AND a `module_fit` ladder `bind` (the face plate). When its quantity and the item are both BLANK and the
box is OCCUPIED (a term of the first `module_fit` step whose `none_when` item is filled, not "None" and not blank, carries
a quantity above zero), the quantity takes the declared default. `compute()` calls it once, before `cellOf`, so the BoQ
panel and the calculator (the same `compute()`, with no extraction) give one answer. Its cell replaces a stored BLANK cell
(the never-asked map cannot: it fills only a key the stored row lacks) and is marked `defaulted`: the existing "default"
badge and "(defaulted -- no positive text identification)" line, NOT the never-asked line (the field was asked). It shows
NO confidence (R-V1c; a server re-read carries 0.5 - display only, the value and the price are the same). A quantity the
pricer typed (any override, a cleared box included) is never filled. NOT filled: an EMPTY box (every switch / socket None
or blank - V2 was not ruled), a NAMED plate (ADP-3a U7, calculator only, unchanged) and a "None" plate. The server code
is unchanged. It is a PRICE CHANGE wherever stored rows carry a blank plate quantity beside an occupied box, production
included; the deploy pack names it.

**ELR-4a: A MODULE-FITTING CATEGORY'S RULES LIST IS WRITTEN FROM ITS SOURCES, IN THE OWNER'S APPROVED WORDS (owner R-DERIV
2026-09-27; R-APPROVE 2026-10-29 "option b"; R-Q4).** Point wiring (14 lines), switches & sockets (7) and pop-up boxes (6)
list their rules through `assemblyRuleOrder` in `itemListRuleOrder.ts`. `attributeRuleOrder` sends a category there when
EVERY key of its `DERIVATION_RULINGS` entry is an assembly line (`isAssemblyRulings`); wiring's keys are its own, so its 13
lines take the ELR-1 path untouched. The KEY ORDER of the entry IS the line order (run order: the AI's read, then the BoQ
pipeline steps; BCS not listed). A line EXISTS ONLY WHILE ITS SOURCE DOES (`assemblyFacts`):
- a config STEP - `map_attribute` (the length table, the conduit-included chain, conduit type, the circuit stretch and the
  secondary exclusion), `derive_attribute`, `circuit_fit`, `module_fit` (terms, ladders, the zero path, the pick, blanks,
  `include_when`), the per-part `component_ref` supply / install, `sum_components` + `scale` + `roundup`,
  `match_master_row` + the per-module `scale`;
- a config RULE the AI is given (R9 the wires and points, S1-S3 the switch, S4 the bare box, P1 includes-modules);
- a config DEFAULT (`extraction_defaults`: points, back box, colour, circuit wiring);
- the CONFIG MARKER a code rule reads, the code rule named and tested to exist in `extraction.py`: `conductor_floor` ->
  `apply_conductor_floor`; a `point_type` definition -> `point_type_of` / `secondary_length_m`; `requires_named` ->
  `fill_paired_slot_defaults`; `absent_dependents` -> `force_absent_dependents`.
Every Pricing Input (by its label), size, count, default and item name in a line is READ from that source; the words around
them are the owner's approved wording, held in `ASSEMBLY_TEXT` (per category where the approved words differ - the
quantities line). Each line ends "-- why:" with its approved reason or "reason not recorded". The pin is structural: delete
a line's source on a copy and the line goes; change a value and the text follows; no snake_case, no rule id, no Pricing
Input value. These three tabs draw no extraction Rules card (R-Q4). A NEW line needs the owner's approval of its words
(R-APPROVE) and a source; never a line without one.

**ELR-4a: POINT WIRING'S "BLANK PLATE" IS COMPUTED, NOT ASKED (owner R-PW-BLANK 2026-10-29; R-KEEP 2026-10-27 "4 let it
be"; Q1 (A)).** The blanks are worked out by `module_fit` (the plate's modules less the modules used, a '1M Blanker' per
spare, "Blank plate qty" honoured below the spare and capped above it); the blank component reads `@blank_fit_item`, never
the row's `blank_item`, so the field priced nothing and only gated the row. Electrical v70 sets `"panel": false` on point
wiring's `blank_item`: gone from the panel, the calculator and the "needed to price" gate. It is STILL ASKED of the model
(`build_attribute_defs` skips only `extract: false` / `selector: false`), so the model's question is byte-identical. In its
place both screens draw `blanksWorkedOutNote(config)` (`pricingSheetHelper.ts`) - written from the config's blanks block,
for a block that shows its blanker on NO field (no `display_attr`) - as the `leadNote` of the blanks' quantity field
(`RateHelperPanel.tsx`). Switches & sockets and pop-up boxes carry `display_attr: "blank_item"`, keep the field and draw no
note. The change prices rows that refused ONLY on a blank "Blank plate" (the AI asked, returned blank): 21 on dev
(BOQ-26-00190, -00332, -00366), now at the figures of the same row read "None"; 67 still-refusing rows stop naming it. A
PRICE CHANGE on production too, counted on production's own rows.

**ELR-4a: v70 REACHES PRODUCTION ONLY BY DEPLOYMENT MODE, WITH v69 (owner R-PI).** v70 = v69 + wording (the multi-core
clause on point wiring's four runs notes; its config notes and golden pw5's note, both copies, naming the Pricing Inputs)
+ the `blank_item` flag; no item, rate or step moved. A load is wholesale per kind (`_load_multi` replaces every config):
deploy v69 and v70 together - freeze, export, build, load - never one asset's config by hand.

**ELR-4b: EVERY ELECTRICAL CATEGORY BUT THE PRICING INPUTS LISTS ITS RULES (owner R-APPROVE, the P6 answer 2026-10-29).**
DB & switchgear (9), industrial sockets (8), earthing (3), conduit (3), cable tray (6), junction box (2), lighting
management (2) and miscellaneous (2) list through `assemblyRuleOrder` like ELR-4a's three: their `DERIVATION_RULINGS`
keys are in `ELECTRICAL_TEXT`, their facts come from `electricalFacts`, and the ELR-4a contract holds - a line exists only
while its source does, every Pricing Input (by label), default, count and field label is read from it, and the approved
words sit around them. The sources beyond ELR-4a's: the composite's `composite_slots` and `decomposition_rules` (DB);
the rules R2 / R3 / R4 / R8 / R12 / R7 / R13 / R11; `catalog_fit` (`direction`, `on_miss`, `on_missing_fact`,
`prefer_attr`, `absent_when`); the pole / SWG / curve `map_attribute`s; the `if_attr` x0 component; the conditional
`component` / legacy `component_ref` adders; `match_master_row`; `matching_mode` `item_identity`; `extraction_defaults`
with `text_overrides`; `synonyms`. Code rules by marker: the composite's breaker catalogue -> `breaker_catalog_for` /
`apply_pole_plus_neutral_ladder`; `inch_trade_mm` -> `apply_inch_trade_size`. Vocabulary the owner approved AS WORDS (the
four-pole and SP+N families, the breaker words, the parts the catalogue does not carry) stays words, and a test ties each
word to the config table or rule that rules it. A JSON table keyed by fractions is written in VALUE order: JavaScript puts
integer-like keys ("1", "2") before "3/4". Wiring has 15 lines (insulation and runs / cores after line 2); its conduit line
says "at the size the BoQ states" only while its pipeline carries no `catalog_fit` on the conduit's bound size, so ELR-4d's
fit changes the line with the code. The pop-up boxes reason quotes the owner without the raw "(owner R1)" (Q1).

**ELR-4b: A FACTOR-0 CONDITIONAL ADDER READS "NOT INCLUDED" (owner R-ELR2 (g), 2026-10-29).** In
`attributeWorkingLines.ts`, a formula-shape `component_ref` (no quantity) whose matched condition gives it `factor: 0`
writes "<item>: not included" ("Bus bar: not included" on an earthing row Without); any other factor keeps "<item> =
<amount>" ("Bus bar = 3,000" With). The words follow the step's own `params` - the condition the interpreter priced - never
a second reading of the answers. Display only, panel and calculator alike; the replay's ac7v2 stores
`workings.derivation`, not the sections' matched rows, so this line does not reach it.

**ELR-4b: AN ALIAS CATEGORY HAS NO RATE MASTER TAB (owner R-ALIAS-A, 2026-10-30 "a").** HVAC Cables / Raceway are
`holds_items: false`, and `rateMasterPageEntry` drops such categories from the Rate Master page, so `AliasDerivation`
(`RateMasterDerivation.tsx`: the target's list word for word under one lead line, read through the page's own SWR keys)
renders nowhere today. It is kept, tested and dormant; listing the aliases on the Rate Master is a later slice's approved
change. A tab claim is checked against the PAGE's category list, not the tab's pure functions.

**ELR-4b: TODAY'S BEHAVIOUR THE LISTS DESCRIBE, NOT ENDORSE (owner Q3 a / Q7 / R-EARTH).** A DB row whose parts are all
None prices at Rs 0, not a refusal (38 rows on dev, 2026-10-29); a row read as earthing Material "BUS BAR" matches the Bus
bar item itself, and With adds it again (4 rows at 8,700); the Type "Bus bar" rows at CU / GI refuse and are priced by
hand. Each is an open item for its own fix.

**ELR-4c: EVERY ELECTRICAL DERIVATION LINE HAS A NAMED CASE (owner R-39, block 39; the P6 answer 2026-10-30 "Q6 a").**
`frontend/src/pages/pricing/electricalRuleCases.ts` holds one positive and one negative case per line (77 lines, 12
categories, 169 cases at v70), each run through `makePricingSheetHelper(...).compute` on the live asset with its figures and
its line's own effect on screen asserted (`electricalRuleReachability.test.ts`), and each run through the calculator = panel
driver (`electricalCalculatorPanelParity.test.ts`; the one accepted difference is `A_wiring_primary`). THE GUARD
(`electricalGuardDiff`): the lines the cases name must EQUAL the lines `attributeRuleOrder` generates from the configs, so a
new line with no case, or a case naming a dead line, fails. Nothing is excluded: the 17 lines that describe the AI's READ
(`MODEL_READ_LINES`) have model-read cases (the AI's answer fed through the panel; the reading itself stays tied to its config
rule by the ELR-4a / 4b tie tests). A new or reworded Electrical line ships with its two cases; a mint that moves a figure
fails a case by name. The stored rows the cases use are `__fixtures__/electricalRuleRows.json`, cells verbatim.

**ELR-4c: AN ASSEMBLY INPUT A ROW USED GETS ONE WORKING LINE (owner R-ELR2 (c), "one line per input used"; P6 "Q1 b").**
ELR-3a kept the assembly-only Pricing Inputs (lengths, the stretch, conduit fills) off the working bill; now a point wiring
row shows one "<the input's name> = <value> <unit> (Pricing Input)" line per input its pricing USED
(`usedAssemblyInputs`, `attributeWorkingLines.ts`, from the step traces): a map's table entry or default that resolved the
value; a `derive_attribute` constant that moves the result (evaluated again at 0 - so a 1-point formula row shows the
first-point length only, Q1 b); the fill of the size the conduit was fitted to. A stated value, a skipped map, an absent
conduit and a refusal add none. Display only, panel and calculator alike.

**ELR-4c: MONEY IS SHOWN TO 2 DECIMALS; THE PRICE IS NOT ROUNDED (owner R-FLOAT 2026-10-30 "ok"; P6 "Q3 a" / "Q3b a").**
`moneyValue` (`attributeWorkingLines.ts`) is the one rule: the panel's header figure, the block figures, the copy control,
the "Use this value" box and the working lines Supply / Install / Combined show 216.05, never 216.04999999999998; "Use this
value" and the feedback log's computed value carry that same value. `values` (what pricing computed) is untouched, so no
stored figure moves; the replay's ac7v2 rewords only the rows that showed a long float (507 at v70: earthing 382, conduit
125).

**ELR-4c: A RANGED PRICING INPUT IS CHECKED AGAINST ITS RANGE BEFORE "CANNOT BE NEGATIVE" (owner R-ELR2 (h); P6 "Q2 a").**
`csv_importer.validate_pricing_input_value` checks the length / fill range first, so a negative fill or length gets the
range sentence on both write paths (the upload and the Rate Master save) and on the page (`pricingInputRangeRefusal`); an
input with no range keeps "cannot be negative". Out of range, the impact panel lists no worked example and shows the range
sentence once.

**ELR-4c: THE "*" FOLLOWS THE FIELD THE PRICER MUST FILL (P6 "Q4 a" / "Q5 a").** A target the pipeline fills from a field
that is ON SCREEN and blank carries no "*" - the source does (TS-15: the calculator's "Circuit wiring stretch" while
"Circuit wiring included" is blank); the gate is unchanged, and since ELR-4d (R-TS15) the refusal sentence names the source
only. A needed target a
HIDDEN field can also fill (the tray thickness from the BoQ's gauge) carries `eitherWords` - on the BoQ panel "* this, or a
thickness the BoQ gives another way", no hidden field named (R-SWG); the calculator keeps the plain "*".

**ELR-4d: THE CONDUCTOR FLOOR APPLIES ON EVERY SCREEN (owner R-3C; R-3C-CALC 2026-10-29 "1 option ii"; P6 "Q2 a", "Q7 b").**
`rate-helper/conductorFloor.ts` is the TS twin of `extraction.apply_conductor_floor`; `compute` applies it to the effective
values, so the BoQ panel and the calculator share one arithmetic and a typed count below three is raised too. Change a rule in
one language and `__fixtures__/conductorFloorCases.json` must change with it: `conductorFloor.test.ts` and
`test_conductor_floor_parity.py` both read that table. The raised field shows `derivedValue` + `substituted` ("(computed)") and
a `landed` note, "Raised to three conductors.", and claims no confidence or default mark. A number box the floor raises keeps
what is typed while it has focus and selects its text on focus (`floorBoxValue`, `isFloorRaised`), since re-showing 3 under the
caret turned "12" into "32" and "1" into "31". A stored row is inert: the extraction already raised it.

**ELR-4d: A `hop_only` FIT FITS WIRING'S CONDUIT (owner R-W6 2026-10-29 "3 fix"; v71).** `cable_boq`'s `catalog_fit` carries
`hop_only: true`: it acts only on a stated number the catalogue does not stock at the row's `where` (the next size up, the
Conduit category's `fit_up` note; above the largest the row does not price) and otherwise leaves no trace and binds nothing,
so a stocked, None or blank size reads exactly as before. Three readers must keep ignoring such a step: `selfFitBinds` (a plain
self-fit makes a blank size a needed input: 4,030 stored rows refused on scratch), `varyingAttrLine` (its kind would add
conduit facts to a cable no-match sentence) and `fitLabels` (a `component_ref` matches the NUMBER strictly, so a hop goes
through `fit_into` alone). The fit is dormant on screen today: wiring's size is a closed list on the dropdown and for the model,
and no stored row has an unstocked size; a typed entry would need `extract_as` and so a change to the model's question.

**ELR-4d: A DB ROW WITH NO PART REFUSES (owner R-DB-MANUAL 2026-07-31; P6 "Q3 a"; v71).** `sum_components` may declare
`none_refusal: "<sentence>"`: when EVERY component was zeroed by `none_skips`, the pipeline returns `no_match` and
`noneRefusalOf` reads the sentence; the helper shows it as the basis and once in the first block. A part named at quantity 0
is not absent and still sums to 0. `db_buildup_bcs` did not declare it in v71; since v73 it declares the same sentence (BCS-2, below).

**ELR-5: AN EMPTY SWITCHES & SOCKETS ROW REFUSES TOO (owner R-SS0; P4 "Q1 a, Q2 c, Q3 b", 2026-10-31; v72).** `swsock_boq` declares
`none_refusal: "No part of this row matched the catalogue - price it by hand."`. A `none_skips` part whose own `qty.if_attr` switched it
off (Back box = No) now counts as absent for that check; without this the back box reads "3M x 0" and the refusal never fires. Only
`none_refusal` reads that set, so a pipeline that declares nothing is unchanged. A part named at quantity 0 (`from_attr`, `from_fit`) is
still a part. Back box = Yes on an empty board still prices the 3M box. A blank plate with no quantity still asks for "Plate qty"
(R-V1). A blanker named alone refuses as well: the blanker comes from the fit, and with no plate there is no spare module; pricing it
alone is logged for a later slice. `swsock_bcs` declares the same sentence since v73 (BCS-2, below). Line 5 of the
tab, "Plate, back box and blanks", shows the sentence from the config.

**VRF-1: THE VRF CATALOGUE IS DATA ONLY; FOUR MISC ITEMS ARE A SHARED KIND; THE TWO CONVERSION FACTORS ARE PRICING INPUTS (owner R-SRC / R-IGNORE / R-INPUTS / R-MISC / R-ITEMNAME / D-6, 2026-11-01..03; HVAC v55).**
`hvac_vrf` ("VRF") lists two kinds, `hvac_vrf_item` (152 SKUs, one per row 2..153 of the 2 Nov workbook's VRF sheet: Blue Star
122, Daikin 30) and `hvac_misc_item` (Misc rows 20 BACnet controller, 22 MS angle frame, 24 R-410 gas, 25 hi-wall drain pump),
and carries NO pricing block (`pipelines` {}, no `list_spec`): `config_is_eligible` is false, so no extraction population and no
model question; a VRF BoQ row and the calculator show the generic "coming soon" text until VRF-2 / VRF-4 (the same text a VRF row
showed before the config existed). Brand is the ITEM column ("Blue Star" / "Daikin"), never an attribute; the Misc four carry
none. Attributes: group, item (the family: outdoor units are ONE family "Outdoor Unit" with `discharge` Top / Side from the
sheet's Item; the two remotes are "Remote Controller" with `remote_type`), item_name (the sheet's Item, trimmed), cooling (HEAT
PUMP and Heat Pump are one value), compressor (Standard / Single Compressor, D-6), way (cassettes), capacity + capacity_unit (HP
outdoor, TR indoor / kit; "12.5 / 15.0TR" stocks at 15; Daikin "18HP+16HP" is one SKU at 34 HP) + capacity_label (the sheet's
words), model (display only; Daikin "NA" and the one blank are absent), item_detail (Misc). Rates per SKU (R-INPUTS, no per-HP
derivation): VRF `cost_supply`, `supply_markup`, `boq_install`, `cost_machine_install`, `cost_commissioning`; Misc `cost_supply`,
`supply_markup`, `cost_install`, `install_markup`, and `boq_install` 350 on the gas row only (the sheet types it). Stored as the
sheet gives them: no round-up in the mint (R-ROUND rounds at pricing; 12 Daikin BOQ supplies are fractions).
- **The shared kind (R-MISC "Q8: option B"):** a future Misc category lists `hvac_misc_item` in its own `item_kinds` - the same
  stored rows, never a copy (the `switch_socket_item` precedent: `popup_boxes` and `switches_sockets` in Electrical). Each item
  keeps its Misc-sheet markups. `alias_of` cannot do this: it is whole-category.
- **The two inputs:** `vrf_hp_per_tr` "VRF conversion - HP per TR" `factor` 1.25 (unit "HP per TR") and `vrf_kw_per_tr` "VRF
  conversion - kW per TR" `factor` 3.517 (unit "kW per TR"), kind `hvac_pricing_input`, `shared_by` "vrf". `factor` is in the
  NON-percent column set, so the grid and the file show 1.25 / 3.517 as plain numbers. Nothing reads them yet (the impact panel
  says so); their reader and the live link (R-CONV) are VRF-2 - read in the pricer BEFORE the SKU match, which `rate_ref` cannot.
- **The mint** is `scripts/_instruments/mint_hvac_v55_vrf.py` (export / build / load / verify); its build refuses a workbook whose
  sha256 is not R-SRC's, re-checks every sheet figure, carries every v54 item and config byte-identical and proves no item-list
  extraction request moves. `source` is {sheet, row} only (the loader stores no cell); the column of each value is fixed in the
  script, and the slice's SKU workbook lists each value's cell.
- **Two pins read the LIVE catalogue, not the file** (`test_piping_v34` live_04, `test_rate_master` sv_01): they move with the
  LOAD. A mint whose commit precedes its load leaves them red until the load.

**VRF-2a: VRF PRICES IN THE CALCULATOR ONLY, BEHIND A TEMPORARY `calculator_only` SWITCH; THE TWO BLUE STAR DUCTABLES ABOVE 8 TR ARE RETIRED (owner Q1 A / R-RETIRE / team defaults / R-BRAND / R-SMALL, 2026-11-02..03; HVAC v56).**
`hvac_vrf` now carries an item-list pricing block (`matching_mode` "item_list", `list_spec.pricing`, kind `hvac_vrf_item`) for
the 13 VRF families, so its rules RUN -- and `calculator_only: true`, so only the HVAC Pricing CALCULATOR prices it:
- **The switch (Q1 A, TEMPORARY -- VRF-4 MUST REMOVE IT):** "A temporary "calculator only" switch for VRF, removed at VRF-4 ... BoQ
  rows and Suggest stay off until VRF-4. Removing it becomes a required item in VRF-4." It sets aside 12d-2's "never a second
  on/off switch" for VRF alone until VRF-4. Server: `config_validation._validate_calculator_only` allows the key ONLY on
  `_CALCULATOR_ONLY_CATEGORIES` = {hvac_vrf} (anywhere else refused, naming the reason; an explicit false and a config without
  `list_spec.pricing.families` refused), and `extraction.config_is_eligible` is false with it on that set (ignored elsewhere,
  like the client) -- so `assemble_population` admits
  no VRF row and Suggest never asks the model about one. Client: `pricingSheetHelper.isEligibleConfig(config, {calculator})` is
  false for it unless the caller is the calculator; `makePricingSheetHelper`'s `calculatorSurface` dep carries that, set by
  `PricingCalculator` ONLY (the BoQ pricing page never names it). `isCalculatorOnlyConfig` honours the key on hvac_vrf only --
  the client's mirror of the validator -- because the frozen v18..v28 assets still carry FA7's retired key on Insulation and
  many tests price them (honouring it everywhere declined those frozen configs: 58 frontend tests and 2 Python pins, measured). **Removal at VRF-4:**
  the key from the asset, `_CALCULATOR_ONLY_CATEGORIES` + `_validate_calculator_only` + the allowlist entry, the two return-line
  clauses in `config_is_eligible`, `isCalculatorOnlyConfig` + `CALCULATOR_ONLY_CATEGORIES` + the `opts` argument + the
  `calculatorSurface` dep, the calculator's flag; the parity block's projection then becomes the live config, and the harness's
  `calculatorHelper` is again the calculator's construction verbatim.
- **The delegated side door** (`extraction.build_items_spec` sections ask another category's questions with no eligibility
  test) is closed for VRF only because no config delegates a section to hvac_vrf -- pinned in `test_vrf_v56` 03 and in the mint.
- **R-RETIRE (2026-11-03 12:15 / 12:23):** "remove the 18Tr and 22 Tr ductable units from blue star from the catalog. these do not
  come as standard"; "leave these unpriced. no splitting" -- rmi-8eb521699247 (VFM-216A, 18.0TR, VRF sheet row 106) and
  rmi-8ee7b38ab8fc (VFM-264A, 22.0TR, row 105) are left out of v56, and the load's replace retires them (active 0, rows kept). No
  asset key or gate atom records an item retirement (v47's precedent): this paragraph, the commit and the plan entry carry it.
  Both brands' ductable ladders now end at 8 TR, and no `compose` key exists: a ductable above 8 TR refuses "capacity N is above
  the largest size on the sheet (8)".
- **The rules in config:** brand default Blue Star, amber, "no brand stated - priced as Blue Star" (R-BRAND (a); a stated sheet
  brand prices as that brand; the field stays a dropdown); the team defaults (2026-11-02) Cool Only, Top discharge, Standard
  compressor, FOUR-WAY cassette and remote Wired (R-SMALL), each an `absent_as_none` default (amber, no "*"); the central
  controller is Blue Star only: a Daikin pick prices as Blue Star with its own line (`value_map`); refnet one flat price per brand;
  "none of these" refuses, and an indoor unit whose type is not stated refuses with the item dropdown (no `family_when_none`);
  capacity in the family's own unit (HP outdoor, TR indoor / kit): the stated size, else the next size up, below the smallest the
  smallest, above the largest refuses; supply = ROUNDUP(cost_supply x (1 + supply_markup)), install = ROUNDUP(boq_install)
  (R-INSTALL "follow the sheet", R-ROUND). Daikin on a family it does not stock refuses by name (D-7).
- **VRF's own unit table:** ONE class, count, "Nos" first (the panel reads "How many in one Nos"); "Nos/Ro" counts as Nos with NO
  note line yet (QR-2 A: the "read as Nos" note is a REQUIRED VRF-2c item, before VRF-4); kg / kgs are LEFT OUT until VRF-2c
  (QR-3 A: a second class makes the Derivation tab's unit-rule line read "per metre and per square metre", fixed text in
  `itemListRuleOrder`); Set / Sets / Lot / per HP are in no class and refuse until VRF-3.
- **Not here:** the HP / TR / kW reader, the unit picker beside the typed box and the unit on each capacity option (VRF-2b; U2 A:
  in 2a the field reads "Capacity" and its sizes are bare numbers), the Misc four and the brand note for several / off-sheet
  brands (VRF-2c: a stated "Toshiba" refuses on both surfaces in different words, a named parity divergence until then), the
  outdoor split (VRF-3), BoQ rows live and the model questions (VRF-4).

**VRF-2b: A CAPACITY IN HP, TR OR kW IS READ AND CONVERTED THROUGH THE TWO VRF PRICING INPUTS; THE UNIT PICKER; THE MISC FOUR PRICE; THE BRAND AND Nos/Ro NOTES (owner R-CONV / R-INPUTS / Q3 / U2 A / CFM / RECON / QR-1..QR-3 / R-BRAND, 2026-11-01..04; HVAC v57).**
v57 = v56 with only `hvac_vrf` changed; `calculator_only` STAYS (VRF-4 removes it -- and, with it, the `calculatorSurface: true`
`pricingInputExamples.priceExample` passes). Every key below is optional and generic: a config that declares none is byte-identical.
- **The capacity reader -- `numbers.<n>.units`** (`itemListPricing.readCapacity`): `unit_attr` (each SKU's own unit attribute --
  VRF `capacity_unit`, HP outdoor / TR indoor, so the FAMILY's unit is read off the catalogue), `words` (unit -> spellings, matched
  right after the number), `base` (TR), `convert` (unit -> {input: the Pricing Input id, label}: factor = that unit per one base,
  read LIVE from the catalogue, the `rate_ref` shape), `refuse_words` + `refuse` (an airflow: CFM, CMH, m3/h). Rules: a number with a
  unit word is in that unit; a bare number in the PICKER's unit on a typed box, else the family's; the converted value rounded to 2
  decimals, then the ladder (the precision rule applies to it too: QR-2 A -- 1.3 HP = 1.04 TR lands on 1 TR, the line says so); an
  airflow-ONLY text refuses naming it ("capacity is stated only as an airflow (670 CFM) - ..."); beside a capacity it is set aside
  with a line ("459 CFM is an airflow - not read"; QR-1b item 4 A); two capacity units -> the family's, the other named in a line;
  neither the family's -> refuse; several values / ranges / brackets exactly as `readNumber` (the refusal quotes the row's words).
  **K5 (owner 2026-11-04 "Now, before push"; QR-K5a "option B"):** when the text OUTSIDE its brackets gives an airflow and NO
  unit-word capacity, and ONE bracket holds a capacity in the reader's units ("670Cfm Wall Mounted Type (2.0 TR)", "610Cfm Cassette
  Type (2.0TR) - 1-way"), that capacity is read, converted as usual, with the line "670 CFM is an airflow - not read; (2.0 TR) in
  brackets is read -> 2 TR" (`bracketedCapacities`); a bare number outside is named, never read ("1 outside the brackets is not
  read"); two bracketed capacities -> "several values"; none -> as before (airflow alone refuses, a bare number beside it is read). Only inside the `units` branch: a reader without `units` is byte-identical.
  Derivation line 10 adds "..., unless the row also gives a capacity in TR, HP or kW in brackets, which is read". Code only.
  Lines: "16 TR x 1.25 (HP per TR, Pricing Inputs) = 20 HP", "4 HP / 1.25 (...) = 3.2 TR", "45 kW / 3.517 (kW per TR, ...) x 1.25
  (HP per TR, ...) = 15.99 HP". The working carries them prefixed "capacity:"; the PANEL shows them as the capacity field's note
  (with the ladder: "... = 1.42 TR -> priced as 1.5 TR (next size up)"), not in the block's working.
- **The rewriter** (`matchStatedToOptionDetailed(stated, options, reader, readStated)`) reads the stated text through the same
  reader: "12 TR" on the outdoor options is 15 HP -> no option -> the ladder shows 16; never the option "12".
- **The unit picker (Q3 / U1 A)** -- beside the typed box only, on a reader declaring `units`; default the family's unit; stored as
  the item attribute `<id>__unit` beside the bare number (`UNIT_PICK_SUFFIX`); read ONLY on a typed cell (a model answer has no
  picker); a unit word typed in the box wins, with the line "you typed TR - TR is used, not the picker's HP" (only where the picker
  was set). **A pick drops the picker** (K3b / K3c, found in the cert): `applyItemEdit`'s `set_other(on: false)` and
  `set_attr(other: false)` delete `<id>__unit`, and a field WITH a picker sends ONE `set_attr` op from the panel's select (two
  `onEdit` calls in one handler apply against the same render's state, so the second drops the first) -- else a size picked
  from the list is read in the picker's unit. **Option labels (U2 A):** "16HP" / "1.5TR" (`optionLabels`), the option value stays the number.
- **`extra_kinds`** (Q2): further item kinds the block prices; `specKinds` / `kindIn` at every kind site; the ladder takes the
  family's own kind (`familyKindOf`); the validator's match_master_row / component_ref pins allow a listed extra kind only.
  ⚠️ MEASURED: the TS pricer prices a Misc family WITHOUT the key (its pipeline names its own kind; the wrong-unit refusal comes
  from the family's declared units) -- the key is load-bearing in the VALIDATOR and the unit-class projection.
- **The Misc four** (`hvac_misc_item`): Drain Pump 3,500 / 750 and BACnet Integration Controller 50,000 / 4,500 per Nos; Refrigerant
  Gas Filling (R-410) 1,020 / 350 and MS Angle Base Frame Structure 140 / 40 per Kg -- the Misc sheet's formulae (supply ROUNDUP(cost
  x (1 + supply markup)); install ROUNDUP(cost x (1 + install markup)), the gas its boq_install). The weight class: Kg, kg, kgs.
  The unit refusal names Kg (QR-1b item 2 A).
- **`unit_lines`** (QR-2 A): "Nos/Ro" prices as Nos with "unit 'Nos/Ro' read as Nos" (the row's unit note).
- **`defaults.<attr>.unlisted`** (R-BRAND (a)): a STATED value the attribute does not list -- several ("several brands stated
  (Daikin / Toshiba) - priced as Blue Star") or one off the sheet ("brand Toshiba is not on the sheet - priced as Blue Star") --
  prices as the default's value, amber (`DefaultedAttr.asWritten`). The v56 "Toshiba" parity divergence is gone.
- **The Derivation generator** (U7 A, QR-1b fixes): line 1 quotes a unit the category refuses ('Set' where 'nos' is priced) and
  lists the unit lines; a several-kind block (`extra_kinds`) names its classes in its words and reads "a kind is priced per Nos or
  per Kg - each kind has one rule, for the unit it is stocked in"; "Several brands, or one brand not on the sheet, are priced as
  Blue Star, naming the row's words"; "A capacity in TR, HP or kW that is not the item's own unit is converted first"; line 13's
  unknown-unit example skips a known spelling. Insulation, Piping and ADP lines are byte-identical (keyed on the config's keys).
- **The two inputs' reach** (`pricingInputReach.unitsConvertUses`, the Python twin `csv_exporter._units_convert_uses`): one use
  per family whose rule needs the number -> "VRF (10 uses)" each; READ by hvac_vrf with no SKU column -> the impact panel's
  `assembly_only` shape. **Worked examples (U6 A):** `impact_examples` item-list shape {id, name, items, unit, inputs}: priced by
  the product's compute as the calculator does, with the read and the SKU from `priceItemList` ("16 TR x 1.25 = 20 HP ->
  IVRFB-20TC / TCN"); `inputs` limits an example to those inputs' panels. VRF: two per input.
- **Not here:** the outdoor split, extras, Set / Lot (VRF-3); BoQ rows live and the model questions (VRF-4).

**VRF-3a: THE OUTDOOR SPLIT (HELPER AND STATED), THE AIRFLOW RANGE, SET = 1 PIECE, THE REFNET COUNT, LOT REFUSES (owner R-SPLIT (a) / (b) / R-SPLIT-RULE / D-1..D-8 2026-11-01, SHAPE Q2 / Q3 / LOT 2026-11-04 14:56, SET 17:00 / 17:37 / 17:39 / 18:49, QR-1 (a) 19:07; HVAC v58).**
v58 = v57 with only `hvac_vrf` changed (inside it only `list_spec.pricing` and `notes`); `calculator_only` STAYS (VRF-4 removes it and
the `calculatorSurface: true` it implies). Every key below is optional and generic: a config that declares none is byte-identical.
- **`compose.above_only`** (R-SPLIT-RULE "make the units add up exactly to the total; if no combination of stocked sizes does, use
  the smallest total above it"): `composeSize` drops every candidate below the stated value; the ranking is unchanged (fewest ->
  closest, now the smallest total above -> cost). Absent = two-sided (Insulation's 143 rows unchanged).
- **`split`** -- `families` (VRF: Outdoor Unit only; DUCTABLE "leave these unpriced. no splitting": every other family refuses
  above the largest as before), `stated`, `conditions` ({words, line}). Needs `compose` with `above_only` (validated). On a config
  with it, `compose` applies to the split families ONLY and NEVER as layers (the layers reader is skipped).
  - **The helper's split (R-SPLIT (b), D-1, D-8):** an item above the largest size of its RESOLVED variant (R-BRAND + the team
    defaults; after any HP / TR / kW conversion) is answered with `splitInto` (state blank: the pure pricer never prices it); the
    panel helper replaces it, at the `applyFamilyMerge` seam, with one REAL edit entry per line (largest first; each keeps the
    row's brand / variant answers, base and quantity) and computes the row again. VRF: `compose` {attr capacity, tolerance 34
    (the largest outdoor size, so the fewest-units split is always in reach), max_layers 6, cost_key cost_supply, above_only}.
    54 HP -> 28 + 26; 60 -> 24 + 24 + 12; 66 -> 28 + 26 + 12; 43.2 TR -> 54 HP -> 28 + 26.
  - **The hidden tag (Q3):** each line carries `ItemEdit.helper` (`HelperMark`: group, place, size, total, unit, exact, the
    variant's largest, the row's entry count after the split, the line as made, the entry it replaced, a stated split, the D-3
    words), kept by `decodeItemEdits`. While ANY entry of a row carries one, `splitAllowed` is not set and nothing splits -- its
    own lines, a re-compute, after an edit / remove / add, and the calculator's re-run of the seam (the parity feed carries no
    tag; the lines are at or under the largest, so they never split). A line that differs from how it was made reads "changed by
    you"; then the amber box ("You changed the helper's split. The helper will not split this row again ...") + the lines-vs-total
    note + `reset_split` ("Reset to the helper's split": every group's entry comes back, the row splits again). The size sits in
    the tag, so the field shows the helper's value, not a typed one. ADP's `family_merge` is untouched (its self-undo not copied).
  - **The stated split (R-SPLIT (a), Q2, D-2):** `readStatedSplit` reads ONE "+" chain -- "60 HP (18+18+24)", "26(14+12)HP",
    "20+18 HP", "14HP+24HP", "18+18+24" (calculator box and row text) -- into one line per module, each through the variant's
    ladder (next size up); it beats the helper; a module above the variant's largest refuses the row ("Module 30 HP is above the
    largest size on the sheet (28 HP) - this row is not priced; price it by hand"); a sum unlike the total written gets an amber
    note; "2# 12 HP" (working + standby) stays one unit (VRF-4). The 5 rows v57 priced silently as ONE unit at the total are gone.
  - **D-3:** a condition the row states ("at least 20 HP each", "Single module", "Single ODU", "as per Site Conditions") is quoted
    in an amber note; the split still follows the rule.
- **R1 (board 10):** in `readCapacity`'s `units` branch a bare number followed by "-", an en dash or "to" and an airflow number
  is that airflow: "1700-1800cfm" refuses "capacity is stated only as an airflow (1700-1800 CFM) ...". Readers without `units`
  are byte-identical.
- **`per_set`** (SET 17:00 "1 set = 1 piece is valid for everything except refnets"): `units` (Set, Sets -- they also sit in the
  count class, so the row prices), `qty_label` ("Pieces in one Set of this row", default 1 amber, editable), `bar` (orange, above
  the card) and the ringed "Unit Set · Qty q". The calculator's Row unit offers Set after Nos.
  - **`counted`** (refnets; 17:00 "outdoor refnets = no. of ODUs -1 indoor refnets = no of IDUs -1"; 17:37 "+- 10%", "the user
    should also be able to change the qty"; 17:39 "+-10% or +-1 piece, whichever larger"; 18:49 "just round up ... give
    appropriate note"): three typed fields per refnet on a Set row (what the row covers; outdoor / indoor unit counts); E = the
    sum over the sides covered of (count - 1); W = max(10% of E, 1); the BoQ quantity q: |q - E| <= W -> 1 piece per Set; q < E - W
    and E / q >= 2 -> ROUNDUP(E / q) pieces ("ROUNDED UP to 13 pieces in one Set. 2 Sets x 13 = 26 pieces, 1 more than the 25
    expected - check."); else, or a count / q missing -> no pieces: the box blank and ringed red, the bar red, the row withheld. A
    typed pieces value wins. `countedPieces` is pure; the panel reads q from `ctx.quantity` (`buildRowContext`: the row's
    `qty_total`), the calculator from its own "BoQ quantity of this row" (`ROW_QTY_OVERRIDE_KEY`, shown only on a Set row with a
    refnet; QR-1 (a), U9).
- **`lot_units`** (LOT "Refuse + review list"): Lot, LS, Job, per HP, "complete system" (in no unit class) refuse with the config's
  line naming the unit as written, under a red bar; the calculator cannot state Lot (cause C in the parity harness). The unit
  refusal now reads "per Nos, per Set or per Kg".
- **Derivation:** the capacity ladder line names the helper's split (Outdoor only); line 10 adds the airflow range; six lines
  are added last (stated split, D-3, never split again, Set = 1 piece, the refnet count, Lot). VRF's guard: 20 titles.
- **Not here:** extras from other sheets and the blank-quantity hold (VRF-3b); the model questions, W+S, go-live (VRF-4).

**VRF-3b: THE EXTRAS A UNIT'S PRICE INCLUDES (COPPER / INSULATION / CABLE FROM THE OTHER SHEETS), THEIR PRICING INPUTS, LOT IN THE CALCULATOR, PER-FIELD UNDO (owner O-5 / O-6 / B / SHEETS 2026-11-03; 2026-11-05 11:30-14:56, boards 12-15; ANSWER 1 VRF3B-4 = (a) 15:35; ANSWER 2 VRF3B-6 = (b) 16:07; HVAC v59).**
v59 = v58 with only `hvac_vrf` changed (`list_spec.pricing.extras`, six `impact_examples` with `includes`, `notes`) plus 29 NEW
single-factor HVAC Pricing Inputs; `calculator_only` STAYS (VRF-4 removes it, the `calculatorSurface: true` it implies, and reads the
model's include flags). Every key is optional: a config without `extras` is byte-identical (the replay: 0 moves).
- **`extras` is NOT `list_spec.sections`.** A section prices in the OWNER ROW's unit ("Copper is not stocked per 'Nos'") and resolves
  same-discipline only. `withExtras` (pricingSheetHelper.ts) runs after `computeItemListOwn` and prices each line PER METRE by its
  target's OWN path -- Piping / Insulation through `computeItemListOwn` with unit "mts", the cable through the helper's own `compute`
  on Electrical's `wiring_cabling` (read only; `CableRate`) -- then per Nos = length x the per-metre BoQ rate, ROUNDED UP, x "How many
  in one Nos of this row" (default 1, amber). The row's quantity plays no part (11:56 "per unit only...qty has no bearing").
- **Who carries them:** `extras.roles` -- the indoor / outdoor unit families (each split module its own unit); accessories never;
  only on a row in `row_class` (count: Nos / Set), never a Lot or Kg row. **Which:** `includes` copper / insulation (needs copper,
  "Insulation needs copper piping") / power / comm -- the calculator's tick boxes (`EXTRAS_INCLUDES_KEY`); a BoQ row reads the
  row's `includes` cell (VRF-4's model flag; a fixture today). Lines in order: copper supply, copper return, insulation on each
  copper line, power cable, communication cable.
- **Bands (after conversion; an edge belongs to the band below; the STATED size, a ladder hop's `requested`, not the rung):**
  pipes indoor <= 4 TR / > 4; outdoor <= 12 HP / > 12..20 / > 20. Power indoor <= 4 TR / > 4..8 (above 8: "No default for this
  size (10 TR) - pick a cable spec."); outdoor <= 8 HP / > 8..14 / > 14. Communication: every unit.
- **Sizes:** a typed size in mm or inch ("1.125 inch", "15 mm") is REPLACED by the closest stocked size (13:53 "show the one used");
  the insulation sits on the closest Insulation pipe size to its copper line ("22.23 mm (follows the copper line)"); its length
  follows the copper line's. **K1b (ANSWER 2):** every choice is its own catalogue's -- the copper line's item (Change item: any pipe
  Piping stocks) and every size of it; the insulation's item / cladding / thickness Insulation stocks on that size (default Nitrile
  Rubber, No, 19); the cable's conductor / armour / cores / size Electrical stocks (default copper, unarmoured, the input spec).
- **Tags:** amber "default (Pricing Inputs)"; blue "picked by you"; "from the BoQ" (`extra_<line>_<field>` on the model item --
  VRF-4's path); "follows the copper line". **Blank (B):** an empty default / an unreadable size / a cladding or cable not stocked /
  a blank length or count holds THAT line red with what it needs ("Size needed. ... Pick a size, or fill the table."), the per-metre
  rate kept where known; `rowPriced` false, "n of m items need a person" (`lineCount`), Use this value off.
- **Removal:** the x on an extra (never the unit) records it in `ItemEdit.extras.removed` -- the HIDDEN TAG; copper takes its
  insulation; a removed split module takes its extras; "You removed: ... [Put it back]" + "The helper will not add removed extras
  back on its own. The row prices without them." Nothing re-adds a removed line.
- **Pricing Inputs (board 14):** ONE single-factor input per table cell (a band's `input` is the id PREFIX: `<id>_supply_mm` /
  `_return_mm` / `_insulation_mm`; `<id>_cores` / `_sqmm`; `vrf_extra_copper_length_m`, `vrf_extra_cable_length_m`) -- because the
  Pricing Inputs CSV / grid carry a FIXED value-column list (`csv_exporter.PRICING_INPUT_VALUE_COLUMNS`): no new column anywhere.
  `config_validation.extras_input_ids` is the ONE list (the used-by walk `csv_exporter.pricing_input_used_by` counts it, so a delete
  / rename of one in use is refused; the TS twins `extrasUses` / `pricingInputUsedBy`). The badge counts the VRF units an input
  sizes or CONVERTS (`InputReach.assemblySkus`; vrf_hp_per_tr / vrf_kw_per_tr no longer "0 items" -- ANSWER 1), listed under "Where
  used" in the assembly-only panel; worked examples VRF-5..10 carry `includes`; a pipe-size cell snaps to the closest Piping size in
  the panel and the grid; `VrfExtrasTables` shows the two tables above the grid. **The loader upper-cases an item's `material`**
  (Electrical's normalisation, every item): the cable inputs carry "COPPER".
- **Per-field undo (14:20 / 14:56):** the attribute fields already had it (`undo_attr`); the quantity box (`undo_qty`), the refnet
  count fields and every extra field (`extra_undo`) now do -- panel and calculator (one component).
- **Lot in the calculator (01:15):** `unitChoicesOf` offers `lot_units.units[0]` LAST; the red bar as on the panel; the items are kept.
- **The worked examples on the Rate Master page (cert fix C11):** the page holds ONE discipline's configs and items, but VRF's
  cable prices by Electrical `wiring_cabling`; `pricingInputExamples.exampleCrossTargets` names the extras' cross-discipline
  targets and `RateMasterPage` fetches their configs and items into an EXAMPLE-ONLY map (`exampleConfigs` / `exampleItems`, used
  by the panel's examples only) -- the reach walk, the badges and the used-by counts keep the page's own discipline. Without it
  every VRF example read "Does not price today".
- **Validation:** `_validate_extras` (shape, the words with their placeholders), `extras_problems` (targets are item-list configs of
  this discipline offering and stocking the family; the 29 inputs exist; the cable's discipline differs -- read only), run by
  `validate_delegated_sections` with `only` = the categories being written (a corpus check never re-judges the others). Derivation 13e (5 lines).
- **Not here:** the model reading "included" and go-live (VRF-4); the H2 merge.

**VRF-4: THE MODEL READS VRF ROWS; THE SWITCH-OFF; BORROWED FIELDS THROUGH THE SOURCE'S OWN RULES; THE W+S BAR; REFNET COUNTS FROM THE SHEET (owner Q1 A "removed at VRF-4"; D-10; 2026-11-06 q1-q5; R-WS / D-5 option D / D-9; BORROWED "option a" + 09:50; HVAC v60).**
v60 = v59 with only `hvac_vrf` changed: `calculator_only` removed (declared in the mint's `intentional_removals`), the 20 VRF-4
questions, `second_opinion: true`, and the pricing keys below. Every key is optional: a config without them is byte-identical
(the replay: 0 moves on the 18,106 old rows).
- **`second_opinion` is TRUE on hvac_vrf (q5, for the sample) and MUST be switched off before any deploy.**
- **The switch-off.** `config_validation`'s allowlist entry, `_CALCULATOR_ONLY_CATEGORIES` and `_validate_calculator_only`, and
  `extraction.config_is_eligible`'s clauses are gone; `pricingSheetHelper.isEligibleConfig(config)` takes one argument
  (`isCalculatorOnlyConfig`, `CALCULATOR_ONLY_CATEGORIES`, `Deps.calculatorSurface` are gone). VRF rows join Suggest and the BoQ
  panel through the one predicate. The frozen v56-v59 `hvac_vrf` configs are refused by name, as 12d-2's retired keys are.
- **Questions.** Per ITEM: `includes_copper` / `_insulation` / `_power` / `_comm` (Yes / No); the copies `extra_copper_size_as_written`,
  `extra_insulation_thickness_as_written`, `extra_cable_spec_as_written`, `extra_length_as_written`, `working_standby_as_written`,
  `brand_as_written`, `set_contents_as_written`; `set_covers`. `capacity_label` is NOT asked (the SKUs still carry it: `label_attr`
  may name a catalogue attribute definition). `_validate_vrf4_reads`: every answer the pricer reads must be a declared question of
  the right type -- `parse_item_list` drops an undeclared item key silently.
- **Per-item reads (`extras.from_model`).** On a BoQ row the includes come from the MODEL ITEM (`boqExtrasOf`), never the row cell;
  split modules inherit their item's flags; the calculator keeps its ticks. The copied words feed `extra_<line>_<field>`: a pair
  "12.7 / 6.4" is supply / return (`splitAsWrittenPair`); "4C x 10" / "4 core x 10 sqmm" -> cores + sqmm (`readCableSpecWords`).
  A line read from the BoQ is tagged "from the BoQ", under O-5's note (`extras.lines.boq_note`: "The BoQ says this unit's price
  includes ... Each is priced below by its own sheet's rules.").
- **Borrowed fields (K2).** A size or spec the BoQ states (or the pricer types) is priced by the SOURCE's own rules, never snapped
  on the VRF side: copper -> Piping's `computeItemListOwn` as a typed entry (its rung and note, "14 mm -> priced as 15.9 mm (next
  size up)", or its refusal "above the largest size on the sheet (47.6)"); insulation -> ONE Insulation call on the copper size AS
  READ (mirrored, as Piping's section does), thickness as stated (next size up: 20 -> 25; layers); cable -> Electrical's own match
  and its sentence ("no match for these attributes"), with no VRF stocked pre-check. "Closest" stays ONLY for the Pricing Inputs
  defaults and the grid snap. VRF's declared defaults (the Pricing Inputs sizes / specs / 30 m; Nitrile, cladding No, 19 mm) always
  win over any Piping / Insulation / Electrical default (owner 09:50).
- **Working + standby (`working_standby`).** Only the model's `working_standby_as_written` (W+S, 1W+1S, N+N, 2N+N, "working +
  standby") raises the solid red bar ABOVE the card ("WORKING + STANDBY - THIS RATE IS FOR 1 UNIT ONLY ...", D-9) with the unit and
  quantity ringed; one unit is priced, never doubled; never on a standby-only row ("(Standby)") or a heading's mention.
- **Refnet counts (`per_set.counted.from_sheet`).** On a per-Set refnet row the panel fills the outdoor / indoor counts from the
  sheet's VRF unit rows (the model's item x the row's BoQ quantity; `sheetUnitCounts` over `ctx.rowQuantities`), with a note naming
  the rows ("row 14 x 1, ... row 26 x 2"); editable; no rows -> blank with a note. A stated split row counts as ONE outdoor unit.
  `set_covers` left blank refuses until the pricer picks what the row covers.
- **Brands (`defaults.brand.unlisted.from_attr`).** Several makes, or one make the catalogue does not list, stand in for the choice
  (priced at the default, the note quotes the row's makes); one listed make fills a blank; a listed choice is kept.
- **Partial runs.** A scoped `_suggest_worker(only_rows)` run on a sheet with no complete run stays partial (active 0): the editor
  does not adopt it, the product writes its "BoQ suggest run halted (partial saved)" Error Log record, and the sheet shows "Rate
  suggestions stopped early ... Resume run" -- **Resume is a whole-sheet paid run.** The category gate lives in the endpoint
  (`_guard_suggest_gate`), not in the worker.
- **Derivation / panel (U7 / U8).** `itemListRuleOrder`: the W+S line, includes per item, refnet counts from the sheet, the Lot
  detail, the source-rules sentence. The Pricing Input panel title shows the where-used count of an assembly-only input; "today 30"
  reads "was 30"; the removal banner says "(and its insulation)".
- **Not here:** reading what a Lot holds (the Lot / per-HP refusal text still says "read at VRF-4"; the per-HP bar is titled "PRICED
  PER LOT"); the full-population run (VRF-5; owner 2026-11-06 14:25: it may use "Override the check" on a gate-closed sheet).

**VRF-5: ACCESSORIES ARE THE UNIT'S OWN LINES (+ THE OWN-ROW SAFEGUARD); THE CABLE-WORDS DEFAULT; SIDE BELOW THE SMALLEST TOP UNIT; SEVERAL MAKES; SUPPLY-ONLY / INSTALLATION-ONLY (owner 2026-11-06: R1 18:14-18:21 + SAFEGUARD, ANSWER 4-6 / 9; R2 "yes"; R4-R8; R5 "2 ok"; F2; HVAC v61).**
v61 = v60 with only `hvac_vrf` changed plus 13 new `hvac_pricing_input` items. Every new key is optional: a config without it is
byte-identical (v60 and older unchanged; the replay: 0 moves on the old rows).
- **`second_opinion` stays TRUE on hvac_vrf and MUST be switched off before any deploy.**
- **Accessories (`extras.accessories`, R1).** MS frame / gas charge R-410 / MCCB per OUTDOOR unit; drain pump / remote / refnet per INDOOR
  unit -- each its own OPTIONAL line under the unit (like the four extras; each split module its own unit). Quantity: typed > the BoQ's
  (`includes_<id>_qty_as_written`, tag "from the BoQ") > the Pricing Inputs default (amber): frame `vrf_acc_frame_outdoor_<band>_qty`
  30 / 45 / 60 Kg, gas `vrf_acc_gas_outdoor_<band>_qty` 3 / 5 / 8 Kg (bands = the cable bands: <= 8 / > 8-14 / > 14 HP after conversion),
  `vrf_acc_<id>_per_indoor` 1. A VRF family prices by VRF's own rules in its SKU's unit (Kg / Nos), figures = ceil(qty x per-unit rate);
  the remote is Cordless unless the row says wired / corded (a field the pricer can change). The MCCB is BORROWED from Electrical's
  db_switchgear by its own composite rules (`electrical.template` "{amp}A FP MCCB", the rating `vrf_acc_mccb_outdoor_<band>_amp` 40 / 40
  / 63; the other slots answered "None" / "0" via `electrical.fill`); an isolator the row names prices as the default MCCB, said in the
  working (`electrical.alias`). **A line that cannot price (no catalogue match, a default 0 / unset: "default needed - set it in
  Pricing Inputs") is a note: it never blocks the unit** (`ExtraLineView.optional`; `badExtras` skips it).
- **Folding (R1).** On a row whose ITEM 1 is a unit (`extras.roles`), every further UNTOUCHED MODEL item whose family is no unit role is
  folded off the row before pricing (`foldedModelItems`): an accessory family becomes that accessory included on every unit of its role;
  anything else ("none of these", a family-less item, a controller) is one point in the `extras.folded` note. A row whose ITEM 1 is the
  accessory prices as before; the pricer's own item / a changed family / a split line is never folded.
- **The SAFEGUARD (`extras.safeguard`; ANSWER 9 "lets restrict on same sheet").** For EVERY extra (the four + the accessories) the model
  answers WHERE the inclusion is stated (`<includes q>_where`: Row / Heading / Note) and its wording (Price / Scope). Row -> added, no
  review. Heading / note (or no answer) -> added UNLESS a line item of the SAME SHEET whose run category belongs to the row's own
  discipline (HVAC) quotes that item on its own row (`ownRowQuotes`: the include's `words` / `not_words`, or its `families` as the
  row's model item 1; never the asking row, never a unit row) -> not added, the point names the row(s). Either heading case shows
  "This row may include extras - please review" with what / why. Rows of an Electrical (or any other discipline's) category never
  count; another sheet's rows never count (an open item: 00049 Hi-Side vs Lowside, 00012). The run's row categories ride beside the
  extraction map (`ROW_CATEGORIES`), never on the row objects.
- **F2 (`extras.lines.cable_words_default`).** A cable the BoQ (or the pricer) names in words with no size takes the band's default spec;
  a stated armour / conductor word sets that attribute (`readCableKindWords`); a stated length is used (`readLengthRange`: "5-10 m" ->
  10, noted); the spec's note says which came from the BoQ and which is the default. Never "Size needed" while a default exists.
- **R2 (`defaults.discharge.below_smallest`).** Discharge NOT stated + the outdoor unit's capacity below the smallest Top SKU of its
  brand and variant (read after R5 settles the brand) -> Side (the ladder picks the next size up on Side), the line naming that
  smallest Top size. A stated discharge always wins.
- **R5 (`defaults.brand.unlisted.several_rule`).** Several makes stated -> Blue Star if it is one of them; else the first stated make the
  catalogue STOCKS FOR THAT ITEM (its family and kind); else Blue Star with "none of the stated makes (...) is in the catalogue". One
  make stated keeps the VRF-4 rule.
- **Scope (`extras.scope`, R4-R8).** Asked per item (`scope`; the list mode asks no row-level question), the row takes the first item that
  answers; the calculator has the "BoQ scope" choice (`SCOPE_OVERRIDE_KEY`). Applied LAST to every line of the row (`withScope`): supply
  only -> install 0; installation only -> supply 0, install = the line's FINAL install (after every markup / rounding) x (1 +
  `vrf_install_only_uplift`, 0.5), rounded up to the rupee once per line, the working in the note; a line with no install rate or the
  uplift unset refuses the row. Rows that state no capacity ("Installation Charges - VRF Indoor - Cassette") refuse "no capacity
  stated" (owner QR-1.3).
- **The calculator (K2).** On a config with `extras` a unit the pricer picked that is a unit of the category is kept even when the item
  is not stocked in it, so it refuses with the panel's sentence (an MS frame on a Nos row); every other config keeps 12c-S's rule.
- **Pricing Inputs (U6).** The 13 inputs are read by hvac_vrf (`config_validation.accessory_input_ids` -> the used-by walk; TS twin in
  `extrasUses`), shown in the Accessories table of the VRF defaults (`extrasTablesOf` / `VrfExtrasTables`) with the uplift as a
  percentage, each with two worked examples (`impact_examples` VRF-11..20).
- **Derivation:** seven lines (accessories, folded, safeguard, cable words, Side, several makes, scope). The per-HP refusal bar reads
  "PRICED PER HP" (`lot_units.bar_by_unit`); the "read at VRF-4" text is gone. F5 (an automatic split's note) did not reproduce: the
  note already exists.

**VRF-6: THE REMOTE'S TYPE, EVERY UNADDED EXTRA SAID, THE OWN-ROW CHECK BY CATEGORY, SPLITS, CABLE FACTS PER ITEM, ACCESSORIES FOLLOW THE UNIT'S MAKE, THE FRAME / STAND ITEM, GAS KG = HP, MCB + ELCB BY THE HP SCHEDULE, THE READING RULES (owner rulings 2026-11-08 / 09 F1 / F3 / F4 / F8 / F11 / F12, Q1-Q8; team 10:41-10:45; pre-VRF-6 1-13 13:02-13:45; QR-1 18:25 + ANSWER 4 / 5 18:52 / 19:32; HVAC v62).**
v62 = v61 with only `hvac_vrf` changed, plus: 9 `hvac_pricing_input` rows retired (the Kg frame / Kg gas / MCCB band defaults), 14 new
ones, and ONE new `hvac_misc_item` "MS frame / stand for ODU" (Nos, BCS 4,000 / install 0, supply markup 40% = 5,600 / 0). Every key
is optional: a config without it is byte-identical (the 1,400 stored VRF rows priced under v61 with the VRF-6 code: 0 differences).
- **`second_opinion` is FALSE on hvac_vrf (owner 2026-11-09 18:52: "from now onwards we will keep it off even for testing new
  categories" -- the STANDING RULE for every category; the VRF-6 run made 0 second-opinion calls).**
- **F1 remote (`accessories[remote].choice.first_words / model_attr / read_notes`).** Typed > the ambiguous spellings ('corded or
  cordless', 'cordless/corded', 'corded less' -> Cordless) > the model's own `remote_type` > the words ('corded' / 'wired' alone ->
  Wired; 'cordless' / 'wireless' -> Cordless) in the row, its notes, its headings and their notes > Cordless (tagged default). A plain
  'cordless' never beats the model's answer (00003: the heading notes name corded for ductables and cordless for cassettes).
- **F3 (`safeguard.lines.not_added` + `role_<role>` / `no_extras` / `also_own_row`).** An include the item cannot carry is a review
  point with its reason (outdoor units only; indoor units only; no extras on a controller / AHU kit -- interim, Q-pre 2; insulation
  needs copper) and, where the sheet quotes it, those rows; the same for a calculator tick ("stated in your tick").
- **F4 (`safeguard.match: "category"`, own-row `categories` / `category_words` / `category_not_families`).** The sheet's rows carry
  their run category (`ROW_CATEGORIES`) and a rate-editable Preamble the run read is kept (`sheetLinesOf` flags Preambles; 00234 r55).
  A row of a rule's category counts (copper: hvac_piping unless the model read a non-copper pipe -- QR-1 Q4; insulation:
  hvac_insulation, or a piping row whose words say insulation; cables: hvac_cables); a row of the asking row's own category counts by
  its item-1 family; WORDS only for an uncategorised row (the remote's words now need 'remote control' / 'handset': 00131's starter
  rows 'remote operation' are not remotes). Electrical-category rows stay out (owner 18:50).
- **F8 (`split.stated_times / split_over_top / pair_first / many_line`).** '24HP (12HP x 2NOS)' / '12 HP x 2 Nos' read as n equal
  modules (`readTimesSplit`); a written module above the variant's largest single unit is split by `composeSize` (00175 r17: 24 ->
  12 + 12), never refusing; no single SKU at the stated size -> the single that covers it (next size up, a combination SKU counts)
  STANDS unless a covering PAIR is cheaper, then the cheaper pair with the least excess, ties cheapest (`pair_first.mode:
  "single_unless_cheaper"`, `max_units: 2`, `coveringSets`; owner QR-1 Q3 final 19:32 "option b", after "least excess" (18:25) and
  "singles + pairs" (18:52) were superseded). 00131 r17 26 HP -> 20 + 6 (cheaper than the 34 HP SKU); 00098 r15 16.25 HP -> one 18 HP
  (10 + 7 has less excess but costs more); a Blue Star 9 HP keeps one 10 HP; a cost nobody read never proves a pair cheaper. The note
  names the pick, its excess and both costs (`splitInto.why` -> `HelperMark.why`); `single_line` says why the single stood; 3+ modules
  noted. Above the largest single the VRF-3a split stands (fewest units -> least excess -> cheapest = the owner's "no single covers" rule).
- **U11 next-best toggle (owner 18:52, K1c; capped at TWO by K1d, owner 23:51 "only 2, the one which gets selected and the next
  best option").** On a unit whose stated size no single SKU matched, the panel and the calculator show "The helper's pick: 20 + 6 HP
  for the BoQ's 24 HP" and ONE toggle, "Next best option" / "Back to the helper's pick" (`rankCover` applies the Q3 rule twice,
  `COVER_OPTIONS_MAX = 2`; `cover_option`; `ItemEdit.cover`, kept by decode; "Reset to the helper's split" drops it). The chosen
  option re-prices the row's lines and says "Next-best option (chosen by the user): 20 + 8 HP = 28 HP, 4 HP over the BoQ's 24 HP; the
  helper's pick was 20 + 6 HP." The automatic price never changes.
- **Per-Kg frame rows (K1e, owner 2026-11-10 00:07; team rule 11-08 10:45 "a row quoting frames per Kg keeps the per-Kg item").**
  `prepare.family_by_unit` also routes BACK: its target item (the Nos-only "MS frame / stand for ODU") read on a row of a unit class
  the target is not stocked in but the source is (Kg) prices on the source item (MS Angle Base Frame Structure), with the rule's
  note (00009 r80, 00102 r22, 00380 HVAC-3F r268). No config key; the stored answers suffice.
- **F11 (`lines.length_per_item` / `length_cable_words` / `length_pipe_words` / `cable_kind_always` / `drain_cable_words` /
  `drain_cable_note_words` / `power_cable_words`).** A length inside the cable's own words is that cable's only (00073 r51: the 3 m cord;
  copper / comm keep 30 m); 'AL' / 'Alu' = aluminium (`readCableKindWords(..., {abbrev})`) and the BoQ's armour / conductor apply even
  where a size is stated; cabling the BoQ ties to the drain pump is not the power cable (also from a note when no cable words were copied).
- **F12 (`follow_unit_brand`, `prepare.same_as_outdoor`).** A remote / refnet / drain pump line takes the unit's brand where stocked,
  else the default with a note (no Daikin drain pump -> the brandless Misc pump, noted); "make same as outdoor" -> the first outdoor
  row's make that resolves (Blue Star if listed, else the first make stocked for Outdoor Unit) into `brand_as_written` and `brand`.
- **TEAM (10:41 / 10:45).** Frame: `accessories[frame]` = the new Nos item, `vrf_acc_frame_per_outdoor` 1 per module; a frame row
  quoted per Nos prices on it (`prepare.family_by_unit`; 00210 r29 / r30). Gas: `qty_per_size` = the module's priced HP x
  `vrf_acc_gas_kg_per_hp` (1). MCB + ELCB: two accessories reading the one `includes_mccb` answer, `electrical.match` (db_switchgear by
  attributes: MCB / FP / curve C; RCCB / FP / name '300 mA' = the ELCB, owner QR-1 Q1 "RCCB is same as elcb" / Q2 "C curve") and `electrical.schedule` (12 rows
  `vrf_acc_mcb_elcb_<hp>_amp`: 16 / 20 / 20 / 25 / 32 / 40 / 40 / 40 / 63 / 63 / 63 / 63 A for <=5 / 6 / 8 / 10 / 12 / 14 / 16 / 18 /
  20 / 22 / 24 / 26 HP; above the last row -> 63 A); the smallest stocked rating at or above it, noted when it steps up (16 / 20 A -> 25
  A; ELCB 32 -> 40 A); 'isolator' -> the set. Never on an indoor unit (F3 says so).
- **Q1 (`builtin`)** built-in drain pump: added + review point. **Q5 (`scope.conflict`)** a 'Supply of' row under words saying the rates
  include installation: supply only when the sheet has an installation-only row of the same item-1 family (named), else supply +
  installation, noted. **Installation-only (`scope.supply_row`, `install_only_normal`)**: the uplift only when the sheet has no supply
  row of that family; else the normal install, the row named, shown as the scope option "Installation only (supply quoted on another
  row)" -- the calculator's way to price the same. **Q6 (`prepare.row_cooling`)** the row's words win over a heading's (every heading's
  notes: `rowAncestorNotes`), noted. **Q7 (`safeguard.note_wins`)** a 'cabling ... quantified separately' note wins. **Q-pre 4 / 7**
  (`prepare.family_words` / `attr_words`): ON/OFF controller -> Touch Screen + note; CSU / ceiling suspended -> Ductable; 600 x 600 /
  2' x 2' -> FOUR-WAY COMPACT; '1 way' in a heading -> ONE-WAY. **Q-pre 11 (`safeguard.control_wiring`)** -> comm cable + note.
  **Q-pre 13 (`safeguard.lines.copper_usual`)** copper added from a heading / note -> review point. `prepare.spaced_decimal`: '6 .3TR'
  = 6.3. **`two_capacities`**: "no capacity stated" on a row whose text states two -> "two capacities stated (a / b) - pick one".
- **Questions:** the same 53; `item` gains the new family; notes of `item`, `remote_type`, `way`, `includes_gas` (full / first / initial
  charge = Yes), `includes_mccb` (breakers / protection = Yes), `includes_power` (drain-pump cabling is not it).
- **Pricing Inputs (U9):** the Accessories table shows the frame per module, gas per HP and the MCB + ELCB schedule ONCE (12 rows,
  `pricingInputReach.extrasTablesOf`); reach: the schedule row's units by HP. Worked examples VRF-11..16 replaced by twelve (one per row).
- **Validation:** each new key refused by name when malformed (`config_validation`: `_validate_prepare`, `_validate_vrf6_extras`, the
  accessory / safeguard / scope / split branches); `accessory_input_ids` reads `qty_per_size` and the schedule inputs.
- **Derivation:** 13 lines (v61's 33 + 13 = 46), each gated on its key.
- **Not here:** F2 parenting (the BoQ user's), EA-7 note depth (open), Piping / Insulation pricing, the develop / H2 merge; the team's
  extras Excel (Q-pre 2 stays interim).
- **Live-catalogue pins (VRF-6 lesson).** The pin search reads files; a test that compares the LIVE config / counts with an asset
  (`test_vrf_vNN` 07-09 "live", `test_piping_v34` live_04, `test_rate_master` co_f1_12 / sv_01 input and Misc counts) fails only
  AFTER the load. Run the asset's live tests right after loading, before the commit; those pins move by the same mechanical rule.

**VRF-7: A STATED DISCHARGE WINS, HEAT-PUMP WORDINGS, ARMOURED ONLY WHEN STATED, A LENGTH PER ITEM, THE CONTROL-WIRING RULE DROPPED, STEP-UP NOTES, THE OWN-ROW CHECK FOR EVERY EXTRA, NOTES THAT QUOTE THE BOQ, A STATED MODULE SETUP, OPTIONAL REMOTE / INDIVIDUAL CONTROLLER, FRESH AIR BEATS CSU, STARTER-PANEL AND WIRED-REMOTE NOTES (owner rulings 2026-11-10 01:30-01:53 from the VRF-6 review; QR-2 (a); HVAC v63).**
v63 = v62 with only `hvac_vrf`'s `list_spec` changed (no item, no Pricing Input). Every key is optional: a config without it keeps
VRF-6's behaviour (the A1 fix below is the one code-only change).
- **A1 (regression fix, code only):** the "smallest Top" lookup (`below_smallest`) narrows the SKUs by the FAMILY's own choices
  (`families[f].needs`) only - a remote type the model put on an outdoor unit had emptied the Top list, so the Side step never ran.
  **`prepare.discharge_words`** (owner 01:53): "top / side discharge" (any spelling of discharge), "top / side throw / blow"
  anywhere in the row's chain - the row and its notes FIRST, then each heading up with its notes - sets the discharge when the model
  gave none, noted; a type not stocked at that size -> the ladder's next size of that type. Side-first applies only when nothing
  states a type.
- **A2 (`from_model.armoured` + `prepare.armour_words`):** the model answers armoured Yes / No per cable; "armoured" in a chain clause
  that names a cable (and not "unarmoured") sets that cable's answer (a clause naming communication / control / signal is the comm
  cable's), only when that cable is included, noted with the clause; else unarmoured.
- **A3 (`from_model.length_by_item`):** power / comm / copper read ONLY their own length answer; the shared `length` question is gone
  (insulation follows its copper); a line with none takes the default length with the field note `lines.length_default`.
- **A4:** v63 drops `safeguard.control_wiring`; the comm line follows the model's `includes_comm`, whose note says a fault /
  breakdown sentence is not scope and that every chain level counts (the payload already carries the grandparent, EA-7).
- **A5 (`prepare.heat_words`):** "cooling/heating", "cooling or heating", "cooling as well as heating" -> Heat Pump on an outdoor unit
  unless the row itself states Cool Only / Cooling Type; `row_cooling` also reads those words as a heading's heat-pump statement, so
  the override note appears (00144 r33). **A6 (`electrical.match.step_up_note`):** each breaker step-up is a review note
  "<label> - <n> HP: schedule says <a> A - not stocked; <b> A used".
- **B7 (`safeguard.own_row_always`):** the own-row check (F4 rules unchanged: same sheet, category first, words for uncategorised rows)
  runs for EVERY extra wherever the inclusion is written, the row itself included; added or not, the row says so. A built-in pump
  with the sheet's own pump row is NOT added.
- **B8 (`safeguard.words_suffix` + `lines.added_q / excluded_q / not_added_q`):** per include the model copies the BoQ words
  (`includes_<x>_words`); the note quotes them (clipped) and says where they sit - found in the context's `chainRows` (`rowChainOf`:
  "this row", "note row n", "heading row n", "sheet note row n"; `locateWords`), else the model's Row / Heading / Note. Without
  words the VRF-6 line stands.
- **B9 (`prepare.stated_setup`):** a module make-up the ROW (or its own notes / the model's `module_setup_as_written`) states -
  "16HP+16HP", "minimum 2 units of at least 20 HP each" - is followed before the split rule when every module is stocked for the
  unit's make and cooling (the capacity is rewritten "40 HP (20+20)" and the stated-split path prices it); not stocked -> the split
  rule + `not_stocked` (QR-2 a: 00267 r14 Daikin Heat Pump 16 HP not stocked -> the 34 HP single). A heading's "a + b" is never read.
- **B10 / C13 (`prepare.implied_includes`):** "with/without ... remote ..." and "individual controller" set includes_remote = Yes on
  an INDOOR unit, with the words and where they sit, noted; the own-row rule still applies.
- **B11 (fresh air beats CSU):** two family rules ahead of the CSU rule, on a Ductable item only - 'TFA' / 'treated fresh air' /
  'fresh air unit(s)' in the ROW (`in: "row"`), and only the phrases in the unit's OWN heading (`in: "parent"`: the row + the parent
  heading's description and notes); the CSU rule's `unless` reads the same narrow text; a family an earlier rule set is never
  re-labelled. A 'TFA' further up, or in a heading that lists "cassette, ductable & TFA units", changes nothing (K1b, measured on the
  stored rows: 147 false moves before, 0 after).
- **D1 (`accessories[mcb].note_words`):** a unit-mounted starter panel's fused switches keep the MCB + ELCB, with a note to check.
  **D2 (`choice.conflict`):** a remote type kept although another type's words sit elsewhere in the chain - a note quoting both and
  where. It fires when the BoQ's words decided the type (the ambiguous pair, or the plain words) AND (K1c, C8's 00197 r324 "coreded/
  cordless") when the priced type's OWN words sit in the chain, whoever picked it - the model's answer included. A phrase naming both
  types ("corded/cordless", `first_words`) is one statement, never "the other type"; a long clause is quoted around the matched words.
- **C12:** interconnecting piping / suction line insulation in a unit heading = copper / insulation stated (question notes only; B7
  decides).
- **Questions:** 53 -> 68 (the shared length out; armoured x2, length x3, BoQ words x10, module setup in). **Validation:** every key
  refused by name when malformed (`_validate_prepare_vrf7`, the accessory / choice / safeguard / from_model branches, the questions
  they read). **Derivation:** 10 VRF-7 lines, each on its key; the control-wiring line names only "quantified separately" without its
  key.
- **The "this row" pin.** `CHAIN_ROW_PLACE` / `CHAIN_ROW_NOTE_PLACE` (rateHelperTypes) are the 4th / 5th sanctioned "this row" in the
  calculator-wording pin (pricingSheetHelper.test): BoQ-row place labels only, the calculator has no chain.
- **The calculator holds the configs its extras price through (K2b, QR-4).** An extra priced by ANOTHER discipline's category
  (`extras.cable`, `accessories[].electrical` - the MCB / ELCB lines by Electrical's `db_switchgear`) needs that config on
  /hvac-pricing; the screen fetches its own discipline + alias targets + `extrasTargetConfigs`. The parity harness prices the
  calculator side on `calculatorConfigMap` (what the screen holds), never on every config - handing it every config hid VRF-6's gap
  (live calculator 126,640 vs panel 131,890 on 00098 r14). A new extra that prices through another discipline's category needs no
  wiring beyond its config key; a category it names that the registry does not list is still never fetched.

**VRF-8: STARTER-PANEL BREAKERS, AN UNSTOCKED STATED SETUP BY THE SPLIT RULE, NEVER-SILENT NOTES, REMOTE NOTES FROM THIS UNIT'S OWN WORDS, THE SUPPLY-HEADING NOTE, SUPPORTS = MS STAND, FEEDER DISTANCE = POWER LENGTH, BREAKER (IF REQUIRED) WINS, PLUG-TOP / DRAIN-PUMP CABLING, INTERCONNECTIONS = CONNECTION WORK, THE NEARER HEADING WINS ON MODE, INSTALL-ONLY FOLLOWS ITS SUPPLY ROW, THE REPEATED SIZE, SEVERAL UNIT TYPES REFUSE, EVERY EXTRA QUESTION REQUIRED, TFA + ITS OUTDOOR UNIT, THE FIRST MAKE TOO BIG, VERIFIED QUOTES (owner rulings 2026-11-10 13:56-15:05 from the VRF-7 review; HVAC v64).**
v64 = v63 with only `hvac_vrf`'s `list_spec` changed (no item, no Pricing Input). Every key is optional: a config without it keeps
VRF-7's behaviour (the 1,901 stored VRF rows priced under live v63 with the VRF-8 code: 0 differences).
- **W2 / W3 (`split.stated_not_stocked`):** a written setup ("60 HP (18+18+24)") with a module the unit's make and type does not stock
  (between rungs or above the largest) is NOT followed: its stated total goes to the split rule like any capacity (60 -> 20 + 20 + 20;
  34 -> 20 + 16), and the split note says the setup could not be followed. Replaces VRF-6's per-module next size up / split_over_top
  for such rows.
- **W1 / D2 / D6 (implied includes with `only_blank`, `not_words`, role `any`):** where the model left the question unanswered --
  "unit mou(n)ted starter panel ... switches with fuses" -> the MCB + ELCB set (with VRF-7's D1 note; the line itself empty);
  "supports" in a clause of the outdoor unit's own level (row + its heading and notes), not an indoor / ceiling / pipe / cable / BMS
  clause -> the MS frame / stand; "inclusive of plug top & necessary power cable" on a unit -> its power cable (default length). The
  model's explicit No stands; the own-row rule applies.
- **W5 (`note_wins.line_silent`), D6 (`lines.drain_cable_line_silent`), D7 (`lines.drain_cable_row_line`):** "quantified separately"
  and drain-pump cabling are said on the unit even where the model read no such include (found row-level, before the anyOn gate); a
  power cable whose only own rows are the sheet's drain-pump rows is the pump's cabling -- not added, the note names the row.
- **K1c / W7 / D14-4 (`choice.conflict.head / pairs / both_line`, `prepare.unit_words`):** the D2 note reads only this unit's words: a
  chain text naming another unit type in its first 60 characters ("Ductable Unit - ... corded remote") is a sibling's, never read;
  "corded/wireless" and "wired/cordless" are both-type phrases; a type decided by plain words keeps its price where a both-type phrase
  sits elsewhere in this unit's chain, with a note quoting both (00073 r51).
- **D1 (`scope.supply_heading`):** a supply + installation row under a "Supply of ..." heading whose notes say installation, testing and
  commissioning stays supply + installation, with a note quoting both.
- **D4 (`prepare.feeder_length`):** "single feeder / DB ... within N m(tr) ... ODU" -> the outdoor unit's power cable length N m, noted.
- **D5 (`prepare.breaker_words`):** "breaker (if required)" -> MCB + ELCB on every module, noted with the electrical-contractor wording
  when that is there too; that wording alone -> not added, noted (a model Yes read from it is set back to No).
- **D8 (`prepare.connection_only`):** "necessary interconnections with power supply / refrigerant connections" is connection work: an
  include the model read from those words is not added; the words are quoted either way.
- **D9 (`prepare.mode_nearest`):** headings that disagree on cooling / heating -> the nearer heading decides (heat words: cooling &
  heating, heating mode, heat pump, plus A5's; cool words: cooling only / cooling mode), noted; runs before A5 and the row's own words
  (Q6) still win.
- **D10 (`prepare.install_follows`):** an installation-only row with no make takes the make of the same sheet's supply row of the same
  item-1 family and capacity (`sheetLines` carry `cap1` / `attrs1`); the module split follows from the make (00210 r23 -> Daikin 6 + 6).
- **D11 (`prepare.repeated_size`):** one capacity stated twice in the row (same unit) and another once -> the repeated one, noted.
- **D12 (`prepare.several_types`):** the unit's own heading carries two or more SHORT notes (<= 60 characters) naming different unit
  types and the row names none -> the row refuses "several unit types under this heading - fix the headings or pick the type"; the
  row total names it (U8). PANEL-ONLY: the calculator has no heading tree and prices the type the pricer picks (a named parity exception).
- **D13 (`prepare.missing_answers`; `required` questions; the extraction re-ask):** the ten extra questions are `required` (never left
  out; `allow_none` kept -- the item-list prompt leaves out a non-allow_none attribute the text does not state). A reply leaving one out
  (value null) is asked ONCE more in the same run (`extraction.rows_missing_required`; a `reask` capture batch); still missing and the
  own-row words name the extra in a clause with no exclusion words -> treated as stated, the normal rules decide.
- **D14-1 (`prepare.tfa_outdoor`):** a fresh-air unit "complete with suitable outdoor unit" -> the outdoor unit item takes the HP the
  row states (an outdoor item is added if the model gave none).
- **D14-2 (`prepare.first_make_close`):** several makes stated, the first stocked one's smallest size above the catalogue's next size up
  for the stated capacity -> the next stated make with a close size, else Blue Star, noted.
- **D14-7 (`safeguard.verified_quotes`):** a model quote is shown only when the WHOLE quote is found in the chain (then with its row);
  a quote with "..." or not found falls back to the line without it. VRF-8's own quotes are exact excerpts (no ellipsis).
- **Calculator (K2):** W6 -- a capacity typed with two values refuses with the panel's sentence; R-F2 (corrected by K2c, owner 18:21
  "option a") -- on an installation-only row a line whose catalogue install is a stored 0 (the MS frame / stand, 5,600 / 0) charges its
  full cost in the install column, no uplift, with the note "Installation-only row: MS frame charged at 5,600 - the stand is made and
  fixed on site by us (owner R-F2)"; the row prices; a line with NO install figure still refuses (code rule, every scope config; K2's
  refusal was the first spec); R-F3 -- an extra removed with its x on every unit is
  unticked (kept in the include list as `removed`, so "Put it back" ticks it again); R-F4 -- Derivation line 42 states its condition on
  a config with VRF-7's own-row check. **Derivation:** 17 VRF-8 lines (13j), each on its key.
- **Validation:** every key refused by name when malformed (`_validate_prepare_vrf8`, the implied-include / conflict / note_wins /
  safeguard / scope / split / lines branches, a question's `required`); the questions they read checked by `need()`.

**VRF-9: SEVERAL UNIT TYPES ONLY WHEN THE ROW NAMES NONE (AND IN THE CALCULATOR), THE SCOPE NOTE ALWAYS, INSTALLATION AT ANY LEVEL, EXACT QUOTES WITH THEIR ROWS, THE FEEDER NOTE PER MODULE, THE TFA CAPACITY, THE PER-HP CALCULATOR REFUSAL, FIRST CHARGE = GAS, BMS CABLES ARE NOT THE COMM CABLE, CIVIL SUPPORTS ARE NOT THE MS FRAME, THE FAN COIL REFUSAL, A SET THE BoQ DEFINES = 1 REFNET, GAS CHARGING ALWAYS SUPPLY + INSTALLATION, THE GAS / FRAME ITEM WHERE NONE WAS READ (the VRF-8 review S1-S7; owner rulings 2026-11-11 00:36-00:43 R1-R4; ANSWER 2-5 S8-S10, QR-1 / QR-2 (a); HVAC v65).**
v65 = v64 with only `hvac_vrf`'s `list_spec` changed (no item, no Pricing Input; the 68 questions and their required / allow_none
flags are v64's). Every key is optional: a config without it keeps VRF-8's behaviour (the 1,901 stored VRF rows priced under live
v64 with the VRF-9 code: 0 differences). The keys come from ONE fixture, `frontend/src/pages/pricing/__fixtures__/vrf9Model.json`
(the mint, `applyVrf9` in the parity harness and test_vrf_v65 all read it).
- **S2 (`prepare.unit_words` Hi-Wall += "wall mounted type / split / unit / indoor / AC"):** a row naming its own unit type is priced
  as it under a several-types heading; R-D12 refuses only a row that names none ("wall mounted corded remote" is a remote, not a type).
- **S1 (`prepare.several_types.typed`; QR-2 (a), QR-4 (b)):** the calculator has no heading tree -- the parity harness types the
  panel's case in as the heading's unit types ("Hi-Wall / Cassette / Ductable") and the calculator refuses with the ruled sentence;
  the panel's D12-refused unit shows no inherited type and no extra lines (the panel does not pick one). Parity: 0 divergences, no
  named exception. The calculator SCREEN is unchanged (VRF's item is a fixed list; these refusals cannot arise there).
- **S3 (`scope.always_note`):** a supply + installation row (the model's answer, or none) whose own level starts a clause "Supply of" /
  "Supply & providing" and whose own text names no installation, under a chain text that says installation -> the note quoting both
  with the row ("owner R-D1"). No installation wording anywhere (00009 r80) -> no note.
- **S4 (`scope.any_level`):** a supply-only answer while installation is said at ANY level of the chain -> supply + installation, noted;
  the row's own "supply only" (`keep_words`) and VRF-6 Q5 (an installation row of the same kind on the sheet) keep supply only.
- **S5 (`safeguard.exact_quotes`):** the notes the panel composes quote an exact stretch (`exactAround` / `cutExact`, never an added
  "..."): the two-wordings remote note names BOTH quotes' rows (`{first_where}`), the D1 starter-panel note names its row (`{where}`;
  its words now stop at "fuses"), model quotes / never-silent / armour quotes are cut on a word.
- **S7:** `feeder_length.every_module` -- the "N m" note on every module of a split (prepare's `unitNotes`); `prepare.tfa_capacity` --
  a fresh-air unit with no capacity read (or an airflow-only answer such as "741 CFM" -- post-run K5) takes the row's phrase with
  TR / HP ("741 CFM (6 HP)"), else its HP; `lot_units.calculator_refuses` -- a picked per-HP unit
  stays the calculator's unit and refuses with the panel's lot line. S6 (make fallback keeps extras) does not reproduce at HEAD; kept by
  test.
- **R1 (implied include, question includes_gas, NOT only_blank):** "first / initial / full charge", "factory charged" = the gas is
  included, over the model's No; the own-row rule still decides. The brief's example (00134 #15-17) holds NO such wording (P0
  correction, found in the cert); on the paid run the net fired on 0 of 445 rows (the model answered the gas question itself on
  the 48 VRF chain rows that hold the words) -- the rule is proven by the unit tests.
- **R2 / R3 (`prepare.not_includes`):** a Yes the model read from BMS-interface / BACnet / Modbus / third-party words (comm) or from a
  civil pedestal / foundation / plinth (frame) is set back to No and said; a quote that also names indoor-outdoor wiring (comm) or MS /
  steel / angle / channel / frame (frame) stands. The D2 "supports" net's `not_words` += civil / pedestal / foundation / plinth.
- **R4 (`prepare.family_refusals`):** no type told on any unit under a chain text naming "Fan Coil" -> "Fan Coil Unit - pick the indoor
  type" (not the generic "no item could be told"); in the calculator a typed Fan Coil item refuses the same. The refused unit shows
  no type, also when the model wrote "none of these"; the parity harness searches the whole chain for the Fan Coil words (K5).
  Known cosmetic (F-1, open): the item still shows the 12e-2 sentence 'BoQ says "None": priced as (your rule).' when the model's raw
  item is the string "None" (RateHelperPanel.tsx, `familyRaw && !familyLine`).
- **S8 (`per_set.counted.defined`):** the copied set contents say liquid + gas = one Set -> 1 refnet per Set, never rounded up by the
  expected count; the note names the quantity and the joints expected when it is below.
- **S9 (`scope.always_both`, `prepare.row_family`):** a row priced on "Refrigerant Gas Filling (R-410)" is supply + installation whatever
  its scope words (BoQ rows; the calculator keeps the pricer's pick); a kg row with no item read whose own text names gas charging /
  topping up / additional refrigerant gets that item -- never a second copy: an unnamed "none of these" item beside the gas item is
  the same reading and is left out, noted (post-run K5, 00393 r42).
- **S11 (`scope.panel_pick`, owner ANSWER 11):** a BoQ row's helper panel offers the scope pick (supply + installation / supply
  only / installation only) at the helper's own choice; a different pick re-prices the row by the calculator's rules (installation
  only: x 1.5 without a supply row of the item on the sheet, else the normal rate -- S12, VRF-6's rule) and the note says "Scope
  changed by user (the helper chose X because: ...)". Nothing is written until "Use this value".
- **S10 (`prepare.row_family`; QR-1 (a)):** a row with no item read whose own text names the ODU's MS base frame / stand / structure
  (never a civil pedestal) gets "MS frame / stand for ODU"; `family_by_unit` then maps a Kg row to "MS Angle Base Frame Structure"
  (140 + 40 per Kg; 00218 r274). A row with NO unit gets no safety-net item (QR-3 5a: 00029 r402 stays refused for its unit).
- **Guidance (question notes):** includes_gas (R1), includes_comm (R2), includes_frame (R3), scope (S4), capacity (S7), item (S9 / S10),
  set_contents_as_written (S8). **Derivation (QR-3 4b):** 13 VRF-9 lines (13k), each on its key; R-39's v65 block fires each
  positive and negative and pins v65's tab = v64's 73 + 13.
- **Validation:** every key refused by name when malformed (`_validate_prepare_vrf9`; the scope / safeguard / counted / lot_units /
  feeder_length / several_types branches).

**VRF-10: A ROW WITH NO UNIT IS REFUSED, SUPPLY + INSTALLATION IS THE DEFAULT SCOPE, MS FRAME / STAND ROWS ARE SUPPLY + INSTALLATION, THE SCOPE NOTE QUOTES ANY SUPPLY-TYPE WORDING, A REFUSED UNIT SHOWS ONLY THE REFUSAL (the VRF-9 review F1-F6; owner rulings 2026-11-11 08:41-09:10, ANSWER 1 "supply + install is the general principle", QR-1 1a 2a 3a; code only, HVAC v65 unchanged).**
No mint, so there are no new config keys. Every VRF-10 rule switches on from a key only v65 has, VRF-9's S11 `scope.panel_pick`
(`vrf10On`, itemListPricing.ts; on hvac_vrf alone). v64 and every other category keep VRF-9's behaviour. The words and notes are code
constants (`VRF10_SCOPE`, `VRF10_ONOFF`, `VRF10_NO_UNIT_REFUSAL`); the next mint can move them into the config under their own keys.
- **F1 (blank unit):** a VRF row with a blank unit refuses "no unit on this row". It is never priced by assuming a unit; the 12c-U /
  owner U2 default unit stays for every other category and for a rate-only unit (R/O). All 14 such VRF rows refuse (QR-1 1a). The
  calculator matches when the unit is typed BLANK (`blankKept`; the screen's picker never sends ""), so parity holds.
- **Scope order in `withScopeCore` (a BoQ row; the calculator keeps the pricer's pick):** S9 (gas, now also on the model's raw family
  when no block priced, F5b) -> Q5 -> S4 (keeps supply only on the F6 plain words too) -> F3 -> D1 -> S3, then F2 -> F6. A rule that
  settles a row keeps its own note: F3 and F6 write their note only where Q5 / S4 / S3 / S9 did not fire (QR-1 3a).
- **F3 (MS frame / stand):** a row priced on "MS frame / stand for ODU" or "MS Angle Base Frame Structure" is supply + installation
  whatever its scope words, unless the sheet quotes the frame's supply and its installation on SEPARATE rows (same-family scope
  answers). Then each row keeps its own scope and the note names the other row. The per-Nos frame item has a catalogue install of 0,
  so only per-Kg rows move a figure (00009 r80: 140 + 40).
- **F2 (any supply-type wording):** where installation is said at any level FARTHER up than a nearer clause that reads as supply,
  the row is supply + installation with a note quoting both and where each sits. Such a clause starts "Supply" and names no
  installation / fixing / commissioning in the clause: "Supply, port clearance, transport of ...", not only "Supply of". A row with no
  supply-type wording anywhere gets no note (QR-3 1a).
- **F6 (the default):** a stored "Supply only" that no earlier rule settled becomes supply + installation, with a note quoting the
  nearest supply-type wording and pointing to the scope pick. Two exceptions keep supply only:
  - (i) the sheet quotes installation on its own rows. This is item-level (Q5), or sheet-level (QR-1 2a): any VRF installation-only
    answer, or a line of any category whose text starts with installation work and names no supply ("Shifting, Assembly,
    Installation ... of Cassette ACs"). The note names those rows.
  - (ii) the row or its chain says supply only plainly ("supply only", "excluding installation", "without installation",
    "installation by others / by the client", "installation not included").

  The S11 pick defaults to the result.
- **F4:** a unit refused for several unit types / as a Fan Coil Unit carries only the refusal: no SKU line, working, fields, extras
  or review notes. On an unpriced row an extra line under a blank item stays (its review note and the row's item count still name it)
  but carries no figure: "the unit it belongs to is not priced" (A1; `withBlankBare`, `VRF10_BLANK_LINE_REASON`; panel and
  calculator). Dropping the line instead left its "- added" note pointing at nothing (cert finding).
- **F5:**
  - (a) the "ON / OFF controller" review note only where ON / OFF is the controller's only function (`onOffAmongOthers`); the family
    is set as before.
  - (b) see S9 above.
  - (c) the panel's 12e-2 sentence 'BoQ says "X": priced as Y (your rule).' never on a block with no family, nor on a refused block
    whose raw item is "None" (`showFamilyRawLine`, RateHelperPanel.tsx).
- **Derivation (13l):** the unit line says a blank unit refuses (v65 only), plus 3 lines: "Supply + installation is the default
  scope", "An MS frame / stand row is supply + installation" and "Installation said higher up beats any supply-type wording: the note
  quotes both". R-39's VRF guard: v65 = v64's 73 + 13 (VRF-9) + 3.
- **The replay harness and the page differ on scope:** the tracked replay harnesses (`ac7` / `ac7v2`) build a thinner row context
  than the page: no sheet scope answers, fewer chain notes. A scope rule that reads those can move a row in the replay that the page
  does not move (VRF-10: 41 rows, F6 in the harness only). Declare scope moves from the faithful row pricer (the page's own endpoints
  and context) and explain the replay's extra rows.
- **A1 (VP-1, owner 2026-11-13 00:33):** the blank extra line's reason is now "the unit it belongs to is not priced" -- the panel
  already leads every refusal with "Not priced -", so the old reason read "Not priced - not priced - ...". Wording only.

**VP-1: THE VALVE PACKAGE (HVAC v66) -- 124 SKUs OF THE RULED VALVE SHEET; MISC IS BORROW-ONLY AND PRICES INSIDE IT UNDER ITS OWN RULES; THE SCOPE PICK AND THE INSTALLATION-ONLY UPLIFT FOR EVERY CATEGORY; NO UNIT REFUSES; THE SIZE SPLIT; THE PIPING VALVE-HEADING NOTE (owner VR1-VR12 2026-11-11 / 12, QR-1 / QR-2 (a), ANSWER 3, 11-12 23:59, 11-13 00:07-00:33; HVAC v66).**
The data lives in ONE fixture, `frontend/src/pages/pricing/__fixtures__/valveModel.json` (built from VP-D0's validated projection),
read by the frontend tests (`vp1.harness.ts` = v65 + the fixture), by `scripts/_instruments/mint_hvac_v66_valve.py` and by
`test_valve_v66.py` (the asset equals it). Every v65 item and config is byte-identical except Piping, which gains
`pricing.sheet_heading_notes` only.
- **The catalogue (owner V1 rulings 11-11 16:10-16:15; 12:27 "yes"):** `hvac_valve_package`, kind `hvac_valve_item`, 124 SKUs from
  `Valve_Package_after_V1_rulings_2026-11-11.xlsx` (NOT the Valve Package tab of the HVAC workbook): attributes `group`,
  `valve_type` (13 families), `item_name` verbatim, `size_mm` (the air vent has none) and the choice the sheet varies on (actuation,
  nrv_type, spindle, strainer_type, operation). Brand null on every SKU, never matched. BoQ supply = ROUNDUP(BCS x 1.4), install =
  ROUNDUP(BCS install x 2), as the sheet; duplicates merged at the higher price, BTU 50 / 80 swapped, sluice non-rising 125 / 300
  ESTIMATES, steel lever 25 mm kept, one air-vent price for any size, 2-way modulating 20-32 mm only. The item-list shape is
  Piping's: size ladder with next size up, below the smallest -> the smallest with a note, above the largest refuses naming it
  ("valve size 400 is above the largest size on the sheet (300)"); NB = mm, inches converted (VR2).
- **Misc is borrow-only (owner 11-12 12:14-12:27 "option a", QR-1 Q5 (a), QR-2 Q2 (a)):** `hvac_misc` (kind `hvac_misc_item`, 12
  SKUs: thermometer, pressure gauge, rubber bellows 50-300 mm x 9, test plug / thermowell; the empty "Flow" row not loaded) has NO
  top-level attribute_definitions, so `config_is_eligible` is false: Misc rows keep "coming soon" and never reach Suggest. Valve
  Package prices them through `list_spec.sections` {category_id hvac_misc} -- Misc's own families, ladder (bellows ladder up),
  refusals and notes, never a copy (block 70). The registry lists Misc with `fetch_only: true` (N6): fetched for the panel, listed
  neither in the calculator (`calculatorEntry`) nor on the Rate Master page (`rateMasterPageEntry`). The Valve Package itself IS
  listed on the Rate Master page (it holds items; VP-1's own QR-2: built to recommendation (a), the owner's answer pending at
  build -- if the owner rules it off the page, it takes `fetch_only`-style filtering for the page only). v65's five `hvac_misc_item`
  rows (VRF's) carry other item names, so VRF prices exactly as before. An instrument's own accessories (thermowell with a
  thermometer; syphon / gauge cock / needle valve with a gauge) are part of it: one item + a note (QR-1 Q3, G12); a row naming only a
  thermowell = Test Plug / Thermowell (QR-1 Q2).
- **Types not on the sheet (VR3, VR10):** drain valve -> the Ball Valve of the same size (`material_text`); 2-way unstated ->
  modulating (default); flow meter, pot strainer, 3-way valve, gauge cock, flow switch -> refused "No SKU in the catalogue for <the
  row's own item> - price this row by hand" naming ONLY that item (`no_sku_named_by` valve_type_as_written; 11-12 23:59). On a row
  of several items `unstocked_materials.per_item` (valve + Misc only; Insulation unchanged): where an item's own copied words carry
  an unstocked word, that item refuses the row by name and every other item reads the row text without the unstocked words (it is
  priced, or refused for its own reason); where no item carries one, the row text refuses every item naming the WORD (the
  unstocked thing the model did not list still stops the row). Spelling variants ('3 way' / '3-way') count as one. Found on 00017 "AHU" r51, where every item was refused under its own name. Only rows
  FILED Valve Package price; misfiled rows are the team's to re-categorise.
- **N4 the size split (ANSWER 3 13:46; "40 and below is ball valve"):** an isolation valve, or a valve whose type is stated nowhere,
  prices as the Ball Valve at 40 mm and below, the manual Butterfly Valve above, with an amber line. Mechanism: a `material_text`
  map entry with `only_words` (the as-written holds nothing but generic valve / isolation words, numbers and units -- "Globe valve"
  keeps the refusal by name) and `to_by_size` (attr, at_most, small, large; read with the config's own number reader). No readable
  size -> the small family, which refuses for the missing size. A stated type always wins (the map runs only over "none of these").
- **VR4 / VR7 / VR8 / VR11 / VR12 / Q4:** a type-unstated flanged NRV -> Flanged NRV (`derive_when_none`); flanges on any other valve
  -> a fitting note; amber defaults On-Off / Y-Type / Dual Plate / Non-rising, switchable; the butterfly's size decides the sheet item
  (steel lever 25 / hand lever 50-150 / gear box 200-250 / plain 300), the operator words are a note, never a refusal; a bare Set with
  nothing read refuses ("no items were read on this row"), a kit prices its items per Set; every PIBCV row prices the one premium item
  with a note naming it; a valve to be insulated is priced with the amber note that valve insulation is not in the price.
- **N1 the scope pick, every category (VR9 standing 11-11 09:09; QR-2 Q1 (a) "we will follow the same practice for all
  categories"):** a category without `extras` declares `list_spec.pricing.scope` (the VRF `extras.scope` shape + `model_attr`,
  the question carrying the row's scope answer). `scopeSpecOf(spec)` = `extras?.scope ?? scope`; `withScope` wraps the no-section
  and the section returns of `computeItemList` only when that key is present. Every VRF-only scope rule stays gated on its own keys /
  `vrf10On` (extras only) -> VRF lines moved: 0. Installation only = each line's final install x (1 + the category's OWN uplift
  input) only when the sheet quotes no supply row of the same item (item 1 family + scope answer of the same sheet's rows of the
  same category, from the run -- `sheetLines` is built for a pricing-level `scope.supply_row` too); with one, the normal install
  naming those rows. Each category has its OWN uplift Pricing Input (STANDING, owner 11-12 13:49): "Valve - installation-only
  uplift" (`valve_install_only_uplift`, 50%); VRF's was already named "VRF - installation-only uplift" in v65 (no change).
  `extras_input_ids` / `scopeUses` count the valve input as read by Valve Package (every valve SKU).
- **N2 no unit (UNIT ruling 11-11, all categories):** `blank_unit_refuses: true` -> a row with no unit refuses "no unit on this row"
  (VRF's rule through `vrf10On`, now a key any category can declare; the calculator's typed-blank unit keeps parity). Lot / LS / Job /
  Rmt / Mtr refuse with the red bar; Set prices per Set.
- **N5 the Piping valve-heading note (VR1 11-11 21:52 "option b" -> 11-12 23:59; 11-13 00:09 no add-valves button; 00:33 the first 10
  rows then "and N more"):** `sheet_heading_notes` on Piping: a DISPLAY line on every Piping row whose headings (the `text_notes`
  "headings" text) mention valves -- 12a, the sheet has Valve Package rows: "This row's heading mentions valves. This sheet prices
  valves on their own rows (rows <n, ...>), so valves are not included in this pipe price."; 12b, none: the warning to add them on
  their own rows. The rows named are the sheet's valve LINE ITEMS (a heading filed Valve Package names no row; alone it gives
  12b). An amber box after the items, on every state of the row (boards 12a / 12b), no add-valves button. Piping never adds a
  valve; 0 Piping figure moves. THE SHEET'S CATEGORIES COME FROM THE PAGE
  (`buildRowContext(..., sheetCategories)` = the grid's `liveCategoriesByExcelRow`), NOT the run's ROW_CATEGORIES: no run has ever
  read a Valve Package row (QR-1 Q1 (a)). A context without them (the calculator, the replay harness) shows no line.
  THE HEADINGS ARE THE PAGE'S TOO (`ctx.headings` + `ctx.headingNotes`): a row whose valve wording sits only in the dump's
  `text_notes` (e.g. a long Item row the payload reads as a heading note) shows NO note on screen. VP-1's 12a / 12b counts
  (208 / 32) were measured on the dump's heading notes; 124 / 29 of them carry "valve" in the heading chain itself (certified on
  screen); the rest depend on heading-note text that differs page vs payload. Recount on the page's headings before quoting a
  12a / 12b figure. The note names LINE ITEMS only (`sheetLines`, preambles left out).
- **Wording (G2-G7):** the XLPE alias refusal and the "stocked alternative" / XLPE Derivation lines run only where the category's
  unstocked words are insulation materials (XLPE among them) -- a valve row naming XLPE insulation is not refused by them;
  the unit line's example is a unit the category does not know ('Sqm' on valves); a `read_notes` entry may carry its own
  `rule_line` for the Derivation tab; the Lot line's "read at VRF-4" is VRF's only; a one-size typed refusal names the reader's axis
  ("Type one valve size, in mm or inches"; "pipe size" readers unchanged) and a reader declaring `typed_dn` takes a typed "DN 50".
- **A later borrower (QR-2 Q5 (a)):** fire fighting, sprinklers, CHW Units borrow valve items through the same `sections` mechanism
  (`category_id: hvac_valve_package`); nothing built now. Second opinion is OFF on both new configs (owner 2026-11-09 18:52).

**VP-3: THE VP-2 REVIEW RULINGS -- READING RULES OVER THE MODEL'S VALVE ITEMS (CODE), THE DESCRIPTION UNIT FOR EVERY CATEGORY,
THE GUIDANCE AND C-WORDING KEYS (HVAC v67) (owner D1-D8 / C1-C5, 2026-11-13 17:26-17:47; K1 aa496e847, K2 v67).**
- **The reading rules (`pricingSheetHelper.ts` `valveReviewNets`, gated on the valve item kind `hvac_valve_item`):** they settle a
  Valve Package BoQ row's MODEL items BEFORE the sections split (a gauge's valve and a PIBCV's thermostat sit across the valve and
  Misc sections) and leave each change's line on the item it changed (`NET_LINES_ATTR` working lines, `NET_FAMILY_LINE_ATTR` the amber
  family line; attributes, so a changed item -- which starts from its family alone -- drops them). The text read is the row's own
  words and its NEAREST heading. The calculator has no model items and never reaches them. The row's scope answer survives a fold.
  D1 a "none of these" thermostat / controller / actuator / actuator panel beside a PIBCV folds into the PIBCV item ("thermostat /
  actuator included in the PIBCV item"); words naming another valve are never folded; a 2-way valve "with thermostat" keeps its
  refusal. D2 "dual plate" in the item's words / row / nearest heading -> nrv_type Dual Plate, over the flanged rule. D3 "portable" /
  "handed over" -> Supply only, the words quoted ("Supply of" / "Supply and provisioning" stay S + I: guidance only). D4 a ball / gate
  / needle valve with no size of its own, on a row with a Pressure Gauge whose text ties it ("for isolation", "of suitable size",
  "cost ... included / considered", "include the cost", "with syphon"), folds into the gauge; a valve with its own size stays. D5 an
  air vent's readable size moves to a sizeless ball valve on the same row; "<n>mm\"" (a stray inch mark) reads n mm; below 15 mm ->
  15 by the existing ladder. D7b "BV" / "Bal valve" (never "ball valve", "balancing") at 40 mm and below -> Ball Valve, amber,
  switchable; above 40 the model's reading stands. D7c "<valve> with strainer" / an integral or built-in strainer -> + a Y-strainer at
  the valve's size (strainer_type left to its Y-Type default; below 50 -> 50 by the ladder), each its own block; a per-Set row whose
  text names one valve WITH and one WITHOUT strainer -> three blocks (valve with, valve without, strainer), each with its line;
  a strainer the model already listed is never doubled. D7a, D8: guidance / no change (D8: every PIBCV row keeps the premium item).
  A last pass (K1b c9029db9c) writes the D1 / D4 / D7c line also when the MODEL already read the row the ruled way (one PIBCV item
  under accessory words; a gauge alone where the row ties a ball / gate / sluice valve to it; a listed strainer under strainer words;
  a Set read as two valves + strainer) -- never twice (`hasLine` checks the "(owner Dx)" tag).
- **D6, EVERY CATEGORY (`pricingSheetHelper.ts` `compute` -> `descriptionUnitOf` / `withDescriptionUnitNote`):** a BoQ row with NO
  unit whose description's LAST " | " piece is a unit spelling (`DESCRIPTION_UNIT_RE`: Nos, No., Set, Rmt, Mtr, Sq.m, Kg, Lot, Job ...)
  is priced in that unit with the line "Unit read from the description: <unit>" (item list: `unitNote`; attribute path:
  `workings.unitNote`); the usual unit rules then apply (Lot / Rmt refuse on a valve, Set needs contents). Only that piece: never a
  unit word inside a sentence ("1 Kg" extinguisher, "BTU Meter"), never a size, never the calculator. The case behind it: a parse
  that read the Unit column as a second description column (00245 'HVAC ', 00183 'Fire & Safety Works': `column_descriptors` C =
  description), so neither the page nor the helper had a unit -- no page / helper mismatch existed (D6 (i)).
- **C3 (`itemListPricing.ts`, per-item configs only -- `unstocked_materials.per_item`: Valve Package, Misc):** the row's refusal names
  the item that cannot be priced at all (an unstocked item, a size above the sheet) before an item that only misses a fact the pricer
  can give (`MISSING_FACT_REASON`: "no ... stated", "no ... could be told"); an item with no type whose own words name an unstocked
  word is refused by that word ("No SKU in the catalogue for On-Off type 2/3 way motorised valves"), not "no valve type could be
  told". Insulation (no per_item) keeps R21's first-blank order.
- **HVAC v67 (`scripts/_instruments/mint_hvac_v67_vp3.py`; v66 + the Valve Package and Misc configs only, items byte-identical):**
  the guidance -- valve_type note (D1 PIBCV parts, D4 a gauge's tied valve, D5 the air vent's size is the ball valve's, D7b BV / Bal,
  D7c strainer = two items, a Set spelling its contents = each item, a kit's parts each listed), valve_type_as_written (D7c each part's
  own words), size_mm (D5 stray inch mark), nrv_type (D2 a stated type wins), actuation / operation (D7a 4-20 mA / analog /
  proportional = Modulating), scope (D3), Misc item (D4); C1 the valve insulation `text_notes` pattern "insula(?:t|i)" + the Misc
  insulation line on all four Misc families; C2 an Automatic Air Vent `text_notes` line (one price for any size); C4
  `lot_units.bar_by_unit` Rmt / Mtr -> "PRICED PER METRE - NOT A VALVE UNIT. PRICE THIS ROW BY HAND." (the existing key); C5 Misc
  `unit_classes.count` + Set / Sets (a Set row's named instrument prices per Set). `itemListRuleOrder` renders no `text_notes`: the
  Derivation tab gains no rule; Misc's unit rule's example of an unknown unit moves 'Set' -> 'Lot' (G3). test_valve_v67 proves the
  asset = the mint's own transformation of v66; vp3ReviewFixes / vp3Config the screen.
- **Rolling v67 back is a DATABASE RESTORE, never a re-load of v65 (VP-3 PP4, lesson 62):** loading the v65 export over a live v67
  with this code is REFUSED by `validate_delegated_sections` (the still-active `hvac_valve_package` offers Misc items that v65 would
  deactivate; "Nothing was written"), so the valve config stays active. Restoring the pre-deploy backup returns v65 by content with
  no valve or Misc config.

**VP-4: THE VP-3 RE-REVIEW RULINGS (R1-R4, W1, W2) AS READING RULES + GUIDANCE (HVAC v68), THE T1-T5 WORDING, THE VALVE PAYLOAD
LIBRARY AND ITS RE-USE TOOL (owner 2026-11-13 23:35 "1 yes / 2 yes / 3 yes / 4 yes", QR-1 "a a a"; K1 e65fae4a1, K2 918ee43b4 v68,
K1b 06173f010 tools, K1c e0f27f1c0).**
- **The reading rules (`pricingSheetHelper.ts` `valveReviewNets`, same gate and line mechanism as VP-3's):** R1 a ball valve with NO
  size of its own that the BoQ ties to the strainer's drain ("ball valve for strainer drain", "drain valve ... included / part of")
  folds into the strainer (one item + line); a ball valve with its own size stays its own item. R2 "balancing" + "modulating" in ONE
  valve's words -> the PIBCV (actuation / operation cleared); the nearest heading counts only for an item already read as a 2-way /
  balancing valve; never a second PIBCV on a row that has one (D1 folds that row). R3 "provision ... (digital) thermometer /
  thermowell" -> the Misc Test Plug / Thermowell, whichever section the model used. R4 "high rangeability (control valve)" -> 2-Way
  Valve, operation Modulating; the sheet stocks 20-32 mm, so above 32 the ladder refuses (T3 wording); a named unstocked item under
  that heading keeps its own words. W1 a count written before a listed item ("two", "2 nos", "pair of"; never "two way" / "2-way")
  prices that many: the item's own quantity where its block has one, else that many items. W2 the row's OWN words (the description
  before its appended " | " text) state a size -> it wins over the appended text's size (and fills an item that read none).
- **K1c (found at the VP-4 cert):** with the v68 guidance the re-read model returns the ruled reading itself, so the rules above had
  nothing to change and the named rows showed the ruled figure without the ruling's line. A last pass writes the same line on the same
  item whatever made the reading, never twice (`hasLine`), each on that ruling's own words only: R1 a strainer under a strainer-drain
  tie with no ball valve item; R2 a PIBCV whose own words are balancing + modulating (never one calling itself PIBCV / pressure
  independent / dynamic); R3 the Misc test plug for a thermometer provision; W1 a written count already on the item's quantity; W2 the
  row's own size against an appended size WRITTEN in mm / NB ("PN 16", "RS 485" are not sizes). All 1,493 valve rows: 0 figure moves.
- **T1-T5 (wording; figures never move):** T1 an inch size on a valve / Misc block is named by its nominal bore in the note ("BoQ says
  3/4" -> 20 mm (3/4" = 20 NB)"; `NOMINAL_BORE_MM`, `nominalBoreOf`, `NB_NOTE_KINDS`). T2 a valve row reads its heading's OWN note block
  (`ctx.ownHeadingNotes` = the note rows before the first Line Item after the heading, `rateSuggestionModel.rowOwnHeadingNotes`), not
  every note under the heading; the flange `text_notes` entry carries `unless: {attr: flanged, equals: No, own_words: true}` -- no
  flange line off an item read flanged = No unless the row's own words name flanges (`itemListPricing.textNoteLines`; the validator
  admits the key). T3 the insulation pattern also reads "insualtion" / "insulaion" (never "insolation"); the above-32 refusal reads
  "valve size N is above the largest size on the sheet (32)". T4 a D7c strainer the ladder moved carries ONE note (its D7c line with
  the size it is priced at; the ladder line and the field note dropped). T5 on a per_item config several unstocked items are all named
  in the row refusal, joined "; ".
- **HVAC v68 (`scripts/_instruments/mint_hvac_v68_vp4.py`; v67 + the Valve Package and Misc configs only, items byte-identical):** the
  model guidance for R1-R4 / W1 / W2 in the question notes ("PART of the strainer", "is a PIBCV", "'high rangeability control valve'
  is a 2-Way Valve with operation Modulating", "copy the count with the item's own words", "the row's own size wins", "is a Test Plug
  / Thermowell"), T2 `unless`, T3 pattern; second opinion OFF. test_valve_v68 proves the asset = the mint's own transformation of v67.
  Rolling back stays a DATABASE RESTORE (lesson 62).
- **THE VALVE PAYLOAD LIBRARY** (`<OneDrive Desktop>\BoQ main lane\Valve_Payload_Library\`, permanent, outside the repo): for every
  priceable valve row (1,493) the payload AS SENT and the RAW REPLY behind its current stored answer, CUT from the paid runs' capture
  files by UTF-8 BYTE offset (never rebuilt) -- rows\ (one JSON per row: pointers, shas, payload, reply, stored items), history\ (every
  earlier record), specs\ (each items spec once), capture_logs\ (sha-equal copies), INDEX.tsv, MANIFEST.tsv, README.md.
  `scripts/valve_library.py`: `build` (from the archive parts, newest first; the current record = the newest whose reply equals the
  stored answer at value level), `verify` (LIB2: re-cut byte-equal, record sha, EA-7, reply = stored, 0 orphans, MANIFEST re-hashed;
  with `--pages` the stored-answer sha against a fresh page fetch -- canonical JSON, a whole-number float as its int), `manifest`,
  `rebuild-pack --rows <keys|ALL>` (a read-only page fetch `scripts/_instruments/valve_page_fetch.py`, then
  `scripts/_instruments/valve_pack_harness.ts`: the panel through the page's context + `makePricingSheetHelper`, the calculator through
  `calculatorConfigMap` + `calculatorCtx` with an empty extraction map fed the panel's RESOLVED fields via the parity feed, strict
  `compareResults`, the as-typed feed beside it; writes pack_rows.jsonl + review_chunks; no model call, the capture log untouched).
- **Calculator vs panel on all 1,493 rows (VP-4):** 1,477 EQUAL + 16 WORDING (both refuse), 0 FIGURE. As TYPED (the model's own size
  text in the Other box) 30 rows refuse in the calculator only and 1 differs: the calculator's typed-size box (slice 12e-2) accepts
  one clean size, so "32 mm NB" / "Φ 40 mm" refuse there; typed as the panel resolves them they price equal. Open item, a UI change.

**VP-5: THE VP-4 ALL-ROWS REVIEW RULINGS (E1-E12), ONE INSTALLATION-ONLY RULE FOR VALVES AND MISC, THE SUPPLY / INSTALLATION PAIR
RULE, HVAC v69 (owner 2026-11-14 22:08-22:40; QR-1 "a a a" 23:58; QR-2 "option a" 00:32; VP5-16 wording "yes" 02:24; K1 582abdea7,
K2 0e2a844d7 v69, K1d c14068066, K1e bac21fd71 pack tool, K1f f4c1a603a, adb686237 library tool).**
- **The reading rules (`valveReviewNets`; each reads its ruling's own words, writes its line whether a rule or the model made the
  reading, never twice):** E1 a "with and without strainer" heading over size-only rows -> the valve alone + "add Y-strainers by hand".
  E2 an NRV the row or its heading calls swing check -> refused by name ("No SKU in the catalogue for swing check NRV - price this row
  by hand"; never priced as Flanged / Dual Plate). E3 a differential pressure gauge -> the ordinary Misc gauge price + note. E4 a
  thermometer "with (necessary) isolation valves" -> one thermometer + note (no valve item). E6 a pressure-gauge PROVISION (sockets,
  ball valves, siphon to fix a gauge later) -> the Misc Test Plug 720 / 100 + note. E7 a balancing valve with INTEGRATED P/T test points
  -> the balancing valve alone + note. E8 an on-off pressure independent valve -> the PIBCV price + check-price note. E9 an air vent
  named ONLY in the heading over a row whose own words describe ONLY a ball valve -> the ball valve alone, no note; an air purge / air
  release valve / air eliminator in the row's words IS the air vent, and "... with (a) ball valve" means the heading's item comes with
  a ball valve (VP-3 C2) -- both keep the air vent (K1d; found at VP-5 B4). E10 "with out valve" -> supply + installation + "this may
  be installation only; check before quoting". E12 no empty note line (a pack-tool fix; the panel never showed one).
- **E11 INSTALLATION ONLY, one rule for valves AND Misc (`withScopeCore`; the Valve Package only -- gated `!spec.extras`, VRF keeps its
  own):** (i) the sheet quotes the item's SUPPLY on its own row -> the normal installation rate, supply 0 (the VR9 note naming that row);
  (ii) the row's OWN text refixes / reinstalls / shifts / relocates the item, or "existing" / "old" qualifies the item (never a pipe /
  line; "lifting, shifting, positioning at site" is material handling, not a refix) -> installation x 1.5 + note; (iii) otherwise ->
  supply + installation + "BoQ says installation only but no supply row is quoted for it - priced supply + installation (we do end to
  end)". Misc items now carry the valve's scope question (v69).
- **THE PAIR RULE (QR-2 (a)), valves AND Misc:** a row whose own words start "Supply of" / "Supplying of" (and name no installation) and
  whose same-kind installation-only row is on the same sheet -> Supply only, with ONLY the note "Installation is quoted on its own row
  on this sheet, so priced supply only here" (owner 02:24: the standard "BoQ says supply only" sentence is not shown -- the BoQ does not
  say it; a real supply-only row keeps the standard note). Installation is charged once, on its own row.
- **HVAC v69 (`scripts/_instruments/mint_hvac_v69_vp5.py`; v68 + the Valve Package and Misc configs only, items byte-identical):** the
  E1 / E2 / E7 / E8 / E9 / E10 / E11 guidance in the valve question notes, E3 / E4 / E6 in the Misc item note, the Misc scope question
  (the valve's scope definition, refix words); second opinion OFF. test_valve_v69 proves the asset = the mint's own transformation of v68.
- **The pack shows the Scope note** (`valve_pack_harness.ts` `scopeNote`; `row_block` prints it): E11 / QR-2 / VR9 wording lives on
  `itemList.scope.note`, not on an item's lines. The replay harness (ac7) prices one row at a time and cannot see a sheet's other rows:
  sheet-level rules (E11 (i), the pair rule) are proven on the PAGE harness, never on the replay.
- **Calculator vs panel on all 1,493 rows (VP-5):** 1,472 EQUAL + 21 WORDING (the E2 swing rows: the panel names "swing check NRV", the
  calculator quotes the model's "Swing check"; both refuse), 0 FIGURE.

**AFTER EVERY ASSET MINT, THE PIN SEARCH RUNS BEFORE ANY SUITE (TOOL-1, owner R-SPEED point 6).**
`python3 scripts/asset_pin_search.py --discipline <HVAC|Electrical> --new-version <N>` (from the app root; stdlib; reads the
test files and the data dir) lists every test pin of the asset the mint replaced, with file:line and the test that holds
it. MUST MOVE - the `CURRENT_*_ASSET` constant, an assertion naming the old file as current, a data-dir scan pinned to the
old version (`max(ns) == <old>`), an assertion that the new file does not exist, a suite constant holding a count the mint
changed - and the script exits 1 until every one has moved. LIKELY TO BREAK - a latest-asset reader that compares the
current asset with an older mint (`now` vs `was`; it forgives a declared change only through a named `_without_*`
normaliser, also listed: the new one chains there), a reader of the latest asset by bare file PREFIX
(`latestAsset("rate_master_electrical_all_v")` - the form ELR-3a's hand search missed: `servedVsStoredPricing.test.ts`), an
old count inside an assertion, a digest of the old file. REVIEW - every other latest-asset reader and every other line
naming the old version (often a deliberate historical pin; never "fix" one of those). A hand grep for the old file name
and `CURRENT_EALL_ASSET` finds the MUST class only. To check a past mint: `--rev <mint>^ --asset-rev <mint>`.
The readers it lists include `serverPricingStep.parity.test.ts` (DEV2-B2 Parity 1, the server pricing step = the
browser's pricing source on the latest assets; a [prefix] reader): run it after every mint. Then run the readers it names, and test_rate_master, through the parallel runner (root `CLAUDE.md` § Commands,
`scripts/run_tests_parallel.py --modules <file>`; Python only - vitest and tsc on their own): test_rate_master is the long pole (about 25 minutes, its
167-test `TestRateMaster` class is 95% of it) and holds the rate-master naming series under `SELECT ... FOR UPDATE` for
all of it, so it never runs beside another module that inserts rate-master rows - the runner holds those back by their
measured locks and runs every other module beside it.

---

## Rate-master invariants filed under Domain Gotchas

### Extraction matching mode - item_identity

- **`matching_mode: "item_identity"` routes a category to the composite-REFUSAL prompt (owner-locked).**
  `extraction.select_prompt_text` hands such a category `prompts/boq_rate_item_identity_prompt.md`, which
  instructs the model to return null for any row describing "MULTIPLE items or an assembled unit". It must
  NEVER be set on a category whose rows are ASSEMBLIES -- the model then refuses every row, deliberately and
  at high confidence, and the blanks look like an extraction failure rather than the instruction they are.
  Removing it means removing `identity_attribute_id` in the SAME edit (that key is read only when the mode
  is `item_identity`, so leaving it is a dangling key); `item_kinds` is SEPARATE and must stay -- it is what
  records which category OWNS a catalog kind.

### Composite assemblies - module fit, the blanker, plates and the back box

- **`switches_sockets` is a PER-COMPONENT COMPOSITE and rounds to TENS; `point_wiring` rounds to UNITS
  (owner-locked, deliberately different).** Both are sheet-faithful BY ORIGIN (the guiding sheet was
  retired 2026-08-19; the rounding behaviour described here is the standing rule): switches_sockets sums the RAW component
  lines, multiplies once, then rounds to tens; point_wiring multiplies and rounds per component. Do NOT
  "harmonise" them -- point_wiring's own notes record its unit rounding as "INTENTIONAL, per the sheet", and
  the tens convention is what keeps switches_sockets' standing golden value-identical across the rebuild.
- **The only blanker item in the catalog is `1M Blanker`, and it lives under `family: "Switch"`** -- there is
  no blanker family. Any `blank_item` slot therefore binds `values_from.where = {"family": "Switch"}`.
  **BOTH `switches_sockets` and `point_wiring` carry a blanker slot.**
- **The module count is computed in the PIPELINE, never by the model (owner-locked).** The
  `module_fit` interpreter step derives a row's module count from a weighted sum over its stated
  quantities and resolves it against the catalog. It belongs in the pipeline precisely BECAUSE a
  model-selected plate leaves no trace: the step's trace carries the arithmetic AND the ladder hop,
  and this system's design ethos is that a price shows its working. **The weighted sum is CONFIG —
  weights AND attribute ids — never hardcoded**, because `switches_sockets` has TWO socket slots and
  `point_wiring` has one, so a fixed two-attribute formula is not portable between them.
- **`module_fit` ladders derive from the CATALOG, never from a params array (owner-locked).** A ladder
  spec names an item `kind` + a `where` family and carries NO size list, so adding or retiring a plate
  size flows through with no config edit. Resolution is EXACT if the catalog carries the size, else the
  **NEXT HIGHER** one, **never a lower one** — a plate smaller than its contents cannot hold them, so
  rounding down is a wrong price, not merely a wrong size. **`"1M & 2M"` is ONE catalog item covering
  TWO sizes**: every integer in a rung's label is a covered size, so a computed 1 and a computed 2 both
  match it on the ordinary exact-match path. A count ABOVE the ladder's top is an HONEST NO-COMPUTE,
  never clamped to the largest rung; this DELIBERATELY DIVERGES from `circuit_fit`, which does fall
  back to its largest size but then re-checks with `circuits <= 0` — `module_fit` has no such second
  gate, so it refuses at the ladder.
- **THE BLANKER IS INFERRED FROM THE EFFECTIVE COUNT, NEVER SELECTED BY EXTRACTION (owner-locked).**
  A POSITIVE effective count prices `1M Blanker` in the assembly's colour whatever the model returned
  for `blank_item`; a ZERO count binds the **None sentinel** so the line reads as deliberately absent
  rather than as a blanker bought zero times. **The boundary follows the EFFECTIVE count, not the
  computed one** — editing the quantity to zero reverts the item to None. `blank_qty` is therefore
  EDITABLE again (seeded with the computed count): the earlier read-only ruling is REVERSED because
  the pipeline now genuinely reads it. **An over-count is CORRECTED to the plate's SPARE capacity
  (never its total — a blanker cannot go where a socket sits); an under-count is HONOURED with a
  warning naming the uncovered modules. Do NOT flatten that asymmetry** — one is physically
  impossible, the other merely untidy, and they carry deliberately different wording. The arbitration
  lives in `module_fit` (config keys `qty_attr` / `bind_item` / `item_when_positive`), which is the
  ONE step seeing both the spare and the stated value and which runs FIRST, so the pricing panel and
  the Rate Master Derivation screen inherit it by construction.
- **⚠️ A `ref` MUST NEVER CARRY A LITERAL THAT COULD MEAN "None" (owner-locked).** The `none_skips`
  short-circuit tests the **`@` prefix FIRST**, so a literal never reaches the sentinel comparison: it
  is taken as a **CATALOG MATCH KEY**, matches no row, and returns a **WHOLE-PIPELINE `no_match`** —
  the entire row unpriceable, wire and conduit included, not merely that line. The item is bound
  through `fitLabels` instead, exactly as a ladder binds its fitted rung, so the shared resolver and
  the shared short-circuit are both UNTOUCHED. **The bind must fire on every path that reaches a
  component, including the two absent ones** — an unbound `@` reference is a `bindMiss`, which refuses
  the whole pipeline. The COUNT still binds nothing on the no-plate path deliberately: an uncomputed
  blank count renders EMPTY, never 0.
- **⚠️ `item_when_positive` is the FIRST config value naming a catalog ITEM** rather than a `kind` plus
  a `where` filter, which is the convention ladders exist to keep. It is sound ONLY because the ruling
  is premised on the catalog carrying exactly one blanker; a second one would make this line a
  quietly wrong price, with nothing failing loudly.
- **A ZERO module count with `back_box = Yes` FITS A 3M BOX — the STATE-A fallback (owner-locked).**
  A light point wired straight to an MCB carries no switch and no socket, so nothing fits any ladder and
  the box used to vanish with the plate; a light point still needs a junction box. A ladder may declare
  `on_zero_modules`, read ONLY on the zero-count path. **It is a module COUNT, never a catalog label** —
  the catalog still names the rung, so retiring a size needs no config edit. **The PLATE ladder must
  never declare it** (with nothing on it there is no plate), and **STATE B — `plate_item: "None"` with a
  NON-ZERO count — is OUT OF SCOPE and structurally unreachable**: `on_none: "computed"` already boxes
  those rows correctly, and a wider reading would DOWNGRADE a correctly-sized box. **It does NOT re-gate
  on `back_box`** — the component's own `qty: {if_attr: {back_box: "Yes"}}` already answers that, and
  asking twice would be two definitions of one rule.
- **WIRE INSTALL STEPS IN THREES; SUPPLY AND BCS STAY LINEAR (owner-locked).** The install multiplier is
  `ceil(runs / divisor)` — three runs is three times the WIRE but one unit of LABOUR. **The divisor is
  CONFIG, never hardcoded** (the `module_fit` `terms` precedent): a `component_ref` rate stage carries
  `mult_step_divisor`, a `scale` param carries `<ident>_step_divisor`, and BOTH go through the one shared
  `stepFactor` helper so they cannot drift. **ABSENT ⇒ the raw factor, byte-identical** — which is what
  keeps every un-stepped attachment (cable supply, termination supply, both BCS, point_wiring supply and
  BCS) exactly as it was. It never softens either site's existing no-compute rule and can never yield 0.
  **`ceil(n/3)` required NEW interpreter work**: the formula language has four operators (`+ - * /`) and
  NO function-call syntax, and every existing rounding rounds a product, never a factor.
- **⚠️ TERMINATION INSTALL INHERITS RUNS THROUGH `install_as_ratio` AND MUST NEVER CARRY ITS OWN
  MULTIPLIER (owner-locked).** `install_as_ratio` sits AFTER the supply `scale` and reads the
  already-runs-multiplied supply, so the inheritance IS the multiplier. Attaching a second one gives
  `runs x ceil(runs/3)` — the runs-SQUARED shape the ext-b ruling exists to prevent. Its ordering and its
  trailing `roundup(-1)` are equally load-bearing: moving `install_as_ratio` ahead of the supply scale
  would change WHERE the rounding lands, which is a second behavioural change. Leave all three alone.
- **A ZERO module count yields NO plate and NO blanks — but must NEVER kill the pipeline
  (owner-locked).** A light point wired straight to an MCB carries no switch, socket or plate, so
  the weighted sum is 0; that is a REAL and COMMON product, not a data error. **Wire and conduit are
  unrelated to module counts**, so refusing the whole pipeline discards a `circuit_fit` that already
  succeeded. A zero count marks EVERY ladder positively absent — the same `absentLadders` mechanism
  a `"None"` plate already uses — and the trace must SAY that nothing was fitted; silence would be
  worse than the refusal it replaced. A NEGATIVE or non-finite count, and a MALFORMED step declaring
  no terms at all, both stay honest no-computes: "declared nothing to count" is not the same
  statement as "counted to zero", and collapsing them lets a broken config report a priced row.
- **A ladder marked absent must still BIND the None sentinel (owner-locked).** A ladder bind may
  have no backing attribute (`@box_item`), so binding nothing leaves that `@` reference UNBOUND —
  and an unbound `@` reference aborts the whole row. Binding the sentinel is what lets a `none_skips`
  component zero its line instead. For the same reason a blank count binds an explicit 0 rather than
  nothing: a `{from_fit}` quantity that is absent is "not provided", which also aborts the row.
- **TAKE-THE-LARGER: the plate priced is the LARGER of the STATED and the COMPUTED module count
  (owner-locked; REPLACES the earlier stated-wins rule).** A ladder's `floor_from` names the attribute
  whose stated count is a **FLOOR, never a ceiling**: a stated plate too small for its contents is
  **UPGRADED** rather than refusing the row (a BoQ typo must not kill a line), and a stated plate
  bigger than needed is what gets bought. **An UPGRADE MUST ALWAYS BE VISIBLE in the derivation trace**
  — the BoQ said one size and we price another, which is the right call only while it cannot be missed.
  **Blanks derive from the plate ACTUALLY SELECTED and CLAMP AT ZERO** (never negative, never a
  refusal); the clamp is likewise named in the trace.
- **The BACK BOX takes the SELECTED plate's module COUNT, re-fitted on its OWN ladder — never the
  plate's LABEL (owner-locked).** The box ladder is SHORTER than the plate ladder (no 9M, no 16M), so a
  9M plate pairs with a **12M** box and a 16M plate with an **18M** box. Copying the label asks the
  catalog for a box that does not exist and makes the WHOLE ROW unpriceable — that was a live defect
  before slice 2 part 2. When the plate is `"None"` the plate line stays ZERO and only the BOX takes
  the computed count, which is why a box may exist with no face plate.
- **The plate / back-box relationship is ONE-WAY (owner-locked).** A face plate present DEFAULTS the box to
  yes; a face plate set to `"None"` must leave `back_box` **STILL SELECTABLE**, because a back box can exist
  with no face plate. `plate_item.disables_when_none` therefore lists **`plate_qty` ONLY** -- never `back_box`.
  Greying the box out makes such a row UNPRICEABLE, which is a wrong answer and not merely a wrong UI.
  The back_box component's `@plate_item` binding is SEPARATE and stays: **box module = the PLATE's module
  when a plate exists**; the no-plate fallback needs the module computation and is a later slice.

### Derived attributes and the computed circuit length

- **A COMPUTED ATTRIBUTE VALUE MUST REACH THE SELECTION, because `circuit_fit` and `resolveQty` read
  there and never consult `ctx` (owner-locked).** `circuit_fit` takes its length from
  `selected[length_attr]` and a component's `{from_attr}` quantity from `selected[qty.from_attr]`,
  while every other step writes into `ctx` — so a value computed the ordinary way cannot reach either
  one. `scale` cannot bridge it: it is a RATE scaler, needing an existing finite `ctx` rate as its
  target. The `derive_attribute` step crosses the gap by writing into a **run-local overlay copy of
  the selection**, so every existing read site sees it and **the caller's object is never mutated** —
  `value` must keep meaning "what the user or extraction supplied". **Do NOT instead teach the readers
  to fall back to `ctx`**: they are shared by all 13 categories, and a `ctx` key colliding with an
  attribute id would silently re-price a shipped row. A pipeline carrying no `derive_attribute` step
  is byte-identical.
- **A STATED circuit length ALWAYS WINS over a computed one — NO floor and NO warning (owner-locked).**
  This DELIBERATELY DIVERGES from the plate's take-the-larger: the larger does not win, the STATED one
  does, whether it is bigger or smaller than the computation, and nothing warns. A pricer typing 60 for
  a long run is simply right. Stated-wins is checked BEFORE the source attributes are read, so a row
  that states its length prices even when the input the rule would have used is unreadable.
- **A `derive_attribute`'s FORMULA, its SOURCE attributes and its TARGET attribute are all named in
  CONFIG, never hardcoded** (the `module_fit` `terms` precedent) — `15 + (N-1) x 5` is one category's
  rule. A missing / blank / non-numeric / `"None"` source is an HONEST NO-COMPUTE naming the attribute,
  never a zero and never a guess; domain limits stay with the reader that owns them (`circuit_fit`
  already refuses a non-positive length). The step publishes `StepTrace.derivedAttr` as STRUCTURED
  DATA with ONE reader (`derivedAttrOutcomes`) — the `moduleFit` precedent; never parse the trace prose
  and never re-derive the arithmetic. **Both its source attrs AND its `result_attr` are validator
  `_ref`-guarded**: a typo in the TARGET would silently stop it ever finding a stated value to defer
  to, which is quieter than a no-compute and worse.
- **`point_wiring`'s CIRCUIT LENGTH is COMPUTED from the point count, and a STATED length always wins
  with NO floor and NO warning (owner-locked).** `circuit_length_m = 15 + (points - 1) x 5` — 15 m is
  correct only for a single point. It is a `derive_attribute` step that must sit **FIRST in every
  pipeline**: `circuit_fit` reads `selected[length_attr]` and the wire components read the length
  through `resolveQty`'s `{from_attr}`, so one first-position step serves both and any later position
  makes `circuit_fit` refuse the row. **⚠️ `circuit_length_m` must NEVER carry an `extraction_defaults`
  entry** — an INJECTED value is a STATED value, so a default would win on every row forever and make
  the whole derivation inert while every test stayed green.
- **`points` is the number of points a LINE COVERS, never the number of such lines in the bill
  (owner-locked).** The sheet's own `qty` is INVERSELY shaped — one line covering seven points has
  `qty 1`, and twenty-nine single-point lines have `qty 29` — so reading `qty` as the point count
  inverts the correction on exactly the rows that matter most. It is EXTRACTED (the model reads it from
  the description under R9), never derived, and it is a plain `number`: a point count has no catalog
  domain, so `number_choice` would be wrong.
- **⚠️ ADDING A REQUIRED EXTRACTED ATTRIBUTE INVALIDATES EVERY PRE-EXISTING EXTRACTION OF THAT
  CATEGORY, so the ASSET APPLY and the RE-EXTRACTION ARE ONE ATOMIC OPERATION (owner-locked).** A
  stored run that predates the attribute carries it on NO row; it is a genuine input, so the
  missing-attribute gate blocks and the category prices NOTHING in the window between the two.
  **`extraction_defaults` does NOT rescue this** — defaults are injected at EXTRACTION time and baked
  into the stored result, never applied when reading an older run. This is the "atomic set" rule
  (already recorded for goldens) landing on the stored run. **Every test surface stays GREEN while the
  category prices 0** — goldens and unit tests supply their own attributes — so the editor-path row
  count over live data is the only gate that can see it.
- **A `derive_attribute`'s `result_attr` is the THIRD derivation mechanism `derivedAttrIds` must
  collect** (beside a `{from_fit}` superseded qty and a `module_fit` ladder bind), read FROM CONFIG and
  never by id. It behaves like the LADDER BIND, not the read-only blanker quantity: a stated value IS
  read and wins outright, so the field stays **EDITABLE** and `readOnly` is never set. **The gate
  NARROWS, it does not open** — a genuinely absent input, including the SOURCE attribute the formula
  reads, must still block.

### Goldens residence and where estimator rules are read from

- **Goldens live in the asset's TOP-LEVEL `goldens` dict, keyed by category_id, and NOWHERE ELSE.**
  `loader.load_rate_master` reads `payload["goldens"]` and OVERWRITES each config's `goldens` key from it, so
  a golden written into a `category_configs[*].goldens` entry is SILENTLY IGNORED. A golden added in-system
  via RM-4b but never written back into that top-level dict is DROPPED on the next `replace=True` import.
  **Verify an apply by comparing `stored == asset` KEY BY KEY, never by golden COUNT** -- a swap can leave the
  count identical while replacing the content.
- **Estimator rules are read from the DB, not the asset:** `extraction._load_active_configs` reads `BoQ Rate Category Config`, so editing `services/boq_rate_master/data/rate_master_*.json` is **INERT at runtime** until re-imported (the audited RM-4b `update_rate_config` path was removed in ADP-5a, owner D9). The asset is the record; the config row is what the model reads.

## BoQ Rate Master (RM-1)

Backend rate-master for the pricing helper (the standalone estimation data behind cable/termination
rates). Full as-built lives in the plan doc + `.claude/context/domain/boq-backend.md`.


### Storage, ingest, and the admin editing endpoints (RM-1 / RM-4a / RM-4b)

- **Two committed doctypes hold it:** `BoQ Rate Master Item` — discipline-wide priced-item master,
  addressed by `(discipline, kind)`, with a keyed `attributes` JSON (matched EXACT) + a keyed `rates`
  JSON (the raw list/base rates); and `BoQ Rate Category Config` — per-`(discipline, category_id)`, the
  whole config as one JSON blob (attribute definitions + derivation pipelines + `normalization_rule`).
  **JSON fields, not child tables**, per the app's flexible/UI-driven-data rule. Both `track_changes: 1`;
  minimal controllers each declaring a composite read index (`[discipline, kind, brand]` /
  `[discipline, category_id]`) via `on_doctype_update`.
- **Canonical-UPPERCASE normalization at ingest (owner-locked):** the loader uppercases `material` /
  `insulation` on import so messy future workbook exports self-clean at the boundary; ALL downstream
  matching is EXACT on canonical values — there is NO case-insensitive matching anywhere.
- **Batch-provenance import, freeze-and-supersede:** every row of one import carries ONE `import_batch`
  (prefix `rmbulk-`), mirroring `BoQ Category Truth Snapshot`'s gtbulk provenance. A re-run against
  existing active data for a discipline REFUSES cleanly; `--replace` deactivates the prior batch
  (`active=0`, rows retained) and loads fresh — idempotent, no duplicate active rows. Import runs
  service-side (`services/boq_rate_master/loader.py`); RM-1 ships NO write endpoint. Reads are the
  login-required, active-only endpoints in `api/boq/rate_master.py` (`get_rate_master_items` /
  `get_rate_category_config`); the editors are RM-4a (SHIPPED — see below).
- **RM-4a editing endpoints (ADMIN-ONLY, owner option (a); full as-built in the plan doc's "Build slice
  RM-4a").** Four `@frappe.whitelist(methods=["POST"])` writes in `api/boq/rate_master.py`:
  `update_rate_config_param` / `update_rate_master_item` / `create_rate_master_item` /
  `deactivate_rate_master_item` (`update_rate_config_param` REMOVED in ADP-5a, owner D9). ALL gate on the IMPORTED `pricing._is_nirmaan_admin` (never a re-minted
  copy), admin gate BEFORE any target resolution or write (`frappe.PermissionError` otherwise). **The
  AUDITED write recipe is `doc.save(ignore_permissions=True, ignore_version=False)`** (get_doc → json.loads
  → mutate the parsed dict → json.dumps → save → commit): both doctypes are `track_changes:1` with
  DICT-valued JSON only (config/attributes/rates — no BoQ-Sheet-style list-valued field), so `doc.save` is
  safe AND records a `Version` diff. **`set_value` is FORBIDDEN for these edits — it bypasses the doc
  lifecycle, so it skips the Version audit.** The explicit `ignore_version=False` is load-bearing (Frappe
  defaults `ignore_version = frappe.flags.in_test`, so without it the audit Version is suppressed under
  `bench run-tests`). **PARAM VALUES ONLY** (numeric; the addressed `config.pipelines[id].steps[i].params` /
  `.conditions[j].params` path must ALREADY exist — adding/removing a param, editing conditions, or
  attribute definitions is RM-4b → validation error, no write). A manual `create` stamps provenance
  `import_batch="manual-"+hash` / `source_sheet="Manual entry"` / `source_row=0`; `deactivate` sets
  `active=0` (RETAINED, never deleted). Frontend HIDES every affordance for non-admins (`isNirmaanAdmin`;
  the server is authoritative). The first `Version` docs for the two rate-master doctypes now exist.
- **RM-4b structure editor (ADMIN-ONLY; full as-built in the plan doc's "Build slice RM-4b"). REMOVED in ADP-5a (owner D9);
  the record below is historical.** ONE
  `@frappe.whitelist(methods=["POST"])` write `update_rate_config(name, config)` in `api/boq/rate_master.py`
  LIFTS the RM-4a param-values-only boundary — add/remove params, steps, conditions, and attribute
  definitions. Admin-gated FIRST (`pricing._is_nirmaan_admin`), then FULL server-side STRUCTURAL VALIDATION
  (`_validate_config`) before the SAME audited `doc.save(ignore_version=False)` recipe; valid → write, invalid
  → a NAMED `ValidationError`, NO write. Validation: known step types ONLY (the 8-member interpreter
  vocabulary); every `params` a map of FINITE numbers; conditions are `{attribute: scalar}` EXACT-match
  predicates (**the ONLY shape the pure interpreter executes** — a `{in:[...]}` / `{gte/lt}` predicate OBJECT
  is REJECTED, since the interpreter would silently never match it and changing its semantics is OUT OF
  SCOPE); component_band bands are comparator strings; attribute_definitions well-formed; **a REFERENCE GUARD
  rejects removing a definition any pipeline condition/`band_on` references, naming every referencing
  location**; no unknown top-level keys; an identity guard forbids repointing discipline/category_id.
  **GOLDENS-AS-CONFIG-DATA:** the config carries a `goldens` array (attrs + expected finals per pipeline)
  seeded via ONE audited endpoint call; the vitest golden files stay INDEPENDENT pins. (The frontend Pipelines
  tab's preview gate is REMOVED with the tab, ADP-4b D9; the goldens stay data for the mint gate / loader / exporter.) Interpreter
  EXECUTION semantics untouched. **The `test_rate_master` count is NOT recorded here — read it from
  `nirmaan_stack/api/boq/test_rate_master.py` itself.**
- **Multi-category import + scoped supersede (owner-locked; full detail in the plan doc's "Build slice
  EA-1").** A rate-master payload may carry a `category_configs` LIST (each config a `BoQ Rate Category
  Config` row, discipline stamped from the top-level payload, per-category goldens merged in as RM-4b
  config-data); `loader.load_rate_master` branches to `_load_multi` and the single-config path is
  unchanged. **Idempotency is SCOPED to the payload's item KINDS + config category_ids, NEVER the whole
  discipline (`_deactivate_scope`): a `replace=True` supersedes only that scope, so importing the
  non-wiring Electrical categories can NEVER deactivate a wiring (cable/termination, wiring_cabling) row —
  the WIRING-UNTOUCHED invariant.** Non-wiring Electrical categories are loaded by PATH from a separate
  asset. (HISTORICAL: this line used to add "`DEFAULT_DATA_FILE` stays the wiring asset" — that constant
  no longer exists, F-20; there is no default and **every** load names its file.)

### Interpreter step vocabulary

- **Interpreter step vocabulary (owner-locked, MINIMAL — no loose-formula generalization; the asset
  normalizes every formula to `base` = the step's target value + EXACT param names).** Beyond the wiring
  set, the pure `ratePipelineInterpreter.ts` supports: `component_band` STRING-EQUALITY bands (band_on read
  from the matched item, falling back to the selection) alongside the legacy numeric comparator bands; a
  `scale` value-from-attribute multiply (a `*_from_attr` param binds the selected attribute's value;
  missing/non-numeric → HONEST no-compute, never a zero default); `match_master_row` on the
  stored-vs-selected INTERSECTION (a row matches on the keys it carries, exact where they overlap — wiring,
  whose key sets coincide, is unchanged); and a conditional `component` (params resolved by attribute
  conditions on the selection, formula may be param-only — an unmatched condition is an HONEST no-compute).
  A conditional `component` may ALSO carry a `target` (base from the matched row) together with its
  conditions (e.g. the tray `cover`, `base*factor`) — this shape needed no interpreter change.
  **EA-2b — the CORRECTED cable-tray config is FOUR pipelines** (supply/install/bcs/bcs_install):
  conditional-component adders (cover / ceiling 106 / refill 180 / cutting 200) + an install rate read
  **OFF THE TRAY ROW ITSELF** (**SUPERSEDED at F-16 2026-08-13** — this was a width-table match into the
  parallel kind `tray_install_rate` ×4; see the F-16 invariant below). The old single `tray_boq` (install = supply ×0.2, golden 280/60)
  was WRONG and is DELETED; the regression-canary goldens t1/t2/t3 (431/120/297/0, 415/120/286, 410/200) are the pins,
  machine-verified (config-data preview gate + vitest + live Derivation), so the tray is OFF the manual
  verification list. **EA-2c — `component_ref` (a NEW step): base from a SEPARATELY-REFERENCED master row**
  matched by `ref.kind` AND every `ref.attributes` (exact canonical, this discipline). UNIQUE resolution:
  zero OR multiple matches is an HONEST no-compute (never zero-by-default, never pick-first); the referenced
  row's `target` binds as `base`, then conditions/params/formula per the component contract; the trace names
  the referenced row (`StepTrace.refItem`). It is a first-class vocabulary member (client STEP_VOCABULARY +
  server `_KNOWN_STEP_TYPES`/`_validate_config`). **Owner correction: the earthing adder ADDS A BUS BAR (the
  existing Bus bar earthing_item row), NOT an earth chamber** (the chamber attempt was reverted, asset v8
  skipped v7->v9). This is ONE ROW, TWO ROLES (requirement #7, shared items stored once): the Bus bar row
  prices both as a selectable item AND as the adder; an edit to it flows into both. **component_ref is the
  ASSEMBLY PRIMITIVE's simplest form.** **EA-4a SHIPPED the assembly engine (owner-locked):** two pure-TS
  shapes — `circuit_fit` (sizes conduit + counts circuits: `overall_dia = sum sqrt(sqmm/pi)*2*core`;
  `fitted_size` = smallest usable-dia >= dia; `circuits = ROUNDDOWN(usable/dia)`; `conduit_qty =
  ROUNDUP(length/circuits)`; binds into ctx) and **`component_ref` extended** (ref attrs literal | `@attr` |
  `@fitted_size`; `rate_stages [{mult,round?:up0|up-1}]` with PER-STAGE rounding; `qty` = number |
  `{from_attr}` | `{from_fit}` | `{if_attr,then,else}`; `value = staged_rate * qty`; UNIQUE resolution else
  honest no-compute; both obey Option-C never-throws). **PER-STAGE ROUNDING is INTENTIONAL and is the
  STANDING RULE** -- it ORIGINATED in the guiding sheet, retired 2026-08-19, and the behaviour is
  unchanged (install switch `ceil(list*0.3625)` THEN `*0.2` UNROUNDED — pw1 `155*0.2=31`, pw2 White
  `131*0.2=26.2`); do NOT collapse to one final round. **`point_wiring` is LIVE** (14 defs, 3 pipelines);
  goldens **pw1 1869/735/1370** + **pw2 1823/722.2/1342** (MS→3 circuits; the fractional 722.2 pins per-stage
  rounding) are config data AND standing pins — a golden's attrs are an ATOMIC SET. **A switch-only light
  point (socket_item null) is an HONEST NON-COMPUTE — the EA-4a-r acceptance case, not a defect** (EA-4a-r
  adds a `None` socket next). **The nine `extraction_defaults` (owner-locked):** a config default is INJECTED
  into the extraction prompt and, where the row text gives no positive identification, returned with moderate
  confidence AND stamped `defaulted:true` (raceway also carries a `text_override`); ABSENT => byte-identical.
  **`values_from` is resolved in BOTH surfaces** — `RateMasterDerivation` AND the editor helper
  (`pricingSheetHelper.attributeOptions`, options from the live master by kind+where) — so an AI-extracted
  item with no static `values` still DISPLAYS in the panel select and a partial row completes from the
  catalog. **EA-4a-r SHIPPED the NONE mechanism (owner-locked):** a composite component may be POSITIVELY
  ABSENT -- the sentinel string `"None"` (distinct from blank=unknown) makes that line an EXPLICIT ZERO
  (`export const NONE_SENTINEL`). Config: an attr def carries `allow_none` + `disables_when_none` (the dependent
  attr ids greyed/cleared when it is None -- e.g. plate_item -> [plate_qty, back_box]); a `component_ref` carries
  `none_skips` (a ref @attr resolving to "None" -> the component is 0, fired BEFORE the ref lookup, so
  `socket_item="None"` doesn't abort; back_box binds @plate_item so plate=None zeroes it too); `circuit_fit`
  carries `optional_wire_when_none` (that wire is omitted from the dia -> single-wire fit). **The None affordance
  is GENERIC + input-appropriate:** a CHOICE def offers "None" at the top of its select; a NUMBER def offers a
  "None" CHECKBOX beside the numeric input (checked -> sentinel + input greys/clears) -- both in the Derivation
  AND the editor panel. `coerceForMatch`/`_coerce_value` PRESERVE "None" for an allow_none def (number included).
  Extraction injects "None" as a valid value + a guidance line ("None when the bill names no such component;
  null only when too vague"); `extraction_none_guidance` may be a custom string OR a truthy flag. Goldens: **pw3**
  (switch-only, socket="None") -> supply **1682**; single-wire (wire2="None") -> **1362**. A switch-only light
  point (socket null, no None) stays honest no-compute until the None is set. **EA-4b SHIPPED switches_point +
  the industrial_sockets paired-MCB (DATA-ONLY -- NO interpreter change; every shape is existing vocabulary):**
  `switches_point` is a 6-line switch/socket/plate/box assembly (TWO None-able socket slots; distinct from
  point_wiring -- no circuit_fit/wires; golden sp1 2320/470/1600); `industrial_sockets` gained a `paired_mcb`
  `component_ref` that is CROSS-CATEGORY (ref.kind `db_switchgear_item`) + gated by a `qty if_attr` interlocked
  rule (`{item:"...Interlocked"}?0:1`), with **`extraction_defaults={paired_mcb:"None"}` the production fix** so a
  socket-only row prices instead of refusing (absent=unknown->no_match; "None"=positive-absence->0 line -- the
  EA-4a-r distinction, owner-locked). Tray ceiling-accessories are a CONFIRMED FIXED 106 scalar (do not make
  adjustable this era). **EA-4c SHIPPED the DB build-up + the `lookup_or_ratio` interpreter step (owner-ruled
  ONE new capability -- the IFERROR install, whose ORIGIN was the guiding sheet, retired 2026-08-19; the
  behaviour described here is the standing rule):** the build-up is FIVE FIXED None-able
  MCB slots (originally mirroring the sheet's I10:I14) + a `db_shell` slot (allow_none -- **MCB-only, shell None, is a REAL
  product = the sheet's former `IF(J9=0)` branch**, the same module pricing bare MCBs) + enclosure, summed x0.495
  (supply) / x0.3 (bcs); supply + bcs are EXISTING vocabulary (`component_ref none_skips` cross-kind to the NEW
  `db_shell` kind, `sum_components`, `scale`, `roundup`), so the earlier "variable-length list step +
  extraction-payload extension" prediction was WRONG -- the scalar one-attribute-set-per-row payload carries the
  fixed slots and needed NO extension. ⚠️ **SUPERSEDED AT F-17 (2026-08-13/14): the DB install is now a PLAIN
  RATIO — `scale` (m 0.20) + `roundup` (digits -1) — and `lookup_or_ratio` HAS NO SHIPPED CONSUMER.** The
  three-way description that follows is HISTORY; the step remains in the interpreter's vocabulary but no config
  executes it. **`lookup_or_ratio` was the sheet's EXACT IFERROR three-way install**
  (owner contract, do NOT improvise): (a) `when_shell_absent.attr=="None"` -> `ROUNDUP(ratio.of x ratio.mult)`
  [shell-absent]; (b) else the unique install-table lookup (`kind`+`item`==`@attr`) resolves -> `ROUNDUP(matched
  [target] x mult)` [table-hit]; (c) lookup MISS -> `ROUNDUP(ratio.of x ratio.mult)` [IFERROR fallback]. A ratio
  branch with an uncomputed `ratio.of` is an HONEST no_match; a malformed shape NEVER throws (Option C ->
  `unsupported`); the trace NAMES the branch. Pass-through in `rate_master._KNOWN_STEP_TYPES` (no deep
  validation; its `@db_shell_item` is reference-guarded via the supply `component_ref`s). Goldens dbu1 (VTPN
  fallback 24360/3660/14760) / dbu2 (TPN 8WAY table-hit install 1500) / dbu3 (MCB-only shell None 23840/3580/
  14450). **This CLOSES the assembly-category arc (point wiring, switches point, industrial-socket pairing, tray
  accessories [fixed], DB build-up all live).** A discarded v16b data-only attempt (shell REQUIRED, no
  none_skips) was reverted for this owner ruling.
  **EA-4d (owner-locked) supersedes the db_switchgear extraction + install-rounding invariants (asset v17,
  sha `c41ba8e7ce2e0b8b`):** (1) the DB SINGLE-ITEM path is REMOVED -- `db_boq`/`db_install_nondb`/
  `db_install_db`/`db_bcs` pipelines + the `family`/`item` attrs are GONE (they had NO sheet-cell basis; the
  whole guiding DB block IS the build-up). db_switchgear carries ONLY the 3 build-up pipelines; the 137
  `db_switchgear_item` master rows stay (the build-up slots reference them). (2) db_switchgear is the FIRST
  `matching_mode: "composite_decomposition"` category -- a GENERAL extraction mode driven ENTIRELY by
  `composite_slots` (shell / repeatable `{prefix,count,...}` -> enumerated slot attrs / fixed) +
  `decomposition_rules`, with NOTHING db-specific in `extraction.py`; **a second composite (switches_point /
  industrial sockets / future HVAC) opts in by config alone -- zero code change** (seam = `select_prompt_text`
  + `build_slot_spec`; prompt asset `prompts/boq_composite_decomposition_prompt.md`). Owner resolution rulings
  (in the prompt + `decomposition_rules`): CURVE BoQ-stated->UPS-context-D->default-C; AMP exact-or-NEXT-HIGHER
  (never lower), range takes highest; PARTIAL pricing (un-cataloguable components -- ATS, standalone bus bar,
  weatherproof enclosure, module-flexi shell, bespoke DB -- left out, never a wrong pick; whole-row no-match ->
  all null). (3) `lookup_or_ratio` now honors `round_lookup` (table-hit) + `round_ratio` (ratio branches)
  SEPARATELY; v17 sets `round_lookup: null` (table-hit UNROUNDED `VLOOKUP*1.5`, sheet-faithful BY ORIGIN -- the
  sheet was retired 2026-08-19 and the behaviour stands) + `round_ratio:
  -1`; the legacy single `round` stays the fallback for both. Goldens: dbu1 fallback 24360/3660/14760, dbu2
  table-hit 1500, **dbu4 TPN-6WAY table-hit install 1275 UNROUNDED** (the fix; the EA-4c 1280 was the drift);
  d1/d2 removed.
  **A functional config with a RED preview gate is exactly what the gate exists to surface -- even when the miss
  is in the golden, not the pipeline (two i1 golden defects caught + fixed by regenerated assets at EA-4b).**
  **The wiring + point_wiring + switches_sockets goldens are the standing regression pins (`switches_point` was RETIRED 2026-08-08 and its `sp1` golden went with it); the wiring-asset
  invariant sha is `645a81d6841254e4` (2026-08-09, the install step function -- was `76e09bba0d7affa1` at ext-b 2026-08-05, and `dcc9b2ea69f072bb` before that; the owner ACCEPTED each break. The earlier `c10509…` was a stale carry-error).** The Rate Master category selector is
  REGISTRY-driven (`rateMasterRegistry.ts`), not config-read. The pricing-sheet helper stays wiring-only
  and shows its category coming-soon note for other categories (honest no-compute). A `scale` step whose
  TARGET RATE is missing (`null`/`NaN`) SKIPS that output (renders absent, never invented as 0) while the
  pipeline's other outputs still compute — the HONEST-PARTIAL rule (a source row with supply but no install,
  or vice-versa, prices only what exists).

### The guiding-sheet authority rule, and retirement by declaration

- **RETIRED 2026-08-19 -- THE GUIDING-SHEET AUTHORITY RULE.** A standing law (2026-07-29) required a
  rate-master category to have a block on the **ALL ITEM WISE RATE** sheet before it could get
  FINALIZED rules; no block meant no rules. The owner RETIRED it with the sheet on 2026-08-19.
  **NOTHING replaces it: a category needs no external authority to get finalised rules.**
  **Corollary:** where the guiding block carries its rates DIRECTLY, the block IS the table (no background-sheet dependency) — **miscellaneous** is the first such
  case (its items carry `boq_supply`/`boq_install` that ARE the BoQ rates; `misc_boq` is direct factor 1.0,
  `misc_bcs` = `boq*0.8` with install 0). The EA-1 "UPS" decode was a misread **Floor BOX** block: UPS is
  removed (excluded-by-ruling) and **popup_boxes** is the corrected decode (per-module, the
  value-from-attribute shape). A category may be committed DATA-ONLY (empty `pipelines: {}` — attribute
  definitions + items, no derivation) when its ruleset is not yet authored; **lighting_mgmt_system** is the
  first, to be authored in-system later (the loader + all four surfaces + the preview gate tolerate empty
  pipelines honestly — no derivation output, no crash). **EA-2 SHIPPED the in-system authoring path:**
  `_validate_config` now ACCEPTS empty `pipelines: {}` (a non-empty pipelines object is still fully
  validated), and the RM-4b Pipelines tab had an **Add-pipeline affordance** (REMOVED with the tab in ADP-4b D9 --
  structure now changes only by a new asset version).
  `_KNOWN_CONFIG_KEYS` also gained FOUR pass-through keys (`identity_attribute_id`, `matching_mode`,
  `notes`, `pipeline_labels`) stored VERBATIM and NOT structurally validated (like `item_kinds`) —
  REQUIRED because RM-4b resubmits the whole config, so an item-identity config (or the wiring
  `pipeline_labels` edit) would otherwise be rejected as an unknown key.
- **Retired-scope supersede (loader, owner-locked).** A multi-config payload may declare `retired_kinds` /
  `retired_category_ids` — kinds/categories dropped from THIS payload that a `replace=True` must ALSO
  deactivate (a second scoped-supersede beyond the payload's own kinds/categories), so a retired
  kind/category left active from a prior batch (e.g. ups after the Floor BOX correction) is superseded rather
  than left orphan-active. Freeze-and-supersede (rows retained), logged in the load summary; the
  wiring-untouched invariant is unaffected.
- **⚠️ A CATEGORY IS RETIRED VIA `retired_category_ids`, NEVER BY OMISSION FROM AN ASSET (owner-locked).**
  `_load_multi` computes its supersede scope from the PAYLOAD, so a category simply DROPPED from the
  asset is never touched by a `replace=True` and stays **ORPHAN-ACTIVE** — still `active = 1`, still
  served by every active-only reader, while the asset that is supposed to define it no longer mentions
  it. Naming it in `retired_category_ids` is the only thing that deactivates it. **There is NO delete
  path** — not in the loader, not in any admin write endpoint (the item-level one is even named
  `deactivate_…` and RETAINS the row); the whole module is freeze-and-supersede, so "delete this
  category" always means "retire it", and a hard delete would be a manual DB operation outside every
  audited path.
- **The Rate Master category picker is REGISTRY-driven, not config-driven, so a retired category must
  leave `rateMasterRegistry.ts` in the SAME change.** The list the picker renders comes from the
  registry; retiring the config alone leaves the category on offer and renders
  "No active config found for …" when it is chosen.

### The asset is exported from the database

- **⚠️ THE ASSET IS EXPORTED FROM THE DATABASE — `services/boq_rate_master/exporter.py`
  (owner-locked).** The DB is the source of truth and the asset is BOOTSTRAP-AND-SNAPSHOT only.
  Running the export is what keeps a re-import safe: the file provably matches the DB, so a load can
  only replay what is already there. `build_asset(discipline)` returns the dict `_load_multi`
  consumes; `serialize_asset` is the ONE serialisation (`indent=1`, `ensure_ascii=False`, **no
  `sort_keys`** — ordering is deterministic by construction and re-sorting would reorder the verbatim
  blobs). **Two exports of an unchanged database are BYTE-IDENTICAL** — nothing in the payload is a
  timestamp, a batch id or a hash.
- **⭐ CONFIG BLOBS ARE EMITTED VERBATIM — never enumerate keys, never rebuild, never filter
  (owner-locked).** No two configs share a key set, 15 keys have NO screen control and 8 reach the AI
  prompt, so a fixed-schema export would silently drop the 21st key the day someone adds one — and
  `_validate_config`'s allowlist has already had to widen six times, so that day comes. `attributes`
  and `rates` are emitted whole for the same reason. Pinned by a test that plants a key nothing in the
  codebase knows about and proves it survives export AND re-import.
- **WHAT THE EXPORT EMITS AND DROPS.** Per item, exactly 7 keys in order: `kind`, `brand`, `unit`,
  `attributes`, `rates`, `source`, `item_uid` — ⚠️ `source` MUST be a dict on every item or
  `_validate_items` throws. Top level: `discipline`, `items`, `category_configs`, `goldens`,
  `source_workbook`, `retired_kinds`, `retired_category_ids`, and (F-19) `retirement_reasons`.
  **NEVER emitted:** `name`,
  `import_batch`, `creation`, `modified`, `owner`, `active` — row identity regenerates on every
  import by design, which is exactly why `item_uid` exists and IS emitted. **Deliberately dropped as
  archaeology (owner-ruled, do NOT preserve or merge from the previous file):** `sha256_prefix`,
  `extracted_at`, `provenance`, `excluded_categories`, `slice_note`, `merged_from`, and `source.col`
  on the 27 db_shell items.
- **⚠️ RETIREMENT COMES FROM THE TABLE, NEVER A FILE HEADER.** `retired_kinds` /
  `retired_category_ids` are read through `retirement.get_retirement_lists`. A discipline with no
  retirement rows exports two EMPTY lists — inheriting a header would make a fresh discipline claim
  retirements it never made.
- **⚠️ REMOVING ITEMS FROM AN ASSET DOES NOT DEACTIVATE THEM — `retired_kinds` is the ONLY mechanism,
  and the list is ADDED to, never replaced (owner-locked, F-16 2026-08-13).** `_load_multi` computes
  its supersede scope from the PAYLOAD's OWN kinds, so a kind merely dropped from an asset is never
  named by `_deactivate_scope` and its rows stay **ORPHAN-ACTIVE** — still served by every active-only
  reader, while the asset meant to define them no longer mentions them. This is the kind-level twin of
  the category rule above, and it is SELF-SUSTAINING once declared: the exporter rebuilds the list from
  the retirement TABLE, so every later export carries it. **Replacing rather than appending would
  silently UN-RETIRE an existing entry.** The retirement row is minted with a BLANK reason — see F-19.

### The parallel-row pattern (F-16 / F-17)

- **✅ THE PARALLEL-ROW PATTERN IS CLOSED (F-16 + F-17). The governing principle STANDS AS DESIGN LAW
  for every future kind: adding ONE item must never require a second, hidden row for that item to price
  completely.** The census was EXHAUSTIVE and both instances are now fixed — `tray_install_rate` (F-16,
  moved on-row) and `db_install_rate` (F-17, replaced by a ratio). `popup_box_module` remains a
  rate-table row by the boundary test but carries **both** rates on its one row — NO ACTION.
- **db_switchgear INSTALL IS A PLAIN RATIO OF THE CALCULATED SUPPLY (owner-locked, F-17):**
  `ROUNDUP(supply x 0.20, -1)` for **all 27 shells**, where `supply` is the WHOLE assembly
  (shell + 5 MCB slots + enclosure, x0.495). It replaced `lookup_or_ratio`'s 8-row `db_install_rate`
  table (x1.5, 8 shells) and 0.15 fallback (19 shells). **A flat per-shell figure could not see the
  MCBs — that is the whole point.** A DELIBERATE REPRICING that moves **both ways**: on a bare shell
  install rises on 21 and **falls on 6** (table-path shells whose flat figure exceeded 20% of a bare
  supply); loaded with four MCBs it rises on all 27.
  **⚠️ THE STEP IS `scale` + `roundup`, NOT A TRIMMED `lookup_or_ratio` — and the alternative was
  MEASURED, not assumed.** Deleting only the step's `lookup` key is **FATAL**: the interpreter reads
  `s.lookup.item` unconditionally, so Option-C degrades the pipeline to `unsupported` and **every DB
  install blanks**. Keeping the step with `ratio.mult 0.20` is numerically identical but leaves a
  dangling reference to a retired kind and a trace saying *"table miss"* about a table that no longer
  exists. `round_ratio: -1` is retained as BEHAVIOUR by the explicit `roundup` step.
  **`lookup_or_ratio` now has NO shipped consumer** — it stays in the interpreter vocabulary, executed
  by nothing (a fact, not a problem; a substring search still finds it in `db_switchgear`'s `notes`,
  which is archaeology and is meant to stay — assert over STEP TYPES, never over serialized config).
- **A `db_shell` PRICE AND A `db_switchgear_item` PRICE FOR THE SAME PRODUCT NAME ARE DIFFERENT ROWS IN
  DIFFERENT CATALOGS (F-17 / Finding B).** The v30 merge deduplicated **`db_switchgear_item`** and
  completed correctly; the 12,133 that survived afterwards was the **`db_shell`** catalog's own row for
  the same product — a different kind with a different rate key (`shell_rate` vs `list_price`), never
  part of that dedup. The "the merge missed a twin" framing was a **MISREAD**. Owner ruling (F-17 R1):
  the shell adopts **12,881**, the higher figure, for safety — **a new pricing decision, not a repair.**
  26 of the 27 shells have no `db_switchgear_item` counterpart at all, so "these two numbers differ" is
  not by itself evidence of a defect.
- **A CATEGORY'S INSTALL RATE BELONGS ON THE ITEM ROW, NOT IN A PARALLEL RATE TABLE (owner-locked,
  F-16).** Governing principle: **adding ONE item must never require a second, hidden row for that item
  to price completely.** Cable tray's install was a second `match_master_row` into `tray_install_rate`
  ×4, so a width absent from those 10 rows priced supply, skipped install and warned about nothing.
  Each `cable_tray` row now carries an `install_rate` holding the FINAL effective per-metre figure (the
  ×4 **baked in — never multiply it again**), read verbatim off the row the supply match already found;
  the kind is retired and `item_kinds` is `["cable_tray"]`. **A ratio was REJECTED FOR TRAY ON
  MEASUREMENT** (implied ratio spans 0.1083–1.3077 across all real combinations, a 1107% spread) — do
  not propose one. The parallel-row census is EXHAUSTIVE: exactly TWO instances existed,
  `tray_install_rate` (silent no-compute, fixed here) and `db_install_rate` (fails safe to a 0.15
  ratio; **fixed at F-17**); `popup_box_module` is a rate-table row by the boundary test but carries both
  rates on its one row — NO ACTION. Boundary test: *could the referenced row plausibly appear on a BoQ line?*

### Export fidelity, the mint gate, snapshots, and the export endpoint

- **⚠️ `source_row` IS ALWAYS EMITTED, INCLUDING 0.** The 27 db_shell items hold `source_row = 0` in
  the database and 0 is what the database says; omitting it to reproduce the old asset's absent `row`
  would be the export inventing an absence, and it would conflate a genuine row 0 with "no row" —
  which matters because `create_rate_master_item` stamps `source_row = 0` on every manually created
  item. It is also the option with no special case, so byte-stability comes for free.
- **⚠️ A RE-EXPORT LEGITIMATELY DIFFERS FROM THE PREVIOUS ASSET IN TWO WAYS, AND NEITHER IS A
  DEFECT.** Verbatim blobs GAIN `discipline` on 11 configs and `goldens` on `switches_sockets`,
  because the loader stamps both at ingest and the export reproduces what is stored. Expect exactly
  that; anything else is a real difference and must be classified.
- **⚠️ THE MINT GATE CANNOT VALIDATE THIS EXPORT.** Its atom vocabulary is `kind:<k>` — blind below
  the kind level (it missed a dropped item in slice 1 and a per-item key in slice 2). Run it (#187),
  but **the ROUND TRIP is the real gate**: export, load into a scratch discipline, compare axis by
  axis including `item_uid` and the retirement entries.
- **`BoQ Rate Master Snapshot` retains every export — KEEP THE NEWEST 10 PER DISCIPLINE
  (owner-ruled), pruned on write.** `payload` is **Long Text, not JSON**, deliberately: a snapshot
  exists to be RESTORED, so byte-fidelity of the stored text is the point and Frappe must never
  hydrate and re-serialise it — which also sidesteps the list-valued-JSON wall that forces
  `Pricing Workbook Version`'s prune to use a raw `frappe.db.delete`. `version` is `(max existing) + 1`
  and is **never reused after a prune**, so a version number identifies one snapshot for the life of
  the site. `track_changes: 0` — a snapshot is already immutable evidence.
- **⚠️ THE EXPORT ENDPOINT IS ADMIN-GATED, UNLIKE THE SHAPE IT CLONES.**
  `rate_master.export_rate_master_asset` copies `export_priced_workbook`'s
  `{filename, content_type, content_base64}` download shape but **NOT its bare login-only gate** — it
  uses the existing `_require_rate_admin` (`pricing._is_nirmaan_admin`), because an export hands over
  the whole priced catalog. **A web request cannot write into the repo and nothing tries**; the file
  is returned for download and retained as a snapshot, and committing it stays a human act.

### BoQ Rate Master Retirement - the retirement table

- **⚠️ RETIREMENT STATE LIVES IN `BoQ Rate Master Retirement`, BECAUSE IT CANNOT BE DERIVED
  (owner-locked).** One row per retired thing: `discipline` + `scope_type` (`kind` | `category`) +
  `scope_value`, with OPTIONAL `retired_at` / `retired_by` / `reason`. `retired_kinds` and
  `retired_category_ids` are the ONLY two loader inputs consumed to drive behaviour and never
  persisted — the whole effect is `active = 0`, which is **INDISTINGUISHABLE from an ordinary
  supersede** — so an export built from rows alone would drop them silently.
- **⚠️ THE DERIVATION "a kind/category with rows but none active" WAS MEASURED, MATCHED, AND
  REJECTED.** It matches the known entries exactly on a populated database and is still unusable: it
  returns **EMPTY on a fresh bootstrap database**, so the lists would vanish in precisely the case the
  asset exists to serve. It is also coupled to history retention (archiving superseded rows would
  silently shrink it) and cannot tell "deliberately retired" from "happens to have no active rows just
  now". Do not reintroduce it.
- **⚠️ PAYLOAD IS THE INSTRUCTION, TABLE IS THE RECORD.** `_load_multi` records a retirement as a
  SIDE EFFECT of a payload declaring one (`retirement.record_retirements`, riding the loader's single
  commit). **The table is NEVER read to drive deactivation** — `_deactivate_scope` still takes its
  scope from the payload alone, and mixing the two would change import semantics. Pinned by a negative
  test: a retirement recorded for a kind the payload does NOT retire must leave that kind active.
- **⚠️ THE HAZARD THIS GUARDS IS REACHABLE, and it is `switches_point`.** Its config still exists in
  the `v22` asset ON DISK: load v22, then load an export that has lost `retired_category_ids`, and it
  stays **ORPHAN-ACTIVE** — active in the database, absent from the asset meant to define it. Three of
  the four retired things cannot be re-activated by any asset on disk; that one can, with two commands.
  Separately, the mint gate treats these lists as its **ONLY machine-readable retirement declaration**
  (`retkind:` / `retcat:` atoms), so losing them makes every FUTURE retirement surface as an
  undeclared, unexplained loss.
- **⚠️ UNIQUENESS IS STRUCTURAL, NOT CHECKED.** `autoname` is
  `format:{discipline}::{scope_type}::{scope_value}`, so the tuple IS the primary key and a duplicate
  is a PK collision rather than a validation that could race or be skipped (the deterministic-PK
  precedent the pricing lock already sets). **No unique index and no duplicate-checking validate hook
  is needed, and none exists.** ⚠️ A PK violation ABORTS the postgres transaction, so any test probing
  it must wrap the probe in a savepoint or every later statement in that transaction fails.
- **⚠️ PROVENANCE IS DELIBERATELY EMPTY ON BACKFILLED ROWS.** The loader never recorded when, by whom
  or why; the only signal is a batch `creation` timestamp, which is approximate. **A field asserting a
  precision it does not have is worse than an empty one** — never back-infer `retired_at` /
  `retired_by`.
- **⚠️ KNOWN GAP (not fixed): the SINGULAR-config loader path ignores the retirement lists entirely.**
  `retired_kinds` / `retired_category_ids` are read only inside `_load_multi`; `load_rate_master`'s
  singular `category_config` branch never reads them and therefore never records them. No shipped
  asset takes that branch, but the gap is real and is pinned by an assertion in the cert.

### item_uid - the stable item identity, and its backfill

- **⚠️ `item_uid` IS THE STABLE ITEM IDENTITY, AND `name` STRUCTURALLY CANNOT SERVE (owner-locked).**
  `BoQ Rate Master Item.item_uid` (`Data`, `search_index`) is the durable handle a CSV round trip
  (download -> edit -> upload) matches on — "matched ids replace, blank ids add" is undefined without
  it, and content matching turns every rename into a silent duplicate. **`name` cannot be reused for
  this:** every import INSERTS fresh documents, and freeze-and-supersede **RETAINS** the superseded
  row, so its `name` stays OCCUPIED — a new row reusing it is a primary-key collision. A separate
  field has no such constraint, and **MANY ROWS SHARING ONE UID IS THE POINT**: every historical
  version of an item can carry the same uid.
- **⚠️ THE UID IS STAMPED, NEVER CONTENT-DERIVED (owner-locked).** Form: `rmi-` + 12 lowercase hex
  (16 chars — opaque, prefix-consistent with the module's `rmbulk-` / `manual-` provenance prefixes,
  and short enough to sit in a CSV cell). **A content hash is EXCLUDED and the reason is decisive:**
  the id would CHANGE when an attribute is edited, so an edited row would return carrying a different
  id, be read as an insert, and leave the original active — a silent duplicate on every rename, which
  is the exact failure the uid exists to prevent.
- **⚠️ THE UID IS NOT UNIQUE ON THIS TABLE — do NOT add a UNIQUE constraint.** It is unique only among
  `active = 1` rows; superseded rows legitimately share a uid with their successor, and that sharing is
  what would make history traceable. The field carries a **plain btree `search_index` only**. A partial
  unique index over `active = 1` is possible but is NOT applied.
- **⚠️ THE BACKFILL IS ACTIVE-ROWS-ONLY, AND HISTORY IS DELIBERATELY EXCLUDED (owner-locked).** A
  superseded row has **no reliable key to its successor** — the only handle is content, and content is
  exactly what changes between versions, so a historical backfill could only ever be approximate.
  `scripts/backfill_rate_master_item_uid.py` is a one-off maintenance script (NOT a patch — it seeds
  data, it does not migrate structure), it is idempotent, and it **REFUSES and writes nothing unless
  every active row pairs to EXACTLY ONE asset item** on `(kind, brand, attributes)`. **`brand` is
  load-bearing in that tuple**: several `lms_item` pairs are identical on `(kind, attributes)` and
  differ only by brand, at materially different prices, so pairing without it mis-assigns their uids.
  **The asset and the DB are stamped in the same run with the same value**, so a re-import reproduces
  the identity rather than minting a new one; the loader carries `item_uid` through at both insert
  sites exactly as it carries `brand`/`unit`. A legacy asset carrying no uid still loads, with the
  field left BLANK — never a fabricated value.

### The CSV round trip - upsert, preview, and the interim config procedure

- **⚠️ THE CSV UPLOAD UPSERT IS UID-KEYED, AND ABSENT ITEMS ARE LEFT UNTOUCHED (owner-locked).**
  `services/boq_rate_master/csv_importer.py` reads back the CSV `csv_exporter` emits: a row whose
  `item_uid` MATCHES an active item **REPLACES** it, a row with a **BLANK** `item_uid` is **ADDED**
  with a freshly minted uid, and **an active item ABSENT from the file is LEFT UNTOUCHED**. That last
  is the safety property of the whole feature — a partial upload can never delete anything. A uid
  present in the file but matching NO active item is an **ERROR named in the preview**, never an
  insert: it means a stale file or a hand-typed id, and inserting it would mint the silent duplicate
  `item_uid` exists to prevent. **⚠️ THE UPLOAD MUST NEVER BE ROUTED THROUGH `loader.py`** — a
  `replace=True` supersedes an entire SCOPE (every active row whose KIND is in the payload) and would
  wipe every item the file omitted. **Freeze-and-supersede is intact and is what makes "replace"
  safe:** a matched row is not mutated in place; its document is flipped `active = 0` (RETAINED) and a
  NEW document is inserted carrying the SAME uid. The only difference from the loader is the SCOPE of
  the supersede — matched UIDS, not payload KINDS — which is precisely why absent items cannot be
  touched. The MODE (`category` vs the `category`-column-bearing `all`) is INFORMATIONAL: items carry
  no category, so the upsert is mode-independent and both shapes give the same result.
- **⚠️ THE UPLOAD IS TWO STEPS, AND A SNAPSHOT IS WRITTEN BEFORE ANY WRITE (owner-locked).**
  `preview_rate_master_csv` is READ-ONLY (it opens no transaction and is safe to run against live
  data); `apply_rate_master_csv` is the only writer and **RE-BUILDS the plan from the live catalog**
  rather than trusting anything posted back, so a doctored plan cannot be applied. The preview's
  `digest` fingerprints the decision AND the rows it was computed from, and a stale one is REFUSED —
  the honest answer when the catalog moved between the two steps; an unrelated edit elsewhere is
  deliberately NOT in the fingerprint. The apply takes a slice-4 **SNAPSHOT FIRST, in the SAME
  transaction** — that is the rollback path, and `apply_plan` never commits, so the endpoint's single
  `frappe.db.commit()` makes the whole thing ALL-OR-NOTHING: a malformed row rejects the WHOLE file,
  and the snapshot can never exist for an upload that did not land. A plan with nothing to apply
  writes no snapshot (nothing to roll back to, and it would evict a real one from the keep-10).
- **⚠️ THE PREVIEW IS THE DEFENCE AGAINST EXCEL, AND NOTHING IS SILENTLY REPAIRED (owner-locked).**
  Expanded by default: **every new item, and every rate move of 10% or more IN EITHER DIRECTION**
  (₹26,100 for ₹2,610 is invisible in a count; ₹261 for ₹2,610 quotes catastrophically low — so the
  threshold is on the ABSOLUTE move). A move a percentage cannot describe — a rate appearing,
  disappearing, or leaving zero — counts as major too. Everything else collapses behind a count and is
  one click from open: **collapsing is about attention, not access.** Changed-ness is decided by
  comparing the value that WOULD BE STORED against the value that IS stored, **type-strictly**
  (`json.dumps`, so a stored `2.0` and a typed `2` are told apart), never by comparing display text —
  which is what stops a mangled value slipping through as "unchanged". A value we cannot read
  (`1,234.50`, a currency symbol) is REJECTED BY NAME rather than "helpfully" fixed. **A blank cell
  means "empty or absent", and where the stored value is ALREADY empty or absent nothing changes** —
  which is what makes an unedited download/upload round trip a genuine no-op; a cleared ATTRIBUTE is
  REMOVED (attributes have no live null convention) while a cleared RATE becomes `None` (they do).
- **⚠️ THE UPLOAD'S ATTRIBUTE SPACE IS DECLARED ∪ OBSERVED, UNLIKE THE RM-4a ITEM ENDPOINTS.** Three
  live keys (`family`, `location`, `pricing_mode`) are carried by real items and declared by NO
  config, so a declared-only space would reject a faithful round trip of those rows;
  `update_rate_master_item` / `create_rate_master_item` validate against the declared set alone and
  would indeed refuse them. Measured: the attribute and rate key spaces are DISJOINT, and a name in
  both is refused outright — the export emits ONE column per name, so the FILE would be ambiguous and
  an import cannot repair an export that cannot represent the data.
- **⚠️ INTERIM CONFIG PROCEDURE (owner ruling 2026-08-13, until a config authoring surface exists):**
  a config change is made by **exporting the asset, editing it, and reloading it**. **STANDING RULE:
  NEVER LOAD AN ASSET THAT WAS NOT EXPORTED MINUTES EARLIER.** A load is `replace=True` and supersedes
  everything in scope, so a stale file wipes every change made since it was exported; and any asset
  older than the `item_uid` slice carries no `item_uid`, so loading one would BLANK every id — which
  breaks the CSV round trip outright, since a blank uid reads as "add this item".

### One Electrical asset - the merge, its rulings, and the benchmark

- **⚠️ A TEST IS UPDATED TO MATCH A RULING, NEVER A RULING TO MATCH A TEST (owner-locked).** An
  asset-pinned test that disagrees with the live asset is asserting the shape a ruling REPLACED — i.e.
  a defect — so the assertion moves and carries an INLINE COMMENT naming the ruling it now encodes and
  why the old shape was wrong. **A test that silently changed its mind is worse than a stale one.**
  Corollary: **every current-asset pin in `test_rate_master.py` reads the ONE module-level
  `CURRENT_EALL_ASSET` constant.** Pins that are DELIBERATELY historical (`cls.eall`, the two v17 reads,
  and `LEGACY_WIRING_ASSET`) name their version explicitly and must NOT follow it — `LEGACY_WIRING_ASSET`
  in particular is the ONLY coverage the discipline-wide `_deactivate_prior` path has, because that path
  is reachable only through the SINGULAR `category_config` key.
- **⚠️ THERE IS ONE ELECTRICAL ASSET, AND THE SPLIT THAT PRECEDED IT WAS A LIVE HAZARD (merged
  2026-08-13, owner ruling).** The ONE merged Electrical asset — **named by `CURRENT_EALL_ASSET` in
  `nirmaan_stack/api/boq/test_rate_master.py`, the one authoritative pin** — carries every Electrical
  item and every category config, wiring included; **read the counts from the asset that constant
  names, never from here.** The two-asset split was **SEQUENCING, NOT DESIGN** — wiring was built
  first as a trial — and it must not be reintroduced "for safety". **THE REASON IT HAD TO GO: the two
  assets took DIFFERENT loader paths with DIFFERENT supersede semantics.** The wiring asset carried the
  **SINGULAR `category_config`** key, which routes to `load_rate_master`'s single-config path, whose
  `_deactivate_prior` runs `UPDATE "tabBoQ Rate Master Item" SET active = 0 WHERE discipline = %s AND
  active = 1` — **DISCIPLINE-WIDE**. Importing wiring with `replace=True` therefore deactivated **every
  E-ALL item**, and the live catalog survived only on an **undocumented ordering rule** (wiring first,
  E-ALL second). The batch timeline records it happening on 2026-08-09: E-ALL 22:20:33, wiring 22:20:43
  wiping it, E-ALL re-loaded 22:21:20 to repair. **The merged asset uses the LIST form, so it takes
  `_load_multi`'s SCOPED supersede and the discipline-wide `UPDATE` is never reached.** The singular
  path still EXISTS in the loader and is still dangerous — it is simply no longer reachable from a
  shipped asset, and `test_24b`'s negative half pins that (`category_config` must be ABSENT).
- **⚠️ `rate_master_wiring_cabling_v3.json` STAYS ON DISK — do NOT delete it.** It is a mint-gate
  **self-test operand** (`scripts/mint_completeness_check.py`, `do_history(WIRING)`, T4 — the wiring
  asset is the only one-filename-many-commits asset, so it is the ONLY thing that exercises the history
  walk), and it is the singular-shape fixture the ~30 single-config loader tests still need
  (`test_rate_master.LEGACY_WIRING_ASSET`). It is a **retired artefact, not a live asset.**
- **ONE ITEM WAS DROPPED AT THE MERGE, BY OWNER RULING (2026-08-13), AND NO DELETE PATH WAS ADDED.**
  `db_switchgear_item` / `TPN FLEXI DB 4 ROW 14M (DOUBLE DOOR IP 43)` existed **twice** with two prices;
  the **12,881 copy (source row 17) is KEPT**, the **12,133 copy (source row 14) is DROPPED**. It is
  simply **absent from the asset** and is superseded naturally on import — this module has never had a
  delete and the merge did not introduce one. The dropped copy is therefore absent from the asset's
  item count — **read that count from the asset `CURRENT_EALL_ASSET` names, never from here.** ⚠️ **The
  mint gate CANNOT see this**: its item vocabulary is `kind:<k>`, so a dropped *individual item* is
  below its resolution and it reported "No atoms disappeared". An `intentional_removals` entry is
  therefore inapplicable — the gate never emits an atom string for it.
- **Goldens at the merge:** wiring's five (`g1`–`g5`) are carried **BOTH** on the config **and** in the
  top-level `goldens` dict — which is what **9 of the 11** pre-existing E-ALL configs already do.
  `_load_multi` lets the top-level entry win and the two agree exactly, so `test_72`'s equality half
  holds. ⚠️ **`CLAUDE.md`'s "top-level and NOWHERE ELSE" wording is STRONGER than the code**: the
  overwrite fires **only when the top-level dict has an entry for that category**, so a config-level
  copy with no top-level twin survives untouched. Code is authoritative.
- **`wiring_cabling` deliberately carries NO `item_kinds`.** Its kinds derive from the pipelines'
  `match_master_row` (`cable`, `termination`) and the derivation is byte-equal to a declared list, so
  adding one is behaviour-neutral — but it would make the stored config differ from the live DB for no
  gain. Left absent; `test_24b` pins both the absence and the derivation.
- **Benchmark data -- CORRECTED 2026-08-19. PRODUCTION is the authority for item rates.** Deployment
  Mode made production the source of truth: **v41** adopted production cable prices (2026-08-18) and
  **v43** adopted production asset wholesale (2026-08-19). The committed asset is the one
  **`CURRENT_EALL_ASSET`** names in `nirmaan_stack/api/boq/test_rate_master.py` -- read it there,
  never from here. HISTORICAL: this entry used to name the **28-Jul benchmark workbook**
  (`rate_master_wiring_cabling_v3.json`) as the reference going forward, superseding the earlier
  25-Jul reference; **its content now lives inside the merged asset** (above). A refresh is still a
  `replace=True` re-import of a new asset (freeze-and-supersede: the prior `rmbulk-` batch goes
  inactive, rows retained).

### F-20 - no default asset; the version pin, the filename shape, the bootstrap ground

- **✅ F-20 — CLOSED (2026-08-14). THERE IS NO DEFAULT ASSET, AND A SOURCE-LESS LOAD REFUSES BY NAME.**
  `loader.DEFAULT_DATA_FILE` is **DELETED**. It named a FIXED filename, so it went stale on every mint:
  it still pointed at **v30** after F-16 shipped v31, and a path-less `load_rate_master(replace=True)`
  would have **silently reverted the WHOLE v30 scope** (12 categories, 15 kinds) — re-activating the 10
  retired `tray_install_rate` rows and stripping `install_rate` from all 450 trays — **while reporting a
  successful load**. Note the shape: it was a **scope-wide REVERT through the SCOPED multi path**, never
  a catalog wipe. **The danger was the INVITATION, not the traffic:** nothing in the repo ever opened it
  (all 68 callers pass `payload=`, `path=` was passed by nobody, and no hook / patch / fixture / migrate
  step / CI job / endpoint could reach it — strictly human-invoked), but an optional argument documented
  as *"defaults to the committed data asset"* reads like a safe convenience. `_load_payload` now refuses
  when BOTH inputs are absent, with a message that **teaches** — it names the two valid call shapes,
  warns that a file must have been exported minutes earlier because a load is a supersede, and points at
  the admin export endpoint. **The "reload BY EXPLICIT PATH" interim rule is RETIRED — the loader
  enforces it now.** ⚠️ The export endpoint still emits a differently-named file
  (`rate_master_electrical_v5.json`) from the on-disk lineage (`..._all_v<N>.json`); the two names never
  converge on their own, which is exactly why a load must always name its file.
- **⚠️ ONE AUTHORITATIVE VERSION PIN: `CURRENT_EALL_ASSET` (in `api/boq/test_rate_master.py`).** The
  loader now carries none, and the F-20 sweep fixed the third one
  (`scripts/backfill_rate_master_item_uid.py`, v30 → v31). **Any new file naming an asset version must
  justify itself against this line** — three independent pins had already drifted apart once.
- **⚠️ THE E-ALL ASSET FILENAME SHAPE IS LOAD-BEARING — A RENAME IS INVISIBLE, NOT LOUD.**
  `scripts/mint_completeness_check.py` compiles the series regex
  `^rate_master_electrical_all_v(\d+)([a-z]*)\.json$` and `uninspectable_versions()` matches **every
  file in the data directory** against it to derive which mints cannot be inspected. A file named
  outside that shape — an environment marker such as `..._dev_v43.json`, a discipline rename, any
  decoration — **does not match, so the gate never sees it**: the series appears to stop at the last
  conforming file, and that mint plus every later one silently drops out of the census. Nothing
  fails; the report is simply wrong. **A proposal to re-shape these filenames must change the regex
  in the same edit, or be declined.** Declined once already, on 2026-08-19, when a dev/prod
  environment-marker convention was proposed and the conventional name was kept instead.
- **⚠️ A VERSION MAY BE LEGITIMATELY ABSENT FROM THIS REPO, AND THE GATE IS RIGHT TO SAY SO.**
  PRODUCTION mints into the same numeric series (a rate re-entry there is exported and adopted here —
  v41 and v43 both originate in production's database, not in a dev mint), so a version production
  minted and dev never received is **genuinely uninspectable** and belongs in that report. Do NOT
  "close the gap" by renumbering an adopted asset to fill the hole: the number would then name a file
  whose content is not what production called by that name, which is worse than an honest absence.
- **⚠️ THE BOOTSTRAP GROUND (measured by the F-20 recon; do not re-derive it).** The
  *empty-check + explicit-force* contract **ALREADY EXISTS** one layer down: `_load_multi` counts the
  active scope and **refuses a non-replace load over a populated scope**, so `replace=False` IS the
  empty check and `replace=True` IS the force. A future bootstrap command is therefore a **WRAPPER, not
  a new guarantee.** And a fresh site can only bootstrap from the **REPO asset** — there is no database
  to export from — so **the committed asset's currency is a CORRECTNESS property, not housekeeping.**
  This qualifies the "the on-disk file is stale but harmless while the DATABASE is the source of truth"
  framing: true for an established site, **false for a new one**. The mint-and-bump-the-pin discipline
  applies to every future change that moves the catalog.

- **⚠️ A PRODUCTION DATA REFRESH CAN ROLL THE DEV DATABASE *BELOW* ITS OWN COMMITTED EXPORT
  (measured 2026-08-19/20; the restore is recorded in the plan doc).** The bullet above qualifies the
  "stale but harmless" framing for a NEW site. This is the third case, and the one that actually
  happened: on an ESTABLISHED dev site, refreshing the data from production replaced the whole
  rate-master scope with production's, which sat at **v43** - one mint BEHIND the asset dev had itself
  exported and committed as **v44**. The asset was not stale; it was AHEAD, and the database - the
  source of truth - was the thing that had regressed. **The runtime reads configs from the DATABASE, so
  every behaviour v44 shipped silently reverted while the repo still claimed v44 and
  `CURRENT_EALL_ASSET` still named it.** Nothing failed loudly: the app ran, priced, and looked
  correct.
- **WHAT MAKES IT DETECTABLE, AND WHAT DOES NOT.** `track_changes` is useless here - a refresh restores
  rows wholesale rather than editing them, so **zero `Version` rows** are written and an audit shows an
  untouched catalogue. The reliable instrument is the one the export already gives you: run
  `exporter.export_asset_text(discipline)` and compare its sha256 against the committed asset. Two
  exports of an unchanged database are byte-identical, so a mismatch is proof and a match is proof.
  Uniform `modified` timestamps across every config plus a single import batch corroborate a
  wholesale restore rather than a human edit.
- **THE RESTORE IS AN ORDINARY LOAD, NOT A DEPLOYMENT.** Re-loading the committed asset by explicit
  path with `replace=True` is the fix, and it is exactly the standing procedure - the file was exported
  from this same database, so the load can only replay what was already there. Back the live scope up
  to a file first, and re-verify the pre-load sha against the version you believe you are on rather
  than trusting an earlier recon: if it does not match, something moved in between and the load must
  not run. **Production is not touched by any of this** - it is the source the refresh came from, and
  it stays on its own version.
- **THE DB-READING TESTS ARE THE PROOF, AND ONLY THEY CAN FAIL.** A suite that reads the ASSET FILE
  cannot see this class of regression at all - it passes throughout, because the file was never wrong.
  Only the tests that read live DB values go red (here: the two switches_sockets / point_wiring golden
  tests), which makes the before-and-after suite run the honest instrument for a restore: capture the
  failures BEFORE loading, and require exactly those to turn green after.

### F-21 - the 10% major-change boundary

- **✅ F-21 — CLOSED (2026-08-14). THE ≥10% "MAJOR" BOUNDARY ROUNDS BEFORE COMPARING, AND THE
  THRESHOLD HAS EXACTLY ONE DEFINITION.** `_rate_change_pct` is `(new - old) / abs(old) * 100.0`, and
  `abs(pct) >= 10.0` turned binary rounding error into a wrong answer whenever the result landed a
  hair **SHORT**: an exactly −10% edit computed `−9.999999999999993` and was classified **not major**,
  folding the row behind a count. Measured on integer rupee rates 1..20000: **11,999 of 20,000 (60%)
  downward, 0 of 20,000 upward** — `×1.10` lands a hair ABOVE, where the error is harmless against a
  `>=` test, so it bit only in the direction that **quotes LOW**. Now
  **`round(abs(pct), 6) >= MAJOR_RATE_CHANGE_PCT`** — six decimals is far finer than any real rate
  move and far coarser than float noise (~1e-14), and it is the module's own idiom (the same value is
  rounded one line below for display). **Never restore the bare comparison**; the docstring's "AT OR
  ABOVE" is inclusive and this is what makes it true.
- **⚠️ THE THRESHOLD LIVED IN TWO PLACES, AND THEY DISAGREED ON SCREEN (F-21, the finding).**
  `RateMasterUploadDialog.tsx` decided the percentage's COLOUR from its own `Math.abs(f.pct) >= 10`,
  reading the **ROUNDED** percentage while the server classified from the raw one. At the boundary a
  row therefore rendered **RED while sitting COLLAPSED** — "big move" and "not worth showing", about
  the same row. **The server now emits `major` PER RATE FIELD beside `pct`; the change-level flag
  stays "any rate field major" and still drives grouping; the dialog RENDERS the flag and computes
  nothing.** Non-rate fields carry **no** verdict — a percentage, and therefore the verdict, is
  meaningless on a `kind` rename or an attribute edit. The module's doctrine (*"a second client-side
  copy of the 10% rule would be free to disagree with the write that actually happens"*) was an
  ASPIRATION until this slice; it is now enforced by the payload. **The digest is unaffected and that
  is PROVEN** — `_digest` fingerprints `(row, kind, uid, name, (column, old, new))`, so a display
  addition cannot invalidate an in-flight preview.
- **⚠️ `_picks_measurable_at_ten_percent` IS NOW VALUE HYGIENE, NOT A WORKAROUND.** F-16 added it to
  route around the F-21 boundary; with F-21 fixed its live-behaviour half is inert (every non-zero row
  qualifies). It is KEPT because the **zero exclusion** is still load-bearing — `×1.05` leaves a zero
  UNCHANGED, so such a row never reaches `plan["changes"]` and the lookup would `KeyError`, and its
  percentage would divide by zero. The `>= 10.0` comparisons inside it are a FIXTURE FILTER and must
  not be read as the product's rule.

### F-19 - retirement reasons

- **✅ F-19 — CLOSED (2026-08-14). A RETIREMENT CAN CARRY THE REASON IT HAPPENED.** The asset gains
  ONE optional top-level key — **`retirement_reasons: {"kinds": {…}, "categories": {…}}`** — read by
  the loader and stored on the minted row. **TWO sub-maps, not one flat map:** a kind and a category
  can share a name, which is exactly why `retired_kinds` / `retired_category_ids` are two lists, and
  a flat map would reintroduce that ambiguity. `retirement.reason_map` is the ONE place that knows
  the shape. **The entries themselves stay PLAIN STRINGS and must** — `_deactivate_scope`
  interpolates them straight into SQL, so an object-shaped entry is a broken query, not a style
  choice.
- **⚠️ A REASONLESS RETIREMENT IS LEGAL AND RECORDS BLANK (F-19 R2).** Refusing one would have been
  tidier and was REJECTED: every asset up to and including v32 declares retirements and carries no
  reasons, so the shipped catalog would have stopped loading — the trap class F-20 removed. The lever
  against forgetting is VISIBILITY, not refusal: the load summary reports
  **`retirements_without_reason`**.
- **⚠️ A REASON NAMING SOMETHING THE PAYLOAD DOES NOT RETIRE REFUSES BY NAME (F-19 R3).** The map
  **ANNOTATES** a declaration; it must never **MAKE** one. `retired_kinds` stays the single
  instruction — the standing *payload is the instruction, table is the record* rule — and without the
  refusal a typo'd key would sit in the asset looking effective while doing nothing.
- **⚠️ THE EXPORT EMITS `reason` ONLY — NEVER `retired_at` / `retired_by` (F-19 R4).** A timestamp in
  the payload would break the two-consecutive-exports-are-byte-identical guarantee the moment two
  exports straddled a new retirement, and `retired_by` would record an actor the table never
  observed. A reason is authored text: stable, and the half worth self-documenting. Both sub-maps are
  emitted **sorted**; a blank reason contributes nothing, so a discipline with none exports two empty
  maps.
- **⚠️ AN EXISTING RETIREMENT ROW IS NEVER UPDATED, NOT EVEN TO ADD A REASON (F-19 R5).**
  `record_retirements` SKIPS an entry that already exists — that skip is what makes a re-load safe —
  so it is **structurally unable** to fill a row minted blank. Turning it into an upsert would trade
  a load-safety guarantee for two historical fields. The two rows F-16 and F-17 minted blank were
  filled by the one-off **`scripts/backfill_retirement_reasons.py`** (dry-run default, idempotent),
  from text recorded verbatim in commits `77f54f4f` and `6e0af13a`. **That is copying recorded fact,
  not inventing history:** the original refusal is about BACK-INFERENCE and still stands where it
  bites — `retired_at` would timestamp the LOAD rather than the decision, and `retired_by` would name
  an actor the table never saw, so **neither is ever written**.
- **OPTION C IS RETIRED GOING FORWARD.** F-16 and F-17 put their reason in the commit body because
  the channel did not exist. It does now: a future retirement declares its reason **in the asset**,
  and the commit body is a copy rather than the only record.

### RMF-1 - the deployment freeze

- **⚠️ THE DEPLOYMENT FREEZE GUARDS THE **WRITE SUBSET ONLY**, AND MUST NEVER BE FOLDED INTO
  `_require_rate_admin` (owner-locked, R3 2026-08-18).** That gate covers **NINE** endpoints, **THREE
  of which are READS** — `export_rate_master_asset`, `export_rate_master_csv`,
  `preview_rate_master_csv`. **THE EXPORT IS THE ACTION THE FREEZE EXISTS TO PROTECT**: Deployment
  Mode is freeze-*then*-export, so a freeze that blocked the export would make the feature
  self-defeating — and silently, because the export button and the upload button sit in the SAME
  dashed panel on the Rate Master screen. Guarding the shared admin gate is the one refactor that
  must never happen here, however tidy it looks. `build_plan` stays unguarded for the same reason
  (the preview shares it). Pinned by `test_rmf_04` (reads succeed while frozen) and `test_rmf_14`
  (the guard is absent from `_require_rate_admin` and from each read).
- **⚠️ A RATE-MASTER GUARD MUST BE APPLIED TWICE, BECAUSE `csv_importer` BYPASSES `doc.save`
  (owner-locked).** Two independent write mechanisms reach the catalog: the audited
  `doc.save(ignore_permissions=True, ignore_version=False)` endpoints in `api/boq/rate_master.py`,
  and `services/boq_rate_master/csv_importer.apply_plan`, which is freeze-and-supersede via **RAW
  SQL** plus fresh inserts and never touches `doc.save` at all. **A guard placed only on the audited
  path misses the entire CSV upload — the largest blast radius in the module**, and the exact shape of
  the 2026-08-18 incident. The predicate therefore lives in `services/boq_rate_master/freeze.py`, not
  in `api/`: `csv_importer` is a service and may not import from `api/` (the
  `services/boq_bcs/readiness.py` precedent). ONE definition, two call sites, pinned by identity in
  `test_rmf_13`. A controller-level `validate` guard is NOT a substitute — it would miss the raw-SQL
  supersede in both `csv_importer` and `loader`.
- **⚠️ THE FREEZE IS WRITTEN THROUGH `doc.save`, NEVER `frappe.db.set_single_value` (owner-locked).**
  `set_single_value` is a raw UPDATE: it bypasses the doc lifecycle and writes **NO `Version` row**.
  That audit is the ONLY thing that makes owner ruling R6 safe — **any admin may lift any other
  admin's freeze**, with no check on who set it, and the record of who lifted it is what makes
  granting that safe. The live `frozen_by` / `frozen_at` fields say who SET the current freeze; the
  Version log is the only place a LIFT is attributable. `ignore_version=False` is EXPLICIT because
  Frappe defaults it to `frappe.flags.in_test`, which would suppress the audit under exactly the test
  runner that asserts it. **Lifting is MANUAL ONLY** — no expiry, no timeout, no automatic lift on
  deploy; there is deliberately no staleness concept anywhere in the module. Re-freezing an
  already-frozen catalog is a **no-op that preserves `frozen_at`**, because the banner renders it as
  ELAPSED time and a second click would otherwise silently restart the clock.
- **⚠️ THE FREEZE COVERS THE APP SURFACE AND **NOT** FRAPPE DESK OR THE GENERIC REST API — AN ACCEPTED
  OWNER DECISION OF 2026-08-18, NOT AN OVERSIGHT.** The doctype permissions on the rate-master
  doctypes grant write to **`System Manager`** (30 users at the time of the ruling, of whom **22 are
  NOT rate-master admins**), while every app gate resolves `Nirmaan Users.role_profile ==
  "Nirmaan Admin Profile"` (7 users) — so Desk and `/api/resource/...` bypass the freeze entirely.
  **Do NOT "close the gap"** by changing doctype permissions or adding a controller guard: both were
  considered and ruled out. A future reader must not read this as a defect.
- **⚠️ THE FREEZE STATE READ FAILS *OPEN*, DELIBERATELY REVERSING THE `ai_settings` CONVENTION.** An
  absent doctype (pre-migrate) or a transient error reads as **NOT frozen**, so the feature is INERT
  on such a database — byte-identical to pre-freeze, the standing preference for a new gate. Failing
  CLOSED would refuse every rate-master write while displaying a message naming a deployment nobody is
  doing. `ai_settings.get_boq_ai_settings` fails closed because there inaction is the safe outcome;
  here **inaction IS the block**, so the safe direction reverses. ⚠️ `tabSingles` values are **TEXT**,
  so the reader uses `cint`, never `bool` — `bool("0")` is `True`.

### F-18 - no non-finite number is ever labelled ok

- **✅ F-18 — CLOSED (2026-08-14). NO NON-FINITE NUMBER IS EVER LABELLED `"ok"`, AND THE THREE-PART
  CONTRACT IS NOW STATED (owner-locked).** `status: "ok"` used to mean only *"the step loop ran to the
  end without an early return and without throwing"* — it made **no claim about the numbers**, while
  every consumer reads it as *"these numbers are good"*. It now means: **(1)** a missing rate on a row
  we DID match **REFUSES** (`no_match`); **(2)** an output that could not be computed is **ABSENT,
  never zero and never NaN**; **(3)** an **`undefined` final remains the honest-partial contract** and
  is untouched. The guards copy `component_ref`'s existing idiom — its check AND its message shape —
  so this adds no concept, only its missing applications.
- **⚠️ F-18 WAS FIVE ENTRY POINTS, NOT ONE — a fix framed around the identifier guard could not have
  covered it.** `component` and `component_band` bound `undefined` past `evalFormula`'s `in` test
  (which checks KEY PRESENCE: `"base" in { base: undefined }` is TRUE); **`apply_effective_multiplier`
  multiplies OUTSIDE the formula**, so no evaluator guard was ever on its path; `roundup` turned
  `roundUp(undefined, d)` into NaN; and **`install_as_ratio` did not FAIL into NaN, it ASSIGNED one**
  (`const base = supplyKey ? ctx[supplyKey] : NaN`). `sum_components` was the propagator, never an
  origin.
- **⚠️ `roundup` IS AN HONEST PARTIAL, NOT A REFUSAL — THE ONE DELIBERATE ASYMMETRY (owner-locked).**
  The absence it reads is almost never its own fault: an upstream `scale` that honestly declined to
  write its result leaves exactly that hole, and refusing would discard a SIBLING output that computed
  correctly (`conduit_boq`'s `supply_per_mtr` is right even when `install_per_mtr` was never
  produced) — the over-wide action the PW-FIX ruling reversed for `module_fit`. **This kills the
  conduit_boq / conduit_bcs asymmetry: the same missing key used to give an honest partial in one and
  a NaN in the other, so absence-honesty depended on which step happened to come NEXT.** The four
  guards that DO refuse (`component`, `component_band`, `apply_effective_multiplier`,
  `install_as_ratio`) refuse because their value feeds `sum_components` — losing it makes the SUM
  wrong, not merely shorter, which is why `component_ref` has always refused in the same situation.
- **⚠️ THE TAIL BACKSTOP'S PREDICATE IS `typeof v === "number" && !Number.isFinite(v)` — A NUMBER THAT
  IS NOT FINITE, NEVER A MISSING VALUE (owner-locked).** It is the only mechanism that does not depend
  on config being well-formed (**the loader does not validate; only `update_rate_config` does** -- historical: the loader validates since 2026-09-10 and
  `update_rate_config` was removed in ADP-5a), so a
  bad value reaching `stageRate` is caught here. **A backstop written as "no non-value may pass with
  ok" would BREAK the four live `miscellaneous` CEIG / AS Built honest partials while fixing nothing
  that was ever broken.** Absent means *"this row has no such rate"*; NaN means *"we computed
  nonsense"* — never collapse them.
- **⚠️ `applyRate`'s MISSING FINITENESS CHECK IS A KNOWN, DELIBERATELY DEFERRED HARDENING (F-18 R6).**
  `PricingGrid.applyRate` would write `String(NaN)` into a draft rate cell if any caller reached it;
  today the ONLY thing stopping that is `RateHelperPanel`'s `Number.isFinite` on the override input,
  which disables "Use this value" — a guard that exists to reject a user typing nonsense and catches
  this by coincidence. Post-F-18 no NaN can leave the interpreter as `ok`, so the gap is closed at
  source rather than in depth. Do NOT treat the absence of a second check as evidence it is unneeded.

### The 29-Jul truth-file cycle, and estimator rules

- **29-Jul truth-file cycle (EA-DIFF, owner-locked; the E-ALL benchmark of THAT cycle was
  `rate_master_electrical_all_v12.json` — for the CURRENT asset read `CURRENT_EALL_ASSET` in
  `nirmaan_stack/api/boq/test_rate_master.py`, the one authoritative pin; asset lineage v9->v12,
  v10/v11 skipped. ⚠️ This line has twice carried a stale version + sha256 prefix — write NEITHER
  here; the pin is the only place a version belongs):** four
  data changes + two owner-ruled invariants. (1) **Synonyms** — a config may carry top-level `synonyms`
  `{attr_id:{variant:canonical}}` (conduit `{conduit_type:{GI:MS}}`); consumed TWICE (defence in depth) — the
  extraction prompt INJECTION (`extraction._extract_batch`, `.md` assets untouched) AND `_coerce_value`
  variant->canonical mapping BEFORE the allowed-values check. ABSENT => byte-identical. (2) **GI conduit rows
  EXCLUDED** (`conduit_type` now [PVC,MS]); a GI row prices at MS via the synonym. (3) **point_wiring** — a
  DATA-ONLY category (`pipelines:{}`, `item_kinds:[]`) with a banked EA-4 regression canary `1869/735/2604` in
  `config.notes`; it is the FIRST kind-less category. (4) **DB install three-way split** (db_switchgear): kind
  `db_install_rate` + pipelines `db_install_db` (DB-family, scale x1.5) / `db_install_nondb` (switchgear+enclosure,
  15% of BoQ supply). ⚠️ **HISTORICAL — BOTH PIPELINES WERE DELETED AT EA-4d** (the DB single-item path had no
  sheet-cell basis; the whole guiding DB block IS the build-up), **and the `db_install_rate` KIND ITSELF WAS
  RETIRED AT F-17.** Kept only for the reasoning below, which is still live: **`scale` binds only top-level
  `params`, so conditional params require `component`** (the interpreter's `scale` does NOT bind `conditions`,
  only `component` / `apply_effective_multiplier` do; a `scale`+conditions ships an unbound identifier that
  throws). Do not read this entry as describing anything that ships. (5) **Interpreter robustness (Option C, owner scope-add):** `runPipeline`'s "never throws on data
  shape" contract is ENFORCED — a data-shape formula throw (unbound identifier / malformed) DEGRADES to the honest
  `unsupported` status, page + helper NEVER hit the error boundary. The Data-Viewer **empty-scope** rule
  (`rateMasterStructure.isCategoryDataScopeEmpty`): a kind-less category renders an honest empty state (0 rows,
  note, no Add-row), NEVER the discipline-wide all-items list; LMS (declares `item_kinds`) is unchanged.
- **Estimator `rules` (EA-4 ext-a, owner-authored config data; full as-built + the four rules verbatim in
  the plan doc's "Build slice EA-4 ext-a"):** a category config may carry a top-level `rules` array
  (`{id, label, applies_to, guidance}`) of OWNER-AUTHORED estimator guidance. It is a `_KNOWN_CONFIG_KEYS`
  pass-through key, read into the extraction context **UNGATED** (unlike `slot_spec` /
  `decomposition_rules`, which are composite-only — R7 lands on `cabletray_raceway`, an ordinary
  attribute category) and injected as an `ESTIMATOR_RULES` prompt block beside SYNONYMS / DEFAULTS.
  **NO interpreter change; absent key => byte-identical prompt.** The guidance text is the contract —
  it is passed through VERBATIM and nothing in the app rewords it. Rendered read-only on the Derivation
  tab, with an explicit "No rules configured for this category." empty state (that tab had no
  empty-state precedent). Live: `db_switchgear` R2/R3/R4, `cabletray_raceway` R7.

### Runs, cores, and item matching

- **Cable RUNS and CORES are SEPARATE and are NEVER multiplied together (owner-locked).**
  `wiring_cabling` carries BOTH a `runs` and a `core` attribute, each defaulting to **1** via
  `extraction_defaults`. **The core count IDENTIFIES the cable in the catalog; the run count
  MULTIPLIES its price** — collapsing them would match the wrong cable. This is the OPPOSITE of
  `point_wiring`, which records runs INTO its wire-core value (`wire1_core`/`wire2_core`, labelled
  "Wire N - runs (Core)", both defaulting to 1): point wiring is single-core in the ordinary case, so
  a stated run count IS the core value and a line stating both records the PRODUCT. **Two categories,
  two deliberately opposite rules — do not "harmonise" them.**
- **All four wiring pipelines multiply by runs, at FIVE points not six (owner-locked).** A `scale`
  step carrying `runs_from_attr` (existing vocabulary; precedent `popup_boxes`
  `module_count_from_attr`) attaches AFTER each output's `roundup`, so runs multiplies a ROUNDED
  per-unit rate: `cable_boq` supply + install, `termination_boq` **supply ONLY**, `cable_bcs`,
  `termination_bcs`. **⚠️ `termination_boq` install is NOT multiplied — `install_as_ratio` derives it
  from the already-multiplied supply, so a second multiplier would make install runs-SQUARED.** The
  supply multiplier MUST stay BEFORE `install_as_ratio` for that inheritance to hold. `cable_boq`
  install IS multiplied because it scales the raw `install_base_per_mtr`, not supply.
- **A golden's attrs are an ATOMIC SET — a new attribute must be added to every stored golden.**
  Introducing `runs` made all five wiring goldens no-compute (`attribute 'runs' missing or
  non-numeric` — the interpreter's honest no-compute) until each golden's `attrs` gained `runs: 1`;
  the expected VALUES are untouched, since the goldens are invariant at runs=1 by construction.
  ⚠️ **CORRECTED by the owner ruling of 2026-08-19: multi-run goldens (runs > 1) ARE banked from
  our own interpreter.** A golden is a REGRESSION CANARY -- a snapshot of what the system currently
  produces, whose job is to answer "did this config edit change something I did not intend". It must
  be STABLE, not CORRECT, so re-banking one from our own interpreter is CORRECT rather than circular.
  This REVERSES the earlier rule, which said such a value was OWED from the owner and must NOT be
  computed from our own code because the guiding sheet carried no runs concept; that premise went
  when the sheet was retired.
- **`rules` remains an UNGATED `_KNOWN_CONFIG_KEYS` pass-through** reaching every category regardless
  of `matching_mode`; an absent/empty array yields a byte-identical prompt. Rule text is owner-authored
  and passes through VERBATIM — nothing in the app rewords it.
- **point_wiring records RUNS and CORES SEPARATELY, and they are NEVER multiplied together
  (owner-locked).** `wire1_runs`/`wire2_runs` are per-WIRE attributes, each defaulting to 1 beside
  `wire1_core`/`wire2_core`. **CORES is the CATALOG MATCH KEY** (the `ref.core` binding), **RUNS drives
  the conduit GEOMETRY and the WIRE RATE.** One attribute serving both purposes is exactly what broke
  the previous rule: folding runs into cores wrote a core count with no catalog row behind it, and the
  row stopped computing. ⚠️ This is the OPPOSITE of `wiring_cabling`, where runs and cores are also
  separate but the core count is itself a match key with no geometry — do not unify the two categories.
- **`circuit_fit`'s third `wire_spec` element is OPTIONAL and ABSENT MEANS 1.** A wire spec is
  `[core_attr, thickness_attr]` or `[core_attr, thickness_attr, runs_attr]`; the dia sum becomes
  `sqrt(sqmm/PI) * 2 * cores * runs`. Absence must never change behaviour — every pre-existing config
  carries 2-tuples, so a non-optional third element would break all of them on ship. The same
  absent-means-1 rule governs a rate stage's optional `mult_from_attr`, which folds its attribute in
  BEFORE that stage's rounding (`x runs then round`). **This DELIBERATELY DIVERGES from `scale`'s
  `<ident>_from_attr`, which hard-fails to an honest no-compute** — a run count is a multiplier whose
  neutral element is 1, not a missing measurement. Both sites share one helper so they cannot drift.
- **CONDUIT is runs-aware through the GEOMETRY ALONE and must never carry a second runs multiplier.**
  `conduit_qty` derives from `circuits`, which derives from the runs-scaled diameter. Adding a
  multiplier to the conduit component would charge runs-squared. Switch, socket, plate and back box
  never multiply by runs at all.
- **ITEM MATCHING IS STRICT IDENTITY, so a dropdown over a NUMERIC catalog column needs the
  numeric choice type (`number_choice`), NEVER a plain `choice` (owner-locked).** `matchMasterRow`
  compares with `===`, so a `choice` emits the string `"3"` against a stored `3` and matches
  NOTHING -- silently, and with no error. Making the matcher numeric-aware was REJECTED: it changes
  how every category matches every attribute and its failure mode is a WRONG match, a price that
  looks right and is not. The type is contained by construction -- a config that does not carry it
  is byte-unaffected. `coerceForMatch` (the ONE place an attribute value becomes a match key) lives
  in `rateMasterStructure.ts`; the two type axes are `isNumericAttributeType` /
  `isDropdownAttributeType`, one definition each, read by BOTH rendering surfaces.
- **AN ATTRIBUTE VALUE IS COERCED IN MORE THAN ONE PLACE, AND A NEW TYPE MUST BE TAUGHT TO EVERY
  ONE (owner-locked).** The two that decide whether a value survives are the FRONTEND match path
  (`rateMasterStructure.coerceForMatch`, value -> catalog match key) and the SERVER EXTRACTION path
  (`extraction._coerce_value`, model reply -> stored value); the config validator and the Derivation
  form carry the same type knowledge. **`number_choice` compares NUMERICALLY at every site, never by
  string** — its domain is resolved from the catalog and is therefore FLOATS, so a string comparison
  can never match and silently discards every correct answer. Membership is still ENFORCED: like
  with like, not no check at all. This has now been missed TWICE (the frontend twin, then the
  server); **when you touch a coercion, sweep the whole stack — both halves — before believing the
  list is complete.**
- **THE GOLDENS BYPASS `coerceForMatch` ENTIRELY, so a coercion change must be proven through the
  PRICING-EDITOR path as well.** Goldens call `runPipeline` with values directly; a coercion that
  matches nothing leaves every golden green while the editor prices nothing. Measured once already:
  the naive flip took point_wiring from pricing most of its rows to pricing none, with all goldens
  green throughout. The editor-path count is a GATE, not a formality.
- **A category's dropdown domain is the family ITS OWN component refs pin, not the union across
  families (owner-locked).** `values_from.where` on a `point_wiring` wire attribute pins
  copper/unarmoured because that is what its component refs price; offering the cross-family union
  would put values on screen with no catalog row behind them. **The resulting domain need not be
  rectangular** -- core x thickness offers pairs the catalog does not carry, which is an honest
  no-match; constraining one dropdown by another's selection is the dependent-`where` mechanism
  cables are deferred for and is deliberately NOT built.
- **POINT WIRING CARRIES THREE CONDUCTORS -- phase, neutral and earth -- so the run counts across
  wire 1 and wire 2 sum to three unless the line explicitly states otherwise (owner-locked, R9).**
  A closing sentence naming an earth wire describes a conductor already counted, not an extra one.
  A number before a size is a RUN count, never a core count; wire 2 is recorded only where the line
  describes two distinct wires, and is `"None"` otherwise -- which is why `wire2_thickness_sqmm`
  must keep `allow_none` + its `disables_when_none` targets.

### Config validation, wholesale replace, and mint comparison

- **`_validate_config` must not be stricter than the interpreter (EA-4 ext-a).** Three shapes the
  interpreter explicitly executes are valid config and must stay accepted: a `component` with **no
  `params`** (a conditional component carries them per-condition), a `component` with **no `target`**
  (a param-only formula reads no price off the matched row; present-but-blank is still an error), and a
  **`*_from_attr` param holding a STRING** (an attribute-id binding — scoped to that suffix ONLY; any
  other param carrying a string still raises). Before this, `cabletray_raceway` and `popup_boxes` could
  not be saved through RM-4b at all.
- **⚠️ THE LOADER DOES NOT VALIDATE, THE EDITOR DOES** (historical: the loader validates since 2026-09-10; the editor,
  `update_rate_config`, was removed in ADP-5a). `_validate_config` had exactly ONE caller
  (`update_rate_config`); `load_rate_master` / `_load_multi` validate nothing of the sort. **So an
  un-validatable config imports cleanly and only fails later, at the editor** — a whole-config RM-4b
  save. This asymmetry has now bitten TWICE in one slice (an unregistered top-level key, and step
  shapes). **Closing it is BANKED as its own future slice — do not attempt it inside a feature slice.**
- **⚠️ A `replace=True` IS WHOLESALE, so the losable set is a config's ENTIRE KEY SPACE — not a short
  list (owner-locked).** `_load_multi` flips the prior row `active = 0` and INSERTS a new document
  from the payload alone; nothing is merged, nothing is diffed, and the prior config is never read.
  **Any key absent from the asset is gone from the active config — intended or not, and with no signal
  of any kind.** `pipelines` is the sharpest case: an EMPTY `{}` is LEGAL, so a mint that empties one
  imports cleanly and that category silently stops pricing. `rules`, `extraction_defaults`,
  `synonyms`, `matching_mode` and an `attribute_definitions[].default` all reach the AI prompt, so
  losing any of them is a BEHAVIOURAL regression no test can see. **Comparing COUNTS cannot detect
  this** — the original instance left the count unchanged while replacing the content, which is why
  any verification must compare KEY BY KEY.
- **⚠️ AN IN-SYSTEM EDIT NOT WRITTEN BACK TO ITS ASSET IS DROPPED BY THE NEXT IMPORT (owner-locked).**
  An audited config write lands on the config ROW; the asset is a separate artefact that no write
  updates. The `Version` audit is FORENSIC, not preventive — nothing consults it before a replace, and
  the new row starts a fresh history, so the edit's own trail stays attached to a now-inactive row.
  **Any in-system edit must be mirrored into its asset in the same change**, or the next `replace=True`
  erases it silently. This is what makes deferred in-system authoring (e.g. `lighting_mgmt_system`)
  fragile until its result is written back.
- **⚠️ A MINT COMPARISON MUST READ COMMITS, NEVER WORKING-COPY FILES (owner-locked).** An asset edited
  IN PLACE hides the very loss a later commit repaired: comparing the two files as they sit on disk
  shows the repaired item merely CHANGED, while comparing the asset AS ORIGINALLY COMMITTED shows it
  LOST. A file-based comparison would have missed the one loss on record. The wiring asset has no
  version chain at all — one filename across several commits — so for it, git history is the ONLY
  record. `scripts/mint_completeness_check.py` is the invoked gate: it reports every disappeared atom
  down to an `expect` key inside a golden, warns when an operand is a working-copy file carrying more
  than one commit, and names the asset versions absent from disk and therefore uninspectable.
  **Intent is machine-readable ONLY at category/kind granularity (`retired_category_ids` /
  `retired_kinds`); `slice_note` and `excluded_categories` have ZERO code consumers, and a note nobody
  verifies is not a declaration.**

### The EA-7 extraction payload

- **The extraction payload is TIERED, LABELLED and NEVER DEDUPED (EA-7, owner-locked; SUPERSEDES the
  banked EA-6 note, whose boundary sat one level higher).** The rate-extraction payload
  (`extraction._ai_item`) keeps its four top-level keys (`id` / `description` / `notes` /
  `ancestor_chain`) but their VALUES are labelled: `notes` is a map keyed by note KIND (`own` /
  `attached` / `appended`, the last a `{column-header: value}` map so the source COLUMN is part of the
  provenance), and each `ancestor_chain` entry is an object carrying `relation` + `distance` + `tier` +
  `node_type` + `description` + its own kind-keyed note block, root-first, with the sheet name as an
  outermost LABEL entry (no distance/tier/notes — it is not a node). **An empty kind is OMITTED, never
  sent as an empty container**, so absence is unambiguous. **THE TIER (owner-locked 2026-08-04): self
  (distance 0), immediate parent (1) and GRANDPARENT (2) carry every note kind; great-grandparent (3)
  and every ancestor above carries description + APPENDED ONLY.** The boundary is the named constant
  `extraction._FULL_TIER_MAX_DISTANCE`, never a magic number. The flat `notes` field rides the FULL tier
  with `attached` (it is node-borne body text, and the lean-tier ruling names only description +
  appended). **PER-ROW, NEVER DEDUPED** — a shared ancestor's text is repeated in full on every row
  beneath it; the repetition was MEASURED and the cost accepted in exchange for each row being
  independently readable inline, so do NOT add dedup, reference-passing or a shared-ancestor block. The
  model is told how to read the labels by `_ROW_CONTEXT_SHAPE_GUIDANCE`, appended in `_extract_batch`
  following the existing SYNONYMS / DEFAULTS / ESTIMATOR_RULES convention — **the `.md` prompt ASSETS
  stay untouched.** EXTRACTION ONLY; the CLASSIFIER is NOT in scope and its input is byte-identical.
- **⚠️ `context_builder._notes_text` is SHARED with the classifier voter — changes there must be
  ADDITIVE (EA-7).** EA-7 needed the three self note-kinds separately and added `own_notes_raw` to the
  row dict AND to each entry of the `ancestors` struct **without touching `_notes_text` or any existing
  key**; `notes` still carries the identical `' | '`-joined string. Byte-identity of the voter's
  assembled payload is PROVEN, not asserted — a hand-written golden test (`TestEA7PayloadShape.
  test_p5_...`) plus a measured before/after hash over the live corpus. Any future change here owes the
  same proof.
- **The extraction payload shape is TEST-PINNED (EA-7).** `TestEA7PayloadShape` in
  `api/boq/test_rate_suggest.py` pins the key set, the labelled ancestor objects, the kind-keyed self
  notes, the tier boundary (both halves — the grandparent MUST carry every kind, the great-grandparent
  MUST NOT), the no-dedup rule, and the omit-empty-kinds rule. Before EA-7 this builder was pinned by
  NOTHING. **Pin first, change second** — the pins were proven green against the unchanged code, then
  updated in the same commit, so the test diff shows what the payload carried before and after.

### Stored-config pipelines, numeric attributes, and known behaviour

- **Pipelines are STORED CONFIG, not code:** the four derivation pipelines (cable/termination × BoQ/BCS)
  live in the config JSON and are interpreted downstream — RM-1 stores them faithfully; no interpreter
  ships this slice. Owner-decoded shapes: effective = `(1-discount)*(1+markup)`; termination = lug +
  banded gland (`thickness_sqmm` < 35 vs ≥ 35); BCS = discounted product cost + 5% wastage, no install
  (electrical labour is per-sqft, added at project level). The four RM-1 goldens (e.g.
  COPPER/UNARMOURED/1C/6.0 → cable 120/20, termination 80/20, BCS 87) are REGRESSION CANARIES and the
  STANDING instrument any pipeline change must still reproduce EXACTLY.
- **Migrate obligation grows:** these two doctypes add to the pullers' migrate obligation (Abhishek
  heads-up) — pulling requires a DB migrate.
- **⚠️ A NUMERIC CATALOG ATTRIBUTE IS STORED AS A FLOAT, AND THE CSV ROUND TRIP IS WHY (owner-locked,
  F-3 2026-08-15).** The CSV emits a value AS STORED and the importer parses the cell to `float`, while
  changed-ness is decided **type-strictly** — so a stored INT reads back as a change and an unedited
  download → upload stops being a no-op. Every numeric attribute in the Electrical catalog is a float
  (`conduit.size_mm 50.0`, `cable_tray.width_mm 100.0`, `cable.core 1.0`) for exactly this reason.
  F-3's first mint used ints and three CSV round-trip tests caught it. **Never reintroduce one.** Floats
  are otherwise inert: server `float(raw)`, client `Number()`, `===` on a JS number (JSON `100.0` parses
  to `100`), and a dropdown still renders `100`.
- **`junction_box_raceway` PRICES BY `face_mm`, A NUMBER — the composite `size` string is RETIRED
  (owner-locked, F-3).** A BoQ line is three-dimensional (`300 mm x 300 x 60 mm`) and the catalog's old
  two-dimensional `"300x50mm"` could not be matched against it, so **all 12 live rows extracted blank**.
  `face_mm` is a `number_choice` with `values_from {kind: junction_box, attr: face_mm}` — it MUST be
  `number_choice`, because `matchMasterRow` compares with `===` and a plain `choice` emits `"150"`
  against a stored `150` and matches nothing, silently. **The DEPTH does not price**; estimator rule
  **R11** carries that reading instruction, and its coverage sentence is deliberately voiced in
  `_ROW_CONTEXT_SHAPE_GUIDANCE`'s own vocabulary (`description` / `notes` / `ancestor_chain`). `size`
  was REMOVED from the six rows rather than left alongside: the matcher would ignore it, but the CSV
  attribute space is **declared ∪ observed**, so it would render an editable column with no effect.
- **⚠️ A SCOPED RE-EXTRACTION CANNOT COMPLETE AGAINST A PRE-SR-1 RUN — KNOWN BEHAVIOUR, NOT A BUG
  (owner ruling 2026-08-15).** SR-1's migrate backfilled `status` to `"complete"` but left
  `attempted_rows` NULL; the later SELROW carry seeds `acc_attempted` from that field
  (`rate_master.py:532`), so `complete = ... and not (population - acc_attempted)` (`:754`) can never be
  satisfied and the pass strands in an `active=0` partial (`:548`, R-SUPERSEDE). **Runs predating
  2026-08-10 are test-era, no production BoQ depends on them, and the sanctioned remedy for any such
  sheet needed in testing is a FULL re-extraction** — a fix slice was proposed and WITHDRAWN. Proven by
  a full-table gate: 8 NULL rows all predate 2026-07-31 20:11, the oldest populated row is 2026-08-03
  00:10, and **every state and shape created after that boundary carries `attempted_rows`** (including
  partial+scoped and partial+whole), so **no run created today can reproduce it**. Related and separate:
  a sheet's POPULATION grows when a new category goes live, so an old "complete" run can also be
  genuinely short of today's rows — the same full re-extraction is the remedy.

## BoQ Rate Suggestion (RM-3)

The extraction engine + the REAL `wiring_cabling` pricing helper. Full as-built:
`frontend/.claude/plans/boq-upload-plan.md` ("Build slice RM-3") + `frontend/CLAUDE.md`. Load-bearing
invariants:


### Doctypes, the extract/compute split, endpoints, and SR-1 run resilience

- **Two more migrate-carrying doctypes** (fresh sync creates their composite indexes; NO patches.txt
  line, but they GROW the pullers' migrate obligation): `BoQ Rate Suggestion Run` (freeze-and-supersede
  via an `active` Check — a new run deactivates the prior active one, retained not deleted) and
  `BoQ Rate Suggestion Event` (immutable Use telemetry, `track_changes:0`; field is `event_user`, NEVER
  `user` — PG reserved word).
- **Server EXTRACTS, client COMPUTES (owner-locked):** `services/boq_rate_master/extraction.py` runs the
  AI attribute extraction (mirrors `ai_voter` wholesale — `ai_settings`, 20-row batches, 3x retry,
  fail-closed `ai_status` envelope; reuses `ai_voter._extract_json_array`) and persists only the extracted
  ATTRIBUTES; the rate itself is computed CLIENT-SIDE via the RM-2 interpreter UNCHANGED, so a rate/param
  change flows in live with no AI re-run. The regex corroborator is DISPLAY-ONLY and never overrides AI.
- **Endpoints** (`api/boq/rate_master.py`): `start_suggest` (a background operation since #1667, followed
  through `api/background_ops.get_status`) / `_suggest_worker` (its work; returns the run's outcome) /
  `get_active_suggestion_run` / `record_rate_suggestion_event` /
  `get_suggestion_events`, gated by the shared D8 chain (not locked + formulas complete + category gate,
  REUSING the `pricing.py` predicates). The "already running?" marker lives in Redis keyed by (boq, sheet_name).
- **A complete Suggest run switches BCS on (BCS-3S, owner R1):** after the run's own commit, `_suggest_worker` calls
  `_switch_bcs_on_after_suggest`: when the model read at least one row filed as Electrical, the sheet's `bcs_enabled` goes on
  (nothing else is written; it can never fail the run) and the operation's result carries `bcs_switched_on: true`, which the
  completion modal turns into "BCS is switched on for this sheet.". The flag is ABSENT on every other run. Detail and the
  invariants: `boq-pricing-editor.md` § "A Suggest run switches BCS on".
- **SR-1 run resilience (owner-locked, MIGRATE-carrying; full as-built in `.claude/context/domain/boq-backend.md`):**
  a run is NO LONGER all-or-nothing. **The run doc IS the partial store** (never Redis — its TTL is the wrong
  lifetime): created up front at `status=running`/`active=0` and updated per completed batch via a
  `checkpoint_cb` that mirrors the existing `progress_cb` injection (the service layer still performs NO
  `frappe.db` writes). Three fields: `status` (`running|partial|complete|failed`, **`default: "complete"`** so
  pre-SR-1 rows backfill on migrate and never retroactively lock Use), `attempted_rows` (the per-row
  done-marker), `halt_reason`. **`ai_status` is NOT widened** — it keeps its own `ran|disabled|no_key`
  vocabulary, which the doctype and frontend treat as a contract. **`attempted_rows` is load-bearing:** a blank
  row is byte-identical whether never-asked, asked-and-null, or fail-closed, so the marker is explicit and is
  set **only AFTER a batch returns** — a FAILED batch's rows are never marked and stay pending. **R-SUPERSEDE:**
  a partial NEVER supersedes a prior COMPLETE run; `active` flips to 1 ONLY at `complete` (so
  `get_active_suggestion_run` also returns the newest resumable partial under a separate additive `partial_run`
  key). **R-RESUME-SAME-RUN:** a resume completes the SAME doc/`run_id`, never a second; it re-checks the D8
  gate AND the committed-version keying. **R-USE-GATE:** "Use this value" requires `status=complete`. Writes use
  `set_value(update_modified=False)`, never `doc.save` — this doctype is `track_changes:0` (no audit to bypass)
  AND its list-valued JSON hits the documented `doc.save()`/`delete_doc` wall. **`ExtractionHalted` splits
  terminal from transient — and the DEFAULT DIRECTION IS LOAD-BEARING: an UNRECOGNISED error must keep the
  pre-SR-1 retry behaviour** (a positive-terminal test, adopting `boq_ai_assist._TRANSIENT_MARKERS` for the
  transient signals). Classifying unrecognised errors as terminal turned a truncated reply into an instant halt
  — worse than the behaviour replaced; caught by the browser cert, not by the tests. A graceful halt still
  `log_error`s the provider's own words, so handling it never makes the cause unknowable.
- **`_extract_json_array` is STRICTLY MORE PERMISSIVE (SR-1):** it takes the FIRST BALANCED array span
  (string-aware) and ignores trailing data, fixing the production `Extra data: line 1 column 845`. It never
  rejects a previously-accepted shape (prose-wrapped array, element order, HV-2 bare object), and still RAISES
  on genuine garbage and on a TRUNCATED array (which must NOT degrade to its first element). **Shared by three
  production consumers BY DESIGN** — the classifier voter (def site), the certified harness (by import
  identity), rate extraction. ⚠️ The same-named function at `services/boq_ai_assist.py:431` returns a `str` and
  is a DIFFERENT function — do not confuse them.

### SR-3 - the run's three clocks (the 660s hard kill)

- **THE DEFECT (prod, measured 2026-09-08).** Sixteen consecutive whole-sheet suggest runs on
  `BOQ-26-00245 / ELECTRICAL BOQ` stopped at exactly **123 of 193 rows**, every one of them, across
  two users and both committed versions. Not a halt, not a failure: `status` stayed `running`,
  `halt_reason` was NULL, and there was **no Error Log entry at all**. The pricer saw the progress
  modal spin forever with no terminal state and no way out.
  The worker log named the cause in one line per run — `Killed horse pid N` /
  `Moving job to FailedJobRegistry (Work-horse terminated unexpectedly; waitpid returned None)`,
  **exactly 660 seconds after each start** (13:18:09 -> 13:29:09, 12:53:40 -> 13:04:40,
  05:27:47 -> 05:38:47, and so on). That is `timeout=600` plus rq's 60s kill grace: `monitor_work_horse`
  **SIGKILLs** the horse, so no Python runs — `_suggest_worker`'s `except Exception` never fires,
  `_mark_run_failed` never runs, and no `boq:suggest_sheet_done` is ever published.
- **123 IS NOT A MAGIC NUMBER, IT IS A CLOCK.** The sheet holds 193 eligible rows = 16 AI batches at
  `_BATCH` 20; measured ~75s per batch, so a full run needs **~1200s** against a 600s wall. 600s buys
  8 batches = 123 rows. The single outlier at 152 rows is a faster-than-usual day, which is itself the
  proof that the boundary is TIME and not data.
- ⚠️ **RETRYING NEVER HELPED, AND THAT IS BY DESIGN, NOT A SECOND BUG.** A fresh press of "Suggest
  rates" mints a NEW run doc and starts from row 0 (`_open_run_doc` with no `resume_run_id`), so each
  attempt re-bought the same 123 rows of AI and died in the same place. SR-1's checkpointing worked
  perfectly throughout — all 123 rows were durably saved in every one of the sixteen run docs. **The
  work was never lost; only the terminal state was.**
- **THE FIX — THREE CLOCKS, DERIVED FROM ONE, AND THE ORDER IS THE INVARIANT** (`api/boq/rate_master.py`):
  `_SUGGEST_JOB_TIMEOUT_SEC = 3600` is the one number; `_STALE_SUGGEST_SECONDS` and `_S_MARKER_TTL_SEC`
  are computed FROM it, and `start_suggest` enqueues with the constant rather than a literal.
  **job timeout < stale threshold < marker TTL**, pinned by `test_rate_suggest.test_42`.
- ⚠️ **RAISING THE TIMEOUT ALONE WAKES A SECOND, WORSE BUG — this is why the three are derived and not
  three independent literals.** `_STALE_SUGGEST_SECONDS` (was 1200) is the *"a suggestion run is already
  in progress"* guard in `_s_maybe_self_heal`. Below the job timeout it declares a **LIVE** run dead,
  `start_suggest` stops throwing, and a SECOND worker launches on the same sheet — two runs, two sets of
  AI calls, both writing the same run doc. At the old pairing (600 job / 1200 stale) that was unreachable
  only because every job died at 660s; the timeout raise is precisely what makes it reachable. It must
  also clear rq's kill grace, or the guard can expire inside the window between the timeout firing and the
  horse actually dying. The marker's TTL is the claim's (`operation_marker.CLAIM_TTL_SEC`, a day) since #1667:
  the progress bar lives in the operation's own status record, and `_S_MARKER_TTL_SEC` / `_S_STATUS_TTL_SEC`
  are gone with the per-sheet status key.
- ⚠️ **KNOWN, ACCEPTED COST: the `long` queue has ONE worker** (`bench worker --queue long,default,short`),
  and a suggest run holds it for its whole life. The blast radius was capped at 11 minutes and is now
  capped at 61. Two concurrent suggest presses serialise. A dedicated queue or more workers is the real
  answer and is NOT part of this change.
- **WHAT THIS DOES NOT FIX (and the shape of the follow-up):** a hard kill still leaves no terminal
  state, so a sheet that ever exceeds 60 minutes hangs identically. The durable fix is to make the
  ORPHAN VISIBLE rather than to keep raising the ceiling — when the Redis marker is gone but the run doc
  still reads `running`, `get_suggest_status` should report **partial**, closing the modal and offering
  the SR-1 resume that the checkpointed rows already support. The sixteen orphaned `status=running` runs
  on `BOQ-26-00245` are left as-is; they are inert (`active=0`, so they never supersede a good run).

### SR-2 - the reply ceiling

- **The reply ceiling (SR-2, owner-locked, EXTRACTION ONLY):** `extraction._AI_MAX_TOKENS` is an EXPLICIT
  constant and is deliberately **NOT** the configured `ai_settings.max_tokens` — the call is NON-STREAMING
  with a fixed timeout and the higher configured region is UNTESTED, so extraction still does not read the
  setting. **The classifier voter and the offline harness keep their own lower constant deliberately**: the
  voter's reply is one small object per row (a wide margin that does not bind) and it is a CERTIFIED surface
  whose corpus is spent, so raising it is all risk and no benefit — changing it belongs in its own slice with
  a fresh harness run. A `stop_reason == "max_tokens"` cut raises the distinct **`ReplyCeilingExceeded`**
  BEFORE the reply text is parsed, so it can never degrade into the generic truncated-JSON `ValueError`, and
  it is **NEVER retried** — a ceiling cut is DETERMINISTIC for a given batch, so retrying is guaranteed waste
  (a garbled reply is the opposite case and keeps the SR-1 default-to-retry rule). **The special-case is
  NARROW: every other `stop_reason` keeps its pre-SR-2 behaviour byte-identical.**
  `_extract_with_ceiling_split` halves a cut batch (`_MAX_SPLIT_DEPTH`), triggers ONLY on
  `ReplyCeilingExceeded` — never on a transient error or a garbled reply — and composes with SR-1 unchanged:
  `attempted` advances and checkpoints per HALF, so a halt mid-split keeps the halves already done. Batch size
  is unchanged. **The trigger was ANY high-attribute-count category at the full batch size, NOT
  `composite_decomposition` specifically** — the failing batch was a non-composite assembly category, so a fix
  scoped to composite mode would have missed it.

### Scoped runs, byte-identical carry-forward, and the count that drives the work

- **A PARTIAL-SCOPE SUGGEST RUN SCOPES THE PROCESSING, NEVER THE POPULATION (owner-locked).**
  `start_suggest`/`run_extraction` take a POSITIVE `only_rows` (a tick box says "do these";
  `skip_rows` is the resume's done-marker lever and says the opposite — inverting it on the client
  would force the client to reproduce the server's population definition). **`assemble_population`
  is UNTOUCHED and `population_rows` is ALWAYS the whole sheet**, because it is the completeness
  yardstick `complete = ... and not (population - attempted)` tests against. **Narrowing the
  population instead is the DESTRUCTIVE implementation** — `complete` becomes reachable with only
  the selected rows present, the run flips `active=1`, the prior run is deactivated, and every
  unselected row silently loses its extraction, its badge and its "Use this value". `only_rows` is
  validated server-side and **REJECTED, never silently narrowed** (a row outside the population
  means the client's eligible set is stale and the count the user just confirmed is no longer true).
  **ABSENT or EMPTY `only_rows` is byte-identical to the whole-sheet path.**
- **EVERY SUGGEST RUN WRITES A NEW DOCUMENT CARRYING THE UNTOUCHED ROWS FORWARD BYTE-IDENTICALLY —
  nothing is edited in place (owner-locked).** A merged run's `run_at` and `ai_status` stop
  describing the rows and start describing the last touch, and the previous values are destroyed;
  the rest of the module already supersedes rather than mutates. **BYTE-IDENTITY is the
  requirement, not "still present"** — a carry that re-serialised and dropped a `defaulted` flag
  would pass a parsed-value check and still be a silent regression. `serialize_run_results` is THE
  single serialisation for every writer and its three properties are load-bearing: `json.dumps`
  with DEFAULT separators (no `indent`/`sort_keys`), `sorted` by excel_row, and row dicts passed
  through UNTOUCHED (never re-derived — `_corroborate`/`_row_result` run only for rows the pass
  actually extracts). The `results` column is postgres **`json`, NOT `jsonb`**, so submitted text
  is stored verbatim and the guarantee survives the round trip. **⚠️ The skip set must EXCLUDE the
  scope or NOTHING runs**: a scoped pass seeds `acc_attempted` from the carried COMPLETE run, which
  already contains the ticked rows, so `pending_skip = acc_attempted - scope` is what makes
  "re-run these" mean re-run. Carry-forward is scoped to `only_rows` deliberately — seeding a
  whole-sheet run would make a halted run silently inherit the old rows instead of reporting them
  pending. A scoped run is refused when AI is off (it would blank the picked rows and mislabel the
  document), when a resume is also requested, and when there is no completed run to carry from.
- **A SCOPED RUN PERSISTS ITS SCOPE, AND A RESUME HONOURS IT (owner-locked).** `only_rows` is a
  REQUEST parameter: it dies with the request, so a resume that re-derives the scope from it finds
  nothing and silently falls back to the population — the run forgets it was ever scoped. The scope
  lives on the run document (`scope_rows`, holding the rows STILL TO DO; NULL = whole-sheet) and is
  resolved in ONE place, `_open_run_doc`, which returns it for a fresh run and for a resume alike.
  **It is not recoverable from anything else**: `attempted_rows` is seeded with the carried run's
  rows so it holds the whole population, and in `results` an unfinished scoped row is byte-identical
  to the carried row it came from. **A stored EMPTY list means "scoped, nothing left" and must never
  collapse to None** — that reinstates the fallback. A NULL scope keeps the whole-sheet path
  byte-identical.
- **A BANNER'S COUNT AND THE WORK IT TRIGGERS MUST DERIVE FROM ONE VALUE (owner-locked).** Two
  independent computations over different data is how a control comes to promise one number and
  deliver another; it is not a wording problem and cannot be fixed by rewording. Where a control
  offers to do N things, the N it displays and the set the worker processes read the SAME stored
  field.
- **A RUN'S `attempted_count` IS DOCUMENT-LEVEL AND CANNOT DESCRIBE ONE PASS (owner-locked).** On a
  carried scoped run `acc_attempted` is SEEDED with the carried run's rows, so `attempted_count`
  counts every row the DOCUMENT has results for — the right number for the completeness test and
  the resume's skip set, and the wrong one for "how much did this pass do". Subtracting it from the
  population then yields 0, which reads as "nothing missed" precisely when ticked rows were left
  unfinished. The pass's own set is `env["attempted_rows"]`, published as `pass_attempted_count`;
  anything reporting what a PASS did must read that. Keep the two names distinct — they answer
  different questions and collapsing them re-creates the defect silently.

### Extraction capture, non-determinism, and prompt rulings

- **Extraction capture is ALWAYS-ON and is the ONLY way a DROP is distinguishable from an ABSENCE
  (owner-locked).** `_coerce_value` returns `None` for every failure and discards the raw value, so
  a value the model RETURNED and we then dropped is byte-identical, in storage, to one it never
  returned — which made three defect classes indistinguishable: sent-and-nothing-returned,
  genuinely-ambiguous row text, and returned-then-dropped. `extraction._extract_batch` therefore
  writes ONE JSONL record per batch to `<bench>/logs/boq_rate_extraction_capture.jsonl` carrying the
  **assembled prompt**, the **raw reply** (+ `stop_reason` + `usage`), the per-row payload items, and
  the **per-attribute `raw` -> `coerced` + `reason`** mapping, plus eight named DROP classes
  (`ids_not_in_batch`, `unknown_container_rows`, `attributes_absent`, `coercion_failures`,
  `confidence_unparseable`, `surplus_attributes`, `rows_omitted`, `defaulted_lost_to_coercion`).
  **`_coerce_value` is the value-only WRAPPER over `_coerce_value_ex(defn, raw, syn) -> (value,
  reason)`** — ONE implementation, so the value and the why can never drift; re-deriving the checks
  at a call site to explain a `None` is exactly the coercion-twin duplication this codebase has been
  bitten by three times. **A `defaulted` value that FAILS coercion loses the value AND the evidence
  it was a default** — hence its own drop class. **THERE IS NO FLAG, and that is load-bearing:** the
  retired EA-7 dump was gated by a module-level constant, and a long-lived RQ worker imports the
  module ONCE at process start and never hot-reloads, so a constant flipped afterwards was silently
  ignored and a completed run produced no dump at all (#171). Nothing to flip means nothing can be
  stale. A **run-header record is written UNCONDITIONALLY**, including for a run that extracts
  nothing — it is the anti-silence device, so "the code never ran" stays distinguishable from
  "nothing happened". Retention is self-bounded (`CAPTURE_MAX_BYTES` 8 MB x `CAPTURE_KEEP` 5;
  Frappe's `RotatingFileHandler` belongs to `logging` and does NOT apply to a plain append).
  Capture is OBSERVATION ONLY — the stored `results` shape is byte-identical with it active.
  **⚠️ KNOWN BLIND SPOT: this is a SERVER capture.** The frontend
  `rateMasterStructure.coerceForMatch` turns a stored value into a catalog match key and a mismatch
  silently matches NOTHING, so capture proves a value reached STORAGE — a row that captures cleanly
  and still does not price is a FRONTEND question, not a contradiction.
- **⚠️ EXTRACTION IS NON-DETERMINISTIC BY CONSTRUCTION.** `client.messages.create` sets **no
  `temperature`, `top_p`, `top_k` or seed** at any of the four AI call sites, so it runs at the
  API's default sampling. Measured 2026-08-11 on two whole-sheet re-runs with identical code and
  inputs: **22 of 146 rows (15%) and 31 of 175 rows (18%) changed at least one attribute value,
  while row counts and non-blank counts stayed IDENTICAL** — the drift is invisible to any aggregate
  check. A re-run is therefore never a neutral act on a sheet under review; scope it with
  `start_suggest(only_rows=[...])`, which carries every untouched row forward byte-identically.
- **Extraction prompt rulings (owner, `prompts/boq_rate_attr_extraction_prompt.md`):** tolerate spelling
  variants (map to the canonical value), and — for an ARMOURED/UNARMOURED insulation attribute — a FLEXIBLE
  cable is UNARMOURED, and insulation DEFAULTS to UNARMOURED when neither armoured nor unarmoured is stated.
- **⚠️ `decomposition_rules` IS PROSE SENT TO THE MODEL, NOT CODE.** It has exactly ONE consumer:
  `extraction.py:1325` reads it (gated on `matching_mode == "composite_decomposition"`) and
  `_extract_batch:905-906` serialises it into the prompt as a `RESOLUTION_RULES` block. **Nothing
  executes `exact_or_next_higher` / `take_highest_first` / `default_C`.** A category needing a real
  ladder uses `catalog_fit`; do NOT point a new category at `decomposition_rules` expecting
  deterministic resolution. db_switchgear's own migration onto `catalog_fit` is BACKLOG.

### Deterministic resolution steps - map_attribute and catalog_fit

- **THE MODEL READS FACTS; EVERY SUBSTITUTION / LADDER / CONVERSION / FIT IS DETERMINISTIC CODE
  (owner-locked standing principle).** Two generic steps carry it: **`map_attribute`** (resolve one
  STRING attribute — stated wins, else a config table, else a default; `derive_attribute` cannot
  serve, its formula language is arithmetic) and **`catalog_fit`** (fit a stated NUMBER onto a
  ladder derived FROM THE CATALOG and bind the chosen row's label). Both are generic: slice 3a's tray
  width rides `catalog_fit` (it needed ONE additive param, `fit_into` — see below; the earlier "ZERO
  new capability" prediction was wrong), F-10's SWG→mm rides `map_attribute`.
  **A ladder can only filter on STORED attributes** — that is why the 106 `family: Switchgear` rows
  were minted with `device`/`pole`/`amp_a`/`curve`, and why a discriminator living inside an item
  NAME must become an attribute before any ladder can use it.
- **⚠️ A `catalog_fit` REACHES `match_master_row` ONLY THROUGH `fit_into`, AND THE REASON IS A TYPE
  (owner-locked, slice 3a).** `bind` publishes the fitted rung's LABEL into `fitLabels`, which is
  `Record<string, string>` and stringifies through `String(label)` — right for `industrial_sockets`,
  whose ladder binds a catalog `item` NAME consumed by a `component_ref` "@ref". `match_master_row`
  is a DIFFERENT consumer: `matchMasterRow` reads **`selected` and nothing else** and compares with
  `===`. Cable tray stores `width_mm` as a NUMBER, so a bound `"100"` matches nothing — **silently,
  with a green suite.** `fit_into` writes the fitted SIZE (a number) into the run-local selection
  overlay, on the FITTED path ONLY: never on stated-wins (the selection already holds the stated
  value), never on a positive absence, never on a miss — nothing was fitted there, and writing a
  size would MANUFACTURE a match. **Deleting it does not fail loudly; it un-prices every fitted row.**
  Exactly two steps write into `selected` (`derive_attribute`, `map_attribute`) and this is the
  third — **do not "tidy" a fitted value back onto `fitLabels` alone.**
- **⚠️ A STEP THAT FILLS AN ATTRIBUTE A LATER STEP READS THROUGH `@` MUST RUN BEFORE IT, AND NOTHING
  DECLARES THAT (owner-locked, slice 3b).** Cable tray's `map_attribute` (SWG → mm) must be FIRST in
  every pipeline, ahead of the `catalog_fit` that filters its width ladder on
  `where: {thickness_mm: "@thickness_mm"}`. Run the fit first and the `@` ref is unresolved, so the
  fit BAILS and the row dies **before `match_master_row` is ever reached** — with every fact needed
  to price it present. **The dependency is invisible in config** (two steps, no declared link) and
  **silent when wrong** (an ordinary `no_match`, indistinguishable from a genuine one). Pinned by a
  test that runs the SAME inputs in both orders. This generalises: any step whose output another
  step reaches through `@` owes it position, and reordering a pipeline is never cosmetic.
- **⚠️ EVERY MECHANISM THAT RESOLVES A VISIBLE ATTRIBUTE OWES A BRANCH IN `applyDerivedDisplay` —
  THE PANEL SHOWS WHAT PRICING USED (owner-locked; this defect has now shipped TWICE).**
  `derivedAttrIds` membership exempts an attribute from the missing-input gate, but it does NOT fill
  its `derivedValue`; with no branch the field falls through to `{...a, derived: true}` and renders
  **EMPTY beside a correctly priced row**. Slice 2c hit it on `catalog_fit` (row 98's paired MCB read
  "— select —" beside a priced 25A MCB); slice 3b hit the identical shape on `map_attribute` (a tray
  pricing off a gauge-converted 1.6 mm showed a blank Thickness). **A mechanism is not finished when
  it prices correctly — it is finished when the panel can say what it used**, which also means the
  outcome type must CARRY the resolved value, not merely report that one was substituted. Read it
  through the step's own structured reader; never parse the trace prose, never re-derive.

### Catalogue-fed pick-lists for conduit size and wiring core/thickness (F-1 / F-8)

- **⚠️ A `values_from` LIST'S `where` IS GLOBAL: IT TAKES LITERAL CONSTANTS ONLY, AND THE CONFIG CANNOT
  FILTER A LIST BY THE ROW (owner ruling R3, owner-locked).** All three resolvers
  (`extraction.values_from_catalog`, the panel's `attributeOptions`, the Derivation screen's
  `valuesFromOptions`) compare `a[k] === v`; **there is no `@attr` indirection anywhere**, so no config can
  declare a row-dependent list, and the list the MODEL is sent is always the whole kind. ⚠️ **WHAT IS
  CURRENTLY TRUE ON THE PANEL (reworded at 12e-2b; the old line said the list "cannot be narrowed by the
  row's own other attributes", which stopped being true at 12c-S):** since owner S1 (2026-10-06, see
  "A DROPDOWN OFFERS ONLY VALUES THAT CAN STILL PRICE" in the Load-bearing invariants) the panel NARROWS a
  `values_from` list at display time by the answers already given -- in code (`attributeOptions`), never by
  a `where` -- and skips an answer that would empty it. A STATIC `values` list is never narrowed, which is
  why every two-valued Electrical attribute has always shown both values; on the item-list engine the
  one exemption to S1 is the TWO-WAY field (owner 2026-10-10, same section). `conduit_piping.size_mm`,
  `wiring_cabling.core` and `wiring_cabling.thickness_sqmm` therefore carry **NO `where` key at all**,
  and a test asserts that absence. point_wiring's equivalents DO carry one (`{material: COPPER,
  insulation: UNARMOURED}`) -- **that asymmetry IS the ruling, not an oversight**: those constants are
  correct for every point_wiring row, whereas wiring_cabling spans four material/insulation
  combinations. A "consistency" pass adding a `where` to the three would silently hide catalogue
  values the owner ruled must be offered; one removing point_wiring's would widen its wire lists to
  every cable in the catalogue, armoured ones included.
- **KNOWN AND ACCEPTED CONSEQUENCE of R3: a COMBINATION gap is invisible.** `3.5` core and `150` sqmm
  are both in their global lists while `COPPER / UNARMOURED / 3.5 / 150` has no cable row -- so the
  pricer can pick two offered values and the row still refuses, with nothing on screen explaining why.
  Surfacing it needs row-filtered lists, i.e. `@attr` support in all three resolvers. **A separate
  finding, deliberately out of scope.**
- **⚠️ WIRING'S LISTS COME FROM THE `cable` KIND, NEVER `termination` (owner ruling R2, owner-locked).**
  The two kinds' domains DIFFER: `cable` carries cores to 24 and thicknesses 0.5/0.75/1.0 that
  `termination` (cores to 4 only) does not. **Accepted consequence: a termination-shaped row can be
  offered a value termination cannot price** -- e.g. an 8-core row keeps displaying 8 and keeps
  refusing. Pinned by the DISCRIMINATORS `core 8` and `thickness 0.75`, because the two domains
  overlap heavily and a list built from the wrong kind still looks entirely plausible.
- **`number_choice`, never `choice`, for a numeric column.** `matchMasterRow` compares with `===`, so
  a plain `choice` emits the STRING `"25"` against a stored `25.0` and matches nothing, silently.
- **The server half of "the catalogue is the boundary" is `_coerce_value_ex`'s
  `COERCE_OUTSIDE_DOMAIN` branch**: on a FRESH extraction a value outside the resolved domain is
  discarded before storage -- no message, no near-miss substitution -- and the row arrives blank.
  ⚠️ **The shipped attribute-extraction prompt still describes the type vocabulary as
  `type (choice|number)` and scopes its allowed-values instruction to `choice` only** -- the model is
  handed a `values` list it was never told to obey, and the domain is enforced server-side after the
  reply. That has been true since the first `number_choice` shipped; it works, but do not mistake the
  prompt for the guarantee.

### Sentinels, coercion, hidden attributes, and how an extraction rule is certified

- **⚠️ THE `"None"` SENTINEL IS TREATED DIFFERENTLY BY `map_attribute` AND `catalog_fit`, AND THE
  ASYMMETRY IS DELIBERATE (owner-locked, test-pinned).** `map_attribute`'s stated-check EXCLUDES the
  sentinel (a "None" pole is not a pole, so the mapping still runs); `catalog_fit`'s INCLUDES it (a
  stated "None" is a DECISION to defer to — it STICKS and zeroes the line). Letting a ladder
  overwrite a stated "None" would make a valid panel selection silently do nothing, the trapdoor this
  codebase disqualifies. **Never "harmonise" the two predicates.** The layers also differ in meaning:
  a FACT attribute (`mcb_present = "No"`) corrects what the row SAYS and is evaluated BEFORE the
  ladder; the bind attribute (`paired_mcb = "None"`) overrides the DECISION.
- **⚠️ CORRECTED F-3 RULE — a numeric catalog attribute is a FLOAT *and is DECLARED in the same
  mint*, with `selector: false` when it is not an extraction input.** F-3's float rule holds only for
  a DECLARED attribute: `csv_importer.coerce_attribute` floats a cell ONLY for a declared numeric
  type, and an undeclared key keeps the text verbatim — so an undeclared numeric attribute stores a
  float, reads back a string, and **breaks the unedited-CSV-round-trip no-op** (measured: all 106
  minted rows reported as changed). `column_spaces` reads every definition and does NOT filter on
  `selector`, so `selector: false` types it for the importer while keeping it out of the prompt, the
  panel and the Derivation configurator. Undeclared STRING attributes (`family`, `location`,
  `pricing_mode`, `device`, `curve`) are unaffected. Teaching the importer to infer type from the
  stored value would retire the hazard class — DECLINED as out of scope, recorded as backlog.
- **⚠️ A NULL IS NOT THE `"None"` SENTINEL, AND THE DIFFERENCE COSTS THE WHOLE ROW (owner-locked).**
  `none_skips` zeroes a component whose ref `@attr` resolves to the STRING `"None"`; a **null** —
  which is what `_coerce_value` returns when the model's answer fails validation — matches nothing,
  so the `@` reference stays UNBOUND and `component_ref` refuses the **entire pipeline**, socket line
  and all. A rule that leads a model toward names outside its allowed values therefore does not
  merely lose that component: it makes rows unpriceable that priced before. When a config asks the
  model to CONSTRUCT a catalog key, the instruction must lead with *the answer must be a name from
  the allowed values list*, and the fallback for "nothing fits" must be `"None"`, never a near-miss.
- **⚠️ `text_overrides` HAS NO SERVER-SIDE MATCHER — the MODEL does the matching (owner-locked).**
  An `extraction_defaults` entry of the form `{default, text_overrides: [{contains, value}]}` is
  serialised WHOLE into the prompt and interpreted by the model (`extraction._extract_batch`); no code
  ever evaluates `contains`. So nothing normalises spacing or case: **spelling variants must each be
  listed** (`IP67` AND `IP 67`; `waterproof` AND `water proof`). Entries are a LIST, so multiples are
  free. A single entry relying on the model to equate two spellings is a silent assumption.
- **⚠️ `panel: false` IS NOT `selector: false`, AND THE DIFFERENCE IS THE POINT (owner-locked, 2d).**
  `selector: false` hides an attribute from ALL THREE surfaces **including the AI prompt**
  (`extraction.py` skips it). `panel: false` hides it from the **PRICING PANEL ONLY** — it is still
  extracted and still drives the pipeline. That is what lets the four `industrial_sockets` MCB FACTS
  (`mcb_present`, `mcb_amp_a`, `mcb_pole_stated`, `mcb_curve_stated`) leave the pricer's screen while
  ONE field, `paired_mcb`, carries the whole answer. ⚠️ **It narrows the RENDERED LIST, never the
  definition walk**: `pricingSheetHelper`'s single loop builds the panel list, the `selected` map
  handed to `runPipeline`, AND the missing-attribute gate from the same defs — so filtering the WALK
  strips the facts from `selected`, `absent_when` never fires, and every socket row is silently
  mispriced. The filter belongs on the push, and the gate EXEMPTS a hidden attribute, because a field
  the pricer cannot see is not missing user input.
- **⚠️ AN MCB MENTION MAY COME FROM AN ANCESTOR, AND R12 SAYS SO DELIBERATELY (owner ruling A, 2d).**
  R12 step (1) is a **literal-mention test** — the word MCB (or MCCB / RCBO / RCCB / ELCB / "miniature
  circuit breaker" / "circuit breaker") must actually appear in the row's `description`, its `notes`,
  **or an `ancestor_chain` entry**; an incomer, a current figure, or a distribution context is NOT a
  mention, and the default is No. Steps (2)–(4) describe the MCB **only when (1) is Yes** — *a current
  figure in the text is never evidence that an MCB exists*, which is the sentence that stops the model
  reasoning backwards from "I can find a current" to "therefore there is an MCB".
  ⚠️ **A ROW WHOSE PARENT NAMES AN MCB THEREFORE ANSWERS YES, AND THAT IS CORRECT** — the one live
  case (BOQ-26-00106 row 589, a trolley under a *"9 Nos. 40 amp DP MCB"* preamble) reads its amperage
  from the parent's MCB rather than borrowing the socket's incomer rating, which is the improvement.
  **Do not "fix" it by excluding ancestors without a ruling**; measured on the live corpus, 21 of 23
  socket rows carry the word in their OWN text, 1 only in an ancestor, and 1 nowhere.
- **AN EXTRACTION-SIDE RULE IS CERTIFIED BY RE-RUN + CAPTURE, NEVER BY TEST (owner-locked).** No unit
  test can see what the model returns, so a green suite says nothing about a prompt/rules change. The
  evidence is a scoped re-extraction (`start_suggest(only_rows=[...])`) plus the always-on JSONL
  capture, which preserves the RAW value per row beside its coerced result and its drop reason — that
  pairing is what turns "the rows came back blank" into a named cause. Treat any `rules` /
  `extraction_defaults` / prompt wording change as UNVERIFIED until re-run on live rows.

### The pricing-sheet helper - category scoping and the N-category runner

- **Frontend attributes are CATEGORY-SCOPED (owner):** the `Pricing sheet` helper shows the row's CATEGORY
  attributes; a category with no attribute set defined yet shows a "coming soon" note, not the wrong fields.
  A badge-less rate-editable cell exposes an always-on faint opener for manual fill.
- **EA-2 -- extraction + helper are N-CATEGORY (owner-locked).** The runner is no longer wiring-only: the
  population spans EVERY category on the sheet whose active config has BOTH non-empty pipelines AND
  attribute definitions (an empty-pipelines DATA-ONLY config like `lighting_mgmt_system` is excluded
  automatically -- NO special case); batches are SINGLE-CATEGORY (each carries its category's defs +
  prompt), and results carry `category_id` per row. **MODE SWITCH** (config.`matching_mode`): an
  `item_identity` category injects the SECOND prompt asset
  (`prompts/boq_rate_item_identity_prompt.md`) and flags the identity attribute (`identity_attribute_id`)
  `identity:true` with its allowed values := the LIVE item catalog (distinct identity-attr values across
  the category's active master items -- NEVER hardcoded); `_coerce_value` enforces catalog membership, so
  an out-of-catalog value -> null. The identity prompt's REFUSE-COMPOSITES rule (an assembly / multi-item
  row -> null) is owner-locked. The helper (`pricingSheetHelper.ts`) resolves the config PER row category
  (`configsByCategory`, all 11 registry categories fetched via a child `RateConfigFetcher`); a category
  with no eligible config -> "coming soon". Groups render ONE per NON-BCS pipeline (ids containing "bcs"
  are not surfaced on a BoQ row: the Electrical cost pipelines exist and are complete since v73, and showing
  them on a row is BCS slice 3), labelled `config.pipeline_labels?.[id]` (CONFIG DATA, added to
  wiring by an audited RM-4b edit) else a prettified id. **The `wiring_cabling` paired Cable+Termination
  display is a TEMPORARY owner special-case (Decision 2) with a NAMED SUCCESSOR: EA-4 designs the generic
  pairing/assembly mechanism and wiring migrates onto it then -- do NOT extend the named-category branch.**
- **CLASSIFICATION-VOCABULARY GAP (standing):** `popup_boxes` + `lighting_mgmt_system` are rate-master
  categories the Electrical CLASSIFIER does not emit yet, so ZERO production rows resolve to them; the
  helper is ready but they need a classifier vocabulary update first.

### The Suggest run store (SRS-1, 2026-11-27)

Owner R-BCS-138 / 139 (25 Nov 23:30 - 23:35), R5 (27 Nov 13:30), the SRS-D0 review (accepted 13:53). For every row an AI Suggest
pass READS, the database keeps what was sent, what came back and the final values, with the identifiers; Admin only; one year.
Code: `services/boq_suggest_store/` (`split.py`, `store.py`, `permissions.py`, `purge.py`).

- **What is kept.** `BoQ AI Suggest Row Record`: one per (boq, sheet_name, committed_version, excel_row) - the UNIQUE overwrite
  key (`boq_ai_suggest_row_record_key_unique`, declared in the doctype's `on_doctype_update`); `boq_node`, project, description,
  discipline / category, `run_record`, `run_id`, `run_date` (the purge key, indexed), `question` (sha256), `ai_input` (the row's
  own payload element exactly as the request serialised it), `raw_reply` (the row's own reply element, its exact characters),
  `reply_status`, `final_attributes` (the run's own result row, the same JSON text as the run doc), `coercion_trail`,
  `earlier_replies` (`{"replies": [...]}`: a re-ask's first reply, a second-opinion verdict), `catalogue_stamp`, and the SRS-2
  rate fields. `BoQ AI Suggest Question`: each distinct FILLED question text once (name = sha256 of the request before its
  `ROWS:` block). `BoQ AI Suggest Run Record`: one per pass (whole_sheet / selected_rows / resume) with `catalogue_stamps`
  {discipline: stamp}, `batches` (per call: rows, question sha, attempt, usage, failures, what could not be split, write ms) and
  rows read / written. AI Suggest ONLY: no `source` field; historical matching gets its own store later (R5).
- **`rates_status` is the ONLY truth for "priced" (QR-C3, ruled 2026-11-27 15:03).** Frappe makes Currency columns NOT NULL
  DEFAULT 0 on Postgres, so every read writes the four rates as 0 with `rates_status = "pending"`; SRS-2's job fills them and
  sets "priced" / "not priced: <reason>" / "rates not computed: <reason>". A screen, report or Excel download shows a rate ONLY
  when the status says priced and the kind is in the pricer's scope - never a 0 as a price. The doctype's field descriptions
  say the same.
- **The write point: the one runner.** `extraction._extract_batch` OBSERVES each call beside its capture write
  (`_store_observe`, only when the runner put a `store_obs` list in the capture context; the capture line is unchanged);
  `run_extraction(store_cb=...)` hands each sub-batch's observations, its result rows (built as the checkpoint's) and its OWN
  attempted rows to the callback right after `checkpoint_cb`; `_suggest_worker` opens the pass (`store.SuggestPass.open`),
  passes `store_cb=store.on_batch`, and calls `store.finish` after the run's own commit. Every Suggest path (whole sheet,
  selected rows, resume) and every category, present and future, passes through it. Absent `store_cb` every other caller is
  byte-identical.
- **Only rows the AI read are written (QR-C2).** A row a selected-rows pass only CARRIES never reaches the callback: its record
  and its date stay. A re-read row's record is REPLACED (same name; everything else the new read's, rates back to 0 +
  "pending"). A new committed version gets its own records. No backfill (QR-BACKFILL).
- **The split** reads replies with the product's own `_extract_json_array` / `_reply_row_id`; a duplicate id keeps the LAST
  element (as the run does); text outside the array, an element with no usable id, an id not in the batch and an unparseable
  reply go to the Run Record's batch entry, never a row; an omitted row keeps its input with "no reply element"; a re-ask's
  reply wins and the first goes to `earlier_replies`. A second opinion's own request / reply text is not observed (only its
  verdict is, from the batch's drops); it is OFF on every config.
- **Never fails or slows a run.** Each store step runs in its own savepoint and try / except: on error it rolls back only its
  own write (the checkpoint before it is already committed), writes ONE Error Log per pass ("BoQ suggest store write failed")
  and returns. Raw SQL upserts on purpose: the three doctypes have no doc_events and nothing derived. Measured on the SRS-1
  paid pass: 54.4 ms and 4.8 ms per batch against 18.8 s and 1.7 s of model time.
- **OFF under `bench run-tests`** (`store.store_enabled`), as the capture log is: older tests drive the real worker against
  the live database and clean up only what they know. The store's own tests switch it on; one proves it is ON outside tests.
- **Admin only.** DocPerm System Manager read / report / export only (no create / write / delete), AND `hooks.py`
  `has_permission` + `permission_query_conditions` for the three doctypes (`permissions.py`, reusing `pricing._is_nirmaan_admin`):
  System Manager also rides on the Estimates, PMO and HR profiles. Estimates users' runs ARE stored; they cannot read them.
- **The purge** (`purge.run_daily`, cron "30 1 * * *"): Row Records whose run_date is more than 365 days old, 1,000 at a time,
  a commit each, at most 200 batches a night; then Run Records older than a year that nothing points to; then Questions no
  record references. No other table. Its Scheduled Job Type is created un-stopped by the migrate.
- **Making a DocType in this app:** Frappe here has no `bench new-doctype`; the store's doctypes were made by a DocType insert
  in developer mode (which creates the table at once, before any migrate). Frappe's field-named `search_index` silently made no
  index where the name (`project`, `run_id`) already existed on another table (Postgres index names are schema-wide), so those
  two are named in `on_doctype_update`; and EVERY index a new DocType declares (each `search_index` field and each
  `add_index` / `add_unique` call) gets its entry in `services/index_manifest.py` in the SAME slice - `test_index_manifest`
  fails otherwise, and `ensure_indexes()` builds the table-unique twin after the next migrate (SRS-1 K3b).
- **The rates (SRS-2): every stored row gets the suggested rates, from the server pricing step, in a follow-up job.** After
  `store.finish`, `_suggest_worker` calls `rates.queue_after_pass(store)`: for a pass whose Run Record wrote rows (complete OR
  halted; never a pass that read nothing) it starts ONE `background_ops` operation (kind `boq_suggest_rates`, queue long; a raw
  `frappe.enqueue` is refused by residence check Q1) and commits; it never raises and never touches the run (a failing queue
  call writes one "BoQ suggest store rates trigger failed" Error Log). The job, `rates.price_run_record(run_record)`, prices the
  pass's Row Records through `pricing_step.price_rows` (the panel's own code under `node`; no pricing logic in Python) and
  writes `supply_rate` / `install_rate` / `combined_rate`, `rates_status`, `rates_detail` (scope, the priced lines, what was
  read, the job's time) and `pricing_stamp` (`<code hash>|<asset version>`). Measured on dev: `price_rows` ~124 ms a row;
  reading a sheet's inputs ~5 - 8 s; the job ran ~23 s after the run's commit (RQ queue wait) and took ~9 s for 2 rows.
- **The row records come from the store plus the sheet (QR-INPUTS (a)).** `attributes` / `items` / `description` / category from
  `final_attributes` (the run's own result row); the unit (`BOQ Nodes.unit`), the headings (`build_sheet_context`), the
  resolved category / discipline (`extraction._resolved_categories`) and the page rows (`review_screen.get_committed_rows`,
  called, never edited) are read at pricing time by the same functions `pricing_step.sheet_inputs` uses for the tracked replay,
  ONLY when the sheet's current committed version is the record's (else "rates not computed: the sheet was re-committed
  (version N, now M)"). `sheet_inputs` itself is not used: it reads the ACTIVE run, which skips a partial pass.
- **The statuses.** "priced" (figures real for the kinds in `rates_detail.scope`; a kind outside it stays 0 and is never shown);
  "not priced: <reason>" (the step ran, the helper priced nothing for the row); "rates not computed: <reason>" (no bundle, a
  timeout, an error, a re-committed sheet, or the pricer failing on that row). A failure marks the pass's rows "rates not
  computed" and writes ONE "BoQ suggest store rates failed" Error Log.
- **The suggested BCS supply (BCS-FX, R-BCS-182).** The same `price_rows` call gives `rec.bcs_supply` (`serverPricingStep.ts`:
  the helper's `result.bcs.values.supply_rate`, null when it gives none; not in the signature). Every job write records
  `rates_detail.bcs = {"supply_rate": <figure or null>}` (null on a failed step too) and puts a figure in `bcs_supply_rate`; a
  row the BoQ side leaves "not priced" still records the helper's BCS supply. The saved `BoQ Row BCS Rate` is never read.
  `records.shown_bcs` is the ONE display rule (page, detail, Summary and Full Excel): `rates_detail.bcs` first, never the
  column's 0 alone - the figure / "-" (none, or pending) / "not recorded (run before BCS)" (no `bcs` key: priced before BCS-FX;
  the Admin reprice method re-prices the whole record, BCS included).
- **A re-read row is never overwritten by an older job.** Each UPDATE names the read it priced (`run_record` AND `run_date`): a
  row a later pass re-read (reset to 0 + "pending" by the store) is left for that pass's own job.
- **The bundle must exist where the job runs.** `_build/pricing_step.mjs` (git-ignored) is made by the frontend `build` script
  (`node scripts/build_pricing_step.mjs`; production's `bench build` runs it). Without it every row reads "rates not computed:
  pricing step bundle missing ...". On a dev bench build it by hand from `frontend/` with that command (~5 s).
- **The page: "AI Suggest Records"** (`/suggest-records`, `frontend/src/pages/suggest-records/`), the sidebar item directly under
  Rate Master, both behind Rate Master's own guard (`RoleRoute allowed={RATE_MASTER_ACCESS}` / `isNirmaanAdmin`). Filters (run
  dates default to the last 30 days, project, BoQ, sheet, discipline, category, rates status, run by, description search), a
  server-paged list (50 a page, newest run first) with a green / amber / red / grey status chip, and the row detail below
  (identity; the row's AI input; the shared question FOLDED; the raw reply; final values with confidence; rates with status and
  stamps). Read only. Endpoints `api/boq/suggest_records.py` (`list_records`, `filter_options`, `get_record`, `export_records`,
  `reprice_run_record`), each checking `pricing._is_nirmaan_admin` FIRST; the reads and the display rules live in
  `services/boq_suggest_store/records.py` (`shown_rates`: a figure only for a priced row and a kind in scope; `final_pairs`: an
  item's attributes labelled "<section> / <attr>", as the approved mockup).
- **The two Excel downloads** (`services/boq_suggest_store/export.py`, openpyxl directly: `xlsx_io` writes one sheet with no
  links). Summary (cap 50,000 rows): the approved sample's 20 columns in its order + "Read me". Full (cap 5,000): + the AI
  question fingerprint as a LINK to its row on "AI questions" (fingerprint, category, size, part, text in parts of at most
  30,000 characters, "Used by rows" = a COUNTIF over the records sheet), the row's AI input and raw reply. Final values: one text
  column when the rows span more than one category, one column per attribute (the category's `attribute_definitions` order,
  then the rest in the row's order) when they are one category. Over a cap: a clear refusal, nothing partial. A row's input or
  reply over 30,000 characters is FLAGGED in its cell and listed on "Read me" (never cut silently). A cell starting "=" is
  written as text.
- **Repricing by hand:** `suggest_records.reprice_run_record(name)` (Admin only, synchronous, no screen button) prices one Run
  Record's rows through the same function the job runs.
- **Tests that drive the real worker on a fixture pass** that ends partial make the worker write its own "BoQ suggest run halted
  (partial saved)" Error Log: the store family's `purge_store_fixtures` deletes it when its message names a fixture BoQ
  (`boq=BOQ-TEST-SRS1-...`), never a real run's.

---

## Per-SKU module width, the container split, and the popup composite (slice 5, v45)

### The width fact lives on the ITEM, and `weight_from` reads it

**`module_fit`'s occupancy used to be a constant PER SLOT** - "a socket occupies 2 modules" held for
every socket in the catalogue. It is not true of the catalogue we have: a telephone outlet and a USB
charger occupy one, a 2M switch occupies two. The width belongs to the SKU.

Every `switch_socket_item` row carries a numeric `modules` attribute, and a `module_fit` term may
declare `weight_from: {from_attr, kind, where, match_attr, value_attr}` to take its weight from the
matched SKU instead of the declared constant.

- ⚠️ **ABSENT => byte-identical.** `point_wiring` - the only other `module_fit` caller - carries no
  `weight_from` and is therefore untouched BY CONSTRUCTION, not by measurement. (Measured anyway:
  0 of 95 live rows change, because every SKU it uses has a width equal to its slot weight.) Same
  gating discipline as `size_from`, `decay`, `matching_surface` and `routing_policy`.
- ⚠️ **THE LOOKUP IS BY DISTINCT VALUE, NEVER A UNIQUE ROW.** One SKU label spans a row per colour,
  so "find the one matching row" would refuse every time. Colour is deliberately NOT part of the
  match: width does not vary by colour, and `USB Charger - C+C Type` exists in White only - matching
  on colour would make its width unresolvable on a Grey assembly.
- ⚠️ **A SEEDING GAP FAILS LOUDLY.** Zero distinct values (an unseeded SKU) or more than one (a
  catalogue disagreeing with itself) is an HONEST NO-COMPUTE naming the SKU - never a silent fall
  back to the slot weight, which is precisely the wrong answer the mechanism exists to prevent. A
  BLANK item slot keeps the declared weight, so the "row too vague to name an item" path is
  byte-unchanged and still fails downstream at the component ref exactly where it always did.
- **`modules` is DECLARED but INVISIBLE**, and both halves are load-bearing. Declared
  (`type: "number"`) because `csv_importer.coerce_attribute` returns a float only for an id carrying
  a numeric type - an UNDECLARED key (the state `family`, `location` and `pricing_mode` live in)
  round-trips as TEXT, so one export-edit-import cycle silently retypes every width and leaves
  `weight_from` reading strings. Invisible (`selector: false` + `panel: false`) because nobody PICKS
  a width: it is a fact OF the SKU, not a choice about the row. Precedent: the `industrial_sockets`
  MCB facts.

### Containers carry a width too - DATA ONLY

Plates and back boxes carry `modules` as well, but **nothing reads it**: the occupied-space sum reads
OCCUPANT widths only (switch + the four sockets), and plate capacity for the fit still comes from its
existing source - the label, parsed by `moduleSizesFromLabel`. A container's width must NEVER enter
the occupancy sum.

### The `1M & 2M` SPLIT

The three combined containers (`Grid and Face Plates` White + Grey, `Back Box`) were **split** into
single-size `1M` and `2M` SKUs at IDENTICAL rates, and the combined ones retired. Consequences:

- **The owner-locked "every integer in a rung's label is a covered size" rule is SATISFIED by the
  split, not violated.** `buildModuleLadder` expands labels, so `1M`->[1] and `2M`->[2] rebuild
  exactly the rungs the combined label produced by expansion. The mechanism is untouched; only the
  data now states one size per row.
- **Every container name states exactly one size, so the completeness rule is unconditional** and
  the earlier two-size exception clause is deleted.
- Price identity is guaranteed by the rates being byte-identical on both new SKUs, not by a per-row
  proof: **zero live rows currently resolve to that rung.**

### `display_attr` is NOT `bind_item`, and keeping them apart is the point

A `blanks` block now carries both:

- **`bind_item: "blank_fit_item"`** - the key the fitted blanker is published into for the component
  ref to read. It is **deliberately NOT a declared attribute**, and that is what makes the ref
  STRUCTURALLY incapable of resolving to the row's own extracted value. Four pins in
  `test_rate_master.py` guard it, and one of them records the ref being moved OFF `@blank_item` when
  the blanker stopped being selected by extraction.
- **`display_attr: "blank_item"`** - the DECLARED field the computed blanker is SHOWN on. Read by
  `blanksBindItemAttr` and `derivedAttrIds`, so the panel displays it and the missing-input gate
  stops flagging it.

⚠️ **THE COMPUTED ITEM OVERRIDES A STATED ONE AND IS MARKED `substituted`.** `attrDisplayValue`
prefers a stated value over a derived one, so publishing the computed blanker was not enough: a row
whose extraction said `"None"` displayed "None" while the price it showed included nine blankers.
**The PLATE is the precedent verbatim** - take-the-larger overwrites a stated rung on screen and marks
it "(computed)". It marks ONLY when the two differ, so a pricer who picked what the pipeline also
computed is not credited to the pipeline. **R9 is untouched: `blank_qty` is what the pricer edits and
what `module_fit` reads.**

⚠️ **A DISPLAY TEST THAT LEAVES THE ATTRIBUTE ABSENT PROVES NOTHING ABOUT THE STATED CASE.** The first
seven tests here all left `blank_item` unset, exercising only the path where `attrDisplayValue` has
nothing to prefer; the live defect sat in the other branch and the suite was green throughout.

⚠️ **Pointing `bind_item` at the declared attribute instead was tried and REJECTED.** It reverses the
earlier decision above AND downgrades a structural guarantee (no such attribute exists) into a
behavioural one resting on `resolveAtRef` checking `fitLabels` before `selected`.

### THREE FLAGS, THREE SURFACES - do not collapse them

| Flag | Hidden from | Still |
|---|---|---|
| `extract: false` | the AI prompt | on the pricing panel AND the Derivation configurator |
| `selector: false` | the AI prompt AND the Derivation configurator | on the pricing panel |
| `panel: false` | the pricing panel | extracted, and derivable |

`blank_qty` is the first `extract: false`: `module_fit` arbitrates it against the plate's computed
spare, so asking the model produced quantities for blankers no row ever named - but it must stay
visible and editable on BOTH screens, which rules the other two out.

### Slot-paired extraction defaults (`requires_named`)

A quantity default belongs to a component slot and dies with it. `extraction_defaults` may carry
`{"default": 1.0, "requires_named": "<item attr>"}`; `scrub_unpaired_slot_defaults` enforces it
server-side after coercion.

⚠️ **IT KEYS ON THE "None" SENTINEL, NOT ON "not named", AND THE DIFFERENCE IS LOAD-BEARING.** "None"
is POSITIVE ABSENCE; BLANK is "unknown, the pipeline will work it out". Scrubbing blanks too would
clear `plate_qty` on every row whose plate the LADDER computes - 94 of 122 live rows - and a null qty
makes `component_ref` refuse the WHOLE pipeline, so those rows would stop pricing entirely.

⚠️ **The prompt sentence is guidance; the scrub is the enforcement.** The 84 phantom quantities it
removes were themselves produced by a model following default guidance.

### The ADDITION PRIMITIVE (`scale` `<ident>_from_ctx`)

`scale` binds exactly one `ctx` value as `base`, so a pipeline could scale, round or take a ratio of
a figure but could never ADD two independently computed ones. `<ident>_from_ctx: "<ctx key>"` binds
another computed value into the formula env.

- **ABSENT => byte-identical**; no pre-slice-5 pipeline carries one.
- A missing or non-numeric ctx value is an HONEST NO-COMPUTE naming the key. **Its message is
  deliberately DISTINCT from the missing-ATTRIBUTE one**: an attribute the row never stated is the
  pricer's gap, a ctx key never computed is a pipeline ORDERING problem, and pointing the reader at
  the wrong half of the system wastes the message.
- ⚠️ **The server validator must know about it.** `_validate_params` requires numeric params, so
  `_FROM_CTX_SUFFIX` carries the same scoped string exemption `_from_attr` has. Without it the
  config cannot be saved or validated AT ALL - the exact failure the `_from_attr` exemption was
  written for.

### The popup composite

`popup_boxes` now carries the switch/socket module set (four sockets) **MINUS the back box** (R7 - a
pop-up box IS the enclosure, so a second one behind it would be a fabricated line), plus a
`has_modules` fact. **The attribute set is DUPLICATED from `switches_sockets` by ruling** - there is
no shared-attribute concept in this config format - and a drift-guard test holds the two in step.
Every module attribute is VISIBLE: a `panel: false` on any of them re-creates F-2.

**Price = the box + the modules, each rounded by its OWN rule.** The box keeps its unrounded
per-module rate; the modules follow the `switches_sockets` convention exactly (sum the RAW component
lines, multiply ONCE by 0.3625, round to TENS; install = that x0.2, rounded to tens). The two are
then added through the primitive. **Folding everything into one `sum_components` bucket was rejected**:
it forces box and modules to share one multiplier and one rounding, which loses the double rounding
and is not "the rules of the switch socket module".

Measured: without modules **10800/1200** (the p1 golden, unchanged); with modules **5760/680** =
box 5400/600 + modules 360/80.


---

## Slice 12c — INSULATION PRICING RULES + HVAC PRICING INPUTS + the calculator (2026-10-03) — SHIPPED

Seven commits: `c6d038983` (allowlist), `53ef18b12` (the two resolution rules), `d945eb558` (Rate and
Factor columns), `7922020e5` (HVAC v16, the one asset commit), `bb8fef2f3` (the impact panel),
`8fa8d3262` (the data viewer), `db372c0c6` (the Derivation tab), plus this docs commit.

Built in the owner's stated order 1 → 3 → 4 → 5 → 2 → 6 → 7 → 8.

### WHAT IT IS

The seven business numbers that slice 12a baked into `cost_cladding` at mint time are now rate-master
ITEMS a pricer edits, and Insulation's cladding is computed from them through the interpreter's existing
steps. Insulation stays INELIGIBLE (owner Q13): every rule lives in `list_spec`, `config.pipelines` is
empty, and every Insulation BoQ row keeps its coming-soon card. The calculator prices it; the BoQ helper
declines it. That pair is intended and is stated out loud because it is surprising.

### THE SEVEN INPUTS (`hvac_pricing_inputs`, kind `hvac_pricing_input`)

| item | value | unit |
|---|---:|---|
| `alu_sheet_24g` | rate 450 | Rs per sq.m |
| `alu_sheet_26g` | rate 450 | Rs per sq.m |
| `glass_cloth` | rate 200 | Rs per sq.m |
| `cladding_overlap` | factor 1.25 | factor |
| `gi_sheet_rate` | rate 450 | Rs per sq.m |
| `gi_framework_factor` | factor 0.9 | factor |
| `gi_framework_adder` | amount 150 | Rs per sq.m |

**SEVEN, not the design's six.** GI gets its OWN rate, which is the answer to design question O3-b. All
three rates are 450 today, so binding GI to an aluminium input prices identically and LOOKS CORRECT —
and would move three GI rows the first time aluminium alone changed, for a reason nobody could see.
Measured on the product's own pricer: 26G 450→500 moves **68** rows and **not** the 3 GI ones; the GI
rate moves exactly **3**; 24G moves a **disjoint 68**; glass cloth **84**; the overlap **136** (every
aluminium-clad row, both grades). The 24G/26G separation is one no derivation in v15 could express.

### THE ARITHMETIC IS UNCHANGED, AND THAT IS MEASURED

`scripts/_instruments/replay_insulation.ts` prices all 224 Insulation SKUs through the PRODUCT'S OWN
`priceItemList` and compares each figure with the SHEET RULE computed from v15's stored parts:
**224/224, 0 refused, 0 figure mismatches.** The cladding formula was verified against the stored
`cost_cladding` on all 224 rows BEFORE any config was written —
`(aluminium × overlap + glass cloth) × girth`, girth `= 3.14 × (pipe + 2 × thickness) / 1000`, with GI
as `sheet × factor + fabrication` and the Aluminium Foil rate staying on the SKU (owner Q4).

### ⚠️ THE 3 GI ROWS' STORED `cost_cladding` IS ZEROED, NOT LEFT AT 555

555 was a frozen copy of `450 × 0.9 + 150`, and a frozen copy of a derivation is exactly the defect
12a-FIX was written for: the moment the GI rate moves, the stored figure asserts a number nothing
recomputes. Zero means "the SKU adds nothing"; the whole 555 now arrives through the three GI inputs,
so no figure moves. `cost_cladding` is dropped from the 204 PIPE rows and KEPT on the 20 sheet rows,
because the area cladding component binds it as `base`. `derived_rates` 228 → 172 cells: the 56 cladding
declarations dissolve structurally, with no stored cell left to declare.

### FOUR DEFECTS FOUND BY RUNNING IT, NOT BY READING IT

1. **`buildModuleLadder` SKIPS any row whose LABEL attribute is missing**, and the call hardcoded ADP's
   `item_detail`. Insulation's SKUs do not carry it, so every ladder was EMPTY and all 224 rows reported
   *"no SKU for this combination"* — with nothing on screen hinting that a DISPLAY field was the cause.
   `label_attr` is now config-declared (ABSENT ⇒ `item_detail`, so ADP is byte-identical) and the
   validator refuses an attribute the SKUs lack.
2. **`pricing_input_used_by` walked `cfg["pipelines"]` only**, so the file's used-by column would have
   read *"not used"* on all seven inputs while they priced 204 rows — and `refuse_if_in_use` would have
   let a pricer DELETE one.
3. **The same blindness in the frontend**, twice: `pricingInputReach` and `pricingInputImpact`. Measured:
   0 inputs with reach before the fix, 7 after.
4. **The formula row labelled a 1.25 overlap factor as "rupees"** — a gap commit 4 opened with its
   two-way "percentage else rupees" line, invisible until a discipline actually carried the column.

### ACCEPTANCE 23 — ONE PRICING PATH (owner, mid-slice)

> "for the pricing input sheet panel, we need to use the same pipeline for pricing impact calculation as
> the rate helper panel. just like we did for electrical."

The function is **`priceItemList`**; the panel's single call site is
`pricingInputExact.priceSkuExactItemList`, reached from one branch in `pricingInputImpact`'s `exactRows`.
The category-level path keeps calling `runPipeline` through `priceSkuExact`, unchanged.

⚠️ **Running a nested pipeline directly would have been wrong in a specific, plausible way.** Insulation's
cladding is ONE component with six branches keyed on the row's own `cladding`, and `conditionsFor` can
pick only one enabling branch — so a 26G input would price all 224 rows as though each were clad in 26G.
The figures would look right and the count would read 224 instead of 68. Through `priceItemList` each
SKU's branch comes from its own attributes, so the moved count falls out of the product. `conds` is
deliberately NOT passed on that path: there is nothing to assume.

**Parity (23b):** 448 before-figures and 3,136 after-figures against an INDEPENDENT call of
`priceItemList`, 0 differences, counts asserted. The test builds the row itself rather than reusing the
panel's builder, because what is at stake is the WIRING (right spec, right unit, right attributes), not
the arithmetic — there is only one copy of that, which is the point.
**Vacuity (23c):** perturbing the panel's figures by 1 reddens both parity tests; restored, green.

### ⚠️ OWNER RULING 2 / U9 IS BUILT BUT NOT RENDERED, AND CANNOT BE YET

Ruling 2 asks for 2–3 sample impact calculations on the **cladding-only SKUs**. There are **none in the
catalogue**: design question O1 put the two shapes to the owner — (i) one SKU per cladding type per
geometry, 200 new rows, or (ii) one SKU per cladding type, 5 new rows — and that choice is **still
open**, as is Q7's PROVISIONAL rider on whether a per-sq.m cladding-only row takes the overlap factor.

So the sample PICKER ships, pure and tested: `sampleGeometries` takes the distinct tuples of the
category's ladder axes across the family's active SKUs, orders them by the DECLARED axis order and takes
smallest / middle / largest — no size written in code, no category named. A NEGATIVE pin asserts no
cladding-only row exists, and will fail loudly the moment one is minted, which is exactly when the panel
work has a real row to render. **Minting those rows is what this is waiting on.**

### TWO OF MY OWN TESTS WERE WRONG AND REAL DATA HID IT

The sample helper's first test hardcoded pipe-major ordering while the rule is declared-axis order
(thickness first). On this catalogue the two extremes COINCIDE, so the test was **green while asserting
a rule the code does not follow**, and only a synthetic 9999 mm row exposed it. The expected order is now
derived from `spec.ladders`. A green assertion over real data can still be the wrong assertion.

### RULING 1 — THE BLANK-COLUMN FILTER STAYS (owner: "agree", option (b))

`rate` and `factor` exist for every discipline and appear wherever an input CARRIES them, APPENDED after
`amount` so no existing column moves. The filter is kept at BOTH sites, which is the whole of acceptance
13: Electrical's 35 inputs carry neither column, so its page and its download are byte-identical —
round-trip digest **`764e5bc30277`, the same figure as before the slice**, which VOIDS the design's
warning that it would change. Both columns are declared non-percentage in a named deny-list, because the
default is "percent" and a value column added without a thought renders 450 as 45000%.

### ACCEPTANCE 4 — THE SCREEN FOLLOWS THE FILE

Four presentation changes over one rule: rate columns and attribute columns from the shared order, `unit`
right after `brand` (U4), rows in SOURCE WORKBOOK order (sheet first). `csv_exporter.column_order_for`
and `rateMasterSpec.columnOrderForFile` are pinned to identical output on ONE shared fixture — the
`FORMULA_FIXTURE` idiom, and the pin IS the mechanism. A category that declares no `rate_composition`
keeps the sorted order, which is what leaves every Electrical file and screen byte-identical. ONE
documented exception, asserted rather than skipped: a SPEC-DRIVEN category (ADP) omits its derived
attribute columns from the file by the slice-1c ruling while the screen shows them read-only.

### ACCEPTANCE 5 / U10 — THE DERIVATION TAB

`itemListRuleOrder` (pure, unit-tested, ADR-0010 F4) describes the whole resolution order, because
pricing one of these rows is not "run a pipeline" — the unit class, the kind, the block, the facts it
needs, the ruled defaults and the size fitting are resolved first and none of that is visible in a list
of steps. Driven entirely by the presence of `list_spec.pricing`, so every Electrical tab is
byte-identical (pinned over all 13 v66 configs) and ADP's tab gains it too, which is what U10 approves.
A negative pin asserts no internal key name reaches the screen.

### PROOFS AND COUNTS

* Insulation 224/224 reproduce the sheet rule; 0 refused.
* ADP: 95 items and the `hvac_adp` config byte-identical v15 → v16; all 95 SKUs priced through the live
  path before and after the O3-a generalisation — **0 differing rows, digest `001c7bea060cf884`**.
* Electrical: 1402 items before and after the load; its own asset untouched; the whole reach map digests
  **`51a10332e0ed260c2275c403`** before and after the walk widening.
* Round trips: Electrical PI 35 unchanged / 0 errors; HVAC PI 7 unchanged; Insulation 224 unchanged;
  xlsx digest == csv digest in all three.
* Mint gate v15 → v16: no atoms disappeared. The `rate:hvac_insulation_item:cost_cladding` atom survives
  because 20 rows still carry the key — data, not a schema change.
* Python **541 → 587** OK across the slice; frontend **4701 → 4732** (the one standing failure is the
  pre-existing `POAdjustment/writeOffControl.test.ts`, in code this slice never touches).
* Vacuity proved and restored five times: the step allowlist, both resolution rules, the blank-column
  filter, the `label_attr` default, the reach walk, and the panel's figures.

### PINS MOVED UNDER MECHANICAL AUTHORITY — SIXTEEN, NONE DELETED

Two on the column set (`rateMasterSpec.test.ts`, `test_e03` — the latter now asserts a column IN USE
appears and one used by NO row does not, which is the filter's whole purpose), four on the HVAC registry
shape, four on the 228 figure (228→172 and 240→184 for the one reason), `_PRICING_KEYS` learning three
keys with ADP asserted to carry none, and the asset-series pins. `test_dr_03` was RE-AIMED rather than
deleted — it read a `cost_cladding` declaration that no longer exists, so it now makes the same claim
about a surviving one AND asserts the retired shape absent; `test_dr_02`'s name was changed too, because
it said 228 while asserting 172.

### A NON-DEFECT, RECORDED SO IT IS NOT RE-RAISED

Two zero-change HVAC upload plans share a digest. `csv_importer._digest` fingerprints the discipline, the
errors and **the changes the plan touches** — by design, so an unrelated edit elsewhere cannot block a
correct upload — so two empty plans of one discipline are identical material, and applying either writes
nothing.

### OPEN, FOR THE OWNER

1. **O1 — the cladding-only SKU shape:** (i) 200 rows or (ii) 5 rows. Ruling 2's samples cannot render
   until those rows exist.
2. **Q7's PROVISIONAL rider:** does a per-sq.m cladding-only row take the overlap factor?
3. **The `factor` column vs 12b(A)'s "there are no factors".** That rule was about FOLDS — a
   pre-multiplied `(1−discount)×(1+markup)` nobody who owned either half could edit. `factor` here is a
   KIND-OF-NUMBER column like `amount` and `rate`, with the meaning carried by the ITEM (cladding
   overlap; GI framework sheet factor), and the ban is kept in full force on the seven percentage
   columns. That reading is mine, not the owner's, and is worth one line of confirmation.

## Ducting (HVAC v71) - DU-1 Part B (2026-11-15) - as built

Commits: B1 f5533b997 (mechanisms, inert without the config), B2 375f055a9 (v71 + tests + pin moves), B2b 95984671c (four defects the
all-rows preview found + the mint's reproducible uids). Mint `scripts/_instruments/mint_hvac_v71_du1b.py`; design DU-D0 + rulings
DR1-DR18 (DR16 replaced by O10), QR-1 (a) + (c), G-1 / G-3 / G-4 / G-5 / G-6, the feature rulings (14:33) and NOTE 3 (19:04).

**What v71 adds:** the `hvac_ducting` config (item kind `hvac_duct_item`), the 15 sheet SKUs (Rectangular / Spiral-Oval GI 26-18G, PIR
20 / 30 mm, Fire Rated MS 22-18G; BCS duct + 110 accessories per sq.m, x 1.4, ROUNDUP tens), 5 Misc-tab SKUs Misc gains (Paint, Fire
Retardant Spray Paint, Air Balancing per sq.m of duct / per CFM / per sq.ft carpet) and `ducting_install_only_uplift` (0%). Every other
config and item byte-identical to v70; every other model request unchanged.

**How a Ducting row prices (config, not code, wherever possible):**
- Kind: the model's duct type; the offered alias "Round (GI) - per metre" prices as Spiral / Oval (`family_alias` + `family_alias_offered`);
  no shape -> Rectangular, amber (DR8, `family_when_none`); an as-written word the `family_text` reader resolves decides first
  (MS / black steel / MS welded -> Fire Rated MS; aluminium refused; stainless steel = butterfly valves, re-file) (DR11).
- Gauge (`numbers.thickness_mm.gauge`): gauge words win over a written mm; a standard thickness reads as its gauge (0.63 = 24G);
  several gauges -> this row's size band (DR12; a gauge with no size words states no band); no gauge -> the owner's size table by the
  duct's size, data in config (DR4), also for a round duct per metre; next THICKER for an unstocked gauge, thinner than 26G -> 26G,
  thicker than 18G / MS 16G -> by hand (DR2); `size_match.dp` [2] (0.83 mm is not 0.8). A gauge PICKED in the field reads as its mm.
- Units: per sq.m; per sq.ft x 0.0929 (`unit_factors`); per metre = round (spiral rate x 3.14 x dia + 110, ROUND half up per QR-1 (c))
  or rectangular / oval by their sides (G-5 perimeter pipelines); CFM is a unit class only for Air Balancing; Lot / LS / Nos / Kg red bar.
- Diameter: a dropdown of the sheet's round diameters 80-300 + "Other..." (`numbers.dia_mm.offered`, NOTE 3); any diameter prices by area.
- Insulation: the `insulation` section borrows Insulation LIVE (DR5; no rate copied); per metre by area (`area_basis`); G-1: the
  section never reads the duct's gauge words. DR7 / G-3 (`sheet_insulation`): a sheet that quotes duct insulation on its own rows
  does not get it priced again; mode `doubtful_only` (default) drops the line on a plain sheet and compares areas only on a doubtful
  one (acoustic vs thermal, AHU / plant-room heading): >= 70% -> not priced, < 30% -> priced with a note, between -> left for a person;
  mode `all` compares on every sheet (B4: both modes give the same outcome on today's rows). Never in the calculator.
- Misc section: Paint / Fire Retardant per sq.m and per sq.ft (a `direct` convert option, needs []); Air Balancing per sq.ft is its carpet
  item; any other unit unpriced. Misc's `borrowers_ask_offered_only` keeps each borrower's question to its own section families.
- Scope (O10): the Valve rule as built + the pair rule, with Ducting's own uplift on the supply-row case (G-4; 0% = normal rate). DR14
  removal / refixing (`existing_work`): 0.5 / 1.0 / both 1.5 x the duct's installation, no supply, no insulation.
- Notes: flanges / TDF and access doors etc. (DR10 `text_notes`); non-ducts refuse with a re-file sentence (DR13 `no_sku_refusals`).

**Proofs:** 97-row parity re-based per QR-1 (live Insulation line); 97/97 reachability, panel = calculator; rule reachability (guard =
the tab's top-level lines, pos + neg); Derivation guard MISSING / ORPHAN / UNREASONED 0; field audit MISSING NOTES 0; replay = vp5end3
byte-equal after each load; B4 preview of all 1,513 Ducting rows (stub reading): 1,300 priced, vs DU-D0 D7 1,381 identical and every
other row explained.

**Open (DU-2):** a removal stated only in the heading prices as new work (existing_work reads the row's own words, ADP's rule as built);
DR7 / G-3 mode and limits for the owner to pick after DU-2's both-mode table.


## Ducting - DU-2 additions (HVAC v72 / v73 / v74, 2026-11-16) - as built

Owner rulings: the DU-1 cert (2026-11-15 23:29-23:31: C8, findings a / b / c), the 23:57 row rulings (R-DUCT, R-PAINT, R-REMOVAL, R-TYPO,
R-DOUBT, R-NOTE-ORDER) and 2026-11-16 00:06 ("only if the user classified it as duct"), QR-1 (Q1 a, Q2 a), QR-4 Q1 (a, decided while
asleep, revertible). Commits K1 45c4dbcdb, K2 e354c8475 (v72), K1b 0c9a1e469, K2b 1a2d1bc5d (v73), K1c 97b59a48b, K2c b1eef8479 (v74).

- **The item of the row decides (R-DUCT, v72 guidance):** a row filed Ducting whose ITEM is a duct is priced as a duct; dampers, plenums,
  grilles, attenuators, flexible duct, butterfly dampers, access doors named as what the duct connects to or what else is supplied are
  extras (a third DR10 note names plenum boxes / attenuators / silencers / flexible duct). Only the user's category decides which helper
  prices a row: a duct the user filed elsewhere is not read by Ducting. The `no_sku_refusals` sentences fire only on a model 'none of
  these' reading (the tab says "A row the model reads as not a duct, whose words name ...").
- **Re-file note before the unit check (R-NOTE-ORDER):** on a config declaring `no_sku_refusals`, a no-SKU first item refuses with its
  re-file sentence before the blank-unit / whole-lot / unit checks, with no lot bar; new entries valve -> Valve Package, copper /
  refrigerant pipe -> Piping, VRF / AC units -> VRF; `no_sku_refuse_default` covers any other non-duct.
- **Paint / coating-only rows (R-PAINT):** the model returns only the Misc item; a borrower section's `family_note` replaces the
  borrowed family question's note in that section only (Misc's own note is the Valve Package's thermometer note - found at P0).
- **Gauges:** SWG and the misspelling "gause" read as gauges. **R-PIR:** a PIR row with no gauge read takes its own "NN mm thick" words
  (a field note says so). **R-LABOUR:** a "labour charges" row read installation only is the duct's installation only, on a scope whose
  own supply-row uplift is set (Ducting) only.
- **Round duct per metre (finding a):** `family_alias_needs` - "Round (GI) - per metre" reads only its gauge and diameter; the flat-oval
  Width / Height boxes are not shown and never price it.
- **DR7 heading chain (QR-4 Q1 a):** a separate insulation row counts when its own words or ANY heading above it name duct
  (`sheetLinesOf` carries the chain). Measured: it moved 2 rows (00108 r145 / r147); 00140 / 00352's "Insulation" rows name no duct
  anywhere in their chain - an owner question.
- **The Ducting Payload Library:** BoQ main lane\Ducting_Payload_Library, built / verified / re-priced by scripts/ducting_library.py
  (scripts/valve_library.py re-used unchanged); the pack harness is scripts/_instruments/ducting_pack_harness.ts (the calculator fed the
  panel's sheet-level DR7 decision; G-3 "left for a person" classed SHEET RULE - the calculator has no sheet).
- **C8 used-by:** Pricing Inputs "used by" counts a pricing-level scope's `uplift_input` (`scopeUses`), the server twin's rule.
- **Found by DU-2's cert, open for the follow-up slice (owner CH-DU2-15, 2026-11-16):** the HVAC Pricing calculator reads a gauge typed in
  "Other..." with the plain thickness ladder, not `readGauge` (the panel's reader): "0.63MM" prices 22G there and 24G on the panel; a
  bare "24" refuses as 24 mm there and reads as no gauge (size table) on the panel. RULED for the fix: a bare gauge number - typed, or in
  the model's gauge answer, including "Guage: NN" - reads as that gauge on both. The ladder line's "0.83 mmG" / "MS 24 mmG" wording glues
  the unit to the G. The calculator has no size box for a rectangular duct, so a typed several-gauge text cannot pick its band.

## Ducting - DU-3 additions (HVAC v75, 2026-11-16 / 17) - as built

Owner rulings: the DU-2 review (2026-11-16 14:15-16:38: R1-R9, Cases 1-12), QR-1 (18:06), QR-2 / QR-3 (21:19 / 21:29), CH-DU3-13 / 14
(the Derivation read), CH-DU3-16 / 17 / 18 (2026-11-17 00:18-00:30: mixed shapes removal-only), "option a" (00:15, the stray ")" to the
follow-up list). Commits ce65207fc, 1ad512a53, b3115fd9b, 9f7e03ac9, a5199b40c, 98d7bd746, 6a1cd7a32.

- **The 90% rule (R1) is a Pricing Input:** `sheet_insulation` (R1 shape: `threshold_input`, `plain_heading_words`, `never_words`,
  `surface_words`, `preamble_chars`, `length_units`, lines covered / double_count / ratio / threshold_missing). A row read insulated on a
  sheet that also quotes duct insulation on its own rows: separate rows' quantity >= threshold x the sheet's insulated duct quantity
  -> the insulation line is not priced, note names the rows ("row 48" singular); below it, or a quantity missing -> priced, with a
  possible-double-counting note; no separate rows -> priced as usual. The threshold is read LIVE (`ducting_insulation_coverage_threshold`,
  0.9); missing -> the threshold_missing note. Never in the calculator (it has no sheet). The retired G-3 shape still validates and runs
  no check.
- **Which rows count (R2):** a separate row counts by its own words or the nearest heading; a plain "Insulation" heading counts only when
  no heading above names a `never_words` kind (pipe / equipment ...); quantity 0 still counts; excluded rows are listed.
- **Reverse pair (R3):** a 'Supply of' row (or the sheet heading repeated, then 'Supply of') whose installation the same sheet quotes on
  installation-only rows of the same item -> supply only, note `scope.supply_row.pair_note` ("Installation not priced in this row - this
  sheet quotes the installation of this duct / valve on its own row(s): <rows>"). Valve Package shares it (pair_note only).
- **Gauges (R4 / CERT-1):** a bare number in the gauge field is the gauge (24 -> 24G) on panel AND calculator; "Guage: NN" / "G24" /
  "24 g" / "24 gauge" read as NNG; a stated mm reads through the standard thickness (0.63 -> 24G); the gauge wins over an mm also written;
  a labour row needs no gauge (`labour_any_gauge`); a several-gauge answer takes the band the row's OWN description names (R7c, not its
  notes); the calculator shows no size box for typed several-gauge text (R9). The "mmG" wording slip is gone.
- **Units (R5):** SM, Sq mt, Sqm/Ro, Sqmt read as sq.m. **Labour row (R6):** "Labour charges for GI duct erection" = the duct's
  installation only, insulation skipped with a note. **Round per sq.m (R7):** a lone round / spiral / oval word -> Spiral / Oval with its
  note; 'rectangular/round' per sq.m -> Rectangular + note (Case 7; per metre NOT claimed).
- **Notes and refusals (Cases):** GI fire-rated -> our Fire Rated item + note (Case 2); a heading naming aluminium -> amber "check the
  material" (Case 3); extra insulation only on part of the length -> "add by hand" (Case 4, `partial_insulation`); two insulations -> the
  second "add by hand" (`two_insulations`); double skin / sandwich -> unpriced (Case 5, `row_refusals`, with its own `rule_line` title);
  painting row right after its sheet's unbroken run of duct rows with quantity within 20% -> Misc Paint (Case 8, `paint_row`); stainless
  steel: a duct row -> "price this row by hand", any other -> the butterfly-valve re-file note (Case 12, `family_text.refuse[].unless`).
- **Mixed shapes (Case 6 + CH-DU3-17):** 'rectangular and (flat) oval' -> the higher (oval) installation basis ONLY on a removal /
  refixing row (`when_words[].existing_work_only`); any other row naming both -> unpriced, "BoQ names rectangular and oval - select the
  correct duct type" (`otherwise_refuse`). 0 non-removal rows among the 1,508 today (measured).
- **Derivation:** guard 0 / 0 / 0 (Valve 52 lines, Ducting 72); CODE_RULES hvac_duct_item + R-GAUGE-FORMS, R-OWN-BAND, R-LABOUR-GAUGE,
  R-REVERSE-PAIR (G3 became R1); a `when_words` entry's own note and its removal-only clause are said on the line.
- **Tools:** the pack harness resolves section fields; the review chunks carry the panel's sheet notes ("SHEET NOTE:"); the per-row
  replay (ac7) has no sheet-level feed, so the R1 coverage and the Case 8 run of rows show only on the page / pack harness (7 rows:
  replay 1,390 priced vs pack 1,397).


## VAV Box (HVAC v76) - VAV-1 (2026-11-19) - as built

Mint `scripts/_instruments/mint_hvac_v76_vav1.py` (build / fixture / load / verify); design VAV-D0 (`BoQ main lane\VAV-D0\`), rulings in
`VAV_Rulings_Capture_2026-11-18.md` (owner 2026-11-18 22:16 - 2026-11-19 01:39), QR-A (a) / QR-B (a) / QR-C2 (a) / QR-C3 (a) of VAV-1.

**What v76 adds** (every v75 item and every other v75 config byte-identical; the model's question for every v75 category identical):
- `hvac_vav_box` (item kind `hvac_vav_item`, family attribute `vav_item`): 91 items = the workbook's VAV Box tab rows 2-87 (84 box lines:
  Rectangular / Oval x Nothing specific mentioned / AHRI Certified / AHRI Certified Imported x integrator Yes / No x 7 CFM bands; 2 VAV
  Integrator lines "Nothing specific mentioned" / "Imported", the tab's own words) + the owner's SKUs BACnet over IP controller 33,000 + 2,000,
  Duct connection 1,200 + 0, Conical piece 1,200 + 0, Integrator cabling 140 + 0 per Mtr, "VAV installation - any size" 0 + 1,500. Markups
  0.4 / 0.6, BoQ = ROUNDUP(BCS x (1 + markup)). BCS float noise stored clean; "AHRI Certfied" spelled "AHRI Certified".
- The box family needs its four match facts (`units.count.needs` shape / vav_type / integrator_included / cfm_range): without them the 84
  SKUs are ambiguous; with one missing the box refuses naming it, never a pick. VAV Integrator needs `vav_type` (values per family).
- Sections: own VAV items + Misc (Digital Thermostat, Temperature Gauge / Thermometer as "Room temperature sensor", Transformation Pieces)
  + Sensors (CO2 Sensor, Differential Pressure Switch), borrowed LIVE under their own rules (block 85: VAV holds no figure of them).
- `hvac_sensors` ("Sensors & Controls", kind `hvac_sensor_item`, family `sensor`): BORROW-ONLY exactly as Misc at VP-1 (no top-level
  attributes, offered-only, registry `fetch_only`), 2 items Greystone/Honeywell from the Sensors tab rows 14 / 10.
- `hvac_misc`: + Digital Thermostat (Misc tab row 11) and Transformation Pieces (row 19) and their 2 families; Misc 22 -> 24 items. The
  nested Misc lines on the Valve Package (line 45) and Ducting (line 63) Derivation tabs read "9 kinds" and list the two (QR-C3 (a)).
- `vav_install_only_uplift` = 0 (the scope's required input). The other VAV-2 inputs (existing-work factors, 2 m per box, the 90% and
  70% thresholds) arrive with the code that reads them, VAV-2a (QR-B (a)).
- `numbers: {}` / `ladders: []`: a category matching on choices only; the validator accepts an empty object since VAV-1 (B6).

**The temporary calculator-only switch (owner QR-A (a), 2026-11-19 02:57):** the VAV config carries `calculator_only: true`
(`_CALCULATOR_ONLY_CATEGORIES` = {hvac_vav_box}). The Calculator (`calculatorSurface: true`) and the Rate Master tab work; every VAV-filed
BoQ row keeps "coming soon" and `config_is_eligible` keeps VAV rows out of Suggest. **VAV-2b MUST remove the key and the switch** (the VRF-4
pattern: allowlist entry, `_CALCULATOR_ONLY_CATEGORIES`, `_validate_calculator_only`, `isCalculatorOnlyConfig`, the dep and the flag).

**Proofs:** T1 parity 86 / 86 + 5; T10 calculator = sheet 86 / 86 (26 differ only by rounding below a rupee) + the borrowed five exact;
T2 reachability 91 / 91 from the calculator's dropdowns; D2 34,720 + 2,900; Derivation coverage VAV / Sensors 0 / 0 / 0 unreasoned.

**What VAV-2 adds:** the reading rules (CFM band from a range's maximum, the inlet-size table, shape default Rectangular, port charges),
the opt-in pieces N1-N5 (charged-on-its-own-row check, the 2 m integrator cabling, source tags, counts, one add button per extra),
existing-work factors, installation-any-size as a rule, the model guidance, the panel to the mockup, the paid run -- and the switch's removal.

## VAV Box (HVAC v77) - VAV-2a (2026-11-19) - the sheet rules, the quantity per box, the combination warning

Mint `scripts/_instruments/mint_hvac_v77_vav2a.py` (build / load / verify). The key VALUES live in ONE file,
`frontend/src/pages/boq-wizard/rate-helper/__fixtures__/vav2aKeys.json`, read by the mint and by the vav2a* tests. Scope per the owner's
QR-S (a) (2026-11-19 13:31): the airflow band from the CFM, the inlet-size table and the source tags (B1 / B2 / B8) and the product
preview move to the next slice; the owner's QR-B ruling for them (13:31 / 13:48: the user enters EITHER the CFM OR the inlet size, the CFM
wins, the band read-only with its source tag, "only one is required" said in the calculator) is that slice's.

**What v77 adds** (every v76 item and every other config byte-identical; every model request identical; `calculator_only` stays on):
- `list_spec.pricing.own_row_check` (B3 / B4 / QR-C1): every extra a VAV row prices (thermostat, room temperature sensor, BACnet over IP
  controller, DP switch, CO2 sensor, conical piece, transformation piece, duct connection) is checked against the SAME sheet's rows (QR-3a
  (a)). A separate row = the agreed test (QR-4 (a); VAV-D0 D4): its own words name the extra; a line item or a quantity-bearing Preamble;
  not a box row, not work on an existing box, not per metre, a count unit or none, no cable word before the extra's words, no artefact
  words (AHU, plant room, fresh air, FCU, fan, VFD, static pressure, IAQ, VRF, attenuator, plenum, filter ...) in it or its headings, no
  mounting-box words; pieces and duct connection must name VAV. Its quantity >= `vav_own_row_threshold` (0.9) x the VAV rows of the sheet
  that price the same extra -> NOT added + note naming the rows (10, "and N more"); below -> added + "possible double counting - also
  priced in rows ..."; quantities blank or 0 on EITHER side -> the separate row decides, NOT added (owner 01:23). The VAV integrator:
  presence decides (no quantity test) -> the box on the "Integrator Included = No" line + note (owner QR-C1 (a), 13:31).
- `list_spec.pricing.integrator_cabling` (B5): on a sheet with a VAV integrator anywhere (integrator / router / gateway with VAV / BMS /
  BACnet / Modbus / controller / thermostat around it, never a heat-meter / BTU / flow integrator), every box row: a separate cabling row
  (per metre, a cable / wiring word, not "power", not a conduit row; VAV - or "variable air volume" - in its description; in its own notes
  or a heading above it, unless its description names other equipment - 'variable air volume' and the own-notes reading are owner rulings of
  2026-11-19 15:57, "both a") -> nothing added + note; its metres below
  `vav_cabling_length_threshold` (0.7) x `vav_cabling_m_per_box` (2) x the sheet's boxes -> the longer note (price unchanged); none -> the
  `Integrator cabling` SKU (BCS 140 per metre = quoted 196; unchanged since v76) ADDED BY THE HELPER at `vav_cabling_m_per_box` per box,
  its block "added by the helper", removable. Reproduces chat-Claude's v3 workbook on all 84 VAV sheets (53 / 800; 45 / 705 not added;
  8 / 95 get 2 m; 0 below 70%; 6 unchecked; 0 differences).
- `list_spec.pricing.existing_boxes` (B6): a row whose OWN words are dismantling / dismantling and refixing / refixing of an existing box is
  priced as "VAV installation - any size" alone (supply 0, no extras, no cabling), installation x `vav_existing_dismantle` (1.0) /
  `vav_existing_dismantle_refix` (1.5) / `vav_existing_refix_with_dismantling` (0.5, the sheet has a separate dismantling row naming VAV) or
  `vav_existing_refix_alone` (1.5); an input not set -> the row refuses.
- `list_spec.sections[misc|sensors].qty_attr = qty_per_box` (B7): a borrowed item's quantity per box from the row ("two thermostats",
  "on either side"); default 1 marked; the pricer's typed quantity wins. Own extras read it through `qty_attribute_id` since v76.
- `list_spec.pricing.combination_warning` (B9): a priced row whose lines other than the box exceed `vav_combination_warning_share` (0.5) x
  the box's own supply + installation shows "This rate combines the box with {n} extras (Rs {x} of Rs {y}). Review each item before
  using." ({x} = the row rate minus the box rate, {y} = the row rate, on the catalogue lines before any scope pick); panel and calculator.
- 8 Pricing Inputs (above), each read by VAV Box (`extras_input_ids` / `scopeUses`: "used by VAV Box").
- Derivation: a generated line per key and a reason per line; the "That kind's rule for that unit" reason says BCS cost 140 per metre,
  quoted 196 (owner 12:35).

**Never in the calculator** (it has no sheet): B3 / B4 / B5 / B6 run only on a BoQ row (`ctx.noRow !== true` with the page's sheet
lines); B7 needs a model item; B9 shows in both.

**Load-bearing:** the sheet rules settle the MODEL'S ITEMS before pricing (`vavSheetRules`, pricingSheetHelper.ts) -- a dropped extra
leaves only its note; the helper-added cabling item carries `__added_by_helper`. A row naming "VAV box(es)" is a BOX row to the
own-row test (a separate "BACnet controller for the VAV boxes" row is not counted -- blind spot kept from the agreed test;
closed for the BACnet over IP controller by v78's `own_row_check.serves`, VAV-2a2).

**Known caveat (owner 2026-11-19 18:21 "ok b"; FIXED in VAV-2a2 / HVAC v78 - see the next section):** `derivation_reasons` is matched FIRST-MATCH by title
pattern, and VAV-1's "^The misc item section" / "^The sensor section" patterns come before the VAV-2a B7 reason, so lines 9 / 11 of the VAV
Box Derivation ("The misc item / sensor section's quantity per vav item is the count the row names") show the borrowed-section reason. The
coverage check (`derivationCoverage`, UNREASONED) counts a present-but-wrong reason as covered. A later slice: put the new reasons first
and make the coverage check test the right reason.

## VAV Box (HVAC v78) - VAV-2a2 (2026-11-19 / 20) - band from the airflow or the inlet size, the CFM-or-inlet entry, source tags, the controller row, the reasons check

Mint `scripts/_instruments/mint_hvac_v78_vav2a2.py` (build / load / verify). The key VALUES live in ONE file,
`frontend/src/pages/boq-wizard/rate-helper/__fixtures__/vav2a2Keys.json`, read by the mint and by the vav2a2* tests (`withV78Keys`,
`withV78Valve` in `vav2a2.harness.ts` apply it to a scratch copy; idempotent on v78). `calculator_only` stays on (VAV-2b removes it).

**What v78 adds to hvac_vav_box** (every item and every other config byte-identical except the Valve Package strings below; every model
request identical except VAV's own; the eligible set unchanged):
- `list_spec.attribute_definitions` + `airflow_cfm` and `inlet_size` (text), before `cfm_range`; their `panel_controls` (text) and
  `panel_notes` (each says only one of the two is needed).
- `list_spec.pricing.band_from` (B1 / B2 / B3; owner 2026-11-18 22:16 / 22:18 / 22:21 / 23:53, QR-3c (a) 2026-11-19 00:57, 13:31 /
  13:46, QR-E (a) 2026-11-20 00:10): on a "VAV box" item the band (`cfm_range`) is WORKED OUT, never picked and never read from a model
  band answer -- the airflow first (the maximum of a range, a range written from 0 included; a range crossing bands says so; a number with
  no unit is CFM; another airflow unit refuses by name), else the inlet size by the owner's table (`inlet_table`, data: 6 / 8 / 10 / 12 /
  14 / 16 / 24 inch; next size up; mm / 25.4 with a line; a tag number or two sizes is not a size), else not priced ("airflow not stated,
  enter the CFM" on a row; "enter the CFM or the inlet size" in the Calculator). `edge` "lower": 450 CFM is 0-450, 8,000 is 4000-8000;
  above 8,000 CFM / 24 inch -> not priced, "above the largest box on the sheet". CFM wins when both are given (the band says so).
- `list_spec.pricing.source_tags` (B4): `{shape: "from BoQ"}`; the band's own tag comes from `band_from.tags` (from BoQ / from the maximum
  of the range / from the inlet size table / from the CFM you typed / from the inlet size you typed (inlet size table)).
- `list_spec.pricing.defaults.shape` (R4, owner 22:16 "2b"): a row whose reading says shape not stated -> Rectangular, amber, "shape not
  stated - priced as Rectangular". Shape no longer offers "None" (the 12d-2 rule); an untouched Calculator Shape stays blank and withholds
  the price (the Calculator's standing rule; chat-Claude 2026-11-20 01:03, absent_as_none NOT built).
- `list_spec.pricing.own_row_check.serves` (B8; owner 2026-11-19 18:56, QR-C2 (a) 2026-11-20 00:34 / 00:36 / 00:37): `{item_first: true,
  extras: ["BACnet over IP controller"], presence_decides: true}` -- a row whose own DESCRIPTION names the BACnet over IP controller before
  any box words is that controller's own row ("controller for BACNet integration above VAV Boxes with BMS"); presence decides, no quantity
  test (one controller for many VAVs); words only in a row's notes never count (BOQ-26-00185 / 00281 r116). Every other extra keeps the
  90% test; the integrator's own-row decision is as VAV-2a built it (the six Misc-filed integrator rows were ruled YES on 2026-11-20
  14:10 -- owed to VAV-2b, not in v78).
- `derivation_reasons`: the B7 quantity reason moved before VAV-1's borrowed-section reasons AND those two patterns narrowed
  ("^The misc item section(?!'s quantity)", "^The sensor section(?!'s quantity)"), so the two "quantity per vav item is the count the row
  names" lines (v77 lines 9 / 11, v78 lines 10 / 12 -- the shape-default line is new at step 5) show the 22:35 / 22:38 rulings; reasons for
  the band, inlet, no-airflow, typed-entry, shape-default and controller-presence lines; the own-row reason names the B8 ruling.

**Valve Package (R7, QR-V (a) 2026-11-20 00:10):** the two scope supply-row notes lose " (owner VR9)"; the Derivation gains E13
("Thermowell with valve" is priced as the thermowell, its why in the detail). Code: `valveReviewNets` E13 -- a row whose own words are
"thermowell with valve" prices the Misc Test Plug / Thermowell (720 + 100), a sizeless valve folded in, with a note; the pair-rule note
loses "(owner QR-2)". The four stored rows (00140 r562, 00234 r222, 00261 r125, 00273 r222) move from "not priced" to 720 + 100.

**The reasons check (B6, owner 2026-11-19 18:21; rule as reviewed 23:45):** `derivationCoverage(...).wrong` -- a line whose reason is
present but WRONG (ANY other reason matches more of its title than the one shown); `dead` -- a reason no line shows. The latest-asset
guard fails on WRONG for every guarded category and on DEAD for VAV Box; Ducting's 8 dead reasons ([33] [35] [39] [40] [41] [43] [47]
[54], older wordings shadowed by the specific ones) are REPORTED, not failed (its config untouched).

**Load-bearing:** `band_from` is read inside `priceOneItem`'s match loop (the band attribute of a band family) and in `itemFieldDefs`
(the two typed boxes in one either-or group, the band read-only via `bandReadOnly`); `itemBlockView` shows the band's value, tag and line.
A config without the key is unchanged (T3).

**The airflow reader** (`readAirflowCfm`, itemListPricing.ts; final version in K2 12cf88ff9 -- K1 / K1b carry earlier ones): a number
glued to letters, or to letters and a hyphen, is a tag or model number and is dropped (VAV-0, Type-0, VAV-01, T1, VAV-PID-150) unless
the letters are an airflow word (`AIRFLOW_WORDS`: up / upto / to / from / cfm / approx / max / min / of / about / at -- "Upto500",
"From525 to 1000", "CFM-650" read); a range only where written as one, the unit allowed on both numbers ("0 - 650 CFM", "651cfm - 900cfm",
"600 CFM to 1000 CFM"), its 0 the low end; otherwise the largest number left; a lone 0 is no airflow; l/s, CMH, m3/h refuse as another
unit. "Upto 500 CFM max (min 50 CFM)" reads 500 alone (the min is the box's turn-down, not a range; chat-Claude 2026-11-20 14:01).
Corpus proof on 957 box rows: no band, high or priced change vs K1.

**Owed to VAV-2b (owner rulings 2026-11-20, NOT in v78):** QR-A2 (a) a lower limit only ("Above 3200 CFM", "3700 CFM above") -> the
next band up with a note "BoQ gives only a lower limit" (5 rows; v78 prices the band of the stated figure); the six Misc-filed integrator
rows count as integrator rows; the per-sheet BACnet rule (controllers = VAVs on the sheet / 32 rounded up, the total shared over every box,
replacing the per-box controller); the DDC panel rule (VAVs / 200 rounded up; BACnet x controllers + Duct Static Pressure Sensor 7,650 x
sensors + 25,000 per panel; install 5,000 per panel; markups 0.4 / 0.6; shared over every box); the Duct Static Pressure Sensor (7,650 +
500) one per 30 boxes.

**Known caveats:** the 7-inch line names only the size used ("Band from the inlet size table: 8 inch -> 450-800 CFM"), and the mm
conversion line runs into the table line with no separator (both as designed and pinned; cosmetic). The replay harness records no scope
note, so a scope-note wording change is invisible to it (the VR9 strip was shown in the cert instead).

## VAV Box (HVAC v79) - VAV-2b1 (2026-11-20) - the shared items per sheet (BACnet controller, DP sensor, DDC panel), the shared-item block, the quantity-0 own rows, a lower airflow limit, integrator rows filed Misc

Mint `scripts/_instruments/mint_hvac_v79_vav2b1.py` (build / load / verify). The key VALUES and the five new items live in ONE file,
`frontend/src/pages/boq-wizard/rate-helper/__fixtures__/vav2b1Keys.json`, read by the mint and by the vav2b1* tests (`withV79Keys`,
`withV79Items` in `vav2b1Keys.harness.ts` apply it to a scratch copy; idempotent on v79). `calculator_only` stays on (VAV-2b2 removes it).
Code: `vavSheetShares.ts` (pure: the decision, the sums, the edits), `pricingSheetHelper.ts` (`vavSheetSharesOf`, `withdrawnItemsOf`,
`offeredFamilies`, the quantity-0 branch of `vavSheetRules`), `SharedItemBlock.tsx` (the blocks + `ReviewBlock`).

**What v79 adds** (every v78 item and every other config byte-identical; every model request identical, VAV's included; the eligible
set unchanged):
- Items: "DDC Panel/ Controller" (VAV Box sheet, BCS 25,000 + 5,000, 0.4 / 0.6 -> 35,000 + 8,000; owner 15:23 / 15:24); "Duct Static
  Pressure Sensor - Greystone/Honeywell" (Sensors row 11, BCS 7,650 + 500, 0.4 / 0.8 -> 10,710 + 900; it was not an item before; read
  directly by the shares, so the Sensors config is unchanged); Pricing Inputs "VAV - VAVs per BACnet controller" 32, "... per DP
  sensor" 30, "... per DDC panel" 200 (15:23 "yes"). The Differential Pressure Switch stays an item.
- `list_spec.pricing.sheet_shares` (R1 / R3 / R5 - R8 / R10): per SHEET -
  - the VAVs = the quantities of its VAV-filed box rows (box family "VAV box": VAV and CAV boxes for new supply incl. a "scope not
    clear" row; NOT installation-only, existing-box work or other items - N1 - N3, owner 19:48 "agre on N1.N2 and N3"); a blank / 0
    row counts 0 and the share's note says how many; every box row blank / 0 -> nothing added + the rate-only note (QR-N (b), owner
    19:46);
  - the trigger is the SHEET, not the row: a mention in the payload of ANY VAV row of the sheet (its row text, headings and notes)
    fires the share for the whole sheet, on every box (14:23 "5. allbxes getshare also"; 14:25 "i meant payload for any VAV mentions
    Bacnet... generally there will no  be rows which have bacvknet and rows which do not have Bacnet");
  - no minimum number of VAVs (15:02 "option a"): a sheet with one box (BOQ-26-00087 r18) carries the whole panel on that box; the
    combination warning flags it;
  - the first match (R7, 15:20): a DDC controller / panel part of the box or its controller (`ddc_inclusive`, or `ddc` = without
    "inclusive" -> its note, 14:42 / 14:45) -> the DDC panel share; else BACnet -> the BACnet controller share; else a plain
    controller for the VAVs -> the BACnet share + the "check" note (15:16 / 15:19); else a controller by others -> nothing, noted;
    the DP sensor share for any DP mention unless DDC (R8, 14:35 - 14:39). The reading is three attributes on the row's box item
    (`controller_mention`, `controller_by_others`, `dp_sensor_mention`), answered by the model from VAV-2b2. The DDC rule (14:30): "if
    a VAV payload mentions price is inclusive of DDC controllor/Panel and there is nor seprate row for the DDCpanel in the sheet then
    we nee dto include the price of the DDC controolor in the row";
  - what does NOT count as a mention (the owner's markings of 14:56 on 12 rows, one per sheet; 15:05 "option c / 1 yes 2 yes"):
    "DDC panel and controllor are interchaebale" (14:48); a DDC counts when the text makes it part of the VAV box or its controller -
    "Included" on wording 1 "Independent DDC VAV Controller ..." (BOQ-26-00047 r4, 00117 r315, 00149 r462, 00164 r26) and wording 3
    "consisting of / complete with ... DDC controller" (00020 r438, 00087 r18, 00245 r145, 00285 r21, 00394 r38); NOT a line about
    makes - wording 2 "All VAV controllers, DDC controllers ... shall be of single OEM" (00188 r5, 00393 r6): "It has Bacnet
    controllors included.but not DDC" (the BACnet share instead); NOT another equipment's DDC - the AHU's (00049 r158): "No t
    included". 15:05 "2 yes": the same test for BACnet - 00049's only BACnet mention is the AHU's, so no BACnet share there;
  - only a controller FOR THE VAVs (15:36 "bacnet controolors hosuld be added only whenthe reference of the controllor is for
    controlling the VAVs"; 15:40 "yes" to the three worked rows): BOQ-26-00148 r160 ("required controllers for controlling all the
    VAVs ... main controller") and 00169 r351 ("shall communicate through a network controller to a PC/Laptop") GET the share;
    00125 r202 ("Centralised Controller for VFD operation & BMS connectivity") does NOT - the controller is the VFD's - with a note;
  - the sums (14:18 / 14:31 / 14:39 / 15:23): count = VAVs / the Pricing Input, rounded up; BACnet / DP = count x the SKU's quoted
    supply and install (ROUNDUP(BCS x (1 + markup))); DDC panel = (panels x 25,000 + controllers x 33,000 + sensors x 7,650) BCS
    x (1 + the panel's supply markup), install panels x 5,000 x (1 + 0.6); per box = total / VAVs, supply and install each rounded to
    the rupee (P1 f; e.g. 80 VAVs BACnet 1,733 + 120; DP 402 + 34; DDC 2,572 + 100); DDC replaces the BACnet and DP shares
    (14:30 "if we are including th eprice of DDC, thenwe dont add bacnet or DP sensor price seprately also. else it will bedouble
    counting"; 14:39 "we dont count it twice");
  - separate rows (`separate.extras`, the product's `vavSeparateRow` on own_row_check's word tables, item named first): the BACnet
    controller row; a "controller for the VAVs" row (own words say it controls the VAVs - 20:54 "option a", BOQ-26-00098 r70); an
    integrator / router row is NOT the controller's row (19:46 "integrator row does not count for controller it counts only for
    integrator"; 19:50 "a": a row that is both by its own words - "Network controller or Router", BOQ-26-00033 r90 / 00440 r92 - is
    an integrator / router row only, the BACnet share still added) unless its own words say it controls the VAVs (20:20 "option b",
    BOQ-26-00188 r20 / 00393 r21); the DDC panel row; the DP / duct static pressure sensor row whatever it serves (QR-D3 (a); not an
    air-flow monitoring station or a gauge). A separate row WITH a quantity -> nothing added, the note names it (presence decides, no
    quantity test); a separate row with quantity 0 / blank on a sheet with VAV quantities -> NOT charged separately, the share is
    added with the quantity-0 note (20:56 "butthe quantity fo rthe master controller is zero, then we should price it with the Vav
    rows"; 21:05 "a, yes").
- `list_spec.pricing.withdrawn_families` (R2 / R8): "BACnet over IP controller", "Differential Pressure Switch" - no list offers them
  per box; a model item of either is dropped with a line. A hand-entered one would still price (no screen offers it: a blind spot).
- `own_row_check.serves.also` ["VAV integrator"] (R13): the item-first test for the integrator too - catches exactly the six
  Misc-filed integrator rows VAV-2a missed (their descriptions name the VAV boxes after the integrator).
- `own_row_check.zero_rows` / `integrator_cabling.zero_rows` (rule 4; owner 21:05 "same shold apply to all extras", 21:47 "a",
  23:30 "option a for boq 140"): an extra's own row with quantity 0 / blank on a sheet whose VAV rows carry a quantity is not charged
  separately - the per-box extra stays with the quantity-0 line; the integrator row with quantity 0 leaves the box on "Integrator
  Yes" (BOQ-26-00140 r289); the integrator cabling is added when EVERY cabling row is 0 / blank metres. VAV rows blank / 0 unchanged.
- `band_from.lower_limit` (R12, 14:10 "1a"): "Above 3200 CFM" -> 3200-4000, "3700 CFM above" -> 4000-8000, with the line and the tag
  "BoQ gives only a lower limit"; a range is never read so.
- `combination_warning.heading` "Review before using" (R11, 18:06; screen 7): the warning as the bordered amber block above the row
  total; a share counts as an extra; the 0.5 stays until the owner re-sets it after the preview.
- `derivation_reasons`: line 19's reason replaced by the per-sheet first match (R7); new reasons for every new line, each with the
  owner's words (lesson: each new line shows its OWN reason - pinned).

**The Calculator** (B5, screen 7, 18:39 / 18:41 / 18:44): three add buttons; a block per share - "Number of VAVs on the sheet" (EMPTY
in the Calculator, pre-filled from the sheet on a BoQ row), "VAVs per ..." (the Pricing Input), the count (worked out; a count changed
by hand is kept, "changed by you"), every box with its revert; the sum line; "Or type the amount" -> "Amount typed by you"; tags
"added by the helper" / "added by you"; the edits under the override key `__shares__`. The Calculator and the BoQ row price a share
through the same `sheetSharesView` (parity tested).

**Load-bearing:** the shares join the row total BEFORE the combination warning (`computeItemList`); the decision runs only on a BoQ
box row (`vavSheetSharesOf` returns null on the calculator, a non-box row, or without the key); a config without the keys prices as
v78 (T3, tested on fixtures and in the preview's `no_shares` / `no_zero` variants).

**Owed to VAV-2b2:** the model's three reading attributes and the guidance; the row panel layout; removing `calculator_only`; the
paid run; re-setting the 50% after the owner reads this slice's preview.

## VAV Box (HVAC v80) - VAV-2b1 K2 (2026-11-21) - the full-rate add, shares only on box rows, the Lot guard

Mint `scripts/_instruments/mint_hvac_v80_vav2b1.py` (= v79 + only this; v79 as loaded 23:48:53 is never re-minted - two files never share a
number). Keys in ONE file `__fixtures__/vav2b1KeysV80.json` (`withV80Keys` / `withV80Sensors`). No item changes (853).
- Owner 01:07 / 01:09 "yes for both" / 01:15 / 01:21 "b" + "per unit rate" + "2 yes" / 01:31 / 01:32 + 01:36 "A" / 01:39:
  - "Add VAV item" = the 6 own families (no plain per-box BACnet controller) + two FULL-RATE entries, "BACnet over IP controller (full
    rate)" and "DDC Panel/ Controller (full rate)": each inserts the WHOLE (per-unit) mode of its share block (`sheet_shares.whole`) - the
    same parts and figures, never divided over the boxes; BACnet: VAVs / 32 up controllers x (46,200 + 3,200), 1 controller while no VAVs
    are typed; DDC: panel x 1 (fixed) + controllers VAVs / 32 up + sensors VAVs / 30 up, cost x (1 + the panel's supply markup), install =
    the panel's 5,000 x 1.6 (80 VAVs = 2,13,730 per panel). On a BoQ row the VAVs are pre-filled = the sheet's counted VAVs / the row's
    quantity, rounded up (blank / 0 / 1 -> the sheet's), with its line; the row's quantity enters only that pre-fill (the BoQ multiplies).
    Every step shows in plain words with the real numbers (01:39).
  - "Add sensor" = CO2 Sensor + the Duct Static Pressure Sensor (`user_addable`: a withdrawn family a list still offers; a plain item, typed
    quantity, borrowed live from the Sensors sheet; v80 adds its family to hvac_sensors).
  - The helper adds none of them (a model-read one is still dropped with its line); the Differential Pressure Switch is offered nowhere.
  - A share and the full-rate block / item of the same item may sit together: both in the total, the review block counts both, a line under
    the full-rate one ("... is also on this row. Check that ... is not counted twice.").
  - Shares only on rows that price VAV boxes (01:16): a row priced per lot (`lot_units`) carries no helper share (`vavSheetOf`; found by
    the 01:02 check on BOQ-26-00171 r153); the share buttons stay on any VAV-filed row ("b"); a share the USER adds on a row that is not a
    counted box carries `sheet_shares.lines.not_box_row`.
  - The DDC panel's own row: an enclosure / cabinet / box / plug top / socket FOR a DDC controller is not it (not_words; own rows 5 -> 2).
- (c2) a family in `user_addable` is never asked of the model (extraction.build_items_spec leaves it out of a borrowed section's offered list):
  every model request byte-identical v79 -> v80 except hvac_sensors' own (never sent: borrow-only, not eligible).
- Load-bearing: `vavSheetOf` returns null without `sheet_shares` (every other category untouched - vav2b1SharedFileGate + the replay);
  a row with no item line is priced by its full-rate blocks alone only when `sheet_shares.whole` exists (in this slice: the Calculator only -
  VAV BoQ rows stay "coming soon", and the separate controller rows are filed Misc / Sensors / Panels).
- K2b (the cert's wording findings): a borrowed section's "kinds offered" lists what its add list offers (a withdrawn, non-user-addable
  family left out); the block line names the add buttons in the screen's order; the withdrawn line names the user-addable item; a
  full-rate block says "per unit" ("Or type the amount (per unit)") and shows no "VAVs per panel" box for the fixed panel.
- The Duct Static Pressure Sensor's rate has no Rate Master page (Sensors is borrow-only); it shows read-only in the Calculator's working
  lines of the sensor item; no screen to change it was found (searched: the Rate Master category list, the Calculator).
- Blind spots for VAV-2b2 / VAV-3: a non-box row whose words are misspelt ("exixting") and whose unit is a VAV unit could still be read as a
  new box (r153 is caught by its Lot unit only); a per-box controller / DP switch state built in code still prices (no screen makes it).

## VAV Box (HVAC v81) - VAV-2b2 (2026-11-21) - VAV rows live on BoQs, the model's reading, rows filed Misc / Sensors, the 21 Nov screen items

v81 = v80 + ONLY: the Pricing Input "VAV - combination warning share" 0.5 -> 0.25 (owner 2026-11-21 10:25 "2 lower it to 25%") and the
hvac_vav_box keys below; `calculator_only` gone (owner 2026-11-19 02:55 "optiom a": "removed in VAV-2b"). No item added or deleted.
Keys file: frontend/src/pages/boq-wizard/rate-helper/__fixtures__/vav2b2Keys.json (mint_hvac_v81_vav2b2.py and vav2b2Keys.harness.ts).

### Load-bearing rules (each with the owner's words)
- THE MODEL READS, per VAV box row (list_spec.attribute_definitions): `controller_mention` (ddc_inclusive / ddc / bacnet / controller /
  none), `controller_by_others`, `dp_sensor_mention` - the reading `sheet_shares.reading` names. Only a controller FOR CONTROLLING THE
  VAVs counts (2026-11-20 15:36 "bacnet controolors hosuld be added only whenthe reference of the controllor is for controlling the
  VAVs"); "DDC panel and controllor are interchaebale" (14:48); another equipment's DDC / BACnet and a makes line do not count (15:05
  "1 yes"); "by the BMS vendor / by others" adds nothing (15:19 "2 ok"); "i meant payload for any VAV mentions Bacnet" (14:25); "thi sis
  true for all Dp sensor mention in VAV" (14:37). "Suitable for duct connections" is not a duct connection (2026-11-19 19:06 "9a").
  The user-only items stay out of the request (c2). Every other category's request is byte-identical v80 -> v81 (the mint's stub proof).
- ROWS FILED MISC / SENSORS (`list_spec.pricing.claims_filed`, VAV Box ONLY by the validator; an EXCEPTION to "the user's category
  decides", block 83): owner 12:33 "for VAV we borrow items from sensor and misc, so VAV helper should run over those categories also.
  any other category if we need we will build as exceptions."; 12:34 "agree on all 3" - only on a sheet with VAV rows, only a row
  naming a VAV item, the row stays filed and carries the note (12:36 "a"): "This row is filed under Misc. It is priced here because it
  matches a VAV item (BACnet controller). The classification may be wrong." No toggle. Recognised ON THE SERVER
  (services/boq_rate_master/vav_claims.py, the Python twin of the client's own-row tests - pinned by vav2b2ClaimsParity.test.ts and
  test_vav2b2_keys on 815 real rows); the run's result row carries `claimed_from` / `claimed_item` / `claimed_kind` and the panel
  (vavClaims.ts) prices it by the VAV config. Kinds: DDC panel row / BACnet controller row (the full-rate block the helper adds, per
  unit; VAVs pre-filled = the sheet's VAVs / the row's quantity, 0 / blank = the sheet's - 13:40 QR-K1 "a"), DP sensor row (the Duct
  Static Pressure Sensor, a plain item - 01:21 "2 yes"), integrator row (the "VAV Integrator" line; also a row whose description names
  a VAV integrator / router - 13:40 B1 "a"), existing-box row (installation 2,400 x factor), installation of VAV units (2,400 per unit
  + "Check if additional cost needs to be added for control cabling." - 13:40 B2 "a"), conical / transformation piece. Untouched (13:40
  B3 "a"): LAN-connectivity rows. Touch-screen and master controller rows ARE claimed (K1b "A", owner 13:59 "A :price touch
  screen controlor or master controlor as DDC panel. give appropriate notes"; 14:46): the full-rate DDC block, the note "Priced as a DDC
  panel. The BoQ calls this a <touch screen controller / master controller>. Check before using.", and the row counts as the sheet's
  controller AND DDC panel row. Measured on the 84 sheets before "A": 99 rows claimed (Misc 14 BACnet + 1 DDC + 21 integrator + 8
  integrator by name + 10 existing + 5 installation; Sensors 39 DP + 1 installation). A claimed row still counts for the sheet as the item's own row (unchanged code path).
- AN ADAPTOR IS NOT A CONTROLLER (13:40 "4 a"): a row naming an adaptor / adapter is not the BACnet controller's own row unless its own
  words say it controls the VAVs (BOQ-26-00020 r194; 0 figures and 0 notes move - measured).
- THE WARNING (R8 / R9): 25%; the "Review before using" block names each extra with its amount, then "Extras total Rs X of Rs Y.
  Review each item before using." (10:52 "the warning should name the xtras included for more clarity insteda of just giving the
  count"; 10:54 "a").
- POSSIBLE DOUBLE COUNTING (R10, 10:44 / 10:45 "1 yes 2 ok"; 13:59 "B: option B"): an amber block above the row total when a BACnet /
  DP block (share, full rate or the plain item) sits beside a DDC block, and when a DDC share sits beside a full-rate DDC panel; it
  replaces the small lines of the blocks it names. Widened at 14:46 ("go with your recommendations for all cases"): a BACnet share +
  a full-rate BACnet block, and a DP share + a Duct Static Pressure Sensor, show the same block.
- THE ADD LISTS (R11 - R14): ONE "Add other item" on VAV screens holding the Misc and Sensors entries (10:40 "can we combine addmisc
  and add sensor into one group...the user does not need to know where it is coming from."; 10:41 "1a 2a"); "Thermostat with CO2
  sensor" adds both items in one click, each removable (10:40 "2 a"); their items are headed "Other item" (the word is the session's;
  10:50 "2 ok"); "Integrator cabling" listed "per VAV" (10:38 / 10:40 "1 ok"). Ducting and Valve Package keep "Add misc item".
- WORDINGS (R7 / R15): "cost" for "BCS" in the DDC share lines, "Number of VAVs" in the Calculator (on a BoQ row it stays "on the
  sheet"), "for N panels" when the panels count is not 1 (10:25 "1b").
- The DP sensor's rate is the Sensors item "Duct Static Pressure Sensor" on the Rate Master (Sensors & Controls tab); VAV reads it live.
- THE CONTROLLER'S OWN ROW ("2a", owner 15:28 / ANSWER 13): a DDC panel row with a quantity above 0, whatever it is filed under, counts as
  the sheet's controller row (quantity 0 / blank does not); the touch-screen / master controller rows count the same way ("A").
- THE "NOT ADDED" SENTENCE PER TEST (`sheet_shares.not_added_by`, owner 15:56 "1a 2a 3b" as ANSWER 16; 15:31 "notes should be explnatory
  ... so that user canunderstand why vabcnet is not being added"): a BACnet controller row -> "<share> not added: row <n> prices the BACnet
  controller for this sheet's VAVs. Add it here only if that row does not cover these boxes."; a DDC panel / touch / master row priced by
  this helper -> "... row <n> is priced as a DDC panel, and that price already includes the BACnet controllers for this sheet's VAVs. Add the
  share only if the controllers are not part of that panel."; a DDC panel row this helper does not price -> "... row <n> is a DDC panel row,
  and a DDC panel includes the BACnet controllers ... This helper does not price that row. ..."; every other row the general sentence with
  its count words ("row <n> prices it" / "rows <a>, <b> price it ... those rows do not"). Code: vavNotAdded.ts.
- THE TEMPORARY TEST-RUN LINE (UI CHANGE CONTROL item 13, owner 15:56 "3b"): stubRunMark.ts - a Suggestion Run whose run_id starts
  "STUB-VAV-2b2-" shows, on hvac_vav_box rows only, the amber line "These answers were written by hand for a test, not read by the model."
  The run id rides in RateHelperRowContext.runId (SheetPricingPage suggestRun.runId). VAV-3 REMOVES it, with a test.
- Open for VAV-3 / the owner (the VAV-2b2 report, "Cert findings"): line 44's list names two items twice; the warning input's Unit text
  "(0.5 = 50%)"; line 35's "no VAVs typed: one controller" vs the empty full-rate block withholding its price; the added cabling item's
  "none found" line vs the sheet note naming a 0 m row; a duct static pressure row for the AHU / VFD counts as the VAVs' DP sensor row
  (QUESTION: as built it switches the DP share off, e.g. BOQ-26-00355 r41); an item's own supply shown under "Installation only" (display
  only).

## HVAC v82 - VAV-2c1 (2026-11-22) - the words a pricer reads, the Scope box, the Pricing Input texts

v82 = v81 + ONLY texts and display keys (no rate, markup, item or rule): the edits of ONE file,
frontend/src/pages/boq-wizard/rate-helper/__fixtures__/vav2c1Edits.json (read by mint_hvac_v82_vav2c1.py and by vav2c1Edits.harness.ts).
Every category's model request is byte-identical v81 -> v82 (test_vav2c1_keys test_03; the mint's own proof).

### Load-bearing rules (each with the owner's words)
- NO INTERNAL LABEL ON A PRICER'S SCREEN, EVERY HVAC CATEGORY (R3; owner 2026-11-22 10:49 "a and also check for similar instances across
  other HVAC categories and remove if found"; how far, 13:03 "a"): no ANSWER / QR / Q number, "chat-Claude", slice name, ruling code or config
  key in a rules-page line, a row note or message, or a working line. His own words and dates stay ("(owner DR8, 2026-11-13 21:03)" ->
  "(owner, 2026-11-13 21:03)"). The label kinds are scripts/pricer_text_labels.json; scripts/pricer_texts.py (asset texts) and
  frontend/src/pages/pricing/rate-master/pricerCodeTexts.harness.ts (screen code) walk every text with them, and BOTH GUARDS read what is drawn:
  test_vav2c1_keys test_04 (v81 red, v82 green) and vav2c1CodeLabels.test.ts (code strings + every HVAC rules page as rendered). A NEW
  pricer-facing text with a label fails them. The PURE pricer's stored sentences may keep a tag only where `plainPricerText`
  (plainEnglish.ts) drops it when the sentence is drawn (12e-3b) - the guard proves the strip. AI reading guidance and texts on no screen
  keep their labels (they are part of the model request). Electrical is its own slice (owner 13:05).
- A PRICING INPUT'S TEXT FOLLOWS ITS LIVE VALUE, HVAC-WIDE (R6; owner 2026-11-21 23:22 "the users xan edit the 0.25 number in future from
  the frontend or uploading new pricing input sheet. so the text should get automatically updated of the inlut changes. and this shoud be
  for all pricing inlut sheets"): the stored unit / remarks say what the number is and what it does - no value, no date, no example figure
  (test_08 reads all 78). The plain reading ("25%", "x 0.5 = half") is worked out on screen from the current value (`live_reading: true` on
  the hvac_pricing_inputs config; helperWording.pricingInputReading; QR-V 20:13 "a"): the Ducting uplift and coverage-threshold lines too.
  Electrical's inputs are unchanged (no key).
- THE SCOPE BOX AND THE WORKING LINES (R5; owner 10:58 / 11:00 "option a" / 11:02 "yes for both"; mockup approved QR-M "a"; QR-SC all four
  categories): `scope.lines_follow: {word}` under a category's scope block makes every item's lines follow the chosen scope - the side out
  of scope reads 0 with the word ("not in scope") - and the lines still add up to the row total, which NEVER moves with the key (the key is
  display only; T2 pins it over every priced kind: VAV Box 7, Ducting 4, Valve Package 13, VRF 18 x 3 scopes). Code: scopeLines.ts,
  ScopeBox.tsx (first in the card; Calculator starts on Supply + installation). The default is always Supply + installation unless the
  category's own rules say otherwise (the check of 20:08: VAV 183 / 2, Ducting 1,507 / 1, Valve Package 1,489 / 4, VRF 1,482 / 40).
- THE COUNT WORDS (R2; owner 10:48 "optoin a and also fix the msg and note whihc call its a share"): a full-rate block is an "item", a
  share block a "share"; a full-rate block with its count empty prices NOTHING (VAV and the BACnet full rate, QR-C "a"): `labels
  .need_vavs_whole`; the rules page line reads "no VAVs typed: nothing is priced".
- HEADINGS (R4; owner 10:51 "all a"): on a row claimed from Misc / Sensors the item reads "Item 1 - matched by the helper"; on a separate
  controller / DDC row "VAVs served by one unit" (`labels.vavs_per_unit`).
- THE SIX SENTENCES and the three wordings (R1 / R7): own_row_check.lines not_added / rate_only (+ rate_only_some, double_count_unread:
  N1 - N3 "a") / attr_changed / double_count, lot_units.bar, scope.panel_pick.note; the cabling item line says what the note beside it says;
  the Pricing Input "VAV - refixing when dismantling is priced separately" (renamed; same item, same value).
- THE OLDER "LIVE / NEWEST == AN OLDER FILE" TESTS read v82's texts UNDONE: `undoVav2c1` (vav2c1Edits.harness.ts) and
  `services/boq_rate_master/vav2c1_undo_support.py` (`as_v81` / `item_as_v81` / `asset_as_v81`), both driven by vav2c1Edits.json alone and
  REFUSING any config that holds neither v81's nor v82's texts (planted-change proofs: vav2c1V82.test.ts, test_vav2c1_keys test_11 / 12). A
  NEXT mint that changes one of these texts must update the edits file or drop the undo from the tests that read it. test_vav2c1_keys
  test_13: no product module imports the undo support.
- A test harness never holds an AI key (scripts/_instruments/no_key.py; R13): `no_key()` makes every copy of get_boq_ai_api_key raise.
- Tests: vav2c1Scope / vav2c1Texts / vav2c1Derivation / vav2c1V82 / vav2c1CodeLabels / vav2c1ScopeBox.dom, test_vav2c1_keys.

## HVAC v83 - VAV-2c2 (2026-11-24) - the scope rule for VAV Box, a note for every case, the wording clean-ups

v83 = v82 + ONLY the edits of ONE file, frontend/src/pages/boq-wizard/rate-helper/__fixtures__/vav2c2Edits.json (read by
mint_hvac_v83_vav2c2.py, vav2c2.harness.ts and test_vav2c2_keys): PART 1 = R3 texts (52), PART 2 = VAV Box's `scope.rule`, note H, and the two
point-4 reading fields (3). No item changes (853 byte-identical). Every category's model request is byte-identical v82 -> v83 EXCEPT
hvac_vav_box, which moves ONLY by its two reading fields (test_vav2c2_keys test_03; the mint's own proof).

### Load-bearing rules (each with the owner's words)
- THE SCOPE RULE, RULED FOR EVERY CATEGORY, BUILT FOR VAV BOX (owner 2026-11-23 13:52: "all rows are by default supply + installation. if there
  are matching pairs for supply and install , or one install row covering several supply only rows, thenthey canbe separate. also install
  only is evene rarer mostly occuring only when the boq clearly mentions installing existing material, or removal and refixing kind or
  clearly mentions supply is insomeone else's scope ... supply without installtion can occur for things whic hdont really need installtion";
  13:56 "in vcase of doubt supply + install is the default"; 2026-11-22 20:08 "default is always supply + install and supply only and install
  only are based on positive identification"). A category takes it by declaring `pricing.scope.rule` (frontend scopeRule.ts, PURE; wired in
  pricingSheetHelper `compute` -> `scopeRuleForRow`; `withScopeCore` reads `ctx.scopeRule` in place of the model's scope answer, on a BoQ row
  with its sheet only - never the Calculator, never a scope the user picked). Order: (1) work on an existing box (the existing-box rule's own
  kinds) / supply by others / the row's own "installation only" -> Installation only, note F; (2) THE SPLIT: an installation row (any category)
  whose own words START with installation work, name VAV / CAV (or its nearest heading does), start with no supply word and are not work on an
  existing item, on the SAME sheet as the box rows (VAV Box rows that are not installation / existing rows) -> SURE when its quantity >= the
  own-row threshold (Pricing Input `vav_own_row_threshold`, 0.9) x the box rows' quantity: box rows Supply only (D), the installation row
  Installation only (E); IN DOUBT (below it, or a blank / 0 quantity): box rows Supply + installation (the owner's doubt note, or C), the
  installation row Installation only (the owner's in-doubt note, or E) - owner 2026-11-24 00:18 "keep the VAV box row supply + install and the
  the intsall row install only", 00:20 "a" (all four doubt sheets); (3) the model says the item needs no installing, with a reason -> Supply
  only, G (QR-ASK (a), 00:25: "supply only can also be for attic ctock mentoipned explicitly"); (4) the row's own "supply only" is NOT read from
  words -> Supply + installation with its note (QR-WORDS (a), 00:23 "a with appropriate notes in both cases"); (5) the default Supply +
  installation, note A where the row's own words say "supply of", B where they start with installation, none on a plain row (13:57 "give
  appropriate notes and disclaimrs for each case"). "Removal" counts only beside "existing" or "refix" (owner (g) 00:55).
- THE INSTALLATION ROW CARRIES EVERY COMPONENT THE BOX ROWS GIVE UP (owner 2026-11-24 01:22 "the installation row should have also got the
  bacnet share. all components price move together for 239"; 01:23 "yes to both"): it prices the box item as `install_family` ("VAV
  installation - any size"), the covered box row's extras, and its shared items at the sheet's own per-box figures (the VAVs counted as
  before), all under Installation only - on a SURE sheet the sheet total does not move (BOQ-26-00239: 14 box rows -52,496, r193 +52,496); on a
  DOUBT sheet the installation row is priced with the same per-unit components and the box rows keep theirs (the double-count note says so).
  Every component follows the row's scope, shares included (00:37 "b. every component for a row behaves similarly in scope").
- THE NOTES ARE CONFIG TEXTS (`rule.notes`: A, B, C, C_qty, D, E, E_qty, F + F_said, G, words_supply_only), every number live from the sheet;
  C_qty and E_qty are the owner's exact words (00:31 - 00:32). Note H is the scope's `panel_pick.note` without "{because}": "Scope changed by
  you. The helper had chosen {helper}." then what the chosen scope does.
- "BoQ SAYS" ONLY WHERE THE HELPER READ THE BoQ (R3 a, owner 2026-11-23 13:46 "a"): a scope the user picked, or the Calculator's, takes the
  scope's `chosen_lines` texts (VAV Box, Ducting, Valve Package, VRF). Validator: config_validation `chosen_lines` / `rule`, each refused by name.
- THE WORDING CLEAN-UPS (R3; the list chat-Claude accepted under the owner's 13:46 word, VAV-2c2_Cleanups.tsv): no mockup screen number,
  feature-standard number or option letter quoted as the owner's words on an HVAC rules page (his words and dates stay); bare times dated from
  the record (Ducting r1 / r7 / r10 / r55) or dropped (VRF's two supply-row notes); no colon left dangling when no working line follows; a
  working line says its side once ("supply: supply:" was on 2,143 stored rows); the Calculator's VAV count line without "on the sheet";
  "the 'Scope of this rate' box" on the rules pages; on an HVAC rules page a line with no ruling shows no "-- why: reason not recorded"
  clause (owner 2026-11-24 00:18 "ok to remove", replacing ADP-4a D1 for these lines; the reason field keeps it for the coverage guard).
- THE REPLAY HAS NO SHEET (found 2026-11-24): scripts/_instruments/ac7v2_harness.ts passes no sheetLines / rowQuantities / sheetCategories,
  so no sheet rule (existing boxes, own rows, shares, the split) is in it. A sheet-aware replay of the stored VAV sheets (the page's own
  buildRowContext, the run id) is what proves a sheet rule (VAV-2c2 scratch: vav_sheet_replay.ts).

## HVAC v84 + v85 + v86 + v87 - VAV-2c3 (2026-11-24) - the small wordings, the paid reading of every VAV row, VAV Box's ruled defaults, the row's own words

v84 = v83 + ONLY the 6 edits of frontend/src/pages/boq-wizard/rate-helper/__fixtures__/vav2c3Edits.json; v85 = v84 + ONLY the 3 edits of
__fixtures__/vav2c3bEdits.json (mint scripts mint_hvac_v84_vav2c3.py / mint_hvac_v85_vav2c3.py, candidate path required). No item changes in
either; every model request and every group context byte-identical v83 -> v84 -> v85 (the mints' own proofs; test_vav2c3_keys /
test_vav2c3b_keys).

### Load-bearing rules (each with the owner's words)
- VAV BOX PRICES FROM THE MODEL'S ANSWER COMBINED WITH THE RULED DEFAULTS, as every other category does (owner 2026-11-24 16:52: "if payload
  does not me tion integrator - we use integrator = No, if it mentions Inetgrator but there is also a seprate row for integrator then we us
  eNo optio nd price the integrator on its row, if there is no seprate row inthe second case we use th eintegraot = Yes option"; 16:58 "the
  ricing logic should combine model outputs and our rules / logic given as it is doing for every other catgeory"; 17:00 "not only fills but
  also interprest the model result"). In the DefaultSpec pattern (`list_spec.pricing.defaults`, itemListPricing.ts: an answer of "None" reads
  as the ruled value, MARKED as a default with its note; `absent_as_none` reads a left-out answer the same way): integrator_included -> "No"
  (a stated "Yes" stays "Yes"; the existing own-row check moves it to "No" when the sheet has a separate integrator row); vav_type ->
  "Nothing specific mentioned" (2026-11-18 23:53 point 10), for the VAV box and the VAV Integrator; shape -> Rectangular, also when the reply
  leaves it out (2026-11-18 22:16 ruling B). A refusal stays only where a ruling says the row is not priced: no unit, a Lot unit, no airflow
  and no size, above the largest box, no SKU (an item the VAV sheet does not have), nothing read. A field a default fills shows the amber
  "default" badge with its note, no '*' needed marker and no "None" choice (the 12d-2 rule). Found on the paid reading: without these
  defaults 929 of 1,083 rows refused ("could not tell integrator included" on 893 of 950 boxes) - the hand-written test answers had put "No"
  where the BoQ said nothing.
- THE RULES PAGE DESCRIBES THE SCOPE RULE AS BUILT (owner 2026-11-24 10:36 "1 fix in next slice"): the VAV Box scope line is a CODE string
  (frontend/src/pages/pricing/rate-master/itemListRuleOrder.ts) chosen by `pricing.scope.rule`: the owner's words with their dates, no
  option letters, codes or bare times; the reason appended from derivation_reasons carries a date, not a bare time (v84). A scope without
  a rule keeps the older line.
- THE CALCULATOR'S SUPPLY ONLY IS SAID ONCE, by the Scope box line (`scope.calculator_scope_box_only`, VAV Box only; chat-Claude's call under
  the owner's 2026-11-23 13:46 word). The user-pick note on Ducting / Valve Package / VRF reads as VAV Box's ("Scope changed by you. The
  helper had chosen {helper}."). An INSTALLATION row words the box-row notes it carries for itself (`scope.rule.install_row_texts`,
  scopeRule.installRowSpec: the blank box rows note, the integrator cabling "not added" line, the share block's "per VAV installed") -
  texts only.
- THE TEMPORARY TEST-RUN LINE IS GONE (owner 2026-11-21 15:56 "3b"): stubRunMark.ts and the panel's amber box removed; the paid run's runs
  superseded the 11 hand-written runs (never deleted).
- WHERE THE VAV VALUE LISTS COME FROM (owner 2026-11-24 18:42; read-only check on scratch copies): the matcher, the helper panel's and the
  Calculator's drop-downs are DERIVED from the catalogue rows (an added / removed SKU is followed without an edit); the MODEL REQUEST takes
  each question's values from the config (extraction.build_items_spec) - a catalogue value change needs a config edit too (open finding).


### v86 - FIX-2 (owner 2026-11-24 19:53 / 20:00 / 20:06 "lets proceed"; ANSWER 19)
v86 = v85 + ONLY the 14 edits of __fixtures__/vav2c3cEdits.json (mint_hvac_v86_vav2c3.py). No item changes; ONLY hvac_vav_box's config; the
DECLARED model-request change is VAV Box's alone (the reading guidance; every other category's request and group context byte-identical).
- THE ROW'S OWN WORDS SET AN ANSWER THE MODEL LEFT UNSTATED - word checks IN CODE on the stored payload, never a new reading (`pricing.chain_values`,
  itemListPricing.applyChainValues, run on the model's items BEFORE the VAV sheet rules; the field shows the value priced with the rule's line; a
  pricer's pick always wins). The chain = the row, each heading above it and each heading's note rows - NEVER the sheet-wide notes.
  A1 (19:53 "A1 ... fix"): a router or integrator named -> Integrator Included = Yes; a separate integrator row on the sheet still turns it to No
  (the own-row check reads the answer after it). A2 (19:53 "A2 fix"; NARROWED in v87, ANSWER 21 / 22): ROUND / OVAL / CIRCULAR naming the box
  -> the round box (Oval line), over a stated Rectangular too - but not where the same chain also says rectangular (D-1: there the word names
  the inlet or damper of a rectangular box). 'DIA' / diameter / the diameter sign give an inlet or sensor size, never the shape (v86 took
  them; corrected as v87 = v86 + 3 edits, __fixtures__/vav2c3dEdits.json, a new version - never a second v86). B2-1 (20:00 "map it
  to thermostat..and mention in note properly"): a Misc item whose own words name a direct-output temperature sensor -> the Digital Thermostat,
  not where the row already prices one (D-2).
- EVERY RULED DEFAULT SAYS SO ON ITS FIELD (D1, 19:53 "fix"): `defaults.<attr>.note` in the field's note box ("... (assumed).").
- A NO-UNIT VAV ROW IS PRICED PER NOS WITH A STRONG WARNING (B2-3, 20:00 "price it by number and mention it clearly in notes. the notes should be
  a stronger warning"): `blank_unit_refuses` off + `pricing.blank_unit_bar` (orange bar); its delegated sections price in the same unit.
- NOTE B FROM AN INSTALLATION HEADING (E, 19:53 "fix anyway"): `scope.rule.install_heading_not` - the nearest heading starts with installation work
  (ITC / "Installation of") and no supply word is in the heading or the row -> Supply + installation with note B.
- A "CONTROLLER FOR BACNET INTEGRATION ABOVE VAV BOXES" ROW (B2-2, 20:00 "2. ok, but the AI should also read it correctly"): with NO VAV count
  on the sheet, one controller per unit (`sheet_shares.whole[].fixed_when`); with a VAV count the controller formula decides as before.
- B1 (19:53 "our standard treatment is that thw whole box will refuse and the note will mention which component needs to be added by user, the
  other components will show their price"): already the behaviour - no change.
- THE DERIVATION TAB states each new rule (itemListRuleOrder 13m: one line per chain_values rule, one for the no-unit bar), each with its reason.

## HVAC v88 - VAV-FIX (2026-11-25) - the final fix slice of the VAV Box build: the Calculator starts blank, one note, one warning, no internal label

v88 = v87 + ONLY the 5 edits of frontend/src/pages/boq-wizard/rate-helper/__fixtures__/vavfixEdits.json, all on VAV Box (mint script
mint_hvac_v88_vavfix.py, candidate path required). No item changes; every model request and every group context byte-identical v87 -> v88
(the mint's own proof; test_vavfix_keys test_03). The code is K1 / K1b / K1c (pricingSheetHelper.ts, itemListPricing.ts, rateHelperTypes.ts,
PricingCalculator.tsx).

### Load-bearing rules (each with the owner's words)
- THE VAV BOX CALCULATOR STARTS BLANK (owner 2026-11-20 17:53 "a"; re-confirmed 2026-11-25 00:37 "My recommendation: put it back to blank in
  the final fix slice. - agree and review accepted"): every field of a VAV item starts blank, carries its "*", no "default" tag, no "assumed"
  note, and a blank withholds the price; "shape not stated -> Rectangular (assumed)" applies to BoQ rows only. Built as
  `defaults.<attr>.boq_rows_only: true` (shape / integrator_included / vav_type; config_validation accepts it only beside absent_as_none: true)
  read by itemListPricing.boqRowsOnlyDefaultsOff: in the Calculator the default's `absent_as_none` is not read. THE CALCULATOR IS DECIDED BY AN
  EXPLICIT FLAG, NEVER BY THE UNIT (chat-Claude, ANSWER 6 / 7, 2026-11-25 02:18 / 02:30): `RateHelperRowContext.calculator`, set only by
  `calculatorCtx` (PricingCalculator.tsx) and carried by the contexts the helper derives from it; a BoQ row with no unit (unit "") or with no
  unit key keeps its ruled defaults (33 / 34 VAV BoQ rows have no unit). ADP / VRF / Valve Package Calculators still pre-fill their own ruled
  defaults (`absent_as_none`) - a finding for the owner, not changed (QR-C1).
- ONE NOTE PER DEFAULTED FIELD (chat-Claude's call under the owner's 2026-11-23 13:46 word "fors cosmetic note changes you can take the
  decision. hese are trivial"): a default whose own `note` (v86 D1; VAV Box's three only) is the field's blue box shows no amber rule line, and
  its copy in the item's working is not restated either (K1c: withoutRestatements counts a default stated by its note as on screen). Every other
  default keeps its amber line (its only note: VRF's "no brand stated - priced as Blue Star", ADP, Valve Package, Insulation).
- ONE WARNING ON A NO-UNIT ROW (same word; the owner's 2026-11-24 20:00 ruling "[no unit] price it by number and mention it clearly in notes.
  the notes should be a stronegr warning" stands): the orange bar keeps its title ("Warning: no unit on this row", drawn in capitals) and ONE
  sentence (v88 `blank_unit_bar.line`: "The BoQ gives no unit for this row. It is priced per number (Nos). Check the unit before using this
  rate."); the "No unit on the BoQ row -> priced per Nos, the catalogue's unit for this item" line is not drawn where the bar shows.
- NO INTERNAL LABEL ON THE RULES PAGE (owner 2026-11-22 10:49 "a and also check for similar instances across other HVAC categories and remove
  if found"; 13:03 "a"): rules page line 52 (`derivation_reasons[50].why`) without "(chat-Claude's correction 21:52, ANSWER 21)". R4's program
  (scripts/pricer_texts.py walk / where + R4's patterns: chat-Claude, ANSWER, QR-, FIX-, slice ids, bare times without a date, D-1 .. D-4) on
  v88: 0 of 3,602 pricer-facing HVAC texts; a Pricing Input / field id inside a working line is drawn as its name (37 such texts, VAV-2c1's
  rule); the AI's reading guidance and the category notes are left alone.
- A REFUSED VAV BOX SHOWS THE RULED DEFAULTS (chat-Claude's call inside the owner's 2026-11-24 16:52 / 16:58 rulings, "the ricing logic should
  combine model outputs and our rules / logic given as it is doing for every other catgeory"): an item of a band family (`band_from`) refusing
  at the needs loop (above the largest box, no airflow) carries the defaults it read as `defaulted` beside `heldDefaults`, so Type /
  Integrator show the ruled value with its note; the row stays refused with its own reason; a valid airflow then prices with no other pick.
- A HELPER-ADDED ITEM IS NOT "AS WRITTEN (BoQ)" (same word): an item the helper adds by its own rule (the integrator cabling,
  HELPER_ADDED_ATTR - the one producer) shows no read-only "as written (BoQ)" line; an item the model read keeps it.
- THE PRE-DEPLOY FULL RUN of the VAV Box build (owner 2026-11-19 17:36 "full suite test runs we will do in the final fix slice"; Test Plan
  R2) on 1b5e1e35d with v88 live: Python 149 / 149 BoQ modules OK (148 through scripts/run_tests_parallel.py: 4,406 tests; test_rate_master
  by its 72 classes 609 + TestRateMaster in its 5 saved groups 167); vitest boq-wizard unit 179 / 179 files (7,014 tests), DOM 12 / 12 (82),
  pricing unit 46 / 46 (1,911), DOM 5 / 5 (48); tsc FULL 0 new (1,185); oxlint on the BoQ folders 0 / 0. The repo-wide CI lint (yarn lint)
  reports 3 errors in ProjectPayments files no BoQ slice touched (from 2026-11-17 commits before 01c16f0e8) - to clear with the develop side.
  These logs are the deploy pre-pack's "before" (BoQ main lane\VAV-FIX\logs\2026-11-25_VAV-FIX_*_full*.log).

## BCS cost rules (Electrical v73) - BCS-2 (2026-11-22 / 23) - as built

The COST side of the Electrical rate file, owner R1 - R4 (2026-11-21 / 22). No BoQ price calculation, existing item or price moved
(`test_electrical_v73_bcs.py` pins every v72 BoQ pipeline byte-equal). The cost pipelines are complete; they are still NOT surfaced
on a BoQ row, in the helper panel or in the calculator.

### The rules (each with the Pricing Input it reads; nothing is typed)
- DEFAULT: where no cost is stated, cost = BoQ supply / (1 + supply margin). The margin is READ through the category's
  `bcs_default_margin` (12 categories), never typed: `supply_markup` of `tray_supply`, `conduit`, `switchgear`, `earthing_supply`,
  `indsock` (socket) / `switchgear` (paired MCB), `jb_supply`, `lms_supply`, `swsock`, `cable_arm` / `cable_unarm` by Insulation, `lug`,
  `gland`; `ratio` of `misc_supply` and `popup_supply` (margin = 1 / ratio - 1).
- A STATED COST MUST AGREE with that default. Rounding on the BoQ side, rounding on the cost side and a declared wastage count as
  agreeing (`bcsAgrees`: A equal, B rounding, C wastage, D disagrees, E nothing stated - used by the tests, not by a mint). The v73
  mint's guard compared price and cost with every markup zeroed and every round-up stripped, allowing 0.01; since v74 the mint's EXACT
  guard compares each generated cost with the stored one (the BCS-2b section below).
- CABLE (`cable_bcs`): the cable as before (list less the `cable_arm` / `cable_unarm` discount, plus that input's `wastage`, rounded up
  to the rupee, x runs) PLUS the conduit at cost when Conduit included is Yes: list x (1 - `conduit` discount), one conduit per row, no
  wastage, not rounded. It fits an unstocked conduit size exactly as `cable_boq` does.
- POP-UP BOX (`popup_bcs`): the box at the `popup_supply` / `popup_install` ratio PLUS its modules when Includes modules is Yes: the
  list prices the price adds x (1 - `swsock` discount), not rounded. The modules add nothing to the cost's install.
- JUNCTION BOX (`jb_bcs`, new): list x (1 - `jb_discount`), not rounded.
- INDUSTRIAL SOCKET (`indsock_bcs`, new): socket list x (1 - `indsock` discount) plus the paired MCB list x (1 - `switchgear` discount);
  an interlocked socket already holds its MCB, so it adds none.
- A COST REFUSES WHERE THE PRICE REFUSES, NEVER 0: `db_buildup_bcs` and `swsock_bcs` declare the price side's `none_refusal` sentence.
  `pw_bcs` declares none because the price side has none: both stop at the same step ("wire1 ... missing") with the same words, and a
  fully blank row never reaches the sum (owner answer 7, "a").
- THE RS 42 (`elec_bcs_install_per_sqft`, "Electrical installation cost per sq ft (BCS)", `rates: {amount: 42.0}`, Rs per sq ft): named
  in `summary_inputs` of `electrical_pricing_inputs`, read by the BoQ summary only. Rate Master shows it as used by "BoQ summary"; its
  impact panel (`summary_only`) says the BoQ rate is not impacted. Slice 5 reads the `amount` field.

### Load-bearing
- `bcs_default_margin` and `summary_inputs` are validated keys (`_validate_bcs_keys`, `bcs_problems` in `config_validation.py`): a number
  in a margin, an unknown field, or an input that is not active is refused by name, so a margin can only be read from a live input.
- `bcsCost.ts` (`defaultBcsSupply`, `bcsAgrees`, `resolveBcsMargin`) holds the default and the agreement for the tests (bcsCost.test.ts,
  electricalBcs.harness.ts); NO product code calls it yet (slice 3 decides its use); never copy the arithmetic.
- No cost output name may collide with a price output name (`test_electrical_v73_bcs.py`).
- `_without_bcs2` (`test_rate_master.py`) takes away EXACTLY v73's declared changes, each matched by fingerprint and each step at most
  once, and runs FIRST in a chain; a second pass would take an undeclared copy of a declared step. `test_bn_01` - `test_bn_03` hold it.
- The 15 point-wiring worked-example answers were corrected for two production price-list updates (v41 cable prices, v43 switch and
  socket prices).

### Known gaps
- The Rate Master shows no whole row's cost: the calculator and the Derivation tab carry no cost figure, and the Pricing Input impact
  panel works its "SKU rate (BCS)" out from the input's own fields, not from these pipelines.
- `misc_bcs`'s explain text said "25% markup assumed" beside the 0.8 ratio input - replaced in v74 by the live ratio wording (BCS-2b).
- The tracked replay reads raw items, so the LMS two-brand rows replay as no match.

## BCS supply cost generated from the price (Electrical v74) - BCS-2b (2026-11-24) - as built

The owner's direction (R1, 2026-11-23 01:35): "the BCS part should get worked out from the same code which works out the BoQ price, just
leaving the final supply markup increases, and adding exceptions like wastage where applicable"; for SUPPLY only (R2, 01:38:
"for installation we follow the rules we have specified"); one calculation, generated when the rate file is made (R3, 2026-11-24 00:36,
"1b"). v74 = v73 with the 13 supply cost pipelines REPLACED, under the same ids, by what
`nirmaan_stack/services/boq_rate_master/bcs_derive.py` generates from each category's price pipeline. Every price pipeline, item,
Pricing Input, worked example and every other key is byte-equal to v73; every cost figure is v73's, bit for bit.

### How a supply cost is made now
- THE GENERAL RULE: every supply markup the category's `bcs_default_margin` names is left out of the price pipeline - each
  `<x>_from_ctx` reading that input's `supply_markup` becomes `<x>: 0` (the factor 1 + markup becomes 1 + 0); the markup's own
  `rate_ref` is then read by nothing and goes. Every item read, discount read, catalogue fit and refusal of the price stays.
- THE EXCEPTIONS TABLE (`bcs_derive.PAIRS`, one entry per supply cost; each exception by kind and the input it reads):
  - wastage - point wiring (`cable_unarm`) and wiring & cabling (`cable_arm`, `cable_unarm`): the wire's markup is replaced by the same
    input's `wastage`, not left out.
  - drop_roundup - cable tray, junction box, lighting, the pop-up modules, and the cable's total: the round-up after the markup goes too.
  - roundup_digits - the cable: its round-up stays where it is but rounds to the rupee (units) instead of to tens.
  - drop_stage_round - industrial sockets: the socket's and the paired MCB's own per-part round-ups go.
  - ratio - miscellaneous (`misc_supply.ratio`) and the pop-up box (`popup_supply.ratio`): our share of the quote.
  - cost_markup - lighting: the cost-only input `lms_bcs.bcs_markup`, which the price does not read.
  DB & switchgear, switches & sockets and terminations keep their round-up to tens, as their price does.
- A generated pipeline keeps the cost's own output names, drops the price's installation steps, and carries v73's installation
  steps UNCHANGED where the cost has an installation output (`misc_bcs`, `popup_bcs`; R2). `tray_bcs_install` is not generated.
  Every changed explanation line reads as a cost and names the input it reads (no typed figure); a price sentence left in a cost
  step is refused by the generator. Each pipeline's `note` says it is worked out from the price, markup left out.

### Load-bearing
- THE EXACT GUARD (mint_electrical_v74_bcs2b.py `agree`): the generated cost, run by the product's interpreter, must equal the
  previous file's stored cost on every agreement case, worked example and (with `--rows`) priced row - every output, no tolerance,
  refusals alike - or the mint refuses. It replaces BCS-2's neutral guard (markups zeroed, rounding stripped, 0.01 allowed), of which
  nothing remains for these 13 pairs.
- THE DRIFT TEST (`test_bcs_derive.TestDrift`): the newest committed Electrical file's cost pipelines must be exactly what the
  generator makes from that file's own price pipelines. A mint that changes a price step without regenerating its cost fails it.
- A new Electrical mint regenerates the costs with `bcs_derive.apply(prev)`; a new exception is a new entry in `PAIRS`, never a
  hand-written cost step. Every cost pipeline must read the same Pricing Inputs as before (asserted by the mint).
- `_without_bcs2b` (`test_rate_master.py`) puts v74's 13 generated pipelines back to v73's, each matched by fingerprint, first inside
  `_without_bcs2`; the next mint chains its own in front.
- `bcsCost.ts` is NOT called by product code (only bcsCost.test.ts and electricalBcs.harness.ts import it); slice 3 decides its use.

## Electrical v75 - BCS-W (2026-11-25) - plain words on the FORMULA row, the BoQ / BCS sections, live Pricing Input remarks - as built

The owner's words: R1 / R2 (2026-11-24 13:09 - 13:12: internal labels off the Electrical lines, simpler explanations, "make BoQ and
BCS explantion visibly different"), R4 (23:31, section headers, not a tag per line; the mockup approved 23:33), R7 (the standing
rules: no stale figure in an explanation, no internal label on a product screen), Question 1 answers 1a / 2a / 3a / 4a (2026-11-25
00:20). v75 = v74 + ONLY texts (asserted by the mint's `text_only`): every item, rate, step (but its `explain`), Pricing Input
figure, config key and worked example byte-equal; every cost figure v74's (the exact guard, 14,528 cases, 0 differ).

**v75 is the Electrical file main dev and production run after the BCS merge (8b862dbbc; main dev since CU-1, 2026-11-29).** It loads
DIRECTLY over v72: each rate file is a whole Electrical asset, and `load_rate_master(path, replace=True)` checks the file against itself
and the catalogue it leaves standing, never against the live version, so v73 / v74 are history, not steps. The route:
`env/bin/python -I scripts/_instruments/mint_electrical_v75_bcsw.py load --site <site>` (its `agree` is file-only), then `... verify
--site <site>` (live == file).

### What the file carries now
- The FORMULA-row lines: each price step a FORMULA cell shows has its own plain line (`explain`), so the shared stock phrases of
  `rateMasterSpec.columnNote` ("read off ANOTHER catalogue row ...", "scaled") no longer reach an Electrical cell; the wiring gland
  carries a line PER BAND (`bands[i].explain`: "Used when the cable is under 35 sq mm." / "... 35 sq mm or more."). The edits are one
  file, `scripts/_instruments/electrical_v75_bcsw_edits.json` (each entry names the text it replaces), read by
  `mint_electrical_v75_bcsw.py` and `test_electrical_v75_bcsw.py`.
- The cost lines: regenerated by `bcs_derive.py` from v75's price pipelines; its wording table now says each cost line in plain
  words without repeating the price line ("Socket at list less its discount, no markup, not rounded up."). The two installation
  cost steps the generator carries (`popup_bcs`, `misc_bcs`) were reworded in the edits file before generation.
- THE REMARKS ARE TEMPLATES (answer 1a): `{%col}` (the row's value as a %), `{rs:sum}` / `{rs2:sum}` / `{rs10:sum}` (a sum over THE
  ROW'S OWN columns, in whole rupees half up / to the paisa / up to the next 10 where the sentence says so), `{bcs}` (the cost
  sentences start). The example item and its list price stay written; no pricing rule is copied. 36 remarks: the 33 rupee examples,
  the sq-ft (BCS) remark's section mark, and the two "discount is 0%" remarks (R7). The screen code is
  `frontend/src/pages/pricing/rate-master/pricingInputRemarks.ts`. A downloaded Pricing Inputs sheet carries the template text.
- Stale figure found (named, not fixed): the lug remark's "quoted at Rs 60.19" was written at an older markup; today's values give
  Rs 66.64, which the screen now shows.

### Load-bearing
- A remark with a template mark is drawn in sections from the row's current values; a remark without one is drawn as stored (every
  HVAC remark). `test_electrical_v75_bcsw.TestV75LiveRemarks` refuses a typed % or a worked rupee figure outside a mark.
- The Electrical label list `scripts/electrical_text_labels.json` (answer 2a) is read TOGETHER with main's
  `scripts/pricer_text_labels.json` (untouched) by test_electrical_v75_bcsw and bcswTexts.test.ts.
- The FORMULA row's sections are drawn by `rateMasterFormulaSections.columnNoteSections` over `columnNote` (unchanged; the file
  export's twin): price pipelines in the BoQ section, `*_bcs` pipelines in the BCS section, a line in both stays BoQ. The download's
  formula row is unchanged (it still names `thickness_sqmm` for the gland bands: the band lines are screen-only).
- The Derivation tab's Electrical texts are CODE (`itemListRuleOrder.ts`, `DERIVATION_RULINGS`), not the rate file.

## Rate Master column-header tags off the screen - BCS-W2 (2026-11-25) - as built

The owner's words: R1 (2026-11-25 13:08 "can we fix now??", 13:14 "yes we should do it...or remove it if not rquired"); Question 1
answer (16:16 "ok for both"): point 1 (a) REMOVE the five grey words, point 2 (a) the download keeps its words.

- What they were: the derived rate-column kind (`deriveRateColumnLabels`, the twin of `csv_exporter.derive_rate_column_labels`),
  drawn by the Data Viewer as grey text beside a rate column's title: "List price" (13 Electrical columns), "BCS price" (3),
  "BCS price (install)" (3), "BoQ price" (1), "BoQ price (install)" (2); HVAC carried none (`RATE_LABEL_DISCIPLINES`).
- Now: `RateMasterDataViewer.tsx` neither derives nor draws it (the `rateLabelFor` block is gone; the rate header passes no `note`).
  The title and the code name under it are unchanged; no column, filter, search, upload or download changed.
- Readers found before the change: the header only, on screen; the download's header cells (kept); the upload ignores the bracketed
  words; tests. `bcsw2RateMasterTags.dom.test.tsx` pins "no grey word on any Electrical or HVAC header" over the newest files.
