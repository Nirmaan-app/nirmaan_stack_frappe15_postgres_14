# BoQ — Backend Reference (on-demand)

> **Relocated from root `CLAUDE.md`** in the 2026-06-25 context-hygiene split (it was bloating the
> always-loaded instruction file with per-commit as-built detail). **Load this before working on BoQ
> backend code.** Source of truth for live status = `frontend/.claude/plans/boq-status.md`.
> `frontend/.claude/plans/boq-upload-plan.md` is a closed record (the design spec and the as-built records up to
> slice DU-3): read it by heading, never edit it. Frontend conventions = `boq-frontend.md`. The DOCS-UPDATE rule
> (root `CLAUDE.md` § Session workflow): per-commit detail goes in the commit message, a lasting rule in
> Load-bearing invariants below, **never** into the always-loaded `CLAUDE.md`.

---

## Load-bearing invariants (owner-locked)

_Moved verbatim from root `CLAUDE.md` when it was cut down to material every task needs (CLAUDE.md restructure, pass 2). CLAUDE.md now carries a one-line pointer here._ Classification invariants live in `boq-classification.md`; pricing-editor, revision
carry, classification-freeze and BCS invariants live in `boq-pricing-editor.md`.

### Active BoQ doctypes

**Active BoQ doctypes** (per-doctype detail further down this file):
- `BOQs` — root BoQ doc; `BoQ Sheet Draft` (child) — per-sheet wizard config (`wizard_status`, `sheet_config`); `BoQ General Specs Sheet` / `BoQ Sheet Work Package` — child tables.
- `BoQ Review Row` — transient per-parse review rows (human-edit layer; **-1 sentinel** for no-parent/no-override).
- `BoQ Sheet` — committed, VERSIONED sheet tier (`commit_version`/`is_current`); `BOQ Nodes` (+ `BOQ Node Qty By Area`) — committed node tree, **CAPTURE-ONLY** controllers (no amount/parent-rate recompute).
- `BoQ Committed Sheet Grid` (+ `... Row`) — faithful committed cell grid (all 6 classifications).
- `BoQ Cell Pricing` — per-cell pricing layer; `BoQ Cell Amount Formula` — per-column amount formulas; `BoQ Cell Remark` / `BoQ Cell Color` — annotations; `BoQ Cell Dismissal` — per-row review-flag dismissal; `BoQ Cell Reconciliation Choice` — per-cell formula-vs-document choice; `BoQ Sheet Pricing Lock` — single-editor lock. (No separate audit doctype — audit goes through `Nirmaan Versions`.)

