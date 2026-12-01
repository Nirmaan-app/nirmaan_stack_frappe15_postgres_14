# BoQ status

Where BoQ work stands now. Rewrite this file in place; keep it under 200 lines. What was built goes in
the commit message, not here.

## Active work

**The tendering page's two buttons (TB).** The BoQ sheet pricing page gets a floating BoQ summary and a floating
Calculator (look-up only). The rules are in `.claude/context/domain/boq-pricing-editor-frontend.md` § "The tendering
page's floating tools (TB-1)".

- **TB-R0, the recon:** done 2026-11-29 (the owner's answers TBR0-1 .. 7 all (a); the mockup "two buttons on the action row").
- **TB-1, built, awaiting review (not pushed):** the action row reads "Sheet summary" (renamed only), then "BoQ summary" and
  "Calculator" (Admin + Estimates); compact buttons, "Fast render" a switch, Full screen / Lock / Freeze columns / Save now as
  icons with their names on hover - one line at 1366 and 1280 px (normal and Full screen). The BoQ summary window shows the
  hub's block (same controls and save, but no Fold button: the hub keeps it) with the current sheet's line live from the
  page's own reads and the other sheets read on open + Refresh; the Calculator window mounts the Calculator pages' component
  unchanged with a package switch built from `CALCULATOR_WORKBOOKS`. Both open below the action row (the BoQ summary on the
  right, the Calculator at the row's left, lower), move, resize, keep on screen and close by their X / Esc; no package, no
  server change, no new grid prop. The before / after speed check (keyboard moves, typing in a cell, scroll, the search box, a saved rate) shows no change
  with the windows closed or open. Speed-check edits on BOQ-26-00143 "BOQ" rows 169 / 171 / 174 (column J) were typed back
  to their figures; their save trail stays in `BoQ Cell Pricing`.
- **Next:** the deploy (frontend only: the build; no migrate, no rate file, no hooks.py).

**The catalogue-link fix (CAT).** The catalogue decides every list the screens and the AI offer, and
nothing types a catalogue name. The rules are in `.claude/context/domain/boq-rate-master.md` §
Load-bearing invariants, "THE CATALOGUE DECIDES ...".

- **CAT-1 (HVAC v89), built:** the lists rebuilt from the catalogue and merged at both read points; the
  `{{cat:}}` / `{{item:}}` fill; the load gate; the guards (C1, G-PROSE, prompt words, spec_reader, G2);
  On-Off declared; the VAV share parts by item id; the four ruled rules-page lines (ADP x3, Piping x1).
- **CAT-1b (HVAC v90), built:** the HVAC wording converted to placeholders (494 in 228 texts; 15
  whole-value texts and the mixed-case mentions kept as words); the TypeScript fill for the rate-file
  test readers, pinned to the Python fill by a parity test; the replay dump reads the served configs; C1
  in the commit hook. Nothing a pricer sees changes except the four rules-page lines.
- **CAT-M (the merge), built:** origin's develop sync 31d29db45 is merged over CAT-1 + CAT-1b as one
  merge commit (no conflict; our commits keep their hashes), and main dev is migrated for it. The re-test
  set, the replay (0 figure / 0 wording moves) and the 21 AI requests are unchanged on the merged code.
- **Pushed:** CAT-1 + CAT-1b + the merge (owner, 2026-11-26 20:35).
- **CAT-2 (HVAC v91), pushed (on origin since 2026-11-27):** the HVAC values code rules picked from
  typed constants (the Valve Package review-net families, the VRF frame / controller families, the GI
  framework cladding, CPVC / PVC) are `list_spec.code_targets` roles the load gate checks; the code
  reads the roles and the constants are deleted (C1 115 -> 95 entries); the rules page's Paint reads
  `paint_row.family`; the "Change to..." picker offers only families an SKU carries. Nothing a pricer
  sees changes (replay 0 / 0, 21 AI requests byte-identical).
- **CAT-3 (the old CAT-3a + CAT-4; HVAC v92), pushed (owner, 2026-11-28 13:49):** catalogue labels
  made from each row's own values on every read / export / load, and the cable / pole / cloth code lists
  read them (C1 95 -> 78); the Rate Master Add-row lists from the items; `item_notes` (Admin; one field
  + migrate), the Notes and Labels columns, the amber "could not label" chip, the "what stops working"
  list on Deactivate and Edit, the CSV preview list; v92 moves two one-item facts (Automatic Air Vent,
  Pressure Gauge) to item notes. No price, no AI request moves. The deploy note: the migrate, the
  generated type, v92.
- **CAT-3b (Electrical v76; the last build slice), built, awaiting review (not pushed):** the load gate checks every Pricing Input a
  config names (pipeline `rate_ref` steps, BCS margins, the summary input - the 118 rate_ref were checked by nothing before); the
  Electrical wording names catalogue values through placeholders (40 texts); the earthing rules page reads its "Bus bar" target
  from the config's top-level `code_targets` (C1 155 -> 154); the CSV download fills wording too (3 HVAC column notes show words
  again instead of `{{cat:...}}` - the one visible change); the label fixture names v76. No price, request or screen word moves.
  Main dev: Electrical **v76** loaded (HVAC stays v92). The deploy: code, then `mint_electrical_v76_cat3b.py load` + `verify` (no
  migrate, no hooks.py change).
- **Open (CAT3B-16, ruled (a) 2026-11-29):** two earthing rules-page DISPLAY mentions stay typed in `itemListRuleOrder.ts` - the
  material word 'BUS BAR' in the earthing-item sentence (`ea_item`) and "the Bus bar" in the "Supply and install" sentence
  (`ea_totals`); C1 does not count words inside longer strings. The POLE_WORDS-by-label slice reads them from the catalogue.
- **Left:** nothing to build. Moved to later: POLE_WORDS by label; a Rules-page banner for a dangling placeholder (not in the
  approved mockup); the catalogue-words standing lines (Feature Standard / Ways of Working / Checklist A16, next docs round); the
  deploy (after the main-lane slices). Still a candidate: the raw readers (the load validators) filling, so the whole-value texts
  can become references.

**The Suggest run store (SRS).** Every AI Suggest pass keeps, per row it reads, what was sent, what came
back and the final values; Admin only; purged after a year. The rules are in
`.claude/context/domain/boq-rate-master.md` § Load-bearing invariants, "EVERY ROW AN AI SUGGEST PASS READS
IS KEPT ...", and § The Suggest run store.

- **SRS-D0, the design:** accepted 2026-11-27 (the page and the rates later combined into one SRS-2).
- **SRS-1 (store + write + purge), pushed (owner, 2026-11-27 17:15):** three DocTypes (Question, Run
  Record, Row Record) with the Admin-only hooks; the write from the one runner (carried rows untouched,
  never fails a run); the daily one-year purge. Abhishek is told of the hooks.py lines and the new DocTypes
  before the pull request.
- **SRS-2 (the rates + the page + the downloads), built, awaiting review (not pushed):** after every
  Suggest pass that wrote rows, a follow-up job prices them through the server pricing step (the panel's
  own code) and writes priced / not priced / rates not computed; the Admin-only "AI Suggest Records" page
  under Rate Master (filters, a 50-a-page list, the row detail) and its Summary / Full Excel downloads. No
  migrate, no DocType change. The pricing-step bundle must be built on a dev bench by hand (`node
  scripts/build_pricing_step.mjs` from `frontend/`). Nothing on the pricing page changes. Abhishek is told
  of the new page and route, the sidebar line, the rates job and the bundle before the pull request.
- **The BCS supply figure:** filled on `feature/boq-bcs` by BCS-FX (the rates job stores the suggested BCS supply from
  the same server-step call; old records read "not recorded (run before BCS)"); it reaches main with the BCS merge.
- **Left:** a store for historical matching (later, separate).

Before CAT: **DU-3**, the fix slice from the DU-2 review of the Ducting rows (the last `## Slice DU-3`
section of `boq-upload-plan.md`).

**The BCS work is on main (pushed 2026-11-28 23:31, `feature/boq-pricing-helper` = 8b862dbbc, a fast-forward from
`feature/boq-bcs`).** BCS-M1 merged CAT-3 into the BCS branch with two fixes: `item_values` withholds BCS's summary-only Pricing
Input from a no-cost user (`boq-rate-master.md` § Load-bearing invariants), and `catalogueLabels.test.ts` reads its file through
`parseJson` (oxlint). Rules: BCS-FX's (`.claude/context/domain/boq-pricing-editor.md` § "The final fix slice - BCS-FX"; the store:
`boq-rate-master.md` § The Suggest run store).
**CU-1 (main dev catch-up), built:** main dev is on 8b862dbbc, migrated (`BoQ Row Helper Edit`, `BoQ Summary Inputs`, their three
indexes; `BoQ Row BCS Rate` was already there), Electrical **v75** loaded (HVAC stays v92), the pricing bundle rebuilt. Every
stored row's figures replay as before; the panel's working lines on wiring and pop-up box rows now show the parts of a price (BCS-3 /
BCS-W wording), as on dev2. The deploy order: code, `bench migrate`, HVAC v92, Electrical v75 (then v76, CAT-3b), the pricing bundle.
Next: the deploy pre-pack and the runbook for Abhishek. Open: a per-box blank beside a filled box
needs a schema change (owner's call); the Admin reprice of an old Suggest record fills its BCS supply (owner to confirm); a typed
0 beside a box the user then clears goes with it (decided while the owner was away; owner to confirm); point 4's quantity-0 rows
such as BOQ-26-00012 row 48 (N9); a no-cost user may meet the withheld row's values for up to a minute after an Admin
deactivates it (the served cache), and each no-cost Electrical config read re-reads the items. dev2's containers were stopped by
the owner on 2026-11-29 13:22 (CAT-3b's memory line); he restarts them when he chooses.

**Known test flakes under load (each passes alone):** `test_create_from_template`'s clone test (`'lost' != 'failed'`);
`test_site_ai_slots`' two-runs test (`sent_429`); `test_parse_run`'s `test_a_database_error_ends_the_operation_failed` (#1657, the
same `'lost' != 'failed'` shape) - seen once, CU-1, under load with the memory limit waived; watch; `test_suggest_operations`'
late-duplicate test (`'lost' != 'finished'`) and `test_rate_match`'s queued-past-the-stale-window test (`queued` True) - seen once,
CAT-3b, under load with the commit-room line waived (each green alone, CAT-3b logs\m5\py_solo); watch; the vitest `rmAccess1` SWEEP
(60 s). A failure of any of them ALONE is a real failure. Open: background-operation records read as 'lost' under load (the clone,
#1657, the suggest duplicate, the match queue) - four tests now; a later slice investigates the cause.

The session that starts the next slice replaces this section with: the slice's name, what it must
deliver, and what is left.

## Open and owed items

Not yet moved out of the closed record. Find them there with
`grep -n -i -E '^#+ .*(owed|open items|deferred|parked|not built)' frontend/.claude/plans/boq-upload-plan.md`,
and open a GitHub issue for each one that is still open.

## The closed record

`boq-upload-plan.md` holds the design spec and every as-built record up to slice DU-3. It takes no new
text, and `.claude/hooks/guard_claude_md.py` refuses an Edit or Write tool call on it. List its headings with
`grep -n '^#' <file>`, then read one range.