- **A BoQ is created only under the BoQ series lock (#1659, ADR 0048):** BoQ numbers keep their counter
  (`BOQ-.YY.-.#####`, users see them), so every code path that inserts a `BOQs` doc holds
  `services/series_lock.series_lock(boq_series())` around it: the template create request around its shell insert, and
  the upload worker for its whole operation (its Nirmaan Attachments row is named by `hash` since #1719). The
  lock is a session advisory lock taken between two commits, so the holder's transaction starts after the grant; a
  lock inside the transaction does not work. A new path that inserts a BoQ takes it the same way, or it fails (or
  fails another) on the counter when two creations overlap.
- **Committed read indexes (deploy invariant):** the two D3d read indexes -- `BoQ Committed Sheet Grid Row` `parent` and `BoQ Row Category` composite `(boq, sheet_name, committed_version, discipline, is_current)` -- are declared in each controller's `on_doctype_update` and applied to ALREADY-DEPLOYED databases by the patch module `nirmaan_stack.patches.v3_0.add_boq_read_indexes` (it CALLS the hooks -- single source of truth, not a re-inlined `add_index` -- and is idempotent). A plain migrate does NOT fire `on_doctype_update` for a controller-only change, so existing DBs need this patch; `BoQ Category Truth Snapshot`'s index is EXCLUDED (its hook shipped atomically with the new doctype, so a fresh sync always creates it). The `patches.txt` wiring line is added EXTERNALLY by the maintainer -- it is intentionally not part of the patch.

### Parser, review tree and commit

- **BoQ Description role is multi-column:** a sheet may map the `description` role on MULTIPLE columns (it is intentionally NOT in the parser's `_SINGLETON_ROLES`). The classifier JOINS all mapped description columns, in Excel column order, with the separator `" | "`, into the one canonical `description` string the whole pipeline uses, and ALSO records each original column in the per-row `description_parts_raw` list -- an ordered list of `(col_letter, header_label, cell_text)` triples in Excel column order (col_letter is unique so identical headers never collide; original headers preserved; duplicate labels get ` 2`/` 3` suffixes only at RENDER time) -- for faithful display. `header_label` is the real per-column header text, captured at PARSE time from the sheet's `header_row` cells by `orchestrator._enrich_column_headers` into the in-memory `SheetConfig.column_headers` (stored-wins; blank header cell -> the bare column letter; never written back to the stored blob); display reads these labels from the persisted `description_parts_raw` triples. A single-description sheet's joined string stays byte-identical (no separator). Owner-locked; the shared `_description_columns` / `_description_parts` helpers in `services/boq_parser/classifier.py` are the single source of truth.
- **BoQ note parenting is NEAREST-PREAMBLE-OR-LINE-ITEM (EA-6a, owner-locked):** a NOTE attaches to the nearest **preamble OR line item** above it, not the nearest preamble. Selection is a plain three-way nearest-wins over `(_top_non_none(stack), last_line_item_index, level0_ancestor)` — **`level0_ancestor` is a FULL CANDIDATE, never an `else` fallback** (a level-0 section header IS a PREAMBLE, merely absent from the stack; the fallback form mis-attaches to a stale line item preceding the header). **The marker is READ ONLY in the note branch** — the LINE_ITEM branch only records it, so all other parenting/level logic is byte-unchanged. Reset at `SUBTOTAL_MARKER` ONLY (root-preamble / any-preamble resets are provable no-ops). Notes keep `path=None` and carry no level, so the demotion pass is unaffected; `attached_to_index == parent_index` for every note. Flag `hierarchy.NOTE_PARENT_NEAREST_ROW_ENABLED` (default True). Full detail: EA-6a further down this file.
- **Both review-tree parenting PROMPTS are TEST-PINNED (owner-locked):** the load-bearing passages of
  `boq_ai_assist._AI_PASS_PROMPT_TEMPLATE` and `boq_gemini_assist._BOQ_CLASSIFY_PROMPT` are frozen by
  `TestPromptParentingPins` in **both** service test files. **A wording change must UPDATE the pins
  deliberately** — pin first, reword second, so the diff shows exactly what the model was told before and
  after. Both prompts state the parser's real rule (*a note's parent is the nearest preamble or line_item
  above it*) and the identical line-item rule — which (ADR-0008 Amendment A) reads
  *a line_item MAY be the parent of another line_item when the child row is a sub-component or a
  breakdown of it; otherwise a line_item's parent is the preamble heading its section*, replacing the
  retired *only a preamble may parent a line_item*. It tracks the NARROWED finalize gate, which now
  hard-blocks an item only under a note/marker parent. **The sentence is VERBATIM-IDENTICAL on both
  engines and `test_line_item_parent_rule_is_identical_on_both_engines` now enforces that
  mechanically** — the two per-file pins each repeat the literal and cannot see cross-engine drift. Both stay **SILENT on
  note-under-note**: silence is the mechanism, enforced by a NEGATIVE pin on each engine — never add a
  prohibition sentence.
- **Both AI-assist chunkers cut on the EFFECTIVE CLASSIFICATION (EA-6b, owner-locked):** Claude via
  `_is_preamble_payload`, Gemini via the `section_flags` parallel list the API layer resolves
  (`gemini_assist._section_flags`). Gemini previously cut on `preamble_candidate_score > 0` -- a derived
  SIGNAL -- which landed cuts MID-SECTION and stranded notes on most sheets; the classification-based
  rule strands none. **Gemini's WIRE PAYLOAD NEVER carries the parser's verdict**
  (owner ruling: independence = (a), WIRE independence -- the model must never be shown a prior
  classification). The verdict IS now fetched for cutting, so the old structural guarantee (simply not
  fetching it) is gone: **the invariant is enforced by `services/test_boq_gemini_assist.TestWirePayloadPin`,
  which freezes the 11-key payload contract -- a wording change must never make it red.** `chunk_rows`
  with ABSENT `section_flags` degrades to ceiling-only cuts, never back to the score rule.
- **The Claude review pass sends the GUIDED prompt, version `v2` (S1b, ADR-0005 Amendment A, owner-locked):**
  - **Wire row = exactly 7 keys, in this order:** `excel_row`, `classification`, `parent_excel_row`, `sl_no`,
    `description`, `unit`, `has_qty`. **`has_qty` is a yes / no only** (from `qty_total` / `qty_by_area` non-zero);
    no quantity, rate or amount value ever reaches the model. Pinned by `services/test_boq_ai_assist.TestClaudeWirePin`
    (positive and negative) and, on real review rows through the worker's own fetch, by
    `test_ai_assist.test_worker_fetch_builds_the_seven_wire_keys_from_review_rows`.
  - **The template is still EMBEDDED VERBATIM.** Its six row-type definitions and the has_qty / GUIDANCE paragraph are
    pinned by `TestGuidedPromptPins`; the whole rendered prompt is pinned byte-for-byte on BOQ-26-00244 / CCTV by
    `TestGuidedPromptFixture`. **Pin first, reword second, and bump `boq_ai_assist.PROMPT_VERSION`** — the result
    cache is keyed on it (`boq_ai_pass::<version>::<boq>::<sheet>::<last_parsed_at>`), so a result from an older
    prompt is never served.
  - **A GUIDANCE block follows the rows on EVERY call** (`_render_chunk_prompt` is the one definition of the rendered
    prompt): per row, `similar_reviewed_rows` (at most 5) and `candidate_parents`, and nothing else — a stray key in
    the guidance is dropped. The shortlist reads the **PARSER's** row type and parent, never the human / AI layer.
  - **The examples library (`services/boq_ai_guidance.py`) is REBUILT ON DEMAND ONLY — there is NO scheduled job**
    (owner: *"i dsont want any unnecssary jobs in production"*). A Claude run that finds the file missing or older than
    24 h rebuilds it first, under ONE lock; a run that meets a rebuild in progress waits up to 3 minutes. It is one
    file under the site's private folder, **never a Frappe File record** (so it never reaches the cloud bucket). It
    reads the committed grid's sl_no / description / unit / qty columns only.
  - **Exclusions are applied at LOOK-UP, not at build:** the checked BoQ and its revision family (`BOQs.source_boq`,
    read live) and TestProject BoQs. Near-copy tenders under another BoQ number stay in (owner ruling).
  - **A library failure never fails the pass:** it runs with candidate parents and no examples, and says so at
    **ERROR** level — the `boq_ai` logger writes ERROR and above only, so a warning there is silently dropped.
  - **Only Claude's job limit is 1200 s.** Gemini's and the parse job's stay 600 (pinned).
- **The Claude review runs AUTOMATICALLY after a parse, every run is logged, and dead runs are healed (S2, ADR-0032,
  owner-locked):**
  - **`parse_run._run_parse_worker` has exactly ONE seam into the AI side: two calls into
    `api/boq/wizard/ai_run_log.py`** -- `on_parse_start` at the start, `enqueue_after_parse` AFTER the parse commit and
    before the parse returns its result. Pinned by `test_parse_run.TestAutoClaudeCheckSeam`. Neither call can fail a parse.
  - **One Claude job per sheet the parse left at "Parsed"** (upload and revision BoQs), each its own **background
    operation** (kind `boq_ai_check`, `ai_assist.start_check`; #1668): its run record's `job_id` is the operation id,
    the parse's result names it (`checks`), and the hub and review screen follow its status record (the per-sheet
    `boq_ai_status` key, `get_ai_pass_status` and `boq:ai_pass_done` are gone; the review screen finds the caller's
    own live check with `ai_assist.get_check_operation`). The check clears `ai_in_progress` itself (`_end_check`). Never for "Parse failed",
    "Hidden", "Skip", a general-specs sheet or a template BoQ. **Gemini is never run automatically.**
  - **Under a test run the automatic run is OFF** (`ai_run_log._auto_run_allowed`): `frappe.enqueue` is real under
    tests and the site's AI settings are live, so a parse inside a test would otherwise queue a real, paid job. A test of
    the automatic run patches `_auto_run_allowed` AND `frappe.enqueue`.
  - **A run for an older parse writes NOTHING.** The run records the sheet's `last_parsed_at` when queued;
    `_apply_ai_suggestions(..., expected_last_parsed_at=)` raises `RunSuperseded` when it no longer matches, and the run
    is logged "Superseded". That refusal is the only change to the write-back; accept / reject / revert are untouched.
  - **Every run has a `BoQ AI Run Log` record** (auto-after-parse, re-parse, manual, and a manual cache hit as Done with
    `cached` = 1), written only by `ai_run_log.py`. **It never holds the API key:** every failure message goes through
    `boq_ai_assist.scrub_keys` and is capped at 1,000 characters; so does the Error Log text.
  - **The worker rolls back FIRST and writes the Error Log SECOND.** The other order rolls the Error Log entry back with
    everything else, and the failure leaves no trace to link.
  - **Health rule:** a Running run with no heartbeat for 6 minutes, or started more than 22 minutes ago, and a Queued run
    whose job has left the queue, becomes Failed "worker stopped or timed out" and its flag is cleared. Time waiting in
    the queue never fails a run. A stuck Claude or Gemini flag with no live run record and no live queue job is cleared;
    **a flag whose job may be alive is never cleared, and nothing is cleared when the queue cannot be read.**
  - **The health check runs on the status read, a run start, a parse start, and ONE scheduler entry every 5 minutes**
    (`ai_run_log.heal_stale_runs_task`). That entry is the only timed job S2 adds; it makes no AI call and never loads
    the library. **It needs the production scheduler enabled.** In a test, never call `heal_stale_runs()` with no
    arguments -- it heals the site's real runs and clears its real flags.
  - **The Anthropic client is created with `max_retries=0`;** the app's 3 attempts are the only retries, with a heartbeat
    before each. The queue's `JobTimeoutException` is re-raised untouched, never retried.
  - **The examples library file is format 2 and is RELEASED inside `build_guidance`, before the first Claude call.** It
    must return exactly what format 1 returned -- same examples, same order, same scores (proved on all 16,851 F1 rows;
    guarded by `test_boq_ai_guidance.TestCompactLibrary`, which keeps the format-1 code as its reference). Never drop
    duplicate or blank rows from it (owner: option 3 not chosen).
- **Review flags are WORKED OUT, never stored; Claude's sure changes ARE the parsed result (S3, ADR-0033,
  owner-locked):**
  - **The sure-change set is exactly one case:** Claude says `line_item` at **High** confidence and the parsed
    type is `preamble`. `review_flags.apply_sure_changes` then writes `classification = line_item` and keeps the
    parser's own type in the hidden `parser_classification`, which `get_review_rows` DROPS from its reply. No other
    type change and **no parent** is ever applied. Skipped (and so flagged "Check type" instead): a row with a
    standing human / accepted-AI change, a row with a child that is itself a preamble, every row of a Finalized
    sheet. It runs right AFTER `_apply_ai_suggestions` in the same transaction, at both call sites (the worker and
    the cached-result path), so a superseded run re-types nothing.
  - **A flag is never a column.** `review_flags.sheet_flag_state` is THE reader behind the review data
    (`check_flags` per row, `check_summary` per sheet), `get_check_summary` and the finalize block. Do not add a
    stored flag: every write path would then have to keep it up to date, and the owner ruled that no edit path may
    change.
  - **No run-log record for the sheet's CURRENT parse = no flags at all** (`ai_run_log.check_state` ->
    `not_run`): a sheet parsed before S2 behaves exactly as before until it is re-parsed. A failed or unfinished
    check leaves only the unit / quantity rule. Claude's answers count only when a run for this parse is Done --
    which is also what keeps old suggestions from ever becoming flags.
  - **The rules:** "Check type" = Claude's type differs from the parsed type, OR the row has a unit or a non-zero
    quantity and its parsed type is not `line_item`. "Check parent" = Claude's parent differs from the row's
    PARSED parent (also on a surely re-typed row), and the row does not already sit on the parent Claude named.
    Both doubts are measured against the parsed values, so a row that is moved or re-typed stays a flagged row and
    becomes a checked one -- the percentage does not fall as the user works. Reason codes `type_doubt`, `unit_qty_not_item`, `parent_doubt`.
    Never flagged: rows copied unchanged into a revision, de-selected template rows, anything from Gemini.
  - **Read `ai_suggestion_status` before `ai_suggested_parent`.** A row Claude never answered has
    `ai_suggested_parent` = 0 by column default, and row 0 is a real row.
  - **Clearing reads the human layer and the edit history; nothing is written to clear a flag.** A human type
    counts as a type change only when it DIFFERS from the parsed type (the screen's "Change parent" stores the
    row's own type as a human type). A human parent counts as the user's own only when the latest standing parent
    entry in `edit_log` is not a `parent moved:` entry -- a child the re-mapping moved KEEPS its "Check parent".
  - **"Looks OK" is one row per call, and there is no bulk form** (`review_flags.mark_row_looks_ok`; fields
    `ai_flags_ok` / `_by` / `_at`). It is a third mark, separate from `flags_dismissed` and `revision_reviewed`.
    It stops counting when the row's history has a later entry whose reason contains `reverted` -- no revert path
    knows about the mark.
  - **Two history wordings are load-bearing and test-pinned:** `parent moved:` (written by
    `save_review_restructure`) and `reverted` (written by every revert path).
    `test_review_flags.TestHistoryWordingPins` makes the real endpoints write them; change a wording and that
    class must fail first.
  - **Finalize order:** must-fix -> revision rows -> quantities (template BoQs) -> `review_flags.guard_finalize`,
    LAST. It refuses while the check is still running and while any flag is open, and it RAISES (the screen has no
    branch for a new kind of `{ok: false}` reply and would show the must-fix sentence). A sheet with nothing open
    finalizes exactly as before.
  - **The percentage** is rows with any doubt, open or already checked, over NON-BLANK rows (blank = spacer);
    heavy means MORE than 40%.
  - **`revert_to_parser` also returns the children a restructure of that row moved (R20)** -- found from each
    child's own history (`review_flags.plan_child_reverts`), back to the parent it had before the move, in the
    same transaction, stamped `reverted with row N (parent restore)`. A child the user moved again himself is left
    alone. A revert that would put a child back into a loop is refused BEFORE anything is written. Children an
    old AI accept moved keep their snapshot revert. **Off for a template BoQ**: rows are renumbered there, so the
    `row N` in a history entry cannot be trusted.
  - **The review screen reads flags ONLY from `check_flags` / `check_summary` (S4a, ADR-0034).** It holds no
    flag rule: every pill, filter result, count, reason line and the greyed Mark Finalized come from those two
    through `frontend/.../reviewCheckFlags.ts`. A new need of the screen is met by ADDING to what
    `review_flags` sends (`flagged_by_kind` was added that way - the kinds of ALL flagged rows, for the "all
    checked" line, since `by_kind` counts open flags only), never by re-deriving on the client. **No AI or
    Gemini piece is on the review screen**: no run button, no suggestion, no model name (R6, R21). The AI
    answers still travel in the reply; nothing reads them.
  - **The hub reads the same counts (S4b, ADR-0035).** The sheet cards, the footer and the "Parse complete"
    summary read `review_flags.get_check_summary` and nothing else; S4b changed no Python. The check's answers
    in the review reply (`ai_suggested_classification` / `_parent` / `_is_root`) are now read by the screen for
    one purpose only: the "Suggested" mark on a row with an OPEN flag (R31). Keep those three fields in the
    reply, and keep `get_check_summary`'s `heavy`, `flagged_pct`, `non_blank_rows` and `check_running` as they
    are - the banners and the hub depend on them.
  - **A first-click revert races the page's draft lock - fixed in the browser, not here (S4b, R33).**
    `revert_to_parser` takes its own server lock; when the page's `acquire_draft_lock` ran at the same moment,
    the lock-row refresh in `pricing_lock.py` raised under REPEATABLE READ (a 500, no Error Log). The page now
    waits for its lock call before it sends the revert. Do not "fix" it by dropping the server-side lock.
  - **The automatic check picks the parsed sheets by EXACT name (S6 F1, ADR-0036).** `ai_run_log._enqueue_after_parse`
    reads the BoQ's drafts by parent and keeps `parsed_sheets` in Python. A Frappe `["in", [...]]` filter strips
    every value (`frappe/model/db_query.py`), so " Rodent" and "FPS " used to get no run at all (S5 DEF-01; dev2
    had 279 such drafts in 154 BoQs and not one run). Same rule as #152: never pass sheet names through an
    `"in"` filter; `=` is not stripped. The S6 sweep of `api/` and `services/` found no other such filter.
  - **`boq_ai_evaluation_exclude_boqs` is an EVALUATION list, empty in production (S6 F2).** A site-config list of
    BoQ names that `build_guidance` adds to the look-up exclusion (`revision_family | testproject | list`). It
    exists for a clean re-run of test copies whose originals sit in the library: a copy has no `source_boq`, so
    its original is not in its family. Absent or `[]` changes nothing (pinned by a hash test). The library FILE is
    never affected - exclusion happens at look-up only. Empty and remove it after an evaluation.
  - **The review screen may set "Subtotal" (S6 F6, owner V3-2 / Q-d).** `save_review_edit` and
    `save_review_restructure` check `_REVIEW_ASSIGNABLE_CLASSIFICATIONS` (the four types + `subtotal_marker`).
    The shared `_ASSIGNABLE_CLASSIFICATIONS` is unchanged - the template paths import it and still refuse
    subtotal - and `header_repeat` stays parser-only everywhere. The parser is not changed (it still reads a
    "Total" row with a blank amount as note / spacer).
  - **Stored history reasons keep the INTERNAL row index (S6 F13).** "parent moved: row N ..." and "reverted with
    row N (parent restore)" are read back by the revert cascade (`_CHILD_MOVE_RE`, `_CASCADE_REVERT_RE`); the
    screen shows the Excel row at display time. Never rewrite the stored numbers.
  - **"Changed since its last commit" is decided on the client, from two existing times (S6 F12 / Q-f / Q-i):**
    the draft's `last_parsed_at` (written only by the parse) later than the committed sheet's `committed_at`
    (written only by the commit), or never committed. The commit gate, validation and writes are unchanged; a
    sheet un-finalized, edited and re-finalized without a re-parse is NOT detected (accepted gap, Q-f).
  - **S5's DEF-11 was not a defect (S6 F11).** The doctype is `BOQ Upload Review AI Settings` (capital BOQ); a
    wrong-case `frappe.get_single('BoQ Upload ...')` fails on PostgreSQL with a module-import error.
  - **"Looks OK" has an Undo: `review_flags.unmark_row_looks_ok` (S4a).** One row per call, a raw column write,
    no edit history; refused on a Finalized sheet, during a parse and where no tick stands ("Row N has no Looks
    OK to undo."). The whitelist of `review_flags` is pinned to exactly `get_check_summary`,
    `mark_row_looks_ok`, `unmark_row_looks_ok`, each one row per call.
  - **`revert_to_parser` replies with BOTH lists (S4a, R27):** `reverted_children` and
    `children_not_returned` - the children a restructure of the row moved that stay because a later move of the
    child still stands (`review_flags.children_left_behind`, read BEFORE the revert writes). The reply is
    pinned as a whole dict.
  - **A revert re-offers a suggestion only on a row that already carries a status (S4a, R23).**
    `ai_suggested_parent` / `gemini_suggested_parent` are 0 by column default and row 0 is a real row, so
    "parent >= 0" alone marked a never-answered row Pending - a stray Gemini block, and on the Claude side a
    false "Check parent". Both tests in `revert_to_parser` require `*_suggestion_status` first.
  - **The parser's "needs-review" warning is silent on a row Claude re-typed (S4a, R24):**
    `_compute_advisory_flags` skips it when `parser_classification` is set and differs from
    `classification`. Its only reason (`priced_preamble_with_children`) is about the PARSER's type. Every
    other warning rule is unchanged; `get_structural_breaks` fetches `parser_classification` through
    `_ADVISORY_EXTRA_FIELDS` so both readers agree.
  - **Run-log records are kept 6 months**, pruned at most once a day by the EXISTING 5-minute task
    (`ai_run_log.prune_old_runs`). No scheduler entry was added. Under a test run a prune with no BoQ deletes
    nothing. An expiring cache key is read with `expires=True`: a plain read is answered from the process's own
    copy of an earlier read.
- **A doctype's index on PostgreSQL: flag every indexed column, and name the index yourself (found in S2).** Frappe names a
  field-level index after the field alone and index names are unique per schema, so `search_index` on `boq` / `status`
  usually creates nothing; and when a table is ALTERED, a column that is indexed but un-flagged makes Frappe run
  `DROP INDEX IF EXISTS "<fieldname>"` with no table name -- which drops ANOTHER table's index. `BoQ AI Run Log` keeps
  the flag on both indexed columns and creates `boq_ai_run_log_boq` / `boq_ai_run_log_status` in `on_doctype_update`;
  its doctype test fails if a column is ever indexed without the flag.
- **The pricing payload re-derives attached notes from the committed tree (F1-a, owner 2026-10-22, O1 / V2):**
  `context_builder.build_sheet_context` adds `derived_attached_notes` to every row and every `ancestors` entry -- the
  commit's own `_derive_attached_notes` (imported lazily, never re-implemented) over the nodes it already loads, with the
  stand-in adapter `_commit_note_text` ("(untitled)" / a node's own code read as "", what the commit saw) -- plus a wrapper
  `attached_notes_drift` list. **Readers:** `extraction._attached_of` -> `_ai_item` (self + ancestors, EA-7 tiers unchanged),
  `row_own_text_fragments`, and through the payload `point_type_of`; the Suggest run (`run_extraction`) calls
  `_log_attached_notes_drift_for` right after its population read and logs one `boq_rate_extraction` line per stale sheet
  (`assemble_population` keeps its exact two-argument call: test doubles stand in for it). **NOT readers:** the classifier (rules feed, voter, `_notes_text`,
  `anc_attached_notes`) keeps the saved `attached_notes` (O1); every pre-existing key is byte-identical (proven over all 899
  committed sheets). A dict without the key (a hand-built test row) falls back to the saved copy. Detail and the blind spot:
  `boq-rate-master.md` § F-1.
- **Committed `attached_notes` is DERIVED, not carried (EA-6a slice 2, owner-locked):** at commit,
  `commit_pipeline._derive_attached_notes` rebuilds every node's `attached_notes` from the EFFECTIVE
  tree (effective parent + effective classification, row_index order -- order is load-bearing,
  `hierarchy._notes_text` pipe-joins it). **The `BoQ Review Row` copy is DISPLAY-TIER only**; a
  disagreement emits ONE `frappe.logger("boq_commit")` warning and **NEVER fails the commit**. This is
  what makes the forward-only policy safe -- a historical sheet SELF-HEALS on re-commit, so there is no
  backfill. The review tier is kept in step at the ONE chokepoint `_apply_and_save_row_edit`, which
  fires on a `human_parent` move of a note **AND** on a `human_classification` transition INTO or OUT OF
  "note" (a re-label); a classification change touching "note" on neither side rebuilds nothing. **The
  rebuild keys on the EFFECTIVE PARENT, never `attached_to_index`** -- that field's 0 means "not
  attached", so keying on it silently dropped the text of every note parented to `row_index` 0; the
  sentinel ambiguity is now confined to the pointer field and can never reach the text or the AI
  engines. The C4 reconciliation asserts the DERIVED value **at its call site only** -- the shared
  `_jsn` helper still guards `append_notes_raw` / `edit_log` / `description_parts_raw` and must not be
  touched. `BUG_24_NOTE_PARENT_INDEX_ENABLED` is **RETIRED** (slice 1 made one `target` drive pointer,
  parent and notes-key, so setting it False would MANUFACTURE a divergence). **An item MAY be the
  parent of another item** (owner ruling, REVERSING the prior "cannot"): review has always
  let a human pick that parenting and the gate then refused it, with no way forward. Structural error
  #8 now fires ONLY for an item under a note / subtotal marker / repeated header. The rule has exactly
  TWO enforcement sites and they share ONE predicate, `commit_validation.line_item_parent_ok` -- the
  previewable validator and the durable `BOQ Nodes` controller backstop; relaxing either alone lets
  review finalize a sheet the commit then rejects. **Warning #16 widened to Line Item in the SAME
  change and must stay:** `pricingRollup` sums a node's own amount PLUS its descendants', so a priced
  parent item double-counts -- advisory only, it never blocks.

### Clean-up invariants (CU-A, 2026-10-18)

- **Index manifest (a new `search_index` field needs a manifest entry):** every index nirmaan needs is
  listed in `services/index_manifest.INDEXES` under its own table-unique name (`<Table_Slug>_<cols>_idx`,
  the doctype's case KEPT, a stable 8-char hash past 63 chars), and `ensure_indexes()` (hooks
  `after_migrate`) creates any missing one after every migrate and never drops anything. Frappe 15 on
  Postgres names a `search_index` index after the bare fieldname, schema-wide, and its model sync later
  issues a table-less `DROP INDEX IF EXISTS "<field>"`; the named twin survives that. A new
  `search_index` field, or a new `add_index` / `add_unique` call in a doctype controller, without a manifest
  entry fails `test_index_manifest`. Never lowercase the slug: Frappe's "is this column indexed" test is a
  case-sensitive LIKE over the whole index definition, and lowercase table words (`color`, `config`) match
  unindexed fields and queue new bare drops. No doctype JSON is changed for index work.
- **BoQ delete cascade (owner "children only"):** `integrations/controllers/boqs.after_delete` removes the
  drafts' `BoQ Sheet Work Package` grandchildren on every BOQs delete and, on a FORCED delete, each linked
  `BoQ Sheet`'s work packages and each linked `BoQ Committed Sheet Grid`'s rows. It never deletes the Sheet /
  Grid / Review Row / BOQ Nodes documents. `after_delete`, never `on_trash`: `delete_doc` runs `on_trash`
  before its link check and never says whether it was forced, so an unforced delete of a linked BoQ must
  stay refused with nothing removed (pinned). A forced delete still leaves every document with a `boq` link
  (Sheet + its row, Grid, Review Rows, Nodes + qty-by-area, cell pricing / colour / remark / formula /
  dismissal / reconciliation, locks, BCS rates, row categories, truth snapshots, suggestion runs / events,
  AI run logs) for the orphan report.
- **Orphans: report, then delete the approved counts:** `services/orphans.report()` counts, from live meta,
  BoQ child rows whose parent is gone, documents whose `boq` names a missing BOQs, and every row below them.
  `delete(confirm_counts=...)` deletes only when a fresh scan equals the counts the owner approved, label for
  label, else nothing. Provenance links (`source_boq`, `carried_from_boq`) are info only. It is a function,
  not a patch; production runs `report()` first. Tests pass `scope=` so they never touch real orphans.
- **Stale suggestion runs:** `tasks/suggest_run_healer` (cron every 5 min) marks a `running` BoQ Rate
  Suggestion Run `failed`, reason "stale - worker gone", only when no suggest job for it is queued / started /
  deferred on any queue, matched by `run_id` AND by `(boq, sheet_name)` (a resume runs under a new job id),
  and `modified` is older than 2 h. It never touches another status, `active`, the rows or `modified`.
- **Dev-only off-switches:** site config `disable_push` (the one `messaging.send`, in
  `pr_notifications.send_firebase_notification`) and `disable_cloud_upload` (a File `before_insert` drops
  the GCP `after_insert` upload handler for the request). Set on dev only, NEVER on production. Their log
  lines need `logger.setLevel(logging.INFO)`: Frappe file loggers default to ERROR off the dev server.

### Dev hygiene invariants (CU-B, 2026-10-18)

- **Tests never write the real capture log.** Under `frappe.flags.in_test` (set by `bench run-tests`)
  `extraction._capture_path` returns a per-process temp file; a test that needs a path patches the function.
- **Fixture BoQs use the shared teardown and a non-series name.** Create them with
  `insert(set_name=fixture_boq_name(...))` (`BOQ-TEST-<TAG>-<hash>`: never a `BOQ-YY-#####` series name, so a
  rolled-back series number cannot inherit another test's leftovers; the `BOQ-` prefix stays for the category
  harness) and tear them down with `purge_boq` / `purge_docs` (`services/boq_fixture_teardown.py`), which
  replace a raw parent delete and also take every child row. A raw `frappe.db.delete` of BOQs / BoQ Sheet /
  BOQ Nodes / the committed grid in a test leaves orphans -- that is where most of dev's 3,579 came from.
- **Run `scripts/dev_isolate.py --yes` after every dev refresh, then `--verify`** (from the host via docker exec,
  with `--stopped-file` = the ruled stopped set). Dev is a copy of production: until it runs, dev holds live push
  tokens, mail accounts and API credentials. It refuses without the `nirmaan_env: "dev"` site-config marker,
  which production never has; `--restore <backup>` puts every value back.
- **A vacuity break never runs against live data** (owner, 2026-10-18): break a fixture-only test, or a scratch
  copy, or skip and declare. A break of `test_live_01`'s reinstate line once left MS 300 / 250 with no active row.

### Wizard scope discipline (Phase 3 onward)

When a wizard decision has two paths — (a) build the capability inside the wizard, or (b) defer to or extend an existing app-wide flow — surface the fork explicitly in chat before writing code. Default lean: if the capability has reach beyond the Upload BoQ flow (i.e., other Nirmaan features would benefit from it), keep it outside wizard scope. The lean is a starting point only; the final call is case-by-case after discussion.

Common triggers: anything touching shared doctypes (Projects, Customers, Work Headers) in ways other features would also want; new app-wide UI patterns (sidebar items, top nav, modals); auth checks, audit, or notification flows other modules would benefit from.

Example: `create_tendering_project` was dropped from the wizard — tendering project creation belongs in the existing Nirmaan new-project workflow.

---

## Residence — concept → owner (ADR-0010)

This manifest names the **one owning module** for each BoQ backend concept (per [ADR-0010](../../../docs/adr/0010-module-residence-rules.md)). It exists because root `CLAUDE.md` tells every reader to *"consult the domain doc's `## Residence — concept → owner` manifest"* before creating a helper for an existing concept — and until now BoQ had no such manifest to consult, so that instruction dead-ended on the largest active feature in the app. Shape copied from `procurement.md`, per its own template note.

**No-new-scatter rule:** an edit touching one of these concepts must route through its owner — or at minimum must not create a *new* copy of the rule/shape/state. An **UNASSIGNED** owner means no single home exists yet: do **not** pick one ad-hoc; ask.

⚠️ **Rows here are VERIFIED, not aspirational** — every owner below was resolved to a real definition when the row was written. Do not add a row you have not opened the file for.

| Concept | Owner (module) | Nothing else may… |
|---|---|---|
| **BCS readiness** — "may a BCS cost be written on this committed sheet+version?" | `services/boq_bcs/readiness.py` (`bcs_is_ready`); `api/boq/wizard/bcs.py` **re-exports** it | define a second copy, or reach it by importing the api module — that closes `committed_carry -> bcs -> pricing -> committed_carry`. Pinned by identity **and** by an import-graph test |
| **BCS column-confirmation rules** — what a valid quantity source is, what the amount denominator is, which combinations are refused | `services/boq_bcs/sources.py` (`build_qty_source` / `build_amount_source`) — a **pure** module, registered in `scripts/residence_check.py` `PURE_MODULES` | re-decide any of the three inside an endpoint. ⚠️ Do **not** register `readiness.py` alongside it: that module reads `frappe.db` by design and would fail the purity ratchet |
| **Classification freeze state** | `services/boq_category/persist.py` (`is_sheet_classification_frozen`) — THE single frozen-reader | read `classification_frozen` off `BoQ Sheet` directly, or OR it into the pricing lock (pricing stays live under a classification freeze) |
| **Effective category for a row across engines** (the multi-engine ladder) | `services/boq_category/persist.py` (`resolve_row_ladder`) | re-implement the human > auto > confidence precedence at a call site |
| **Blank-category eligible count** (gate, banner, freeze summary, stamp inverse) | `services/boq_category/persist.py` (`blank_category_eligible_rows`, `population=` selects the set) | count blanks independently — the gate and the number on screen must come from ONE function or they can disagree |
| **Committed-node qty-bearing test** | `services/boq_category/persist.py` (`node_is_qty_bearing` / `is_nonzero_qty`) | re-derive it in an endpoint. The client `isRowQtyBearing` is a DELIBERATE cross-language duplicate, not a second owner |
| **Merged row** (spec #1773): which rows a vertical merge over Unit / Qty / Rate / Amount covers, and which of them its own Qty or Rate frees (a merge over no Rate or Amount column; owner, 2026-11-28) | detection: `services/boq_parser/reader.covered_rows`, the one test the parse (`iter_rows`) and the merged-rows job both call (roles in `services/boq_parser/config`: `MERGE_ROLE_ROLES`, `MERGE_PRICE_ROLES`, `OWN_FIGURE_ROLES`); the committed-node rule: `services/boq_category/persist.py` (`node_merged_into_row` / `merged_into_row_by_node`); the mark across a template insert / delete: `api/boq/wizard/row_renumber.py` (`remap_merge_marks`, applied by `template_rows.restamp_excel_rows`; ADR-0013 A3) | re-read merges from the workbook, test `merged_into_row` inline in an endpoint, or restamp `source_row_number` without moving the marks. The review screen's `mergedRows.ts` only words it |
| **A merged row's structural decision** (#1788): a Note under its top row by Excel row; an empty one a Spacer | parse: `services/boq_parser/classifier.py` (`classify_row`, the merged-row step before the emptiness guard) and `hierarchy.py` (`resolve_hierarchy`'s NOTE branch, `index_by_excel_row`); the revision carry's skip: `api/boq/wizard/review_carry.merge_revision_review_carry`; every review write's refusal: `api/boq/wizard/review_screen._guard_not_merged_rows` (edit, restructure, both AI accepts); the screen: `mergedRows.canOpenRowDetail` / `placeableChildren` | add a review write of `human_classification` / `human_parent` without `_guard_not_merged_rows`, or retype a committed node (old BoQs keep their types) |
| **Merged items in a priced download** (ADR-0052, both priced downloads, the client one and the internal one with BCS): every merge of the client's file is kept; which stored rates, BCS costs, remarks and colours are left out | `api/boq/wizard/export_merges.py` (`leave_out_merged_values`, built on `leave_out_merged` and `drop_merged_row_records`; `column_is_free`); the fidelity check expects the merge count unchanged | unmerge anything, write a value below a merge's top cell, or relax the merge count in the fidelity check |
| **Category gate condition** (may a rate be written at all?) | `api/boq/wizard/pricing.py` (`_categories_gate_ok`) — one condition, each call site keeping its own voiced message | invent a second condition. ⚠️ The cross-BoQ revision carry is deliberately **NOT** gated on it (ADR-0014 Amendment E) — that omission is load-bearing, not an oversight |
| **Mandatory amount-formula completeness** | `api/boq/wizard/pricing.py` (`_sheet_formulas_complete`) | bypass it via the priceability override — the formula gate is ABSOLUTE and outranks it |
| **Layer-carry dispatch** (plan **and** apply, both carry surfaces) | `api/boq/wizard/committed_carry.py` (`walk_layers`) | add a bespoke "carry X" action on either endpoint. One registration must light both surfaces, or the plan read and the apply can disagree |
| **"Is this the same row?" across committed versions/BoQs** | `api/boq/wizard/committed_carry.py` (`committed_excel_row_match` / `version_addressed_excel_row_match`) | write a per-layer row matcher — that is a second answer to one question |
| **Single-editor pricing lock** | `api/boq/wizard/pricing_lock.py` (`acquire_or_refresh`) | invent a second lock. A lock reject must mutate NOTHING |
| **A BoQ's `Selected` status** (ADR-0037): which BoQs of a Won project are its live scope, and who moves them | `integrations/controllers/boqs.py` — `select_project_boqs` (Convert to Won), `before_insert` (an Admin's BoQ on a Won project starts Selected), `change_boq_selection` (Admin's Mark as Selected / Move to Draft; endpoint `api/projects/boq_selection.set_boq_selection`); "Won" = `is_won_project` (`tendering_status`), Admin = `is_boq_admin` | set `status` to Selected or Draft anywhere else, or let an edit (parse, review, commit, pricing) change it. ⚠️ The rule that only Selected BoQs are editable by non-Admins is SCREEN-ONLY (D8): no write endpoint checks it |
| **Moving a BoQ to another project** (merge a Tendering project into a Won one, ADR-0038) | `integrations/controllers/boqs.py` — `move_boqs_into_project` (sets `project`, `merged_from`, Selected), `return_merged_boqs` (Undo: finds `merged_from = project`, back as Draft), `boqs_blocking_unmerge` (revisions that refuse Undo); rules `services/tendering_merge.py`; endpoints `api/projects/tendering_merge.py` (`merge_into` is the one merge step: the Merge button, and Convert / Create through `merge_sources_into`) | change `BOQs.project` anywhere else. A BoQ's project lives in `BOQs.project` AND its workbook's `Nirmaan Attachments.project` (`_move_boq_attachments` moves both ways); every other BoQ table links by `boq`. A second writer that forgets either the attachment row or `merged_from` leaves the file behind or makes Undo miss the BoQ |
| **The joined `description` + `description_parts_raw` shape** | `services/boq_parser/classifier.py` (`_description_columns` / `_description_parts`) — owner-locked | re-join description columns anywhere else, or assume a single description column |
| **The rendered Claude review prompt** (template + rows + GUIDANCE) and its version | `services/boq_ai_assist.py` (`_render_chunk_prompt`, `PROMPT_VERSION`) | build the prompt text anywhere else, or change it without bumping the version the result cache is keyed on |
| **The Claude run log, its health check and the automatic run after a parse** (run records, heartbeat, the 6 / 22-minute rule, stuck-flag clean-up, the after-parse enqueue) | `api/boq/wizard/ai_run_log.py` (the worker and the endpoint in `ai_assist.py` only CALL it; `parse_run.py` calls `on_parse_start` + `enqueue_after_parse`) | write a `BoQ AI Run Log` field from anywhere else, clear `ai_in_progress` / `gemini_in_progress` outside `_publish_*_event` and the health check, or enqueue the Claude worker from a third place |
| **Review flags** ("Check type" / "Check parent", their reason codes and counts, Claude's sure changes, "Looks OK" and its Undo, the finalize block, which children a revert returns and which it leaves) | `api/boq/wizard/review_flags.py` (`sheet_flag_state` is the single reader; `review_screen.get_review_rows`, `mark_sheet_parsed_check_done` and `revert_to_parser` only CALL it; `ai_run_log.check_state` owns the check status) | store a flag on a row, re-derive a flag or a count at a call site (the review SCREEN included - it reads `check_flags` / `check_summary` only), write `parser_classification` or `ai_flags_ok` from anywhere else, or add a bulk "Looks OK" / Undo |
| **The examples library and the candidate-parent shortlist** (build, file, on-demand rebuild, look-up exclusions) | `services/boq_ai_guidance.py` (`build_guidance` is the worker's one entry point) — reads `frappe.db` by design, so it is **not** a `PURE_MODULES` entry | read the library file directly, rebuild it from a scheduler, or apply the family / TestProject exclusions anywhere but the look-up |
| **Committed-tier amount / parent-rate recomputation** | **NONE, deliberately** — the committed controllers are CAPTURE-ONLY; the future tendering module owns calculations | re-add `amount = qty x rate` or a parent-rate overwrite to a committed controller |

---

## Recent slice changelog (relocated header)

**`make_model` fieldtype Data→Text on `BOQ Nodes` + `BoQ Review Row` (2026-07-01, committed on develop — sanctioned-exception schema fix per root CLAUDE.md "Don't Touch"):** the running DB DocField was already `Text` and both columns already `text` (a prior out-of-band Desk change), while the committed JSON still said `Data`. Frappe developer-mode auto-export surfaced this divergence during an unrelated session (it also injected timestamp/trailing-newline noise). Resolved by committing the **minimal 1-line fieldtype diff** on each doctype JSON (auto-export noise stripped), aligning the committed code to the already-migrated runtime. Verified: both columns `text` via `information_schema` + clean `reload-doctype` — **no full `bench migrate` needed** (DB already migrated). This is the required "explicitly noted here" record for the CLAUDE.md sanctioned exception (post context-split, per-instance records live here, not in CLAUDE.md). NOT part of the BoQ review-refinements work — incidental cleanup captured while merging that work to develop.

**Review-screen refinements — #22 demote + advisory-suppression-on-edit (2026-07-01, `feature/boq-review-refinements` off `feature/boq-level-derivation`; local, NOT pushed):**
- **#22 (`levelless_preamble_squeeze`) demoted to an internal tripwire (ADR-0009 amendment):** removed from `validate_node_plan`'s user-facing warnings + dropped its `level_warnings` parameter (all call sites updated). `derive_effective_levels` still returns `consistency_warnings`; when non-empty they now feed `_log_levelless_squeeze_tripwire` (`frappe.logger("boq").warning` + `frappe.log_error` Sentry, wrapped in try/except so it can never raise into a commit txn) at the preflight (`evaluate_sheet`) + commit (`commit_pipeline._commit_node_tree`) paths. #22 was unreachable for well-formed trees (cycle → already hard-blocked by `check_structural_integrity`; >60-hop → pathological) and the commit pipeline discarded it anyway. **#7 (`preamble_parent_level`) + #15 KEPT unchanged** — #7 still uniquely guards a preamble filed under a non-heading parent (a state the derivation does not prevent; the `boq_nodes.py` controller still hard-`throw`s it).
- **Advisory suppression on human reclassification (`_compute_advisory_flags`, `review_screen.py`):** the `parser` (`needs_classification_review` + `review_reason`) and `classifier_warning` (`classifier_warnings`) flags are now suppressed when the row has a human classification override (`and not _get(row, "human_classification")` added to both emit conditions). `orphan` UNCHANGED (recompute-on-read; reflects current truth). Rationale: those two are backed by STORED parser fields a human edit never rewrites (only a re-parse does), so they persisted as stale noise on edited rows. **Dimension-aligned:** ONLY a classification override suppresses — a parenting-only override (`human_parent`/`human_is_root`) leaves them live. `human_classification` was already present in the row dicts on both feed paths (`get_review_rows` build + `get_structural_breaks` `frappe.db.get_all`). Advisories are soft (dropped from the finalize gate), so suppression is correctness-neutral. **Verified live:** BOQ-26-00023 / "HVAC BOQ " row 143 (`BOQRR-26-21017`, human-reclassified preamble→line_item, `needs_classification_review=1`) now returns 0 flags (was the stale `parser` advisory). Tests: test_review_screen 241→247 (+6), test_commit_validation 51, test_commit_pipeline 50, test_boq_nodes 77 (all green); tsc delta-0. Frontend: `boq-frontend.md` (RestructureModal picker + "Looks OK" align).

**Preamble `level` derived from effective tree (2026-06-30, local, NOT committed, NOT deployed. ADR-0009 pending Nitesh sign-off):**
Root cause: `level` is written by the parser from the heading numbering/styling axis (written once, never updated). The review screen's `human_parent`/`effective_parent_index` re-parenting NEVER touches `level`. After a legitimate re-parent the two axes diverge and #7 (`preamble_parent_ok`) hard-blocks Finalize on a structurally-valid tree. Confirmed on BOQ-26-00023 / "HVAC BOQ " (11 must-fix `preamble_parent_level` breaks). Full analysis: `docs/boq/preamble-level-reparent-block.html`.

**`derive_effective_levels(node_rows)` (new, `commit_validation.py`):** replaces `_real_preamble_level` + `_compute_levelless_preamble_levels`. For each row: walks up `effective_parent_index` (hop-cap 60, cycle-guard via seen-set) counting **preamble-classified ancestors**; preamble → `level = 1 + preamble_ancestor_count` (root=1, +1/tier); any non-preamble → `None` (the system convention — maintained exactly). Order-independent (counts ancestors, never reuses stored parent level). **Cascade invariant:** runs whole-sheet on every read, so re-parenting a preamble recomputes that row AND every descendant in lockstep (the non-cascade gap in the old `_compute_levelless_preamble_levels` is eliminated).

**Three consumers (single source of truth):** (a) `validate_node_plan` — drives #7/#15/#22 validators (bodies UNCHANGED — now validate derived levels); (b) `commit_pipeline.py` — replaces the `_compute_levelless_preamble_levels` call at `:646`, writes derived `BOQ Nodes.level` at commit; (c) `review_screen.py get_review_rows` — via lazy function-level import (same pattern as `structural_errors_for_sheet`, avoids the existing module cycle), attaches `effective_level` (preamble → derived; non-preamble → `None`) to each row dict. Validation, commit, and display can never disagree.

**Parser `level` becomes vestigial:** the parser continues to write it (not changed, per owner instruction); all consumers downstream of the review screen now ignore it in favour of the derived value. Same position as `path`.

**Checks kept as defensive tripwires (owner instruction):** `preamble_parent_ok` (#7) survives in both `validate_node_plan` AND the `boq_nodes.py` controller backstop. #15 (deep-nesting) and #22 (level-squeeze) re-pointed at derived levels. Under correct derivation these always pass; a future regression trips them loudly.

**No migration:** committed `level` on existing `BOQ Nodes` rows is not recomputed. Applies to new commits and re-commits only.

**Tests (all in-container green):** test_commit_validation 51, test_commit_pipeline 50, test_boq_nodes 77, test_review_screen 241. New `derive_effective_levels` unit tests: root=1, nesting, non-preamble=None, reclassify preamble→line-item=None, VALVES 4-tier, cycle-safety. CASCADE test: 4-deep preamble subtree → re-parent middle node → row AND all descendants shift in lockstep. Tripwire test: injected inconsistent level → #7 fires.

**Empirical confirmation (localhost DB):** 1554 review rows + 1994 committed nodes, ZERO non-preamble rows with level≥1. The 11 `preamble_parent_level` breaks on BOQ-26-00023/HVAC BOQ  clear: VALVES→L2, PN-16 Butterfly Valves→L3 (parent L2 < L3 ✓), BTU METER→L3, Ultrasonic BTUH→L4. Cascade verified through the real `save_review_edit` endpoint + `mutate()` refetch. ADR-0009 ref: `docs/adr/0009-derive-preamble-level-from-tree.md`. Frontend: see `frontend/.claude/context/domain/boq-frontend.md` (ParentChain `effective_level` chip section).

**Copy-forward -- carry RATES from an old version into current (FULL-STACK, NO migrate, base tip 863dceb5, 2026-06-26):**
the WRITE-side of version-view (slice 2). From the read-only history view, the user copies an OLD version's RATES into the
CURRENT version (rates only; never structure/amount/qty). **Build shape = Option B: server-side plan + ATOMIC apply.**
**Behavior-preserving extraction of `save_cell_price`** (the live write path stays byte-for-byte -- `test_pricing` 166
unchanged): `_resolve_and_guard_cell(...)` (resolve + the three gates: deliberate lock, mandatory amount-formula,
priceability) + `_write_cell_price_record(...)` (freeze-and-supersede + insert + the two re-arms, NO commit); the
priceability rule is now a shared predicate `_node_priceable_without_override` used by BOTH the guard AND the plan
classifier (no drift). **The CF3 safety rule** -- `_current_rate_column_index(column_descriptors)` builds the RESTRICTED
rate-role-only inverse `{(area, rate_kind): col_letter}` (per-area key (area, rate_subkey) -- rate_subkey IS the stored
rate_kind spelling supply_rate/install_rate/combined_rate; scalar key (None, <kind>) via the `rate_supply<->supply_rate`
bridge; NON-rate roles excluded because a generic inverse is ambiguous -- append_to_notes maps one role+area to several
letters); copy-forward re-resolves the target column by (area, rate_kind), NEVER the bare source col_letter. **Endpoints
(`pricing.py`):** `get_copy_forward_plan(boq, sheet, from_version)` (whitelisted READ-ONLY) classifies every source
priced cell via the SHARED `_build_copy_forward_plan` -> outcome 1 HARD SKIP (skip_reason non_match | no_rate_column |
non_priceable) / 2 clean / 3 conflict, with the re-resolved target_col + current_rate; `apply_copy_forward(boq, sheet,
from_version, decisions)` (whitelisted POST, ATOMIC) RE-DERIVES the plan server-side (client outcome/target/rate NOT
trusted -- a crafted POST can't write a wrong column or an outcome-1 row), checks sheet-level gates once, does ONE lock
acquire + ONE commit, and rolls back the WHOLE batch on any error. NO migrate (writes through existing BoQ Cell Pricing).
`test_pricing` 166 -> 176 (+10 `TestCopyForward`: all outcomes + counts + overwrite/keep + outcome-1-never-written +
column-drift re-resolution + atomic rollback + guards).

**Version-view -- read-only committed-version history read paths (FULL-STACK, NO migrate, base tip 761c4bf3, 2026-06-26):**
the pricing editor gains a read-only history browser; the BACKEND adds version-aware READ paths ONLY -- the live-editor hot
path is byte-for-byte unchanged. **The hot-path problem:** `get_priced_rows`/`get_committed_rows` are welded to the CURRENT
version (`get_committed_rows` resolves BoQ Sheet + nodes by `is_current=1`); the pricing + grid reads were ALREADY
version-parameterized (`get_sheet_pricing`/`get_committed_sheet_grid` take `committed_version`) -- only the NODE read was
hardwired. **`review_screen.py`:** extracted the node-read + row-assembly tail of `get_committed_rows` into a private
`_assemble_committed_rows(boq, node_filters, column_descriptors, commit_version)` -- the CURRENT path passes
`{boq, sheet, is_current:1}` (byte-for-byte the prior query; `test_review_screen` 232 unchanged & green). NEW
`get_committed_rows_at_version(boq, sheet, committed_version)` (`@frappe.whitelist()` bare, READ-ONLY): resolves the BoQ
Sheet by `commit_version` (ANY is_current -- an old version is is_current=0), rebuilds descriptors from ITS config, reads
nodes scoped by the resolved version's BoQ Sheet name (no is_current -- that row IS the version); graceful empty (`rows:[]`)
when the version has no node-tier row (node tier + grid tier can carry different version sets -> client falls back to the
faithful grid). **`pricing.py`:** extracted the overlay-merge of `get_priced_rows` into `_merge_overlays(boq, sheet, version,
rows, column_descriptors)` (behavior-preserving; `get_priced_rows` calls it -> `test_pricing` proves equivalence). NEW
`get_version_priced_rows(boq, sheet, committed_version)` (`@frappe.whitelist()`, READ-ONLY): mirrors `get_priced_rows`' shape
so the grid renders an old version with NO new render code, but forces the read-only posture -- `editable=False`,
`lock_info=None` (a historical read NEVER touches the single-editor lock); `column_formulas`/`dismissals`/
`reconciliation_choices` read for the REQUESTED version (all version-parameterized); reuses `_merge_overlays`. **`commit_gate.py`:**
NEW `get_sheet_versions(boq, sheet)` (`@frappe.whitelist()`, READ-ONLY) -- the dropdown version list. **Version
SOURCE-OF-TRUTH = the committed GRID tier** (`BoQ Committed Sheet Grid`, the existing "what versions exist" authority --
covers grid-only sheets + versions the node tier lacks). Each version carries its last-pricing-change via **reuse of
`_latest_change_by_sheet_version`** (the Slice-5b staleness helper -- one grouped call returns every version); missing key =
never-priced -> `last_change_at=None` (the client labels by committed_at + "never priced", a COMMON case: VRF /
Electrical v1-v2 / HVAC v1-v3). Returns `{"versions":[{commit_version,is_current,committed_at,sheet_disposition,
last_change_at}]}` version-desc. **FINDING (reported, NOT guarded this slice -- informs copy-forward):** the WRITE endpoints
(`save_cell_price` etc) take `committed_version` and resolve the cell WITHOUT requiring is_current, so a crafted POST could
write an OLD version -- BY DESIGN (each version carries its own pricing lifecycle), and version-view adds no write, so no new
exposure. NO migrate. `test_pricing` 158 -> 166 (+8 `TestGetVersionPricedRows`); `test_commit_gate` 27 -> 33 (+6
`TestGetSheetVersions`); `test_review_screen` 232 (unchanged -- refactor byte-for-byte).

**Relocated pricing-editor slices (from root CLAUDE.md, 2026-06-26 re-split — these post-2026-06-25-split slices' `docs(record)` commits had bypassed this doc and re-bloated CLAUDE.md):**

**Latest slice (FULL-STACK + MIGRATE
-- deliberate per-sheet pricing-editor lock):** a USER-CONTROLLED, PERSISTED, CROSS-USER, SERVER-ENFORCED per-sheet read-only
lock for the pricing editor -- the pricing twin of the review-screen "Finalized" freeze. DISTINCT from the transient
single-editor CONCURRENCY lock (`BoQ Sheet Pricing Lock` / `BOQ_PRICING_LOCKED`) and the inert per-cell `is_finalized`.
**Doctype (ADDITIVE, migrate):** three fields on **`BoQ Sheet`** (the committed sheet tier) -- `is_locked` (Check, default 0),
`locked_by` (Data read_only, mirroring `dismissed_by`/`chosen_by`), `locked_at` (Datetime read_only); written via
`frappe.db.set_value` (NOT doc.save -- the list-valued `area_dimensions` JSON throws on a full save), mirroring the
`last_exported_at` precedent. **Endpoints (`pricing.py`):** `lock_sheet`/`unlock_sheet(boq_name, sheet_name, committed_version)`
(POST; mirror `mark_sheet_parsed_check_done`/`unmark` -- resolve the `is_current=1` BoQ Sheet row via the shared
`_set_sheet_lock` -> set_value the three fields + commit; **NO role check -- ANY user may toggle**, a coordination signal not
a permission). **Guard:** `_guard_sheet_not_locked(boq, sheet, version)` (mirrors `_guard_sheet_not_frozen`) called in ALL SIX
save_* endpoints (`save_cell_price` [before the formula/priceability gates so the lock error wins], `save_row_remark`,
`save_cell_color`, `save_cell_dismissal`, `save_cell_reconciliation_choice`, `save_amount_formula`) AFTER the resolve + BEFORE
`acquire_or_refresh` -- reject-mutates-nothing; PURELY ADDITIVE (an unlocked sheet passes through byte-for-byte). The server is
the real boundary (a direct API write on a locked sheet is rejected -- proven by test). **Return fold:** `get_priced_rows` adds
an `is_locked` key BESIDE `editable` (separate -- the frontend ORs it into `locked` but keeps the reason distinct for the
teal banner vs the amber concurrency banner); `get_committed_state` folds `is_locked` into its EXISTING `is_current=1` BoQ Sheet
lookup (no new query). **Re-commit INVALIDATES the lock FOR FREE:** `_write_committed_boq_sheet` `new_doc()`s a fresh BoQ Sheet
row per commit and never sets `is_locked`, so a new commit_version starts `is_locked=0` (no pipeline change). `bench migrate`
landed the 3 columns (schema sync runs BEFORE the pre-existing unrelated `backfill_cashflow_gap_limited` patch wart). backend
`test_pricing` 151->158 (+7 `TestSheetLock`), `test_commit_gate` 27 (unchanged); frontend rides the existing `locked` choke
point (toggle + teal banner; `pricingRowPropsAreEqual` untouched -- detail in frontend/CLAUDE.md + plan §"Lock/unlock edits").

**Prior slice (FULL-STACK, Slice 5b):**
**Download priced tender hub UI + staleness.** The hub UI for the 5a write-back -- COMPLETES the Slice-5 arc (5a backend +
highlight + 5b UI). **Backend (ADDITIVE, NO schema/migrate):** `commit_gate.get_committed_state` now ALSO returns per committed
sheet **`last_exported_at`** (FREE -- folded into the existing `is_current=1` BoQ Sheet lookup) + **`pricing_changed_since_export`**
(bool: `max(priced_at/colored_at/remarked_at on the sheet's CURRENT commit_version, is_current=1)` > `last_exported_at`, or
content-exists-but-never-exported -> True, nothing -> False; **version-isolated** via `_latest_change_by_sheet_version` grouping
by `(sheet_name, committed_version)`; three GROUPED queries; existing return keys UNCHANGED). **Frontend:** a NEW "Download
priced tender" hub button (now an "Export" overflow-menu item per the toolbar rework, gated on `committedMap.size`, DELIBERATELY distinct from the D2b "Export Parsed BoQ"
draft-review export) -> NEW **`PricedTenderDialog`** (CommitDialog's committedState rows + ExportWorkbookDialog's
self-contained download; all finalized rows ticked by default; **grid-only general-specs rows SHOWN but DISABLED "no rates to
write"**; per-row "last exported {date} / never exported" + amber "changed since export"); NEW **`downloadBlob.ts`**
(`base64ToBytes` pure + `downloadBytes` = the exportReviewXlsx Blob/anchor tail) decodes the endpoint's `content_base64` ->
Blob -> download; a skipped-formula acknowledge-note (mirrors CommitResultsModal) names the formula-rate columns left
untouched (0 client-owned-doc); a per-sheet "priced since last export" amber chip on `SheetCard` (rides the existing
`committedState` prop). `export_writeback.py` (the 5a endpoint) UNCHANGED -- 5b only CALLS it. backend test_commit_gate 20->27,
frontend vitest 303->307 (+4 `base64ToBytes`), tsc 3175 (0 new), NO migrate; backend live-verified on 145; the browser
download round-trip is owner-cert-live (not headless). OWED live-cert: (i) VRF formula-skip live proof; (ii) unticked/grid-only
sheet unchanged + chip flip/clear. See plan section "Slice 5b" + frontend/CLAUDE.md. **Prior slice (BACKEND, Slice 5a):**
**Excel write-back backend -- the priced-workbook generator.** NEW module `api/boq/wizard/export_writeback.py` + endpoint
`export_priced_workbook(boq_name, sheet_names)` (a sibling module, NOT folded into the 2076-line pricing.py). Given a committed
BoQ + a ticked sheet subset (current committed version resolved SERVER-SIDE), it produces a priced `.xlsx` COPY and returns
its bytes. **COPY-ON-WRITE** (fetch S3 -> `shutil.copy` -> stamp+save ONLY the copy; original temp/S3 never written);
`openpyxl.load_workbook(copy, data_only=False)` (the `data_only=True` value-trap avoided). Per ticked sheet: **(a) RATES ONLY**
-- stamp each filled `BoQ Cell Pricing.rate` into `(col_letter, excel_row)`, with **PER-CELL FORMULA SKIP** (`cell.data_type
== 'f'` -> leave untouched + report the col_letter; e.g. a VRF combined-rate `=SUM(supply,install)`); **(b) COLOR** -- a solid
`PatternFill` at the tagged cell (ANY column incl. non-rate; a fill never alters value/formula); **the 8 token->hex map is
DECIDED HERE** (`_COLOR_HEX`: red `FFC7CE`, orange `FFD9A0`, yellow `FFEB9C`, green `C6EFCE`, blue `BDD7EE`, purple `E1D5F7`,
pink `FBD4E4`, grey `D9D9D9`); **(c) REMARK** -- a `"Nirmaan Remarks"` TRAILING COLUMN one past the **TRUE DATA EDGE**
(rightmost MAPPED col from the committed `column_role_map`, NOT inflated openpyxl `max_column`), with a HARD empty-column
safety check that THROWS rather than overwrite real data. **POST-SAVE FIDELITY ASSERTION** re-opens the saved copy + asserts
formula / merge / worksheet / defined-name counts unchanged (mismatch FAILS the export, reject-mutates-nothing). NEW additive
`BoQ Sheet.last_exported_at` (Datetime), stamped per exported sheet via `frappe.db.set_value` (NOT doc.save -- the list-JSON
`area_dimensions` gotcha). Grid-only general-specs sheets (`treat_as == "master_preamble"`) pass through untouched but count
as exported. **RETURN = base64-in-JSON** (`{filename, content_type, content_base64, exported_sheets, skipped_formula_columns,
remark_columns, last_exported_at}`) -- the file-only `frappe.local.response.filecontent` idiom can't carry the skipped-formula
report, so one JSON response carries both; 5b decodes base64 -> Blob -> download. Governing principle 0: client-owned doc --
rates + the user's own color/remark annotations ONLY, never amounts/formulas/structure. `bench migrate` landed the field (schema
sync runs BEFORE the pre-existing unrelated `backfill_cashflow_gap_limited` patch wart, which aborts the patch phase -- NOT
this slice's, not fixed). backend `test_pricing` 126->145 (+19), live-verified end-to-end on 145/150/166 (fidelity passes incl.
166's 4585 defined names). NO frontend (Vitest/tsc N/A). 2026-06-25; see plan section "Slice 5a". **Amendment (highlight,
commit 95f07c47):** an ALWAYS-ON priced-cell verification highlight -- a muted-teal `PatternFill` (`_PRICED_HIGHLIGHT_HEX =
"B7E4D8"`, a SEPARATE constant from the 8 user tokens, distinct from user green/blue) on every rate cell the write-back
ACTUALLY stamped. RULE 1 stamped-only (`_stamp_rates` returns `(skipped, written)`; the highlight is driven by `written`, so
a SKIPPED formula rate cell gets NO teal -- teal = the live signal of the rates-only + formula-skip rule); RULE 2 system wins
(`_apply_priced_highlight` runs AFTER `_apply_colors`, so on a collision the teal overrides a user color tag on a stamped
rate cell; a user color on a non-stamped cell is untouched); RULE 3 only stamped RATE cells (never remark/amount/remark-col).
A fill changes no value/formula -> the fidelity assertion is unaffected. NO schema/migrate. test_pricing 145->151 (+6),
live-verified on 145 Electrical. **NEXT = Slice 5b (hub UI).**

**Amendment (download filename = original uploaded BoQ name, 2026-07-08):** the export filename now mirrors the ORIGINAL
uploaded BoQ name (the friendly `BOQs.boq_name` FIELD, e.g. `Tender ABC Project_priced_<ts>.xlsx`) instead of the docname
(`BOQ-26-00001_priced_<ts>.xlsx`). Root cause was a variable-shadowing trap: `_generate_priced_workbook`'s `boq_name` param is
the DOCNAME (the committed-tier `{"boq": boq_name}` lookups need the PK) but the filename line read the same name as if it were
the friendly field. Fix: `export_priced_workbook` fetches `boq_name` (the field) alongside `source_file_url` in the SAME
`get_value` and threads it as a NEW optional `display_name` arg to `_generate_priced_workbook` (default `None` -> the ~7 existing
3-arg call sites keep the docname fallback, so no existing test/behavior changed). Filename base is built by the pure helper
`_safe_export_basename(display_name, docname)`: prefers `display_name`, strips filename-illegal chars (`\ / : * ? " < > |` +
control), collapses whitespace, falls back to docname when blank/all-unsafe. The `_`->space lossiness from upload
(`upload_file.py` `base.replace("_"," ")`) is unavoidable + acceptable (the friendly field IS the app's notion of the BoQ name).
Frontend UNCHANGED (it uses `result.filename` verbatim). test_pricing +7 (176->183). No schema/migrate.

**get_committed_state Slice-5b staleness additions (relocated):** **Phase 5 Slice 5b -- TWO MORE ADDITIVE fields (`last_exported_at` + `pricing_changed_since_export`):** `last_exported_at` rides the EXISTING second BoQ Sheet `is_current=1` lookup (one field added to its `fields=[...]` -- no new query). `pricing_changed_since_export` (bool) = `max(priced_at over BoQ Cell Pricing, colored_at over BoQ Cell Color, remarked_at over BoQ Cell Remark)` for the sheet's CURRENT `commit_version` (`is_current=1`) > `last_exported_at`; content-exists-but-never-exported -> True; nothing -> False. **Version-isolated** -- the new module helper `_latest_change_by_sheet_version(boq)` runs THREE GROUPED queries (one per overlay tier) keyed `(sheet_name, committed_version)` so an OLD version's timestamp never marks the current version stale; `_is_changed_since_export(latest_change, last_exported_at)` is the pure rule (normalizes both via `frappe.utils.get_datetime`). Existing return keys UNCHANGED. Drives the Slice-5b "Download priced tender" picker sub-labels + the per-card "priced since last export" chip. `test_commit_gate` 20 -> 27 (+7 `TestGetCommittedStateStaleness`).


**Orphan demotion + warnings-UX polish (2026-06-26, develop, full-stack).** Orphan is NO LONGER a structural
break. Backend (`review_screen.py`): removed the orphan branch from `check_structural_integrity` (now ONLY
`line_item_as_parent` + `cycle`); `_compute_advisory_flags` computes orphan INDEPENDENTLY (a `line_item` whose
`resolve_effective` parent is None) instead of deriving it from `structural_breaks` — so its `structural_breaks`
PARAM IS REMOVED (both callers updated: `get_review_rows` + `get_structural_breaks`). **Finalise-gate consequence
(intended):** `mark_sheet_parsed_check_done` reads `check_structural_integrity`, so an orphan-only sheet now
finalises on the plain confirm with NO "Structural issues found" dialog (`{ok:true,overridden:false}` on
confirm:false — browser-verified on BOQ-26-00020/GeminiSheet); `line_item_as_parent`/`cycle` still gate. Orphan
becomes a dismissable amber advisory. Frontend (`ReviewTree.tsx`, no backend dep): orphan renders amber (removed
from `WARN_BREAK_LABELS`); classifier notes render as BULLETS (one per note, from the `classifier_warnings` array,
NOT the "·"-joined reason) across all three surfaces via a shared `WarningFlagContent` helper (block-`<span>`s, not
`<ul>` — the panel entries are `<button>`s); advisory flags now ALSO surface on must-fix rows; the detail panel folds
FLAGS + the old "Classifier notes" section into ONE "Warnings" block with "Looks OK" moved to the BOTTOM (one click
acknowledges the whole block, per-row). NO schema change / NO migrate. test_review_screen 229→232; tsc 0 new; build
exit 0; chrome-devtools E2E green (orphan amber + bulleted, must-fix advisory surfacing, Looks-OK at bottom,
orphan-only finalise has no dialog, no console errors). See plan "Latest".

**Review-warnings cleanup (2026-06-25, develop, full-stack).** Reworked the review-screen advisory-flag set
(`review_screen.py` `_compute_advisory_flags`). REMOVED two flags: `priced_preamble_no_children` and
`zero_amount_line_item` (both deemed redundant -- qty-bearing preambles are now handled only by the pricing editor's
`priceability`/`needs_rate`; the zero-amount/has-rate case is expected on unpriced tenders). Dropped the now-dead
`_has_price_signal` + `_PRICE_SIGNAL_FIELDS` and trimmed `_ADVISORY_EXTRA_FIELDS` to
`(needs_classification_review, review_reason, classifier_warnings)`. ADDED a new advisory flag
**`classifier_warning`** that surfaces the per-row `classifier_warnings` notes (previously computed + shipped but never
rendered) -- one flag per row, `reason = " · ".join(notes)`, tolerant of the JSON-string shape (`get_structural_breaks`
fetches via `frappe.db.get_all`, which does NOT JSON-parse) AND the list shape (unit tests). SURVIVING flag set =
`orphan`, `parser`, `classifier_warning`. REMOVED `validation_warnings` ENTIRELY (the per-area math reconciliation
checks -- qty/amount per-area-sum-vs-total + combined_rate consistency): deleted from the parser (`orchestrator.py`
appends + `ResolvedRow`/`ParsedSheet`/`ParsedBoq` dataclass fields, `hierarchy.py`), the worker write-path
(`parse_run.py` `flatten_resolved_row` + `_LIST_JSON_FIELDS`), the read endpoints (`review_screen.py`
`_RESAVE_LIST_JSON_FIELDS`/`_JSON_LIST_FIELDS`/`get_review_rows.all_fields`), the `BoQ Review Row` doctype JSON, and the
`boqTypes.ts` type. **Orphan finalise gate UNCHANGED** (deliberate -- it stays a soft warn-and-confirm via "Mark anyway",
NOT a hard block). bench migrate clean; backend 920 tests green (test_review_screen 229, test_parse_run 99, full parser
suite incl. orchestrator 69 / hierarchy 63); frontend tsc 0 new errors. NOTE: Frappe does not auto-drop DB columns -- the
physical `validation_warnings` column on `tabBoQ Review Row` persists orphaned until an explicit `DROP COLUMN`.

**Last updated:** 2026-06-24. **Latest slice (full-stack):**
**Cluster B -- formula-vs-document reconciliation (per-cell choice).** When a committed (DOCUMENT) amount and the
formula-computed amount DIVERGE for the same amount cell, the editor FLAGS it (mismatch only -- never auto-fixes; the
tendering doc is client-owned) and lets the user CHOOSE per cell which value wins, stored stickily per committed version in
the NEW per-CELL doctype **`BoQ Cell Reconciliation Choice`** (mirrors BoQ Cell Dismissal's freeze-and-supersede model;
identity adds `col_letter` -> PER-CELL). FOUR LOCKED decisions (D1 REVERSED by BCS-6a, owner R-BCS-158 2026-11-27: the default
is now the CALCULATED amount - an unset divergent cell shows qty x rate; keep_document only where chosen): **D1 default = DOCUMENT** (an unset/keep_document divergent
cell shows the document value in BOTH the grid AND the rollup -- REVERSES the prior formula-wins display; take_formula shows
the formula value); **D2 visualization = BOTH channels** (a STRONG violet cell badge/chooser [muted-grey when resolved] +
a new "divergence" review-strip kind carrying the unresolved count); **D3 invalidation = AUTO-RESET, SURGICAL, PER-CELL,
COLUMN-AWARE** (a rate save clears a choice ONLY on amount cells whose formula REFERENCES the edited rate operand [via the
new `_amount_col_depends_on_rate` operand walk -- NOT the whole row]; a formula save/remove clears that column's cells; a
re-commit orphans old choices by version); **D4 rollup single-source** (the chosen value resolves ONCE in
`pricingRollup.rowOwnAmount` so Option-1==Option-2 stays balanced). Divergence fires ONLY when the formula yields a real
number (`cell.kind === "value"` -- not_yet/broken/no-formula never flag). Endpoints `save_cell_reconciliation_choice` /
`get_sheet_reconciliation_choices` + a flat per-cell `reconciliation_choices` key on `get_priced_rows`. NEW pure leaf
`reconcile.ts` (the SHARED `amountsEqual` tolerance, now also reused by the rollup integrity guard -- one epsilon).
bench migrate creates the doctype (the migrate run also hit a PRE-EXISTING unrelated patch error
`backfill_cashflow_gap_limited` missing `execute`, commit 4cc217f8, NOT from this slice -- the doctype synced before it).
backend test_pricing 110->126, frontend vitest 245->264 (NEW reconcile.test 12 + rollup +4 + priceability +3), tsc 3175
(0 new), in-container build exit 0, 2026-06-24; see the pricing-editor quick rules below + plan §"Cluster B". **Prior slice
(full-stack):** the
**MANDATORY amount-formula gate** -- amount formulas are now required before any rate is editable (REVERSES the F1-F4
"formula optional" property); the gate is ABSOLUTE (the `allow_non_priceable` override does NOT bypass it). Server
`_sheet_formulas_complete` (+ the shared `_formula_target_matches_column` / `_formula_covers`) throws in `save_cell_price`
OUTSIDE the override block; frontend `priceability.areFormulasComplete` -> a per-sheet `formulasComplete` ANDed into the grid
rate gate + a "Declare amount formulas to enable rate entry." banner. `save_amount_formula`/declaration stays live under the
gate. NO migrate (reads existing formula storage). backend test_pricing 104->110, frontend vitest 226->235, tsc 3175 (0 new),
2026-06-24; see the pricing-editor quick rules below + plan §"Mandatory amount-formula gate". **Prior slice (full-stack):**
Phase 5 Slice 4b-ACKNOWLEDGE -- the per-ROW review-strip DISMISSAL ("reviewed / looks OK") layer (NEW doctype BoQ Cell Dismissal +
**Last updated:** 2026-06-25. **Latest frontend slice
(2026-06-25):** BoQ review-screen FUZZY DESCRIPTION SEARCH -- FRONTEND-ONLY (no backend/doctype). The case-insensitive
SUBSTRING search in BOTH `ReviewTree.tsx` (the #159 find-&-filter) and `SheetSearchView.tsx` (the row-finder, also the
RestructureModal parent-picker) is replaced by the app-wide token-scoring matcher (`utils/tokenSearch`, the FuzzySearchSelect
core) via ONE shared wizard-local helper `boqDescriptionSearch.ts` (`fuzzyDescriptionMatchSet`). Locked behaviour: token AND
(every >=2-char token must match), partial tokens on, min length 2; fuzzy decides MEMBERSHIP only -- each surface re-emits
hits in DOCUMENT order so the prev/next stepper still walks top-to-bottom (tokenSearch's relevance ranking deliberately
discarded). RestructureModal inherits via SheetSearchView (no change). tsc delta-0, build green; details in
`frontend/CLAUDE.md` + plan §"Fuzzy description search". **Prior frontend slice (2026-06-25):** detail-panel READ VIEWS --
two ADDITIVE pure components (`ParentChain.tsx` ancestor breadcrumb + `ChildrenList.tsx` direct children + `▸N`) mounted in
the EXISTING `expandedDetailRow` panel (ORIGINAL single-column design unchanged), clickable to drill-navigate via
`navigateToRow`; a two-column revamp was prototyped then REVERTED. **Prior parser fix (2026-06-24):**
PREAMBLE rows no longer drop their source quantities -- the owner-locked "no source attribute lost during parsing;
classification is a label, not a data filter" principle (Option B). The resolver PREAMBLE `ResolvedRow` now carries
qty/amount forward symmetric with LINE_ITEM (`hierarchy.py`), `_apply_multi_area_post_pass` widened to `{LINE_ITEM, PREAMBLE}`
(`orchestrator.py`), and the `priced_preamble_no_children` advisory flag now ALSO fires on a carried `qty_total` so qty-bearing
preambles are surfaced for human reclassify -- NOT a new parser flag (would duplicate the existing one) (`review_screen.py`).
**[SUPERSEDED 2026-06-25 review-warnings cleanup:** the `priced_preamble_no_children` review-advisory flag was REMOVED ENTIRELY
(along with `zero_amount_line_item`). qty-bearing preambles are now surfaced ONLY by the pricing editor
(`priceability.isPriceableLine` includes Preamble -> a qty-bearing Preamble is a priceable line -> `needs_rate`). The parser-side qty
PRESERVATION (this 2026-06-24 fix) STANDS unchanged; only the review-screen advisory flag is gone.]**
Root cause = Bug-19 `_apply_priced_preamble_promotion` over-promoting flat-`sl_no` leaf items INTO preambles + the PREAMBLE
ResolvedRow never copying qty. ~833 parser+review+commit tests green; verified 16/16 dropped quantities restored on
BOQ-26-00021 / `HVAC_-19TH FLOOR`. See plan §17.45. **Latest slice (full-stack):** Phase 5
Slice 4b-ACKNOWLEDGE -- the per-ROW review-strip DISMISSAL ("reviewed / looks OK") layer (NEW doctype BoQ Cell Dismissal +
save_cell_dismissal / get_sheet_dismissals + a row-level RE-ARM inside save_cell_price [computed kinds only, EXCLUDES remark]
+ an additive sheet-level `dismissals` key on get_priced_rows; frontend active/show-all strip filter + toggle + per-entry
Looks-OK/Restore action; backend test_pricing 82->96, frontend priceability 27->30; bench migrate clean, 2026-06-23; see plan
§"Phase 5 Slice 4b-ACKNOWLEDGE"). **Prior backend slice:** Phase 5
Formula Builder F1 -- amount-formula storage (NEW doctype BoQ Cell Amount Formula + save_amount_formula /
get_sheet_amount_formulas + get_priced_rows column_formulas merge, 2026-06-22; see plan §"Formula Builder F1").
**Prior frontend slice:** Phase 5 Slice 4b-A -- the computed review-flag layer (FRONTEND-only, NO backend/doctype/migrate):
the shared `frontend/src/pages/boq-wizard/priceability.ts` "qty-bearing priceable line" spine (§6 one-shared-definition) +
the computed flags (needs-rate / qty-anomaly + F4 broken/not_yet, with broken/not_yet GATED behind the priceability spine --
option-(i), symmetric with needs_rate; and not_yet DE-DUPED per-area against needs_rate so one rate gap isn't reported twice
-- cert fixes) + in-grid markers + a unified review strip + an N/M
priced-count & "show unpriced" filter + the incomplete-subtotal signal (`pricingRollup.RollupNode.incomplete`) surfaced as
ONE quiet `SummaryPanel` message (the per-subtotal review-STRIP entries were removed as noise) + rollup
alignment; Cluster B (the reconciliation choice store) deferred to a later slice (2026-06-23; see plan §"Slice 4b-A").
The `wont_compute` flag was REMOVED before push -- superseded by the forthcoming mandatory amount-formula-declaration gate,
which makes the no-formula-at-pricing state impossible (so the flag could never fire).

---

## Active feature status (relocated)

| Feature | Branch | Spec | Status |
|---|---|---|---|
| BoQ Upload & Management | `feature/boq-phase-3` | `frontend/.claude/plans/boq-upload-plan.md` | Phases 1.x (parser, 588 tests) + Phase 3 Modules 1a/1b/2a/2b/3 COMPLETE. Review-screen arc COMPLETE: Slice A backend (feat fff26abd; -1 sentinel, resolve_effective / check_structural_integrity / append_edit_log_entry + 3 endpoints) -> B1/B1.1/B2a/B2b/B2c frontend (review tree + column descriptors + advisory flags + detail panel + Status column) -> C-values arc C-v1..C-v2d-fix (inline value/text/per-area editing + per-row Remarks). Restructure surface Slice 1a (searchable sheet-view `SheetSearchView.tsx`, FRONTEND-ONLY, feat 5ecf1820) LIVE-CERTIFIED 2026-06-09 (5/5 PASS on BOQ-26-00145). Slice 1b-alpha BACKEND (feat f7761415) -- shared write helper `_apply_and_save_row_edit` (save-inside/commit-outside) + transactional `save_review_restructure` (atomic reclassify+reparent, batch cycle-guard, FROM-but-not-TO assignable classes) + human-root via NEW `human_is_root` Check field (Option B, orthogonal to the -1 sentinel). CURRENT: Slice 1b-beta FRONTEND COMPLETE (feat e8eeab58) -- the restructure MODAL: detail-panel pill DropdownMenu -> childless light confirm OR staged `RestructureModal` (5 child-placement options, Path A fully-resolved child_moves, mounts certified SheetSearchView untouched as parent picker, row_number->row_index resolution + no-match guard), `onRestructured` reuses handleSaved; dev route + `_DevSheetSearchHarness.tsx` REMOVED. tsc 0 wizard-file errors + build exit 0; manual live-cert LC1-12 pending. Restructure-surface arc COMPLETE pending live-cert. Slice D1 -- "Parsed Check Done" marking + read-only FREEZE + Un-mark (BACKEND + FRONTEND): four-endpoint write freeze on a checked sheet via `_guard_sheet_not_frozen`, mark precondition (Parsed-only), new `unmark_sheet_parsed_check_done`, `readOnly` ReviewTree gating + Mark button + teal banner; test_review_screen 137 -> 147. Slice D2 -- per-sheet review CSV export (FRONTEND ONLY, feat 27866a2e): NEW wizard-local writer `exportReviewCsv.ts` (flat columns, per-area = one column per area per role, numbers raw, UTF-8 BOM) + "Export CSV" header button (status- and view-independent); reuses ReviewTree `resolveDescriptorValue`/`computeDepths`/`CLS_LABELS`/`FIXED_ROLE_DEDUPE` via export-keyword-only; the shared `src/utils/exportToCsv.ts` deliberately untouched. Slice D2b (latest) -- hub XLSX workbook export + per-card CSV export (FRONTEND + dependency, feat 91bf255d): a global "Export reviewed" footer button -> `ExportWorkbookDialog` (pre-ticked checklist of "Parsed Check Done" sheets) -> SEQUENTIAL `get_review_rows` fetch -> ONE .xlsx (one tab/sheet, numbers numeric, abort-on-any-failure) via NEW `exportReviewXlsx.ts`; a per-card "Export CSV" button -> the existing D2 .csv. NEW dep `exceljs` DYNAMICALLY imported (own lazy chunk, absent from hub/entry chunks); npm `xlsx` forbidden (abandoned + 2 CVEs). The D2 writer refactored to share a `buildReviewSheet` typed-cell core -> .csv stays byte-identical; Excel tab names sanitized+de-duplicated (tab title only, Sheet Name column verbatim #152). `SheetReviewPage.tsx` untouched (writer signature unchanged). OWED: single-pass full-sheet-read endpoint; C-values rate-editing live-cert against a Pattern-2-rate vehicle. **PHASE 4 (committed BoQ-model rebuild) COMPLETE: P4-1 BoQ Sheet tier -> P4-2 node re-point (sheet link + denormalized boq sync-guard) -> P4-3 commit field-mapping lock -> P4-4 8 missing node fields -> P4-5 child Float->Currency -> P4-6 skip-filter verify -> structural CHECKPOINT -> P4-FINAL (parent_boq retired + dev fixtures purged; 34 uploaded live-cert workbooks preserved). NEXT = Phase 5 commit arc (Finalized commit gate + general-specs faithful-row capture).** Full slice-by-slice history + as-built detail: see plans/boq-upload-plan.md. Do not duplicate the changelog here. |

---

## Active BoQ doctypes (full detail)

Before working on BoQ, read `frontend/.claude/plans/boq-status.md` for where the work stands; `frontend/.claude/plans/boq-upload-plan.md` is the closed record of the design spec and past slices. Active doctypes: `BOQs`, `BoQ Sheet` (Phase 4 P4-1 -- the committed sheet tier, standalone istable=0, Links up to BOQs, autoname `BQSH-.YY.-.#####`; reuses the `BoQ Sheet Work Package` child for work-header links. WRITTEN by the commit pipeline from Phase 5 Slice 3a [column-config snapshot from the draft]; Phase 5 Slice 3b added the versioning triple `commit_version`/`is_current`/`committed_at` -- the sheet is now VERSIONED [freeze-and-supersede via `set_value`, NOT deleted; 3a's raw-delete retired]; nodes attach to it via their `sheet` Link), `BOQ Nodes` (Phase 4 P4-2 -- now links to a `BoQ Sheet` via the new `sheet` Link [the PRIMARY upward tie]; the `boq` Link->BOQs is KEPT DENORMALIZED, controller-synced so `node.boq == sheet.boq` [auto-filled from the sheet when blank, throws on mismatch]; the required-guard moved from boq to sheet. Phase 4 P4-4 -- gained 8 storage fields populated at commit [Phase 5]: human-layer `human_classification`/`human_parent`/`human_is_root`, edit provenance `edit_log` [JSON, opaque, KEPT on node not derived from Nirmaan Versions]/`edited_by`/`edited_at`, `remarks` [Small Text], `attached_notes` [JSON, opaque, own field not folded into `notes`]; `_write_audit` UNCHANGED [tendering-era audit scope is an OPEN decision for the tendering boundary, not inherited]. Phase 5 Slice 2.5 -- the controller is now CAPTURE-ONLY: `_compute_amounts` + `_recompute_parent_rates_from_areas` REMOVED from before_save (no amount = qty x rate recompute, no parent-rate weighted-average overwrite); `is_rate_only` no longer auto-set [field STAYS, value carried from the review row by Slice 3]; `read_only` dropped on supply_amount/install_amount/total_amount/is_rate_only; ALL structural validations kept [sync-guard, level/parent rules, qty_by_area no-dup-area, `_compute_path`]. **Phase 5 post-dogfood fix -- Preamble level constraint RELAXED `>=1` -> `>=0`** (`boq_nodes.py`: throws only on `level is None or < 0`): a level-less preamble may commit at level 0 (the commit pipeline computes it; see `_compute_levelless_preamble_levels`). **Phase 5 Slice 3b -- now WRITTEN by the commit pipeline** [`_commit_node_tree`, FINALIZED sheets only]: gained `review_row_name`+`commit_provenance_id` [provenance], `is_synthetic` [future-insurance Check], `append_notes_raw` [JSON dict], and the versioning triple `commit_version`/`is_current`/`committed_at` [per-node versioning, shared commit_version with grid+sheet]. P4-3 money mapping lands here [rate_*->*_rate / amount_*->*_amount, Float->Currency; sl_no_value->code, row_index->sort_order]; human-layer carried as PROVENANCE ONLY [never branched on]; edit_log+attached_notes carried [list-JSON -> written via pass-3 set_value]. **combined_rate consistency RELAXED to a WARNING** [parent + child; was throw -- capture-only]), `BOQ Node Qty By Area` (Phase 4 P4-5 -- its six rate/amount fields `supply_rate`/`install_rate`/`combined_rate`/`supply_amount`/`install_amount`/`total_amount` are now `Currency`, matching the parent BOQ Nodes; `qty` stays `Float`. The P4-3-deferred parent/child Float-vs-Currency inconsistency is now CLOSED. Phase 5 Slice 2.5 -- child controller is CAPTURE-ONLY too: `_apply_rate_fallback` [blank child rate inheriting parent] + `_compute_child_amounts` [child amount = rate x qty] REMOVED; `validate_child`/`_validate_combined_rate` KEPT but Phase 5 Slice 3b RELAXED its combined_rate check from throw -> WARNING [capture-only; a blank child rate stays None -> the all-three-set guard never spuriously trips]. NOTE: child `qty` + `area_name` are reqd=1, so the per-area explosion defaults child qty to 0.0 for an amount/rate-only area), `BoQ Committed Sheet Grid` (Phase 5 Slice 1 doctype, RENAMED from `BoQ Committed General Specs` in
Slice 3a -- the committed home for ANY committable sheet's FAITHFUL cell grid [all 6 row classifications,
original position; grid-only general-specs AND grid+nodes finalized alike]; standalone istable=0, Links up to BOQs,
autoname `BCSG-.YY.-.#####`; carries the per-sheet commit-version dimension `commit_version`/`is_current` [the
one-current invariant is ENFORCED by the Slice-3a commit pipeline `commit_pipeline.py`, not the controller] +
`committed_at` + the Slice-3a `sheet_disposition` Select [grid_only / grid_and_nodes, mapped from the gate's
general_specs / finalized]; one child table `rows` -> `BoQ Committed Sheet Grid Row` [istable=1:
`row_number`/`row_order`/`cells` JSON {col_letter: value}, mirroring `get_sheet_preview_full`'s per-row shape].
SEPARATE from the lossy `BoQ General Specs Sheet` blob doctype, which is UNTOUCHED. Written by `commit_pipeline.py`
[Slice 3a]; the Finalized node tree is Slice 3b), `BoQ Cell Pricing` (Phase 5 Slice 1b -- the per-cell PRICING LAYER on top of the committed tier: standalone istable=0, autoname `hash` (#1658; older rows keep `BPRC-` names), track_changes=1. One record per priced committed Excel cell; identity = (boq, sheet_name VERBATIM, excel_row, col_letter, committed_version) -- the durable Excel address + the committed version it prices. col_letter STORED (derived from column_role_map, not on the node); node Link = re-resolvable per-version pointer, description = copy-forward guard -- NEITHER part of the key. `is_filled` = the layer's own filled-state (committed node rates read 0.0, not blank). Own freeze-and-supersede triple `pricing_version`/`is_current`/`priced_at` + `is_finalized` lock, mirroring the committed tier; one current per cell identity, endpoint-enforced (api/boq/wizard/pricing.py `save_cell_price`/`get_sheet_pricing`), NOT in the bare-stub controller. ADDITIVE -- never mutates the committed tier), `BoQ Cell Remark` (Phase 5 Slice 4a-BE -- user annotation layer, per-ROW, autoname `hash` (#1652; older rows keep `BRMK-` names); identity = boq/sheet_name VERBATIM/excel_row/committed_version [NO col_letter]; own freeze-and-supersede triple `remark_version`/`is_current`/`remarked_at`; `description` = copy-forward match guard; one-current ENDPOINT-enforced in pricing.py, bare-stub controller; cap 250), `BoQ Cell Color` (Phase 5 Slice 4a-BE -- user annotation layer, per-CELL, autoname `hash` (#1652; older rows keep `BCLR-` names); identity = boq/sheet_name/excel_row/col_letter/committed_version; `color` = one of EXACTLY 8 stable string tokens red/orange/yellow/green/blue/purple/pink/grey [NOT hex]; own freeze-and-supersede triple; in-app render = left border, Excel export = fill [later slice]; one-current ENDPOINT-enforced), `BoQ Sheet Pricing Lock` (Phase 5 single-editor lock Slice A -- volatile lock state, istable:0 track_changes:0; identity/PK = a deterministic name `sha1(boq \x00 sheet_name \x00 int(version))` so a concurrent double-insert raises DuplicateEntryError and exactly one winner; full detail: plan "Phase 5 Pricing Editor -- single-editor lock Slice A"), `BoQ Cell Dismissal` (Phase 5 Slice 4b-ACKNOWLEDGE -- the per-ROW review-strip DISMISSAL ["reviewed / looks OK"] layer; standalone istable=0, track_changes=1, autoname `hash` (#1652; older rows keep `BDSM-` names); identity = boq/sheet_name VERBATIM/excel_row/**flag_kind**/committed_version. `flag_kind` Select of FIVE tokens needs_rate/qty_anomaly/broken/not_yet/**remark** [the four computed ReviewFlagKind tokens + remark; ONE store, ONE discriminator -- a remark dismissal is NOT a separate doctype], so one row carries several independent dismissals; NO per-area dimension [a ReviewEntry's identity is (excel_row, kind), folding per-area detail into one entry per row per kind]. Own freeze-and-supersede triple `dismissal_version`/`is_current`/`dismissed_at` + `dismissed_by`; `description` = copy-forward match guard; `is_finalized` DECLARED but INERT [mirrors BoQ Cell Pricing -- Slice 6 wires enforcement]. A dismissal HIDES a strip entry WITHOUT changing its condition [an ACKNOWLEDGMENT, not a fix]; one-current ENDPOINT-enforced in pricing.py [`save_cell_dismissal`/`get_sheet_dismissals`], bare-stub controller. ADDITIVE -- never mutates the committed tier), `BoQ Cell Reconciliation Choice` (Cluster B -- the per-CELL formula-vs-document CHOICE layer; standalone istable=0, track_changes=1, autoname `hash` (#1652; older rows keep `BRCC-` names); identity = boq/sheet_name VERBATIM/excel_row/**col_letter**/committed_version [PER-CELL -- carries col_letter, the difference from the per-ROW BoQ Cell Dismissal]. `choice` Select of TWO tokens keep_document/take_formula; "unset" = the ABSENCE of a current record [the default -> the DOCUMENT value wins per D1]. Own freeze-and-supersede triple `choice_version`/`is_current`/`chosen_at` + `chosen_by`; `description` = copy-forward match guard; `is_finalized` DECLARED but INERT [mirrors BoQ Cell Pricing]. One-current ENDPOINT-enforced in pricing.py [`save_cell_reconciliation_choice`/`get_sheet_reconciliation_choices`], bare-stub controller. ADDITIVE -- never mutates the committed tier). (No separate audit doctype — audit goes through `Nirmaan Versions` per §7 of the BoQ handover doc / decisions log).

---

## BoQ pricing-editor rules (full)

The current load-bearing rules live in `boq-pricing-editor.md`; it wins on any conflict with this section.

**BoQ pricing-editor quick rules (full detail: plan "## Phase 5 Pricing Editor -- slice detail"):**
- **Single-editor lock:** deterministic PK `sha1(boq \x00 sheet_name \x00 int(version))`; reject marker `BOQ_PRICING_LOCKED`; `LOCK_STALE_SECONDS = 120` (2-min expiry, refreshed by a holder save or a ~30 s client heartbeat; `release` frees it and `broadcast_lock_changed` publishes changes -- ADR-0011); acquire-on-first-edit; a lock REJECT mutates NOTHING (the acquire slots after the cell-resolve + before any freeze/insert). `api/boq/wizard/pricing_lock.py` `acquire_or_refresh`.
- **Priceability gate (§6, a DELIBERATE recorded loosening of "server always rejects"; ASYMMETRIC since the Preamble qty-bearing slice):** a rate is editable iff **override OR `node_type == "Line Item"` (ALWAYS) OR (`node_type == "Preamble"` AND the row is QTY-BEARING)**. **The Preamble/Line-Item asymmetry is owner-locked** (a zero-qty Line Item is a valid rate-only line -> editable; a zero-qty Preamble -- nearly all Preambles -- is read-only). "Other" (and a null node_type) is non-priceable. **QTY-BEARING here = "qty ANYWHERE" ("Definition A"): the scalar qty OR any per-area qty is finite non-zero -- DELIBERATELY LOOSER than `priceability.isPriceableLine` (which restricts to a RATE-COLUMN area; that drives the flags/priced-count/rollup). The two definitions coexist ON PURPOSE -- the gate answers "can I edit this row?", the flags answer "does THIS area need a rate?" -- do NOT align them.** REJECT-by-default / ACCEPT-on-asserted-override (`allow_non_priceable`, unlocking BOTH a zero-qty Preamble AND a non-priceable type), enforced BOTH frontend (`PricingGrid.isRateEditableRow` / `isRowQtyBearing` -- a self-contained `isNonZeroNum` copy in PricingGrid, NOT imported from priceability, to keep the one-way dependency) and server (`save_cell_price`: `_node_is_qty_bearing` reads the node's scalar `qty` [now fetched by `_resolve_committed_cell`] + its `BOQ Node Qty By Area` children, the child read firing ONLY for a Preamble-without-override). The override-priced "needs review" anomaly is DERIVABLE (`priced && !priceable`) -- NO marker field on BoQ Cell Pricing (the amber marker still keys on `isPriceableType` TYPE, so an override-priced zero-qty Preamble renders emerald not amber -- a known cosmetic nuance, not a gate defect). Phased build (Phase 0 → 7) — don't implement Phase N+1 functionality while working in Phase N. Phase 2 sub-phase split: 2a → 2b.1a → 2b.1b → 2b.2 (A1, A2, A3, B) → 2c.
- **Amount-formula builder F1 (BACKEND storage, plan §"Formula Builder F1"):** NEW doctype **`BoQ Cell Amount Formula`** (per-COLUMN, per-committed-version; autoname `BAMF-.YY.-.#####`; mirrors BoQ Cell Pricing's freeze-and-supersede triple `formula_version`/`is_current`/`defined_at` + `is_finalized`). Identity = (boq, sheet_name VERBATIM #152, committed_version, target_value_field, target_value_key, target_rate_subkey). **`target_value_key` NULL = the area-WILDCARD logical-column DEFAULT (or "scalar"); a concrete area = a PER-AREA OVERRIDE -- nullability IS the discriminator (no extra field).** `formula` = a token-tree JSON: operator `{op:"+"|"*",operands:[...]}` or leaf `{ref:{value_field,value_key,rate_subkey}}` -- **NO literal node** (literals barred); operand refs first-class (F2 builds the dep-graph without parsing). F1 STORES + SERVES only -- NO evaluation, NO cycle-check (both F2). Endpoints in `pricing.py`: `save_amount_formula` (AMOUNT-target gate via `_build_column_descriptors`; structural-validate; lock after target-resolve+validate, before freeze/insert; blank formula CLEARS) + `get_sheet_amount_formulas` + a `column_formulas` PER-COLUMN key merged into `get_priced_rows` (NOT per-row). The grid-display swap (F4) replaces `PricingGrid.findPairedRateDescriptor`; subtotal rollup (`pricingRollup.ts`) is a SEPARATE cross-row surface, untouched.
- **Mandatory amount-formula gate (plan §"Mandatory amount-formula gate"):** amount formulas are now **MANDATORY before pricing** -- this **REVERSES the F1-F4 "formula optional" property**. A rate is editable ONLY when the sheet is **formula-COMPLETE**: **every amount column has a declared covering formula**, per the per-COVERAGE predicate (an area-WILDCARD default `target_value_key=null` covers ALL its per-area columns sharing that (value_field, rate_subkey); a sheet with **zero** amount columns is **trivially complete**). The gate is **ABSOLUTE -- the `allow_non_priceable` override does NOT bypass it** (override loosens only the type/qty axis). Server: `pricing.py` `_sheet_formulas_complete(boq, sheet, version)` (over `_committed_amount_descriptors` + `_current_formula_records`) built on the SHARED `_formula_target_matches_column` primitive (the override-or-wildcard rule, also now backing `save_amount_formula`'s target-gate -- one source of truth, via `_formula_covers`). The throw (`title="Formulas incomplete"`) sits in `save_cell_price` **AFTER `_resolve_committed_cell`** and **OUTSIDE/BEFORE the `if not _coerce_bool(allow_non_priceable):` block** (so override can't skip it) and BEFORE the lock/freeze/insert (**reject-mutates-nothing**). `save_amount_formula` is **NOT** gated (declaration must work while rates are locked). Frontend: `priceability.areFormulasComplete(columnDescriptors, columnFormulas)` (REUSES `pickFormula` -- the SAME resolution `evaluateAmountCell` uses, no drift) -> a per-SHEET boolean ANDed into the grid's rate gate **OUTSIDE `isRateEditableRow`** (`onSaveRate && formulasComplete && isRateDescriptor(d) && isRateEditableRow(row, override)`) + added to `pricingRowPropsAreEqual` (memo-safe), plus a "Declare amount formulas to enable rate entry." banner. **MAGNITUDE (intended):** existing canonical sheets with zero/partial formulas are rate-LOCKED until declared (145 Electrical 1/2, HVAC 1/2, Fire Fitting 0/2, VRF 0/9 -> locked; 145 FAS 0-amount-cols + 150 low side 1/1 -> editable; VRF's 9 per-area cols unlock via ONE wildcard default per kind). Backend test_pricing 104->110 (the 7 fixture-pricing classes declare covering formulas in setUpClass via `_declare_fixture_amount_formulas`); frontend vitest 226->235.
- **Acknowledge dismiss layer (Slice 4b-ACKNOWLEDGE, plan §"Phase 5 Slice 4b-ACKNOWLEDGE"):** NEW doctype **`BoQ Cell Dismissal`** (per-ROW + `flag_kind` discriminator -- see the doctype list above). Endpoints in `pricing.py`: **`save_cell_dismissal`** (mirrors `save_row_remark` -- resolve committed row [no priceability gate], lock-on-write, freeze-and-supersede; `dismissed` truthy [HTTP-coerced] -> freeze prior current for (row, flag_kind) + insert fresh current; `dismissed` falsy -> freeze only, insert nothing [the un-dismiss / "show again"]) + **`get_sheet_dismissals`** + an additive sheet-level **`dismissals`** key on `get_priced_rows` (a flat `[{excel_row, flag_kind}, ...]`, like `column_formulas` -- NOT merged per-row; the strip turns it into an O(1) set keyed `"<flag_kind>:<excel_row>"`). **RE-ARM (D3, the load-bearing rule):** a SUCCESSFUL `save_cell_price` freezes (is_current=0, NEVER deletes -- D4) the row's current dismissals for the four COMPUTED kinds, **EXCLUDING `remark`** (a remark dismissal survives a rate edit); the re-arm sits AFTER the price insert + BEFORE the single commit, so it fires ONLY on success (every reject path -- cell-resolve / priceability / lock -- threw earlier and mutated nothing). The read returns only is_current=1, so a re-armed dismissal vanishes from BOTH the active and the show-all view. Frontend: `priceability.ts` pure helpers (`dismissalKey`/`buildDismissedKeySet`/`isEntryDismissed`/`filterActiveReviewEntries`) + `SheetPricingPage` active/show-all strip filter + toggle + per-entry "Looks OK"/"Restore" action; `ReviewEntry` UNCHANGED.
- **Formula-vs-document reconciliation (Cluster B, plan §"Cluster B"):** NEW doctype **`BoQ Cell Reconciliation Choice`** (per-CELL + `col_letter` -- see the doctype list above). Endpoints in `pricing.py`: **`save_cell_reconciliation_choice`** (mirrors `save_cell_dismissal` -- resolve committed row [no priceability gate], lock-on-write, freeze-and-supersede; `choice` in {keep_document, take_formula} -> freeze prior + insert; blank/None/"unset" -> freeze only, insert nothing [the CLEAR]) + **`get_sheet_reconciliation_choices`** + a flat per-CELL **`reconciliation_choices`** key on `get_priced_rows` (`[{excel_row, col_letter, choice}, ...]`). **D1 default = DOCUMENT** (an unset divergent cell uses the committed amount in BOTH grid + rollup). **D3 SURGICAL re-arm:** a successful `save_cell_price` clears the current choice ONLY for amount cells on THAT row whose formula REFERENCES the edited rate operand -- `_rearm_cell_recon_choices` resolves the edited rate's descriptor by col_letter, then `_amount_col_depends_on_rate` (the operand-walk: `_pick_formula_record` override>wildcard + `_bind_ref` wildcard->area + transitive amount-refs-amount, cycle-guarded) decides per amount column; placed AFTER the price insert + the dismissal re-arm, BEFORE the single commit. `save_amount_formula` also re-arms: `_rearm_column_recon_choices` clears every choice on the formula target's covered columns on BOTH the SAVE and the CLEAR path (a formula remove clears silently). A re-commit orphans old choices by version (no code). Reject-mutates-nothing throughout. **The SHARED operand helpers (`_committed_descriptors`/`_bind_ref`/`_pick_formula_record`/`_amount_col_depends_on_rate`) mirror the frontend `amountFormula` precedence/binding -- kept in sync, not imported.** Frontend: a NEW pure leaf `reconcile.ts` (`amountsEqual` [the SHARED tolerance, also reused by `pricingRollup`'s integrity guard], `amountsDiffer`, `resolveDivergence` [D1], `buildReconChoiceMap`); divergence fires ONLY on `cell.kind === "value"`; the grid `ReconcileBadge` (violet pill + chooser, muted when resolved) + a "divergence" `ReviewEntry` kind + `priceability.buildDivergenceEntries` + the rollup thread (chosen value resolved ONCE in `rowOwnAmount`). Server = the real boundary, client = UX.

---

## BoQ Upload Worker -- auto-guess prefill (Step 10.5)

After `boq_doc.insert()` (Step 10, which assigns child-row names), the worker runs a prefill step for every **Pending** sheet draft:

1. `reader.detect_header_row(sheet_name)` — heuristic keyword-scoring scan of the first 15 rows; returns `int | None`.
2. If a row is found: `auto_guess_sheet_config(reader, sheet_name, header_row)` from `nirmaan_stack.services.boq_parser._auto_guess`. Returns a `SheetConfig` Pydantic model.
3. `frappe.db.set_value("BoQ Sheet Draft", draft.name, "sheet_config", json.dumps(detected.model_dump()))` — writes the full SheetConfig (including `column_role_map`) as JSON.

**Failure-isolation rule (enforced by try/except):** an exception in step 1, 2, or 3 calls `frappe.log_error()` and leaves `sheet_config = None` for that sheet. The upload never fails because of a bad auto-guess. This is intentional: the wizard spoke's sparkle UX handles wrong guesses; a failed guess falls back to the empty-panel behavior.

**Pending-only scope:** Hidden and Skip sheets (marked by the worker itself based on sheet visibility) are skipped entirely — `detect_header_row` is never called for them.

**Read path:** `useFrappeGetDoc("BOQs", boqName)` returns the full doc including the prefilled `sheet_config` on each child row. The frontend's `SheetConfigPanel` reads `draft.sheet_config` and shows sparkle on all pre-filled fields.

---

## Wizard Endpoints Reference

All wizard endpoints live in `nirmaan_stack/api/boq/wizard/`. All use `@frappe.whitelist(methods=["POST"])`, return `{"status": "saved"}`, call `frappe.db.commit()` after `frappe.db.set_value`.

**`update_sheet_draft.py`** (feat 5cdbbd16 + b14e9015) -- 5 functions:

- `set_sheet_status(boq_name, sheet_name, status)` -- sets `wizard_status` on the matching `BoQ Sheet Draft` child row. Allowed values (direct): Pending, Hidden, Reviewed, Skip, Parse failed. "General specs" is REJECTED here; caller must use `set_general_specs_sheet` instead (backend never writes "General specs" to wizard_status; frontend derives the badge from the pointer). URL: `/api/method/nirmaan_stack.api.boq.wizard.update_sheet_draft.set_sheet_status`

- `set_sheet_label(boq_name, sheet_name, label)` -- sets/clears the optional `sheet_label` Data field. label=None or "" both clear. URL: `/api/method/nirmaan_stack.api.boq.wizard.update_sheet_draft.set_sheet_label`

- `set_general_specs_sheet(boq_name, sheet_name_or_none)` -- (Slice 2c) designates / un-designates a sheet as general-specs using replace-all child-table semantics: designating removes all existing `BoQ General Specs Sheet` child rows and inserts one new row; un-designating (None or "") removes all rows. Backend writes child-table membership ONLY -- does NOT touch `wizard_status` on any draft row (M2.23 unchanged). Frontend derives "General specs" badge from the child table and handles warn-and-confirm. Un-designation removes the child row (preamble_text is re-extractable on re-parse). Full multi-select (additive) semantics are Slice 2b. URL: `/api/method/nirmaan_stack.api.boq.wizard.update_sheet_draft.set_general_specs_sheet`

- `set_sheet_config(boq_name, sheet_name, sheet_config)` -- (feat b14e9015) writes per-sheet parser config JSON blob to `BoQ Sheet Draft.sheet_config`. Accepts dict or JSON string. Single JSON blob by design (wizard-internal; M3.18/§6.3). URL: `/api/method/nirmaan_stack.api.boq.wizard.update_sheet_draft.set_sheet_config`

- `set_sheet_work_packages(boq_name, sheet_name, work_headers)` -- (feat b14e9015) replace-all assignment of Work Headers to a sheet's `work_packages` child table. `work_headers` is a list of Work Headers docnames (or JSON-string list). Validates ALL docnames before any write; rejects entire call if any are missing (no partial write). URL: `/api/method/nirmaan_stack.api.boq.wizard.update_sheet_draft.set_sheet_work_packages`

**`wizard_status` enum (7 values on `BoQ Sheet Draft`):** blank / Pending / Hidden / Reviewed / Skip / General specs / Parse failed / Parsed. "Parse failed" has no writer until Module 5 (deliberate parse pass). "General specs" is never written directly to this field; it is derived by the frontend from `BOQs.general_specs_sheets` child table (set membership on `source_sheet_name`). "Parsed" is written by the parse-run worker (Slice 2) after a successful parse pass; `assemble_mapping_config` treats it identically to "Reviewed" -- both include the sheet as a data parse target with its saved `sheet_config` blob.

**Schema fields (Module 2a + Module 3 Slice 3a + Slice 2c):**
- `BoQ Sheet Draft.sheet_label` -- Data, optional. Human-reference label for Skip sheets. No parser coupling.
- `BoQ Sheet Draft.work_packages` -- Table, options "BoQ Sheet Work Package". Multi-link to Work Headers. REPLACES the former single-Link `work_package` field (renamed + converted in feat b14e9015). FRONTEND NOTE: `boqTypes.ts` still has `work_package?: string | null` -- a later frontend slice must update to `work_packages: BoQSheetWorkPackage[]`.
- `BoQ Sheet Draft.sheet_config` -- JSON, optional. Per-sheet parser config blob (header_row, header_row_count, column_role_map, area_dimensions, etc.). Written by `set_sheet_config`; consumed by parse pass. Never query cross-sheet; always treat as opaque blob outside the wizard.
- `BOQs.general_specs_sheets` -- Table, options "BoQ General Specs Sheet", in `parser_metadata_section`. REPLACES the removed scalars `BOQs.general_specs_sheet` (Data) + `BOQs.master_preamble` (Long Text) (Slice 2c, feat b5381c0c). Multiple general-specs sheets per workbook are now supported (M2.16 one-per-workbook constraint dropped). New child doctype path: `nirmaan_stack/nirmaan_stack/doctype/boq_general_specs_sheet/`.
- `BoQ Sheet Draft.parse_failure_category` / `parse_failure_reason` / `parse_failure_at` -- (Slice 1a, reactive #166, feat e4b1fefc) the durable per-sheet parse-failure REASON. `parse_failure_category` Select (`""`/`Config stale`/`Parser error`/`Insert error` -- the three IN-SCOPE failures ONLY; non-failures never set it); `parse_failure_reason` Small Text (the specific why -- the validation exc for STALE, a concise message + an `(ref: Error Log <name>)` handle for crashes); `parse_failure_at` Datetime read_only. ADDITIVE: written WITHOUT touching `wizard_status` (STALE: via `_record_parse_failure`, fields-only; PARSER/INSERT: folded into the existing `"Parse failed"` `_set_draft_status(extra_fields=...)`). CLEARED on a successful parse (folded into the `"Parsed"` write). Read by a LATER frontend hub-card notice slice (not built). Done-event payload UNCHANGED.
- `BoQ Sheet Draft.commit_failure_reason` / `commit_failure_at` -- (Slice F1, feat 5c095b34) the durable per-sheet COMMIT-failure stamp -- the commit-side analog of `parse_failure_*`. A PAIR, NO category Select (commit exceptions are heterogeneous/freeform, already flattened to one string by `_commit_failure_reason`). `commit_failure_reason` Small Text; `commit_failure_at` Datetime read_only. ADDITIVE: written WITHOUT touching `wizard_status` via `_record_commit_failure` (verbatim-#152 child lookup, `set_value` both fields `update_modified=False`). WRITTEN in `commit_boq`'s per-sheet `except` AFTER the mandatory `frappe.db.rollback()` + with its OWN explicit `frappe.db.commit()` (the rollback-then-write-then-commit ordering is load-bearing -- see `commit_pipeline.py` ref below). CLEARED on a successful commit via `_clear_commit_failure` folded into `_commit_one_sheet`'s trailing commit. Read by a LATER frontend hub-card "needs attention" slice (F2, not built). The `{committed, failed}` envelope is UNCHANGED (the fields are an additive superset of `failed[]`).

**New child doctype BoQ General Specs Sheet (Slice 2c, feat b5381c0c):**
- Path: `nirmaan_stack/nirmaan_stack/doctype/boq_general_specs_sheet/`
- `istable=1`, module "Nirmaan Stack", permissions [], engine InnoDB. Two fields: `source_sheet_name` (Data, reqd=1) + `preamble_text` (Long Text, read_only=1).
- Data model: BOQs -> BoQ General Specs Sheet (one level deep -- serializes on `useFrappeGetDoc("BOQs", ...)`).
- Migration: `v3_0/migrate_general_specs_to_child_table` reads old scalar columns via raw SQL + inserts child rows idempotently. Old DB columns dropped manually post-migration.

**New child doctype BoQ Sheet Work Package (feat b14e9015):**
- Path: `nirmaan_stack/nirmaan_stack/doctype/boq_sheet_work_package/`
- `istable=1`, one field: `work_header` Link -> "Work Headers" (reqd=1).
- NAMING TRAP: target doctype is "Work Headers" (NOT "Work Packages"). The legacy field was named `work_package` but it always pointed at "Work Headers" (the sub-category doctype).
- Python class: `BoQSheetWorkPackage(Document): pass`.
- Data model: BOQs -> BoQ Sheet Draft -> BoQ Sheet Work Package (two levels of child table nesting).

**WP propagation to Review + Pricing (2026-07-06, `feature/boq-upload-enhancements`):** WP was saved to the draft grandchild but never surfaced downstream. Root cause was stage-specific: **Review** already had it (`get_review_rows` returns `work_packages`) but the FE never rendered it; **Pricing** had a 3-link break. FIX: (1) **commit-drop bug** -- `_write_committed_boq_sheet` looped `draft.work_packages`, an un-hydrated GRANDCHILD off `get_doc("BOQs")` (Frappe hydrates one level deep only) -> always empty, so committed `BoQ Sheet.work_packages` never filled (0 test coverage let it ship). Now reads the grandchild via `frappe.db.get_all("BoQ Sheet Work Package", {parent: draft.name, parenttype: "BoQ Sheet Draft", parentfield: "work_packages"}, order_by="idx asc")` -- CAPTURE-ONLY. (2) **read exposure** -- `get_committed_rows` + `get_priced_rows` now return `work_packages: [<work_header>,...]` (committed `BoQ Sheet` child, read directly; `[]` when uncommitted/grid-only). `GetPricedRowsResponse.work_packages` added (boqTypes.ts). Two `get_committed_rows` contract-shape tests in `test_review_screen.py` updated to include the new key; `test_commit_pipeline.py` T8 asserts the carry-through. (3) **FE** -- per-sheet "WP …" badge rendered in Review + Pricing headers (HEADER-LEVEL only, never a row prop -> row memos untouched). Model is PER-SHEET, frozen snapshot at the committed version. **BACKFILL:** `patches/v3_0/backfill_committed_sheet_work_packages.py` (idempotent, `is_current=1` only, fresh-install-guarded, verbatim sheet_name #152, direct child-row insert) copies the current draft WP onto already-committed sheets; ran on dev 2026-07-06 = 193/255 filled.

**Child-row update idiom:** `frappe.db.get_value("BoQ Sheet Draft", {"parent": boq_name, "parenttype": "BOQs", "sheet_name": sheet_name}, "name")` to find child_name, then `frappe.db.set_value("BoQ Sheet Draft", child_name, field, value)`.

**Read path (sheet drafts):** no custom read endpoint. `useFrappeGetDoc("BOQs", boqName)` returns full doc including all `sheet_drafts` child rows.

**`sheet_preview.py`** (feat bf1a2e64, Slice 3b-i; + get_sheet_preview_full feat 196ed765) -- 2 functions:

- `get_sheet_preview(boq_name, sheet_name, start_row=1, end_row=40)` -- values-only windowed preview of raw cell data for one sheet. `@frappe.whitelist()` bare (read; callable via GET / useFrappeGetCall). Coerces start_row/end_row to int; guards start_row>=1, end_row>=start_row; clamps window silently to 200 rows max. Fetches the BoQ file from S3 via `_fetch_boq_file_to_tempfile` (URL-param key extraction + `S3Operations.read_file_from_s3`), opens with `openpyxl.load_workbook(path, data_only=True, read_only=True)` (~0.56s on a 7.65 MB file -- does NOT use BoqReader which takes ~27s due to double-open + merged-cell pre-scan), and reads the requested row window. VERBATIM sheet_name matching. Returns `{sheet_name, start_row, end_row_requested, rows: [{row_number, cells: {col_letter: value}}], returned_count, has_more}`. `has_more` derived from `ws.max_row` (dimension metadata). Tempfile always unlinked in a `finally` block. URL: `/api/method/nirmaan_stack.api.boq.wizard.sheet_preview.get_sheet_preview`

- `get_sheet_preview_full(boq_name, sheet_name)` -- (feat 196ed765) ADDITIVE single-pass full-sheet read: fetches + opens the workbook ONCE and iterates row 1 .. `ws.max_row` (None-safe -- read_only sheets with no `<dimension>` tag still iterate to the end) with NO 200-row cap. `@frappe.whitelist()` bare. REUSES the existing helpers verbatim (`_fetch_boq_file_to_tempfile`, `_to_json_serializable`, `get_column_letter`) and the IDENTICAL per-row skip logic (skip all-EmptyCell padding rows via `next((c.row...), None)`; skip EmptyCells within a kept row via `hasattr(cell,"column")`), so `rows` is BYTE-IDENTICAL to concatenating every windowed `get_sheet_preview` call over the same sheet (locked by `test_byte_identity_to_windowed_path`). VERBATIM sheet_name (#152). Same guards as `get_sheet_preview` (missing args / BOQs-not-found / empty source_file_url / sheet-not-in-workbook). Tempfile + workbook closed in a `finally`. Returns `{sheet_name, rows: [{row_number, cells: {col_letter: value}}], returned_count, has_more: False}` -- `has_more` always False (a full read has nothing beyond), kept only so the response stays type-compatible with `get_sheet_preview` for the v2 frontend; `start_row`/`end_row_requested` omitted (no window). PURPOSE: replace SheetSearchView's slow windowed loop (one S3 fetch + workbook open PER 200-row window, ~30s on a 1001-row sheet). `get_sheet_preview` is UNCHANGED -- still serves SheetSpokePage's on-demand 40-row pagination. NO frontend consumer yet -- the SheetSearchView switch is deferred to the "SheetSearchView v2" slice (bundled with column-widths/wrap + click-to-select, so the certified component is re-certified ONCE); live perf proof lands there. URL: `/api/method/nirmaan_stack.api.boq.wizard.sheet_preview.get_sheet_preview_full`

**`parse_run.py`** (Phase-1 Slice 1 + Slice 2) -- pure helpers + background worker + endpoint:

- `assemble_mapping_config(boq_name, force_reparse=False)` -- reads BOQs doc + BoQ Sheet Draft child rows, builds a `MappingConfig` Pydantic model for the parser orchestrator. Returns `(MappingConfig, not_eligible: list[str])`. Routing (in order, Slice 2c updated): (1) `general_specs_sheets` set membership -> `treat_as="master_preamble"` -- checked FIRST, outranks wizard_status (a Skip sheet in the child table must win); (2) Hidden/Skip -> `SheetConfig(skip=True)`; (3) Reviewed/Parsed with valid blob -> data sheet; (4) Pending/Parse-failed/blank/Reviewed-without-blob/Parsed-Check-Done -> `not_eligible`. Raises `frappe.ValidationError` if BOQ not found or no eligible sheets remain. `GlobalSettings` always defaults (no per-BoQ override). **IMPORTANT:** Injects `raw["sheet_name"] = sheet_name` before `SheetConfig.model_validate(raw)` in Rule 3 -- production wizard blobs omit `sheet_name`; without this injection all Reviewed sheets fall into `not_eligible`. **FORCE RE-PARSE (`force_reparse`, Force Re-parse backend slice):** when `force_reparse=True`, Rule 3 ALSO admits `"Parsed Check Done"` sheets (`if status in {"Reviewed","Parsed"} or (force_reparse and status == "Parsed Check Done")`) -- on the SAME terms as Rule 3 (valid sheet_config blob still required; empty/invalid-blob sub-gates still apply). **CONVENTION future work MUST respect: `"Parsed Check Done"` is parse-eligible ONLY under this flag** -- with `force_reparse=False` (the default, and the normal parse path) it stays in `not_eligible` byte-for-byte as before, so force-reparse can never leak into normal parsing. Scope is `"Parsed Check Done"` ONLY; `"Parse failed"` is NOT widened. A successful re-parse drops the sheet back to `"Parsed"` (Option A, worker status-set line unchanged) and DELETES the prior BoQ Review Rows (discarding human edits/remarks by design).

- `_validate_sheet_blob(blob, sheet_name) -> Exception | None` + `_stale_empty_reason(status)` / `_stale_invalid_reason(exc)` (Slice 1b, feat 32e31a2a) -- the SHARED config-staleness gate + reason vocabulary. `_validate_sheet_blob` returns None if the stored `sheet_config` blob validates as a `SheetConfig`, else the validation/parse Exception; it INJECTS `sheet_name` (production 6-key blobs omit it -- without injection EVERY blob false-positives) and catches a malformed/non-dict blob. It is the SINGLE SOURCE OF TRUTH for "does this saved config still validate", called by BOTH `assemble_mapping_config` Rule 3 (reactive parse-drop / 1a) and `get_stale_sheets` (proactive read / 1b), so the two never diverge; the reason builders make their messages byte-identical. (Rule 3's success path re-validates only to obtain the `SheetConfig` object -- behaviour-identical.)

- `get_stale_sheets(boq_name)` -- `@frappe.whitelist()` bare (READ-ONLY, GET-capable; Slice 1b, proactive #166). Flags sheets whose saved config no longer validates BEFORE a parse is triggered (validate-on-read; ZERO schema -- no stamp/fingerprint/migration). Returns `{"stale_sheets": [{"sheet_name" [VERBATIM #152], "reason"}, ...]}`. ROUTING PARITY with `assemble_mapping_config` (no new gating): general-specs pointer / Hidden / Skip never stale; Pending / Parse failed / Finalized / blank are not data sheets here (UNCONFIGURED != stale -- no cry-wolf; gate = `status in _RULE3_BASE_STATUSES` = {Config Done, Parsed}, i.e. force_reparse=False read semantics -- Finalized is NOT flagged on a normal read); Config Done / Parsed with a non-empty invalid blob -> stale (reason = validation detail via `_stale_invalid_reason`); Config Done / Parsed with an empty blob -> stale (mirrors 1a's empty-on-done, reason via `_stale_empty_reason`). PURE READ -- writes NOTHING (no set_value/insert/save/commit). Guard mirrors `run_parse`. Composes with 1a (same validation, two triggers; shared helper => identical verdict + reason; a test asserts byte-for-byte parity vs the 1a reactive stamp). URL: `/api/method/nirmaan_stack.api.boq.wizard.parse_run.get_stale_sheets`

- `flatten_resolved_row(resolved_row, sheet_name, row_index)` -- maps a parser `ResolvedRow` + nested `ClassifiedRow` to a flat dict of BoQ Review Row field values. JSON fields returned as Python objects (list/dict), NOT pre-serialized strings. CAVEAT: Frappe rejects Python lists for JSON fieldtype (`get_valid_dict` "cannot be a list"). Callers must `json.dumps()` the four list-JSON fields before `doc.insert()` -- see `_LIST_JSON_FIELDS` module constant. Dict-type JSON fields (`qty_by_area`, `amount_by_area`, `rate_by_area`, `append_notes_raw`) can be passed as Python dicts. **SENTINEL WRITES (agreement #54, both halves now applied):** writes `parent_index=-1` for root rows (None parent → -1) AND `human_parent=-1` for ALL rows (no human override at parse time). Both are required: Frappe coerces unset Int fields to 0, and 0 is a valid row index. `resolve_effective` treats `human_parent >= 0` as a real override -- without the explicit `-1`, every parsed row falsely reports effective_parent_index=0 (flat tree). Fix landed in Slice B1.1b-fix-A.

- `flatten_parsed_boq(parsed_boq, boq_name)` -- iterates `ParsedBoq.sheets`, calls `flatten_resolved_row` per row, injects `boq=boq_name`. `master_preamble` (treat_as="master_preamble") sheets produce no rows. Returns `list[dict]`.

- `run_parse(boq_name, sheet_names=None, force_reparse=False, op_id)` -- `@frappe.whitelist(methods=["POST"])`. Starts `_run_parse_worker` as a **background operation** (ADR 0047; spec #1654, #1668): kind `boq_parse`, `services/background_ops.start` with the browser-made `op_id`, `queue="long"`, 600 s from when it starts running; the reply is the operation's status record (the hub follows it with `api/background_ops.get_status`). The same user repeating an `op_id` gets the existing record back. `sheet_names=None` parses all eligible Reviewed/Parsed sheets; `sheet_names=[...]` parses only the named subset (per-sheet re-parse). `force_reparse` (HTTP string `"true"/"1"/"yes"` coerced to bool; default False) is threaded to `_run_parse_worker` -> `assemble_mapping_config` and makes `"Parsed Check Done"` sheets eligible (Force Re-parse backend slice -- see `assemble_mapping_config` above); the frontend sets it only for a deliberate, warned re-parse (a later frontend slice wires the button). Claims `BOQs.parse_in_progress=1` (set only when clear, #1660) with `parse_job_id` = the operation id, in the request's commit, which also queues the operation; a failed queue call ends the operation failed and the next start heals the flag after `operation_marker.ENQUEUE_GRACE_SEC`. URL: `/api/method/nirmaan_stack.api.boq.wizard.parse_run.run_parse`

- `_run_parse_worker(boq_name, sheet_names=None, force_reparse=False)` -- the parse operation's work (runs as its owner under `background_ops.run`); the parse itself is `_parse`. Fetches workbook from S3 or local (derives real `.xlsm`/`.xlsx` extension from URL). Calls `assemble_mapping_config` -> `parse_boq` -> per-sheet delete-then-insert loop (applying `_LIST_JSON_FIELDS` pre-serialization). Per-sheet failure: rollback to the sheet's own savepoint (`_SHEET_SAVEPOINT`, #1657: a database error aborts the whole transaction, so without it one sheet's error failed every sheet) + compensating delete + set `Parse failed` + continue. Global `parse_boq` failure: all eligible sheets -> `Parse failed` (committed) + the operation ends failed. Stamps `BOQs.parsed_at` on any success. **TWO READ-SITES for general-specs (Slice 2c):** Read-site 1 in `assemble_mapping_config` (routing); Read-site 2 in `_run_parse_worker` Step 5 (gates "mark Parsed" -- general-specs sheets never receive "Parsed" status). Step 6 write-loop: for each (sheet_name, preamble_text) in `parsed.master_preambles`, delete-then-insert child row (replace semantics, falsy-skip per row). Commits, starts each parsed sheet's check, then returns its result. Releases `parse_in_progress` / `parse_job_id` / the per-sheet markers on every exit in its own commit (`_release_parse_state`), but only while `parse_job_id` still names its own operation. Does NOT touch `BOQs.wizard_state`.

**`_LIST_JSON_FIELDS` module constant** -- `frozenset` of the 3 list-type JSON fields that must be pre-serialized via `json.dumps()` before `doc.insert()`: `attached_notes`, `classifier_warnings`, `preamble_candidate_signals`. (`validation_warnings` was REMOVED 2026-06-25 -- field deleted from the `BoQ Review Row` doctype; the orphaned DB column may persist since Frappe does not auto-drop.) Authoritative source for `_run_parse_worker` and `test_parse_run._insert_rows`. `edit_log` (Slice A) is the 5th list-JSON field on BoQ Review Row but is NOT in `_LIST_JSON_FIELDS` (that constant is parse-worker scope only); `edit_log` is handled by `save_review_edit` directly. Do NOT add dict-type fields here.

**The parse operation's outcome** (#1668; the `boq:parse_run_done` event, its `get_parse_status` poll and the `boq_parse_status` key are gone). Finished `result`: `{status: "success", boq_name, parsed_sheets, not_parsed_sheets, failed_sheets, checks, revision_carry?}` (`checks` = `{sheet_name: op_id}` of the check started per parsed sheet), or `{status: "nothing_to_parse", boq_name}` when no sheet was eligible (the hub's neutral notice). A failure ends the operation **failed** in the hub's words: `MISSING_FILE_MESSAGE`, `FETCH_FAILED_MESSAGE`, `PARSE_FAILED_MESSAGE`, `INTERNAL_MESSAGE` (anything unexpected: rolled back, logged as "BoQ parse worker: unhandled error", then ended failed).

**`general_specs_sheets` empty guard (Slice 2c)** -- `assemble_mapping_config` builds `general_specs_sheet_names: set[str]` from child rows (`row.source_sheet_name for row in boq_doc.general_specs_sheets or []`). An empty child table produces an empty set; set membership check `sheet_name in general_specs_sheet_names` is safely False. `ParsedBoq.master_preambles: dict[str,str]` -- replaces `master_preamble: str|None`. Empty dict = no general-specs sheets parsed this run (does not blank existing child rows -- falsy-skip per row is preserved).

**`commit_gate.py`** (Phase 5 Slice 2, feat b93ec41c) -- the READ-ONLY commit-eligibility gate. SEPARATE from parse-eligibility (does NOT import/reuse/consult `assemble_mapping_config` / `force_reparse` -- the parser treats "Finalized" as not_eligible by default; the commit gate is the opposite, Finalized is exactly what commits). 2 functions:

- `compute_committable_sheets(sheet_drafts, general_specs_sheet_names)` -- PURE helper (no DB; accepts Frappe child docs / `frappe._dict` / plain dicts via a `_get` shim; preserves input order). Returns `list[dict]` of `{"sheet_name", "disposition"}`. RULE: general-specs-designated (membership in `general_specs_sheet_names`) -> disposition `"general_specs"`; else `wizard_status == "Finalized"` -> `"finalized"`; else NOT eligible (blank / Pending / Hidden / Config Done / Skip / Parse failed / Parsed). PRECEDENCE: general-specs outranks Finalized on overlap (mirrors `assemble_mapping_config` Rule 1). The disposition tells the Slice-3 pipeline which write path to use.

- `get_committable_sheets(boq_name)` -- `@frappe.whitelist()` bare (READ-ONLY). Loads `BOQs.sheet_drafts` + the `BOQs.general_specs_sheets` pointer (general-specs = POINTER membership on `source_sheet_name`, NOT `wizard_status == "General specs"` which is never literally stored), applies the pure helper. Returns `{"committable_sheets": [{"sheet_name", "disposition"}, ...]}`. Missing/unknown BoQ -> `frappe.throw`. URL: `/api/method/nirmaan_stack.api.boq.wizard.commit_gate.get_committable_sheets`

- `get_committed_state(boq_name)` -- (Phase 5 Slice 4a, feat 964e14d0) `@frappe.whitelist()` bare (READ-ONLY). The per-sheet CURRENT committed-state read for the Slice-4b hub UI (committed badge + timestamp, "Committed: N" footer count, last-committed date/time in the commit modal). Sourced from the **`BoQ Committed Sheet Grid`** tier -- the authoritative `committed_at` source (written for BOTH dispositions, anchors the shared `commit_version`, one `is_current=1` row per (boq, source_sheet_name) by the pipeline's freeze-and-supersede invariant). Same missing/unknown-BoQ guard as `get_committable_sheets` (`frappe.throw` "boq_name is required." / "BOQs '...' not found."). Queries `frappe.get_all("BoQ Committed Sheet Grid", filters={"boq", "is_current": 1}, fields=["source_sheet_name", "committed_at", "commit_version"])` and maps each current row to `{"sheet_name": <source_sheet_name VERBATIM #152>, "committed_at": <Datetime|None>, "commit_version": int}`. Returns `{"committed_state": [...]}`; empty when nothing committed. SEPARATE from `get_committable_sheets` (eligibility) -- the modal needs BOTH (eligibility + committed-state). PURE read (no set_value/insert/save/commit). No dedup logic (the one-current invariant is pipeline-enforced). `test_commit_gate` 13 -> 18 (+5: current state, superseded-excluded, verbatim trailing space, empty case, unknown-BoQ throws). URL: `/api/method/nirmaan_stack.api.boq.wizard.commit_gate.get_committed_state`. **CONSUMED by the frontend (Phase 5 Slice 4b, feat 53645ab7):** the BoQ hub now wires the commit UI onto this read + the existing `commit_boq` -- a "Commit" footer button -> a checklist modal (`CommitDialog.tsx`) of `get_committable_sheets` rows that fires `commit_boq` (POST, `sheet_subset`=ordered ticked list) with a one-step re-commit warning (naming already-committed sheets + their last-committed date/time from this endpoint), a per-card "Committed" badge + timestamp, and a hub "Committed: N" tally. Frontend-only; committed-ness stays a separate marker, NOT a `wizard_status`. Full detail in frontend/CLAUDE.md + plans/boq-upload-plan.md "Phase 5 Slice 4b". **Phase 5 Slice 3d (in-editor sheet tabs, feat pending) -- ADDITIVE `sheet_order`:** the per-sheet entry now also carries `sheet_order` (workbook tab order) so the pricing editor's tab strip lists sheets in workbook order. `sheet_order` is NOT on the queried `BoQ Committed Sheet Grid` tier -- it lives on the committed `BoQ Sheet` tier (written by the commit pipeline for both dispositions). It is sourced via a SECOND lookup `frappe.get_all("BoQ Sheet", filters={"boq", "is_current": 1}, fields=["sheet_name", "sheet_order"])` -> a `{sheet_name: sheet_order}` dict joined on the committed sheet identity (sheet_name VERBATIM #152); `None` when no current BoQ Sheet matches (defensive). The result is `.sort`ed by `(sheet_order is None, sheet_order or 0, sheet_name)` -> workbook order, None last, name tiebreak. PURELY ADDITIVE (existing keys/shape unchanged; the hub maps committedMap by sheet_name + does not assume order -> UNCHANGED, its TenderingDialog list is just now in workbook order). NO migrate (query field-add; sheet_order already exists on BoQ Sheet). `test_commit_gate` 18 -> 19 (+1 `TestGetCommittedStateOrdering`: out-of-order seed -> ordered + shape includes sheet_order). **General-specs faithful-grid view (feat pending) -- ADDITIVE `sheet_disposition`:** the per-sheet entry now ALSO carries `sheet_disposition` (grid_only / grid_and_nodes -- the commit-time discriminator, set on `BoQ Committed Sheet Grid` at commit). Added to the grid-tier `fields=[...]` + the return dict (purely additive). Lets the pricing editor fork a grid-only general-specs sheet to a read-only faithful-grid view. `test_commit_gate` 19 -> 20 (+1 `TestGetCommittedStateDisposition`).

**`commit_pipeline.py`** (Phase 5 Slice 3a, feat pending) -- the combined commit shell + grid write-body. The FIRST writer of REAL parsed BoQ data into the committed schema. Single public endpoint:

- `commit_boq(boq_name, sheet_subset)` -- `@frappe.whitelist(methods=["POST"])`. Commits a subset of a BoQ's sheets. SERVER-SIDE GATE RE-CHECK: every sheet in `sheet_subset` MUST be in the LIVE `compute_committable_sheets` set (same general-specs pointer read the gate uses) or the whole call throws BEFORE any file fetch / write -- the caller's subset is never trusted. `sheet_subset` accepts a JSON-string list or a Python list; empty/missing throws. SINGLE-OPEN: one `_fetch_boq_file_to_tempfile` + one `openpyxl.load_workbook`, then loop the sheets, each grid built by the SHARED `sheet_preview._extract_grid_rows(ws)` inside the one open workbook (no per-sheet re-open, no whitelisted-endpoint loop). **PER-SHEET FAILURE ISOLATION (Phase 5 Slice 5, feat 09714041):** the per-sheet loop wraps each sheet in `try/except` -- catch-rollback-continue-and-report (was propagate-and-abort). On a sheet failure it calls **`frappe.db.rollback()` (MANDATORY -- catching the exception SUPPRESSES Frappe's request-level rollback, so without it the failed sheet's freeze-before-write [prior `is_current` set to 0] + partial new writes stay pending and the NEXT sheet's `frappe.db.commit()` FLUSHES them, ORPHANING the sheet -- prior frozen, new incomplete, NO `is_current=1` version; a test proves T2 FAILS if the rollback line is removed)**, records `{sheet_name, reason}` in a new `failed[]` (`reason` via `_commit_failure_reason(e)` -- best-effort HTML-stripped message + safe fallback, never empty), `frappe.log_error`s the traceback, and continues. **DURABLE PERSISTENCE (Slice F1, feat 5c095b34):** immediately AFTER that mandatory `frappe.db.rollback()` the except calls `_record_commit_failure(boq, sheet, reason)` (`set_value` `commit_failure_reason`/`commit_failure_at` on the draft, `update_modified=False`) THEN an explicit `frappe.db.commit()` -- the rollback-then-write-then-commit ORDER is load-bearing: the write is AFTER the rollback so it survives it, the explicit commit is REQUIRED because `commit_boq` has NO trailing commit (a LAST-sheet failure would otherwise be lost), and the draft is a DIFFERENT doctype from the rolled-back tiers so the stamp cannot re-flush a rolled-back tier write (T2 orphan-prevention preserved). The success path's `_commit_one_sheet` CLEARS the stamp via `_clear_commit_failure` folded into its trailing commit. **MIXED STATE is a valid outcome** (some committed + some failed); NO all-or-nothing wrapper; earlier committed sheets are durable (commit-per-sheet boundary UNCHANGED). The sheet-not-in-workbook check is now INSIDE the per-sheet try (a genuinely-absent eligible sheet -> `failed[]`, loop continues); the UPFRONT gate re-check STAYS a whole-call throw (eligibility is a precondition, not a runtime failure). Returns `{"boq_name", "committed": [{sheet_name, disposition, sheet_disposition, grid_name, boq_sheet_name, commit_version, row_count, froze_prior, froze_prior_sheet, node_count, froze_nodes}, ...], "failed": [{sheet_name, reason}, ...]}` (`failed` is `[]` on full success -- the key is always present). URL: `/api/method/nirmaan_stack.api.boq.wizard.commit_pipeline.commit_boq`. **CONSUMED by the frontend (Phase 5 Slice 5 frontend, feat ab4a390b):** after `commit_boq` resolves, the hub surfaces the `{committed, failed}` envelope in an acknowledge-only `CommitResultsModal` (mirrors the parse-completion modal -- single OK) enumerating the committed sheets (with version) and the failed sheets (with reason); mixed outcomes are normal. `CommitDialog` hands the envelope up via `onCommitted(result)`; the hub stores it, fires the Slice-4b mutates, and opens the modal. Frontend detail in frontend/CLAUDE.md + plans/boq-upload-plan.md "Phase 5 Slice 5 (frontend)".
- Internal write-body (`_commit_one_sheet` -> `_write_grid` + `_write_committed_boq_sheet` + `_commit_node_tree`): PER-SHEET transaction (one trailing `frappe.db.commit()` per sheet, NO savepoints -- the app-wide pattern). ONE SHARED `commit_version` per (boq, sheet) = `_next_commit_version` (grid max+1) covers grid+sheet+nodes. `_write_grid` -- VERBATIM (#152) `source_sheet_name`; `is_current=1`; `committed_at`; prior current frozen -> 0 via `_current_names` + `set_value`. `_write_committed_boq_sheet` (Slice 3b -- FREEZE-AND-SUPERSEDE, 3a's raw-delete RETIRED) -- freezes the prior current BoQ Sheet via `frappe.db.set_value(is_current=0)` (NOT doc.save() -- the list-valued `area_dimensions` would re-serialize and hit get_valid_dict; see gotcha) then INSERTS a fresh current under the shared version; COLUMN-CONFIG SNAPSHOT from the draft's `sheet_config` (`column_role_map`/`column_headers`/`area_dimensions` json.dumps'd, + `header_row`/`header_row_count`/`treat_as`); `sheet_order`/`sheet_label`/`work_packages` carried; `treat_as` = master_preamble (general_specs) / data (finalized); returns (new_name, prior_current_names). `_commit_node_tree` (Slice 3b, FINALIZED only) -- freezes prior nodes (attached to the frozen prior sheet[s], `set_value` is_current=0), reads review rows + `resolve_effective`, maps preamble/line_item -> nodes (the other 4 classifications grid-only), TWO-PASS write (pass1 insert parent-less with list-JSON fields NULL; pass2 set parent_node + doc.save() in ancestor-depth order; pass3 set_value the list-JSON fields attached_notes/edit_log), per-area child explosion via `_explode_area_children` (dual-shape, never downgrade). Returns {node_count, froze_nodes}. **LEVEL-LESS PREAMBLE GUARD (post-dogfood fix):** a real >=1 level (override or parser) is used unchanged; a level-less preamble (no override, no >=1 level) gets a level computed ONCE per sheet by `_compute_levelless_preamble_levels` -- WITH children -> `max(0, min(child effective-level) - 1)` (shallowest child wins; line-item children = level 0); CHILDLESS -> the sheet's shallowest DEFINED preamble level, else 0. (`_real_preamble_level(d)` is the shared level-less test.) The old flat default of 1 broke trees where a child was also level 1; the controller constraint relaxed >=1 -> >=0 to allow level 0.
- DISPOSITION MAPPING (ties to the gate, NOT re-derived): `_DISPOSITION_TO_SHEET_DISPOSITION` general_specs->grid_only, finalized->grid_and_nodes; `_DISPOSITION_TO_TREAT_AS` general_specs->master_preamble, finalized->data.
- **`_current_names(doctype, boq, name_field, value)` (Slice 3b)** -- the ONE centralized is-current accessor across all three committed tiers (grid:`source_sheet_name`, BoQ Sheet:`sheet_name`, BOQ Nodes:`sheet`); returns is_current=1 row names (value VERBATIM #152). One helper, three callers.
- **`_explode_area_children(qty_ba, rate_ba, amount_ba)` (Slice 3b) -- DUAL-SHAPE, NEVER DOWNGRADE (owner-locked):** qty_by_area always flat {area:float}->child.qty (defaults 0.0 when an area is absent from qty but present in rate/amount -- child.qty is reqd=1); rate_by_area NESTED {supply_rate,install_rate,combined_rate}->each on its own child column, FLAT scalar->combined_rate ONLY; amount_by_area NESTED {supply,install,total}->supply_amount/install_amount/total_amount each, FLAT scalar->total_amount ONLY. area_name = dict key verbatim. The real corpus is FLAT; the current parser emits NESTED -- both handled (recon's nested-only assumption was wrong).
- **`_reconcile_node_tree(...)` + `_reconcile_grid(...)` (Slice 2, feat 01c7dbaf) -- OUTPUT-FIDELITY commit round-trip check.** Run on every per-sheet commit (node-tier INLINE at `_commit_node_tree` tail; grid-tier from `_commit_one_sheet`) BEFORE the per-sheet `frappe.db.commit()`. Verify ONLY that the value each transform PRODUCED was COPIED to the DB faithfully -- NOT logic-correctness (validity/coherence = tendering, OUT OF SCOPE). COPIED fields: `stored == transform(review-row source)` (reusing the in-hand `node_rows`, no re-query). DERIVED (exactly two): `parent_node == name_by_idx.get(eff_parent_by_idx.get(idx))` (captured eff-parent map, NOT re-running resolve_effective) and `level == docs_by_idx[idx].level` (captured in-memory doc; a thin tripwire). Numerics rounded to `frappe.get_precision` (money 2dp / qty 3dp). On divergence `frappe.throw` -> commit_boq's Slice-5 per-sheet isolation routes it to `failed[]` (rollback + reason), isolation boundary UNCHANGED. Suppress-set encoded (blank-qty=0, placeholder desc, flat-stays-flat, gen-specs 0 nodes, minted id + versioning + path + boq excluded, note/Other money-null, -1 sentinel, bool coercion). Helper trio `_text_eq`/`_json_eq`/`_node_type_for` + the `_NODE_MONEY_SOURCE` word-reversal map support the compare.

**Shared single-open helper `sheet_preview._extract_grid_rows(ws, min_row=1, max_row=None)`** (Slice 3a) -- the ONE worksheet->rows transform (`{row_number, cells:{col_letter:value}}`, EmptyCell skip logic, `_to_json_serializable` values). Extracted from the previously-welded/duplicated loop in `get_sheet_preview` + `get_sheet_preview_full`; BOTH now call it (byte-identity test green -> behavior-preserving), AND `commit_pipeline` calls it so the previewed grid and the committed grid can never silently diverge. `max_row=None` -> whole sheet.

**GOTCHA -- list-valued JSON field + doc.save()/delete_doc (Slice 3a pin; amended 3b):** a JSON field holding a Python LIST (e.g. `BoQ Sheet.area_dimensions`, or BOQ Nodes' `attached_notes`/`edit_log`) can be INSERTED via `json.dumps()` (string passes `get_valid_dict`) but Frappe parses it back to a list on load, so any later `doc.save()` OR `delete_doc` (whose as_json archive calls `get_valid_dict`) THROWS "cannot be a list". MITIGATIONS in use: (1) to FREEZE/flip a field on an existing such doc, use `frappe.db.set_value(...)` (targeted column write, bypasses full-doc serialization) -- this is how 3b freezes the prior BoQ Sheet's `is_current` (the 3a raw-`delete` of the BoQ Sheet is RETIRED -- the sheet is now VERSIONED/frozen, not deleted); (2) to WRITE a list-JSON field while still needing a later `doc.save()`, defer the list field to a post-save `set_value(json.dumps(...))` and keep it NULL across the save (3b's node two-pass leaves attached_notes/edit_log null through pass-2 save, writes them in pass 3). Reads must tolerate the parsed form (`frappe.parse_json(v) if isinstance(v, str) else v`). Dict-valued JSON (e.g. `append_notes_raw`, grid `cells`) is fine -- only LISTs trip the wall.

**New top-level doctype: BoQ Review Row** (Phase-1 Slice 1):
- Path: `nirmaan_stack/nirmaan_stack/doctype/boq_review_row/`. Autoname `hash` (#1656, ADR 0048; rows from before keep their `BOQRR-YY-#####` names). `track_changes=1`.
- Role: transient per-row store for one parse-run's output. One row per resolved parser row per parse pass. NOT the committed output (that goes to BOQ Nodes in a later phase); meant for human review + approval before rows become canonical.
- Links section: `boq` (Link->BOQs, reqd, indexed), `sheet_name` (Data, reqd).
- Position section: `source_row_number`, `row_index`, `level`, `parent_index`, `attached_to_index` (Int); `classification`, `path` (Data, read-only+indexed).
- Classifier metadata: `promoted_from_line_item` / `needs_classification_review` (Check); `preamble_level_override` / `preamble_candidate_score` (Int); `review_reason` (Data); `preamble_candidate_signals` (JSON list).
- Content: `sl_no_value` / `unit` / `make_model` (Data); `description` (Text, global search); `is_rate_only` / `is_synthetic` (Check).
- Quantities/Rates/Amounts: `qty_total` / `rate_supply` / `rate_install` / `rate_combined` / `amount_total` / `amount_supply` / `amount_install` (Float).
- JSON dict fields (pass as Python dicts): `qty_by_area`, `amount_by_area`, `rate_by_area`, `append_notes_raw`.
- JSON list fields (must pre-serialize via `json.dumps()` before insert): `attached_notes`, `classifier_warnings`, `preamble_candidate_signals`, `edit_log` (Slice A addition). (`validation_warnings` removed 2026-06-25.)
- Notes section: `row_notes` (Text).
- Object-per-flag distinction: `needs_classification_review` + `review_reason` are ResolvedRow-level flags (set by hierarchy post-pass); `classifier_warnings` + `preamble_candidate_*` are ClassifiedRow-level signals (set during classification). Do NOT conflate them.
- Review edits (human layer, Slice A): `human_classification` (Data), `human_parent` (Int), `edit_log` (JSON list), `edited_by` (Data), `edited_at` (Datetime). `has_human_parent` DOES NOT EXIST (was retired in feat fff26abd -- see -1 sentinel below). `remarks` (Small Text, Slice C-v2c) also lives in this section but is NOT an edit field -- it is human-only annotation written ONLY by `save_review_remark`, never stamps edited_at/edit_log, and a remark-only row stays "Original". `flags_dismissed` (Check, default 0), `flags_dismissed_by` (Data, read-only), `flags_dismissed_at` (Datetime, read-only) (C-flag-dismissal) also live here but are NOT edit fields -- the per-row "Looks OK" acknowledgment, written ONLY by `dismiss_row_flags` (mirrors the remark bypass), cleared on any edit at the `_apply_and_save_row_edit` chokepoint, and a dismissed-only row stays "Original".
- **-1 sentinel convention (parent_index + human_parent):** Frappe coerces Int None->0 on insert and 0 is a valid row index, so None is unusable as a "no parent/no override" sentinel at the DB boundary. FIX: -1 is the sentinel. `flatten_resolved_row` writes -1 for root rows (None->-1). `save_review_edit` writes -1 when human_parent is cleared. `resolve_effective` translates both -1 AND None to Python None before computing effective values (`in (None, -1)` check), so all downstream tree/cycle/orphan logic (which uses None for root) is unchanged. `human_parent >= 0` (including 0) is a real human override. The Check field `has_human_parent` was redundant once -1 is the sentinel and has been removed from the schema.
- **wizard_status 9 values on BoQ Sheet Draft (renamed Slice A1):** blank / Pending / Hidden / **Config Done** (was "Reviewed") / Skip / General specs (derived, never stored) / Parse failed / Parsed / **Finalized** (was "Parsed Check Done"). `mark_sheet_parsed_check_done` writes "Finalized" directly (bypasses `set_sheet_status` which rejects it). The endpoint FUNCTION names (`mark_sheet_parsed_check_done` / `unmark_sheet_parsed_check_done`) are UNCHANGED -- only the status strings moved.

**`review_screen.py`** (Slice A, feat fff26abd) -- helpers + 3 endpoints in `nirmaan_stack/api/boq/wizard/review_screen.py`:

- `resolve_effective(row)` -- accepts Frappe Document / frappe._dict / plain dict. Computes effective_classification (human > parser) and effective_parent_index (-1/None sentinel translation; human_parent >= 0 is a real override). Returns dict with raw stored values + effective values. has_human_parent NOT included (retired). Authoritative source for the -1 sentinel.
- `check_structural_integrity(rows)` -- operates on EFFECTIVE values from resolve_effective. Three checks: ORPHAN (line_item with effective_parent=None), LINE_ITEM_AS_PARENT, CYCLE. Returns list of break dicts (empty = clean). Does NOT modify input rows.
- `append_edit_log_entry(existing_log, field, from_val, to_val, user, reason=None, area=None, rate_subkey=None)` -- appends `{field,from,to,by,at,reason[,area][,rate_subkey]}` to the log list. `reason` (Slice C-v1, trailing optional) is always present for a uniform shape; value None when not supplied. `area`/`rate_subkey` (Slice C-v2d, trailing optional) are added to the entry ONLY when not None -- flat-field entries omit them entirely, so old entries stay valid (no composite field string). Handles list/JSON-string/None input. Returns new list (does not mutate input). Caller must json.dumps() before save.
- `get_review_rows(boq_name, sheet_name)` -- `@frappe.whitelist()` bare (GET-capable). Returns `{rows: [...with effective values...], work_packages: [...], column_descriptors: [...]}`. JSON list/dict fields returned as parsed Python objects. `column_descriptors` (Slice B1.1a, feat 58d2ed44): one entry per mapped display column compiled from `sheet_config.column_role_map`; each entry: `{col, role, area, value_field, value_key, rate_subkey}`. Non-display roles `{ignore, reference_images}` excluded (append-to-notes-as-columns slice: `append_to_notes` is NO LONGER excluded -- it now emits one descriptor per append-column with `value_field="append_notes_raw"`, `value_key=sheet_config.column_headers.get(col, col)` [header-else-letter, matching the parser-stored key], `area=None`, `rate_subkey=None`). Absent/empty sheet_config -> `[]`. Sorted by Excel column order (len, lexical). URL: `/api/method/nirmaan_stack.api.boq.wizard.review_screen.get_review_rows`
- `save_review_edit(boq_name, sheet_name, row_index, field, value, reason=None, area=None, rate_subkey=None)` -- `@frappe.whitelist(methods=["POST"])`. FLAT-field path (area is None): editable fields human_classification, human_parent, qty_total, rate_supply, rate_install, rate_combined, amount_total, amount_supply, amount_install (numeric, float-coerced), and unit, make_model (text, stored verbatim -- Slice C-v2b); three apply-branches: _HUMAN_FIELDS (setattr / -1 clear), _TEXT_FIELDS (setattr string, NO float coercion; blank clears to None), else numeric float() path; description and row_notes are NOT editable. Cycle-guard + self-parent guard for human_parent. **PER-AREA path (Slice C-v2d -- when `area` is supplied):** `field` is one of qty_by_area / amount_by_area / rate_by_area (the `_AREA_JSON_FIELDS` set, gated SEPARATELY from `_ALLOWED_EDIT_FIELDS`); `area` names the cell; **the NESTED two-hop fields `_NESTED_AREA_FIELDS = {rate_by_area, amount_by_area}` (amount joined in Slice 2b) each require `rate_subkey`** validated against the PER-FIELD legal set via `_NESTED_FIELD_LEGAL_SUBKEYS` (rate_by_area -> `_LEGAL_RATE_SUBKEYS` = supply_rate/install_rate/combined_rate; amount_by_area -> `_LEGAL_AMOUNT_SUBKEYS` = supply/install/total; both `frozenset(_RATE_ROLE_TO_KIND.values())` / `frozenset(_AMOUNT_ROLE_TO_KIND.values())`, reused from the parser, not copied). `qty_by_area` is the only FLAT one-hop field (`_FLAT_AREA_FIELDS = {qty_by_area}`). **Slice 2b naming debt:** the wire/edit-log key is `rate_subkey` for BOTH nested fields -- for amount it carries the amount kind (accepted Phase-4 misnomer, not renamed). The two-hop write sets ONE inner kind and leaves the area's other kinds + the other areas intact (the B2 anti-corruption guarantee). **C4 (owner-locked):** a per-area edit does NOT recompute the row scalar amount_total -- it stays as parsed (the 2a derivation rule runs at PARSE time only; the future tendering module owns calculations). **GUARD (Slice C-v2d-fix):** the sent `area` is validated against the SHEET'S defined areas (`sheet_config.area_dimensions` via new helper `_get_sheet_area_dimensions(boq_name, sheet_name)`, sheet_name VERBATIM), NOT this row's existing dict keys -- a defined-but-empty area is a valid value-edit target, so the dict key is CREATED if absent (flat `dict[area]=v` / nested `dict[area][rate_subkey]=v`, from=None for a newly-created key); an UNDEFINED area -> throw "not a defined area for this sheet", a sheet with no area_dimensions -> throw "no defined areas" (fail loudly, no permissive fallback). Read-modify-write: blank value -> 0.0 with the key KEPT (never deleted); whole dict BARE-assigned back (NO json.dumps -- proven round-trip). A per-area edit IS a real data edit: stamps edited_by/edited_at, appends a STRUCTURED edit_log entry carrying area (+ rate_subkey). Validation rejects undefined-area / no-area-dimensions / missing-rate_subkey / illegal-rate_subkey / non-per-area-field-with-area. Both paths: appends to edit_log, pre-serializes _RESAVE_LIST_JSON_FIELDS before doc.save() (Defect-1 fix -- the reason the per-area write EXTENDS this endpoint rather than adding a new path). `reason` (Slice C-v1, blank->None) stored on the entry. Returns `{ok, row_index, field, from, to, edited_at, effective, area, rate_subkey}` (area/rate_subkey None on the flat path; edited_at added Slice C-v1). URL: `/api/method/nirmaan_stack.api.boq.wizard.review_screen.save_review_edit`
- `save_review_remark(boq_name, sheet_name, row_index, remark)` -- `@frappe.whitelist(methods=["POST"])` (Slice C-v2c). The SEPARATE remark write path: writes ONLY the `remarks` field (Small Text) via `frappe.db.set_value` (NOT `doc.save`), so it NEVER stamps `edited_at`, NEVER appends `edit_log`, and NEVER calls append_edit_log_entry -- a row carrying only a remark stays "Original" (the frontend's edited provenance keys off edited_at / edit_log). A remark is annotation, not a data edit; there is NO remark history (latest wins). Blank/whitespace-only normalizes to None (clears). 250-char hard guard (`_REMARK_MAX_LEN=250` -- was 500, lowered in Slice C-v2c-polish; `frappe.throw` if exceeded) so the cap holds even if the frontend is bypassed. `sheet_name` matched VERBATIM (#152). Returns `{ok, row_index, remarks}`. `remarks` is also added to the `get_review_rows` all_fields list so it rides the per-row payload (read path). URL: `/api/method/nirmaan_stack.api.boq.wizard.review_screen.save_review_remark`
- `dismiss_row_flags(boq_name, sheet_name, row_index, dismissed)` -- `@frappe.whitelist(methods=["POST"])` (C-flag-dismissal). The per-row "Looks OK" dismissal write path. MIRRORS `save_review_remark`: writes ONLY `flags_dismissed` / `flags_dismissed_by` / `flags_dismissed_at` via `frappe.db.set_value` (NOT `doc.save`, NOT the `_apply_and_save_row_edit` chokepoint), so it NEVER stamps `edited_at`, NEVER appends `edit_log`, NEVER touches `human_*` -- a row that is only dismissed stays "Original" (frontend provenance keys off edited_at / edit_log). `dismissed` truthy (HTTP `"1"/"true"/"yes"` coerced) -> `flags_dismissed=1` + by=`frappe.session.user` + at=`frappe.utils.now()`; falsy -> all three cleared (supports a future un-dismiss + the edit-reopen symmetry, though no UI un-dismiss ships). A dismissal is an ACKNOWLEDGMENT, not a data edit; it does NOT touch `_compute_advisory_flags` (flags stay computed-fresh -- orthogonal). `sheet_name` matched VERBATIM (#152). Returns `{flags_dismissed: 0|1}`. The 3 fields are also added to `get_review_rows` all_fields (read path). **EDIT RE-OPENS (decision 3a):** any data edit clears the dismissal at the `_apply_and_save_row_edit` chokepoint (ONE insertion: `doc.flags_dismissed=0` + by/at=None alongside the provenance stamp), covering BOTH save_review_edit AND save_review_restructure. A REMARK does NOT re-open (save_review_remark bypasses the chokepoint -- intentional). Re-parse wipes it free (delete+recreate -> the Check defaults 0; NO parse-worker change). URL: `/api/method/nirmaan_stack.api.boq.wizard.review_screen.dismiss_row_flags`
- `mark_sheet_parsed_check_done(boq_name, sheet_name, confirm=False)` -- `@frappe.whitelist(methods=["POST"])`. Step 1: run check_structural_integrity. Step 2a: breaks exist + confirm=False -> return `{ok:False, breaks:[...]}` (warn-and-confirm gate). Step 2b: clean or confirm=True -> set wizard_status="Parsed Check Done" directly (bypasses set_sheet_status). Returns `{ok, status, overridden}`. **PRECONDITION (Slice D1):** after locating the child row + BEFORE the integrity compute, reads `wizard_status`: already "Parsed Check Done" -> throw "already marked"; not "Parsed" -> throw "Only a sheet with status 'Parsed' can be marked ... Current status: {status}." (the endpoint had NO status check before D1 -- it stamped unconditionally). Response shapes unchanged. URL: `/api/method/nirmaan_stack.api.boq.wizard.review_screen.mark_sheet_parsed_check_done`
- `unmark_sheet_parsed_check_done(boq_name, sheet_name)` -- `@frappe.whitelist(methods=["POST"])` (Slice D1). The inverse of mark: reverts a checked sheet to "Parsed", lifting the read-only freeze. Precondition: current status == "Parsed Check Done" else throw ("Only a sheet marked 'Parsed Check Done' can be un-marked. Current status: {status}."). No integrity check (going backward is always allowed). Writes `set_value(... "Parsed")` + commit directly -- deliberately bypasses `set_sheet_status`, which rejects "Parsed" (`_DIRECT_SET_STATUSES` excludes it). Returns `{ok: True, status: "Parsed"}`. URL: `/api/method/nirmaan_stack.api.boq.wizard.review_screen.unmark_sheet_parsed_check_done`
- **Read-only freeze (Slice D1) -- `_get_sheet_wizard_status(boq_name, sheet_name)` + `_guard_sheet_not_frozen(boq_name, sheet_name)`:** module-level helpers. `_get_sheet_wizard_status` returns the BoQ Sheet Draft `wizard_status` via one `frappe.db.get_value` (same parent/parenttype/sheet_name filter mark uses; sheet_name VERBATIM #152). `_guard_sheet_not_frozen` throws the single `_FROZEN_WRITE_MESSAGE` ("This sheet is marked 'Parsed Check Done' and is read-only. Un-mark it to make changes.") iff the status is "Parsed Check Done". The guard is called in EACH of the four write endpoints (`save_review_edit`, `save_review_restructure`, `save_review_remark`, `dismiss_row_flags`) immediately AFTER the BOQs-exists guard and BEFORE any doc-locate / validation / write -- so a frozen sheet short-circuits before any work (in `save_review_edit` this precedes the expensive whole-sheet cycle-guard). PURELY ADDITIVE: a sheet NOT at "Parsed Check Done" passes through byte-for-byte unchanged (backwards-compat). The FRONTEND `readOnly` gating is the first line of defence; this guard is the durable backstop.
- `get_structural_breaks(boq_name, sheet_name)` -- `@frappe.whitelist()` bare (GET-capable, Slice B1, feat 0683f7b9). Read-only: fetches minimal row fields + calls `check_structural_integrity`. Returns `{"breaks": [...]}`. Does NOT write, does NOT change `wizard_status`. Dedicated display contract for the review screen (B2 flag overlay). URL: `/api/method/nirmaan_stack.api.boq.wizard.review_screen.get_structural_breaks`
- `_apply_and_save_row_edit(doc, boq_name, sheet_name, field, value, area=None, rate_subkey=None, reason=None, user=None, set_root=False)` -- (Slice 1b-alpha, feat f7761415) MODULE-LEVEL shared write helper extracted from `save_review_edit`. Applies one field-change to an ALREADY-LOADED BoQ Review Row doc + appends the edit_log entry + stamps provenance + re-serializes the list-JSON siblings + `doc.save()` -- but DOES NOT commit. **Save-inside / commit-outside is the atomicity boundary:** under one request transaction N per-row saves all roll back if a later row throws, and the caller's single trailing `frappe.db.commit()` makes a batch all-or-nothing. Callers own ALL per-call validation (the human_classification assignable check, the human_parent self-parent/target-exists/cycle-guard -- the cycle-guard is whole-sheet/whole-batch and CANNOT be per-row), the doc LOAD, and the commit. `save_review_edit` now calls this (its observable behaviour is unchanged except the assignable narrowing below). **`set_root` kwarg (human-root chokepoint):** for `field="human_parent"`, set_root=True writes the human-root override (`human_is_root=1` AND `human_parent=-1`, case c); else value>=0 -> `human_parent=value` + `human_is_root=0` (case a), value None -> `human_parent=-1` + `human_is_root=0` (case b). This is the SINGLE place the consistency invariant (root XOR row-override -- they can never coexist) is enforced.
- `save_review_restructure(boq_name, sheet_name, row_index, new_classification, child_moves=None, reason=None, row_new_parent=None)` -- (Slice 1b-alpha, feat f7761415; `row_new_parent` added Slice 1b-beta2, feat 1ed9d3b7) `@frappe.whitelist(methods=["POST"])`. ATOMIC reclassify-one-row + reparent-its-children (+ optionally the row ITSELF) in ONE commit (the restructure backend for the 1b-beta/1b-beta2 modal). **Path A:** the caller sends a FULLY-RESOLVED plan; the backend VALIDATES + WRITES, it does NOT compute placement. `child_moves` is a dict (or JSON string of a dict) `{child_row_index: new_parent_index}`; `-1` = move to top-level/root. **`row_new_parent` (1b-beta2, OPTIONAL):** None/omitted = the reclassified ROW's own parent is left untouched (byte-for-byte the pre-1b-beta2 behaviour for every existing caller); `-1` = move the row to top-level/root; an int = move it under that row. Validation (all per-call, BEFORE any write): required args; BOQ exists; row exists; `new_classification` in the ASSIGNABLE set (line_item/preamble/note/spacer -- subtotal_marker/header_repeat rejected as TARGETS, the FROM-but-not-TO rule); each child exists, its CURRENT effective parent IS row_index (cannot move a non-child), proposed parent is -1 or an existing row, not self-parented; `row_new_parent` (when not None) int-coerced, not self-parented (!= row_index), and != -1 must exist (mirrors the child / save_review_edit checks); **BATCH cycle-guard** -- build the whole-sheet effective-parent map, apply ALL moves AT ONCE **including the row's own move into the SAME `sim` map** (1b-beta2), then `_chain_has_cycle` per touched row against the COMBINED tree, where touched = the child-move keys PLUS `row_index` when `row_new_parent` is given (two individually-acyclic moves can form a cycle together; AND a pure row move with empty child_moves would run ZERO checks unless row_index is a check START-POINT -- THE silent-corruption trap this closes). `_chain_has_cycle` is UNCHANGED (the walk is general). Write: reclassify the target via the helper (one human_classification entry, carrying `reason`); **when `row_new_parent` is not None, ONE more helper call on the SAME `target_doc`** setting human_parent (`reason` = "row moved: row {N} reclassified to {cls}"; `-1` -> `set_root=True`, edit_log `to=None`; int -> human_parent=that row; two sequential helper calls on one in-memory doc are safe -- one commit covers both, a mid-block throw rolls back everything); each child via the helper (one human_parent entry, `reason` = "parent moved: row {N} reclassified to {cls}"; `-1` -> `set_root=True`, edit_log `to=None`); single `frappe.db.commit()` at the end. Returns `{ok, row_index, new_classification, children_moved, edited_at, row_moved}` (`row_moved` true iff `row_new_parent` was applied). **NOTE (test T7):** a literal "individually-acyclic joint-only" row+child cycle is mathematically IMPOSSIBLE here -- every child currently has effective parent == row_index, so reverting a child edge restores child->row and the row-move alone is already cyclic; the shared-sim guard is instead proven by a cycle-via-the-row paired with an innocent acyclic child move. URL: `/api/method/nirmaan_stack.api.boq.wizard.review_screen.save_review_restructure`

**Classification target vocab (Slice 1b-alpha):** `_VALID_CLASSIFICATIONS` (all 6 RowClassification literals) remains the FROM/read vocab. `_ASSIGNABLE_CLASSIFICATIONS` (line_item, preamble, note, spacer) is the STRICT SUBSET valid as a write TARGET. `subtotal_marker` and `header_repeat` are parser-only DETECTIONS -- valid existing/FROM states but never assignable. Applied to BOTH `save_review_restructure` and `save_review_edit`'s human_classification path.

**`human_is_root` (Slice 1b-alpha, BoQ Review Row Check field, default 0):** the human-root encoding (Option B). A SEPARATE Check field ORTHOGONAL to `human_parent` -- the -1 sentinel value space (#54: -1/None = no override, >=0 = override-to-row) is UNCHANGED. `resolve_effective` consults `human_is_root` FIRST: truthy -> `effective_parent_index = None` (root), skipping the human_parent_norm/parent_index_norm derivation; else the existing logic runs verbatim. **Consistency invariant** (enforced ONLY at the `_apply_and_save_row_edit` chokepoint): `human_is_root=1` => `human_parent=-1`; a `human_parent>=0` write clears `human_is_root` to 0. Purely additive -- NO data migration (a new Check defaults to 0, correct for every existing row, none of which are human-rooted). `human_is_root` is added to every fetch field-list that feeds `resolve_effective` (get_review_rows, get_structural_breaks, mark_sheet_parsed_check_done, and both cycle-guards) and to the resolve_effective return dict + the frontend ReviewRow type.

**`ai_suggested_is_root` (Slice AI-2d, BoQ Review Row Check field, default 0, read_only):** the AI analog of `human_is_root` -- the AI-layer root encoding. A SEPARATE Check ORTHOGONAL to `ai_suggested_parent` (whose -1 now means ONLY "no parent-index suggestion", never root). `resolve_effective` consults it as the THIRD layer of the four-layer parent precedence **human_is_root > human_parent > ai_suggested_is_root > ai_suggested_parent > parser**: when `ai_suggestion_status == "Accepted"` AND the flag is truthy, `effective_parent_index = None` (AI root), but ONLY below the human layer (a human_parent override or human_is_root still wins). `parse_ai_response` emits it (`suggested_parent: null` -> `ai_suggested_parent=-1` + `ai_suggested_is_root=True`, keeping parent_confidence); the AI-2c write-back stores it (root -> `ai_suggested_is_root=1`, `ai_suggested_parent=-1`) and resets it in `_AI_DEFAULTS`; (NOTE 2026-07-01: the AI/Gemini passes no longer OUTPUT a level -- `ai_suggested_level` / `gemini_suggested_level` are now the inert `-1` sentinel, dropped from `get_review_rows` + the frontend type; the real level is derived only at commit via `derive_effective_levels`, ADR-0009); it is in `_AI_FETCH_FIELDS` (the worker feeds rows into resolve_effective) and the resolve_effective return dict. This REPLACES the AI-2c interim that could not represent a root suggestion.

**Commit-preflight slice (branch `feature/boq-commit-preflight`, 2026-06-29):** commit validation moved BEFORE the destructive write. New module `api/boq/wizard/commit_validation.py` owns: the shared level helpers (`_real_preamble_level`; `_compute_levelless_preamble_levels` now returns `(assigned, level_warnings)` as DATA -- the old #22 `frappe.msgprint` is gone), the shared `derive_node_type_and_level` (called by BOTH the real commit `_build_node_pass1` AND the preflight plan-builder), `build_sheet_node_plan(boq, sheet)` (finalized review rows -> a pure node plan; NO frappe doc, NO insert, NO Excel/S3), `validate_node_plan(plan, declared_areas, sheet, level_warnings) -> {errors, warnings}`, the shared relaxed-#7 predicate `preamble_parent_ok`, and the whitelisted READ-ONLY endpoint `commit_preflight(boq_name, sheet_subset)` -> FROZEN `{per_sheet:[{sheet_name, disposition, errors:[finding], warnings:[finding]}]}` (general-specs -> 0/0, no node tree). A finding = `{kind, code, sheet_name, source_row_number, description, message, what_to_do, group_key, count}`, plain-English ("section heading"/"item", NOT Preamble/Line Item), `#20` grouped per area-name with `count`. The endpoint re-runs the live commit gate (`compute_committable_sheets`) and intersects the subset, so an ineligible sheet is silently dropped.
- **#7 RELAXED (ADR-0007):** `preamble_parent_ok(node_level, parent_node_type, parent_level)` -- a section heading deeper than L1 is OK iff its parent is a STRICTLY-shallower section heading (`parent_level < node_level`), not exactly `node_level-1`. The SAME function object is BOTH the durable `boq_nodes.validate` `frappe.throw` backstop AND the previewable preflight error -- they cannot diverge. Fixes the false-positive that hard-stopped a legitimately re-parented sheet (numbering-gap). #8 message also widened (fires for note-parents too).
- **Warnings 17/18/19/21 DELETED outright** (line-item-no-rate / node combined-rate / qty-by-area-sum / per-child combined-rate -- tendering-phase noise on a capture-only commit; `boq_node_qty_by_area.py` is now a validation-free no-op stub, its dispatch + import removed from `boq_nodes`). Warnings 15/16/20/22/orphan RELOCATED to `validate_node_plan` and REMOVED from the controllers/pipeline real-commit path -> **the real commit is now SILENT** (no msgprint toasts; the post-commit results modal is clean). Every hard `frappe.throw` structural guard is KEPT as the backstop.
- **PARITY INVARIANT (load-bearing):** the preflight and the real commit MUST feed `resolve_effective` IDENTICAL inputs or the preview diverges from the write. Both `commit_pipeline._REVIEW_ROW_FIELDS` and `commit_validation._PLAN_REVIEW_ROW_FIELDS` SPREAD the single shared constant `RESOLVE_EFFECTIVE_COMMIT_INPUT_FIELDS` (human > parser; **NO `ai_*`** -- an AI acceptance folds the accepted axis to `human_*`, so feeding `ai_*` would re-apply an UN-accepted AI suggestion on a partially-accepted row). Caught by an adversarial review; fixed + guarded by `test_commit_validation.TestPreflightCommitParity`. Tests: commit_validation 41, boq_nodes 75, commit_pipeline 49, review_screen 232 -- all green. Live backend E2E on BOQ-26-00021 (5 warnings, correct shape).

**Commit-preflight S2 -- review surfaces #7/#8 + fully-hard finalize gate (ADR-0008):** the review screen now catches the two structural errors it was blind to (#7 sub-heading level line-up, #8 item-under-note) via the SHARED validators, so review and commit can't diverge (review's `check_structural_integrity` already runs the same `ai_*`-free human>parser tree). `commit_validation.structural_errors_for_sheet(boq, sheet)` runs build_sheet_node_plan + validate_node_plan, keeps ONLY error findings (#7 `preamble_parent_level`, #8 `line_item_parent_not_preamble`), maps each to a review break `{type, row_index, source_row_number, parent_row_index, reason}` (`_STRUCTURAL_ERROR_REASON_BY_CODE`; `_finding_row_index` recovers row_index from the finding `group_key` `{code}:{row_index}` via rpartition -- neither code contains a colon); WARNINGS are dropped (review surfaces ERRORS ONLY). `review_screen.check_structural_integrity` now computes ONLY `cycle` (the narrow `line_item_as_parent` block REMOVED -- the shared #8 is a strict superset, also catching item-under-note/spacer). `get_structural_breaks` + `mark_sheet_parsed_check_done` MERGE `structural_errors_for_sheet(boq, sheet)` with the cycle breaks via a LAZY function-level import (commit_validation imports resolve_effective from review_screen at module load -> a module-level import would cycle). **FULLY-HARD finalize gate:** `mark_sheet_parsed_check_done` returns `{ok: False, breaks}` for ANY break REGARDLESS of `confirm` (the override path + the `overridden` flag RETIRED); finalize only when breaks empty -> a finalized sheet is guaranteed structurally committable. Advisory flags (orphan/parser/classifier) stay SOFT (the gate keys only on `breaks.length`). Commit-side controller throws + the preflight UNCHANGED (durable backstop). test_review_screen 232 -> 236; adversarial review clean (parity structural, lazy-import cycle-free, gate never reads confirm, no finalize bypass). Browser-verified on BOQ-26-00115.

## Revised BoQ entry (S2, ADR-0014 D1/D2, branch `feature/upload-revised-boq`)

`api/boq/wizard/revision.py` is the entry-surface owner for revisions:
- **`list_revisable_boqs(project)`** (whitelisted READ) — the picker source. Same project +
  `is_template_source=0`, **NO origin exclusion** (a committed revision is itself revisable —
  chains allowed), committed-ness via ONE `frappe.get_all("BoQ Committed Sheet Grid",
  {boq:["in",names], is_current:1}, distinct)` (the `commit_gate.get_committed_state` shape),
  `order_by uploaded_at desc`. Returns `{revisable:[{name,boq_name,version,uploaded_at}]}` —
  **filter, don't grey** (an empty list is the FE's signal to disable the Revise radio).
- **`_boq_has_committed_sheet(boq)`** — the committed-ness primitive.
- **`assert_revisable_source(source_boq, project)`** — the **single owning home** for D1
  eligibility (same project + ≥1 committed sheet), called by the upload endpoint. Distinct
  throws: not found / different project / not revisable.

`upload_file.upload_file(op_id)` (POST) starts the parse as a background operation
(`services/background_ops.start`, kind `boq_upload` or `boq_template_seed`, 600 s; #1665): its
record's result is the worker's return, `{status: "success", boq_name}` or `{status: "error",
error_code: "corrupted" | "zero_sheets"}`, and any other failure ends that operation failed.
It reads `source_boq` from the form, rejects it alongside
`is_template_source` ("conflicting flags"), and re-validates via `assert_revisable_source`
(defence-in-depth over the already-filtered picker). `_upload_file_worker(..., source_boq=None)`:
a revision stamps `origin="revision"` + `source_boq`, **reuses the original's `boq_name`** so the
origin-agnostic `boqs.py before_insert` bumps `version` to N+1, and **skips the entire
`sheet_drafts` seeding loop + the Step-10.5 auto-guess** (`if not source_boq:`). E/F
(corrupted / zero-sheet) validation is unchanged; the non-revision path is byte-identical.

**Emergent marker (no 8th schema field):** an unconfirmed revision is exactly `origin=="revision"`
AND an empty `sheet_drafts` — S3's `confirm_revision_mapping` does the seeding after the human
confirms the sheet mapping. Tests: `test_revision_entry.py` (17). ⚠️ Pre-existing, NOT S2:
`test_upload_file.py` carries 8 `tempfile_path` errors (its tests target a fetch-refactored worker
signature this branch never received) — unchanged by S2.

## Revised BoQ sheet-mapping (S3, #1100, ADR-0014 D3/D4)

**Pure services `services/boq_revision/` (ADR-0010 B1 — residence b1 holds at 0):**
- **`normalize.normalize_n2(text)`** — the SINGLE N2 home (trim + lowercase + `str.split()`
  whitespace/nbsp fold; NO punctuation/synonym folding). Mirrors `_auto_guess._normalize` so a key
  matched here equals the same text keyed by the parser. Shared by D3/D5/D6 — do NOT fork.
- **`sheet_match.propose_pairing(revised, committed)`** — N2 + **per-key, per-side** count-guard →
  `PairingProposal(pairings:[SheetPairing(sheet_name, proposed_source|None, status)], self_collision)`.
  A key that self-collides on EITHER side (incoming workbook self-collision like `'SUMMARY '`/`'Summary'`,
  or an ambiguous committed side) routes to human without blocking other sheets; strict 1:1 falls out.
  It only PROPOSES — the human confirms.

**Endpoints in `revision.py`:**
- **`get_revision_mapping_proposal(boq)`** (whitelisted READ) — guards `origin=="revision"`; reads the
  revised workbook's tab names via `_read_revised_tab_names` (the S3-safe `_fetch_boq_file_to_tempfile` +
  `openpyxl(read_only=True).sheetnames` pattern — never a local path from `file_url`); reads the original's
  CURRENT committed sheets from the GRID tier (`BoQ Committed Sheet Grid` `is_current=1`; `sheet_disposition
  =="grid_only"` ⇒ general_specs) — the same committed-ness source S2 uses; cheap carry `COUNT`s (`BoQ Cell
  Pricing` current / `BOQ Nodes` current with non-blank `human_classification`, no parse). Returns Zone-1
  (`project`, `boq_name`, `source_version`, `committed_at`, `committed_sheets`, `carry_counts`) + Zone-2
  (`revised_sheets` in tab order with `proposed_source`/`status`/`general_specs`, `self_collision`).
- **`confirm_revision_mapping(boq, mapping)`** (POST) — write-once guard (rejects when `sheet_drafts` already
  populated — a second confirm is refused, `source_sheet_name` never mutates); **re-reads the workbook**
  (authoritative tab set/order, robust to a stale screen); validates cover-all-tabs + strict 1:1 + every claim
  is a real committed sheet; then **seeds** each tab as a `Pending` `BoQ Sheet Draft` (VERBATIM `sheet_name`,
  tab-order `sheet_order`, `source_sheet_name` write-once on mapped tabs — the CROSS-DOC pointer). A mapped tab
  whose original is general-specs carries the designation into `general_specs_sheets` (keyed by THIS doc's OWN
  name #152, blank `preamble_text` — re-extracts at parse) unless opted out. **S4 (below) decides each mapped
  DATA sheet's config carry + `wizard_status`** (`Config Done` clean / `Pending` unsafe); New + gs + no-config
  sheets stay `Pending`. `commit()` after the single save. Returns `{"status":"saved","seeded":N,"dispositions":[…]}`.
  **Two `source_sheet_name` fields are DISTINCT:** the Draft one points at the original; the general_specs child
  one is this doc's own name.

Tests: `test_revision_mapping.py` (17) + `services/boq_revision/test_normalize.py` (10) + `test_sheet_match.py`
(9). No regressions.

## Revised BoQ config column-diff carry (S4, #1101, ADR-0014 D5)

At seeding, a matched **DATA** sheet's columns are diffed against the original's committed grid; a structurally
clean sheet lands `Config Done` carrying the original's rectified role map, anything unsafe lands `Pending`. The
**seed is ALWAYS the original's rectified role map for BOTH dispositions** — only `wizard_status` differs — and
removed-mapped **flags, never auto-clears** (the seed keeps the dangling role). **NO new schema:** the disposition
rides `wizard_status` + the seeded `sheet_config`.

- **Pure `services/boq_revision/column_diff.py`** (B1): `diff_columns(role_map, original_header_cells,
  original_universe, revised_header_cells, revised_universe) → ColumnDiffResult(disposition {clean|unsafe}, reasons,
  dangling_roles, description_set_changed)`. Full-row **N2** header guard (compare where BOTH non-blank — a shift /
  mid-sheet insert-or-delete lands different text under the same letter → unsafe), new-column (revised non-blank
  header ∉ original universe → unsafe), removed-**mapped** (role-map col ∉ revised universe → unsafe + dangling),
  removed-**unmapped** (silent), **no-baseline** (empty original header ⇒ can't certify clean → unsafe — covers a
  template-origin original whose committed grid was inverted from the role map, so it carries no header row). Also
  the pure `summarize_columns(rows, header_row_numbers) → (header_cells, universe)`, shared by both sides so the
  extraction never forks. **`column_headers` is DEAD DATA — never read;** the baseline is the committed GRID.
- **Impure `api/boq/wizard/revision_carry.py`** (split from `revision.py`): frozen `CommittedDataSheet`
  (6-key seed blob + role_map + header_row/count — they travel together) + `SheetCarry`. `_committed_data_sheet`
  **inverts the commit snapshot** (`commit_pipeline._write_committed_boq_sheet` pins exactly `header_row /
  header_row_count / treat_as + column_role_map / column_headers / area_dimensions`; `sheet_name` OMITTED — the
  parser injects it at `_validate_sheet_blob`). `_original_header_cells` reads the committed grid header row(s) at
  `row_number == header_row .. +count-1`. `_read_revised_columns` **reuses the certified `sheet_preview.
  _extract_grid_rows`** (not re-implemented) + `summarize_columns`; the revised **universe keys off structural
  presence** (a real header cell even blank ∪ any data cell), NOT data alone, so a blank-but-present amount column
  in a fresh unpriced revision never false-flags as dangling. `carry_config_dispositions(source_boq,
  source_file_url, source_by_tab) → {tab: SheetCarry}`; a workbook-read failure degrades every matched sheet to
  `Pending` while STILL carrying the map (logged via `frappe.logger("boq_revision")`, not silent).
- **Diagnostics returned, NOT persisted:** `confirm_revision_mapping` returns `dispositions:[{sheet_name, status,
  reasons, dangling_roles, description_set_changed}]` per mapped data sheet. The **VISIBLE config-screen flag +
  config-time warning are SHIPPED on the frontend** (`SheetConfigPanel` re-derives them from the seeded map vs the
  loaded preview columns, revision-scoped, as a SOFT non-blocking flag — see the
  `boq-frontend.md` / `revisionConfigFlags.ts`).
- **Tests:** `services/boq_revision/test_column_diff.py` (17) + `api/boq/wizard/test_column_carry.py` (17, incl. a
  real-workbook read + the `dispositions` response). No regressions.

## Revised BoQ row-match + review carry (S6 = issue #1102 "S5a", ADR-0014 D6/D7)

At the post-parse merge seam, the revision's freshly-parsed rows are matched to the original's committed nodes and
the human's classification + parenting **overrides** carry forward. **Override-set only** (~87% of rows carry
nothing — the fresh parse reproduces the parser layer); the revised file stays authoritative for structure.

- **Pure `services/boq_revision/row_match.py`** (B1): `match_rows(original_rows, revised_rows) → RowMatchResult`
  over `MatchRow(row_id, description, order, level)`. N2-description buckets → the D6 outcome table verbatim
  (`N=1,M=1` MATCHED **section-ignored/rename-proof** · `N=M>1` section-then-physical-ordinal else AMBIGUOUS ·
  `N≠M` AMBIGUOUS · `N>0,M=0` REMOVED · `N=0,M>0` NEW). Section key = the pure `_section_keys` monotonic-stack walk
  (nearest preceding row at a strictly-shallower **numeric parser `level`**; both sides share the ADR-0009
  preamble-only-level convention). **`original_to_revised` (twin map) is keyed by the ORIGINAL row_id = the
  committed node NAME** — D7's parent re-point indexes `parent_node` (a node name) straight through it, so the
  ADR's "→ source_row_number →" hop is conceptual and node-name keying sidesteps any source_row_number
  non-uniqueness. Blank N2 keys are never matched.
- **Pure `services/boq_revision/carry.py`** (B1): `build_review_carry(revised_rows, original_by_id, match) →
  {row_id: ReviewCarryWrite}`. ⚠️ **AMENDED 2026-07-20 (owner-directed) — carries the EFFECTIVE value into the
  PARSER layer, superseding D7's "override set only".** From the committed node dict: `row_class` → the review
  row's `classification`; `parent_node` → `match.original_to_revised[twin]` → the twin's fresh `row_index` →
  `parent_index` — **never `sort_order`** (the original's row_index; deliberately not even read). A NULL
  `parent_node` is **effective root** ⇒ the explicit `-1` sentinel. A **missing parent twin** sets the advisory
  flag `parent_lost` and leaves the fresh parser's parent in place. **`level` is NEVER in the payload, and
  neither is any `human_*` field** (`ReviewCarryWrite` has no such field — both test-guarded). **Reads
  `row_class`, never `node_type`** (a lossy 3-value projection). **`Drifted` is RETIRED** (see below).
- **WHY the amendment (the bug it fixes, observed live):** commit writes `node.row_class =
  eff["effective_classification"]` (`:954`) and links `node.parent_node` from `eff["effective_parent_index"]`
  (`:862`), while `node.human_classification`/`human_parent` (`:996/:998`) hold only the RAW manually-typed
  layer. An **accepted Claude/Gemini suggestion** therefore lands on `row_class`/`parent_node` with the human
  fields blank/`-1` ⇒ the old override-set carry read NOTHING for it, and the `human_parent >= 0` re-point gate
  never fired. **Every AI-accepted classification and parent was silently dropped.**
- **WHY the PARSER layer, not the human layer:** `row_class` carries the full taxonomy but
  `_ASSIGNABLE_CLASSIFICATIONS` is only `{line_item, preamble, note, spacer}` — `subtotal_marker`/`header_repeat`
  may NEVER be written to `human_classification`; and `_row_has_override` keys on the human fields, so writing
  them would flip `has_override` true on every matched row and `_guard_row_at_parser_baseline` would block
  Apply-AI sheet-wide. Writing the parser layer means the row renders **"Original"** (calm), keeps the AI flow
  live, and lets a human edit / AI accept layer on top through the untouched `resolve_effective` precedence.
  **A matched row's parse baseline for the revision IS the original's accepted answer.**
- **`Drifted` RETIRED; TWO muted advisories instead.** Drift existed only to flag the hole override-only carry
  left; the effective carry closes it, so the status is never stamped (a legacy row falls through to "Original").
  Surfaced deltas = **`New` + `Ambiguous`** only. `revision_review_advisories(boq, sheet, source_boq) →
  {removed, parent_lost}` (**replaces `revision_removed_original_descriptions`**) returns both advisory sets from
  ONE match pass — `_build_carries` is the single carry-construction site shared with the write merge. Still a
  safe READ-TIME recompute: both depend only on descriptions, immutable post-parse. `get_review_rows`'s revision
  meta gains `parent_lost_count` / `parent_lost_descriptions` (same `_REVISION_REMOVED_SAMPLE_CAP`). Owner
  decision: **both stay muted PANEL LINES, never row badges** — this closes the prior OWNER-CONFIRM flag, which
  left the parent-lost case entirely silent.
- **Impure `api/boq/wizard/review_carry.py`:** `merge_revision_review_carry(boq, sheet_name, source_boq)` reads the
  just-inserted review rows (uncommitted, same txn) + the original's CURRENT committed `BOQ Nodes` for the mapped
  source (joined through the committed `BoQ Sheet` — nodes address the sheet by Link, not verbatim name), runs the
  pure match+carry, and stamps `revision_carry_status` + `classification`/`parent_index` via targeted
  `set_value(update_modified=False)` (no `edit_log` entry ⇒ the row never renders "Edited"). **The blank/spacer +
  every REMOVED original row are left UNSTAMPED** (the calm default; REMOVED has no revised row). Content-row
  filter runs once; `_summarize` is the single summary-shape site (`matched`/`new`/`ambiguous`/`parent_lost`/
  `removed` — no `drifted`). `revision_source_boq(boq)` = the origin gate (`origin=="revision"` AND `source_boq`).
- **The SEAM** (`parse_run._run_parse_worker`): inside the per-sheet `try`, **AFTER the review-row insert loop and
  BEFORE `_set_draft_status("Parsed")`**, gated on `revision_source_boq_name` (read once per parse). A non-revision
  parse never enters it → **byte-identical** (one extra read-only `get_value`, no data change). A merge that raises
  rides the existing compensating-delete + "Insert error" per-sheet failure channel (same transaction as the
  inserts, committed once at Step 7 before publish).
- **Verified inert:** a re-pointed row's stored `path` goes stale, but nothing reads it — commit rebuilds `path`
  from the effective tree (`commit_pipeline.py:886`) and the review UI derives depth from `effective_parent_index`.
  **No new schema** — the `Drifted` Select option is retained but never written.
- **Tests:** `test_row_match.py` (10) + `test_carry.py` (**16**) + `api/boq/wizard/test_review_carry.py` (**15**,
  integration). Every committed-node fixture now carries a **BLANK human layer** (the AI-accepted shape), so the
  suite fails if the carry ever regresses to reading `human_*`. No regressions (parse_run 102, review_screen 260,
  commit_pipeline 54, commit_validation 51, the full revision suite; vitest boq-wizard 594). Residence ratchet
  holds (b1 pure-purity 0). **Live E2E on a real revision still owed.**

## Revised BoQ commit overlay — formula/remark/color/category carry (S8 = issue #1104, ADR-0014 D8)

**Impure `api/boq/wizard/commit_overlay.py`** — `carry_commit_overlay(boq, sheet_name, dest_version,
dest_sheet_docname, grid_rows)`, wired into `commit_pipeline._commit_one_sheet` INSIDE `if disposition ==
"finalized":`, AFTER `_commit_node_tree` and before the trailing per-sheet commit (shares that transaction —
**no self-commit**). At a revision sheet's commit it silently carries the **re-arm-EXEMPT** layers onto the fresh
committed version + stamps the D2 provenance triple, so a committed revision arrives fully annotated, categorised
and formula-complete. A non-revision commit early-returns before any DML → **byte-identical**.

- **The re-arm taxonomy IS the carry taxonomy:** carries amount **formula** · **remark** · **color** ·
  **`remark` dismissal** · the whole **category** layer (machine + human). NEVER carries the re-armed set — the 4
  computed dismissals (`flag_kind == "remark"` filter excludes them) + the reconciliation choice (never read).
- **Provenance** (`source_boq`/`source_commit_version`/`source_sheet_name`) stamped on the committed `BoQ Sheet`
  via `set_value(update_modified=False)`, OUTSIDE any savepoint (must always land for S9). `source_commit_version`
  = the source's CURRENT committed version at carry time.
- **Excel-row twin map** = pure `row_match.match_rows` re-run over BOTH sides' committed `BOQ Nodes`, keyed by
  `source_row_number` (→ `source excel_row → dest excel_row`). Committed-effective `level` on both sides (feeds only
  the N=M>1 tiebreak; a mismatch degrades to AMBIGUOUS → the annotation drops SAFELY). Used for
  remark/color/dismissal/category; **formula does not use it** (logical axis).
- **Formula** re-validates against the DEST amount descriptors via the SHARED
  `pricing._formula_target_matches_column`; a match carries with `target_col` RE-RESOLVED from the matched dest
  descriptor (role **SWAP** correct for free), a no-match drops silently, an uncovered dest amount column stays
  uncovered → `_sheet_formulas_complete` false = **fail-closed**. `_next_formula_version` = 1 for the fresh triple.
  ⚠️ all live formulas are WILDCARD (value_key None).
- **Color** survivor set = the committed grid's column universe ∪ the dest `column_role_map` keys (S4's
  structural-presence reading — a mapped-but-empty column survives openpyxl's trailing-empty skip). **Category**
  written through the owner's new **no-commit `services/boq_category/persist.carry_row_categories`** (+
  `CARRY_READ_FIELDS`): a `write_row_categories`-shaped INSERT preserving the machine/human field split — **NEVER
  `set_human_verdict`** (would replicate the #1096 freeze bug inside carry). Per-discipline fan-out; NEW rows blank.
- **Best-effort PER LAYER (owner-chosen):** each layer runs in its own DB savepoint (`_guarded`, the
  `bulk_actions`/`create_itms` idiom, rollback-before-`log_error`) — a layer that raises rolls back only itself; the
  core commit + provenance always stand. A deliberate deviation from the ADR's atomic framing (module docstring).
- **Tests:** `test_commit_overlay.py` (18). No regressions (commit_pipeline 54, pricing 185, review_carry 10,
  row_category 26, classify 38, parse_run 102, review_screen 260, commit_validation 51). Residence ratchet holds.
  ⚠️ **PROD counts still owed** — dev matches the plan (Formula 46 / Remark 1 / Color 4 / Dismissal 0 / Recon 0 /
  Category 0). **S9 (cross-BOQ rate carry) is the next slice** — its formula gate depends on this carry.

## Revised BoQ cross-BOQ rate carry (S7a = issue #1105, ADR-0014 D9)

**The money — after a revision is committed, one explicit action pulls the ORIGINAL's rates across.** Not
net-new plumbing: it is `pricing.py`'s same-BOQ copy-forward classifier pointed cross-BOQ, wearing
`classify.py`'s Redis-marker long-job scaffolding. `BoQ Cell Pricing` needs **no migration** (`boq` is already
in its 5-part identity). Backend-only slice; the hub-footer action + grid amber-fill are S10 (#1106).
- **Pair-aware version guard (must-fix, `pricing.py`):** the two inline `from_version == current_version` throws
  (`get_copy_forward_plan`, `apply_copy_forward`) are extracted to the SINGLE home
  `pricing._assert_carry_versions_distinct(source_boq, source_version, dest_boq, dest_version)` — throws ONLY when
  `source_boq == dest_boq AND source_version == dest_version`. Same-BOQ copy-forward passes `(boq, from, boq, cur)`
  → **byte-identical** (still rejects `from == cur`); cross-BOQ v1→v1 across two BOQs now **passes** (the commonest
  case). Copy-forward regression: pricing 185 green.
- **Shared rate-carry resolver (`pricing._resolve_rate_carry_target`):** the CF3 rate-column re-resolution +
  priceability re-gate + clean-vs-conflict step is now ONE function called by BOTH `_build_copy_forward_plan` and the
  cross-BOQ `_classify_carry` — so the two carry paths **cannot drift** (the plan's "plan and apply must not drift").
  Returns `(target_col, skip_reason, dest_cell)`; reason STRINGS stay local (context phrasing). `allow_non_priceable`
  is NOT honoured on any carry path (hard skip).
- **Impure `api/boq/wizard/cross_boq_carry.py`:** `get_cross_boq_carry_plan(source_boq, source_version, dest_boq,
  sheet_names?)` (READ) + `start_cross_boq_carry(...)` (long job) + `get_cross_boq_carry_status(dest_boq)` (poll
  fallback). `_classify_carry(ctx, match)` is the SHARED classifier (plan + apply both re-derive it over a fresh D6
  match — client outcome/target-col/rate NEVER trusted; only `overwrite` is honoured, on a conflict). Plan is
  **source-driven** (iterate the original's `is_filled` cells) ⇒ D6 `NEW` rows never enter (their count is reported
  separately as `needs_new_value_count`, the S10 amber surface). **Destination-keyed** `(dest_excel_row, area,
  rate_kind)`; each entry carries both `source_excel_row` + `dest_excel_row` (they DIFFER under D6). Split skip
  taxonomy: `removed` (D6 REMOVED) / `ambiguous` (D6 AMBIGUOUS) / `no_rate_column` / `non_priceable` / `invalid`
  (apply-time) — hoisted to `_PLAN_SKIP_REASONS` (+ `invalid` = `_APPLY_SKIP_REASONS`).
- **D6 twin:** `commit_overlay.committed_excel_row_match` was promoted PUBLIC (returns the full `RowMatchResult` —
  the twin map PLUS `original_outcome`, needed to split removed vs ambiguous); `_excel_twin_map` is now a thin
  projection over it (one matcher, no duplicate — ADR-0010 "one owner").
- **Source resolution (server-authoritative):** per dest committed sheet, source = `BOQs.source_boq` +
  the committed `BoQ Sheet.source_sheet_name` provenance (S8-stamped; falls back to the draft pointer), read at the
  source sheet's **CURRENT committed version** (`is_current` — freshest rates, chain-aware, consistent with the
  overlay twin). The endpoint's `source_boq` is **validated** against the resolved original (reject a mismatch, never
  silently ignore); `source_version` stays advisory (per-sheet resolution). ⚠️ OWNER-CONFIRM: rates read from the
  source's `is_current` version, not the provenance-pinned `source_commit_version`.
- **Long-job worker `_carry_rates_worker`:** a LOOP over the selected sheets with **PER-SHEET failure isolation** —
  one `_guard_sheet_not_locked` → formula-complete gate → single-editor `acquire_or_refresh` → writes →
  ONE `frappe.db.commit()` per sheet, rollback-on-failure. A held lock / incomplete formulas / unexpected error fails
  **ONE sheet** (added to `failed` with a reason), never the batch. Terminal via `_publish_carry_event` (Redis status
  + clear marker + publish — commit-before-publish). Emits `boq:carry_rates_done {carried, failed}` (+ benign extras
  `conflicts_overwritten/kept`, `skipped`).
- **Tests:** `test_cross_boq_carry.py` (17) — every plan outcome, the moved-column re-resolution (target E not the
  source's D), NEW-row absence + count, conflict keep/overwrite, crafted-skip rejection, per-sheet formula-gate +
  held-lock isolation, the pair-guard (v1→v1 cross-BOQ accepted / same-boq same-version rejected), source_boq
  mismatch. No regressions (pricing 185, commit_overlay 18, review_carry 10, commit_pipeline 54, review_screen 260,
  parse_run 102, classify 38, commit_validation 51, revision suites). Residence ratchet holds (b1=0).
  **S10 (#1106, rate-carry FE) is the next slice.**

---

## Revised BoQ — Amendment B waves W3–W6 (2026-07-21, ADR-0014 A1/A2/A8/A10)

Waves W0–W2 (docs, matcher+carry, review screen) shipped earlier; see
`frontend/.claude/plans/boq-revised-upload-plan.md` for the full wave table and the W3–W6 as-built
narrative. This section holds the BACKEND contracts those waves changed.

### W6 — rate carry reads `is_current` CROSS-VERSION (A10)

**The defect.** Pricing identity includes `committed_version` (`pricing._IDENTITY_FIELDS`), so
`is_current` is scoped PER VERSION. Re-committing a sheet mints a new version and **orphans the
prior version's pricing onto the now-frozen one** (`commit_pipeline`'s `BOQ_DOWNSTREAM_ORPHAN`
guard warns, but never migrates). The cross-BOQ carry read its source strictly version-pinned, so
a source priced at v1 and re-committed to v2 carried **zero** while the mapping screen promised
rates. Live-observed on `BOQ-26-00023` / sheet `'LMS '`.

**New reader — `pricing.current_sheet_pricing_any_version(boq_name, sheet_name, current_version=None)`**
(NOT whitelisted). `is_current=1` across every `committed_version`, deduped per
`(excel_row, col_letter)` by preferring, in order:

1. the row on the sheet's **CURRENT committed version** — the `is_current=1` `BoQ Sheet`'s
   `commit_version`, i.e. the live sheet the user is actually looking at;
2. otherwise the highest `committed_version` (the newest stranded work);
3. `pricing_version` as the final tiebreak.

⚠️ **Anchored to the committed SHEET, not to `MAX(committed_version)`** (owner-directed). The two
are different questions: a bare max assumes the largest version number is the live one, which is
not authoritative — a pricing row stranded ABOVE the current sheet version (a superseded or
rolled-back commit) would then beat the price the user can actually see. Rule 1 makes the visible
price win by construction. `current_version` is resolved internally when the caller omits it;
None (no current committed sheet) degrades to rules 2–3. There is **no `is_latest` field** — the
one-current marker on `BoQ Sheet` is `is_current`.

⚠️ **`get_sheet_pricing` is UNCHANGED and must stay so** — it backs `get_priced_rows` and the
same-BOQ copy-forward, both of which are correctly pinned to one committed version.

⚠️ **Deliberate asymmetry — do NOT "fix" into symmetry.** RATES read cross-version; STRUCTURE
(nodes, descriptions, the D6 row match, `get_committed_rows_at_version`) stays per-commit. Pricing
is a living layer that keeps being edited after the structure freezes.

`cross_boq_carry._classify_carry` uses the new reader for the SOURCE side only. A plan row's
`source_version` now reports the version **the rate lives on**, not the sheet's current version
(sheet-level provenance stays `ctx.source_version` in the plan envelope).

**`revision._carry_counts(source_boq, source_sheet_names)`** — re-signed and rewritten on both
axes, because it was wrong on both:
- **scope** — only the originals a revised tab actually claims, general-specs excluded. On the
  mapping screen the drafts do not exist yet (an unconfirmed revision has empty `sheet_drafts`),
  so the caller passes the Zone-2 **proposed** pairing as the scope.
- **rates** — through the SAME `current_sheet_pricing_any_version` the carry uses (count and
  behaviour cannot drift), counting only `is_filled` (an unfilled current row is a CLEARED price
  and copies nothing).
- **classifications** — **`row_class`**, the committed EFFECTIVE value the carry copies (see
  `review_carry._NODE_FIELDS`). `human_classification` holds only the manually-typed layer and
  misses every AI-accepted decision, so it was never what carries.

⚠️ **KNOWN HOLE, owner call pending — the `commit_overlay` layers were NOT changed.** All five
carried layers (formula / remark / color / remark-dismissal / category) read pinned to
`ctx.source_version` and all five doctypes version-scope `is_current` identically, so they have
the same orphaning exposure. A10 scoped the owner's decision to RATES, and a stale remark or
category silently following a revision forward is arguably worse than one that does not.
`test_commit_overlay.TestCommitOverlayCrossVersionSource` pins this as known-wrong-on-purpose
(the `services/boq_revision/test_carry.py::TestKnownHole` convention).

⚠️ **CONFIRMED BY TEST, not by argument** — `test_cross_boq_carry.TestOrphanedFormulaBlocksTheRateCarry`
walks the whole chain on one fixture and asserts every link:

1. the source's formula EXISTS but is stranded on the frozen version (`_current_formula_records`
   at the current version returns `[]`);
2. W6 finds the rate cross-version;
3. the overlay carry copies **0** formulas forward;
4. the revision is therefore NOT formula-complete;
5. `_apply_sheet_carry` returns `formulas_incomplete` and the revision receives **no rate at all**.

The natural objection — "a rate can only be entered once a formula is declared, so a priced
source always has formulas" — is TRUE and is not a rebuttal: the formulas do exist, they are just
stranded on the same frozen version the rates were, so the version-pinned formula carry copies
none of them. **The annotation hole therefore defeats the W6 rate fix in exactly the scenario W6
was built for.**

✅ **OWNER DECISION 2026-07-21: leave it. The cross-version formula carry is DECLINED, not
pending.** A revision of a re-committed source will arrive not formula-complete and its rate carry
will report `formulas_incomplete`; the user re-declares the amount formula on the revision and
re-runs the carry. This is a known, accepted cost — do NOT "fix" it as a bug. If it is ever
revisited, links 3 and 5 of the test above are the assertions that flip; both are labelled.

### W4 — mapped sheets land `Pending`; work packages carry (A2)

`confirm_revision_mapping` splits what used to be one variable:
- `disposition_status` — the column-diff DIAGNOSIS (`Config Done` / `Pending`), reported in the
  returned `dispositions[]` and nowhere else.
- the persisted `BoQ Sheet Draft.wizard_status` — **always `"Pending"`**. A clean diff is
  evidence, not consent; the human attests every revised sheet exactly once.

`revision_carry.SheetCarry.status` is therefore a diagnosis only. `carry_config_dispositions`'
internal logic is unchanged — only its consumer moved.

**Work-package carry (ships WITH the above, not separable).** `revision_carry` gains:
- `read_committed_work_packages(source_boq, source_sheets) -> {sheet_name: [work_header]}` —
  direct `BoQ Sheet Work Package` read keyed by the committed sheet's docname (work packages are a
  GRANDCHILD table, never hydrated by `get_doc`). General-specs sources have no `BoQ Sheet` row and
  drop out. Sheets with no assignments are OMITTED, mirroring `get_boq_work_packages`.
- `carry_work_packages(draft_row_name, work_headers) -> int` — **must be called AFTER the parent
  `BOQs` save** (the child row has no docname before it, so this cannot ride `boq_doc.append`).
  Writes rows directly with explicit `parent`/`parenttype`/`parentfield`, the
  `update_sheet_draft.set_sheet_work_packages` precedent that never touches a doc holding a
  list-valued JSON field (the `doc.save()` / `delete_doc` wall).

Why they are inseparable: `SheetConfigPanel` disables the Config-Done attestation checkbox unless
the sheet has ≥1 work package. Landing every sheet at `Pending` without the carry would make every
revised sheet permanently un-attestable → un-parseable (`canParse` needs ≥1 marked sheet) →
un-committable.

### W3 — entry un-lock (A1)

**`controllers/boqs.next_boq_version(project, boq_name, is_template_source=False, exclude=None)`**
is now THE one owner of the version rule (`COALESCE(MAX(version), 0) + 1`). `before_insert` calls
it, and so does the conversion endpoint — which must recompute AFTER the fact, because converting
changes `boq_name` (a revision reuses the original's) and therefore the scope, long after
`before_insert` ran against the old one. **Do not re-inline this query.**

⚠️ `exclude` is load-bearing: the converting doc already EXISTS and already holds a version, so
counting itself would bump the number on every conversion, forever. On insert there is no docname
yet and the caller omits it, so insert behaviour is unchanged.

**`upload_file.append_sheet_drafts(boq_doc, reader, sheets)`** (pre-save) and
**`prefill_sheet_configs(boq_doc, reader)`** (post-save) extracted verbatim from
`_upload_file_worker`, so the fresh-upload path and the Revise→New re-seed share ONE
implementation.

> Pre-existing, untouched: `append_sheet_drafts` passes `"work_package": work_pkg` (singular).
> `BoQ Sheet Draft` has **no such field** (work packages are the `work_packages` grandchild table),
> so that auto-detect has never persisted and is inert. Preserved verbatim in the extraction —
> making it write for real would change fresh-upload behaviour, which is an owner-visible decision.

**`revision.convert_revision_entry(boq, mode, source_boq=None, file_name=None)`**
(`@frappe.whitelist(methods=["POST"])`). Flips a just-uploaded BoQ between New and Revision in BOTH
directions. Idempotent (converting to the current mode re-validates and returns without writing).
Returns `{status, origin, source_boq, boq_name, version, seeded}`.
- `mode="revise"` — requires `source_boq`, re-validates via `assert_revisable_source` (the D1 rule
  keeps one owner), adopts the original's `boq_name`, DROPS the seeded drafts. An unconfirmed
  revision is marked by exactly `origin=="revision"` AND empty `sheet_drafts` (S2's emergent
  marker), so dropping them is required, not incidental.
- `mode="new"` — clears `source_boq`, restores the filename-derived `boq_name`, re-seeds drafts
  from the workbook via the shared helpers.
- Guarded by `_assert_entry_still_convertible`: rejects a template SOURCE, anything committed,
  anything parsed/parsing, and a revision whose mapping is already CONFIRMED (`source_sheet_name`
  is write-once by D3 — delete + re-upload is the escape hatch).
- Grandchild `BoQ Sheet Work Package` rows are deleted explicitly before clearing their parents;
  they do NOT cascade off a parent save.

⚠️ **`file_name` is the CLIENT's original filename and is the only exact source** for the restored
New name. Frappe **uniquifies** a colliding upload (`my_boq_file.xlsx` → `my_boq_filef57551.xlsx`),
so reading `File.file_name` back reproduces the hash suffix — observed in test. The upload screen
holds the true name in its store (`droppedFile.name`). Server-side fallbacks (File row, then URL
basename) remain for a direct API call; the field is user-editable, so a slightly-off name beats
throwing.

⚠️ **Import cycle:** `upload_file` imports `assert_revisable_source` from `revision`, so
`revision` must import `upload_file` **inside** `convert_revision_entry`, not at module level.

### W5 — reporting (A8)

Two numbers that were computed and then discarded now ride their existing payloads. Both keys are
**ABSENT on a non-revision flow**, so those payloads stay byte-identical.

| Surface | Key | Shape |
|---|---|---|
| the parse operation's result (success) | `revision_carry` | `{sheet_name: {copied, needs_review, total}}`, sheet_name VERBATIM (#152) |
| `commit_boq` → each `committed[]` entry | `revision_overlay` | `{provenance, formulas, remarks, colors, remark_dismissals, categories}` |

`revision_overlay` is nulled when the summary is falsy or `provenance` is 0 — i.e. a non-revision
sheet, or a revision sheet with nothing to carry, reports nothing rather than a row of zeros.
Before this, a FAILED overlay layer surfaced ONLY in the Error Log (`commit_overlay._guarded`
swallows the exception and returns 0).

**Retired `"ambiguous"` skip reason DROPPED** from `cross_boq_carry._PLAN_SKIP_REASONS`,
`boqTypes.ts`, `CrossBoqCarryDialog.tsx` and the fixtures **together** — a backend-only removal
would have left the frontend summing `undefined`. Amendment B collapsed the match to
"paired or not", so `removed` is now the single not-carried reason.

### Test-fixture generation is idempotent (2026-07-21)

`services/boq_parser/tests/fixtures/generate_synthetic.py` `_save()` now **skips a fixture that
already exists**. `test_parse_run` (5 `setUpClass` calls), `test_reader` and `test_classifier` all
call `generate_all()`, so merely RUNNING those suites used to rewrite all 11 tracked `.xlsx`
fixtures. Content was always identical, bytes were not — every run left 11 modified files in the
working tree, which buries real changes and invites committing them by accident.

Pinning the document timestamps is NOT sufficient (measured): an `.xlsx` is a zip, and both the
zip's per-member dates AND some of openpyxl's XML element ordering vary **between processes** (the
latter tracks `PYTHONHASHSEED` — stable within a process, different across runs). So the committed
fixtures are treated as the artifact: present means authoritative. A MISSING fixture is still
generated, so a fresh checkout works. To genuinely regenerate after changing a fixture's shape:
`generate_all(force=True)` or `python generate_synthetic.py --force`, which deletes them first.

⚠️ `generate_synthetic.py` lives INSIDE the fixtures directory, so
`git checkout -- .../tests/fixtures/` reverts the GENERATOR too. Restore only `*.xlsx`.

> Unrelated pre-existing breakage found while verifying this: `api/boq/wizard/test_upload_file.py`
> passes `tempfile_path=` to `_upload_file_worker`, which has never accepted that kwarg — 8 errors
> at HEAD, untouched by this work.

---

## ⚠️ ADR-0014 Amendment E (2026-07-28) — the layers come back, opt-in + attributed

**Owner-directed reversal of Amendment D.** `cross_boq_carry.apply_sheet_carry` takes `layers` again
and moves rates **plus** any ticked subset of the four row-addressed layers. Amendment D's objection
was that carried records arrived **un-asked-for** and **un-attributed**; Amendment E answers both,
and a restoration with only one of them would reproduce the original defect.

**The COMMIT seam is UNCHANGED** — a revision commit still stamps the D2 provenance triple and
carries nothing. Everything here is the explicit per-sheet action.

### Schema (3 MIGRATE-carrying additions)

| Doctype | Added |
|---|---|
| `BoQ Row Category`, `BoQ Cell Remark`, `BoQ Cell Color`, `BoQ Cell Dismissal` | `carry_provenance_section` + `carried_from_boq` / `carried_from_version` / `carried_at` |
| `BoQ Sheet` | `sheet_config_snapshot` (JSON, nullable) — the R2 lossless config snapshot |

### The engine

- `committed_carry.LAYER_KEYS = ("categories", "remarks", "colors", "remark_dismissals")`;
  `walk_layers(ctx, choices, *, apply)` is the **single dispatch point** for both the plan
  (`apply=False`) and the write (`apply=True`), so a layer cannot be planned one way and applied
  another. An absent / `carry:False` layer is skipped entirely and **omitted from the result**, so
  the summary reports what actually ran instead of rows of zeros.
- `persist.carry_row_categories(boq, sheet_name, committed_version, rows, *, source_boq,
  source_version, overwrite=False)` — **the provenance stamp is KEYWORD-REQUIRED**, so no code path
  can produce an unstamped carried record. A caller wanting an unstamped write wants
  `write_row_categories`. ⚠️ **Do not soften this to an optional kwarg.**
- `persist.eligible_excel_rows` reuses the existing `_ELIGIBLE_NODE_TYPES`, so eligibility keeps
  **one owner** (ADR-0010 B2).
- **Destination-eligibility guard (NEW code, not restored):** write only where the *destination* row
  is Line Item / Preamble. The old commit-seam carry structurally could not hit this (its
  destination was always freshly parsed); a post-commit carry can, and a category on a non-eligible
  row pollutes both the grid and the classifier's evaluation corpus.
- Only `flag_kind == "remark"` dismissals carry (the four computed kinds acknowledge conditions a
  revision recomputes). Colours survive only if the physical column **letter** survives.
- Unknown layer keys are **dropped silently** in `_coerce_layers`, so a layer that exists on one
  side of the wire but not the other cannot break the call — no lock-step deploy.
- Layers ride the **same transaction** as the rates: one commit, one rollback.

> ⚠️ **The carried `human_verdict_at` keeps the SOURCE's (older) timestamp — never freshen it.**
> `resolve_row_ladder` breaks a human-vs-human tie across disciplines on the *most recent* verdict,
> so keeping it old is exactly what makes a verdict made **on the revision** outrank a carried one,
> with **no precedence code anywhere**. Pinned by
> `test_human_verdict_timestamp_is_carried_verbatim_not_freshened`.

### The category gate moved (reverses G2c, cross-BoQ only)

`categories_incomplete` is removed from `_APPLY_BLOCK_MESSAGE` / `_APPLY_BLOCK_TITLE`. Once the
action carries categories, gating it on categories being complete blocks its own remedy: a freshly
committed revision has **zero** category rows, so the gate is shut, so the carry that would populate
them cannot run — and a revision containing one genuinely new line item could never satisfy a
post-carry re-check either.

⚠️ **Both KEEP the gate; `save_cell_price` untouched, `apply_copy_forward`'s REORDERED (Amendment F).**
The gate stops a *hand-typed* rate landing on an uncategorised row; a carry moves known values from
a known-good source. **Do not "restore consistency" by re-adding it to the carry path** —
`test_h_categories_block_is_gone_from_the_message_family` guards the message maps and a re-added
branch will `KeyError` loudly, which is intended.

⚠️ **Do not widen `LAYER_KEYS` to include `formulas`** — `test_an_unknown_layer_key_is_dropped_silently`
uses it as the unknown-key example and would silently stop testing anything. (That is exactly what
happened to its predecessor when R5 implemented `remarks`.)

### Two supporting fixes that rode this work

**R1 — Frappe STRIPS every value in an `["in", [...]]` filter** (`frappe/model/db_query.py`:
`value = [escape((cstr(v) or "").strip()) for v in values]`). An `=` comparison is **not** stripped,
which is why only this side broke. Sheet names carry real leading/trailing whitespace (`#152
sheet_name VERBATIM`), so `read_committed_work_packages` silently dropped every whitespace-bearing
sheet — and a revision sheet with no work package can never be attested, parsed or committed.
**Second and worse blast site:** `revision._carry_counts` used the identical filter while
`_resolve_sheet_carry` (an `=` read) went ahead and carried, so the mapping screen reported **0**
carryable rates for those sheets and the carry delivered anyway — the `count == carry` invariant
failing in the direction W6 never covered (**122 rates / 87 classifications** under-reported on
`BOQ-26-00099`). Fixed by one shared `revision_carry.current_committed_sheets(boq, sheet_names,
fields)` that filters names **in Python**, used by both call sites — which is what
`cross_boq_carry._dest_committed_sheets` already did correctly.

**R2 — lossless committed config snapshot.** `_write_committed_boq_sheet` pinned only **6** config
keys, and `revision_carry._committed_data_sheet` seeds a revision by **inverting that snapshot**, so
anything outside the 6 could not carry. Measured across 865 configured draft sheets:
`top_header_rows_override` **46**, `skip_top_rows_after_header` **44**, `skip_row_definitions` **13**
non-default values, all silently reset on any revision. ⚠️ **Merge rule, load-bearing in both
directions:** the snapshot supplies only the EXTRA keys and the six columns are re-applied on top
and stay authoritative — `treat_as` in particular is derived from the commit **disposition**, so a
snapshot that won could seed `master_preamble` onto a data sheet and drop it out of the parse.
`sheet_name` is stripped. **FORWARD-ONLY:** already-committed sheets keep a NULL snapshot and the
six-key fallback permanently (their draft blobs may have drifted since commit).

### Verification

880 backend tests green across the 17 BoQ suites; 1061 vitest across 45 files; `tsc` clean;
`residence_check.py` holding at 40/0/8/116/207. Every slice was checked by **deliberately breaking
the fix and confirming the tests caught it** — which found that `test_snapshot_sheet_name_is_stripped`
had been *passing against a broken reader* (it asserted an absence with no proof the source ever
contained the thing), and that `test_commit_pipeline`'s `_CFG` fixture contained **only the six keys
that survived commit**, making the config loss structurally invisible.

⚠️ **Prod is not migrated.** Three migrations ride these commits — a prod deploy needs
`bench --site <site> migrate` **before** any commit/carry runs, or writes fail on missing columns.

---

## ⚠️ SUPERSEDED 2026-07-28 by Amendment E (above) — retained as the record of WHY the layers were removed, which is why they returned opt-in + attributed

## ⚠️ ADR-0014 Amendment D (2026-07-23) — the per-sheet carry moves RATES ONLY

**Owner-directed reversal of Amendment C's annotation carry.** `cross_boq_carry.apply_sheet_carry`
now writes rates and nothing else. Remark / colour / `remark` dismissal / category are never copied
between a revision and its original by any seam.

**Why.** A carried remark is indistinguishable in the pricing editor's Review block from one written
on the revision itself — both render as the same grey `Note` entry with no provenance — so the carry
silently grew the revision's review list with the original author's text, and with Overwrite armed
it superseded the reviewer's own remark at the same row. Observed on `BOQ-26-00269` / `FDA`: two
carried remarks, one replacing a hand-written one (`row7 v1` frozen, source text inserted as `v2`).

**Deleted (do not reintroduce).**

| File | Removed |
|---|---|
| `committed_carry.py` | `LAYER_KEYS`, `_AnnotLayer`, `_ANNOT_LAYERS`, `_CarryCtx`, `build_carry_ctx`, `carry_layers`, `plan_layer_counts`, `_walk_layers`, `_walk_annot_layer`, `_walk_category_layer`, `_zero_layer_outcome`, `_source_filters`, `_dest_current_map`, `_dest_max_version_map`, `_dest_column_letters`, `_dest_column_universe` — the module is now provenance stamp + excel-row twin match only (575 → 158 lines) |
| `cross_boq_carry.py` | `_plan_layer_counts`, `_coerce_layers`, the `layers` param on `apply_sheet_carry`, the `layers` key on the plan payload, `summary.setdefault("layers", {})` |
| `services/boq_category/persist.py` | `carry_row_categories`, `CARRY_READ_FIELDS`, `current_category_keys` — their only caller was the category layer |

**Kept, and load-bearing.** `stamp_revision_provenance` (the rate carry resolves its source through
it) and `committed_excel_row_match` (the Amendment B D6 match the rate plan is derived from).
Formulas still never carry and `_sheet_formulas_complete` still gates the whole action.

**Wire tolerance.** A stale client POSTing `layers` is harmless: the whitelisted HTTP path routes
through `frappe.call`, which filters kwargs to the signature. ⚠️ A *direct Python* call with
`layers=` raises `TypeError` — the tolerance is a property of the HTTP seam only, and
`test_a_stale_client_posting_layers_still_carries_rates_only` drives `frappe.call` for that reason.

**No schema change, no migration.** All four annotation doctypes keep their own endpoints and
freeze-and-supersede lifecycles; only the cross-BoQ copy is gone. Annotations already carried by an
Amendment C build are left in place — removing the feature does not retroactively un-write them.

**Tests.** `test_committed_carry.py` (967 → 690) keeps its rich fixtures and INVERTS them: the
source still seeds every annotation kind across a role SWAP, a dropped column, a removed row and a
two-engine category fan-out, and now asserts none of it lands. `TestCarryLayersPresenceAndOverwrite`
deleted; `TestCommitOverlayShiftStopsCarry` re-pointed at `_excel_twin_map` directly. 22 tests green.
`test_cross_boq_carry.py`: 40 green, incl. `test_a_carry_writes_no_annotation_of_any_kind`.

---

## ⚠️ ADR-0014 Amendment C (2026-07-23) — the commit carries nothing; carry is per-sheet

Owner-directed reversal of **D8** + re-siting of **D9**. Slices C1–C6, commits `8c60a25f`,
`f57a91b2`, `cf7dc2a5`, `580d113c`, `6453a3fd`, `0855527e`, `081de0f8` (`feature/upload-revised-boq`,
local/UNPUSHED). Full slice detail: `frontend/.claude/plans/boq-revised-upload-plan.md`.

**This supersedes the S8 (commit overlay) and S9 (cross-BOQ rate carry) sections above, and the
"KNOWN HOLE, owner call pending" note about the version pin — that hole is closed by REVERSING the
W6 rate read rather than widening the layers.**

### `commit_overlay.py` → `committed_carry.py`

- **`carry_commit_overlay` → `stamp_revision_provenance(boq, sheet_name, dest_sheet_docname) -> int`.**
  It stamps the D2 triple and stops. `_carry_formulas` and `_guarded` are **deleted**; the
  `revision_overlay` key is gone from `_commit_one_sheet`'s envelope (and from the frontend, same commit).
  ⚠️ **The stamp must stay** — `cross_boq_carry._resolve_sheet_carry` reads `source_sheet_name` off the
  committed `BoQ Sheet` to find the source at all.
- **The layer engine** (new): `LAYER_KEYS` = remark / colour / `remark` dismissal / category, one
  parametric `_walk_annot_layer` over an `_ANNOT_LAYERS` spec table + `_walk_category_layer`.
  `carry_layers(ctx, choices)` writes; `plan_layer_counts(ctx)` walks with `apply=False` so plan and
  apply cannot drift. `build_carry_ctx(...)` is the public keyword-only ctx factory.
- **Buckets:** `carried` (dest empty) / `replaced` (taken + overwrite) / `kept` (taken, overwrite off) /
  `unmatched` (no twin) / `dropped` (colour letter gone).
- ⚠️ **Version = `max(prior) + 1`, never a hardcoded `1`** — a frozen prior can exist with no current
  (`save_row_remark`'s CLEAR branch). This REVERSES `persist.carry_row_categories`'s documented
  *"the dest triple is brand new → no prior current to freeze"* contract, which held only at the commit seam.
  `persist.current_category_keys` is the presence map; the machine/human field split is preserved through
  an overwrite (never `set_human_verdict` — that is #1096's freeze bug).
- Colours read the persisted `BoQ Committed Sheet Grid Row` when `grid_rows=None` (post-commit).
- A classification-frozen dest sheet skips the CATEGORY layer only (defence in depth; the endpoint gates too).

### `cross_boq_carry.py` — per-sheet + synchronous

- **`apply_sheet_carry(dest_boq, sheet_name, decisions, layers)`** — whitelisted POST, SYNCHRONOUS,
  ATOMIC (one lock acquire, one commit, full rollback). `layers` = `{key: {carry, overwrite}}`;
  `_coerce_layers` DROPS an unknown key rather than throwing. Gate blocks map to user-facing throws via
  `_APPLY_BLOCK_MESSAGE` / `_APPLY_BLOCK_TITLE`.
- `_apply_sheet_carry(..., layers=None)` writes the layers inside the rates' transaction, using the SAME
  match the rates were classified against.
- `get_cross_boq_carry_plan` gains per-sheet `layers`: `{carryable, present, unmatched, dropped}`
  (from the overwrite-off walk, so counts are toggle-independent).
- **REMOVED (C6):** `start_cross_boq_carry`, `_carry_rates_worker`, `get_cross_boq_carry_status`,
  `_publish_carry_event`, the BOQ-scoped Redis marker/status block, `_coerce_decisions`, and the
  `boq:carry_rates_done` event. The marker was BOQ-scoped — a latent defect per-sheet (sheet B's poll
  would have reported sheet A's run).

### The rate read is VERSION-PINNED again (C2b) — reverses Amendment B W6 / A10

`_classify_carry` reads the source via `pricing.get_sheet_pricing(committed_version=ctx.source_version)`.
**`revision._carry_counts` is pinned identically, in the same commit** — the count == carry invariant W6
established is intact; only which side it sits on changed. ⚠️ **Never pin one without the other:** that
divergence IS the W6 defect (`BOQ-26-00023` / `'LMS '` promising 3 rates and carrying zero).
`pricing.current_sheet_pricing_any_version` had no production caller left and was **deleted**; restoring W6
means restoring it from history and repointing both call sites.

**Accepted cost:** a source sheet priced BEFORE its last re-commit has its rates orphaned on the frozen
version and carries zero. Now VISIBLE (count 0, empty plan, button reads "Nothing left to carry from the
original") rather than silent. Repair = *Copy rates forward* on the original first.
`test_cross_boq_carry.TestCrossVersionSourcePricing` keeps W6's exact fixture with assertions inverted.

**Suites at C6:** `committed_carry` 36 · `cross_boq_carry` 40 · `commit_pipeline` 55 · `pricing` 185 ·
`revision_mapping` 26 · `revision_entry` 32 · `revision_review` 31 · `review_carry` 24 · `commit_gate` 33 ·
`review_screen` 260 · `classify` 38 · `column_carry` 27 · `commit_validation` 51 · `parse_run` 110 — all OK.

---

## Template priced-export blank-row compaction (2026-07-23, `export_template_workbook.py`)

**The defect.** A template BoQ's committed grid keeps every row at its ORIGINAL template Excel row
(`_invert_rows_to_grid`: `row_number = source_row_number`) while the commit filters to the INCLUDED
subset (`_template_grid_rows` -> `filters={"is_excluded": 0}`). Deselecting rows therefore removes them
from the grid but NOT from the numbering, so a pruned sheet exported with a physical blank row at every
deselected row, on top of the master template's own spacer rows. Live case: `BOQ-26-00213` / `Sprinkler`
= 31 grid rows spanning 54 physical rows -> 23 holes.

**The rule (owner-locked).** ONE uniform rule, no head/tail special case: **any maximal run of
consecutive blank source rows becomes exactly ONE blank output row.** A lone authored spacer therefore
survives (it is a section break the template author put there); the deselection holes collapse. The
header-to-data gap collapses under the same rule (`out_first = header_row + 1`).

**Blankness is judged on what is WRITTEN, not on whether a grid row exists** (`row_has_content`):
a non-currency mapped cell with a non-blank value, OR a stamped rate, OR a remark. The currency columns
are excluded because step (a) deliberately skips them (an unpriced row's placeholder 0s must not keep a
visually-blank row alive). A COLOUR tag alone is NOT content (an empty tinted cell is still a blank row).

**LOAD-BEARING — the map is built ONCE and EVERY absolute-row writer consumes it.** Never
`openpyxl.delete_rows`: this sheet is built out of row-relative formulas (amount cells, the multi-area
`=SUM`, the grand total, the Summary's cross-sheet refs) and `delete_rows` does NOT rewrite formulas.
Equally, a writer that addressed a SOURCE row directly would land a rate on the wrong row — silent,
client-facing corruption. The seven writers: grid cells, `_stamp_rates`, amount formulas, the multi-area
total `=SUM`, the grand total, colours/priced-highlight/remarks, `_style_data_sheet` borders.
`_stamp_rates` / `_apply_colors` / `_write_remark_column` are SHARED with the upload path, so the remap
is applied to the FETCHED RECORD LISTS inside `export_template_workbook.py` (`_remap_excel_rows`) —
those helpers stay untouched and the upload branch is byte-identical.

Pure + unit-tested: `build_compact_row_map` / `row_has_content` / `_remap_excel_rows`.

**Tests:** `test_export_writeback` 28 -> **42** (13 pure + a `TestTemplateExportBlankRowCompaction`
end-to-end class seeding holes, a 3-run, a lone spacer, a currency-placeholder-only row and a
remark-only row; the corruption guard asserts the src-10 rate lands on output row 6, never row 10).
`test_review_screen` 260 · `test_pricing` 185 · `test_revision_schema` 17 — all OK.

**Live E2E (2026-07-23):** `BOQ-26-00213` / `Sprinkler` exported 55 -> **36 rows**, blank runs `[1,1,1]`,
2/2 rates on the correct rows, 0 amount-formula row drift; UI "Download priced tender" produced a valid
8.4 KB xlsx.

**⚠️ Consequence:** a compacted priced export no longer has row-number parity with the internal committed
tier. Re-uploading it as a revised BoQ still works (sheet pairing is by NAME, row carry runs through the
parser matcher — neither anchors on Excel row), but do not build a future feature that anchors on
exported row numbers.

---

## ⚠️ Single-editor lock — the race loser REJECTS; it can never re-read the winner (2026-07-23)

**`pricing_lock.acquire_or_refresh` had an unreachable recovery branch.** On losing the PK race it
rolled back to its savepoint, re-read the winner, and re-raised when the re-read returned None —
commented as "the colliding row vanished … genuinely unexpected".

**It is the opposite of unexpected: it happened 100% of the time.** Frappe runs PostgreSQL at
**REPEATABLE READ** (`SHOW transaction_isolation` → `repeatable read`; psycopg2 `isolation_level` 2 —
NOT the PG default of read committed, which is what the original design assumed). The loser's snapshot
is fixed at its first statement, necessarily BEFORE the winner commits (it read the identity as FREE).
Its INSERT then blocks on the winner's uncommitted row and fails only once the winner commits.
`ROLLBACK TO SAVEPOINT` makes the transaction usable again but **does not advance the snapshot**, so the
winning row stays invisible for the rest of that transaction.

Measured with two concurrent connections on the real bench: **12/12 losers raised a raw
`DuplicateEntryError`**, never routing to reject/takeover — i.e. the module's headline
"exactly-one-winner, the loser is routed" guarantee never held. It surfaced as an HTTP **409** that
failed the caller's write with an error the frontend could not interpret. An in-transaction retry loop
would fail identically (the snapshot cannot advance) — do not add one.

**Fix:** the loser THROWS the standard marker-prefixed lock rejection (`marker` param, so the draft tier
still reports `BOQ_DRAFT_LOCKED`) after rolling back to the savepoint to keep the caller's transaction
usable. This is CORRECT routing, not a degraded fallback: losing the insert race is itself proof the
lock is held AND fresh (the winner just stamped `last_edit_at = now`) — precisely branch 3. Only the
holder's NAME is unobtainable, so the message names the *session* rather than guessing a person. Re-run
of the same harness: **12/12 → one `acquired`, one marker-prefixed reject.**

**Test note:** `test_atomicity_concurrent_first_edit_exactly_one_winner` used to stub `_read_lock` to
return None on the first call and the REAL row on the second — a fake that made the unreachable branch
look healthy, which is how the leak survived. It now stubs None on EVERY call (what a real loser
observes) and asserts the rejection is not a `DuplicateEntryError`. Plus 4 new cases in
`TestSingleEditorLock` (marker, writes-nothing, caller's marker, transaction-still-usable).
`test_pricing` 185 → **189**.

**Call-site corollary:** a client-side lock acquire fired at the same instant as a write that acquires
server-side races on this same check-then-insert. The two BoQ callers that acquire server-side
(`save_review_edit`, `save_cell_price`) must NOT have a client acquire fired from inside the save — the
template review screen acquires on FOCUS instead (see `boq-frontend.md`), and the T10 selection checkbox
relies on the server acquire alone.

---

## Template selection — a DESELECT clears the row's quantities (2026-07-23, `template_select.py`)

`set_row_excluded` now zeroes `qty_total` + `qty_by_area` on every row it flips to excluded, for the
whole DESELECT cascade. A deselected row is never committed, so a quantity left on it is dead data that
silently returns if the row is re-selected — the reviewer would see a number they did not type for a
scope they had removed. Cascade-wide is the case that matters: deselecting one group can strand dozens
of typed quantities.

- **`zeroed_qty_by_area(current)`** (pure, unit-tested) is the clearing SHAPE: the same area KEYS, all
  values 0. The key set is preserved rather than nulled because a clone seeds every eligible row with
  `{area: 0.0}` per configured area and the review grid reads that key set to decide the row is
  qty-bearing — nulling it renders the Total blank instead of 0. Returns None for a single-area row that
  never had the dict, so the caller skips the column entirely.
- Written through `frappe.db.set_value(..., update_modified=False)` + `json.dumps` for the JSON column,
  and stamps **NO provenance** — matching the `is_excluded` write beside it. The user performed a
  SELECTION, not a per-row edit; flipping a cascade of rows to "Edited" would misattribute work they
  never did.
- Only rows the endpoint actually flips are cleared, so ride-along (non-eligible) rows stay untouched
  exactly as D5 requires, and the SELECT direction never clears anything.
- **ONE-WAY by design (owner):** re-selecting restores the row, never the numbers.

`test_template_select` 22 → **29** (3 pure `zeroed_qty_by_area` + 6 endpoint: single row, cascade,
per-area keys preserved, re-select does not restore, SELECT never clears, no provenance stamp).

---

## SR-1 -- suggest-run resilience (checkpointing, resume, halt classification, tolerant parse)

**The defect.** A suggest run was ALL-OR-NOTHING: `_suggest_worker` wrote the `BoQ Rate Suggestion Run` doc
exactly ONCE, at terminal success. A batch failure raised through `run_extraction`, hit the worker's bare
`except`, did `frappe.db.rollback()`, and produced `{"status":"error","error_code":"suggest_failed"}` -- so
batches 1..N-1 (their rows AND their AI spend) were discarded. Two production runs died this way; the Error Log
of 2026-07-31 holds both, at the pre-SR-1 line numbers: a `BadRequestError 400 ... usage limits` and a
`JSONDecodeError('Extra data: line 1 column 845 (char 844)')`.

### The run doc IS the partial store

Not Redis -- the Redis marker's 1-hour TTL is the wrong lifetime, and it is cleared unconditionally at the end
of the worker. Three new fields on `BoQ Rate Suggestion Run`:

| Field | Role |
|---|---|
| `status` (Select) | `running` \| `partial` \| `complete` \| `failed`. The run LIFECYCLE. **Distinct from `ai_status`, which keeps its own `ran`/`disabled`/`no_key` vocabulary -- deliberately NOT widened, because the doctype and the frontend both treat it as a contract.** |
| `attempted_rows` (JSON) | The per-row DONE-MARKER: the `excel_row`s actually attempted. |
| `halt_reason` (Small Text) | Why a partial stopped, in plain language. Persisted so it survives a reload and can drive the resume affordance -- the opaque `suggest_failed` could not. |

`status` carries `"default": "complete"`, so PostgreSQL's `ADD COLUMN ... DEFAULT` backfills every pre-SR-1 row
on migrate and **an old run can never retroactively lock Use**. No patch was needed. The worker always sets
`status` explicitly, so the default never applies to a new run.

**`attempted_rows` is the load-bearing idea.** A row with blank attributes is byte-identical whether it was
never asked, asked-and-the-AI-returned-null, or produced by the fail-closed path (`_blank_row`). A resume that
keyed off "are the attributes blank" would silently re-ask honest nulls and, worse, could treat un-asked rows
as done. So the done-marker is recorded explicitly, and **only after a batch RETURNS**:

```python
# services/boq_rate_master/extraction.py
batch_out = _extract_batch(...)                        # raises ExtractionHalted on failure
ai_out.update(batch_out)
attempted.update(r["excel_row"] for r in batch)        # unreachable if the batch failed
```

A FAILED batch's rows are therefore NEVER marked attempted -- they stay pending for the resume. This is the
single invariant the whole resume rests on.

### Checkpointing

`run_extraction` gained `checkpoint_cb` + `skip_rows`, following the EXISTING `progress_cb` injection pattern
(the worker owns persistence; the service layer still performs no `frappe.db` writes of its own). The callback
fires after every completed batch and the worker commits immediately.

Writes use `frappe.db.set_value(update_modified=False)`, never `doc.save`. Two independent reasons: this
doctype is `track_changes: 0` so there is no Version audit to bypass (unlike the RM-4a editing endpoints, where
`set_value` is FORBIDDEN precisely because it would skip the audit); and the doctype has **list-valued JSON**
fields, which hit the documented `doc.save()`/`delete_doc` wall -- confirmed live during the SR-1 cert cleanup,
where `delete_doc` threw `Value for Results cannot be a list`.

**An unexpected failure rolls back first (#1657).** The worker's `except` calls `frappe.db.rollback()` before it
logs, marks the run `failed` and publishes `suggest_failed`. Because every checkpoint was committed as it was taken,
the rollback discards only the work since the last checkpoint, and the run keeps its rows. Without it, a database
error leaves the transaction aborted, `frappe.log_error` raises `InFailedSqlTransaction`, nothing is published and
the screen spins (`test_rate_suggest.test_13b`). The hub parse worker's outer `except` does the same
(`test_parse_run.test_a_database_error_publishes_the_failure`). `BoQ Rate Suggestion Run` and `BoQ Rate Match Run`
name new rows by `hash` (#1657, ADR 0048; older rows keep their `BRSR-` / `BRMR-` names; the screens identify a run
by `run_id`, and the match run's name only as an opaque link).

### The three owner rulings

- **R-SUPERSEDE** -- a partial NEVER supersedes a prior COMPLETE run. The doc is created `active=0` and stays
  there while running/partial; `active` flips to 1 ONLY at `status=complete`, and only then is the prior active
  run deactivated. So a halted run leaves the editor reading the last good run. Because a partial is `active=0`
  it is invisible to `get_active_suggestion_run`'s active-only filter, which is why that endpoint now ALSO
  returns the newest resumable partial under a separate `partial_run` key (additive; `run` is unchanged).
- **R-RESUME-SAME-RUN** -- `start_suggest(resume_run_id=...)` continues the SAME doc and `run_id`; it never
  spawns a second run. `_validate_resume_target` refuses anything that is not a live `partial` of THIS sheet at
  the CURRENT committed version (the version keying matters: rows may have changed under an older partial).
  The "already in progress" guard and the full D8 gate are re-checked on resume exactly as for a fresh run.
- **R-USE-GATE** -- "Use this value" requires `status=complete`. Structurally this is already true (a partial
  is `active=0`, so the page never adopts it as `suggestRun`); the client check is the explicit second half,
  and it re-opens the run modal rather than dropping the click silently.

### Terminal vs transient (`ExtractionHalted`)

A terminal error (usage limit / auth / invalid-request) will not clear in six seconds, so retrying it burns two
guaranteed-failed calls and delays the partial save. It now raises immediately as a distinguishable
`ExtractionHalted`; the batch loop catches it, BREAKS, and falls through to the SAME results assembly the
complete path uses (which already tolerated a partial `ai_out`). An exhausted transient halts the same way
rather than crashing, so its completed batches are kept too.

**THE DEFAULT DIRECTION IS LOAD-BEARING, and this is the lesson of the slice.** The first implementation
classified UNRECOGNISED errors as terminal. A truncated AI reply raises `ValueError` from the parser --
unrecognised -- so it fast-failed instantly where pre-SR-1 it retried 3x. That is *worse* than the behaviour
being replaced, and the user-facing text blamed the provider for a local parse failure. The unit tests missed
it because they only ever raised errors with explicitly terminal or explicitly transient text. **The browser
cert caught it on real data.** The fix is a POSITIVE-terminal test (`_TERMINAL_MARKERS`); anything unrecognised
keeps the pre-SR-1 retry behaviour. Pinned by `test_19` (a truncated reply is retried 3x with 3 sleeps, and the
reason must not say "rejected") and `test_20` (the classifier contract directly).

The transient vocabulary ADOPTS `boq_ai_assist._TRANSIENT_MARKERS` rather than minting a second one; the import
is LAZY because `boq_ai_assist` calls `frappe.logger("boq_ai")` at module load (the documented reason the raw
unittest runner fails on it), so a module-scope import would extend that constraint to every importer.

**Operator logging:** handling a halt gracefully removed the only record of WHY. A `frappe.log_error` on halt
now carries the provider's own error text, `terminal=True/False`, and the attempted-vs-population counts. That
log is what exposed the regression above.

### The tolerant parser (`services/boq_category/ai_voter._extract_json_array`)

The naive first-`[` .. last-`]` slice fed `json.loads` a span that could contain MORE than one JSON value,
which is what produced `Extra data: line 1 column 845`. It now scans for the first BALANCED array span
(string-aware, so brackets and escaped quotes inside string values do not affect depth) and ignores anything
trailing it.

**Strictly more permissive -- it never rejects what it accepted before:** array-with-prose, multi-element order,
and the HV-2 bare-object-wrapped-as-one-element-list all still parse. It still RAISES on genuine garbage
("error-swallowing is the harness's job, never the voter's"), and a TRUNCATED array raises rather than falling
through to the bare-object path -- otherwise a cut-off reply would silently yield only its first element, which
is far worse than a loud failure.

**Shared by three production consumers BY DESIGN:** the classifier voter (definition site), the certified
harness (by import identity -- the `assertIs` pin guarantees there is never a second copy), and rate
extraction. `test_classify` 77 pass after the change, so classification is undisturbed. ⚠️ The same-named
`_extract_json_array` at `services/boq_ai_assist.py:431` is a DIFFERENT function returning a `str` -- untouched,
and must not be confused with this one.

### Cert dispositions (owner, 2026-08-02)

- **A real run to `status=complete` -- WAIVED.** One batch on `BOQ-26-00106 / ELECTRICAL BOQ` returns a
  truncated reply every time; the reply appears to exceed `_AI_MAX_TOKENS = 8000` (EA-4d composite
  decomposition emits far larger per-row payloads than the 20-row batch was sized for). PROVEN PRE-EXISTING
  (same sheet, same failure, Error Log 2026-07-31, before SR-1). **Carried to SR-2; batch size and
  `_AI_MAX_TOKENS` deliberately untouched.**
- **Use + undo rupee-verified -- ACCEPTED AS MET IN SUBSTANCE.** SR-1 gates an untouched write path; both sides
  of the gate are verified (enabled on a complete run, locked on a partial).

### `attempted_count` display -- KNOWN DEFECT, carried to SR-2

The cert modal read "155 of 144 rows". Investigated read-only and settled as **BENIGN (display only)**:

- The cert seeded a SYNTHETIC partial with `attempted_rows = list(range(1, 41))`. The sheet's population is
  144 rows with `min excel_row = 59` -- `population rows <= 40` is EMPTY -- so all 40 seeded entries lie
  outside the population. That is the constant `attempted - results == 40` at every checkpoint (109/69, 129/89,
  133/93, 155/115), and `155 = 40 + 115`.
- **No duplicates exist**: `acc_attempted` is a Python `set` and the write is a full REPLACE
  (`json.dumps(sorted(acc_attempted))`), not an append, so a retried batch cannot mark twice.
- **In production the display cannot occur at all**, because `attempted` only ever receives rows drawn from the
  population, so `attempted ⊆ population`.
- Hardening for SR-2: intersect with the population before display.

Resume is unaffected: it is a SET DIFFERENCE on row identity
(`rows = [r for r in all_rows if r["excel_row"] not in skip]`), and completeness is
`not (population - acc_attempted)` -- also a set difference, so out-of-population entries can never make a run
read complete.

### Test coverage map

| Behaviour | Test |
|---|---|
| Mid-run failure persists earlier batches; partial/active=0; prior complete stays live; clear halt reason | `test_13` |
| Resume fills only pending rows, same run_id/doc, then supersedes | `test_14` |
| Usage limit fast-fails (2 calls, `time.sleep` never called) | `test_15` |
| NEG control: a 529 still retries 3x with 3 sleeps | `test_16` |
| Done-marker is not inferred from blank attributes | `test_17` |
| NEG: resume refuses unknown / complete / wrong-version targets | `test_18` |
| REGRESSION: an unrecognised error (truncated reply) still retries | `test_19` |
| Terminal markers are positively identified only | `test_20` |
| Trailing data parses; truncated raises; garbage raises; prose/bare-object/order preserved; harness identity pin | `test_hv2_voter_harness` TestTolerantParse (15) |

`test_rate_suggest` 12 -> **20**; `test_hv2_voter_harness` 14 -> **29**.
Unchanged: `test_rate_master` 32, `test_pricing` 230, `test_classify` 77, `test_row_category` 29,
vitest 1229, build exit 0.

**Declared gap:** the frontend `deriveSuggestModalPhase` "partial" branch has no vitest pin -- a pin needs a NEW
test file, which was outside the slice's exclusive FILES IN SCOPE. Recommended follow-up.


---

## EA-6a slice 1 -- note re-parenting (backend as-built, 2026-08-04)

**`services/boq_parser/hierarchy.py`** -- a NOTE attaches to the **nearest PREAMBLE OR LINE ITEM above it**
(was: always the nearest preamble on the stack). Flag `NOTE_PARENT_NEAREST_ROW_ENABLED` (default `True`).

```python
candidates = [i for i in (_top_non_none(stack), last_line_item_index, level0_ancestor) if i is not None]
target = max(candidates) if candidates else None
attached_to_index = note_parent_index = target
```

- **`last_line_item_index` is READ ONLY in the note branch.** The LINE_ITEM branch RECORDS it in one line
  after `resolved.append`; nothing else reads it. Line-item / preamble / subtotal parenting and level logic
  is **byte-unchanged** (measured: 5 fixtures, identical `parent_index` / `level` / `path` flag-off vs on).
- **`level0_ancestor` is a FULL CANDIDATE, not a fallback.** A level-0 section header IS a PREAMBLE
  (`classifier._promote_section_header` sets `classification = PREAMBLE`); it is merely never pushed onto the
  stack, so `_top_non_none(stack)` cannot see it. The `else level0_ancestor` fallback form is **WRONG** --
  measured **42 real mis-attachments** to a stale line item preceding the header.
- **Reset: SUBTOTAL_MARKER ONLY**, in lockstep with `stack.clear()`. Root-preamble / any-preamble resets are
  **provable no-ops** (a later preamble is by construction nearer) -- do not add them.
- Notes keep `path=None` and carry **no level**; the demotion pass is path-based and therefore sees
  byte-identical input (209 demotions across 5 fixtures, zero drift).
- `attached_to_index == parent_index` now holds for **every** note (both `None` in the master-bucket case),
  removing the pre-existing Bug-24 divergence for free. The post-walk `notes_to_attach` loop keys on the SAME
  `target`, so pointer and text can never diverge.
- Master-bucket else-arm (nothing at all above the note) is **byte-unchanged**.

**Prompt/rules alignment.** `prompts/boq_composite_decomposition_prompt.md` names the row own notes in three
clauses (source list, breaker enumeration, CURVE/UPS trigger) -- read from disk per request, so live on edit.
R3 reworded in the new asset `data/rate_master_electrical_all_v18.json` (one JSON leaf differs from v17;
v17 untouched) and applied LIVE via the audited RM-4b `update_rate_config` (`Version` 4 -> 5; the endpoint was removed in ADP-5a, owner D9).
**Asset pin (current): the E-ALL asset is now `data/rate_master_electrical_all_v22.json`**
(sha256 prefix `f1344c1853614d75`, 795 items / 12 configs), minted at slice 1b for point_wiring's
blanker + the back_box dependency fix (v21 was slice 1a's `switches_sockets` rebuild). v18 above is the historical record of THAT cycle, not the
current pointer. `loader.DEFAULT_DATA_FILE` still points at the WIRING asset, so E-ALL loads by path.

⚠ **The live estimator rules come from the `BoQ Rate Category Config` DB row, NOT the JSON asset**
(`extraction._load_active_configs`). Editing the asset alone is **inert at runtime** -- a trap that cost a
whole verify-first pass. The asset is the record; the config row is what the model reads.

⚠ **The R3 reword changed NOTHING.** C2 ran a before/after pair on the same re-parsed rows: extractions were
**byte-identical** (row 16 -> `40A RCBO 30mA (DP)` under BOTH wordings). **The notes arriving is the fix**;
the reword only removes ambiguity.

**Cert:** C1 PASS (re-parse -> commit v3, 249 nodes; classify 164 rows) · C2 byte-identical · C3 PASS (real
ELCB -> MCB + RCCB) · C4 PASS (capture-as-sent; instrumentation hash-verified removed) · C5 PASS (00066, 146
rows, row 430 unchanged) · C6 PASS (209 demotions, zero drift). Browser B1/B3/B4/B5 PASS on screen
(20,550 / 22,080 / 22,600), B2 partial, B4 negative half backend-verified.

**Tests:** whole `boq_parser` suite **625, OK**. One pre-existing assertion updated by owner ruling
(`test_note_after_level0_subhead_attaches_to_the_anchor`) -- it pinned the divergence the fix removes; the
three genuine top-of-BoQ master-bucket assertions are unchanged and green.

---

## BCS — the per-row internal COST layer (backend as-built, branch `feature/bcs-columns`)

Per-slice narrative for the whole BCS arc (S1 → S6) lives in the plan doc. This section is the
**backend reference**: what exists, what its rules are, and which of them are owner-locked. Frontend
surfaces are in `boq-frontend.md`.

⚠️ **NAME COLLISION.** "BCS" here is the BoQ cost layer. "BCS" in the **BoQ Rate Master** material
(root `CLAUDE.md`, `frontend/CLAUDE.md`) is a *derivation pipeline* — discounted product cost plus
wastage, no install. Unrelated concept, same three letters. The acronym is **never expanded anywhere
in the codebase**; do not invent an expansion for it.

### What BCS is

The cost side of a committed BoQ sheet: hand-typed cost rates per row representing what the work
costs **us**, sitting against the BoQ amount we charge the **client**. From those inputs the screen
computes *BCS Total Amount* (quantity × cost) and *% Margin*.

**Three cost inputs are stored, and which of them a sheet uses is the SCREEN's decision, not the
backend's** (owner ruling): a sheet that splits its quote carries a Supply Rate and an Installation
Rate; a sheet quoting one undifferentiated figure carries a Combined Rate instead. The third field
exists so a combined-rate sheet's cost has an honest home rather than riding in a field named
"supply". ⚠️ **`combined_rate` is NOT a total of the other two — never sum it with them, never derive
it from them.** The frontend enforces this structurally: the live-kinds rule returns the halves OR
the combined, never both, so the forbidden sum is not expressible downstream.

### Storage

**`BoQ Row BCS Rate`** — standalone (`istable=0`), `track_changes: 1`, autoname `BBCS-.YY.-.#####`.

- **Identity is PER-ROW: `(boq, sheet_name` VERBATIM #152`, excel_row, committed_version)`.**
  ⚠️ **There is deliberately NO `col_letter`** — the BCS columns are screen-only and have no Excel
  origin. This is not an omission to be "completed": it is what keeps BCS structurally unable to
  reach the client-facing export (below), and it is why the carry needs no per-column fan-out.
- **Lifecycle is freeze-and-supersede** (`bcs_version` / `is_current` / `bcs_rated_at`), mirroring
  `BoQ Cell Pricing` exactly. A cost row is never overwritten in place.
- Semantic (non-identity) fields: `node` — a **per-version** pointer, re-resolved rather than
  carried; `description` — a carry-forward **match guard**, not part of the key.
- Values: `supply_rate` / `install_rate` / `combined_rate` (Currency) + `is_filled` (the layer's own
  filled-state — committed node rates read `0.0`, not blank).
- Provenance: `rate_source` (a Select; **storage capacity only today** — nothing writes anything but
  `Manual`).
- Carry provenance: `carried_from_boq` / `carried_from_version` / `carried_at`, provisioned unused at
  S1 and consumed by the carry layer at S6.

**`BoQ Sheet` gains five BCS data fields** (plus a section break): `bcs_enabled` (Check — the
per-sheet, per-committed-version switch), `bcs_qty_source` + `bcs_amount_source` (JSON — the
CONFIRMED column sources, stored as re-resolvable dicts rather than re-guessed), and
`bcs_confirmed_by` / `bcs_confirmed_at` (who last confirmed the two columns, and when).

**`BoQ Row Helper Edit`** (BCS-4) — standalone, `track_changes: 0`, autoname `BRHE-.YY.-.#####`: a field the user changed in
a row's rate helper, saved for the row so every view of it (Supply / Install / Combined / BCS supply) starts from it. Per-row
identity like `BoQ Row BCS Rate` (no `col_letter`), freeze-and-supersede (`edit_version` / `is_current` / `edited_at`),
`edits` JSON `{attr_id: {value, from_kind, by, at}}`. Endpoints in `api/boq/wizard/helper_edits.py`:
`get_row_helper_edits` (GET), `save_row_helper_edit` / `clear_row_helper_edits` (POST); `supersede_edits_for_rows` is
internal (the Suggest worker's call, owner R-BCS-140). It holds no price and no cost. Rules: `boq-pricing-editor.md` § "A
change carries to the row's other helpers". ⚠️ Its read index is created with an EXPLICIT name
(`boq_row_helper_edit_sheet_row_index`): Postgres index names are schema-wide, and `frappe.db.add_index`'s default name
(built from the field names alone) is the one `BoQ Row BCS Rate`'s index already holds, so `CREATE INDEX IF NOT EXISTS`
skipped it silently on the first migrate.

**`BoQ Summary Inputs`** (BCS-5) — standalone, `track_changes: 0`, autoname `BSI-.YY.-.#####`: what the user enters on the BoQ
summary of a BoQ's main page - ONE current record per BoQ (freeze-and-supersede: `input_version` / `is_current` / `edited_at`):
`area_sqft`, `covered_sheets` JSON `{"sheets": [...]}`, and per installation part a Currency figure + a Check
(`area_cost_override` / `area_cost_overridden`, `floor_cut_override` / `floor_cut_overridden`). Endpoints in
`api/boq/wizard/boq_summary.py`: `get_boq_summary_inputs` (GET), `save_boq_summary_inputs` (POST), Admin + Estimates only;
`carry_summary_inputs` is internal (`revision.confirm_revision_mapping`). Its one DocPerm row is `BoQ Row BCS Rate`'s Nirmaan
Estimates Executive row; no `boq` search index (the bare name `boq` is taken); its read index has the explicit name
`boq_summary_inputs_boq_current_index`. Rules: `boq-pricing-editor.md` § "The BoQ summary on the BoQ's main page".

### Endpoints — `api/boq/wizard/bcs.py`

| Endpoint | Kind |
|---|---|
| `set_bcs_enabled` | whitelisted POST |
| `confirm_bcs_columns` | whitelisted POST |
| `get_bcs_state` | whitelisted, GET-capable |
| `get_sheet_bcs_rates` | whitelisted, GET-capable |
| `save_row_bcs_rates` | whitelisted POST |
| `bcs_is_ready` | **not an endpoint** — the shared predicate, re-exported from the service layer |

### ⚠️ Three owner-locked properties — the reason this is its own module

**1. ONLY THE INPUT RATES PERSIST.** Total Amount and % Margin are ALWAYS computed downstream from
the stored rates plus the sheet's confirmed quantity/amount columns. A stored copy could disagree
with the live sheet, so there is deliberately **no column for either**.

**2. THE READINESS GATE GUARDS BCS WRITES ONLY.** It is **NOT** ANDed into `save_cell_price`'s rate
gate: an unconfirmed BCS section leaves ordinary client-facing pricing fully editable. **The failure
mode is what makes this load-bearing — getting it wrong silently freezes client pricing in
production**, every rate cell read-only for a reason nobody on the screen can see. A test greps
`pricing.py` to keep the separation true.

`save_row_bcs_rates` runs exactly four gates —

    committed cell exists -> sheet not deliberately locked -> BCS readiness -> single-editor lock

— and **SKIPS, on purpose**, the three that guard a CLIENT rate: the mandatory amount-formula gate,
the ASYMMETRIC priceability gate (so **a qty-less Preamble IS costable**), and the category gate.
Cost is a separate axis with its own two-column confirmation; someone must be able to cost a job
while amount formulas are still being declared and rows are still being categorised. **The asymmetry
IS the decision — do not add any of the three "to restore consistency".** Each skip is pinned by its
own test.

**3. BCS NEVER REACHES `export_priced_workbook`.** That export is handed to the CLIENT, so a BCS
value in it leaks what the job costs us — **cost, every BCS-derived total, and the margin alike**.
The exclusion holds **by construction**: the export reads `BoQ Cell Pricing` and names three fields
explicitly (`excel_row`, `col_letter`, `rate`), while BCS lives in its own doctype with no
`col_letter` at all. Pinned by a standing guard in `test_export_writeback.py`, which is
**anti-vacuous by design** — it first asserts the BCS rows genuinely exist for the exported sheets,
so a pass can never mean "there was nothing to leak".

⚠️ **A NEW STORED COST FIELD MUST BE SEEDED INTO THAT GUARD'S FIXTURE.** This has already gone wrong
once: when storage widened to a third field, the guard kept seeding only the two halves, so on the
whole axis the widening opened it was passing because there was nothing there to leak — and a
combined-rate sheet uses that field and *only* that field, so its cost could have reached a client
workbook with the guard green.

### The readiness predicate lives in `services/`, and it had to

`bcs_is_ready(boq_name, sheet_name, committed_version) -> bool` — BCS enabled for this sheet+version
AND both columns confirmed. A pure read; never mutates; never throws for a missing sheet (an
uncommitted or re-committed-away version is simply *not ready*).

It sits in **`services/boq_bcs/readiness.py`**, not in `api/`, because reaching it from the carry
engine closes a ring verified at module level:

```
committed_carry -> bcs -> pricing -> committed_carry
```

`bcs.py` imports `pricing`; `pricing.py` imports `committed_carry`. **No placement anywhere inside
`api/` avoids it** — `cross_boq_carry` imports both and `commit_pipeline` is a third dependent — so
the predicate moved DOWN to the layer both sides may import (`api -> service` is the one legal
direction). `bcs.py` imports the name straight back, so `bcs.bcs_is_ready` still resolves and no
caller changed. Precedent is exact: `committed_carry` already reaches classification state through
`services/boq_category/persist.py`, never the sibling api module.

⚠️ **`committed_version` IS COERCED here, and that must not be "simplified" away.** The obvious model
for a service-layer predicate over `BoQ Sheet` is `persist.is_sheet_classification_frozen`, which
filters the same doctype on the same key but passes the version **RAW**. Measured, both halves:

- a **numeric string** is fine either way — PostgreSQL casts the unknown-type literal to bigint, so
  the raw form answers identically;
- a **non-numeric** version is where the raw form fails, and it fails far worse than silently:
  PostgreSQL raises `invalid input syntax for type bigint`, which **aborts the enclosing
  transaction** and takes every later statement with it. On the carry path that transaction also
  holds the rate writes, so a raw driver error replaces a named refusal and rolls the whole carry
  back.

That matters more here than at most call sites because this predicate's failure mode is a **silent
skip** (below). `_coerce_int` is a deliberate three-line duplicate of `pricing._coerce_int` — copied
rather than imported because importing would re-close the ring, and copied rather than replaced with
a bare `int()` because that would change *which exception* a malformed version raises.

⚠️ **RAW-vs-COERCED ASYMMETRY ON ONE PATH (documented, currently safe, deliberately not "fixed").**
`committed_carry` calls `persist.is_sheet_classification_frozen(..., ctx.dest_version)` **raw** and
`bcs_is_ready(..., ctx.dest_version)` **coerced** — the same value, on the same carry path. It is
unreachable today: `_CarryCtx.dest_version` is annotated `int`, and both production builders read it
from the `BoQ Sheet.commit_version` **Int** column. It is recorded because the raw shape's failure is
transaction-aborting rather than local, so if a future caller ever supplies a non-DB version, the
first of those two calls destroys the carry. Changing `persist.py` is a `boq_category` decision, not
a BCS one.

### The carry layer — `bcs_costs`, the fifth opt-in layer

`bcs_costs` joins `committed_carry.LAYER_KEYS`, so **one registration lights both carry surfaces**
(the cross-BoQ revision carry and the within-BoQ copy-forward). No migration — the three carry
provenance fields were provisioned at S1.

- **`carry_bcs_cost_layer` mirrors `carry_category_layer`, not an `_ANNOT_LAYERS` entry**, because it
  needs a **sheet-level guard slot** and the generic annotation walker has none. It does **not** copy
  the category layer's per-discipline fan-out: a BCS identity has no `discipline` dimension.
- **Three writes resolve against the DESTINATION**: `node` (a per-version pointer — carrying the
  source's would point a new cost row at an old node), `description` (it is the match guard *for the
  row the cost sits on*), and `bcs_version` (`max(prior at destination) + 1`, never the source's and
  never a hardcoded `1` — a frozen prior can exist with no current).
- **Carried verbatim**: all three rate inputs independently, `is_filled`, and `rate_source` —
  provenance of the *numbers*, which survives a copy, as distinct from provenance of the *record*.
- ⚠️ **`bcs_rated_at` is carried VERBATIM and stays OLDER than the carry**; `carried_at` is the fresh
  stamp. Mirrors the `human_verdict_at` precedent. HONEST CAVEAT: no live reader tie-breaks on
  `bcs_rated_at` today, so this is forward-looking rather than load-bearing right now.
- **Provenance is keyword-REQUIRED** (after a bare `*`, no defaults) — an unstamped carried record is
  a `TypeError` at the call site, not a `None` discovered in the database later.
- ⚠️ **THE CARRY MUST NEVER ROUTE THROUGH `save_row_bcs_rates`.** That endpoint is a **whole-row
  snapshot**: it coerces every absent rate to `0.0` and writes all three unconditionally, so a source
  row holding only a combined rate, carried through it, would silently **zero** a supply/install pair
  the destination already held. This is a data-integrity ruling, not a style choice; it is pinned
  both behaviourally and structurally.
- **THE SILENT SKIP (owner ruling).** The readiness guard runs **first** and is sheet-scoped. A
  destination that is not BCS-ready yields the zero outcome: nothing written, **no exception**, and
  the rest of the carry — rates included — proceeds. Refusing the whole action instead would let one
  unconfigured cost section block a rate carry the user actually asked for. **What makes the silence
  acceptable is that the plan read runs the same guard** through the same dispatch, so a not-ready
  sheet reports zeros, the layer renders disabled, and nothing is ever offered that would be dropped.
  **The guard must never move behind the `apply` branch.**
- **Default OFF in the client, never in the server.** An omitted `layers` payload is rates-only, so a
  client that never learned about `bcs_costs` keeps the earlier behaviour exactly. ON is the
  exception, not the rule, and an internal cost rate is the last layer on which to relax that.

### BCS-S9 — BCS Total Amount as a formula TARGET, and what it cost the export boundary

`BCS Total Amount`'s rule (`quantity × summed cost boxes`) was hardcoded in the frontend, so it
could be neither seen nor varied per sheet. It is now a declarable formula.

- **NO NEW SCHEMA.** It reuses `BoQ Cell Amount Formula` with `target_value_field = "bcs_total"`
  (`pricing._BCS_TOTAL_TARGET` / `_BCS_TARGET_FIELDS`). No doctype change, no migrate, and it
  rides the `column_formulas` payload + `save_amount_formula` that already existed.
- **`save_amount_formula` branches for it:** a BCS target SKIPS the committed-column match (BCS
  Total is screen-only — requiring a column would reject every BCS formula), refuses a non-null
  `target_value_key` / `target_rate_subkey` (no area or kind axis), and **forces `target_col` to
  NULL**.
- **New operand vocabulary** `_BCS_OPERAND_FIELDS` = `bcs_supply` / `bcs_install` /
  `bcs_combined` / `bcs_qty`. None resolves through `column_role_map` — the first three come from
  the row's `BoQ Row BCS Rate`, the last from the sheet's confirmed BCS quantity source.

⚠️ **THIS IS WHERE THE EXPORT BOUNDARY STOPPED BEING STRUCTURAL. READ BEFORE TOUCHING EITHER SET.**

Property 3 above says BCS never reaches `export_priced_workbook`, and that the exclusion holds
**by construction** — BCS lived in its own doctype, so the formula layer had no way to *name* a
cost. **S9 gives the shared formula vocabulary BCS operands, so construction no longer does the
work on its own.** Two DIRECTIONAL rules in `_validate_formula_operands` now do it:

    a bcs_total target may use ONLY _BCS_OPERAND_FIELDS  -- it cannot reach into sheet data;
    an amount  target may use NONE of them               -- cost cannot reach a client column.

**The second is the one that matters, and it is not theoretical.** An amount column's computed
VALUE is what the export writes, so a cost operand inside a client amount formula would leak the
cost as a **NUMBER** — invisible to any audit of the export's field list, which is exactly the
audit the old by-construction argument rested on. Both directions run on EVERY save (the amount
side too, though nothing on that side changed) and are pinned by their own tests. **Do not relax
either "for symmetry".**

Because enforcement replaced construction, the export carries a **SECOND, INDEPENDENT STOP**:
`export_template_workbook.resolve_target_col` returns `None` unconditionally for a target in
`_INTERNAL_ONLY_TARGETS`, **before** either resolution path — so even a record whose `target_col`
somehow survived non-null cannot be placed. One enforcement point for a leak of this kind is not
enough; keep both.

### BCS-S10 / S11 — the % Margin operands became formula targets too

`% Margin = (1 − cost / amount) × 100`. Both operands are now declarable; **the RATIO is not.**

| Target | Means | May name |
|---|---|---|
| `bcs_total` | BCS Total Amount | `_BCS_OPERAND_FIELDS` — the cost boxes, plus the sheet's qty columns |
| `boq_total` (S10) | the margin's DENOMINATOR ("BOQ Total") | `_BOQ_OPERAND_FIELDS` = the sheet's Amount columns |
| `bcs_margin_cost` (S11) | the margin's NUMERATOR | `_MARGIN_COST_OPERAND_FIELDS` = BCS operands **+ `bcs_total`** |

`_TARGET_OPERAND_WHITELIST` is the one table driving `_validate_formula_operands`; every other
(amount) target may name none of the BCS fields. All three are in `_BCS_TARGET_FIELDS` (screen-only
→ `target_col` forced NULL) and in the export's `_INTERNAL_ONLY_TARGETS`.

⚠️ **`bcs_total` IS BOTH A TARGET AND AN OPERAND, deliberately.** Choosing "BCS Total Amount" as the
margin's cost must mean *whatever that column currently computes*, not a frozen copy of the rule it
had when the margin was configured — so the numerator resolves it live, through its own formula.

⚠️ **THE RATIO'S SHAPE STAYS IN CODE, AND NOT OUT OF CAUTION — IT IS INEXPRESSIBLE.** `(1 − … / …)
× 100` needs the literals `1` and `100`, and `_validate_formula_structure` rejects a `literal` node
outright ("Numeric literals are not allowed in a formula") — a rule that exists so nobody writes
`Total Quantity × 450` in place of a rate reference. Keeping the wrapper in code is also what keeps
`bcsMarginPercent`'s three guards unbypassable: zero denominator, non-finite, and a **NEGATIVE**
denominator, which flips the inequality so −100 charged against 50 cost computes as **+150%** — a
loss displayed as a profit. **Do not add a `bcs_margin` target.**

### ⚠️ BCS-S12b — the two-operand-set bug, and what it says about the backend suite

**S12 folded the sheet's qty value_fields into `_BCS_OPERAND_FIELDS`, the single set BOTH
directional rules read. The leak rule then refused `qty_total` on an AMOUNT target as though it
were internal cost — so `Total Quantity × Rate`, the canonical amount formula, became unsaveable
on every sheet, with an error message about BCS cost that had nothing to do with what the user
had built.** There are now two sets and they must stay two:

- `_BCS_ONLY_OPERAND_FIELDS` — what an AMOUNT target may NEVER name (the internal cost figures);
- `_BCS_OPERAND_FIELDS` — what a BCS target MAY name: the above **plus** the qty columns.

The two rules point in opposite directions, so they cannot share a set.

⚠️ **NOTHING ON THE FRONTEND CAUGHT THIS**, and nothing could: 1356 vitest tests and a clean
`tsc` stayed green throughout, because the rule lives server-side. It surfaced the moment the
backend suite ran, as a `setUpClass` error — which had also been **masking 15 further tests**
(64 ran, 79 after the fix). Treat a `setUpClass` error as a suite-wide outage, not one failure.

⚠️ **THE BACKEND SUITE HAD BEEN UNRUNNABLE FOR THE WHOLE ARC** — `import anthropic` failed at
module load (the package is a declared dependency in `pyproject.toml`; the container simply
lacked it). Every slice from F5 to S12 was written against a frontend suite alone. If the import
breaks again, fix it before writing code, not after.

### BCS-S12 — the two column pickers were removed, and readiness relaxed WITH them

Owner ruling 2026-08-07. The BCS dialog is now a switch: *Turn BCS on* / *Turn BCS off* / Cancel.
Which quantity and which amount a sheet measures against is chosen in the two formula dialogs,
which name the sheet's REAL columns (with Excel letters) instead of a separate confirmation.

⚠️ **`bcs_is_ready` IS NOW JUST `bcs_enabled`, AND THE TWO CHANGES MUST NEVER BE SEPARATED.**
`save_row_bcs_rates` refuses every cost write while readiness is false. With no UI writing
`bcs_qty_source` / `bcs_amount_source`, re-adding the confirmation requirement would make readiness
permanently FALSE — BCS would switch on and stay silently read-only forever, with no message
anywhere saying why. Re-adding the condition requires re-adding the pickers in the same edit.

- `_QTY_VALUE_FIELDS` (`qty_total` / `qty_by_area`) joined `_BCS_OPERAND_FIELDS`, so a BCS formula
  names the sheet's real quantity column. **`bcs_qty` is RETAINED** — formulas stored before S12
  still resolve through the old confirmation.
- **`confirm_bcs_columns` still exists and both JSON fields are still stored and read** (as the
  built-in defaults' seed on pre-S12 sheets). Nothing is orphaned and no sheet's numbers moved.
  `services/boq_bcs/sources.py` + `parity_cases.json` therefore stay live — do not delete them as
  dead code; the endpoint is still their caller.
  ⚠️ **AMENDED AT BCS-EXP-1: `confirm_bcs_columns` calls them, but NOTHING CALLS
  `confirm_bcs_columns`.** Grep the frontend — the UI calls `set_bcs_enabled`, `get_bcs_state`,
  `get_sheet_bcs_rates` and `save_row_bcs_rates`, and nothing else. So a sheet enabled after S12
  carries no `bcs_qty_source` **and there is no way in the product to give it one**. Measured
  2026-08-19: six of the seven BCS-enabled current sheets have none. Anything reading the
  confirmation must therefore have a fallback — see below.

### BCS-EXP-1 — the two DERIVATIONS moved onto the server (2026-08-19)

`services/boq_bcs/sources.py` gained `derive_qty_columns(source, descriptors)` and
`live_rate_kinds(descriptors)`, mirroring `bcsColumns.bcsQuantityColumns` / `bcsLiveRateKinds`.
They answer the question that comes BEFORE a pick exists: given only the sheet's own shape,
which columns does BCS use? Needed because the coming BCS export writes cost columns and an Excel
`BCS Total Amount` formula, and **no server code has ever computed a BCS number**.

- **`derive_qty_columns`** — a stored confirmation wins where one exists (pre-S12 sheets are
  unchanged); else the scalar `qty_total` column; else the per-area quantity columns. ⚠️ **SCALAR
  BEATS PER-AREA IS NOT A PREFERENCE** — concatenating both is the double count
  `decide_qty_source` refuses as `mixed_shapes`. The fallback must not be able to express what
  the confirmation forbids.
- **`live_rate_kinds`** — the halves-beat-combined ruling, server-side. 22 of 553 sheets map all
  three; BOQ-26-00161's Electrical sheet is one, so it fires on real data.
- The module docstring's purity line was **widened honestly** — it claimed every function is
  `(picks, descriptor index) -> dict`, and these two are not.
- Both are pinned by `parity_cases.json` (`version` 2) → `derived_qty_cases` (7) /
  `rate_kinds_cases` (11), read by `test_sources.TestTheTwoDerivations` AND
  `bcsColumns.test.ts`'s `derivation parity` group. **Each case carries its OWN `descriptors`**,
  unlike the pick cases: these rules describe a WHOLE SHEET's shape.

⚠️ **THE DEFECT IT UNCOVERED, AND WHY THE GUARD IS SHAPED AS IT IS.** The browser's
`PER_AREA_SUBKEY_TO_BCS_KIND` keyed `supply` / `install` / `total` — the per-area **AMOUNT**
vocabulary. A per-area **RATE** spells its kind `supply_rate` / `install_rate` / `combined_rate`
(`classifier._RATE_ROLE_TO_KIND`), and `review_screen._build_column_descriptors` writes whichever
applies into the SAME generic `rate_subkey` slot. So a per-area-rate sheet got **no cost boxes at
all**, silently. It was invisible because the browser's own fixtures carried the same wrong
spelling — mirror and test green together. Fixed on both sides here; **0 of 681 current sheets map
a per-area rate role**, so nothing shipped changed shape.
`test_the_fixture_subkeys_come_from_the_producer` now asserts the fixtures and the maps against
**`classifier`'s own maps**, not against the other mirror — agreement between two mirrors is
exactly what did not catch this — and asserts the two vocabularies are disjoint, without which
the guard would be toothless.

### BCS-EXP-2 — `export_bcs_writeback.py`, the INTERNAL priced workbook (2026-08-19)

`api/boq/wizard/export_bcs_writeback.export_priced_workbook_with_bcs` — the client export PLUS
the cost block, appended as new columns exactly the way `Nirmaan Remarks` is appended.

⚠️ **A SEPARATE MODULE, AND `export_writeback.py` HAS ZERO DIFF.** The standing guard greps that
module's source for `bcs` case-insensitively, so a flag on the existing endpoint would break the
thing that makes the client boundary structural; and the owner asked for the two to be separate.
**Every stamping helper is IMPORTED** (one definition each); only the ~40-line orchestration loop
is duplicated. A stamping RULE changes once and both exports inherit it — the pass ORDER must be
changed in both.

- **Columns:** `BCS Cost (Supply)` + `BCS Cost (Installation)` (or one `BCS Cost`), then
  `BCS Total Amount`, then `Nirmaan Remarks`. The block is written BEFORE the remarks, which is
  what puts remarks last — the remark scan steps right past anything non-empty.
- ⚠️ **THE TOTAL IS AN EXCEL FORMULA, NOT A NUMBER.** No server code has ever computed a BCS
  number; the arithmetic lives in `bcsColumns.ts` and depends on the screen's live drafts and
  reconciliation choices. Emitting Excel means no second implementation of an owner-locked rule.
  A DECLARED `bcs_total` formula is translated (4 of the 5 costed bench sheets carry one);
  `_ref_to_excel` maps the cost operands to the columns just written, `bcs_qty` to the derived
  quantity cells summed, and everything else through the SHARED `resolve_ref_col`.
- ⚠️ **THE `COUNT` GUARD IS WHAT KEEPS A BLANK A BLANK.** Excel reads an empty cell as 0, so an
  unguarded Total would render a confident `0` where the screen renders blank + *no quantity*.
  Built-in rule ⇒ `=IF(COUNT(<qty>)=0,"",…)` (`bcsRowQuantity` blanks only when NOTHING
  resolves); declared formula ⇒ `=IF(COUNT(<refs>)<n,"",…)` (`evaluateBcsTotalFormula` returns on
  the FIRST unresolved ref). **Not interchangeable.** `COUNT` counts numerics, so a genuine 0
  quantity still computes and still reads 0 — as it does on screen.
- **A row with no `BoQ Row BCS Rate` record gets nothing at all.** Presence is the whole test,
  and it mirrors the browser: a stored row always carries three numbers (the whole-row snapshot
  coerces absent ones to 0.0), an absent record yields null on all three.
- **Fidelity:** the client guard reused with one term adjusted — `before + exactly the formulas
  written`. Miscounting ABORTS the export and produces no file (reject-mutates-nothing).
- ⚠️ **IT WRITES NOTHING TO THE DATABASE — `last_exported_at` is NOT stamped** (owner ruling).
  That field means "when the CLIENT last got this sheet" and drives the changed-since-export
  chip; stamping it internally would make the chip claim the client holds something they never
  got. No DB write means no commit — both pinned by a grep test.
- **Access:** `_require_bcs_export_access` REUSES `api/pricing/workbook._require_pricing_access`
  (admins + estimation, the DB-verified `PRICING_ACCESS_SET`) and re-voices only the refusal, so
  who-may-see-a-margin has ONE definition while the message still names what was attempted.
  Gated FIRST, before the BoQ is resolved.
- **Refusals:** a template-origin BoQ by name (it has no source workbook — its priced export is
  built from scratch by a different generator); a BCS-off / grid-only / rate-column-less /
  cost-less sheet is exported PLAIN with its reason in `cost_skipped`.
- **No `% Margin` column** (owner ruling): the denominator is "the figure on screen", which on
  an unpriced-source workbook is the formula value rather than the document's 0 — not
  reproducible in Excel. The dialog tells the user to add the column.
- Tests: `test_export_bcs_writeback.py` (37). **The separation is pinned from BOTH sides** — one
  test greps the client module for BCS tokens AND asserts this module names them, and another
  exports the same BoQ both ways, so the standing "no BCS in the client file" guard can never
  pass merely because there was nothing to find.

### F5 — the operator vocabulary widened to `+ − × ÷`

`_FORMULA_OPS` (was `{"+", "*"}`). ⚠️ **Operand ORDER became load-bearing:** `+`/`*` are
commutative so nothing downstream ever had reason not to reorder an `operands` list, but for
`-`/`/` the list order IS the arithmetic (`{"op":"-","operands":[a,b,c]}` means `((a−b)−c)`). Any
future pass over a stored tree must preserve it. `_validate_formula_structure` stays STRUCTURAL —
it does not fold operands, so a **zero divisor is not its business**; that is the frontend
evaluator's refusal, exactly as cycle detection has always been F2's rather than F1's.

⚠️ **`export_template_workbook._OP_INFIX` MUST STAY IN STEP WITH `_FORMULA_OPS`.** An operator
missing from that map makes `ast_to_excel` return `None`, which fails SAFE (a blank amount cell)
but **silently drops a formula the sheet really has**. This was missed in the F5 plan and caught
only while building. Left-associativity needs no special handling there — `ast_to_excel` wraps
every operator node in its own parentheses, so `(A5-B5-C5)` and `(A5-(B5+C5))` both read in Excel
exactly as the evaluator folds them.

⚠️ **THREE TESTS USED `"-"` AS THEIR EXAMPLE OF AN *UNSUPPORTED* OPERATOR** (the frontend
evaluator, `test_pricing`, `test_export_writeback`) and all three had to move to `"^"`. Note the
`test_export_writeback` one in particular: it asserted `ast_to_excel({"op": "/", "operands": []})`
is `None`, which would have **kept passing for the wrong reason** after `/` was promoted — the
empty operands list, not the operator, was doing the work. It now covers both arms.

### The `ast`-not-grep tripwire rule got its second proof (BCS-S12b)

`test_bcs_module_never_touches_the_client_facing_rate_gate` was a substring grep, and it went red
against a **comment** in `pricing.py` that merely named the BCS doctype while explaining where
cost operands come from — exactly the failure this doc predicted ("it fires on the comment warning
against the thing, and the only way back to green is to delete the explanation").

It is now `ast`-based and asks the real questions: does pricing.py IMPORT the bcs module, does it
NAME `bcs_is_ready` / `_guard_bcs_ready`, does it address `"BoQ Row BCS Rate"` as a string
constant in CODE. Comments are invisible to it in both directions.

⚠️ **Its scope also had to NARROW.** Since S9 pricing.py legitimately knows the BCS formula target
tokens and their operand vocabulary — knowing a target name is not calling the readiness gate. A
blanket "no BCS strings anywhere in pricing.py" would forbid the formula layer the owner asked for.

### Structural tripwires guarding all of the above

Three of this layer's properties are held by tests that read **source structure**, not behaviour.

⚠️ **They read the module through `ast`, never a substring grep, and that distinction is earned.**
Written first as `assertNotIn(...)`, such a tripwire goes **red against the module's own docstring
stating the prohibition** — it fires on the comment warning against the thing, and the only way back
to green is to delete the explanation. A presence-side grep is worse still: it fails **open**, since
a comment naming the path satisfies it while the import it guards is gone. The `ast` form asks the
real questions — *does this module DEFINE this name?*, *does this module IMPORT that module?* — and
leaves prose alone in both directions. **Write the next one this way from the start.**

### BCS-EXP-6 — the `% Margin` column on the internal export (2026-08-19)

A fourth column after `BCS Total Amount`, as a live Excel formula. **REVERSES owner ruling Q8.**

⚠️ **THE Q8 BLOCKER WAS MISATTRIBUTED, AND THE MISREADING IS THE REUSABLE LESSON.** `CLAUDE.md`
said the ratio "cannot" be a formula because it needs the literals `1` and `100`. That is a fact
about the **in-app builder**, which has no literal token — never about the EXPORT, which had been
writing literals (`COUNT(...)<n`, `""`) since BCS-EXP-2. A constraint stated without its scope
reads as absolute.

**`_write_margin_column`** — its own function, returning `{column, formulas, reason}`:

- **Numerator (cost).** A declared `bcs_margin_cost` wins; else a REFERENCE to the Total column
  this module just wrote. ⚠️ **A reference, never a re-derivation** — that is what keeps the file
  live (edit a cost, the Total and the margin both follow) and what stops a second copy of the
  Total's rule drifting. `bcs_total` is both a TARGET and an OPERAND, and it translates to Excel
  perfectly for exactly that reason.
- **Denominator (amount).** A declared `boq_total` wins — and needed **zero new code**, because
  every operand it may name (`_BOQ_OPERAND_FIELDS = _AMOUNT_VALUE_FIELDS`) already resolves
  through the shared `resolve_ref_col`. Else the new `sources.derive_amount_columns`.
- ⚠️ **A declared denominator that resolves on no row does NOT fall back to the default.** It
  states which figure the margin measures against; substituting another produces a percentage
  nobody asked for, and it looks right.

**★ THE SIGN GUARD IS WHY THE COLUMN SHIPS.** `=IF(OR(COUNT(F2)=0,F2<=0),"",((F2-I2)/F2)*100)`.
A negative denominator flips the inequality — amount -100 against cost 50 gives **+150%**, a loss
shown as a profit — so a hand-typed `=(F2-I2)/F2*100` is right on every ordinary row and
catastrophically wrong on that one, silently. Zero rides the same test. **NOT-FINITE gets no
guard deliberately**: unreachable in Excel once the denominator is non-zero, and a dead branch in
a guard chain reads as a fourth rule.

**`_guarded` gained `extra_tests`, not a second wrapper** — ONE guard builder in the module. A
single test skips the `OR`, so the ordinary Total's string is **byte-identical** to before.

⚠️ **THE BLANK-WITH-A-REASON PROPERTY IS THE ONE CASUALTY, and it is stated rather than glossed.**
`BcsComputedCell` explains every blank in a tooltip; a workbook has none. The guard is therefore
left LEGIBLE IN THE CELL, so clicking a blank margin shows which test refused it.

**Three skips, each its own sentence** (`maps no amount column` · `has no BCS Total Amount
column` · `could not be resolved on any costed row`), reported on the **BLOCK** as
`margin_skipped` — **never in `cost_skipped`**, because such a sheet DID get a cost block. The
anti-drift reason guard was widened to read block-level reasons; without that it would have gone
on comparing only `cost_skipped` and still read green.

**`derive_amount_columns` (services/boq_bcs/sources.py)** — the THIRD mirrored BCS rule. Tiers:
confirmed pick → scalar total → supply/install halves → per-area. **Two tiers exist only to stop
a double count** (a total contains its halves; a scalar contains its per-area parts) — the same
harms the pick path refuses as `mixed_kinds` / `mixed_shapes`, so the fallback must not express
what the confirmation forbids. Pinned by `parity_cases.json` **v3** → `derived_amount_cases` (10),
read by BOTH suites, with the two precedence cases ordered **adversarially** (losing tier first)
and a test asserting they are.

Tests: `test_export_bcs_writeback` **67** (was 48), `test_sources` **75** (was 72). Client modules
still **zero-diff**. No schema change — `bcs_amount_source` already existed.

### BCS-EXP-7 — two corrections from the live check (2026-08-19)

Owner's live click-through produced two changes. Both are in `export_bcs_writeback.py` only;
the client modules stay **zero-diff**.

**1. `Nirmaan Remarks` moves BEFORE the BCS block — REVERSES planning Q9.** The final layout is
`… client data | Nirmaan Remarks | BCS Cost(s) | BCS Total Amount | % Margin`: the remark column
keeps the position it holds in the CLIENT export, and everything INTERNAL sits beyond it.

⚠️ **THE REVERSAL TOUCHED NO ARITHMETIC — ONLY THE CALL ORDER.** `_write_remark_column` and
`_write_bcs_block` both scan rightward from the true data edge past any occupied column, so
whichever runs first claims the nearer one. Neither knows the other exists, and there is no
offset anywhere. The mutation that swaps the two calls back turns **14 tests red**.

⚠️ **THE LAYOUT IS PER SHEET, NEVER WORKBOOK-WIDE.** A sheet with no remarks has no remark
column, so its block still starts one column earlier — the `Elec ` / `HVAC ` fixtures differ for
exactly this reason and a test pins both. Reading a single workbook-wide offset off one sheet is
the mistake this guards against.

**2. A filled BCS cell carries a light-blue fill** (`_BCS_FILLED_HEX` / `_fill_bcs_cells`) — the
counterpart of `export_writeback._apply_priced_highlight`'s teal on a stamped rate cell: mark
what actually got written, so a reader sees which rows were costed without reading numbers.
Costs, Totals and margins all count as figures.

- ⚠️ **CELLS, NEVER COLUMNS.** An uncosted row's BCS cells are empty and stay **unfilled**.
  Filling the column's full height would claim every row is costed — the same false statement in
  colour that the COUNT guard exists to stop the Total making in numbers. The **header is not
  filled** either (a label, not a figure; the rate highlight marks no header).
- ⚠️ **IT DELIBERATELY REUSES THE USER PALETTE'S `blue` (`BDD7EE`), which the rate highlight
  deliberately AVOIDS.** The rate highlight sits on a SHEET column where a user colour tag can
  also land, so a shared hex there would make a system mark read as a user tag. The BCS columns
  are ones this module APPENDS, and a user tag is addressed by `(col_letter, excel_row)` against
  the committed grid — it can never resolve to a column that did not exist when the grid was
  committed. The collision is **structurally unreachable here**, which is what makes matching the
  palette's own "light blue" the least surprising choice rather than a near-miss shade.
- A fill sets `.fill` and nothing else; the number or formula in the cell is untouched (pinned).
- ONE fill pass runs LAST over the collected cells, so a cell is marked exactly once.

Tests: `test_export_bcs_writeback` **73** (was 67). Mutations: swap the call order → 14 red; fill
the whole column height → 1 red; drop the fill pass → 2 red.

**#8 NARROWED -- an item MAY parent an item (2026-08-19, owner ruling; ADR-0008 Amendment A).**
Structural ERROR #8 `line_item_parent_not_preamble` no longer fires for item-under-ITEM. It fires
ONLY when a Line Item's parent is a note / subtotal marker / repeated header (`node_type == "Other"`).
Rationale: bills genuinely nest a sub-item under its parent item, the review parent picker has always
allowed the move (it greys out cycle-unsafe rows only), and the fully-hard gate then refused to
finalize with no override -- a dead end reachable in two clicks. **ONE predicate, TWO sites:**
`commit_validation.line_item_parent_ok(parent_node_type)` (mirroring `preamble_parent_ok`) is read by
`validate_node_plan` #8 AND by the durable `integrations/controllers/boq_nodes.py` backstop --
relaxing either alone re-opens the review-finalizes/commit-throws asymmetry ADR-0008 exists to close.
**The wire code string is UNCHANGED** (`line_item_parent_not_preamble`): it is the discriminant of the
frontend `StructuralBreak` union; only its user-facing sentence moved. #7 is UNTOUCHED, so a
sub-heading under an item still blocks. **WARNING #16 widened to Line Item in the same change and must
stay** -- `pricingRollup` sums a node's own amount PLUS its descendants', so a priced parent item
double-counts exactly as a priced heading with children does; advisory only, never blocking, voiced
per node type. Tests: `test_commit_validation` 51->55, `test_review_screen` 273->275 (new
`NestedItemSheet`/`NestedItemSheet2` fixtures assert the positive case at BOTH the gate and the
read endpoint), `test_boq_nodes` 78 (the controller test flipped to assert item-under-item INSERTS),
`test_is_excluded_filter` 7 (its #8 producer moved to a note parent -- only the is_excluded filter is
under test there). **The AI/Gemini prompts FOLLOWED (owner Option B, same day):** both stated the
prohibition, which had become false. ONE sentence, VERBATIM-IDENTICAL on both engines, replaces it --
"- A line_item may be the parent of another line_item when the child row is a sub-component or a
breakdown of it; otherwise a line_item's parent is the preamble heading its section." Gemini's row-type
line dropped its "Never a parent of another line_item" clause too (it says the rule TWICE). Done
pin-first-reword-second (3 pins moved, shown RED against the unchanged prompts, then the prompts
edited). NEW `test_line_item_parent_rule_is_identical_on_both_engines` mechanically guards the
cross-engine drift the two per-file pins could not see. Note-under-note silence untouched + still
negative-pinned. `test_boq_ai_assist` 32, `test_boq_gemini_assist` 15->16, `test_ai_assist` 50,
`test_gemini_assist` 36. **UNVERIFIED against real model behaviour** -- no test sees a model reply and
the classification corpus is spent; a live AI pass is owed.

---

## RMF-1 -- the rate-master DEPLOYMENT FREEZE (backend as-built, 2026-08-18/19)

Commit `df40227e`. Full slice record incl. cert: `frontend/.claude/plans/boq-upload-plan.md`
("Build slice RMF-1"). Load-bearing invariants are in
`.claude/context/domain/boq-rate-master.md`; this is the as-built.

### Doctype -- `BoQ Rate Master Freeze` (Single, MIGRATE-CARRYING)

| Field | Type | Notes |
|---|---|---|
| `freeze_section` | Section Break | "Deployment Freeze" |
| `frozen` | Check, default `0` | the flag |
| `frozen_by` | Data, read_only | who SET the current freeze; `Data` not `Link` (the `BoQ Sheet` precedent) |
| `frozen_at` | Datetime, read_only | when; the banner renders it as ELAPSED time |

`issingle: 1`, `track_changes: 1`, permissions `System Manager` only. Minimal controller, no
`validate` (a Single has no identity to validate, and the two provenance fields are only ever
stamped together by the service writer). **No `patches.txt` entry** -- a new doctype is created by
sync, as `BoQ Rate Master Snapshot` / `BoQ Rate Master Retirement` already were. It DOES grow the
pullers' migrate obligation.

### Service -- `services/boq_rate_master/freeze.py`

`FREEZE_DOCTYPE` · `BLOCKED_MESSAGE` · `get_freeze_state()` · `is_frozen()` · `guard_not_frozen()` ·
`set_freeze_state(frozen, user)`.

- Lives in `services/` because `csv_importer` (a service) must import it and may not reach into
  `api/` -- the `services/boq_bcs/readiness.py` relocation precedent.
- **Never reads request context.** `set_freeze_state` takes the actor as a PARAMETER; the admin gate
  stays in `api/`, where `frappe.session.user` belongs.
- `get_freeze_state` **fails OPEN** and reports provenance ONLY while `frozen` is true, so a
  half-cleared row can never render a banner claiming a live freeze.
- `set_freeze_state` does NOT commit -- the caller commits (the
  `_write_category_gate_override_cleared` contract).

### Endpoints (`api/boq/rate_master.py`)

| Endpoint | Gate | Notes |
|---|---|---|
| `get_rate_master_freeze` | `_require_login` | drives the banner; a non-admin must be able to SEE a freeze |
| `freeze_rate_master` | `_require_rate_admin` | idempotent; a re-freeze preserves `frozen_at` and writes no Version row |
| `unfreeze_rate_master` | `_require_rate_admin` | idempotent; NO check on who set it (R6) |

Both writes return `{ok, changed, frozen, frozen_by, frozen_at}`.

### Guard placement -- SIX inline + ONE self-guard

`freeze.guard_not_frozen()` sits immediately AFTER `_require_rate_admin()` in the four WRITE
endpoints (`update_rate_master_item`, `create_rate_master_item`, `deactivate_rate_master_item`, `apply_rate_master_csv`;
`update_rate_config_param` and `update_rate_config` were removed in ADP-5a, owner D9), and at the TOP of
`csv_importer.apply_plan`, ahead of `build_plan`.

**Gate order is admin-first, freeze-second** so a non-admin gets the honest "Not permitted" rather
than being told to contact someone about a freeze they could never have worked around
(`test_rmf_09b`). **Reject mutates nothing** -- every call site guards before target resolution, plan
build, snapshot or write; `test_rmf_05` pins that a refused CSV apply writes no snapshot either.

The three READ endpoints and `build_plan` are UNGUARDED, deliberately -- see the R3 invariant in
`.claude/context/domain/boq-rate-master.md`.

### Tests -- `TestRateMasterFreeze` in `api/boq/test_rate_master.py` (152 -> 170)

`test_rmf_01` inert-by-default · `02`/`02b` message verbatim + cross-language pin (reads the `.ts`) ·
`03` all 7 write paths refuse · `04` **the three reads succeed while frozen** · `05` mutates nothing ·
`06` lift restores everything · `07` who+when+Version · `08` any admin lifts another's, attributed ·
`09`/`09b` non-admin refused, gate order · `10`/`10b` idempotence, clock not restarted · `11` stale
provenance hidden · `12` pricing unaffected · `13` one definition, two call sites · `14` guard absent
from `_require_rate_admin` and the reads · `15` `set_single_value` never used.

⚠️ Every test captures the LIVE Single's state and restores **that** (the standing rule), and purges
only the `Version` rows it created -- never the owner's history.

---

## Workbook repair — openpyxl-hostile source files (2026-08-20)

**Symptom:** three customer BoQs "failed to upload". Two genuinely failed, at
`openpyxl.load_workbook()` — the FIRST thing every phase does. The third (`MEP BOM -R2- OTC`)
was fine; its report was unrelated. Excel opens both failing files without complaint.

**Root cause — openpyxl validates OOXML more strictly than Excel, and one out-of-spec
attribute aborts the WHOLE workbook**, not the sheet or the cell:

| File | Defect | openpyxl |
|---|---|---|
| Fidelity Chennai Electrical | `xl/styles.xml` `<family val="38"/>` | `Font.family` is `MinMax(0,14)` → "could not read stylesheet" |
| FR. Coimbatore Combined MEP | `xl/workbook.xml` `_xlnm.Print_Titles` = `#N/A` | "#N/A is not a valid print titles definition" → "could not assign names" |

Neither file is corrupt; both came from a non-Excel writer.

### The fix lives at the FETCH chokepoint, not at the open sites

**12 open sites across 7 modules** touch the source workbook — upload, config preview (×2),
parse, commit, revision entry/mapping/confirm, revision carry, and BOTH rate exports. Fixing at
`BoqReader` would have covered only 6: `sheet_preview`, `commit_pipeline`, `revision_carry`,
`revision._read` and both export modules call **raw openpyxl**. A user could clear upload and hit
the same wall at commit or export, after doing real work.

**All 12 materialise the file through one of two functions** — `sheet_preview._fetch_boq_file_to_tempfile`
(10 sites) and `parse_run._fetch_boq_file_to_tempfile` (1, the `.xlsm`-aware twin). Both end by
handing the caller a private tempfile it already unlinks itself, so `_repair_fetched_workbook`
repairs **IN PLACE just before the return**: two patches, zero call-site changes, no new file
lifecycle. `_repair_fetched_workbook` is defined ONCE in `sheet_preview` and imported by
`parse_run` (local import — `sheet_preview` does not import `parse_run`, so no cycle).

**Repair is TRANSIENT** — the stored S3 object is never rewritten. That preserves the user's
original upload AND makes BoQs already in the system with these defects work with no migration.
**It FAILS OPEN:** if the repair raises, the original file passes through untouched.

### `services/boq_parser/workbook_repair.py` — two rules, deliberately narrow

`needs_repair()` is a cheap scan (reads only the two small XML parts; **0.6 ms** on a healthy
6.7 MB workbook) so the fetch path can call it unconditionally; `repair_in_place()` only rewrites
when it fires (23–221 ms measured). No frappe imports — the api layer owns the logging.

⚠️ **`localSheetId` IS PART OF RULE 2, and it is what separates a fix from a false positive.**
openpyxl resolves a built-in name against a worksheet ONLY when it is sheet-local; a **GLOBAL**
`_xlnm.Print_Titles` = `#N/A` is never parsed and can never raise. Proven on the repo's own
fixtures: `R0_CIVIL INTERIOR & MEP_TABLESPACE…xlsx` (sheet-local) **has always been unreadable
in this corpus**, while `Kohler-BOQ- 06-04-26.xlsx` (global) opens fine and must NOT be rewritten.
Matching the global form flagged Kohler on every fetch for no benefit. User-defined names and
`#REF!` values are left alone — openpyxl tolerates both, and Kohler carries dozens of
lookalike `______xlnm.Print_Titles_2` user names.

⚠️ **The repair must NEVER touch bold, fill or indent** — `classifier.py` reads those three to
detect section headers, so altering them would silently change parse results. `<family>` is a
cosmetic hint nothing downstream reads; that is exactly what makes clamping it safe.

⚠️ **Every zip entry except the two targeted parts is copied BYTE-FOR-BYTE with its original
`ZipInfo`** (preserving compression). That is what keeps an `.xlsm`'s `xl/vbaProject.bin` intact,
and it is asserted by test. A healthy workbook is a genuine NO-OP — forcing a rewrite of the
6.7 MB MEP BOM changed zero entries.

### The diagnosability half

`_upload_file_worker`'s `except` around `BoqReader` **returned without logging**, so these
failures landed in NO Error Log at all — a generic "corrupted" and nothing to read. It now calls
`frappe.log_error()` with the traceback first. `revision.py` needed no change (it propagates).
A repair that FIRES logs at `frappe.logger("boq_upload").info` — **not** `log_error`, or a repaired
BoQ would spam a row on every preview.

Frontend copy (`BoqDropZone.tsx`) no longer says "corrupted": the measured files were valid
workbooks, and the word reads as unrecoverable, so users stopped instead of re-saving from Excel.

### Tests — `services/boq_parser/test_workbook_repair.py` (13)

Damaged fixtures are BUILT AT TEST TIME by injecting the literal defect XML into a synthetic
fixture, with the undamaged original kept as the oracle (repaired must read back identical — the
proof the repair changed presentation, not data). No binaries committed.

Two tests run against the REAL fixture corpus and are the ones that keep the rule honest:
`test_detection_precision_against_the_real_fixture_corpus` (flagged ⇒ openpyxl genuinely refuses
it — this caught the Kohler false positive) and `test_flagged_fixtures_open_after_repair`
(flagged ⇒ actually fixed — covers R0_CIVIL).
