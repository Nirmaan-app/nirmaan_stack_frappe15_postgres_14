# Bulk Import Transactions

*(Renamed from **Bulk Import Outflow** at slice B8a, 2026-09-07 — the module now carries money IN as
well as OUT. **The screen and the route were renamed; nothing else was.** The folder
`services/outflow_import` + `api/outflow_import`, and all five doctypes — `Outflow Import Batch`,
`Outflow Import Row`, `Outflow Row Match`, `Outflow Import Expense Rule`, `Outflow Import Project
Alias` — keep their `outflow_import` names by owner ruling Q1: a doctype rename is a migration with
dynamic links and a unique index riding on it and buys nothing. A user-facing name and an internal
module name do not have to match, and this doc is the bridge between them.)*

An accountant uploads a statement and maps each line to the record it settles, or to the record it
should CREATE. Three settle-side ledgers: `Project Payments`, `Project Expenses`,
`Non Project Expenses`; and, since the bank-statement source, two create-side ones on the money-IN
side: `Project Inflows` and a **negative** `Non Project Expense`.

> ⚠️ **THE PRIME DIRECTIVE IS SCOPED BY SOURCE *AND* DIRECTION — IT IS NOT ABSOLUTE, AND IT USED TO
> READ AS IF IT WERE.** The line below is still the whole truth for **Cashfree**, and the last clause
> is still the whole truth for **every** source:
>
> > **The import PAYS what someone has already approved. It never approves, and it never creates a
> > `Project Payment`.**
>
> Per source:
>
> | Source | Direction | What it does |
> |---|---|---|
> | `Cashfree` | out only (no `direction` stated) | **PAYS** what someone approved. Never creates |
> | `Cashbook` | out only (no `direction` stated) | **CREATES** what a wallet already spent (ADR-0015). Never settles |
> | `ICICI Bank Statement` | **Debit and Credit**, stated per row | **CREATES**, in both directions. All three matcher tiers are dead on this source, measured (ADR-0016). A debit becomes an expense; a credit becomes a `Project Inflow`, a `Non Project Inflow` (#1266) or `Vendor Refunds`. **One exception since #1485 (ADR-0035): a debit whose cheque column names a Payment cheque clears that cheque, paying (and, for a Pending cheque, approving) its payments** — see the #1485 section at the end |
>
> **Nothing here creates a `Project Payment`, from any source, in either direction.** A vendor
> refund on a CREDIT (2026-09-17) is recorded as `Vendor Refunds` records -- one per PO / WO it is
> against, plus one Misc. Expense for the rest -- and each PO / WO record LOWERS that document's
> `amount_paid` (recomputed as Paid payments less refunds; no payment is created). See the 2026-09-17 section at the end. `settle.create_expense_from_row` still hard-guards
> `is_expense_doctype`, and the inflow path is a **new function beside it, never a widened one**.

The three settle-side ledgers all settle `Approved → Paid` and nothing else. It is an *alternative
bulk route chosen per batch* (owner ruling Q12) — nothing about how the team works today changes, so a
**half-hand-ticked statement is the normal case**, not an edge case.

**Route: `/bulk-import-transactions`** (renamed from `/bulk-import-outflow` at B8a). ⚠️ **There is
DELIBERATELY NO REDIRECT** (owner ruling Q27, option a) — existing bookmarks 404, and that was
accepted rather than mitigated. Adding one later is a reversal of the ruling, not a tidy-up. ⚠️ And
the router carries a `basename` (`VITE_BASE_NAME`: `""` dev, `'frontend'` prod), which has already
produced a production-only 404 in this feature (§ E3) — navigate through the router, never a raw
`<a href>`.

Spec: `docs/outflow-import/workflow.html` **section 0** (14 owner rulings; sections 1–12 describe the
superseded v2 design — history, not instructions).
ADRs: **[ADR-0015](../../../docs/adr/0015-cashbook-import-creates-expenses.md)** (Cashbook creates —
the per-SOURCE scoping) and
**[ADR-0016](../../../docs/adr/0016-bank-statement-import-creates-inflows.md)** (the bank statement
creates in BOTH directions and settles nothing — the per-DIRECTION widening, the three dead matcher
tiers with their measurements, the negative-Non-Project-Expense decision, and the source-aware
duplicate key). ⚠️ `0016` is a duplicate number by the repo's own long-standing convention — cite
that ADR **by filename**.
Live status + slice record: `frontend/.claude/plans/outflow-import-plan.md`;
bank statement: `frontend/.claude/plans/bank-statement-ingestion-plan.md`.

---

## Residence — concept → owner (ADR-0010)

This manifest names the **one owning module** for each concept in this feature. **No-new-scatter
rule:** an edit that touches one of these must route through its owner — or at minimum must not
create a *new* copy of the rule. An **UNASSIGNED** owner means no single home exists yet — do **not**
pick one ad-hoc; ask.

| Concept | Owner (module) | Nothing else may… |
|---|---|---|
| Row + batch status derivation | `services/outflow_import/status.py` (`derive_row_outcome`, `derive_staged_row_outcome`, `derive_batch_status`, `derive_batch_counters`) — B3 | compute a `row_status` or a batch `status`. The frontend mirror `outflowImportStatus.ts` is a CONVENIENCE pinned by a parity test; this file is the authority |
| An expense's linked total, and whether it is fully linked (Paid ⇄ Reconciliation Pending) | `services/outflow_import/expense_links.py` (`load_expense_links` — the ONE aggregate over live Settled slips, with the line count; `derive_expense_status`, `remaining_balance`, `lines_fit` (many-line ₹5 guard), `bulk_id_of` (the reference a many-line expense gets) — pure) — ADR-0027, #1296/#1298. The many-line WRITE is `settle.link_lines_to_expense`, orchestrated by `api/outflow_import/link_lines.link_rows_to_expense` (all-or-nothing; each slip's `target_amount` = its line's own amount); the dialog's pure view is `frontend/.../linkLinesView.ts` (`bulkIdOf` pinned to the Python by `linkLinesParity.test.ts`). **Since #1299 Decide's one line uses the SAME write** (`settle_row` → `link_lines_to_expense(one_line_from_decide=True)`; `settle_existing_expense` is gone). `one_line_fits` is Decide's rule, read by BOTH the picker's `suggested` flag and the write: a fresh expense still needs the whole amount ±₹5, a part-linked one takes a line that fits what is left. `linked_totals_join` is the SQL twin of the aggregate for queries that filter/sort on it (the picker search, the matcher pool `candidates.load_expense_targets`, `ledger_read`), all of which compare against what is LEFT | store or increment a linked total, or decide an expense's Paid/Reconciliation Pending from its slips anywhere else. The settle guard, the server rules and the pickers read it from here |
| **Which statement a record was reconciled from** (the Payments queue's *Payment Source*, 2026-11-06) | `services/outflow_import/expense_links.py` (`last_source_join`): one row per target (`DISTINCT ON`), the `Outflow Row Match.source` of the LIVE Settled slip with the latest `matched_at`; Reversed slips never count. Read by `api/approvals/get_approval_queue` as `payment_source` in all three union branches (filterable and faceted), `PAYMENT_SOURCE_NONE` = "Unknown" when no live slip reaches the record | name a record's statement from any other read, or leave `payment_source` blank: "Unknown" is a real value so the filter, its counts and the list read one column (the cell draws it as "—"). ⚠️ Own slips only: a split payment's Reconciliation Pending balance reads "Unknown" while its Paid half names the statement. ⚠️ POSITIONAL in the queue's UNION: right after `linked_amount` in `_payments_select` and `_expense_select` |
| **May a record a bank line settled be deleted?** (ADR-0022 Amendment G, 2026-10-16) | `services/outflow_import/settled_targets.py` (pure `delete_while_settled_refusal`, over `expense_links.list_expense_lines` — the one live-link read — and in `expense_links.linked_lines_refusal`, the one sentence it shares with rule 3), wired by `hooks.py` → `integrations/controllers/settled_targets.on_trash`, FIRST in `on_trash` on Project Payments, Project Inflows, Non Project Inflows and Vendor Refunds; the two expense doctypes keep `expense_bank_links.on_trash` (rule 3). `settled_targets.after_rename` on ALL six carries the match records to a renamed record | refuse or allow such a delete anywhere else, or turn `Outflow Row Match.target_name` back into a Dynamic Link. ⚠️ **`target_name` is a Data field**, so Frappe's delete check never sees a match record: a Reversed one is history only and may name a deleted record; a LIVE one is refused here, inside `force=True` deletes too (PO deletion, `payment_split._delete_leftover`), because `force` skips the link check but not `on_trash`. ⚠️ **A RENAME NO LONGER FOLLOWS ON ITS OWN** — Frappe renames Link and Dynamic Link fields, not Data — so `after_rename` rewrites `target_name` by raw UPDATE (Reversed ones too); without it a renamed payment or expense reads zero live lines and the delete refusal and the expense rules all go blind. ⚠️ **LIVE ONLY** — Unreconcile stamps Reversed before it deletes, so counting Reversed would make it refuse itself. Pinned by `api/outflow_import/test_delete_settled_target.py` and `services/outflow_import/test_settled_targets.py` |
| **The four rules that protect an expense its bank lines settle** (ADR-0027 Q11/Q22, #1302) | `services/outflow_import/expense_links.py` (`amount_below_links_refusal`, `paid_while_short_refusal`, `delete_while_linked_refusal` — pure, each returning the sentence or `None`; rule 4 is `derive_expense_status`), wired by `hooks.py` → `integrations/controllers/expense_bank_links.py` (`validate` + `on_trash`, the SAME controller on BOTH expense doctypes) | guard these in an endpoint, or write a second controller per doctype. ⚠️ **Every rule is inert until the expense has live `Settled` slips** — that gate is the whole safety of the change, and it is what lets `unreconcile._revert_expense` put an expense back to Reconciliation Pending after reversing its only slip. ⚠️ **Rule 2 asks about a TRANSITION into Paid** (`_is_arriving_at_paid`, over `get_doc_before_save()`), never the state — otherwise it would refuse the raised-amount edit rule 4 exists to allow (Q8). ⚠️ **Rule 3 counts live slips AFTER the Reversed stamp**, which is what keeps `delete_created`'s own delete working; its `force=True` skips Frappe's link check but not `on_trash`. ⚠️ **No bypass flag for the import** — its writes satisfy the rules by construction (slip first, then save), and that agreement is what proves the rules are right |
| Which record the screen pre-selects | `services/outflow_import/status.py` (`sole_suggestion`) | re-derive "exactly one candidate" anywhere else — the browser did, from a different candidate list than the note counted, and the two disagreed |
| The two amount windows (settle ±₹5, tier 1 ±₹1) | `services/outflow_import/amounts.py` (`AMOUNT_TOLERANCE`, `TIER1_TOLERANCE`, `amounts_match`) | hold a copy of either, **or add a comparison that is not on the list** (the list in `amounts.py` is the authority; #1256 added `status.pick_duplicate_group`, #1257 `contains_guard.pick_recorded_group`). Originally SIX call sites: both SQL pool queries, the matcher, the settle guard, the already-paid duplicate check, and (N1) `similarity._amount_score`. The sixth decides NOTHING — it shapes the order of a browse list — and is listed anyway, because the rule is "every amount comparison in this feature", not "every one that writes". `TIER1_TOLERANCE ≤ AMOUNT_TOLERANCE` always — a tier wider than the settle window offers a record the confirm then refuses. The fifth site was *missing* until 2026-08-07 and flagged 8 of 26 rows in a live statement as discrepancies over sub-rupee rounding |
| What amount a settle WRITES (X1) | `services/outflow_import/amounts.py` (`rewrite_amount`) | decide it at a write site. It is **not a sixth window site**: the window already gated the pool and the write guard already re-asserted it, so this answers only "do these differ at all". ⚠️ Do not "finish" it by giving it a tolerance — that would put a second, quieter opinion about what may be settled inside a function whose job is to say what the number is |
| Which Inflow Type + description a Non Project Inflow may carry (#1266) | `services/non_project_inflows.py` (`INFLOW_TYPES`, `inflow_type_problem`) — pure, B1; asked by `Non Project Inflows.validate` AND `settle.create_non_project_inflow_from_row`. Frontend: `pages/non-project-inflows/nonProjectInflowModel.ts` (`INFLOW_TYPES`, `isInflowType`, `descriptionRequired`), read by the Decision Dialog and `isConfirmable` | restate the four types or the Others rule — a second copy lets the import accept a pair the record refuses |
| Does a remark name a project? | `services/outflow_import/project_match.py` (`build_project_index`, `ProjectIndex.sole_project`) | re-derive it. Tier 2 auto-suggests on this predicate, so a second copy is a second opinion about where money goes |
| Which words count when comparing free text to a master name | `services/outflow_import/project_match.comparable_tokens` (public since N1) | grow a private twin. Two readers now — tier 2's project index and the browse ranking — and a second copy would drift: change the length floor in one and the ranked list quietly stops agreeing with the matcher about what a word even is. ⚠️ Sharing the TOKENISER is not sharing a POLICY |
| How the browse list is ORDERED | `services/outflow_import/similarity.py` (`SimilarityPolicy`, `build_row_signals`, `score_record`, `ranked_records`) — N1 | let it reach anything that SETTLES. `matcher`, `disambiguate` and `status` must not import it, directly or transitively (pinned by a test both ways). Its weights exist to be tuned against reviewer feedback; a tweak made because a list felt wrongly ordered must not change which transfers move money unattended. It also must not reuse `matcher.VendorScoringPolicy` — sharing the dataclass retunes the matcher every time the list is retuned |
| Filtering + sorting that list on screen | `frontend/src/pages/outflow-import/recordPickerView.ts` — N1 | re-score a record in the client. The server sends the pool already ranked; `sortRecords(records, null)` MEANS "keep that order". A second scoring implementation here would be free to drift, and the symptom — a list ordered differently from the reasons printed on it — is invisible to every test on either side |
| **What that list is MEASURED AGAINST** (#1243) | `frontend/.../outflow-import/allocationView.ts` (`pickerComparisonAmount`) → the endpoint's `compare_amount` → `review._comparison_amount` → the ONE `bank_amount` derivation | measure a candidate against the transfer at a second site. The endpoint derives `bank_amount` ONCE and hands it as an ARGUMENT to all four consumers — the per-ledger SQL ordering, the `suggested` flag, the ranker's hard split and the amount score axis — so substituting it once moves all four together and there stays **exactly one amount-opinion per record**. ⚠️ The CLIENT's `bankAmount` prop (the "off by" mark) must be fed the SAME figure, or the mark contradicts the order it sits in. ⚠️ `pickerComparisonAmount` takes **no ticks**: the pool is ranked once per dialog open, against the BANKED remainder, never live per tick |
| **Whether the match run's marks may be shown** (#1243) | `frontend/.../outflow-import/allocationView.ts` (`matcherMarksVisible`) | teach `get_row_candidates` about the remainder. That live re-match has no frozen-status guard, so on a partly-allocated row it marks records against the WHOLE transfer — including records already settled as legs of that row. Making it remainder-aware would push RANKING into the matcher, which is the one fence this feature never crosses; the marks are a screen affordance, so they are suppressed on the screen |
| What may be settled, and from which status; and WHEN a record was decided | `services/outflow_import/ledgers.py` (`SETTLEABLE_STATUSES`, `settleable_statuses`, `DECIDED_ON_SQL`, `decided_on_sql`) | carry its own Approved-only list. Read by `candidates.py` (what may be OFFERED) and `settle.py` (what may be WRITTEN) so the two can never disagree about one record |
| Bank row → target matching | `services/outflow_import/matcher.py` (`match_row`, `match_by_reference`, `match_payments`, `match_expenses`, `resolve_vendors`) | decide anything. It PROPOSES ranked candidates; `status.py` derives the outcome and a person makes the choice |
| Choosing BETWEEN several admitted candidates | `services/outflow_import/disambiguate.py` (`pick_from_several`, `pick_note`, `RULE_*`) — the pure half; `review._disambiguate_matched` owns the writes | add a fourth way to separate candidates. It is **not a tier** and must never live in `matcher.py` — it cannot introduce a record the ladder did not admit |
| Which row keeps a contested record | `services/outflow_import/claims.py` (`resolve_claims`, `claim_note`) — pure; `review._enforce_single_claim` owns the writes | let two rows hold one record. `sole_suggestion` answers per row and cannot see the contest |
| How a suggestion was chosen | the `suggestion_rule` field + `disambiguate.RULE_LABELS` | invent a label. BLANK means "no suggestion", never "no rule" |
| Reading approved-and-unpaid across the three ledgers | `services/outflow_import/ledger_read.py` (`LEDGER_SOURCES`, `approved_rows`, `approved_count`, `approved_projects`) | write a fourth query that knows the three ledgers' asymmetries. `review._search_one_ledger` is the OTHER caller and stays separate deliberately |
| The settlement write | `services/outflow_import/settle.py` + the one orchestrator `api/outflow_import/expenses.settle_row` | write to a ledger from anywhere else in this feature |
| What every settle writes beside the record (the match record, the line's status from its legs, the batch roll-up, the statement's `File` row after the commit) | `services/outflow_import/row_settlement.py` (`record_settlement`, `refresh_row_allocation`, `refresh_batch_rollup`, `link_statement_file_to_target`, `target_snapshot`) -- every import settle path and the cheques service's clear (spec #1477) | write a match record or a row's settled status any other way. It is a service so the cheques service writes a bank line exactly as the import does without importing `api/` |
| **Which endpoint a confirm calls** (B3 + B4) | `frontend/.../outflow-import/allocationView.ts` (`chooseSettleEndpoint`, `SettleEndpoint`, `effectiveSettleMode`, `settleModeLocked`) | answer *"is this a whole-transfer settle or an allocation?"* anywhere else. TWO readers since #1242: `OutflowMasterPage` ROUTES the confirm with it, and `confirmGate` PREDICTS that routing to decide whether the balance arithmetic governs the button. Which is why the gate is handed the endpoint itself rather than a boolean derived at the call site -- a second copy would be free to disagree with the router about the very pick it is gating, and the symptom is a live button whose refusal arrives from the server instead. ⚠️ **Both readers must also feed it the SAME TICK COUNT** (`decisionLinkKeys`), not the picker's resolved-record count -- see the #1242 slice below |
| **May a transfer pay PART of a record?** (PS; slice TD's DEDUCTION answer is REMOVED) | `services/outflow_import/partial_settle.py` (`partial_eligibility`, `looks_like_tds`, `INTENT_PART_PAYMENT`, `VALID_INTENTS`) — pure. ⚠️ `deduction_eligibility` and the band/service gate are GONE: the import records no tax, `services/payment_tds.py` withholds SR tax at approval | let it reach the MATCHER. `matcher`, `disambiguate`, `status`, `stacks`, `claims` and `candidates` must not import it (pinned by a test). A partial sits OUTSIDE the ±₹5 settle window that gates every other write here; it is safe only because a person opens it on one specific row, and the moment the matcher can reach it that sentence stops being true. The frontend mirror `outflowTableModel.partialOffer` is a CONVENIENCE — the server re-asserts the whole gate under a row lock |
| **Splitting a Project Payment in two** (PS-1) | `services/payment_split.py` (`split_payment`; `split_and_approve` is a thin wrapper) — SHARED with the CEO partial approval | fork it for the second caller. ONE concept, ONE owner (ADR-0010 B1): two copies of the sum invariant and the PO-term surgery would drift, and the symptom is a PO whose terms stopped adding up, months later, with no way to tell which copy wrote it. **Every parameter defaults to the CEO behaviour**, which is what makes `test_payment_split`'s 26 original tests the proof that generalising it changed nothing. **Its inverse lives beside it** (#1279): `unsplit_payment` joins a balance back — delete it, restore the original's amount, fold the balance term into the original's — so the sum invariant has one implementation in each direction. Whether a leftover is safe to join back is `services/outflow_import/unsplit.py`'s question, never this module's |
| **Did a settlement take the machine's pick?** (Q1) | `services/outflow_import/status.py` (`settlement_origin`, `ORIGIN_*`) — pure | re-derive the accepted/overridden/no-suggestion test. THREE callers share it: the settle path, the summary aggregate, and the backfill patch. ⚠️ It is in `services/` because `api/expenses.py` imports `api/review.py`, so the reverse would be a cycle. ⚠️ NOT `auto_matched`, which means only "a suggestion existed" |
| **Can this leg be unreconciled, and what happens?** (#1271) | `services/outflow_import/unreconcile.py` (`leg_verdict`, `first_refusal`, `LegFacts`, `VERDICT_*`) — pure, B1; the ONE writer that acts on it is `api/outflow_import/unreconcile.unreconcile_row`, which `expenses.reverse_allocation` wraps with one leg; the ONE reader of the plan is `unreconcile.get_unreconcile_plan` (#1275), sharing `_read_facts` with the write. Screen copy: `frontend/.../outflow-import/unreconcileView.ts` | decide at a call site whether a leg may be reversed, or write a reversal anywhere else. The write path reads the facts UNDER its row / leg / target locks and asks here; a plan shown earlier is never trusted. One refused leg means NOTHING is written. Refusal sentences and their ORDER are pinned by `test_unreconcile.py` (a leg wrong in several ways is told only the first). Later verdicts (`revert_expense`, `delete_created`, `unsplit_payment`, `unlink_expense_line`) are new branches here; which split child is a leg's own leftover, and whether it is untouched, is decided here too (#1279). **`unlink_expense_line` (#1300, ADR-0027 Q15/Q21) is one line off a many-line expense: NONE of the three "changed elsewhere" checks (amount, Paid, reference) apply** — linking never rewrote the amount or wrote that line's reference, and the expense is only Paid once every line is in, so each check would refuse every line but one. **Which legs are many-line is `_is_many_line_expense`, and nothing stored says it** — no flag marks a 1:1 settle — so it reads the slips: another slip shared the expense (live, or Reversed AFTER this leg was matched), or this lone line only part-fills a Reconciliation Pending expense (short by more than ₹5). ⚠️ **EVERY DOUBT IS 1:1**, which keeps the exact checks: an unknown match or reversal time is not sharing, and a 1:1 settle that was reversed and settled again by a new line is still 1:1. ⚠️ **THE SECOND SHAPE GOES PAST Q21's LETTER AND IS AWAITING OWNER RATIFICATION** (flagged at #1300): Q21 says "a single-slip undo keeps today's exact check", and a lone line that only part-fills IS single-slip — but it is the FIRST GO OF A RUN, and today's checks refuse it on all three counts (short amount, not Paid, the run's reference), so without this shape that line can never come off and the run is stuck. The cost is that a 1:1 expense whose amount was RAISED after settling (which #1302's rule 4 flips to Reconciliation Pending) reads as part-linked and reverts instead of refusing — which is the Q8 reading, a raised amount being an expense with room. A LOWERED amount still refuses, because it leaves the expense Paid and not short. The write `api/.../unreconcile._unlink_expense_line` touches NEITHER the amount, the reference nor `payment_by` (other lines still settle it) and re-derives status + date through the same `settle._derive_status_and_save` every expense settle ends in, AFTER the Reversed stamp so it reads only the lines that stay. The statement attachment — and its `File` link row, via `CarriedOut.statement_still_linked` — comes off only when no live line from the same import is left. Figures for the screen ride the plan and the response through `expense_line_fields` (`stays_linked`, `other_lines`, `expense_amount`, `stays_paid`); `unreconcileView.expenseLineConsequences` / `legAmountLabel` render them, and ⚠️ **such a leg is excluded from the notice's changed-amount line** — its figure is one line's, the expense keeps its own |
| **Bulk Unreconcile — several Settled lines at once** (#1317; read side #1319, write #1320) | `api/outflow_import/bulk_unreconcile.py` — a thin loop (B4): `get_bulk_unreconcile_plan` calls `unreconcile.plan_of_line` per line (the SAME function `get_unreconcile_plan` wraps); the write `bulk_unreconcile_rows` calls `unreconcile.unreconcile_line(legs="all", bulk_of=N)` per line, each in its own transaction, and owns ONLY the per-line isolation (Settled re-check under the row lock, rollback + drop the queued message on a refusal). Cap `BULK_UNRECONCILE_LIMIT` = 50. Screen: `frontend/.../outflow-import/tickMode.ts` (which lines are tickable — open OR Settled, never both), `bulkUnreconcileView.ts` (the toolbar button, the check-step summary, the run's labels, the result box's `bulkResultSummary`) | describe a line in the bulk check step differently from the one-line dialog, put a decision rule in the bulk module, or write a line any way but through `unreconcile_line`. ⚠️ The tick-mode rule lives ONLY in `tickMode.tickRules`; the page and table read its answer |
| **Rectify (Move) — replacing an import-created expense on another ledger or project** (#1449; core #1754, spec #1753) | `api/outflow_import/porter_rectify.py` — the source-neutral core (`plan_rectify`, `rectify_rows`, `rectify_line`: the seven per-line steps, the refusals, the per-line isolation); `api/outflow_import/rectify_sources.py` — the plug-in contract (`RectifySource`, `RectifyWording`, `Replacement`, `partners`: lines that move in one transaction) and each wired source (`PORTER`; `CASHBOOK`, #1757; `CARD`, #1761: Paid by the card holder, the statement link carried, a card refund refused; `ICICI` and `CASHFREE`, a bank or Cashfree line's Create, whose match Create's own `record_settlement` writes, #1760); `api/outflow_import/rectify_refusals.py` — why a line or its expense cannot move (the plan and the write ask the same); `api/outflow_import/rectify.py` — the Move endpoints that take the source from the ticked lines (`get_rectify_plan`, `rectify_lines`) and an expense's import line (`get_move_line`); `api/outflow_import/rectify_replace.py` — a move to a project or Non Project: the replacement, carrying the pay-to account, approval dates (`settle.CARRIED_FIELDS`) and people's comments (owner, 2026-11-26); `services/expense_bills/receive.move_bills` — an expense's bills re-pointed to its replacement before the delete. Porter's endpoints `get_porter_rectify_plan` / `rectify_porter_rows` are the core with `PORTER` | copy a step of the core into a source's module, or wire a source any way but a `RectifySource`. A source's difference (its lines, sentences, plan details, description, Paid by, writer fields, match writer, kept file) goes on its `RectifySource`; a step every source shares goes in the core |
| **Which database failure means "another reviewer wrote to this transfer first"** (#1246, ADR-0020 B4) | `services/outflow_import/concurrency.py` (`is_concurrent_writer_refusal`) — pure. The same module, which classifies database failures, also holds `is_unique_refusal_by_index` (a `UniqueViolation` by one named index; read by `import_created_expense` and `settled_target_index`); the ONE reader is `expenses.concurrent_writer_refusal_as_sentence`, the shared boundary `allocate_row` (#1246) and `settle_row` (#1250) both wrap their work-up-to-the-commit in, which turns it into `CONCURRENT_ALLOCATION_MESSAGE` | widen it, or catch database errors broadly anywhere in this feature. Whatever it says yes to is told to a reviewer as a harmless race, on a screen that settles money. It recognises `SerializationFailure` (SQLSTATE 40001) ONLY — `InFailedSqlTransaction` and `DeadlockDetected` are deliberately outside, each pinned by a test. ⚠️ The translation ENDS AT THE COMMIT ("nothing was saved" is false after it). ⚠️ Where both racing payments sit on ONE PO the loser still sees raw `InFailedSqlTransaction` — `update_parent_amount_paid` swallows the 40001 first; measured and recorded in ADR-0020 B4a, deliberately NOT translated. `settle_row_partial` / `create_expense` are not covered |
| **What makes two staged transfers THE SAME transfer** (D3; widened source-aware at B3) | `services/outflow_import/duplicates.py` (`row_identity`, `row_identity_of`, `identity_key`, `WIDE_IDENTITY_SOURCES`, `dates_agree`, `RowIdentity`) — pure | key a duplicate check on anything else. THREE readers: the cross-batch lookup (`candidates.find_earlier_batches_for_rows`), the in-file repeat check in `upload._stage_batch`, and the parser's `_duplicate_transfer_ids`. They used to key on `transfer_id` independently; a key that differed between them would let one call two rows duplicates while another called them distinct, on the same file. ⚠️ It is **NOT** the `Outflow Row Match` unique constraint — that stays `(transfer_id, target_doctype, target_name)` and is the money guarantee; this is about WORK, and may be more discriminating | ⚠️ **THE KEY IS SOURCE-AWARE SINCE B3, and the DEFAULT is the guarantee.** `row_identity(..., source="")` — what every caller passing nothing gets — returns the old `(transfer_id, amount, date)` triple **BYTE-IDENTICALLY**, because Cashfree and Cashbook carry live settled data whose duplicate behaviour is proven in production. A source in `WIDE_IDENTITY_SOURCES` (today: `ICICI Bank Statement`) gets `+ (direction, remarks)`. **Both extra fields are load-bearing and each catches a different failure, measured on the real 1,274-row statement where the triple silently LOSES 5 REAL ROWS:** *remarks* catches four SGST/CGST pairs (same id, date, amount AND direction, differing only in narration), *direction* catches the GL transfer whose two legs carry byte-identical narration. These are bank-narration artefacts that cannot occur in a payout export — which is exactly why the widening is per-source and not global. ⚠️ `row_identity_of(row, source)` is the ADAPTER over the one rule, never a second rule: the widening added two fields that live ON the row, and forgetting `remarks` at a call site degrades ICICI silently back to the four-field key — it still works, it just loses four rows a statement and says nothing. ⚠️ THE IDENTITY HAS A FOURTH READER, the one-Expense index's key (row *One Expense per wallet Txn Id* below): a member's created Expenses are held one per line identity, stored on the match row as `duplicates.identity_key(row_identity(...))` (a SHA-256 of the five fields; a stored key is never recomputed, so that text may not change without a patch that rewrites every stored key). A new member needs a patch that fills `Outflow Row Match.line_identity` on its match rows and rebuilds that index. ⚠️ It is a DIFFERENT set from `sources.BANK_STATEMENT_SOURCES` and they must not be merged "because they hold the same string today": this one answers *what makes two lines of this statement the same line?*, that one answers *what can this statement's rows DO?*. Full numbers: ADR-0016 § 4.
| Candidate pool queries | `services/outflow_import/candidates.py` | query a ledger for candidates inline in an endpoint |
| **Which Paid records a GATEWAY row already duplicates** (#1256) | `api/outflow_import/review._paid_duplicate_pools` (over `candidates.load_paid_payments_by_reference` + `load_paid_expenses_by_reference`) builds the pools; `services/outflow_import/status.pick_duplicate_group` (pure) picks the group | compose the already-recorded pools a second time, or concatenate them before the pick. Both readers — the gateway run and `_related_records` for gateway rows — call the one builder, so a row is never skipped on a record its link omits. ⚠️ GATEWAY-ONLY since #1257: the `has_settlement_path` flag is gone because no bank-statement caller is left. ⚠️ The pick order `payments → expenses → both` is what keeps the pre-#1256 payment skip unchanged |
| **Whether an ICICI line's money is already recorded** (#1257, the contains-guard) | `services/outflow_import/contains_guard.py` (pure: `reference_tokens`, `match_surface`, `ledgers_for_direction`, `find_hits`, `pick_recorded_group`, `CONTAINS_GUARD_WINDOW_DAYS`); its ONE query `candidates.load_recorded_by_contains`; both the ICICI run and `_related_records` call `review._recorded_group_for`. **Since #1301 (ADR-0027 R3) a `Reconciliation Pending` expense with live `Settled` slips enters ONCE PER SLIP** — `TargetRef.import_row` set, that slip's amount, that line's narration as the reference — and such a candidate is exempt from one-record-one-line (`is_slip_candidate`), is exempt from `_recorded_money_group`'s `writing` mute, and reads `SKIP_REASON_ALREADY_LINKED` rather than being called Paid | tokenise a reference, build a match surface, map a direction to ledgers, apply the 15-day window, or decide that other lines account for a record in full (`_fully_accounted`, 2026-10-15) anywhere else. ⚠️ **`match_surface` is the one function for the searched text AND (from #1259) the text a settle stores** — two builders would write a reference the guard cannot find again. ⚠️ The query's SQL tokenising MIRRORS `reference_tokens` and may never be NARROWER than it; the pure module re-applies every rule. ⚠️ Never port these rules to the Cashfree guards and never widen `matcher.match_by_reference` — the heuristic skip is an owner ruling for ICICI only |
| **What reference a settlement WRITES** (B9; the ICICI rung at #1259) | `services/outflow_import/settlement_reference.py` (`resolve_settlement_reference` at ingest, `settlement_reference_of_row` at settle, `settlement_references_of_row` for the reversal) + `sources.source_writes_its_match_surface` | decide per write site what goes into `utr` / `payment_ref`. ⚠️ For a bank passbook it is `contains_guard.match_surface` and nothing else. ⚠️ **ORDERING RULE: the full-narration write may never ship ahead of the contains-match** -- every exact guard is blind to a stored narration |
| **Where a settled/matched record's link GOES** (E3; inflows at #1253) | `frontend/.../outflow-import/outflowTableModel.ts` (`settlementLink`, `orderPaymentsHref`) + `review._payment_order_names` / `_with_order_names` server-side; an inflow's URL is `inflow-payments/config/inflowPaymentsTable.config.ts` (`inflowHref`, over the ONE key builder `buildInflowUrlSyncKey` the inflow page also reads) | build a payments URL at a render site, or render one through a raw `<a href>`. A payment links to its ORDER (`/project-payments/<id>` with `/` escaped as `&=`) because that is what the app's other twelve call sites do; `paymentHref`'s search-param scheme is the FALLBACK only. ⚠️ The router carries a `basename` (`VITE_BASE_NAME`: `""` dev, `'frontend'` prod), so an anchor resolves to the SERVER ROOT and 404s in production while working in dev |
| **How a duplicate note names the records behind it** (#1253) | `services/outflow_import/status.py` (`_record_sentence`, `_records_phrase`, `SKIP_REASON_ALREADY_PAID` / `_RECEIVED`) — pure; ledger nouns from `ledgers.LEDGER_NOUNS`; the link data is `review._related_records` (`related_records`) | print a bare expense id (a random hash), call an inflow "Paid", or offer the TDS hint on a group with no Project Payment. `_related_records` must read the SAME source as the duplicate guard, or a skipped row names a record it cannot link |
| **The record's date, and which date it IS** (E2) | `frontend/.../outflow-import/outflowTableModel.ts` (`recordDateParts`, `RECORD_DATE_LABELS`) | render an approval/updated distinction inline. `recordSortDate` merges the two for ORDERING only -- an ordering claims nothing about meaning; a LABEL does |
| **Why a picked record cannot be settled** (D1) | `frontend/.../outflow-import/outflowTableModel.ts` (`settleBlocker`, `settleBlockText`, `SettleBlockReason`) | write the refusal prose at a render site. The dialog used ONE fixed paragraph for every blocked pick and three of its claims went stale without anything failing — the worst told the reviewer to settle a TDS deduction "in the payments screen" after slice TD made that route live here |
| Browsable approved records (hand-linking) | `api/outflow_import/review.search_settleable_records` (+ `_search_one_ledger`, `_rank_browse_records`, `_browse_cap`) | reuse `get_row_candidates` for browsing — that is the MATCHER's output, and when the matcher finds nothing it is empty, which is exactly when hand-linking is needed. Since N1 it returns the WHOLE approved pool by default and `limit` is a safety ceiling, not a page size |
| **Whether a WRITE may record a line's money** (#1260) | `status.derive_recorded_money_verdict` (pure; reads `_already_recorded_outcome`, the branch the match run reads) over `review._recorded_money_group` (the match run's per-source fork); enforced by `expenses._guard_money_not_recorded` | refuse a duplicate on one write endpoint with its own lookup. EIGHT callers, each passing a required `action`: CREATE -- `create_expense`, `inflows.create_inflow`, `inflows.create_non_project_inflow` (which replaced `create_non_project_receipt` at #1266), `inflows.create_vendor_refund`; LINK -- `settle_row`, `allocate_row`, `settle_row_partial`, `link_lines.link_rows_to_expense`. A second lookup would let a button disagree with the row's note about the same line. ⚠️ The confirmation's text is `verdict.prompt` (2026-10-15), the row's is `verdict.note` -- two sentences from ONE group |
| What counts as "decided" on the screen | `frontend/src/pages/outflow-import/outflowTableModel.ts` (`isConfirmable`) | gate a confirm button on its own predicate — the dialog and the bulk bar both read this one |
| Which rows the master table shows (X3) | `api/outflow_import/review.get_outflow_rows` (+ `_row_filters`, `_scope_clause`, `get_outflow_facet_values`) | filter, sort or search rows in the browser. ⚠️ `_row_filters` is ONE builder shared by the page query, its count, the tab counts, the facet values **and — since P1 — the summary, the confirmable list and `match_period`** — a count computed under different filters than the page it labels is a lie that looks like a paging bug. ⚠️ Its two date clauses carry `OR r.added_on IS NULL` on purpose: an unparseable bank date would otherwise match no period and vanish from every surface at once |
| What the screen ASKS for (X3) | `outflowTableModel.serverQuery` | build endpoint params at a call site. It owns the MEANING of a filter; SQL owns the application |
| The screen's aggregate (X2, widened P1) | `services/outflow_import/status.py` (`derive_import_summary`, `StatusTally`) | count or sum the selected transfers anywhere else. The DB does the `GROUP BY`; this assembles. It is batch-agnostic and always was, which is why scoping it to a PERIOD needed no change here at all — only the WHERE clause moved |
| **The unreconciled outflow figure the Payments card shows** (#1286, 2026-09-16) | `api/outflow_import/review.py` (`unmatched_outflow_totals`, over the shared `_summary_groups` + `_summary_tallies` + `_row_filters` with every filter absent) | count or sum unreconciled bank outflow anywhere else, and in particular never in `api/payments/`. It must EQUAL Bulk Import's unfiltered *Still open / Paid out*, and a second query written to the same specification is exactly how the two screens would come to disagree while neither looked wrong. ⚠️ Every exclusion is INHERITED from `derive_import_summary` (settled and skipped are absent from `ACTIVE_ROW_STATUSES`; a failed transfer never reaches its buckets) — restating any of them at the payments call site would be a second rule to keep in step. ⚠️ It is **deliberately not whitelisted and carries NO `require_outflow_access`** (ticket ruling: no new gate): it is called in-process by `get_payment_dashboard_stats`, and gating it would blank the figure for the roles that can see the card but not Bulk Import |
| **The settled money, split by ledger** (2026-08-21; cut in two at B8b 2026-09-07) | `services/outflow_import/status.py` (`derive_settled_ledger_split`, `SettledLedgerEntry`, `SETTLED_LEDGER_OTHER`) | order, total or zero-fill that split anywhere else — in SQL, in an endpoint, or in the client. The order is **fixed** and bound from `ledgers.LEDGER_DOCTYPES`, never sorted by value: a value-sorted list reshuffles between periods and has to be re-read every time. ⚠️ Reordering `LEDGER_DOCTYPES` now reorders a rendered panel. ⚠️ The three figures must reconcile **EXACTLY** to `settled_value`, which is why the endpoint sums the **ROW** amount and not `m.target_amount` (they differ on a partial settle; live partials are currently 0, so the wrong column would have shipped as a latent defect) and why it applies the same failed-transfer exclusion the main query does. ⚠️ **`ledgers` IS A PARAMETER SINCE B8b** (default `LEDGER_DOCTYPES`, so every pre-B8b caller is byte-identical) — the received block walks a DIFFERENT tuple, and a second copy of this function differing only in which tuple it reads is how one of them would come to be missing a book |
| **Which way the settled money went** (B8b, 2026-09-07) | `services/outflow_import/status.py` (`derive_settled_direction_blocks`, `is_received_direction`, `ROW_DIRECTION_CREDIT`, `SETTLED_BLOCK_RECEIVED`/`_PAID`) + `ledgers.RECEIVED_LEDGER_DOCTYPES` | decide a block's membership, its order, its zero-fill or its total anywhere else — in SQL, in an endpoint, or in the client. **Owner ruling Q14 (a): TWO blocks, each reconciling to its OWN total, NEVER netted.** A single net figure hides both halves; folding receipts into the paid total adds money in to money out; excluding them makes the money this screen ingested invisible on the screen that ingested it. ⚠️ **EACH BLOCK'S TOTAL IS SUMMED FROM THE LINES IT RENDERS**, so the reconciliation is exact BY CONSTRUCTION, not by two numbers agreeing; the two block totals in turn add back to `settled_value` (pinned at the endpoint against a real batch). ⚠️ **MEMBERSHIP FOLLOWS THE ROW'S `direction`, NEVER THE TARGET DOCTYPE** — the removed B7 path stored a non-project receipt as a NEGATIVE `Non Project Expense`, and those rows may still exist, so `Non Project Expenses` legitimately appears in BOTH blocks and the doctype genuinely cannot answer it. The received order is `Project Inflows`, `Non Project Inflows` (#1266), `Non Project Expenses`. ⚠️ **A BLANK OR UNRECOGNISED DIRECTION IS `Paid`**, and it is a consequence rather than a guess: `settle.create_inflow_from_row` refuses anything that is not `Credit` at the write, so such a row is structurally incapable of having become a receipt. The predicate is a single POSITIVE test precisely so the two blocks PARTITION — the failure mode being a settled row that appears in NEITHER total. ⚠️ **PAID ALWAYS RENDERS, ZERO-FILLED; RECEIVED ONLY WHEN IT HOLDS ROWS, AND IT IS APPENDED SO PAID NEVER MOVES.** Cashfree and Cashbook are single-direction sources, so a zero-filled received block would sit on every gateway import forever claiming receipts were possible where none can occur. ⚠️ `settled_by_ledger` IS GONE from the payload, replaced by `settled_by_direction` — two keys totalling the same money are two chances to disagree about it |
| **The ledger a bank CREDIT can become** (B8b, #1268) | `services/outflow_import/ledgers.py` (`INFLOW_DOCTYPE`, `NON_PROJECT_INFLOW_DOCTYPE`, `INFLOW_DOCTYPES` — the two receipt-only books every credit-side duplicate check reads, `RECEIVED_LEDGER_DOCTYPES`) | add it to `LEDGER_DOCTYPES`, `EXPENSE_DOCTYPES` or `SETTLEABLE_STATUSES`. It is a **DISPLAY ORDER ONLY**: an inflow is CREATED, never SETTLED — there is no approved inflow waiting to be paid. ⚠️ The string is spelled in BOTH `ledgers.py` and `settle.py` because `ledgers` is a pure leaf `status.py` imports under a transitive purity test and `settle.py` imports `frappe`; the two are pinned against each other by `api/outflow_import/test_review.TestInflowDoctypeSpelling`, on the precedent `settle.DIRECTION_CREDIT` already set |
| **Which ledger a settled row settled against, in SQL** (2026-08-21) | `services/outflow_import/ledgers.py` (`SETTLED_LEDGER_SQL`) | write a second expression for it, and **never turn it into a `JOIN`**. It is a scalar correlated subquery precisely so it can drop into SELECT / WHERE / GROUP BY with no FROM change — five reads share `review._row_filters` and a JOIN would force a fork of the one shared builder. `LIMIT 1` is exact because a settled row carries at most one `Outflow Row Match` (verified live: 0 orphans, 0 multi-match); a fan-out shape would invalidate that, and the constant's own comment says so |
| **Exporting the transfers table** (2026-08-21) | `api/outflow_import/review.py` (`export_outflow_rows`, `_MAX_EXPORT`) | page a CSV, or build its filters separately. It reuses `_row_filters` + `_scope_clause` UNCHANGED, so the file and the tab count describe one population. ⚠️ It **REFUSES** over 20,000 naming both numbers — never a silent `LIMIT`, for the `_MAX_CONFIRMABLE` reason: a truncated file outlives the screen that could contradict it, over a set nobody chose. ⚠️ Do NOT raise `_MAX_PAGE_SIZE` (200) to serve an export; that constant guards the SCREEN's paging |
| **Exporting the approved inbox** (2026-08-21) | `api/outflow_import/approved.py` (`export_approved_records`, `_MAX_EXPORT`) | write a fourth query that knows the three ledgers' asymmetries — it reads through `ledger_read.approved_rows` like the page does. ⚠️ `approved_on` and `updated_on` stay SEPARATE COLUMNS in the CSV (asymmetry #1); a spreadsheet is where presenting a modification timestamp as an approval would be hardest to catch later |
| **This screen's columns → CSV columns** (2026-08-21) | `frontend/src/pages/outflow-import/outflowExport.ts` (`toExportColumns`, `exportFileBase`) | write a second CSV writer — `utils/exportToCsv.ts` is the one, and this only adapts `OUTFLOW_COLUMNS` into the shape it reads. ⚠️ It takes **no** `hidden` argument on purpose: a CSV is an archive, not a screenshot, and an export that depended on a menu somebody clicked would make two exports of the same table differ with nothing in either saying so. ⚠️ It exports `referenceValue` (the FULL reference), never `shortReference` |
| The screen's PERIOD, and the `added_on` filter (P1) | `frontend/.../outflow-import/outflowPeriod.ts` + `useOutflowPeriodStore.ts` | hold a second date filter for this column. ⚠️ **ONE VALUE, TWO EDITORS** — the `Period` control above the summary and the `Payment Date` column funnel read and write the same store entry. Two filters over one column would AND together, so "Last 30 days" plus "Is 01-Jan" selects nothing while neither control looks wrong. It is a STORE and not page state because four surfaces need it and one (the Skipped dialog's own `useOutflowRows` instance) is not a child |
| The screen's SOURCE scope (CF/S2) | `frontend/.../outflow-import/useOutflowSourceStore.ts` + `outflowTableModel.SOURCE_COLUMN_ID` | hold a second source filter for this column. ⚠️ **ONE VALUE, TWO EDITORS**, exactly as the period is — the `Source` control above the summary and the `Source` column funnel read and write the same store entry, so "Cashfree" above with "Cashbook" ticked below cannot AND into an empty screen. The stored shape is the FUNNEL's (`string[]`); the dropdown is the lossy editor and reads **Mixed** rather than "All" when the funnel holds both. Needed **no backend work at all** — `source` was already in `review._FACET_COLUMNS` and already on the row payload |
| Which imports the picker offers (CF/S2) | `outflowTableModel.importsForSource` | filter the import list at a render site. ⚠️ An import with **no** `source` survives every scope, on the period's `IS NULL` reasoning: a batch predating the column would otherwise vanish from the picker with no control able to bring it back |
| **Is a statement still worth re-matching?** (CF/S5) | `services/outflow_import/status.py` (`batch_is_open`) — pure | re-derive "finished". ⚠️ **THIS IS THE WHOLE OF "AUTO-CLOSE" AND IT REVERSES NOTHING** — see the ruling below. THREE readers: `match_period`'s filter, `_imports_in_scope`'s `is_open` flag, and (through that flag) the caption under the Re-run button. An unknown or missing status is **OPEN**, deliberately: failing towards "still has work" costs one wasted pass, failing the other way loses the work |
| Which batch `match_period` matches FIRST (CF/S3) | `api/outflow_import/review._match_order` | borrow this order from a reading surface. ⚠️ **IT DECIDES WHERE A CONTESTED RECORD LANDS**, so it is not presentation — see the trap recorded below |
| The reference a row is known by (CF/S1) | `outflowTableModel.referenceValue` / `shortReference` | truncate a reference anywhere a value is STORED or COMPARED. `referenceValue` falls back to the wallet's `transfer_id`; `shortReference` is **display only** and must never reach `column.get` (which feeds sort, funnels and facet values) or `settle.py` |
| The reference a create form SHOWS — what a settle or create will WRITE (2026-10-15) | Server: `settlement_reference.settlement_reference_of_row`, shipped as `settlement_reference` by `review.get_outflow_rows` / `get_batch_rows`. Frontend: `outflowTableModel.referenceToSave`, rendered by `DecisionDialog`'s `PaymentReferenceField` | derive it on the client (a second ladder), or show `bank_reference_no` / `referenceValue` on a create form. See invariant 17 |
| The comment an imported expense carries (2026-10-15) | `services/outflow_import/import_comment.py` (`import_comment`, `import_comment_problem`, `COMMENT_MAX_LENGTH` — pure); read by `expenses.create_expense` and the Cashbook job. Screen cap `newExpenseSeed.NEW_EXPENSE_COMMENT_MAX`, pinned by `commentCapParity.test.ts` | spell `Imported from <batch>` anywhere else, or let a typed comment replace the note |
| A timespan word -> two dates | `frontend/src/utils/dateFilterRange.ts` | resolve "last 30 days" at a call site. It MIRRORS Frappe's `get_timespan_date_range`, including the odd ones (`this month` ends TODAY; `last 6 months` is quarter-aligned), so the same label selects the same rows on this screen as on every DataTable screen. ⚠️ The reports' `datePresets` define the SAME WORDS differently (its "Last 30 days" is 29 days) — the two vocabularies must not be mixed |
| The date filter CONTROL and its vocabulary | `components/data-table/dateFilterModel.ts` (pure) + `date-filter-popover.tsx` (the popover) | write a second date filter. `DataTableDateFilter` is now a thin TanStack binding over the same popover, so every screen offers one set of operators. Adding an operator or a timespan means teaching `dateFilterRange.ts` in the SAME change, or a control offers an option that silently filters nothing |
| Seeding decisions from the match run | `outflowTableModel.ts` (`suggestedDecision`, `seedDecisions`, `decisionOrigin`) | pre-select inside a component; the dialog used to, and it could only fire once a row was already open |
| Grouping + pairing interchangeable transfers | `services/outflow_import/stacks.py` (`stack_key`, `group_into_stacks`, `pair_stack`, `stack_note`, `stack_surplus_note`) | decide a stack's membership, its pairing, or why it did not pair, anywhere else. `review._resolve_stacks` owns the DATABASE half and nothing more |
| **What a STATEMENT SOURCE can DO** (B4) | `services/outflow_import/sources.py` (`BANK_STATEMENT_SOURCES`, `source_has_settlement_path`; since #1272 `NEVER_MATCHED_SOURCES`, `source_runs_the_matcher`) — a PURE LEAF that imports nothing at all, not even from this package | spell the membership test out at a call site. It exists because the question got a SECOND caller with nowhere to ask it: the set lived as `upload._BANK_STATEMENT_SOURCES` while staging was the only thing that cared, and `review.match_batch` then needed the same answer — but an `api` module may not import another `api` module's private constant, so the alternatives were a second literal frozenset (two definitions of one fact, free to drift the day a source is added) or this. It moved DOWN to the layer both may import; `api` -> `services` is the one legal direction, and `upload` reads it back under its old private name so no call site changed. ⚠️ **CAPABILITIES ARE NAMED QUESTIONS, NOT A MEMBERSHIP TEST.** `source_has_settlement_path(source)` says what the caller wants to know; `source in BANK_STATEMENT_SOURCES` at a match-run call site would work today and say nothing about WHY the run behaves differently, and the next reader could not tell a deliberate capability gate from an incidental one. **FOUR things follow from membership and they are ONE decision, not four:** the statement states a `direction` per row, its non-spending lines are excluded at stage time, what survives lands `Mismatched` rather than `Pending match run` (Q31), and the match run offers it NO settlement candidate (Q31/Q31a). ⚠️ The strings are `parser.SUPPORTED_SOURCES` members VERBATIM and are also the `Outflow Import Batch.source` Select options — a rename moves all three together or every upload of that source fails Frappe's own Select validation with nothing on screen explaining why. ⚠️ **THE GATE IS ON THE AUTOMATIC PATH ONLY** — hand-linking is deliberately kept, so `get_row_candidates` and `search_settleable_records` still offer ranked records when a person opens one row |
| **Which bank-statement lines are NOT work for a human** (B2) | `services/outflow_import/bank_exclusions.py` (`EXCLUSION_RULES`, `should_skip`, the ten `category_id`s) — pure, no `frappe`, no DB | decide that a narration is noise anywhere else, and it **MUST NOT IMPORT THE MATCHER** (`matcher`, `disambiguate`, `status`, `stacks`, `claims`, `candidates` — pinned by a test, the same fence `partial_settle` and `similarity` sit behind). This module decides only whether a line REACHES them; a widening made here because a narration looked like noise must never be able to change what settles unattended. **THREE DESIGN RULES, all load-bearing:** (a) **FAIL OPEN** — an unmatched row is INGESTED, never dropped, because the two failure modes are not symmetric: a wrongly-ingested row is VISIBLE and un-mapped in seconds, a wrongly-dropped one is INVISIBLE and nobody ever learns it existed. `should_skip` has no default-skip branch and must never grow one. (b) **DIRECTION IS PART OF THE TEST, NOT DECORATION** — `Ac xfr from gl 05051 to 60010` appears twice byte-identically, once as a ₹3.19 Cr Debit and once as a ₹3.19 Cr Credit, and only the populated amount column tells the two categories apart; every rule leads with `wd` or `dp` and none is direction-blind. (c) **THE IFSC BEATS THE TYPED LABEL** — three rows read `Cashbook Balanc` while carrying Cashfree's IFSC and one reads `Cashfree Balanc` carrying Cashbook's, so each `platform_*` rule checks the IFSC FIRST and the free-text label is a fallback. ⚠️ **THE ORDER IS PART OF THE POLICY** (first match wins; the three `platform_*` rules come first so rule (c) can resolve), and the rules are DATA — an ordered `(category_id, predicate)` sequence — so a policy change is diffable without reading mechanism; `should_skip` holds no policy at all. ⚠️ **SKIPPING THE PAYOUT WALLETS COSTS ₹11.59 Cr OF REAL DEBITS, and that is still correct** — what left the bank is a wallet TOP-UP, not a payment to anyone, and the real disbursements happen inside Cashfree / Cashbook / Porter and appear in no bank narration. **The consequence is that NOBODY MAY READ THE INGESTED OUTFLOW TOTAL AS "WHAT THE COMPANY SPENT"** — it is what was spent THROUGH THIS ACCOUNT DIRECTLY, and any total-spend figure has to add the platforms back. ⚠️ Exclusions run at STAGE time (Q16): all 1,274 rows are staged and 405 land `Skipped` carrying the rule's own sentence — **EXCLUSION-FIRST precedence**, ahead of already-imported and duplicate-in-file, so a re-upload still names the ten rules rather than reading "already imported in batch X" |
| Access | `api/outflow_import/permissions.require_outflow_access` | gate an endpoint any other way |
| **Who may Unreconcile or Reverse** (#1273, ADR-0022) | `api/outflow_import/permissions.require_outflow_undo_access` (`OUTFLOW_UNDO_PROFILES`: Admin + Accountant Lead, plus `Administrator`) — LAYERED on the module check. Frontend mirror `outflowImportStatus.canUndoOutflow`, pinned by `outflowUndoAccessParity.test.ts` | gate an undo action on the module check alone, or spell the profile set a second time. Callers: `expenses.reverse_allocation`, `unreconcile.get_unreconcile_plan`, `unreconcile.unreconcile_row` (checked at both the wrapper and the write) |
| **Who may Skip or Unskip** (ADR-0022 Amendment E, owner 2026-09-24) | the MODULE check, `permissions.require_outflow_access` — Accountant, Accountant Lead, Admin. Frontend: `canSkipByHand(row)` takes no role; the Skipped popup always shows Unskip | put Skip / Unskip back behind the undo check without an owner ruling — they move no recorded money, which is why they sit outside it |
| **Who skipped a line, and may a person skip it** (#1273) | `services/outflow_import/status.py` (`SKIP_ORIGIN_*`, `RowOutcome.skip_origin`, `SYSTEM_SKIP_SENTENCES`) + `services/outflow_import/skip_origin.py` (`manual_skip_refusal`, `unskip_refusal` #1274, `classify_skip_origin`) — pure. Frontend mirror, convenience only: `unskipView.unskipBlockReason` (pinned to `unskip_refusal` and `status.py` by `unskipView.test.ts`) | write `skip_origin = Manual` anywhere but `review.skip_row`, decide at a writer that a derived skip is anything but System (read `outcome.skip_origin`), or re-derive "may this be skipped by hand". ⚠️ A new skip SENTENCE joins `SYSTEM_SKIP_SENTENCES` in the same change, or the back-fill can call an old line with it Manual |
| **What a Cashbook statement will CREATE** (Cashbook slice 4) | `services/outflow_import/cashbook.py` (`plan_statement`, `pick_expense_type`, `group_plan`) — pure | decide a ledger, a project or an expense type for a wallet row anywhere else. ⚠️ It must not reach `matcher`, `disambiguate`, `claims`, `stacks` or `settle` — pinned by a test, the same fence `similarity` and `partial_settle` sit behind. It decides what to CREATE; those decide what existing approved record a transfer PAYS, under an amount window this has no equivalent of |
| Which keyword means which expense type | the `Outflow Import Expense Rule` doctype, read by `candidates.load_expense_rules` | hardcode a keyword map. The rules are per-LEDGER because the two expense vocabularies are nearly disjoint, and they arrive LONGEST KEYWORD FIRST — that order is the rule, not presentation |
| What phrase means which project | the `Outflow Import Project Alias` doctype, read by `candidates.load_project_aliases` | grow a second nickname list. ⚠️ Deliberately NOT wired into `load_project_index`: Cashfree tier 2 settles money and its remarks name projects in full, so widening what it recognises would widen what settles unattended |
| A Move teaching a phrase (#1758) | `api/outflow_import/rectify_phrase` (`phrase_refusal` before the lines, `learn_phrase` after), called by `porter_rectify.rectify_rows` only for a project destination: Non Project and Internal Transfer ignore a phrase, and a source without `RectifySource.learns_phrases` (all but Cashbook) refuses one; besides it only the Desk and the seed patch write aliases; "same phrase" and the lock are `services/outflow_import/project_alias` (also the doctype's `validate`), over `project_match.alias_haystack` | add another code path that inserts an alias, or check "does this phrase name another project" outside `learn_phrase`'s lock. ⚠️ The check reads under a session advisory lock on the normalised phrase, in a transaction begun after it (a lock inside an older snapshot would not see a racing Move's row); the doctype's `validate` takes the same lock |
| The Cashbook write | `api/outflow_import/cashbook._cashbook_worker` (over `settle.create_expense_from_row`); each line is read under its row lock (`_lock_pending_line`) and written only while `Pending match run`; a failed write is marked only through `_write_failed` → `_mark_if_still_pending` (#1586) | create an expense from a wallet row anywhere else, or mark a job's line Error with a blind write: between the rollback and the mark another transaction may have Settled it. ⚠️ Only a connection's FIRST transaction is REPEATABLE READ; after a `frappe.db.commit()` Frappe's plain `START TRANSACTION` runs at READ COMMITTED (measured), so a per-line guard must hold at both |
| **Resume a stopped Cashbook import** (spec #1585 F, #1589) | `cashbook.resume_cashbook_import` (Bulk Import gate) re-queues `_cashbook_worker` under the batch's one job id (`cashbook._job_id`, shared with confirm); refused while that job is queued or running and when neither a line nor a bill copy waits. `get_cashbook_status.running` is the QUEUE's answer (`is_job_enqueued`), `stopped` = lines `Pending match run` OR bills still to copy (`bills_waiting` = `cashbook_bills.bills_waiting`: the bill copies the batch still OWES, kept on `cashbook_bill_work` at confirm -- its late bills not yet done (a batch confirmed before #1708 may also hold `collect`, which nothing reads any more); code review S1, S2. Each is marked done once the job dealt with it, so an Unskip days later never stops the batch again; a transient database refusal (`cashbook_bills.is_retried_by_resume`) leaves it owed for Resume, R3) and no job; the screen reads them through `cashbookPreview.showsResume` / `stoppedText` (`CashbookJobPanel` on a pinned Cashbook import, `CashbookResumeButton` in the import dialog). The batch view also lists `bills_not_copied` once the job is done (`CashbookBillsNotCopied`, shared with the import dialog) | derive "running" from the pending count again: a job that died leaves lines pending for ever, so the screen would poll "Creating…" for ever and never offer Resume. A Resume is safe by the job's per-line lock (#1586) and the Txn Id index (#1588), not by any check of its own |
| **One Expense per wallet Txn Id** (spec #1585 C, #1588; a Cashbook Link since #1601) | the partial unique index `ofm_match_import_created_expense_unique` on `Outflow Row Match`: one Settled Expense match row per KEY among rows the import CREATED (any source) or of a Cashbook line (`Outflow Row Match.source` 'Cashbook', so a person's Link too), owned by `outflow_row_match.ensure_one_import_created_expense_per_transfer`; its name, its rows, its key and its refusal live in `services/outflow_import/import_created_expense` (a refusal is recognised only by `is_import_created_expense_refusal`, the index's name). ⚠️ **THE KEY IS PER SOURCE** (`IMPORT_CREATED_EXPENSE_KEY`; for one line, `import_created_expense_key`): the Txn Id (`transfer_id`) on every source except those in `duplicates.WIDE_IDENTITY_SOURCES` (today `ICICI Bank Statement`), where it is the LINE'S IDENTITY, `Outflow Row Match.line_identity`: the upload's own `duplicates.row_identity` of the line (Txn Id, amount, date, direction, remarks) as `duplicates.identity_key`, a snapshot the match record's `validate` sets on every insert (`import_created_expense.line_identity_of`; its one writer, so no writer of a match row can leave it out or choose it) and that is frozen after. A bank passbook prints one Tran. Id on several different lines and the upload keeps each, so each line takes its own created Expense. One BANK line still takes only one, for two reasons: a hand Create does not lock its line (`expenses._load_settleable_row` reads it without `FOR UPDATE`), so the index is what refuses the second of two Creates that started together; and two statements that overlap stage one bank line twice (the upload's repeat check narrows by period and may miss the copy), so the key is what the bank printed, never the staged row (`import_row`), or each copy would take an Expense. ⚠️ **THE INDEX ALONE IS THE RULE**, because every row it covers has a `source`, and every row it covers of a bank passbook has a `line_identity`. A row without one would be keyed on its Txn Id, and a copy of the same bank line keyed on its identity would pass it. The match record's `validate` refuses to insert a record that created its target with no `source`, and a passbook record whose line cannot be read. The patch `v3_0.outflow_match_one_expense_per_passbook_line` refuses a database that holds such a row, and names each. The key's `COALESCE` to the Txn Id is there only so that no key is NULL: a unique index never compares a NULL key. A refused Create names the holder of ITS key (`import_created_expense_holding`), so on a passbook that is the Expense this bank payment already has (from another batch's copy of the line, or from a Create of the same line that got in first), never one of another line that shares the Tran. Id. The job turns a refusal into the "Already imported in batch … as …" system skip (`_write_failed`); `expenses.create_expense` into `AlreadyImportedError`; a Link (`link_rows_to_expense`, `settle_row`) into `AlreadyImportedError` with `LINK_REFUSED_TXN_ID_HELD` (`expenses.refuse_link_of_a_held_txn_id`) -- each naming the holder read after a FULL rollback. Every writer of a match row sets `source` from its line (`row_settlement.line_source`, and the Cashbook, Porter and card writers' own constants) | add a Txn Id lock or a re-check in its place (at REPEATABLE READ the re-check reads a snapshot older than the lock: `scripts/formal/cashbook_one_expense/`), serialise confirms for it, relabel any other database error "Already imported", write a match row without `source` (a blank one on a Cashbook line lets its Txn Id take a second Expense), widen the predicate to another source's Links (a bank transfer may pay several existing Expenses), take a source out of the index so that its lines may share a Txn Id (key it on the line's identity: nothing else stops one bank line taking two Expenses), key a source on the staged row (`import_row`: one bank line staged in two batches would take two Expenses), set `line_identity` anywhere but the match record's `validate`, choose a row's key from a read of other match rows (the read is a snapshot, so two Creates of one bank payment can each choose a different key and both commit), drop the Txn Id fallback from the key, look a holder up by `transfer_id` in place of the key, or add a source to `WIDE_IDENTITY_SOURCES` without a patch that fills `line_identity` on its match rows and drops and rebuilds the index (`CREATE INDEX IF NOT EXISTS` matches by name, so the database keeps the key it was built with; `patches/v3_0/outflow_match_one_expense_per_passbook_line.py` is the model, and `test_icici_one_expense_per_line` fails until such a patch has run). ⚠️ A Link to the Expense that already holds the Txn Id is refused by the older `ofm_match_settled_target_unique` (every source; for a Cashbook line Postgres may report either index); since #1606 that refusal reaches the person as `AlreadyLinkedError` with `LINK_REFUSED_ALREADY_LINKED`, naming the Expense and the line that hold it, read after a FULL rollback (`expenses.refuse_link_of_a_held_txn_id`). Its name and holder live in `services/outflow_import/settled_target_index` (recognised only by `is_settled_target_refusal`, the index's name; the controller builds the index from `SETTLED_TARGET_INDEX`). Since #1611 a Payment Link (`settle_row`) is told the same way (see the owner-locked note below), and a many-line Link that ticks two lines of one Txn Id, refused inside its own request with no committed holder, gets `TxnIdTickedTwiceError` with `LINK_REFUSED_TXN_ID_TICKED_TWICE`. ⚠️ Owner-locked (2026-11-05): the Administrator may move a Paid payment back by hand even while a bank line's Settled match row still names it; a Link of that Txn Id is then refused in words by `ofm_match_settled_target_unique` (#1611), and that path is accepted, not a defect. Both recognisers read one unique refusal by its index name through `concurrency.is_unique_refusal_by_index`, the module that classifies database failures; a hand-keyed Expense with no import line stays out of scope (spec #1585 Out of Scope). Every source that keys on the Txn Id shares one key space, so a Cashbook Link also refuses another such source's created Expense with the same Txn Id; the owner accepted that reach (2026-11-03): the sources' id formats differ and dev data held 0 such Txn Ids. A bank passbook line's created Expense holds its line identity, not its Txn Id, so it is outside that key space; `cashbook_refund_spends.spend_expenses` and `cashbook_bills._txn_now_on`, which read a wallet Txn Id's one Expense from the index's rows, read only the Cashbook ones (`source = 'Cashbook'`) |
| **Which Cashbook file is accepted, and its bill links** (spec #1585, #1590, ADR-0015 Amendment B) | the parser's Cashbook adapter: `Attachments` is required, and a file with every other Cashbook column but that one is refused with `parser.CASHBOOK_OLD_EXPORT_MESSAGE`; the links are `RawRow.bill_links` (capability 8, `_LinksUnder`: cell hyperlinks under `Attachments` + the 3 unnamed columns after it, or a CSV cell's URL text for the pure parser tests; a run cell with text and no link refuses the file with `bill_links.LINKS_UNREADABLE_MESSAGE`). The upload takes `.xlsx` only (`cashbook._ALLOWED_EXTENSIONS`, `importWizard` Cashbook `extensions`; code review S4), and a link whose query string does not say when it dies is refused with the same sentence (the provider signs V2 links, `Expires` in Unix seconds; a V4 link, `X-Goog-Date` plus `X-Goog-Expires`, is read too); the `Credit` figure is `RawRow.credit_amount`. Expiry: `services/outflow_import/bill_links.expired_links_refusal` (pure, `now` handed in), called by `cashbook._read_and_parse` with the clock `cashbook._utc_now`; staged on `Outflow Import Row.bill_links` (JSON `{"links": [...]}`; a dict because a list in a JSON field cannot be saved again) | accept the older export, or fold `Credit` into `amount`: `amount` stays the Debit figure, so line kinds, gross figures and the repeat identity are unchanged. ⚠️ The expiry check runs in `_read_and_parse`, so preview and confirm refuse alike and a refused confirm never reaches `store_file` |
| **Which wallet spends wait for an invoice** (spec #1585, #1592, ADR-0015 Amendment B decision 4) | the Cashbook marker `cashbook_batch` (Link `Outflow Import Batch`, read-only, on BOTH `Project Expenses` and `Non Project Expenses`), written only through `settle.create_expense_from_row(cashbook_batch=...)` by the Cashbook job (`cashbook._write_one`). The queue is `api/expenses/cashbook_invoices.py` (`get_cashbook_invoice_queue`, `attach_cashbook_invoice`, `mark_cashbook_no_invoice`, each write naming the ledger as `doctype`): marker set, `invoice_attachment` blank, `no_invoice_by` blank. It shares the Credit Card queue's gates and writes (`services/expense_invoices`: `require_profile`, `require_upload_access`, `save_invoice`, `save_no_invoice`) and refusals (`services/card_invoices`, `CashbookExpenseFacts`). `Project Expenses` gained `no_invoice_reason` / `no_invoice_by` / `no_invoice_at`. Paid by and the remark are read from the Expense's Settled match line (`added_by_raw`, `remarks`). Screen: `?upload_tab=cashbook`, `components/CashbookInvoiceUploads.tsx` + `utils/cashbookInvoicesView.ts` | guess a Cashbook Expense from its `payment_ref` (older Cashbook Expenses carry no marker and must never wait), or set the marker anywhere but at the job's Create (and the #1708 patch, which writes through the job's `_write_one`) and a hand Create (`expenses.create_expense`) from a line with `row_kind` set (`cashbook_lines.hand_create_marker`, kept by #1708: an Unreconciled or Error spend line created again by hand still waits) |
| **A wallet spend's bills become its Expense's invoice** (spec #1585, #1591, ADR-0015 Amendment B decision 3) | the downloader `services/outflow_import/bill_download.download_bill` (pure; the guard: https, host `storage.googleapis.com`, path prefix `/prod-payments-private/transaction-attachments/`, no redirects, 10 MB streamed cap, JPEG/PNG/PDF first bytes; three tries in all on a timeout, dropped connection or 5xx (`TRIES`; ADR-0015 Amendment B decision 3), never a retry on a 4xx; a refusal is a `BillRefused` value). Every bill copy lives in `api/outflow_import/cashbook_bills`. The job calls the downloader only through `cashbook_bills.fetch_bill` (THE seam tests replace; it refuses a link past its own expiry without requesting it, code review R2, and refuses under `frappe.flags.in_test`), in `cashbook_bills.copy_created_line_bills` AFTER the line's commit: download, merge 2+ with `reimbursements.receipts.merge_to_pdf`, `store_file` unattached (commits), then `_attach_invoice` locks the Expense `FOR UPDATE` (the record the line's Txn Id is on NOW, `_lock_bills_home`: once a Move (spec #1753) deleted the Expense named before the download, the replacement Expense, or the Internal Transfer record, whose empty `proof` the bill fills), re-checks `invoice_attachment` empty and `_marked_no_invoice` (`no_invoice_by`) and files it through the one bill entry point `expense_bills.receive_bill` with the job's actor and the line's link count (#1641; the late bill shares this step); a refused re-check discards the File (`stored_files.delete_files`). A failure is written on `Outflow Import Row.bill_problem` and listed by `get_cashbook_status.bills_not_copied`. Review's counts: `services/outflow_import/cashbook.invoice_counts` → preview `invoices` → `cashbookPreview.invoiceCountsText` | download or `store_file` inside the line's transaction (`store_file` commits mid-save, so half a line would commit), attach without the lock and re-check (a person's invoice or No invoice mark would be overwritten), let a bill failure fail the line, or attach to the Expense name read before the download (a Move may have deleted it, and the wallet link expires) |
| **A Collect payment is created like any wallet spend** (#1708, ADR-0015 Amendment C, replacing Amendment B decision 6 of #1595) | the pure plan `services/outflow_import/cashbook.plan_statement`: `SPEND_ROW_KINDS` (Wallet Spend, Collect Payment) both `ACTION_CREATE` in `_decide`, after the same spend skip tests (repeat, outcome, amount, already booked); staged at `Pending match run` with its placement and created by `_cashbook_worker` -> `_write_one` (Cashbook marker, `payment_by` = From, `payment_ref` = Txn Id), its bills copied by `cashbook_bills.copy_created_line_bills`; Review counts it in `groups` (no `collect_payments`). Every Cashbook line still stores its statement Type in `Outflow Import Row.row_kind` (shipped by `get_outflow_rows`). The lines left open before #1708 got their Expense from the one-off patch `patches/v3_0/create_open_collect_payment_expenses` (through `_write_one`; a `stored_bill` filed by `expense_bills.receive_bill(file_stays=True)`, its File left on the line). `stored_bill`, `bill_check`, `bill_check_reason`, the `read_*` fields and `reader_output` were taken off the doctype by #1811; their columns stay for that patch's `stored_bill` read | hold a Collect payment back for a person, special-case it on the main table (Link, Allocate, Split and Skip by hand are offered as on any money-out line), or treat it apart from a Wallet Spend in refund pairing |
| **An unpaired wallet refund is a negative Expense where its spend is booked** (#1709, ADR-0015 Amendment D, GLOSSARY *Wallet refund expense*) | the pure plan `services/outflow_import/cashbook.plan_statement(refunded_spends=...)`: a refund (`REFUND_ROW_KINDS`) still decides `ACTION_OPEN` in `_decide` (unless skipped, or already booked: its Txn Id at MINUS its Credit) so `pair_refunds` sees it; one left unpaired becomes `ACTION_CREATE` with `cashbook_refund_expense.refund_placement` -- the spend's Expense as it is now (`api/outflow_import/cashbook_refund_spends.spend_expenses`: the one-Expense-per-Txn-Id index's Settled row, a Link included, else an Expense with that `payment_ref` above zero; no date test), else the placement this statement gives the spend, else its own remark's placement (`cashbook_placement.placement`: a project it names, else Non Project typed from it, else Petty Cash; #1720 decision 3, before that always Non Project). `PlannedRow.refunds` (created + `DIRECTION_CREDIT`), `refund_of`, `reduces`, `spend_on_statement`; `CashbookPlan.refunding` / `spending`; the groups, `total_value` and `invoice_counts` are the spends only. The job (`cashbook._write_one`) passes `settle.create_expense_from_row(cashbook_money_in=True)` (minus the line amount, refused without `cashbook_batch`), `payment_by` = the line's To (the wallet holder), description `cashbook_refund_expense.refund_description`; the match row carries the negative `target_amount`. No bill: `card_invoices.CASHBOOK_SPEND_SQL` / `is_cashbook_spend` (marker AND amount > 0) gate the Cashbook invoice queue, Bill check's Cashbook pill and `receive.is_wallet_or_card_spend`; `queueRowActions.canUploadInvoiceRow` hides Upload / Edit Inv on any row below zero. The payments dashboard counts only amounts above zero. Review: preview `refunds` -> `CashbookReviewTree` (`cashbookRefunds.refundsHeading`, `refundLabel`). The lines open before #1709 were booked by `patches/v3_0/create_open_cashbook_refund_expenses` (through `_write_one`) | keep an unpaired refund open, place a no-Expense refund by any rule but its remark's (#1720), read the spend's Expense as it was created, offer a Review action that sends a refund to the main table, or count a refund as a payment on the dashboard |
| **A Wallet Credit is a negative Expense, on a project when its remark names one** (#1720, ADR-0015 Amendment E, GLOSSARY *Wallet credit expense*) | the pure plan `services/outflow_import/cashbook.plan_statement`: `_decide` gives a Wallet Credit the refund's tests (moved = SUCCESS; already booked = its Txn Id at MINUS its Credit) then `ACTION_CREATE`; it is placed by `cashbook_placement.placement` from its remark like a spend, but is kept out of `spends_here` (no refund can name it). `PlannedRow.money_in` (created + `DIRECTION_CREDIT`) splits into `refunds` and `credits` (`row_kind == WALLET_CREDIT_ROW_KIND`); `CashbookPlan.crediting`; `spending`, the groups, `total_value` and `invoice_counts` exclude all money in. The job (`cashbook._write_one`) writes every `CREDIT_ROW_KINDS` line through `settle.create_expense_from_row(cashbook_money_in=True)`, `payment_by` = the line's To, description `cashbook_refund_expense.money_in_description` ("Wallet credit from {From}"). Review: preview `credits` -> `CashbookReviewTree` (`cashbookCredits.creditsHeading`, `creditLabel`). The plan opens no line any more (`plan.opening` is empty). The open lines before #1720 are booked by `patches/v3_0/create_open_wallet_credit_expenses` (through `cashbook_open_lines`) | keep a Wallet Credit open, count it in the spends' total or bill counts, let a refund pair with it, or book it at plus its Credit |
| **A Cashbook line dated before 1 Apr 2026 is left out** (#1707, spec #1711; owner decisions 2026-11-18) | the pure plan `services/outflow_import/cashbook.plan_statement`, first, before every other rule: a line whose `added_on_date` is before `CASHBOOK_FROM_DATE` is dropped and only counted (`CashbookPlan.before_cutoff`); a line with no readable date is dropped and counted the same way, and also in `CashbookPlan.undated`, which only the preview's note reads ("N lines before 1 Apr 2026 or with no date left out"; owner, 2026-11-18). The date is the ONE constant `patches/v3_0/mark_this_year_cashbook_expenses.FROM_DATE`, imported (patches are append-only). The count rides the preview (`before_cutoff`, `before_cutoff_note`) and the confirm result, is written once to `Outflow Import Batch.lines_before_cutoff`, and `review.list_imports` sends it with its note (Import History). A file of nothing but such lines is refused by `api/outflow_import/cashbook._assess` (`only_before_cutoff_message`) before anything is saved; the sentences are the server's (`cashbookPreview.cutoffNotice`). #1715: the import period (preview and `Outflow Import Batch.period_from`/`period_to`) is `cashbook_cutoff.kept_period`, the kept lines' first and last date, and the ₹0 Internal Transfer fills (`cashbook._zero_records_to_fill`) read kept lines only | store such a line (as a skip or otherwise), let it be a repeat, a refund's spend, a late bill, a ₹0-record fill or a period end, make the date a setting, copy the date a second time (server or client), or apply it to the Card, Porter, Cashfree or ICICI imports |
| **Wallet refunds pair with their spend** (spec #1585, #1594, ADR-0015 Amendment B decision 7; wallet credits create since #1720, the row above) | the pure plan `services/outflow_import/cashbook.plan_statement`: `_decide` (by `Type`: a refund or a Wallet Credit is `ACTION_CREATE` unless skipped or already booked; a Wallet Credit never pairs), then `_pair_refunds` (a refund's `REF-<Txn Id>` names a KEPT Wallet Spend or Collect Payment on this statement that nothing else skips, Credit equal to Debit exactly, one refund per spend) → both lines `SKIP_KIND_CASHBOOK_REFUND_PAIR` ("Paired wallet refund"), each sentence naming the other's Txn Id; `plan.pairs`, `plan.opening`. `api/outflow_import/cashbook._stage` writes an open line at `Mismatched` with `direction = Credit`, `amount` = its Credit and its sentence as `outcome_note`; the main table then offers it the bank-credit choices (`isCreditRow`). Review: preview `pairs` / `open_lines` → `CashbookReviewTree` | stage an open line at `Pending match run` (the job and Phase 1's gate would own it), pair with an exact repeat of an earlier import (its Expense exists), or tolerate a paise difference. ⚠️ A refund or wallet credit's identity amount is its Credit (`cashbook._amount`); one staged before #1594 (amount 0) is still recognised by that 0 (`cashbook_reopen.earlier_sightings`) and is re-opened or left as a repeat, never staged a second time (#1596) |
| **A bill added later reaches the existing Expense** (spec #1585, #1593, ADR-0015 Amendment B decision 5) | the pure walk `services/outflow_import/cashbook_late_bills.late_bills`: an exact repeat of an EARLIER import (`repeats.RepeatSplit.earlier_exact`) carrying bill links, whose identity (`payment_ref` + amount + `payment_date`, `cashbook._booked_index`) finds exactly ONE Expense, and that Expense has no `invoice_attachment` and no `no_invoice_by` (`cashbook._late_bills`). Marked or older unmarked Expenses alike. The line is still not saved. `_assess` passes the count as `assess_duplicates(repeats_with_work=...)`, so a file of only repeats is accepted when some bring a bill. Confirm keeps the list on the batch (`Outflow Import Batch.cashbook_bill_work["late_bills"]`, code review S2); `_cashbook_worker` → `cashbook_bills.attach_late_bills` → `_store_and_attach` (#1591's steps 2 and 3: download outside any transaction, lock, re-check, attach) marks each `done`, with its `problem` when not copied, which `get_cashbook_status.bills_not_copied` lists (`late_bills_not_copied`); an unexpected error is also logged. A job that dies part-way leaves the rest for Resume. Review: preview `late_bills` → `CashbookReviewTree`; `canConfirm` / `confirmLabel` ("Add N bills") | save the repeat line or change its identity, attach to an Expense a person gave an invoice or No invoice, attach when two Expenses agree, or download inside a transaction |
| **A bill on a wallet spend or card spend becomes an Expense bill with a Bill check** (spec #1637, #1639, ADR-0045, GLOSSARY *Expense bills*) | the one entry point `services/expense_bills/receive.receive_bill`: mirrors the file (and a typed number and date) onto the Expense through the document layer, records the `Expense Bill` as Checking against its statement line (`receive.statement_line_of`, over `expense_links.list_expense_lines`), marks the previous one not latest, and queues `expense_bills.reading.check_expense_bill` on `long` after the commit. The verdict is pure, `services/expense_bills/bill_check.check_bill` (₹1 both ends included; Not read with its reason; Not checked for several bills); the job claims a Checking bill under its row lock (`read_claimed_at`), reads through the seam `reading.read_bill` (refuses under `frappe.flags.in_test`), auto-approves a Matched bill only while Pending and only when its base and GST were read (`BillVerdict.auto_approves`, spec #1812), and fills the Expense's empty `invoice_ref` / `invoice_date` only while the bill is latest and no person has decided it (Pending, or approved by System); the bill's own total, supplier name, GSTIN, base and GST are filled by the same rule, where empty, through `expense_bills/bill_details.fill_from_reading`, and a person's values (Approve, Payment Done's approve-at-once) go on through `bill_details.require_details` + `put_details`. Routed through it so far: the Credit Card and Cashbook tabs (`expense_invoices.save_invoice`), and the Cashbook import's copy and late bill (`cashbook_bills._attach_invoice`, #1641), the one caller of `system_approve=True`: its bill is inserted Approved, auto-approved, by System (#1755, spec #1753), and its reading still records the verdict. A file merged from 2+ bill links (`bill_count`) is recorded Not checked at once (total = line amount, no number or date) and never queued. The import's bills that waited or were rejected before #1755 were approved by the one-off patch `patches/v3_0/approve_cashbook_import_bills` (file named after the line's Txn Id, a Cashbook line of that Txn Id with bill links). The enqueue runs as the commit's own after-commit callback (`reading._enqueue_reading`): a queue that refuses leaves the bill Not read ("The reading could not be queued."), never raises out of the caller's commit. `services/expense_bills/test_bill_writers.py` lists every other writer of `invoice_attachment` (the #1708 open Collect payments patch, through the entry point; Payment Done for later tickets; five hand-edit dialogs for the owner) | write `invoice_attachment` on a wallet spend or card spend anywhere else (the writer test fails), read a bill outside a claim, approve a bill a person already decided, or pass `system_approve` from a person's upload |
| **A card spend is on either ledger** (#1761, spec #1753 stories 55-59, ADR-0039 Amendment F) | the read-only indexed `credit_card_statement` Link on BOTH `Project Expenses` and `Non Project Expenses`, written by the card import's Create (Non Project only, `card_create._create_one`) and carried by a Move (`rectify_sources.CARD`, through `settle.create_expense_from_row(credit_card_statement=...)`). Its readers each read both ledgers: the Credit Card queue (`api/expenses/card_invoices`: each row's `doctype`, the holder its Paid by; attach and No invoice take `doctype`, default Non Project), the card pill of Expense bills (`expense_bills.bill_rows.KINDS["card"]`: Paid by `s.holder`), the approvals list's System tier (`get_approval_queue._expense_select` markers), `receive.is_wallet_or_card_spend`. A moved card spend's Project Expense Paid by is the statement's holder. Merchant memory stays Non Project only (`card_merchant_memory` is wired to `Non Project Expenses`; `card_memory.merchant_of_expense` reads Non Project matches). A card refund (negative) never moves (`CARD.partners`' standing refusal; the writer's `card_refund` guard is Non Project only) | read `credit_card_statement` from one ledger only, teach the merchant memory from a Project Expense, or let a card refund onto a project |
| **Re-opening lines earlier imports wrongly skipped as own balances** (spec #1585 "Re-opening old wrong skips", #1596, ADR-0015 Amendment B decision 8) | the pure rule `services/outflow_import/cashbook_reopen` (`EarlierWrongSkip`, `claim_wrong_skips`, `earlier_sightings`) inside `cashbook.plan_statement(wrong_skips=...)`: a Collect payment or an unpaired refund the new rules CREATE (#1708, #1709), or a Wallet Credit (#1720), claims an earlier Cashbook line with its Txn Id, agreeing date, the same amount (or 0 for a credit line, the old import read no Credit) and no other stored Type, skipped with exactly `SKIP_NOT_A_SPEND`; it then has no earlier sighting (not a repeat) and carries it as `PlannedRow.reopens` (`plan.reopening`); pairing still runs, so a re-opened Collect payment and its full refund become a *Paired wallet refund*. Read by `api/outflow_import/cashbook_reopen.wrong_skips`; written by `cashbook_reopen.reopen_lines` from `cashbook._stage` (confirm's transaction): the EARLIER line, claimed under its row lock, is updated with `cashbook_lines.line_values` (the one set of values a staged line gets) plus the decision fields an unskip clears, saved through the document layer (a Version) with a Comment naming the import; its own import's rollup is refreshed. The new batch stores no line and no money for it. A re-opened Collect payment is written at `Pending match run` and created, its bills copied, by the job of the import that HOLDS the line, which the re-opening confirm queues after its commit (#1708); a bill it could not copy is listed by that import. ⚠️ Confirm CLAIMS every earlier line before saving anything (`cashbook._plan_claiming_reopens` → `cashbook_reopen.claim_reopens`, row locks held to commit); one changed meanwhile is planned again without the re-open, so its line follows the ordinary repeat/stage rule (code review S6); the claim is made again after `store_file`'s commit, so `reopen_lines` never refuses (code review R4). Review: preview `reopened` (`earlier_batch`, `becomes`) → `CashbookReviewTree` (`reopenedHeading`, `reopenedLabel`); `canConfirm` / `confirmLabel` ("Re-open N lines") | re-open any other skip kind or reason, stage a second line for the Txn Id, write `Pending match run` on a re-opened line that is not a Collect payment, an unpaired refund (#1709) or a Wallet Credit (#1720) (the job would create an Expense), or re-open a line confirm did not claim |
| The Cashbook preview's shape | `frontend/src/pages/outflow-import/cashbookPreview.ts` | re-order or re-total the preview at a render site. `sortGroups` is the safety feature, not a style choice |
| **The 8 retired Skip Types** (#1628, owner 2026-11-19): Cashfree / Cashbook / Porter wallet top-up, Wallet money returned, Bank internal transfer, Credit card bill payment, Credit card auto-debit, Cashbook internal movement. Their lines are Internal Transfers since spec #1619 | `services/outflow_import/skip_kinds.RETIRED_SKIP_KINDS`: out of `SKIP_KINDS` (and so the `skip_kind` Select, and `skip_origin.unskip_refusal`'s known kinds: a line still holding one is refused, "no skip type"), out of `BANK_RULE_SKIP_KINDS` (and the frontend mirror `skipKinds.BANK_RULE_SKIP_KINDS`: no Unskip warning), and out of the Skipped popup's Skip Type funnel (`review.get_outflow_facet_values`). The constants stay for the #1627 patch `internal_transfers_from_old_skips` and `internal_transfer_backfill`, which read old stored values. Failed payment bounced back and Bank card rounding (₹2) stay bank-rule kinds; Card payment received stays locked | write a retired kind on a new line, offer one in a funnel or warning, or delete the constants while a patch reads them |

---

## Status vocabulary

Six row statuses. `status.py` is the only deriver.

| Status | Means | Reviewer does |
|---|---|---|
| `Pending match run` | staged from the sheet, nothing looked up | press Run match |
| `Matched` | ≥1 **approved** record found at this amount | confirm it |
| `Mismatched` | this transfer did not line up — **three causes, one status** | create, link, or pick one |
| `Settled` | we wrote; the record is now Paid and linked back | terminal |
| `Skipped` | nothing to do, and the reason says which nothing | terminal |
| `Error` | the write was attempted and rolled back | retry |

Batch: `Draft` → `In Review` → `Partially Settled` → `Completed`.

### ⚠️ `Unmatched` was merged into `Mismatched` (owner ruling 2026-08-10)

They were separate because their CAUSES differ — "the match ran and found nothing settleable"
versus "a record already recorded as Paid disagrees on amount beyond the rounding window". They are
the same JOB to the person holding the statement, and splitting them made a reviewer classify the
reason before they could act on either. **`Mismatched` went from the rarest status (0 on almost
every import) to the productive one carrying most of a statement's work** — which is why its
summary chip is now permanent instead of hidden-at-zero, and why the `unmatched_rows` /
`unmatched_value` summary keys are **absent, not zeroed** (a screen still reading them gets `None`
and breaks visibly, rather than reporting "0 transfers need a person").

**THE CAUSE IS NOT LOST — IT MOVED TO `outcome_note`.** `_nothing_found_note` and `_delta_note` are
unchanged and still say plainly which case a row is, in the sentence the Outcome column already
shows. Do not reintroduce a status to carry a distinction a sentence carries better. Two
consequences follow, and both are pinned by tests:

- `test_status.TestNothingFound::test_the_note_tells_this_apart_from_an_amount_disagreement` is the
  load-bearing test of the merge. The two sentences must never converge.
- `test_review::test_an_already_paid_payment_is_skipped_and_names_the_record` got **quieter**, not
  louder: before the merge, breaking the duplicate query produced a different STATUS from the
  correct behaviour; now both are `Mismatched` and only the note differs. Its note assertions are
  the whole test.

### ⚠️ A THIRD cause joined `Mismatched` (owner ruling 2026-08-11)

`_sweep_unresolved_to_mismatched` moves a row that found **several** approved records and had none
picked out of `Matched` — which shares a tab with `Settled` under the reviewer's heading *"this
transfer has a record"* — and into the Not-Matched worklist, where the decision is.

    _nothing_found_note   nothing matched at all          -> record or link one
    _delta_note           already Paid, amounts disagree   -> a deduction such as TDS
    several_found_note    several matched, none chosen     -> pick which one

**The dangerous pair is the FIRST and THIRD**, and it is why the third sentence had to exist before
the sweep could ship: telling a reviewer *"no approved payment or expense matches this transfer"*
about a transfer that matched six sends them to create a duplicate expense for money that is already
approved and waiting. Pinned by `test_status::test_all_THREE_mismatched_causes_stay_distinguishable`.

⚠️ **THE SWEEP NEVER TOUCHES A FAN-OUT, AND THAT COST A RED TEST TO FIND.** A fan-out is `Matched`
with no suggestion **by design** — one transfer covering several payments, carrying no
`suggested_name` only because a `(doctype, name)` pair cannot hold a GROUP. It is report-only by
ruling Q4, so it is meant to sit in `Matched` and say what it found. The guard reuses
`_disambiguation_candidates`, which already abstains on a set containing a fan-out, rather than
re-deriving "is this a fan-out" — the second opinion that list's docstring exists to warn about. A
single-candidate row is skipped on the same terms.

**Existing rows need `patches/v3_0/merge_outflow_unmatched_status.py`** — Frappe does not rewrite
stored values when a Select narrows, so pre-merge rows keep the retired string, invisible to every
tab and rendering as an untoned chip. Raw SQL, not per-row `set_value`: the status is DERIVED, so
there is nothing to audit, and a Version row per transfer would record a change nobody made. As
with `add_outflow_master_index`, **the `patches.txt` line is added by the maintainer, not the
patch**.

**Only `Settled` and `Skipped` are terminal** — narrower than v2, where a *finding* was terminal
because reporting it was the whole job. Under v3 the import settles, so a row that found something
and was never confirmed is unfinished work: `Matched` and `Mismatched` are both OPEN. That matters
MORE after the merge: `Mismatched` is now the bulk of the work, not the exception.

v2 → v3: `Reconciled` → `Skipped`/`Matched` · `Amount mismatch` → `Mismatched` ·
`Reference mismatch` → **deleted** · `Control exception` → **deleted** ·
`Completed with exceptions` → **deleted**. v3 → now: `Unmatched` → `Mismatched`.

---

## The matching rules, in one place

**Three tiers, owner-ruled 2026-08-07. The first that finds anything STOPS the ladder.**

```
1. STAGED     already imported / duplicate in file / not SUCCESS      -> Skipped
2. DUPLICATE  Paid payment with this reference, amounts agree         -> Skipped
              (gateway rows also: Paid Project / Non Project Expense,
               payment_ref whole-string equal -- #1256)
              ICICI rows instead: the contains-guard (#1257) -- a Paid
               payment / expense (withdrawal) or any inflow (deposit)
               whose reference token equals the transfer id or sits
               inside the narration, paid within 15 days
                                              amounts differ          -> Mismatched
3. TIER 0     normalised UTR equal                     (finds fan-out; payments)
4. TIER 1     beneficiary account AND IFSC = the payment's pay-to copy (none: its vendor's Payee's),
              amount +-Re 1 (payments)
5. TIER 2     amount +-Rs 5 AND the remark names the record's project  (payments + Project Expenses)
6. OUTCOME    >=1 approved candidate -> Matched     else -> Mismatched
```

**A lower tier never tops up a higher one.** Two candidates pre-select nothing, so reaching into
tier 2 after tier 1 found one would turn a confident row into an ambiguous one. Enforced in
`match_row`, which is why it orchestrates rather than calling both matchers.

**Vendor resolution** (≥2 survivors = ambiguous, nothing auto-recorded):
account+IFSC 0.95 · account 0.80 · exact name 0.75 · partial name 0.60×containment. Floor 0.35; a
name needs ≥2 non-noise words. **Containment, not Jaccard** — a statement name is routinely a subset
of the vendor name. ⚠️ **Only the `ifsc_matches` candidates admit anything to tier 1**; the name
scoring still runs and is still persisted as the row's resolved vendor, but it no longer MATCHES
anything. A name is a scoring form, never an identity.

**Tier 1 compares the line with the payment's OWN pay-to account** (#1440, [ADR-0033](../../../docs/adr/0033-payee-is-one-bank-account.md)
decision 9). `candidates._payment_target` carries `pay_to_account_number` / `pay_to_ifsc` from
`Project Payments`; `matcher._paid_to_line` admits a payment holding a copy only when the line's
normalised account (`normalize_account`) AND IFSC equal it, so a line paid to a vendor's PREVIOUS
account still matches the payment raised to it, and a payment raised to another account is not
admitted through its vendor's current Payee. **A payment with no copy falls back to its vendor's CURRENT
Payee**: `candidates.load_vendor_index` reads account, IFSC and holder name through
`services/payees/vendor_account.vendor_accounts` (a vendor has no bank fields of its own; #1432
deleted them), and a Payee shared by several vendors admits a payment of ANY of them (the
shared-account rule above). Refund suggestions keep the vendor-Payee index only (a refund has no
pay-to record). Tests: `services/outflow_import/test_matcher.py`
(`TestTier1ReadsThePaymentsOwnPayToAccount`), `services/outflow_import/test_vendor_payee_index.py` (DB).

**Project corroboration** (`project_match.py`): a remark names a project if it contains the project's
whole name (longest nested name wins — `Fujitsu Chennai` over `Fujitsu`), else a keyword unique to
one project. **Two projects named ⇒ nothing.** Distinctiveness is counted from the project list
itself, so cities self-tune; one small `GENERIC_PROJECT_TOKENS` list handles words common in English
but rare in the master (`site`, `office`, `work`). Measured: **172 of 194 live projects (88%) are
identifiable by their own name; the other 22 are all duplicate-named pairs** (two `Fidelity
Chennai`, two `SEBI Lucknow`, `ANSR` beside `ANSR - 2`).

**Never matches, by design:** non-Approved records · TDS payments (the bank sends `amount − tds`,
thousands off — neither window can reach it and **neither must be widened to**) · fan-out of a
settleable group (report-only, Q4) · `Non Project Expenses` (no project column, so nothing can
corroborate it) · a beneficiary whose account+IFSC resolves to no vendor and whose remark names no
project.

⚠️ **`match_expenses` REQUIRES the project — this REVERSED on 2026-08-07.** It used to match on
AMOUNT ALONE with the description only raising the score, which is why a round-number transfer with
an approved payment *and* an unrelated approved expense at the same amount honestly had **two**
candidates and pre-selected nothing. That was the practical ceiling on how often a row opened ready.
Description text (payee name / account / IFSC) still RANKS the candidates the project gate admitted.

⚠️ **DELETED, and not by oversight: the old Pass B** (vendor-by-name + amount + date ±3d). Rows it
used to catch now arrive `Mismatched` and are linked by hand. Owner's call, made with the loss stated.

---

### The Cashbook duplicate guard — TWO lookups, one identity (slice CB-DUP, 2026-08-21)

⚠️ **THE `Outflow Row Match` UNIQUE CONSTRAINT IS NOT THE BACKSTOP ON THIS PATH.** Several notes in
this document call that constraint "the real backstop against paying twice". It is the backstop for
**Cashfree**, which settles an EXISTING record. A Cashbook row **creates** its target, so
`target_name` is new every time and the key `(transfer_id, target_doctype, target_name)` is never
contended. **Do not read those sentences as covering both sources** — on the wallet path the two
lookups below ARE the guard, and nothing behind them will catch a miss.

A Cashbook spend is refused if either lookup recognises it, and they ask **different** questions:

| Lookup | Corpus | Asks | Message |
|---|---|---|---|
| `cashbook._already_imported` | `Outflow Import Row`, every `status_raw` (only a terminal one is *final*, #1359) | did an earlier **batch** stage this transfer? | same bank status, any status: **not saved, counted** (ADR-0031); changed (against a final row only): `Already imported in batch {batch}, bank status changed X → Y.` |
| `cashbook._already_booked` | `Project Expenses` + `Non Project Expenses` | does an **expense** already exist for it? | `Already booked as {ledger} {name}` |

**`_already_booked` closes a real hole.** An expense can exist for a wallet spend without this
import ever having seen it — somebody keyed it in. Measured 2026-08-21: **17 live
`Non Project Expenses` carry a wallet transfer id in `payment_ref` that nobody imported.** Before
this slice, a statement covering those dates would have created 17 duplicate expenses silently. The
integration suite proves it: disabling the lookup makes
`test_no_second_expense_is_created_for_a_row_the_guard_blocked` fail `2 != 1`.

**ONE identity, both corpora: `reference` + amount + date**, via
`duplicates.index_prior_sightings` / `find_prior_sighting`.

- ⚠️ **THE SHAPE CHANGED BECAUSE THE RULE COULD NOT BE EXPRESSED IN THE OLD ONE.**
  `_already_imported` used to be an exact-triple `dict`, and a `dict` can only compare the date with
  `==` — which is exactly what `duplicates.dates_agree` refuses. The parser tolerates an unreadable
  `Added On` and stages `None` anyway, so under `NULL = NULL is false` a sheet whose dates we failed
  to read **imported a second time, silently.** Bucketing on `(reference, amount)` and settling the
  date separately is the only shape that can apply the fallback. `candidates.find_earlier_batches_for_rows`
  (Cashfree) has always had it, by hand.
- ⚠️ **THE AMOUNT IS EXACT AND MUST NEVER ACQUIRE A TOLERANCE.** `AMOUNT_TOLERANCE` is the *settle*
  window; at ₹5 two genuinely different ₹3 transfers would collapse and the second would never
  import. `amounts.py` refuses a `Decimal` constant declared outside it, so this cannot drift.
- ⚠️ **`ORDER BY creation ASC` IS LOAD-BEARING IN BOTH QUERIES.** `find_prior_sighting` returns the
  FIRST agreeing sighting, so earliest-first is what makes the message name the batch or record the
  transfer actually came from rather than a later one that merely also holds it. **A test asserts
  the right answer but cannot force the wrong one** — on a small heap-ordered table Postgres returns
  insertion order anyway, so the clause is insurance against a plan change, not something the suite
  can prove load-bearing.
- ⚠️ **A BLANK reference IS DROPPED, NEVER BUCKETED.** Otherwise every reference-less record shares
  one bucket keyed `("", amount)` and a duplicate verdict rests on the amount alone. Dropping means
  such a row is never recognised as a repeat — the recoverable direction.

**`_already_booked`'s query, and why it is two queries.** Narrowed in SQL by
`payment_ref IN (this statement's transfer ids)` — a few hundred at most, against the 701 expenses
that carry any reference at all. `payment_ref` is **unindexed** on both doctypes; at 2,594 + 718 rows
the sequential scan is free (revisit past ~100k). Two queries because
**`Project Expenses.amount` is a `Data` column of numeric STRINGS and must be CAST**, while
`Non Project Expenses.amount` is real `Currency` — the same asymmetry `candidates.load_expense_targets`
carries, and folding them would hide it.

⚠️ **NO STATUS FILTER, DELIBERATELY.** Measured: zero `Approved` and zero `Requested` expenses carry
any `payment_ref`, so `status = 'Paid'` narrows nothing today — and an unpaid expense holding the
reference is still a booking. A filter that buys nothing now and hides a real duplicate later is not
worth having.

**The skip order IS the message** (`plan_statement`): kind → outcome → amount → **already imported**
→ **already booked** → repeated in file. Batch before record because when an earlier batch created
the expense BOTH are true, and the batch is a screen in this feature; record before "further up this
sheet" because naming it tells the reader more.

⚠️ **THE IN-FILE CHECK DELIBERATELY DID NOT MOVE.** Three places ask "is this row repeated within one
file" — `plan_statement`'s `seen`, `parser.duplicate_transfer_ids` (the preview's warning) and the
Cashfree `_stage_batch` marking — and all three key on the exact `row_identity` triple. The parser's
own note says why: two of them disagreeing would call the same pair repeated in one surface and
distinct in another. Giving only one the missing-date fallback would recreate exactly that. Widening
all three is a separate, smaller slice.

⚠️ **`assess_duplicates` WAS NOT TOUCHED** — an already-**booked** row does not count toward the
refuse/warn ratio. `DUPLICATE_WARN_RATIO` is an owner ruling and its vocabulary is "already imported
*in batch X*", which is wrong for a hand-keyed row. Such rows still stage and skip with an exact
message; only the whole-file refusal is unaffected. Teaching it a second vocabulary is the change if
a mostly-hand-booked statement ever shows up.

**ONE IMPLEMENTATION, ONE DELIBERATE ARGUMENT (slice CB-DUP-2, 2026-08-21).** `_already_imported`
and `candidates.find_earlier_batches_for_rows` are no longer two hand-written copies: both go
through **`candidates.prior_import_sightings`** — one query, one terminal-status clause, one
identity, one `ORDER BY creation ASC`. `find_earlier_batches_for_rows` is now a thin adapter that
keeps its `dict[RowIdentity, str]` return, so **`upload.py` is byte-unchanged**.

⚠️ **THE PERIOD NARROWING IS THE ONE DIFFERENCE AND IT IS NOW DELIBERATE — DO NOT "FINISH THE JOB"
BY DEFAULTING IT ON.** Cashfree passes the statement's period; Cashbook passes nothing and searches
every batch. The earlier plan assumed this divergence should be collapsed. **Reading the licence for
it says otherwise:** `find_earlier_batches_for_rows` justifies the narrowing on the grounds that a
miss *"cannot cause double payment: the real backstop is the `Outflow Row Match` unique
constraint"*. **That licence does not exist on the Cashbook path** — a wallet row CREATES its target,
so `target_name` is new every time and the constraint can never fire. A missed duplicate costs
Cashfree a worse message; it costs Cashbook a **second expense**. Pinned from BOTH sides by
`TestCashbookDoesNotNarrowByPeriod` — one test proves Cashbook still finds a duplicate in a
far-dated batch, a second proves the Cashfree filter genuinely excludes that batch (without it the
first would also pass if the filter had quietly stopped excluding anything).

---

### ⚠️ A REAL .xlsx EXPORT LIES ABOUT ITS OWN SIZE (slice XLS-DIM, 2026-08-21)

**Every real .xlsx upload failed, both sources, from the day the format shipped until this fix** —
while the committed xlsx fixtures stayed green.

A Cashfree Transfers export writes this into its sheet XML:

```xml
<dimension ref="A1"/>
```

It declares the used range as **one cell**. `parser._read_xlsx` opens with `read_only=True`, and in
that mode **openpyxl trusts the declaration** — so it clips every row to column A. The
required-column check then reported `Missing column(s): Amount, Bank Reference No, Beneficiary Name,
Status, Transfer Id` — five of six, with `Added On` (column A) found. **"Everything except the first
column" is the signature of this bug.**

- ⚠️ **`reset_dimensions = True` DOES NOT FIX IT.** On openpyxl 3.1.5 a `ReadOnlyWorksheet` caches
  `max_row` / `max_column` from the parsed dimension at load; the flag is only read by the
  non-read-only reader. Measured: still 1 row, 1 column.
- **The fix is explicit bounds on `iter_rows`** (`_MAX_SCAN_ROWS`, `_MAX_SCAN_COLUMNS`), which
  override the declaration. Dropping `read_only=True` also works and costs 44 MB against 8 MB on a
  5,000-row sheet, for no gain — so the mode stays.
- `_MAX_SCAN_ROWS = 1_048_576` is **Excel's own row ceiling**, so it can never truncate a workbook
  Excel could open. It is not a performance guard and costs nothing — openpyxl stops at the last row
  holding data (measured: 5,001 rows in the same 5.0s as an unbounded pass).
- `_MAX_SCAN_COLUMNS = 200` **is** a real ceiling (every cell up to it is materialised per row: 14 MB
  at 200 vs 8 MB at the true width), so `_read_xlsx` **refuses** when the header fills the scan width
  rather than short-reading a statement's tail.

⚠️ **WHY THE SUITE MISSED IT, AND THE LESSON.** `cashfree_sample.xlsx` was generated by openpyxl,
which writes an honest `<dimension>`, and the test asserting csv == xlsx passed on it happily. Its
docstring claimed the fixture was "saved the way a real export saves it" — false, and corrected.
**A fixture built by the same library it is testing cannot see a defect in what real writers emit.**
`cashfree_bad_dimension.xlsx` is now committed: byte-identical to the twin except for the lie.

---

## The match run, in order — one per-row loop and FOUR global passes

`review._match_rows` is the only orchestrator; `match_batch` hands it every unfrozen row of a batch
and `match_line` (#1272) hands it one. **The order is load-bearing at every joint** and each
comment in that function says which defect the position prevents. A Cashbook batch stops above
everything and writes nothing (`sources.source_runs_the_matcher`, #1272).

```
for each unfrozen row:  match_row -> derive_row_outcome -> _persist_row_outcome
1. _enforce_single_claim         (claims.py)        a record is claimed once
2. _disambiguate_matched         (disambiguate.py)  Option B: separate several candidates
3. _resolve_stacks               (stacks.py)        pair interchangeable sets
4. _sweep_unresolved_to_mismatched                  leftovers read as Not-Matched
   refresh_batch_rollup + commit
```

**A bank statement (ICICI) never enters that loop.** `match_batch` forks above it into
`_guard_duplicates_only`, whose whole run is ONE query and ONE per-row step (#1257):

```
load_recorded_by_contains(unfrozen rows)                   one query, the pool
for each unfrozen row:  find_hits -> pick_recorded_group -> derive_duplicate_guard_outcome
                        -> _persist_row_outcome            (result=None: no suggestion, ever)
refresh_batch_rollup + commit
```

- **All three run AFTER the loop, never inside it.** `_persist_row_outcome` CLEARS every suggestion
  it does not re-find, so anything written mid-loop is wiped by the next row's clear.
- **Claims before Option B.** The claim pass frees records up; choosing between candidates while
  another row still held one would only produce a pick for the claim pass to release.
- **Option B before stacks.** The stack pass reads a `claimed` set built from the suggestions that
  now exist, so it must see a set already made consistent.
- **The sweep is LAST and could not be anywhere else.** "Several candidates and nobody picked one"
  only becomes a fact once every pass entitled to pick has declined, which is why it cannot live in
  `derive_row_outcome` — that runs in the per-row loop, before three passes have had their say.
- The run returns `stack_paired_rows` / `released_rows` / `rule_picked_rows` /
  `swept_to_mismatched_rows` beside the counters, so a run leaning hard on any pass is **visible
  rather than silent**.

---

## Several candidates, and the rules that tell them apart (Option B)

`sole_suggestion` pre-selects only when the matcher found EXACTLY ONE record. That refusal is right,
and on the first real statement it left **56 transfers with no pre-selection**. Measuring them showed
the evidence to separate the candidates was already on the row and nothing was looking at it.

**`disambiguate.py` decides BETWEEN candidates. It is not a fourth tier.** Every candidate it sees
was already admitted by the ladder and already passed the settle window, so it cannot widen what may
be matched — which is exactly why it does not live in `matcher.py`. It cannot widen what may be
SETTLED either: a pick is a PRE-SELECTION, the person still confirms, and `settle_row` still
re-asserts status and amount under a row lock.

| Rule | Fires when | The fence, and why |
|---|---|---|
| **M1** `project-in-remark` | the remark names exactly one project and exactly one candidate is on it | the ONLY rule allowed to fire across projects — it is the only one holding evidence about *which* project |
| **M2** `nearest-amount` | one candidate is strictly nearer the bank's amount than every other | **FENCED to a single project.** Across projects, 8 paise closer is not evidence about which job the money was for; within one project the worst case is the wrong document on the right job |
| **M3** `interchangeable` | every candidate is on the SAME project at the SAME amount | **FENCED HARDER** — and switched OFF for stack members (below) |
| **M4** `nearest-decision-date` | one candidate was decided strictly nearest the day the money moved, within **±3 days** | **NOT FENCED** — an owner ruling, held as the flippable `NEAREST_DATE_FENCE_TO_ONE_PROJECT` |

Measured: ready **807 → 833**, needs-a-person **56 → 30**.

### M4 — the nearest decision date (2026-08-11)

**Where the date comes from is `ledgers.DECIDED_ON_SQL`, the one owner:** payments use
`COALESCE(ceo_approval_date, approval_date)` (CEO first — a payment needing that signature is not
payable until it exists, and the two differ by days on exactly the high-value rows); **both expense
doctypes use `modified`, because neither has an approval date, an approver, or an approval step at
all.**

⚠️ **THAT MERGE IS FORBIDDEN ON THE APPROVED INBOX AND PERMITTED HERE, AND THE DIFFERENCE IS THE
WHOLE LICENCE.** `ledger_read.py` keeps `approved_on` and `updated_on` apart because a human reads
that column and a modification timestamp is not a sanction. `decided_on` is a MATCHING input nobody
reads as a label — **so every note built from it MUST name which date it used** (`_date_source`).
Without that, a reviewer cannot tell an approval from someone fixing a description, on the screen
where money is authorised.

⚠️ **M4 RUNS LAST, WHICH IS WHAT MAKES IT PURELY ADDITIVE** — it fires only where
`pick_from_several` previously returned None, so no M1/M2/M3 pick already in the database moves
because of it.

⚠️ **THE SINGLE-PROJECT FENCE HAD TO BECOME A BRANCH.** It used to `return None`, so a cross-project
set left the function outright and **no rule written below it could ever see one**. M4 is unfenced,
so it sits outside that branch — inside, it would have been silently reduced to the single-project
half of its own measurement.

⚠️ **A STACK MEMBER STILL REACHES M4.** M3's fence used to `return None`, short-circuiting it — but
declining M3 says only *"do not pick ARBITRARILY between interchangeable records"*, which is why M1
and M2 were always left on for stack members. M4 is evidence, so it belongs on the same side of that
line. Measured cost of the bug: two rows whose candidates were decided **seven days apart** were
handed to a person as though nothing distinguished them.

⚠️ **MEASURED HONESTLY, IT RESOLVES 2 OF 30 — not the 8 first projected.** Nearly every ambiguous row
is in a stack sharing one candidate pool, so the first row takes the nearest record and its siblings
find it gone. **A measurement that does not accumulate claims as the real pass does overstates this
by a factor of three**; two successive estimates (8, then 6) were wrong for exactly that reason. The
rest are batch approvals — identical dates, where the rule is silent by construction.

⚠️ **A BLANK PROJECT IS NOT A PROJECT.** If any candidate has no project the single-project fence
FAILS, so M2 and M3 stay out. Treating blanks as equal lets a missing value stand in for evidence,
which is the whole failure the fence exists to prevent.

⚠️ **M3 MUST BE OFF FOR A STACK MEMBER, AND THIS IS AN OWNER RULING, NOT A DETAIL.** An unbalanced
stack pairs NOTHING, not even partially; M3 applied per row does exactly that partial pairing — the
first six transfers each take a record and the seventh finds them all claimed. **Measured when it
shipped unfenced: 62 of 65 interchangeable picks landed on stack members and the leftovers screen
fell from 6 stacks to 3, because the pass had quietly consumed the difference.** The caller passes
`allow_interchangeable=False` for any row in a stack. **M1 and M2 stay ON for stack members**, and
that distinction IS the ruling: they act on evidence about one specific transfer; arbitrary-among-
interchangeable is the case the stack machinery owns.

⚠️ **CLAIM-AWARENESS IS WHAT MAKES M3 WORK.** Seven transfers against eight twin records only resolve
if each takes a DIFFERENT one, so the caller feeds back what it has already handed out. Without it
every twin row picks the same record and `_enforce_single_claim` releases all but one — turning the
best-covered rule into the worst.

### A record is claimed once (`claims.py`)

`sole_suggestion` asks a question about ONE row and answers it independently for every row, so **two
transfers can each correctly find the same single record**. Five records were in that state across 15
rows on the first real statement; **ten of the 807 confirms were doomed with `AlreadyPaidError`
before anybody pressed the button.**

⚠️ **THE VENDOR ROLLUP IS WHY THIS BECAME URGENT RATHER THAN MERELY WRONG.** The rival transfers are
usually to DIFFERENT beneficiaries — one record was suggested to four of them. A flat list sorted by
amount puts them near each other, so a person could notice. **A tree grouped by vendor puts them in
four separate branches and the conflict becomes invisible from every screen position.** The rollup
does not create the defect; it removes the last chance of seeing it.

- ⚠️ **`_resolve_stacks` already guarded this, and only for itself** — it reads a `claimed` set so the
  stack pass cannot take a record a 1:1 row holds. Nothing protected the per-row loop from itself.
- **`releasable` is the scope fence.** The pass READS across imports and WRITES only inside the batch
  being matched: clearing another import's pre-selection is not filling a blank, so it does not get
  the licence `_resolve_stacks` has. An unreleasable claim always wins.
- Contenders are ordered by `(added_on, row name)` — the name is unique, so no tie survives to be
  broken by query order, the same guarantee `pair_stack` relies on.

### ⚠️ `suggestion_rule`, `match_basis` and `auto_matched` answer THREE different questions

Blank used to mean both "no rule" **and** "no suggestion", and that ambiguity filed **112 arbitrary
stack pairings under "Only candidate"**.

| Field | Answers | Vocabulary |
|---|---|---|
| `suggestion_rule` | **how** was this one record chosen? | `sole` · `stack-pairing` · `project-in-remark` · `nearest-amount` · `interchangeable` |
| `match_basis` | **which tier** found the counterpart? | the tier ladder |
| `auto_matched` | Check, **stored** not derived, so Desk can filter on it | written in the SAME `set_value` as the pair at every site, so it cannot drift |

**Blank `suggestion_rule` now means only that there is no suggestion.** `RULE_SOLE` and
`RULE_STACK_PAIRING` live in `disambiguate.py` although it never produces them, because the FIELD
needs one vocabulary rather than one per writer.

---

## The invariants that break silently

0. **`_settleable_candidates` must read EVERY payment group, not `best_payment_group`.** This was
   the worst defect the feature has shipped, found on the first real 1,043-row statement
   (2026-08-10). `best_payment_group` is `payment_groups[0]`; taking only it collapsed N separate
   approved payments into ONE candidate, so `sole_suggestion` pre-selected an arbitrary record —
   breaking its own owner-locked "exactly one, or nothing" — and `_matched_note` announced *"One
   approved record at this amount"* when there were six. **Payment-vs-payment ambiguity, the common
   case on the main ledger, could not be represented at all**, which is why only 5 rows in 1,043
   ever read as ambiguous. Measured cost: 124 confirmations doomed before the button was pressed;
   58 of 117 rows claiming a sole record had several. ⚠️ **A fan-out group still counts ONCE** —
   its targets settle together, so there is nothing to choose between. ⚠️ **Every fixture built a
   single group, which is why a fully green suite said nothing.** `test_status._match_many` exists
   to build the N-separate-groups shape; use it for any new candidate test.

1. **Only `Approved` is ever matched.** `Requested` / `CEO Pending` → plain `Mismatched`. No status,
   no nudge, no approval deep link. This REVERSED an earlier goal (surfacing the 111 CEO-Pending
   payments); it was removed deliberately and must not be re-added.
   ⚠️ **The one exception is the ICICI cheque pass (#1485, ADR-0035), and it is the cheques service's,
   not the matcher's:** a bank line carrying a Payment cheque's number and amount pays every payment on
   that cheque whatever their step — approving Requested / CEO Pending ones and reviving Rejected ones
   first — because the bank has already cashed the cheque. Nothing else in the import reaches a payment
   that is not settleable.
2. **The already-Paid check is a SKIP, not a match** (Q14) — and it is the **only** route to
   `Mismatched`. Delete it and a hand-ticked payment reads `Mismatched` carrying the FOUND-NOTHING note, and the obvious next click
   books the same money twice.
   **Since #1256 a GATEWAY row's check also reaches Paid Project / Non Project Expenses**
   (`candidates.load_paid_expenses_by_reference`, built beside the payment pool in ONE place,
   `review._paid_duplicate_pools`, which every match run and `_related_records` read). Five
   rules, each shown RED against a reverted implementation:
   - **Paid only.** An `Approved` expense carrying the reference is a settle candidate, never a duplicate.
   - **Whole-string exact.** `upper(btrim(payment_ref))` must EQUAL the row's normalised bank
     reference; `610415565123 ICICI` does not match `610415565123`. No tokens, no date window — those
     belong to the ICICI contains-guard (#1252), and giving them to this exact guard would let a
     gateway row skip on a heuristic.
   - **No amount predicate in the query.** An amount-off hit must reach `status` to read `Mismatched`
     naming the expense; the ±₹5 window is applied there (listed in `amounts.py`).
   - **Gateway only.** `_related_records` hands expense links from THIS guard only to rows whose
     source has a settlement path — which is why its result is keyed by ROW NAME, not by reference.
     Since #1257 an ICICI row does not read this guard at all: its guard is the contains-guard, and
     its links are that guard's group. `test_review.TestTheExpenseGuardIsGatewayOnly` was KEPT, not
     inverted: its row is a DEPOSIT, which the contains-guard checks against inflows only.
   - **Payments first.** When a reference sits on a Paid payment AND a Paid expense, the pools are
     NOT summed up front: `status.pick_duplicate_group` tries the payment group, then the expense
     group, then both combined, and takes the first whose total agrees (else the payment group, for
     the note). The first cut summed them, which turned an exactly-agreeing payment skip into
     `Mismatched` — breaking "existing Paid-payment skip unchanged". Caught by the spec review.
3. **`Mismatched` is AMOUNTS ONLY, and only beyond the settle window.** The v2 `Reference mismatch`
   branch is deleted, not folded in. A reference is only ever *written into a blank*, never compared.
   ⚠️ This branch used **exact** equality until 2026-08-07, which made every hand-ticked payment
   carrying paise a "discrepancy" — 8 of 26 rows on a live statement, over gaps of 14 to 86 paise,
   each announced with a note suggesting TDS. `status.py` now imports `amounts.amounts_match`; that
   is its **one** permitted package import and the purity test was narrowed to say so.
   ⚠️ It reads the **settle** window (now ±₹5), not tier 1's ±₹1 — a duplicate guard asks the same
   question the write guard asks. Accepted consequence of the widening: a hand-ticked payment ₹4 off
   now reads `Skipped` rather than `Mismatched`.
4. **`for_update=True` must never carry `cache=True`.** Frappe skips the row lock on a cached read,
   which makes the concurrency guard decorative.
5. **Two payment hooks commit mid-save** — `update_parent_amount_paid` and the Approved→Paid
   notification cascade. Both are suppressed by `doc.flags.from_outflow_import` (set in exactly one
   place, read in exactly two). `amount_paid` is still recomputed, inside the same transaction. The
   test is not "is this side effect wanted" but **"does it commit"** — a commit inside the savepoint
   makes the rollback a silent no-op.
6. **Both amount windows live in ONE place** — see the residence manifest. ⚠️ **A fixture that pins a
   REFUSAL by amount must sit clearly OUTSIDE the settle window, never one step past its edge.** The
   edge has moved twice, and both times a `+1` / `+5` margin silently turned a refusal test into an
   acceptance test that still asserted a refusal (`test_expenses.py`, 2026-08-06 and 2026-08-07).
7. **`Outflow Row Match` records SETTLEMENTS ONLY.** A match run writes none. A suggestion stored
   there would take the `(transfer_id, target_doctype, target_name)` unique key before the settlement
   that needs it — failing the confirm on the happy path. The match run's suggestion therefore lives
   on **two read-only fields of the import row**, which go nowhere near that key. Do not "restore
   consistency" by moving them into the match table.
8. **The two expense doctypes are not twins.** `Project Expenses.amount` is a **Data** column of
   numeric strings; the non-project one is real **Currency**. `payment_by` exists only on the project
   side. `Non Project Expenses` has no vendor and no project column. Expense Type is **scoped** —
   switching ledger must clear the chosen type, because most types are available on one side only.

   ⚠️ **CORRECTED 2026-08-13: the two flags are NOT disjoint, and never were.** This line used to
   say they were. The schema has always allowed both, and the live master has always had
   counter-examples — `Travel Expenses (Bus)` and `Travel Expenses (Train)` carry `project = 1` AND
   `non_project = 1`. The real shape is 12 project-only, 25 non-project-only, 2 shared. It read as
   a constraint and was only ever a convention, which mattered the moment something needed a type
   usable on both sides: `Petty Cash`, the Cashbook import's fallback (ADR-0015), carries both
   deliberately. **Do not restore the stronger claim** — `settle._assert_type_scope` checks the
   flag for the side being written and is the only rule there is.
9. **Neither expense doctype has an approval date.** No field, no approver — only `Project Payments`
   records one (`approval_date` / `ceo_approval_date`). The search endpoint therefore returns
   `approved_on` for payments and `updated_on` (the modification timestamp) for expenses, under
   **separate keys**, and the screen labels them "approved" vs "updated". Merging them into one key
   would present a modification as an approval on two thirds of the list.
10. **`Outflow Import Row.remarks` must stay `Text`.** As `Data` it is `varchar(140)` and Frappe
    *throws* rather than truncating.
11. **A settle WRITES MONEY as of X1, and three things hold it safe.** The record takes the bank's
    amount whenever the two differ (`amounts.rewrite_amount`), both directions, all three ledgers.
    (a) **The ±₹5 guard still runs first** — the rewrite corrects what is written and never widens
    what may be written, so TDS is still unreachable. (b) **Every change is audited**, which is why
    the expense path had to move off `frappe.db.set_value` onto `doc.save()`: `set_value` skips the
    document lifecycle, so `track_changes` is inert for it and the rewrite would have left no record
    of who changed the figure or what it had been. (c) **The bank OVERPAYING rewrites too** — owner
    ruling, so this import can record spending slightly above an approval, and the Version log is
    the only thing that says so.
12. **That expense switch woke a third committer, and the suppression is narrow on purpose.**
    `project_cashflow_hold_update` is wired to `Project Payments` **and** `Project Expenses`
    `on_update`, and reaches a `frappe.db.commit()` in ONE branch — notifying the holder of a manual
    CEO Hold that has become releasable. `settle.py` sets `frappe.flags.outflow_import_settling`
    around its saves and that branch bails on it. ⚠️ **It guards the NOTIFY, not the RECOMPUTE:**
    `sync_cashflow_reason` never commits, so the gap still recalculates inside the import's
    transaction. A request-level flag rather than `doc.flags` because the commit sits in an inner
    helper that never sees the doc — restored in a `finally`, never blindly cleared. Two side notes:
    the payment path had been exposed to that same commit since V2 (X1 closes it, does not open it),
    and **settling an expense never moved the CEO-Hold gap at all before X1**, because `set_value`
    fires no hooks.
13. **A FAILED transfer is excluded from every figure the import summary reports** (owner ruling
    2026-08-10, "option B", chosen over dropping the row entirely). It is money the bank refused to
    move: counting it in `total_value` overstates the statement by exactly the amount that never
    left the account, and counting it in `total_rows` makes `decided_percent` a percentage of work
    that does not exist. ⚠️ **THE ROW IS STILL STAGED** — that is the whole of what option B chose
    over option A, and the evidence that the bank rejected a transfer survives on it. What was
    removed is its effect on the numbers, never its existence.
    - ⚠️ **"Failed" is ONE SQL predicate, `review._failed_transfer_sql`** (spec #1585 story 42), read by
      `_summary_groups`, `_settled_by_direction` and `_row_filters(failed=...)`. Not `SUCCESS` is failed,
      except a Cashbook refund (Refund to Wallet, Credit Adjustment) on `cashbook_refunds.REFUND_MOVED_STATUSES`:
      the wallet writes REFUNDED on a refund that happened, so an Unpaired wallet refund counts as Received (and is
      Settled once its Wallet refund expense is written, #1709), and a Paired one as Skipped. Never write `status_raw <> 'SUCCESS'` into a summary query again.
    - ⚠️ **AMENDED BY [ADR-0031](../../../docs/adr/0031-already-imported-lines-are-not-saved.md)
      (2026-10-01): "still staged" now means its FIRST sighting.** A line the system already holds
      with the **same bank status** -- from an earlier import or earlier in the same file -- is an
      **exact repeat** and is **not saved at all**; the batch counts it in `repeats_not_saved` (read-only
      Int, written once at staging by `upload._stage_batch`, never recomputed, because its rows do not
      exist). A FAILED line re-appearing FAILED is such a repeat. One plan decides it for the preview
      and the upload alike (`upload._plan_lines`, rule `duplicates.match_repeat`: exact if ANY earlier
      sighting has the same trimmed/upper-cased status). A repeat whose bank status **changed** (e.g.
      SUCCESS -> REVERSED) is still staged `Skipped` / System / *Already imported* (or *Repeated in
      same file*), its reason naming both statuses, and stays Unskip-locked. `total_rows` /
      `skipped_rows` / status stay derived from stored rows, so they exclude exact repeats. A file of
      nothing but exact repeats is refused. The D4 terminal-status filter and the ICICI widened
      identity are unchanged.
    - **Cashbook follows the same rule (#1355).** The pure `services/outflow_import/cashbook.plan_statement`
      leaves an exact repeat out of `plan.rows` BEFORE any skip test (so a top-up's copy goes too, not
      only a spend's) and counts it in `CashbookPlan.repeats_not_saved`. **The walk has ONE owner,
      `services/outflow_import/repeats.split_repeats`**, which `upload._plan_lines` calls too -- each
      caller passes its identity, its corpus of earlier sightings (Cashfree narrows by period,
      Cashbook does not) and its IN-FILE rule. ⚠️ **The in-file rule differs by source (#1358):** on
      Cashfree/ICICI every terminal line is FINAL (`repeats.terminal_line`); on Cashbook only a line
      the plan will CREATE is (`is_final_in_file` in `plan_statement`). #1355 had given Cashbook the
      terminal rule, so Txn X FAILED then Txn X SUCCESS skipped the SUCCESS line as a locked status
      change and the spend never became an expense. Since #1359 "final" decides only what can be the
      basis of a STATUS CHANGE: every line is a sighting for an IDENTICAL copy (see #1359 below), so a
      copy of an *already booked* line is now counted, not stored twice. `CashbookPlan.split` holds the
      `RepeatSplit` itself (no copied fields). A status-changed repeat is
      named ahead of "did not succeed" (else SUCCESS -> REVERSED would read as an unlocked Bank refused).
      `api/outflow_import/cashbook._assess` runs `assess_duplicates` over that plan for the preview
      (the Cashfree keys `duplicate_rows` / `new_rows` / `refused` / `warn` / `duplicate_message`) and
      the confirm, which **throws before `store_file`** on an all-repeats file -- Cashbook used to create
      an empty import. `_stage` writes only planned rows, `repeats_not_saved`, and gross / charges over
      the stored lines (`parser.stored_money`). The old sentences `SKIP_ALREADY_IMPORTED` / `SKIP_REPEATED_IN_FILE` are no
      longer written but stay defined: stored rows carry them and `skip_kind_backfill` reads them.
      Cashbook's lookup still searches every batch (no period), and "already booked" is unchanged.
    - **The batch's money follows its rows (#1354).** `gross_amount` / `charges_amount` are summed
      over the lines the plan SAVES, not the whole file, by ONE helper, `parser.stored_money` (#1358:
      the Cashfree/ICICI staging, the Cashbook staging and the cleanup patch all call it), keeping each
      total's own rule (`parser.gross_by_direction` = successful debits; `parser.charges_of` = every
      line). So an exact repeat's money is never counted in two imports, a status-changed repeat is in
      under its new status (REVERSED is not a successful debit, but its charges count), and
      `list_imports`' `successful_rows` + `gross_amount` stay on one population. The PREVIEW still
      reports the whole file (`ParseResult`'s figures) -- it says what the file contains. The upload
      result (`_summarize`) reads the batch. An upload with no repeats stores exactly the parser's
      figures, as before.
    - **Past imports were cleaned once (#1356, rule corrected by #1358):**
      `patches/v3_0/delete_stored_exact_repeats`. A stored row is deleted when it is `Skipped`
      *Already imported* / *Repeated in same file* AND the UPLOAD'S OWN WALK calls it an exact repeat:
      each import holding such a row is replayed in file order through `repeats.split_repeats` with the
      same full identity, the same earlier sightings (terminal rows in imports created BEFORE it; exact
      if ANY has its bank status -- `match_repeat`) and the same in-file rule (Cashbook: a line the plan
      created, i.e. anything but a System skip). ⚠️ **It no longer reads the Skipped popup's display
      lookups** (#1356 did: they compared against the EARLIEST sighting only and took the lowest-named
      in-file sibling, terminal or not, so SUCCESS in A then REVERSED in B, C, D kept all three and a
      QUEUED first line hid an exact copy). Those lookups are private to `skip_sources` again. Per
      import: the count is ADDED to `repeats_not_saved`, the rows are raw-deleted (no Deleted Document
      copy; their `Version` / `Comment` go with them), then counters/status go through
      `row_settlement.refresh_batch_rollup` and gross/charges are re-summed with `parser.stored_money`. An
      import left with NO rows is kept and marked `Completed` (the deriver's empty-import `Draft` reads
      as open work). ⚠️ **Two keeps that look like gaps are the safety:** every earlier sighting must
      sit in an import created BEFORE the row's own (so every deletion points strictly earlier and each
      transfer keeps one row), and a row an `Outflow Row Match` points at is never deleted. Dry run on
      the 2026-10-01 production copy (#1358 rule): **2,963 rows** across 85 imports (Cashfree 2,945,
      ICICI 4, Cashbook 14), **1 status-changed row kept** (the SUCCESS -> REVERSED transfer keeps only
      its first REVERSED row; #1356's rule kept 3 and deleted 2,961), 0 kept for either guard, no import
      left empty; a second run plans 0. `run_cleanup` still repeats plan + apply until a plan is empty.
      Over all 133 imports the pre-cleanup row re-sum reproduced the stored gross/charges exactly; 7
      touched imports end at gross 0, each holding only PENDING / QUEUED / FAILED lines afterwards.
      ⚠️ **The patch reads a BLANK stored direction as `Debit` on a source that cannot state money in**
      (`parser.source_can_carry_credit`): Cashbook staging never writes `direction` and
      `backfill_outflow_row_direction` is not wired in `patches.txt`, so production Cashbook rows can be
      blank, and `gross_by_direction` would otherwise re-sum such an import to 0. Safe because the parser
      leaves a Cashbook direction blank only on an amount-less line.
    - **An earlier import's row counts only on the FULL identity (#1358).**
      `candidates.prior_import_sightings(source=...)` stamps each stored row with its
      `duplicates.identity_wide_fields` under the asking source, and `find_prior_sightings` requires
      them equal. On ICICI the other leg of an SGST/CGST pair or a GL transfer (same id, amount, date)
      used to count as an earlier sighting -- since ADR-0031 that dropped a real line silently. The
      upload, the patch and the Skipped popup all ask it this way; Cashfree / Cashbook carry `()`.
    - **One plan per upload (#1358).** `upload_outflow_statement` plans once and hands the plan to
      both `_assess_statement` and `_stage_batch`: one earlier-sightings query and one overlap query
      per upload (pinned by `test_upload.TestOneUploadAsksOnce`).
    - **#1359 (ADR-0031 Amendment B) -- an identical in-flight line is an exact repeat too.**
      Before, only a terminal line was ever a sighting, so a QUEUED / PENDING / RECEIVED line (and a
      Cashbook REFUNDED one) was stored again by every overlapping upload, and a re-upload holding one
      was never refused. Now `PriorSighting.final` splits the two jobs a sighting does:
      * **exact repeat** -- ANY earlier line with the same identity and the same bank status, final or
        not, from an earlier import or earlier in this file (`duplicates.match_repeat`);
      * **status change** -- only against a FINAL line, exactly as before: a terminal stored row
        (Cashfree / ICICI / Cashbook), a terminal in-file line (Cashfree / ICICI), a created in-file
        line (Cashbook). A QUEUED line never blocks its SUCCESS and is never named as a status change (D4).
      `candidates.prior_import_sightings(in_flight=True)` returns the in-flight rows with `final=False`;
      the two upload plans and the cleanup patch ask for them, the Skipped popup (`skip_sources`) does
      not. ⚠️ **A line that is not final never makes a FINAL line a repeat** (`split_repeats`): on
      Cashbook a top-up and a spend can share an identity and a status, and the top-up must not swallow
      the spend. Cashbook SUCCESS -> REFUNDED is stored once (a status change); the next REFUNDED copy
      is counted. `RepeatSplit.repeated_in_file` counts the repeats of this file only, so the preview no
      longer calls them "already imported" (`assess_duplicates(repeated_in_file=)` says "repeated in
      this file"). Cashbook's status-change reason is now Cashfree's sentence word for word
      (`Already imported in batch X, bank status changed A → B.`).
    - **Past repeats of ANY kind were cleaned (#1359):** `patches/v3_0/delete_stored_exact_repeats_of_any_kind`
      = `run_cleanup(any_kind=True)` from the first patch's module (same replay, guards, count, raw
      delete, recompute). The old staging checked exclusion rules and Cashbook "not a spend" BEFORE
      "already imported", so repeats sat under *Cashfree wallet top-up*, *Cashbook internal movement* and
      so on, and in-flight copies under their own skip. Candidates: `Skipped`, `skip_origin = System`, no
      `duplicate_basis` claim, any kind. Dry run on the local restore of the 2026-10-01 backup (first
      patch already applied): **167 rows** across 23 imports -- ICICI 67 (Cashfree wallet top-up 57,
      Cashbook wallet top-up 4, Credit card auto-debit 3, Porter wallet top-up 3), Cashbook internal
      movement 58 (56 SUCCESS + 2 REFUNDED), Cashfree *Bank refused* 42 (29 QUEUED + 13 PENDING); 1
      status-changed row kept, 0 linked.
    - The split happens in the **aggregate**: `get_import_summary` groups by `(row_status, failed)`,
      because `Skipped` covers three different facts (failed at the bank, a duplicate, a payment
      hand-ticked Paid) and only the first leaves the figures.
    - ⚠️ **`StatusTally.failed` tallies are excluded from `by_status` TOO.** This used to
      be followed by "so `sum(by_status counts) == total_rows` still holds *in the aggregate*".
      **THAT INVARIANT IS RETIRED (owner ruling 2026-08-21) and must not be restored** — `Skipped`
      is now excluded from `total_rows` / `total_value` as well, via
      `status.SUMMARY_EXCLUDED_STATUSES`, so a status sits in `by_status` without counting toward
      the total by design. **What holds instead is `total_rows == open_rows + settled_rows`,
      exactly**, and `decided_rows` is now `settled_rows` alone rather than the sum over
      `TERMINAL_ROW_STATUSES`. The reason is measured, not aesthetic: 544 of 640 skipped rows on the
      live database are cross-batch duplicates already counted in an earlier statement, so a
      ₹2.85 crore "Total outflow" was mostly the same money counted twice. ⚠️
      **`TERMINAL_ROW_STATUSES` ITSELF IS UNTOUCHED AND MUST STAY SO** — `derive_batch_status`,
      `batch_is_open` and `review._FROZEN_ROW_STATUSES` all read it, so narrowing it to "fix" this
      would change which statements Re-run match touches. The exclusion is LOCAL to
      `derive_import_summary`. Pinned by
      `test_status.TestSkippedLeavesTheStatementTotals::test_TERMINAL_ROW_STATUSES_STILL_CONTAINS_SKIPPED`.
      ⚠️ **The Skipped chip and the failed footnote were deliberately NOT changed** (owner,
      same ruling), so the footnote still names only the failed rows as excluded. That is a known,
      accepted gap, not an oversight.
      **⚠️ THE SKIPPED CHIP NO LONGER RENDERS THAT FIGURE (owner, 2026-08-11).** `derive_import_summary`
      is UNCHANGED — `skipped_rows` is still 20 — but `summaryTiles` renders
      `skipped_rows + failed_rows`, because `row_status` is `Skipped` on all 47 and the chip is now a
      **door**: it opens the Skipped dialog, which holds 47. A chip reading 20 that opened a list of
      47 read as a bug however right both numbers were. The accepted cost is the one this bullet
      originally forbade — the four chips now sum to `total_rows + failed_rows` — and it is paid down
      by the split line beneath them (`N refused by the bank · N auto-skipped · N by hand`), which
      accounts for the chip exactly. **The failed footnote had to change with it:** it used to say
      "excluded from every figure above", which stopped being true the moment the chip counted them;
      it now names the MONEY figures only. Anything that reverts the chip must revert that sentence
      too, or the panel contradicts itself again in the other direction.
    - **`get_outflow_rows` takes `failed`** (tri-state: absent = both halves) so the two facts inside
      `Skipped` can be asked for separately. (The Skipped dialog's segment control that sent it was
      REPLACED on 2026-09-17 by Skip Type + direction tabs — see that section; the server param stays.) It binds `parser.BANK_SUCCESS_STATUS` rather than spelling `'SUCCESS'` a second time,
      and it lives in `_row_filters`, so a filtered view's tab counts move with it.
    - ⚠️ **`auto_skipped` excludes them on the same terms**, or `manually_skipped_rows`
      (`skipped_rows - auto_skipped`) subtracts rows its minuend no longer contains.
    - `status.py` stays ignorant of the bank's vocabulary. The single definition of "successful" is
      `parser.is_success_status` / `parser.BANK_SUCCESS_STATUS`, which the SQL **binds** rather than
      spelling `'SUCCESS'` a second time. `RawRow.is_success` calls the same function.
    - **`gross_amount` already excluded failed rows at parse time and always had** — do NOT subtract
      them again anywhere downstream, or the same money is deducted twice.
    - Reported only as `failed_rows` / `failed_value`, which the summary panel renders as a
      footnote. ⚠️ **If that line goes, option B silently becomes option A.**
14. **`get_confirmable_rows` returns THREE buckets, and the third exists because two screens
    disagreed.** The summary panel's button reads `confirmable_rows` from `get_import_summary`,
    which counts `Matched` rows carrying a `suggested_name` **without checking the name still
    resolves**; the dialog checks. A row whose suggested record was deleted since the match ran was
    therefore inside the button's count and silently absent from the dialog — live-observed as
    *"button 688, table 893"*, where both numbers were right and nothing on screen reconciled them.
    - `matched_rows = ready + stale + needs_you`; `confirmable_rows (the button) = ready + stale`.
    - `needs_you` = the matcher found SEVERAL records and deliberately picked none. `stale` = it
      picked one and that record is gone. **Different problems, different fixes** — folded together,
      the gap was unexplainable from the screen.
    - ⚠️ **The fix is NOT to make the two numbers equal.** They measure different things and should
      not be forced to agree; the fix is that the funnel is now stateable, and the dialog states it.
15. **The settled record takes the statement as its `payment_attachment`, into a BLANK ONLY** (owner
    ruling 2026-08-10). All three ledgers spell the field the same way; the write is
    `settle.apply_statement_attachment`, called **before** `doc.save()` so the attachment rides the
    same save, the same audit Version and the same savepoint as the settlement — a write afterwards
    could survive a rolled-back settle.
    - ⚠️ **Blank-only is the same rule the `utr` write follows** (Q5b), for the same reason:
      `payment_attachment` is where an accountant puts the proof of THIS payment. Replacing that
      with a thousand-row statement swaps specific evidence for general evidence on a field nobody
      asked us to touch. A record that already has a proof keeps it.
    - ⚠️ **Copying the URL copies a link, not a permission.** The statement is `is_private=1` and
      attached to the *import batch*; Frappe authorises a private file through the document it is
      attached to. `row_settlement.link_statement_file_to_target` creates the second `File` row that
      makes it openable from the payment or expense.

16. **The browse ranking must never reach anything that SETTLES** (N1). `similarity.py` orders a list
    a person reads and then confirms; `matcher`, `disambiguate` and `status` decide what moves money.
    The weights in `SimilarityPolicy` exist **precisely to be tuned** against reviewer feedback — so
    if the two were connected, a tweak made because a list *felt* wrongly ordered would change which
    transfers settle unattended, and nothing would report it. Pinned **both ways** by
    `test_similarity.TestThePolicyIsSeparateFromTheMatchers`: `similarity` imports none of them, and
    none of them mentions `similarity`.
    - ⚠️ **The same reasoning forbids reusing `matcher.VendorScoringPolicy`.** The numbers are
      deliberately similar — they came from the same vendor master and it would be perverse to
      disagree with them for no reason — but sharing the dataclass would retune the matcher every
      time the browse list is retuned, which is the connection this invariant exists to prevent.
    - ⚠️ **Sharing the TOKENISER is not sharing a POLICY.** `project_match.comparable_tokens` is
      public and read by both, on purpose: "which words count" must have ONE owner or the ranked list
      quietly stops agreeing with the matcher about what a word even is. The WEIGHTS are what stay
      apart.
    - ⚠️ **That `File` insert runs AFTER the commit and outside the savepoint, and must never
      raise.** A `File` insert wakes the cloud-attachment hook, which commits inside the request —
      inside the caller's savepoint that would make the per-row rollback a silent no-op. And by the
      time it runs the money is already written, so failing the request would report a successful
      settlement as an error and invite a retry against a record that is already Paid. It logs and
      swallows; the degraded outcome is "the attachment may 403", which is far smaller.
    - A newly created expense always takes it — a record born from a statement should carry it.
17. **A create form shows the reference the server WRITES, and nothing else may supply it**
    (2026-10-15). The dialog's "Payment reference" reads the row's `settlement_reference`, which both
    read endpoints compute with `settlement_reference_of_row` — the writers' own function, so an ICICI
    row staged before #1259 (column still short) shows the narration it will actually store. Reading
    `bank_reference_no` or `referenceValue` there put a value on screen the record would never carry.
    `referenceValue` stays the table's cell (search, sort, export key on it). ⚠️ The value is computed
    on READ for the screen only; the matcher and every guard still never read `settlement_reference`.
    - ⚠️ **A default description is applied AFTER the rule that reads the typed one.** A blank
      Non-Project Inflow description is filled by the server, but `inflow_type_problem` judges the
      TYPED value first; defaulting first would let generated text satisfy *Others*.
    - ⚠️ **A typed comment is stored WITH the import note, never instead of it**, and the composed
      text must fit the 140-character `comment` field: `create_expense` refuses an over-long one
      before writing. The screen's cap is joined to the server's text by `commentCapParity.test.ts`.
18. **A cheque payment is Paid only when its cheque clears** (#1552, ADR-0035 Amendment B). The import's hand
    settle and the payments screen's fulfil refuse every Cheque-mode payment, Old-type cheques' included
    (`cheques/decide.pay_alone_problem`). Under them, the payment's own `validate` refuses a move into Paid
    unless the save carries `payment_rules.CLEARING_FLAG` naming a cheque that lists it (set only by
    `cheques/status._pay`, the cheque pass), and any move out of Paid (`payment_mode.validate_paid_by_clear`).
    A Cheque-mode payment no cheque lists is refused at save unless Rejected or Paid, and inserted only by
    Request Payment (`CHEQUE_FOLLOWS_FLAG`, `payment_mode.validate_on_a_cheque`). Unreconcile refuses a Paid
    cheque payment up front in its verdict ("Paid by cheque", `unreconcile.leg_verdict`), so one paid by hand
    before #1552 is never offered as revertible. ⚠️ A new settle path that skips `pay_alone_problem` still
    fails at the save, with the save's message: ask the service first.
19. **An Internal Transfer line is final, holds at most one record, and its record is never edited** (spec #1619,
    ADR-0044). A line the rules or a person decide is the company's own move gets `row_status` Internal Transfer
    and one `Internal Transfer` record (unique `import_row`), inserted only by
    `api/outflow_import/internal_transfers.record_for_line`. A status-changed repeat of a move already recorded is
    an Internal Transfer line with no record of its own (`upload._stage_batch`, `recorded_line_of_move`): the move
    is recorded once. The record's `validate` refuses every save after insert. The two changes are
    `internal_transfers.fill_zero_records`, which gives a ₹0 Cashbook record its amount from a re-uploaded SUCCESS
    line, and `rectify_transfer.move_to_internal_transfer`, which writes `proof` in the transaction that inserts the
    record; both by a raw `set_value`, and no stored figure is built from either, so nothing needs a recompute. A
    Settled line becomes one only through Move (Rectify) to Internal Transfer (#1762): the expense the import created
    is deleted, its Files (the latest bill's as `proof`) go to the record first, and Mark as Internal Transfer still
    refuses a Settled line. Only Send back to Mismatched deletes a record, and it moves the record's Files to the
    line first, so a proof is never lost. The status is terminal: the match run, Skip, Unskip, Unreconcile,
    Allocate, Create and Link all refuse such a line, and it is in no expense, inflow, payment or open-work figure
    (Still open, Total Unreconciled Outflow). Gross Outflow and Gross Inflow still include it. ⚠️ **A Cashbook move
    is never sent back** (`Bank → VA`, `VA → Wallet`, `Wallet → VA`, `internal_transfers.CASHBOOK_INTERNAL_KINDS`;
    owner 2026-11-10). Its Type alone names both ends, so one rule covers all three. For the two top-ups
    (`Bank → VA`, `VA → Wallet`) the money is in the Credit column, which the line does not keep: sent back and
    marked again, such a line came back from the wrong ends with ₹0. `internal_transfer_rules.send_back_refusal`
    refuses it in words, and the row's `can_send_back` hides the button. A Cashbook line staged before the Type was
    stored is read by its Txn Id (`internal_transfers.cashbook_line_kind`: `VALOAD-`, `BUSINESS_USER-`, `C2B-`), as
    the patch placed it.

---

## The screen

**ONE screen (X3 + X4), and the shape reversed there.** Until X3 a SHEET was a place: a list of
imports → open one → see its rows, which existed only inside it. Now the **transactions** are the
thing — one master table across every import at `/bulk-import-outflow` — and an import is an
*attribute* of a row: a column, a filter, and the subject of the summary panel above.

- **The table is SERVER-paged, filtered, sorted and searched** (`review.get_outflow_rows`). The
  client filter engine (`matchesQuery` / `passesFilters` / `visibleRows` / `facetValues`) was
  **deleted, not bypassed** — two engines answering "which rows match" disagree the day one is
  edited. What survives in the pure model is `serverQuery`, which owns the *meaning* of a filter;
  SQL owns the *application*. `rowsForTab` / `tabCounts` went too: the tab numbers now come from
  the endpoint, computed **under the current filters**, so a search matching four rows can never
  show "Settled 812" beside it.
- **The per-column funnels survived the move**, and keeping them was deliberate — dropping them
  would have been a silent capability cut in a refactor. Their distinct values come from
  `get_outflow_facet_values` over the whole filtered table, fetched lazily on first open. ⚠️ That
  endpoint deliberately does **not** apply the funnel's own selection: a funnel that filtered its
  own options would collapse to whatever is ticked and offer no way back.
- **Typing and loading never rebuild the table** (2026-10-29). Before this, every keystroke in a
  column funnel blanked the summary card, swapped the table for "Nothing here." and closed the open
  funnel after one letter. Four rules hold it, and each breaks silently:
  - ⚠️ **`OutflowRowsTable` always renders its `<table>` and header.** Loading (skeleton rows, the
    `loading` prop) and empty (one `colSpan` row) live INSIDE `<tbody>`. An early `return` of another
    element for "no rows" unmounts the header, and the funnels live in it.
  - ⚠️ **The column funnels are debounced 300 ms like the search box; Period, Source and the pinned
    import are NOT.** `useOutflowRows` debounces `ownFilters` only and re-applies the scope with
    `withScope`. Debouncing the whole `filters` object left the Period control and the figures under it
    describing different windows for 300 ms.
  - **`get_outflow_rows` and `get_outflow_summary` pass `keepPreviousData: true`.** Each query is a new
    SWR key, so without it the rows, total, tab counts and summary drop to empty while loading.
    `isLoading` still drives the skeleton and the spinner; a key already seen loads with no skeleton.
  - **Two empty messages.** "Nothing here for the current search or filters." when there is search
    text or any filter is set (the same `isFilterSet` that lights a funnel), otherwise "Nothing here."
  - ⚠️ **A failed rows request shows "Couldn't load transactions." with Retry, never the rows.**
    With `keepPreviousData` the rows a failed query still holds are the PREVIOUS query's answer, so
    drawing them presents another search's rows as this one's result. `useOutflowRows().failed`
    (`error && !isLoading`) drives the row and hides the pager; `errorRetryCount: 2` caps the SDK's
    otherwise endless retries, which redrew the skeleton every few seconds.
  The Skipped dialog shares the table but passes neither `loading` nor `failed`, so it keeps its own
  spinner and wording, and on a failed request it still shows the previous rows.
- **Default scope is the work, not the archive** (owner ruling) — a worklist first. Since the retab
  that default is `not_matched`, **narrower than the old `open`**, which also held `Matched`. Since
  #1264 it is **`not_matched_outflow`** (tab *Not Matched – Outflow*).
- **`/bulk-import-outflow/:id` is KEPT** and renders the same page pre-scoped to that import, so
  every pre-X3 link still resolves. `/new` is gone; uploading is a dialog.
- **Six tabs, split by TRANSACTION DIRECTION** (#1264, ADR-0016 Amendment A; replacing the owner's
  2026-08-10 All / Not-Matched / Matched & Settled strip, to which `Partly Allocated` was later
  added, ADR-0020 D5) — plus the per-row decision dialog, unchanged.

  | Tab | Scope | Holds |
  |---|---|---|
  | All | `all` | everything **except Skipped**, both directions |
  | Not Matched – Outflow | `not_matched_outflow` | `Pending match run` · `Mismatched` · `Error`, debit or blank |
  | Not Matched – Inflow | `not_matched_inflow` | `Pending match run` · `Mismatched` · `Error`, credit |
  | Partly Allocated – Outflow | `partly_outflow` | `Partially Allocated`, debit or blank |
  | Matched / Settled – Outflow | `matched_outflow` | `Matched` · `Settled`, debit or blank |
  | Settled – Inflow | `settled_inflow` | `Matched` · `Settled`, credit |

  - **Order (owner, 2026-09-14): each Inflow tab sits directly after its Outflow twin**; Partly
    Allocated has no twin and sits between the pairs.
  - ⚠️ **THE `Direction` COLUMN IS GONE (owner, 2026-09-14, reversing D12 below).** The tabs split by
    direction and the **Amount cell is coloured — red outflow, green inflow** (`amountToneClass`, built
    on `isCreditRow`, so a blank direction is red exactly as it files under Outflow). That colour is now
    the only per-row direction marker. The client dropped `direction` from `SERVER_FACET_COLUMNS` with
    the column; the server's `_FACET_COLUMNS["direction"]` stays (the tab scopes read it). **The CSV
    keeps `Direction` as an export-only column** (`outflowExport.EXPORT_ONLY_COLUMNS`) — a file has no
    colour and no tabs, and its amounts are all positive.

  - **Direction is `status.is_received_direction`, and only that** — trimmed `Credit` is inflow,
    everything else (blank included) is outflow, so the five direction tabs PARTITION `all`. In SQL it
    is `review._DIRECTION_CLASS_SQL`, the SAME expression the Direction funnel filters on; the scope
    clause and the tab counts both read it. Never spell the rule a third time.
  - **Tab counts come from ONE query grouped by status AND direction** (`_tab_counts`). It also
    returns `direction_status_counts` (`outflow` / `inflow`, zero-filled). ⚠️ The *Matched / Settled –
    Outflow* chips read the **outflow** half — the raw `status_counts` also hold settled credits and
    would outgrow the tab. *Settled – Inflow* shows the **settled count only** (a credit never becomes
    `Matched`), while its scope still holds both statuses so a stray `Matched` credit is not lost.
  - **The Inflow tabs hide when the chosen source can never carry a credit** (Cashfree, Cashbook).
    `get_outflow_rows().can_carry_credit` answers from `parser.source_can_carry_credit`, which reads
    each source's OWN column map (does any `direction` marker write `Credit`?) — no list of source
    names anywhere. No source chosen = every source = `true`; a pinned import answers from its own
    batch's source (a legacy blank source = `true`). ⚠️ Client-side (`inflowTabsVisible`),
    an unanswered page shows the tabs, and **a tab holding rows is never hidden** whatever the answer.
    An open Inflow tab that hides moves to its Outflow twin (`reachableTab`).
  - ⚠️ **Old scope ids are aliases** (`review._LEGACY_SCOPES`): `not_matched` / `partly` / `matched`
    resolve to their `_outflow` variant, so a stale client sees the outflow half, never an empty table.
    An unknown id still falls back to `all`. The client does the same for a tab id carried on a history
    entry (`tabFromCarried`). `tab_counts` carries only the new keys.
  - Post-import tab (`outflowTableModel.postImportTab`): Cashbook → *Matched / Settled – Outflow*;
    every other source stays where the reader was.
  - An export names its direction: `inflow-transfers-…` for the two Inflow scopes (`exportFileBase`).

  ⚠️ **EVERY TAB IS SCOPED BY THE PERIOD SINCE P1**, and so is the Skipped dialog — the
  period is the `added_on` column's filter, and `_row_filters` applies it to every one of these
  reads. `tab_counts` therefore describes the period, exactly as it already described the search.

  ⚠️ **`Skipped` HAS NO TAB, AND IS EXCLUDED FROM `all` TOO.** "All" means everything a person might
  still act on, not every row. Skipped rows are bookkeeping — a failed transfer, a duplicate, a
  payment already ticked Paid by hand — and **the import summary panel's auto/manual split line is
  now the ONLY place they are reported.** Delete that line and a skipped transfer becomes invisible
  rather than merely out of the way. Pinned by `test_no_scope_will_show_a_skipped_row`.

  ⚠️ **`all` CARRIES A REAL WHERE CLAUSE NOW.** It used to fall through to "no clause", correct when
  it meant every row. `_scope_clause`'s unknown-scope fallback had to change with it — it falls back
  to **`all`**, not to no-clause, or a typo'd scope leaks skipped rows into the one view nobody
  would think to check.

  ⚠️ **`Matched` AND `Settled` SHARE A TAB, pairing an OPEN status with a TERMINAL one.** That is
  the reviewer's grouping ("this transfer has a record"), not the vocabulary's, and it has a
  consequence: **row selection is PER ROW, not per tab.** The old table took one `selectable`
  boolean because the tabs partitioned open from terminal; they no longer do, so the page passes
  `selectableRowNames` (derived from `OPEN_ROW_STATUSES`) and select-all acts only on those. The
  checkbox `<td>` still renders — empty — for an unselectable row, or every later cell in that row
  shifts one column left.

  `tab_counts` is keyed by SCOPE name, and every count is derived from `_SCOPE_STATUSES` rather than
  a second hand-written list — a count that disagrees with what its tab shows is worse than none.
- ⚠️ **THE SUMMARY PANEL SUMMARISES A PERIOD, NOT ONE IMPORT — owner ruling 2026-08-12 (slice P1),
  REVERSING the 2026-08-10 position recorded here.** That entry read: *"the summary panel above
  summarises ONE import while the table spans all of them. That is the design: 'how did that
  statement go?' and 'what do I still owe a decision on?' are different questions."* The owner took
  the other side. A **period control** above the panel now scopes the summary **and** the three
  tabs, and the import picker is gone.
  - **The two now describe ONE population, which is what let the ruling be revised rather than
    merely overridden.** The 2026-08-10 objection had two halves. The first was a POPULATION
    mismatch — *"a panel describing ONE import silently rewrote the filters of a table spanning ALL
    of them"* — and that dissolves when there is only one population. **The second half STANDS and
    is deliberately kept: a click must never MOVE THE TAB.** The status figures still REPORT,
    `SummaryTile.statuses` and `tabForStatus` stay deleted, and changing the period does not change
    which tab is open.
  - **Every sibling read takes the same filter set and builds it with the same `_row_filters`:**
    `get_outflow_summary`, `get_outflow_rows`, `get_confirmable_rows`, `match_period` and the facet
    values. The frontend passes ONE object (`useOutflowRows().filterQuery`, derived by stripping
    scope/sort/paging off the query the table just sent), so a panel figure and a tab count cannot
    be computed under different filters. **The scope (the tab) is excluded from all of them** — it
    partitions the population rather than narrowing it, the same rule `_tab_counts` follows.
  - **`derive_import_summary` needed NO change.** It folds a stream of `StatusTally` and has never
    known what a batch is, so widening from one import to a period was a WHERE-clause change only.
    **`get_import_summary(batch)` survives as a thin wrapper** over `get_outflow_summary(batch=X)`
    plus the statement's metadata — kept because `test_review` reads it and because it is the
    regression pin: `batch=X` and nothing else IS the pre-P1 clause, so the two can never drift
    (`test_one_batch_reproduces_the_old_endpoint_EXACTLY`).
  - ⚠️ **A ROW WITH NO `added_on` SURVIVES EVERY PERIOD, and the `IS NULL` in `_row_filters` is the
    whole point of those two clauses.** The bank's date column is free text and does not always
    parse — the parser stores NULL rather than guessing, and the fixture carries a literal
    `not-a-date` for the case. Under a plain `>=` / `<` bound such a row matches NO window, so once
    the period became the screen's SCOPE it would have vanished from the summary, every tab and
    the Skipped dialog simultaneously, **with no filter on screen able to bring it back**. The
    transfer still moved money and still needs settling. Found by a test, not by the screen.
  - ⚠️ **RE-MATCHING REACHES FURTHER THAN THE PERIOD, AND THE SCREEN SAYS SO.** `match_period`
    resolves which batches the filters touch and **loops `match_batch` per batch** — the matching
    unit stays a whole statement, because its four global passes reason over a batch at once and a
    partial picture would break claims and stacks. So a statement straddling the window is
    re-matched **in full**. `get_outflow_summary().imports` carries each batch's `row_count` (in
    scope) beside `total_rows` (in the batch) so `rematchWarning` can state the overspill *before*
    the click. Do not "fix" this by narrowing the match; keep the warning honest.
    - ⚠️ **`match_period` SORTS ITS OWN BATCH LIST, AND THE COUPLING IT REPLACED ALMOST SHIPPED A
      SILENT DEFECT (CF/S3).** It used to call `_imports_in_scope` and `.reverse()` the result to
      get oldest-first — borrowing its meaning from a PICKER'S sort order. That order decides where
      a **contested record lands**: a record two imports both match goes to the earlier transfer
      under `resolve_claims`' `(added_on, row name)` ordering, so the batch matched first places the
      claim. When CF/S3 re-ordered that reader by `period_to` — a presentation change, asked for as
      one — matching order would have changed with it, and **nothing would have failed anywhere.**
      The rule now lives in `_match_order`, in full, separately tested. A batch with no
      `uploaded_at` still sorts first (`DESC NULLS LAST` reversed is `ASC NULLS FIRST`); the unique
      name breaks ties so query order never decides.
    - ⚠️ **THE COUNT CAME OFF THE BUTTON AND THE FILENAME LIST WENT BEHIND AN ICON, IN THE SAME
      CHANGE (CF/S4 + CF/S5), SO THE CAPTION IS NOW LOAD-BEARING.** Two things used to state this
      action's reach. Both are gone, and `rematchReachLabel` ("Re-run reaches 3 open imports.")
      is the ONLY pre-click statement of scope left on the screen. It counts **open** imports, since
      `match_period` skips the finished ones — naming statements the button will not touch is the
      same class of lie as "button 688, table 893", pointing the other way. If this line goes, the
      overspill becomes something a reviewer discovers afterwards.
  - ⚠️ **"Confirm all matched" REFUSES a set too large to review rather than truncating it**
    (`_MAX_CONFIRMABLE`, 2000). The dialog is a SAFETY CONTROL that states what the button will
    write, including how many approved amounts it will REWRITE; a silent `LIMIT` would show a list
    shorter than the count on the button that opened it, over a set nobody chose, with the missing
    rows sharing no property anything on screen could name. The refusal names the number and says to
    narrow. Sized so any single real statement always fits, so narrowing to one import is always a
    way through.
  - ⚠️ **THE IMPORT SELECTOR IS BACK, DEMOTED (owner ruling 2026-08-12, same day).** A top-level
    `Import` control sits LEFT of the period. **Empty is the default and means "every import"** —
    the period-scoped screen above. Selecting a statement switches the whole screen to **that
    statement's own summary**, which is the pre-P1 view, now available on demand instead of being
    the only mode. System-wide by default; one statement when asked.
    - ⚠️ **SELECTING AN IMPORT IGNORES THE PERIOD — it does not AND with it (owner ruling).** "That
      sheet's summary" means the WHOLE statement. `useOutflowRows` withholds the period whenever a
      batch is pinned, which is the same rule that fixed the deep link (below) — one rule, not two.
    - ⚠️ **THE PERIOD CONTROL IS DISABLED, NOT HIDDEN, while an import is selected**, reading
      `Not applied · whole statement`. A control that VANISHES leaves the reader unable to tell "no
      period applies" from "a period applies and I cannot see it" — and the second is a defect this
      screen actually shipped (below). It must also not keep NAMING a window while greyed: showing
      "Last 30 days" disabled reads as "applied, just not editable", the opposite of the truth.
    - **`/bulk-import-outflow/:id` IS the selection** — the route param is the only copy of it, so
      the two can never contradict each other. Picking a statement navigates there; picking "All
      imports" navigates back to the bare path. Every pre-P1 bookmark resolves AND now has a way out
      of itself, which the old deep-linked mode did not. Switching remounts the page (two route
      entries), which is correct: different rows, so the ticked selection and un-confirmed decisions
      should reset. The period survives, because it lives in a module-level store.
    - `get_outflow_summary` returns the statement's metadata under `import` **only when a batch is
      selected** — absent across a period, because several statements have no single filename,
      uploader or declared period and inventing one captions the panel with the wrong statement.
      That moved INTO the period-scoped read so `get_import_summary` could become a **pure
      delegate**: one query answering "how did that statement go", never two that could drift.
  - ⚠️ **THE DEEP LINK SHIPPED SILENTLY FILTERED, AND IT IS THE REASON FOR THE RULES ABOVE.** Found
    in the browser walk, not by a test: `/bulk-import-outflow/OFI-26-00289` reported **274 transfers
    out of 1,043**, because a period left in the store by an earlier visit was still applied while
    the control was hidden. Every number wrong, everything looking right, and nothing on screen able
    to reveal or clear it. An invisible filter is the worst kind.
  - ⚠️ **A FRESH IMPORT NO LONGER MOVES THE PERIOD — IT PINS THE IMPORT SELECTOR INSTEAD**
    (owner ruling 2026-08-21, REVERSING the P1 behaviour recorded here). That entry read: *"a fresh
    import moves the screen to the statement's own declared period"*, on the reasoning that a
    statement uploaded weeks late lands outside `last 30 days`, so the page would refresh to a
    summary that does not mention it and a table that does not list it — **which reads as a failed
    upload**. That reasoning still stands and is what makes "do nothing" the wrong answer.
    - What replaced it: the page remembers the imported batch and PINS it through the existing
      `handleSelectImport`. **A pinned import IGNORES the period entirely** (the 2026-08-12 ruling
      above), so the whole statement is in view AND the reviewer's own period survives untouched in
      its store. One rule doing two jobs, rather than a second rule.
    - ⚠️ **IT FIRES ON THE DIALOG'S open → closed TRANSITION, NEVER IN `onImported`.** Pinning
      navigates to `/bulk-import-outflow/<id>`, which REMOUNTS the page. Cashbook closes its dialog
      immediately after import, but **Cashfree keeps it open through step 4** (CF/S7) — pinning at
      import time would unmount the wizard mid-flow. One transition covers both.
    - `setSources([])` and the Cashbook `setTab("matched")` are UNCHANGED and both still correct —
      clearing the source can only ever widen what is in view, and a pinned Cashbook import is 100%
      `Settled`, so the default worklist tab would otherwise be empty.
- **The import dialog runs the match itself** — there is no case where somebody imports a statement
  and does not want it matched. A manual **Re-run match** stays on the summary, because re-running is
  normal (payments get hand-ticked all day). ⚠️ If the upload succeeds and the match then fails, that
  is reported as a MATCH failure — the rows *are* staged, and saying "upload failed" would send
  someone to re-import a statement that is already in.
  - ⚠️ **IT NO LONGER CLOSES WHEN THE MATCH FINISHES (CF/S7).** It is a **4-step wizard** — Upload →
    Check → Import & match → **Confirm** — and the owner's ruling was that one dialog must not close
    so another can open. Cashbook keeps its own 3 steps (Upload → Review plan → Create); two step
    lists, because the jobs are opposite and a shared list would need a step meaning nothing on one
    side. The step is **DERIVED** from what the server has done (`importWizard.currentStepIndex`),
    never held as a separate pointer that could describe something that did not happen.
  - ⚠️ **STEP 4 IS DELIBERATELY UNFILTERED — every confirmable transfer, any import, any period**
    (owner ruling). The reason to press Re-run after an upload is that a payment approved yesterday
    belongs to an OLDER statement. A confirmable row is `Matched` **with a stored suggestion**, which
    only exists inside an open batch, so "no filters" already IS the open-import set with no new
    server concept. Two costs, accepted and designed for: an old unconfirmed statement appears there,
    and `_MAX_CONFIRMABLE` (2,000) is reachable — the panel renders that refusal and sends the
    reviewer to the summary, where the narrowing controls are.
  - ⚠️ **A FAILED MATCH STAYS ON STEP 3.** Advancing would show an honestly empty confirm list for
    entirely the wrong reason: *"nothing matched"* and *"the match never ran"* are different
    sentences and only the second has a Re-run as its answer. The footer's Re-run is the fix and
    there is deliberately no second copy in the body.
  - **Back is possible between steps 1 and 2 only**, and the boundary is *has anything been written*
    (`canStepBack`). From step 3 the rows are staged and "back" would offer a re-upload the
    duplicate guard will refuse. **Finish later** is always available once they are — the step says
    plainly that the transfers are already in.
  - The dialog refuses to close while anything is writing, including the settle loop inside step 4:
    that is the panel's own state, reported up through `onRunningChange`, because only a host knows
    what its dismiss is.
- **`ConfirmMatchedPanel` is the confirm tree; `ConfirmAllMatchedDialog` is a thin shell over it**
  (CF/S6). The summary button and wizard step 4 render ONE implementation — two copies of a tree
  that decides what a click WRITES (including how many approved amounts it rewrites) would be free
  to disagree about exactly that. ⚠️ **This is NOT the extraction the Cashbook slice rejected**: that
  one tried to share the tri-state TREE with `CashbookReviewTree`, and that finding stands. This
  moved the whole panel out of its `<Dialog>` shell, intact, sharing nothing with that file.
- **The History dialog lists every statement, by source tab and Statement month** (owner ruling
  2026-10-14, replacing CF/S4's "last 10, hard stop"), behind a clock icon beside *Import statement*;
  it replaced the filename list at the foot of the summary card. One tab per source (Cashfree,
  Cashbook, ICICI Bank Statement — no "All" tab), each with a count; a month selector (arrows + a
  dropdown back to `earliest_import_month`, never a future month); a search over filename, uploader
  and period (`matchesEveryToken`, shared with the picker). It opens on the pinned statement's tab and
  END month, otherwise on the screen's single Source and the current month, and remembers nothing
  between openings. ⚠️ **The tabs never write back to the screen's Source.** ⚠️ **The month is a
  Statement month (GLOSSARY), not the screen's Period**: a statement is listed under every month its
  declared period overlaps (blank period → upload date → `creation`), so the CF/S4 objection to
  filtering files by the Period — that it makes the period column half-true — does not apply. Still
  fed by `list_imports`, called with `month`, which lifts the 60-row cap; the picker never passes
  `month` and keeps its cap. Why the cap went: 186 statements on the site against 60, 76 Cashfree in
  one month, so an older statement was reachable from neither surface. ⚠️ Its count is
  `successful_rows`, never `total_rows`, because it sits beside `gross_amount` — which has excluded
  bank-refused transfers since parse time. Two figures describing different populations on one line
  is the Skipped-chip defect in a smaller frame.
- **The summary card is two rows, and Reset is the scope's own clear** (owner ruling 2026-10-14).
  Row 1 is the scope at full width — Source, Import (stretches), Period, then **Reset**; row 2 is
  *Re-run match* and *Confirm N matched*, right-aligned. Reset appears only while Source, Import or
  Period is off its default (`summaryScopeIsDefault`) and puts all three back. ⚠️ **It is named
  Reset, not "Clear filters", and it touches no column funnel** — the table's *Clear filters (N)*
  clears the funnels and deliberately leaves Source and Period alone (`activeFilterCount`); the two
  buttons are halves, not duplicates. ⚠️ `handleResetScope` leaves a pinned statement FIRST, then
  clears the stores, so "all time" is written onto the URL the reader lands on.
- **The `Reference` column is no longer "Reference (UTR)"** (CF/S1). It falls back to the wallet's
  `transfer_id`, so a Cashbook row stops rendering blank while the expense it created carries a
  reference. Shown as the **last 12 characters** when longer — ⚠️ **display only**: the stored
  `payment_ref` keeps its full value (a truncated one is the blank-reference defect wearing a value),
  and the shortening must never reach `column.get`, which feeds sort, funnels and facet values.
- **The `Import` column is HIDDEN by default, not deleted** (CF/S1). In this table a filter IS a
  column header, so deleting it would have taken the Import facet with it — a request about screen
  width silently cutting the ability to filter by statement.
- **The `Ledger` column is VISIBLE by default, and the asymmetry with its two hidden neighbours is
  deliberate** (2026-08-21). It shows which of the three ledgers a row settled against, sits between
  `Status` and `Outcome` because it qualifies the status ("Settled, against what"), and is blank on
  an unsettled row.
  - Its value is DERIVED at read time through `ledgers.SETTLED_LEDGER_SQL`, not stored — unlike
    `settlement_origin`, which is denormalised onto the row.
  - ⚠️ **IT IS DELIBERATELY NOT SORTABLE.** It is absent from `_SORTABLE_COLUMNS` server-side and
    from `SERVER_SORT_COLUMNS` client-side, which is what withholds the header's sort affordance —
    `HeaderCell` renders a plain `<span>` for a column outside that list, and `serverQuery`
    independently falls back to `added_on`, so even a forced sort state cannot reach the server.
    Sorting a per-row correlated probe over the whole filtered table is the cost; blank on most rows
    is the reason it would buy little. Adding it needs a measurement, not symmetry.
  - ⚠️ **REGISTERING THE FACET TAKES THREE LISTS, NOT ONE**: the server's `_FACET_COLUMNS`, the
    server's SELECT list, and the client's `SERVER_FACET_COLUMNS`. `settlement_origin` shipped with
    only the first and rendered an em dash on 849 settled rows; a column added to only the third
    registers a tick box whose row set never moves. All three or none.
  - Empty on the Not-Matched tab is HONEST — nothing in that scope has settled — and the Columns
    menu removes it in one click. ⚠️ Per-tab hiding through `useOutflowRows`'s `alsoHidden` was
    considered and REJECTED: it would re-hide the column on every tab change for somebody who had
    just un-hidden it.
- **Export is one control whose meaning follows the screen you are on** (2026-08-21). It sits in the
  toolbar's `ml-auto` group, immediately LEFT of the "N transfers" count — Columns and Clear-filters
  CHANGE the view, Export TAKES it with you, so it pairs with the count that states what you are
  looking at rather than with the controls that alter it. The same `ExportButton` serves the master
  table, the Skipped dialog (over that dialog's OWN `useOutflowRows` instance, so the file and the
  list cannot come apart) and the Approved panel.
  - **It exports the WHOLE filtered set, never the loaded page.** `export_outflow_rows` reuses
    `_row_filters` + `_scope_clause` unchanged, so the file and the tab count describe one
    population — a 50-row CSV under a tab reading 1,043 is this feature's own "button 688, table
    893" defect in a form that outlives the screen.
  - ⚠️ **OVER 20,000 IT REFUSES AND NAMES BOTH NUMBERS.** Never a silent `LIMIT`. The dialog is
    titled **"Could not export"** rather than naming the cap, because a dropped connection and a
    permission failure land in the same catch and a heading naming a limit above an unrelated
    message is a confident wrong answer; the BODY is always the server's own sentence, rendered
    verbatim so the two cannot drift.
  - ⚠️ **EVERY COLUMN SHIPS, INCLUDING THE HIDDEN ONES.** `toExportColumns` takes no `hidden`
    argument — not defaulted off, ABSENT — so no call site can make the file a function of a menu
    somebody clicked and leave two exports of one table differing with nothing saying so.
  - **Two columns exist ONLY in the file:** `settled_target_name` and `settled_target_amount`, in
    `outflowExport.EXPORT_ONLY_COLUMNS`, appended after the screen's columns. ⚠️ **They must never
    be given an `OUTFLOW_COLUMNS` entry** — `get_outflow_rows` does not select them, so a screen
    column would render an em dash on every row forever. `settled_target_amount` is BLANK, never 0,
    on an unsettled row.
  - The Approved panel keeps `Approved on` and `Updated on` as **two separate columns**
    (`ledger_read` asymmetry #1). A spreadsheet is where presenting a modification timestamp as an
    approval would be hardest to catch later.
- **The Settled tile carries a three-way ledger split** (2026-08-21) — Project Payments / Project
  Expenses / Non Project Expenses, one line each under the tile's own sub-line, behind a 2px emerald
  left rule that marks them as CHILDREN of the figure above rather than three more figures.
  - The order is the server's and is FIXED, never sorted by value: a value-sorted list reshuffles
    between periods and has to be re-read every time. A zero ledger still prints, on the same
    reasoning `derive_import_summary` already gives for zero-filling every status.
  - ⚠️ **THE THREE MUST RECONCILE EXACTLY TO `settled_value`.** That is why the endpoint sums the
    ROW amount rather than `m.target_amount`, and why it applies the same failed-transfer exclusion
    the main query does.
  - `settledLedgerRows` returns `[]` for an ABSENT payload key, so an older server degrades to
    rendering nothing rather than a confident `Project Payments 0` over a settled table.
- **The Import selector is a searchable Combobox, not a `Select`** (2026-08-21) — up to 60 statements
  is past what a plain select serves. Two-line items: filename + source micro-label, then
  `period · uploader`. Period first, because `list_imports` is ORDERED by period and that is what a
  reader scans for. The uploader is the email's local part (`importUploaderLabel`), full address in
  a `title`.
  - ⚠️ **THE TRIGGER STAYS ONE LINE AT `h-8`.** Source / Import / Period sit in one row and all
    three are `h-8`; a two-line trigger breaks that alignment.
  - ⚠️ **`All imports` IS A REAL cmdk ITEM WITH A CUSTOM FILTER SCORING IT 1, NOT `forceMount`.**
    `forceMount` de-registers an item from cmdk's store, which would silently kill arrow-key and
    Enter selection on the one item that must always be reachable.
  - The control is NOT disabled while pinned (Source and Period are) — it is the only way back out
    of a pinned statement, including from a deep link.
- **"Confirm all matched" is CONFIRM, never APPROVE** (owner ruling 2026-08-09). This feature never
  approves anything; a button saying otherwise would tell an accountant they are approving payments.
  It acts only on `Matched` rows **carrying a stored suggestion** — a row that matched several
  records has nothing to confirm against and is listed read-only as "needs you". It loops **one call
  per row**, preserving the per-row savepoint isolation, and shows each row's **amount delta before
  the click** (since X1, confirming rewrites amounts).
- ⚠️ **EVERY AMOUNT DELTA IS FORMATTED TO THE PAISE, never with `formatToRoundedIndianRupee`.** That
  formatter `Math.ceil`s, and **nearly every correction this feature makes is sub-rupee** — 313 of
  them on the first real statement, all under a rupee. Rounded, the confirm dialog's change notice
  read `₹27,504 → ₹27,504`: a warning showing no change, on the screen where the reviewer is being
  asked to authorise it; and the candidate tables read `off by ₹1` for a 31-paise gap. The three
  delta/gap sites (`ConfirmAllMatchedDialog`'s before→after pair, `SettleableRecordTable`'s
  `AmountMark`, `DecisionDialog`'s two "differs by" lines) use the exact `formatToIndianRupee`.
  Plain amounts elsewhere keep the rounded form — the rule is about **differences**, where the
  rounding is the entire signal.

Everything that is not a React semantic lives in the pure `outflowTableModel.ts`, because
there is **no DOM test environment in this repository, by deliberate choice**: the table, the dialog
and the selection behaviour are structurally untestable here and the honest verification is a live
browser walk.

- **Decisions are client state until confirmed.** A reviewer works down the list and confirms a batch
  of rows; nothing is written until they do. That is why the bulk bar counts **decided** rows, not
  selected ones — "Confirm 4 decided" when 5 are ticked.
- **A matched row is pre-selected before it is opened.** The match run stores its single pick on the
  row (`suggested_doctype` / `suggested_name`); the page seeds every untouched row's decision when
  the batch loads, and the outcome button NAMES the record. Seeding never overwrites a decision a
  reviewer made — including one they deliberately **cleared**, which leaves an entry with a null link
  and is what makes "cleared" distinguishable from "never touched".
- **Seeding is not settling.** It fills in the choice a person would have clicked; the row still has
  to be ticked and confirmed, and that confirmation is still the only thing that writes.
- **One "Link payment" list, not three ledger cards.** Picking a ledger first asks the reviewer a
  question the bank statement does not answer — a transfer to a vendor may have been raised as a
  Project Payment or booked as a Project Expense. The **ledger arrives with the chosen record**
  rather than from a card clicked beforehand.
- **That list is a RADIO TABLE, not a dropdown** (owner, 2026-08-07 — `SettleableRecordTable.tsx`).
  Type · Record · Vendor · Project · Approved/Updated · Amount are COLUMNS, so three approved
  records can be compared down the page instead of read as eight stacked facts three times over.
  The facts did not change; their arrangement did. Fixed **260px** height with the header sticky
  inside the scroll container, so the dialog's own height never moves however many records come
  back — a list that grows pushes Confirm, the one control the dialog exists for, out of reach. The
  column model lives in `outflowTableModel.RECORD_COLUMNS` so the header and body cannot drift, and
  it is a real `<input type="radio">` in a real radiogroup because this is the control that decides
  where money is written.
- **"Create a new expense" is HIDDEN, not deleted** — one `const` in `DecisionDialog.tsx`. The form,
  `RowDecision.newExpense`, the `new` branch of `isConfirmable` and the `create_expense` endpoint are
  all intact.
- **"Skip this row" is HIDDEN too** (owner ruling 2026-08-10), same treatment, same one `const`
  (`SHOW_SKIP_ROW`). `review.skip_row`, its required-reason guard, the `Skipped` status and the
  Skipped tab are untouched, and AUTOMATIC skips (failed transfer, already-recorded duplicate) still
  happen. ⚠️ **Consequence, stated rather than discovered:** linking an approved record is now the
  only way a person can resolve an open row, so a transfer with genuinely nothing to settle against
  — 145 of them on the first real statement — has no terminal state and keeps counting against
  "Still open". Closing the import does not change a row's status.
- **The Link payment table is FIVE columns, not six** (owner ruling 2026-08-10). The ledger label
  was its own `type` column and the sixth column pushed **Amount** off the right edge — the one fact
  that decides whether a record can be settled needed a horizontal scroll to reach. The label now
  stacks above the id it qualifies inside `Record`. A test pins the total width against the dialog.
- **Records outside the tolerance are shown and marked, never hidden.** Someone hunting a TDS payment
  needs to SEE the one that differs by ₹2,000 to learn it cannot be settled here; filtering it out
  looks like the record does not exist.
- **A manual skip requires a typed reason** (owner ruling). An automatic skip does not — making
  someone type "duplicate" forty times is theatre, not a control.

---

## The confirm dialog is a TREE, and the Skipped chip is a DOOR

**833 rows in a flat list with one checkbox each is not a thing anyone reviews; grouped by vendor it
is.** `buildConfirmTree` / `confirmSelectionSummary` / `toggleNode` are pure and vitested — the rest
is a browser walk, because there is no DOM test environment here.

- **The project level renders only when it has something to say.** 147 of 210 vendors sit on exactly
  ONE project and 79 have a single transfer, so a rigid three-level tree was two expands to reach one
  row, past a middle level repeating what the vendor row already said. A single-project vendor reads
  inline: `Sri Sai Enterprises - Nagarjuna Olive`.
- **The summary bar is a SAFETY CONTROL, not a status line.** It states what the button will WRITE at
  all times, including the one figure that appears nowhere else: **how many approved AMOUNTS the
  confirm will rewrite** (312 of 807 on the real statement, nearly all sub-rupee). It also carries
  *"N selected are hidden by these filters"* — **selection survives filtering**, so without it you
  could narrow to one vendor, read 12, and confirm 142.
- ⚠️ **THE SHARED CHECKBOX CANNOT SHOW "PARTIAL", and it fails in the dangerous direction.** Radix
  mounts the Indicator for `indeterminate` too, so a half-selected vendor rendered with a **TICK**.
  `components/ui/` is shadcn-generated and not ours to edit, so the third state is drawn in this
  dialog — Radix keeps the state, the keyboard behaviour and `aria-checked="mixed"`; only the mark is
  ours.
- The confirm payload carries **which order** the record is against — 602 Procurement Orders against
  193 Service Requests on the real statement, so it is never labelled "PO" wholesale.

**`useOutflowRows` extracts the table's whole query** so the Skipped dialog can share it. Selection
and decisions deliberately stayed on the page: it is a worklist, the dialog is read-only, and folding
those in would hand the dialog affordances it must not have behind a flag. **The dialog is read-only
BY CONSTRUCTION** — `Skipped` is terminal so the table renders no action, and an empty
`selectableRowNames` removes the checkbox column. (Its old segment control — last
`All / On purpose / Bank refused / Skipped by hand` — was replaced on 2026-09-17 by the Skip Type column
and `All / Inflow / Outflow` tabs; see "Skip Type" at the end of this file.)

---

## The Resolve dialog's record list — the whole pool, ranked (chunk N1, 2026-08-11)

The Link-payment table inside `DecisionDialog` is the ONE way a person resolves a Not-Matched
transfer. It is a **browse** list, not the matcher's output, and until N1 it was ordered by amount
alone.

### What was wrong, in two parts

`search_settleable_records` asked each ledger for **50 rows ORDERED BY AMOUNT CLOSENESS** and cut the
merge to 50. Both halves bit:

- **The right record was INVISIBLE unless its amount happened to be near.** The vendor could be right
  and the project could be right and it still would not appear. Typing in the search box was the only
  way to reach it — and that box re-queried the SERVER on every keystroke.
- **A whole ledger could vanish.** 50 near-amount payments filled the merge before the 14 approved
  project expenses could get in, from a list that claims to span all three.

### The ranking (`services/outflow_import/similarity.py`)

Owner priority, 2026-08-11: **project > vendor name > vendor nickname / contact person > amount.**

| Owner decision | Ruling |
|---|---|
| **Q1b** | A **weighted sum**, not a strict tier ladder. The project signal comes from free-typed remark text — the noisiest input in this feature — so an exact vendor name plus a nickname plus an identical amount must be able to outrank one loose shared project word. |
| **Q2** | **Settleability is a HARD SPLIT above the score**, not a fifth axis. A record `settle.py` would refuse can never sit above one it would accept. Unsettleable records are still **returned and ranked among themselves** — a TDS hunter has to SEE the one that cannot be settled in order to learn that it cannot. |
| **Q3** | **Both bank fields feed both text axes.** The matcher keeps `beneficiary_name` and `remarks` apart because each tier stands on one clean signal; a browse list that refuses to look in both just fails to find things. |

Sort key, and every part is load-bearing:
`(not settleable, -total, |amount − bank|, doctype, name)`. **It ends in a unique field on purpose** —
`(doctype, name)` is unique across the three ledgers, so the order is TOTAL and two loads of the same
dialog cannot disagree.

⚠️ **IT READS `ProjectIndex.projects_mentioned`, NOT `sole_project`.** `sole_project` abstains the
moment two projects fit — exactly right for tier 2, where inventing an answer settles money on a coin
flip. Ranking is under no such obligation: it boosts **both** and lets the reviewer choose. **The
asymmetry is deliberate and must not be "made consistent".**

⚠️ **A MISSING FIELD SCORES ZERO AND IS NEVER A PENALTY.** Non Project Expenses have no vendor and no
project *at all* — no column, no join to make — so every one of them scores on amount alone.
Penalising them would push an entire ledger to the bottom for having a different shape, which is a
fact about the data rather than evidence about the transfer.

**Measured end to end** on a real transfer (beneficiary `CoolFreez Systems Private Limited`, remark
`Alorica materials`, ₹5,00,000): 322 records returned against 322 approved on file, and the record
that transfer actually paid ranks **first**, on vendor-exact plus project-named. By amount it sits
₹88,000 away and would not have been in the old list at all.

⚠️ **HOW BIG THE POOL IS, IS NOT A FIXED FACT.** Measured twice on 2026-08-11, five hours apart:
**1,164 records, then 322** — the same pool, after a batch was settled. It drains as an import is
confirmed and refills as approvals happen. Both readings are far inside `_MAX_BROWSE` (5000). What
would NOT be fine is sizing a future decision on one reading of a number that moves 4× in an
afternoon.

### The reasons are RENDERED (slice N2, 2026-08-12)

`similarity.py` computes `similarity` + `similarity_reasons` per record and `_rank_browse_records`
attaches them — and **until N2 nothing on the frontend read either**, despite that module's docstring
saying "the screen renders `reasons`". A record sat third in a ranked list with nothing saying why.

The pure `recordPickerView.reasonCaption(record, sort)` now drives a muted sub-caption under the
record id (full text in the `title`; 210px truncates the common two-reason case).

- ⚠️ **IT GOES SILENT UNDER AN EXPLICIT SORT.** `sort === null` IS the ranking; under any other sort
  a "why it ranks here" caption explains an order that is not on screen — worse than silence,
  because it reads as authoritative.
- ⚠️ **THE NUMERIC SCORE IS NOT SURFACED.** It is a weighted sum on an arbitrary scale, so nobody can
  calibrate 1.35 against 0.9, and a number on a screen where money is confirmed invites being read as
  a confidence.
- The reason ORDER is the server's (project → vendor → alias → amount) and must not be re-sorted.

### The matcher's candidates are MARKED (slice N3, 2026-08-12)

`several_found_note(count)` says *"6 approved records match this transfer and nothing could separate
them. Open the row and pick which one it settled."* — and the row opened into the whole approved pool
with those 6 **unmarked**. The instruction pointed at nothing.

`get_row_candidates` gained one **additive** key, `settleable_candidates` (`[{doctype, name}]`),
computed by `_disambiguation_candidates` — the SAME list `sole_suggestion` reads and the note counts.
`DecisionDialog` fetches it once at the top and marks matching browse rows with a neutral chip.

- ⚠️ **NOT re-derived from `payment_groups`**, in the endpoint or the client. The sentence and the
  marks must come from one list, or they disagree about the same row — the `best_payment_group`
  collapse is what that failure looks like.
- ⚠️ **`[]` for a fan-out** (inherited from Option B's abstention), but **a list of ONE for a single
  candidate** — the `< 2` threshold belongs to `_sweep_unresolved_to_mismatched`, which asks a
  different question. Copying it into the endpoint would give this feature a second place to change
  one rule.
- ⚠️ **The chip says FOUND, never AVAILABLE.** This endpoint re-runs the match live and applies none
  of the four global passes, so a marked record may already be claimed by another open row. Promising
  availability would surface as a confirm failing with `AlreadyPaidError` after the click.
- ⚠️ **The stored note stands down when the live line appears** (`suppressOutcomeNote`, keyed on the
  COUNT and never on the sentence's wording). The note was frozen at match time and the marks are
  fetched now; two counts of one thing, free to disagree, is worse than one that is current.

### The screen (`recordPickerView.ts`, `RecordColumnHeader.tsx`)

Vendor, Project, Approved and Amount each carry a sort arrow and a filter — facets for the first two,
ranges for the last two. The pure model is `recordPickerView.ts`; the whole pool arrives in ONE call
so every narrowing is local, and the SWR key is stable per row (it used to carry the search text).

- **Q4 — the Approved column sorts a payment's approval date and an expense's update date TOGETHER.**
  ⚠️ `recordDateLabel` still renders them **apart** ("approved …" vs "updated …"). Ordering makes no
  claim about what a value MEANS; a LABEL does. Neither expense doctype has an approval date, an
  approver, or an approval step at all. **If `recordSortDate` ever feeds a label, that ruling has been
  broken.**
- **Q5 — Clear filters resets the filters AND the sort.** "Normal" is the similarity ranking, so
  `hasActiveFilters` counts a sort as active; otherwise a reviewer who has only sorted has no way
  back.
- Search is **token-AND across every field, in any order** — `hakimi 4471` finds what the old
  `LIKE '%needle%'` could not, because that needed the words in the order the record stored them.

---

## The approved inbox — what is sanctioned and not yet paid

A button on the tab strip (`ApprovedRecordsPanel`), opening `approved.list_approved_records` over
**`Project Payments` + `Project Expenses` + `Non Project Expenses`**. Filters: ledger, project,
search, sort. **Nothing here writes** — settling is still reached from a transfer, through
`settle_row`. A screen that could mark an approved payment Paid with no transfer in front of it would
be a second, quieter way to spend money.

⚠️ **THIS IS NOT THE DELETED REVERSE VIEW, and the two are one step apart.**
`get_reconciliation_report` went at V5 and read BACKWARDS from records already Paid — *"is every
payment we recorded backed by a real transfer?"*. This reads FORWARDS from records still Approved:
the queue this import exists to consume. It answers "what is waiting", not "what did we get wrong".

⚠️ **A BUTTON, NOT A FOURTH TAB (owner, 2026-08-11).** The tabs are SCOPES over ONE
population — `Outflow Import Row` — so their counts sit in a row precisely because they can be
compared and subtracted. This opens a view over three OTHER doctypes with no import row in it at all.
**`ml-auto` is load-bearing, not alignment taste**: pushing it to the far right is what stops it
reading as the next item in the sequence.

**`ledger_read.py` is ONE PLACE THAT KNOWS THE ASYMMETRIES, NOT ONE QUERY THAT HIDES THEM.** Each
ledger keeps its own `LedgerSource` — joins, amount expression, date expression, searchable columns —
written out in full; what is shared is the SHAPE every row comes back in. It is a second caller
alongside `review._search_one_ledger`, which stays separate deliberately. Each asymmetry below has
already caused a defect somewhere in this feature:

1. ⚠️ **Only `Project Payments` has an approval date.** `approved_on` and `updated_on` are SEPARATE
   KEYS and a row fills exactly one — a modification timestamp is not an approval and must never be
   rendered as one. One column would have presented it as one on 82 of 1,164 records.
2. ⚠️ **`Project Expenses.amount` is a DATA column of numeric strings.** The cast is **REGEX-GUARDED**
   so junk yields NULL rather than taking the whole page down: the record still appears with a blank
   where the number would be. There is no junk today (measured: zero); the column permits it, and the
   test plants some.
3. ⚠️ **`Non Project Expenses` has NO vendor and NO project column.** Selecting either is a hard SQL
   error, not a blank, so the literal NULLs are spelled out. **A project filter drops that ledger
   entirely** rather than contributing an always-false predicate — "which of these are on project X"
   has one honest answer for a doctype that records no project.

**Two defects the new tests caught before the screen did.** The project filter built its options from
ONE page of 200 rows against a set of 332, so a project could appear in the table and be missing from
its own filter — it is a DISTINCT query now. And the first union filtered OUTSIDE the subquery, where
`p.name` and `v.vendor_name` do not exist; every predicate now sits where its columns are, which also
lets the index on `status` work.

⚠️ **The totals are computed under the SAME filters as the page** — the `_row_filters` rule, on the
other side of the feature. **This feature has already shipped that defect once.** `by_ledger` is
returned beside the total because the three are not comparable.

---

## Doctypes

⚠️ **THE DOCTYPES KEEP THEIR `Outflow ...` NAMES AFTER THE B8a RENAME (owner ruling Q1).** The screen
is *Bulk Import Transactions*; these five are not renamed, and must not be. A doctype rename is a
migration with dynamic links and a unique index (`Outflow Row Match`'s
`(transfer_id, target_doctype, target_name)`) riding on it, and buys nothing.

| Doctype | Holds |
|---|---|
| `Outflow Import Batch` | one uploaded statement: `source`, period, counters |
| `Outflow Import Row` | one staged transfer + its derived outcome, resolved vendor, `direction`, denormalised `source`, and the match run's `suggested_doctype`/`suggested_name` |
| `Outflow Row Match` | **settlements only** — a row here means money was written |
| `Outflow Import Expense Rule` | keyword → expense type, per ledger (Cashbook; extended with `DTAX` / `GST` / `EPFO` keyword rules for the bank statement, Q23 — **rules, never parser logic**) |
| `Outflow Import Project Alias` | phrase → project. ⚠️ Deliberately NOT wired into `load_project_index`; 0 active rows today |

### The three sources

| `source` | Shape | `direction` | What a row can become |
|---|---|---|---|
| `Cashfree` | payout gateway export, one amount column | **blank** — the export states none | settle an `Approved` `Project Payment` / `Project Expense` / `Non Project Expense` |
| `Cashbook` | petty-cash wallet export, one amount column | **blank** — see above | CREATE a `Project Expense` or `Non Project Expense` at `Paid` (ADR-0015) |
| `ICICI Bank Statement` | bank passbook, **two** amount columns (Withdrawal / Deposit) | **`Debit` or `Credit`, stated per row** | **Debit** → create a `Project Expense` / `Non Project Expense`. **Credit** → create a `Project Inflow`, or a **negative** `Non Project Expense`. **Never a settle** — ADR-0016 |

⚠️ **`ICICI Bank Statement` IS ONE STRING IN FIVE PLACES AND THEY ARE PINNED TOGETHER BY TEST:**
`parser._ADAPTERS` key · the `Outflow Import Batch.source` Select option · `sources.BANK_STATEMENT_SOURCES`
(read back by `upload._BANK_STATEMENT_SOURCES`) · `duplicates.WIDE_IDENTITY_SOURCES` · the frontend
`OutflowImportBatch.source` union. `upload._read_and_parse` validates the posted source against
`SUPPORTED_SOURCES` and `_stage_batch` writes that same string straight into the Select, so a spelling
that differs between the adapter key and the Select fails Frappe validation on **every** batch insert
for that source. It shipped briefly as `ICICI` and was renamed before anything was imported. The Select
picks a **column adapter** — a second bank is a different adapter, and therefore a different source
string (Q24).

### `Outflow Import Row.direction` — an explicit Select, NEVER a signed amount

Owner ruling Q10. `amounts.amounts_match`, both SQL pool queries, the settle guard and every summary
sum assume a **positive magnitude**, so a negative amount would pass all of them and settle the wrong
way round in silence.

- Values: `Debit` / `Credit` / **blank**, copied verbatim from `parser.RawRow.direction`.
- ⚠️ **BLANK MEANS THE STATEMENT DID NOT SAY, AND MUST NEVER BE READ AS "`Debit` BY DEFAULT."** A
  gateway export has a single amount column and states no direction at all, so it stages blank. On a
  bank passbook, blank means **both** money columns were populated — corrupt input the parser refused
  to guess about, and which the exclusion rules therefore cannot judge either. **A blank direction
  fails OPEN: the row is ingested.**
- ⚠️ **The backfill patch `patches/v3_0/backfill_outflow_row_direction.py` is SCOPED to
  `b.source IN ('Cashfree','Cashbook')`, not a bare `WHERE direction = ''`.** An unscoped re-run
  against a DB that has since imported a statement would stamp `Debit` on an ICICI row whose blank
  means *the parser refused to guess* — manufacturing the exact answer it declined to invent,
  invisibly. Pinned by `test_it_never_stamps_debit_on_a_bank_statement_row`.
- **Known gap:** direction is inconsistent across gateway sources — pre-B3 Cashfree/Cashbook rows are
  backfilled `Debit`; post-B3 ones stay BLANK. Closing it means teaching the parser that a
  single-amount-column source states `Debit`.

⚠️ **THERE IS NO "CLOSE IMPORT" (owner ruling 2026-08-10), and the reasoning is worth keeping so it
is not re-added as an obvious gap.** Closing stamped `closed_at` / `closed_by` / `close_reason` on
the batch and did nothing else: no row status changed, nothing froze, and once
`Completed with exceptions` was retired it stopped feeding the derived batch status too. The screen
showed a banner; no other code read the flag. At X3 an import stopped being a **place** — there is
one master table across every import — so "close this import" no longer marks anything as finished
with, and a control that writes three fields nobody reads is worse than no control, because people
reasonably assume it must do something. `close_batch` / `reopen_batch` / `get_close_preview` and
`CloseBatchDialog.tsx` are deleted; `test_close.py` went with them.

**The three fields stay on the doctype.** Dropping them is a migrate that destroys the close history
of every batch already closed, to save nothing. They are simply never written, and no longer
returned by `get_import_summary` or `list_imports`.

**Closing never converted open rows to `Skipped`** — a skip is a DECISION, and auto-skipping would
have manufactured decisions nobody made. That reasoning outlives the feature and is why no future
"finish this import" action may do it either.

### ⚠️ "Auto-close" (CF/S5) is a READ of a derived status, and does NOT reopen the ruling above

The owner asked for finished imports to stop being re-matched. That sounds like the deleted control
and is not: **nothing is written.** `derive_batch_status` already returns `Completed` when a batch
has no open rows, and `refresh_batch_rollup` runs on **every settle and every skip** — so a batch
closes itself, and a statement whose last transfer was settled a year ago already reads `Completed`
today. No field, no patch, no backfill.

- The one predicate is `status.batch_is_open`. `match_period` skips the closed ones; everything else
  — the picker, the History dialog, every figure — still lists them. **Finished, not hidden.**
- ⚠️ **`closed_at` / `closed_by` / `close_reason` MUST STAY UNWRITTEN.** They are still on the
  doctype (dropping them would destroy the close history of every batch already closed). If a future
  change makes auto-close a WRITE, that is the deleted control returning and it needs to be a
  decision rather than a drift. Pinned by
  `test_status::test_it_does_not_resurrect_the_deleted_close_fields`.
- ⚠️ **IT IS A COST FIX, NEVER A CORRECTNESS ONE, and the distinction stops it being "improved" into
  something that skips real work.** `match_batch` already skips `_FROZEN_ROW_STATUSES` row by row,
  so re-matching a finished statement was ALWAYS a no-op — it just walked all 1,043 rows to find
  that out, on every run, forever. What changed is the work done and the number reported.

---

## Stacks — several interchangeable transfers, several interchangeable records (chunk E)

A vendor with six approved payments of ₹9,000 and six transfers of ₹9,000. Row by row the matcher
correctly refuses to pick one; for the SET there is exactly one sensible outcome. 58 rows were in
that state on the first real statement.

**Membership** is `(normalized_account, EXACT amount)`, and both halves are load-bearing:

- **The account, never the beneficiary name.** A row with **no account is never stacked** — grouping
  on amount alone would put two unrelated vendors who both happened to be paid ₹9,000 into one
  stack, and a "balanced" stack of those auto-pairs strangers to each other's payments. It is the
  worst failure this module could produce and it is one missing guard away.
- **The amount is EXACT**, deliberately narrower than the ±₹1 window used everywhere else. A
  tolerance window **is not an equivalence relation** (1.00/1.90/2.80 overlap pair-wise but do not
  form a group), so grouping by one depends on iteration order. And there is nothing to absorb: the
  window exists for bank rounding between a transfer and a RECORD.

**Balanced stacks auto-pair (owner ruling 2026-08-10).** ⚠️ **This is an accepted risk, not a safe
inference.** Six payments of one amount may sit on six DIFFERENT PROJECTS, and nothing in a bank
statement says which transfer paid which. The owner took it against hand-pairing 58 rows a
statement. Two mitigations are part of the ruling and must not be dropped as cosmetic:

1. **Every auto-paired row says the pairing was arbitrary** and tells the reader to check the
   project (`stacks.stack_note`). Pinned at both the pure and endpoint layers.
2. **Pairing is deterministic** — by DECISION DATE first (below), else transfers by
   `(added_on, name)` and records by `(doctype, name)`, then zipped. Both keys end in a UNIQUE field, so no tie survives to be broken by query order. A
   reshuffle between runs would move a suggestion out from under a reviewer mid-decision.
   ⚠️ `pair_stack` re-sorts **both** sides itself rather than trusting `stack.transfers`; a function
   whose contract is "same input, same pairing" cannot delegate half of it to its caller.

**Unbalanced stacks pair NOTHING** — not even partially. With 7 transfers and 6 records, SOME
transfer settles nothing, and choosing which is a judgement about money.

### ⚠️ The "Resolve N stacks" screen is DELETED (owner ruling 2026-08-11)

`get_unpaired_stacks`, `_load_unstacked_open_rows`, `_stack_payload`, `UnpairedStacksDialog.tsx`, the
page button and the eight stack helpers in `outflowTableModel.ts` are all gone. Unbalanced stacks now
fall into the ordinary worklist as `Not-Matched` and are resolved like any other row.

⚠️ **THE EXPLANATION IT CARRIED HAD TO SURVIVE IT.** That dialog stated the surplus in words —
*seven transfers, six records, one settles nothing*. A row sitting in the worklist with a generic
"could not choose" tells a reviewer nothing about WHY it is unresolvable, and they would hunt for a
seventh record that does not exist. `stacks.stack_surplus_note` is that sentence, written by
`_resolve_stacks` onto every member. **Deleting a screen is allowed; deleting the reasoning it
carried is not.**

⚠️ **THE NOTE IS ONLY CORRECT COMPUTED ACROSS IMPORTS**, which is why the pass writes it from a read
that spans them — the other six transfers may sit in last month's batch, and a per-batch count would
state a surplus that is not the real one. Pinned by
`test_review::test_the_stack_pass_spans_imports`, which matches only the SECOND batch and asserts a
FIRST-batch row now carries the cross-import count.

⚠️ **IT IS NOT WRITTEN WHEN THE STACK HAS NO RECORDS AT ALL.** Empty means either "every record was
claimed by another transfer" or "the stack was DISQUALIFIED by a fan-out" — and the pass cannot tell
them apart. In the second case the row is a perfectly good fan-out MATCH carrying `_matched_note`,
and a surplus note would replace a true statement with a false one. **A note that cannot tell two
cases apart must assert neither.**

### The pairing key is DECISION DATE first, the arbitrary zip second (2026-08-11)

`pair_stack` builds every `(transfer, record)` pair that carries dates on both sides, sorts by
`(gap, transfer index, record index)` over already-ordered sequences, and assigns greedily; whatever
the date pass cannot speak for is zipped in the original order. It returns `StackPair` objects
carrying a **basis** — `date` or `arbitrary` — because a pairing decided by evidence and a coin flip
between twins are different facts, and a caller that cannot tell them apart must either waste the
evidence or overclaim on the majority.

⚠️ **NO DATES, OR EVERY GAP TIED, REPRODUCES THE OLD ZIP EXACTLY** — not by luck, but because the
greedy is keyed on the indices of already-ordered sequences, so a total tie IS the zip. The dateless
fixtures in `test_stacks` are the guard, and they assert the same pairings they always did.

⚠️ **EVIDENCE MEANS "STRICTLY NEARER THAN EVERY OTHER RECORD IN THE STACK", not than the ones still
free** — judged against the free ones, the LAST pair of any stack could never be evidence, and the
note it produced then claimed the records were *"interchangeable on amount"* about records decided a
week apart. Whether another transfer got there first has no bearing on whether the dates favour
**this** pairing. A transfer that LOST a nearer record to a rival still comes out arbitrary, which is
correct: it took what was left.

⚠️ **THE DATE VARIANT OF THE NOTE STILL ASKS FOR THE PROJECT CHECK.** A decision date says the
records are distinguishable; it does not say the pairing is on the right project. The evidence
changes the claim, never the caution.

**Measured, and smaller than it sounds:** of 112 live stack pairings, **25 come out evidence-decided
and 76 arbitrary — but only TWO point at a different record than the zip already chose.** Most of
what this buys is a TRUE SENTENCE about a pairing that was already right. Do not let a later reader
mistake the 25 for 25 corrections.

⚠️ **THE PASS WRITES ACROSS IMPORTS, and that is the point of it.** A stack does not respect batch
boundaries, so matching batch B can change rows in batch A. Safe because it only ever fills a BLANK
suggestion on an OPEN row, changes no status (so no other batch's rollup goes stale), and both
batches compute the same pairing. Pinned by a test that matches a second import and asserts the
first import's rows paired.

⚠️ **A record is claimed once, globally.** `zip` covers one stack; an explicit claimed-set covers
across stacks and against the per-row matcher. Without it two transfers get the same payment and the
second confirm fails with `AlreadyPaidError` — the exact failure the candidate-collapse fix exists to
prevent.

⚠️ **A REAL LIMIT, pinned on purpose:** the stack key is an exact amount but the candidate set uses
the ±₹1 tier-1 window, so a payment 50 paise away is a candidate **without being a member** — 3
transfers, 4 records, unbalanced, nothing pairs. Correct, not a defect. Near-identical amounts fall
through to a person, which is the right side to fail on.

⚠️ **A FAN-OUT DISQUALIFIES A WHOLE STACK.** One transfer covering several payments is report-only
(ruling Q4) and cannot be one end of a 1:1 pairing, so `_stack_records` returns nothing and the stack
falls to a person untouched.

---

## Partial settlement — one approved payment, several transfers (slice PS, 2026-08-12)

A vendor is approved ONE payment of ₹5,00,000 and the bank pays it as ₹2,00,000 + ₹3,00,000. Before
PS both transfers were unresolvable: `settle_row` refuses each with `AmountMismatchError`, and the
dialog's other two exits (`SHOW_SKIP_ROW`, `SHOW_CREATE_NEW_EXPENSE`) are switched off.

**`settle_row_partial(row, target_name, intent)` splits the record, then settles one half through
the UNCHANGED `settle_payment`.** The kept half takes the bank's figure and goes `Paid`; the balance
becomes a new `Approved` payment linked by `split_from`.

### The five owner rulings (2026-08-12)

| | Ruling |
|---|---|
| **R1** | Same access as the rest of outflow — Accountant, Accountant Lead, Admin. It changes no approved total, so it is not an approval and does not need the CEO gate |
| **R2** | `settle.py`'s spine is **restated, not broken**: *this import never approves and never increases what is sanctioned*. A split re-partitions an existing sanction. Anything in this repo still reading "it cannot create a payment" is pre-PS |
| **R3** | **The matcher never auto-suggests a partial.** Reviewer-initiated only, forever |
| **R4** | The balance half is `Approved`. The money already was |
| **R6** | `Project Payments` only. Neither expense doctype has split machinery, `split_from`, or PO terms |

### ⚠️ TDS AND A PART PAYMENT ARE INDISTINGUISHABLE IN THE DATA

A ₹5,00,000 payment against a ₹4,50,000 transfer is EITHER a part payment (₹50,000 still owed) OR a
deduction (nothing more owed, ₹50,000 withheld). **`Project Payments.tds` is blank on every
approved-unpaid payment** — it is written at fulfilment by a human who knows the figure — so there is
nothing to read. 709 of 7,421 paid payments carry one.

Guess it wrong in the part-payment direction and this feature **creates an approved payment that will
never be paid, inflating what the PO thinks it still owes, forever** — worse than the dead end it
replaces. Hence:

- **`intent` is REQUIRED with no default**, server-side. Missing or unrecognised → throw. Since
  slice TD's removal it has exactly ONE legal value, `"part_payment"`; the allowlist stays because it
  is the guard on a money-out endpoint, not because a choice is left to police.
- `partial_settle.looks_like_tds` flags a shortfall sitting on 1/2/5/10% — **a warning beside the
  split, never a gate.** A 2% gap is still eligible; a part payment can land on 2% by coincidence.
  ⚠️ It is now the WHOLE guard against splitting a real withholding, so its banner instructs.
- `intent="deduction"` **throws and writes nothing** — see the REMOVED section below.

### The gate (`services/outflow_import/partial_settle.py`, pure)

`Project Payments` · status `Approved` · record **strictly larger** than the transfer · gap
**exceeds** `AMOUNT_TOLERANCE` (₹5) · both amounts positive. Every refusal is **named**
(`REFUSAL_*`), so the endpoint, the screen and the tests cannot disagree about which rule stopped a
row. ⚠️ The window boundary is **exclusive on the split side** — exactly ₹5 belongs to the ordinary
settle, which is inclusive at its own boundary; otherwise both paths would claim the same gap.

⚠️ **The gap exceeding ₹5 is also what makes `payment_split`'s own `MIN_SPLIT_AMOUNT` (₹1) floors
unreachable from here.** That relation crosses a purity boundary (the pure module cannot import a
frappe-importing service), so it is pinned by `test_settle_payment.TestTheWindowsStayInTheirRelation`
— the one layer that may import both.

### The transaction, and the two flags

```
require_outflow_access -> intent guard -> _load_settleable_row
savepoint:
   _assert_partially_settleable   (row lock, re-asserts the whole gate)
   split_payment(...)             expect/remainder Approved, stamp_ceo_approval=False
   settle_payment(...)            UNCHANGED
   record_settlement             UNCHANGED
commit -> link_statement_file_to_target -> _record_partial_provenance
```

- ⚠️ **ONE SAVEPOINT OVER SPLIT + SETTLE.** A split that succeeded with a settle that failed leaves a
  payment partitioned for a settlement that never happened. Pinned by a test that forces the UTR
  guard to fire after a successful split and asserts no orphan balance survives.
- ⚠️ **`remainder.flags.split_child`** — the balance inserts AS `Approved`, and `after_insert`'s
  `if doc.status == "Approved"` branch fans out notifications that `frappe.db.commit()` **per
  recipient**. Inside the outflow savepoint that ends isolation, and "Confirm 8" could leave four
  rows written and four not with nothing recording which.
- ⚠️ **`pay.flags.split_approval`** — set even though it is currently redundant (the trim is
  `Approved → Approved`, so `on_update` early-returns). Relying on an early return in another
  function to keep a PO lock safe is agreement by coincidence.
- ⚠️ **`stamp_ceo_approval=False`** — `ceo_approval_date` records when the CEO approved this money,
  and `ledgers.DECIDED_ON_SQL` reads exactly that column to decide which record a later transfer was
  nearest to. Stamping today would overwrite an approval fact with a bank fact and quietly re-order
  every future match against that vendor.

### Verified against the real machinery, not assumed

- **`update_parent_amount_paid` SUMS the Paid payments** rather than incrementing, so a PO paid in
  two halves reports the right total with no new code. Pinned.
- **The PO's terms are written twice in one transaction** — by the split, then by
  `_find_and_update_po_term` when the settle flips the status to `Paid` (a fresh `get_doc` + a second
  save). This was the one joint reasoning could not settle; it is now proven: the terms come out
  `Paid` + `Approved` and still sum to the original.
- **`settle_row` still refuses the same payment** with `AmountMismatchError` — pinned, so the
  ordinary path is proven un-widened.
- **The bulk confirm cannot reach this**: a different endpoint name the confirm tree never calls, and
  `get_confirmable_rows` only offers rows carrying a `suggested_name`, which a partial has not got.

### ⚠️ REMOVED: recording the shortfall as TDS (slice TD, 2026-08-12 → removed)

**THE IMPORT RECORDS NO TAX. There is ONE answer to a shortfall — a part payment — and `intent="deduction"`
is refused outright.**

Slice TD briefly gave the dialog a second answer: on a `Service Requests` payment whose shortfall
landed in a 0.95–2.05% band it derived `tds = amount − bank`, wrote it to the legacy
`Project Payments.tds`, left `amount` GROSS, and marked the payment Paid. That whole path is gone —
`deduction_eligibility`, `DeductionEligibility`, `SERVICE_DOCTYPE`, `TDS_BAND_*`,
`REFUSAL_NOT_SERVICE`, `REFUSAL_RATE_OUT_OF_BAND`, `INTENT_DEDUCTION`, `_settle_as_deduction`,
`_assert_deduction_recordable`, `_record_deduction_provenance`, `_DEDUCTION_REFUSALS`,
`settle_payment(tds=…)`, `format_tds`, `SettleResult.tds_written`, and the frontend's
`deductionOffer` / `deductionRefusalText` / `BAND_EDGE_EPSILON` / `PartialIntentChoice`.

**WHY.** SR tax withheld is now recorded ONCE, at approval, by `services/payment_tds.py`: it writes a
`Payment TDS Deduction` row (gross, snapshotted rate, tds amount) and **rewrites
`Project Payments.amount` to the NET figure**; `Service Requests.amount_due` became
`total_amount − amount_paid − total_tds`. So an approved SR payment now equals its transfer and
settles through the ordinary Confirm — slice TD's population is exactly the population the new module
owns, and the two conventions are **OPPOSITE** (net-stored at approval, gross-stored here). Left in
place, a netted payment whose transfer came in slightly short would still be offered "record ₹X TDS
and settle", withholding a SECOND time against an `amount_due` that already subtracts the first.

**Deduction settlements ever performed before the removal: ZERO** (`Outflow Row Match` by basis:
account+IFSC 18 · cashbook remark 16 · project in remark 3 · Manual 2). No schema field or Select
option ever named a deduction, so the removal needed **no patch and no migrate**.

⚠️ **WHAT THE REMOVAL COSTS, AND THE MITIGATION.** Slice TD existed for a stated reason: *a reviewer
looking at a genuine 2% TDS on a materials PO, offered only "part payment", will take it — and that
creates an approved balance for money nobody owes.* That risk is BACK **for POs**, which
`payment_tds.DEDUCTIBLE_PARENTS` (`{"Service Requests"}`) does not cover — PO tax is still
hand-entered at fulfilment by `_fulfil_payment`. SR payments are safe because they arrive net.
`partial_settle.looks_like_tds` + the dialog's amber banner are now the **whole guard**, so the banner
**instructs** rather than observes: *"…a common TDS rate. If tax was withheld rather than part of the
money being unpaid, do not split this: record it in the payments screen. Splitting would create an
approved balance nobody owes."* It still WARNS and must never gate, default or pre-select.

⚠️ **`intent` SURVIVES WITH ONE LEGAL VALUE, AND DROPPING IT WOULD BE A REGRESSION.**
`VALID_INTENTS == {"part_payment"}` is the allowlist that makes a missing or garbage intent THROW on a
money-out endpoint; removing the parameter leaves a door accepting a bare "split this" with nothing to
reject, and strips the declaration `_record_partial_provenance` writes onto both halves. Clicking
*Settle … and carry the rest* IS that declaration.

⚠️ **`Project Payments.tds` IS STILL WRITTEN — JUST NOT HERE.** `api/payments/project_payments._fulfil_payment`
(manual PO fulfilment) remains its writer and is untouched; 625 Paid SR payments hold ₹6,34,002 of
legacy `tds` and are NOT backfilled. What changed is that **this import touches the column at no point.**
*Superseded 2026-09-16:* `_fulfil_payment` no longer writes it either, and the field is being retired
(`.claude/plans/project-payments-tds-drop-plan.md`, ADR-0022 Amendment C).

⚠️ **THE REGRESSION FENCES.** Three inverted pins, not deletions — a deleted pin checks nothing:
`test_partial_settle.TestTheIntentVocabulary.test_the_deduction_answer_is_gone_and_this_pin_keeps_it_gone`
(the module exports none of the removed names), `test_settle_payment.TestPartialSettlementRefusals.test_a_declared_deduction_is_now_refused_outright`
(the literal wire value `"deduction"` throws and writes nothing), and
`test_settle_payment.TestTheImportWritesNoTaxAtAll` (`rewrite_amount` always runs; its "no `tds` written"
half was removed with the field on 2026-09-16).
The frontend mirror is pinned by an exported-surface loop in `outflowTableModel.test.ts`.

⚠️ **NAME COLLISION — READ BEFORE GREPPING.** `TDS Items`, `TDS Repository`, `Project TDS Setting`
and `TDS Items Child Table` are **Technical Data Sheets** (materials approval: `make`,
`work_package`, `Verified / Not Verified`), and the "TDS Approval" tab with its Admin+PL approvers
belongs to *that* feature. `Project Payments.tds` and `Payment TDS Deduction` are **Tax Deducted at
Source** and are unrelated to any of it. Same three letters, two concepts — the same trap this repo
documents for "BCS".

**`looks_like_tds` IS ALL THAT REMAINS OF THE TDS VOCABULARY HERE**, and it is a warning only. The
band it used to be contrasted against is gone, so there is no second question to keep it distinct
from — but it must still never gate.

### What it does NOT solve

**A transfer with genuinely nothing to link still has no terminal state.** `SHOW_SKIP_ROW` and
`SHOW_CREATE_NEW_EXPENSE` remain `false`; 145 such rows existed on the first real statement. PS
narrows that gap, it does not close it. Flipping either const is a separate decision.

**There is no undo, and a wrong partial is worse than a wrong settle** because it created a document.
Manual repair: delete the balance payment in the payments screen (`on_trash` reverts its PO term),
then correct the original's amount. ⚠️ **After that repair the PO's terms will not sum to the PO
total until someone fixes the remaining term** — the PO card warns, nothing fixes it automatically.
A reverse-split utility is a reasonable follow-up and is out of scope.

---

## Three repairs on the decision path (slices D1–D3, 2026-08-12)

Three independent changes, shipped together because they all landed on the Resolve dialog and the
upload that feeds it. Each rolls back on its own.

### D1 — the refusal says WHICH rule it broke

The dead-end branch of `AmountOutsideWindowDialog` printed **one fixed paragraph for every blocked
pick**, and by this date three of its claims were false:

| The old sentence | Why it was wrong |
|---|---|
| *"This gap is far larger than that"* | It had never checked. A gap of ₹6 trips this branch |
| *"A deduction such as TDS looks exactly like this — settle those in the payments screen"* | ⚠️ Slice TD made that route live HERE and did not touch this sentence. **Since TD's removal the claim is TRUE again**, but `settleBlockText` was deliberately NOT reverted — its destination-free wording was also chosen to point at the affordance rather than predict the outcome (browser walk, 2026-08-13) |
| *"or record it as a new expense"* | `SHOW_CREATE_NEW_EXPENSE` is `false` — that route is not on this dialog |

It also read identically whether the record was bigger or smaller than the transfer — and since PS
took the *bigger* case away into its own two-answer dialog, the **smaller** case is the common
arrival here, the one shape the old wording described least well.

**`settleBlocker` now carries a `reason`**, and `settleBlockText` owns the wording:

| Reason | When | Says |
|---|---|---|
| `not_positive` | either amount ≤ 0 | nothing to settle against |
| `bank_paid_more` | record **smaller** than the transfer | the bank moved more than this record is for |
| `expense_exact_only` | record larger, but it is an expense | expenses settle at their exact amount only |
| `record_larger` | record larger and IS a payment | reachable only with `SHOW_PARTIAL_SETTLE` off |

⚠️ **IT REFINES THE MESSAGE, NEVER THE VERDICT.** `kind` stays the single `"amount_outside_window"`
and the block still fires on exactly one thing — the server's `suggested === false`, which is a pure
amount comparison over a list already filtered to settleable statuses. **The amount is the only
reason a listed record can be blocked**, so the classification was already right; only the prose was
stale.

⚠️ **An absent `target_doctype` is NEVER read as an expense** — the same fail-open as `suggested`.
Otherwise an older payload gets told "an expense can only be settled at its exact amount" about a
payment: confident, specific and wrong.

⚠️ **The sentence carries no amounts, deliberately.** The dialog's first paragraph already prints
the record figure, the bank figure and the difference; repeating one here is a second copy free to
drift. It is also what keeps the function a plain unit-testable string.

`PROJECT_PAYMENTS_DOCTYPE` is now a shared constant because `settleBlockReason` and `partialOffer`
must agree about the ledger — pinned by a test. If they drifted, the dialog would explain a refusal
that had not happened, or offer a split the endpoint would reject.

### D2 — the Why block is gone, and the dialog stops scrolling

**`WhyThisSuggestion` is DELETED** (owner). It was a bulleted card at the top of the body carrying
at most three sentences — the bank reference not being on any payment yet, the row's stored
`outcome_note`, and *"Only approved records are ever offered here."* All three predate the record
TABLE: since N2 the table prints a per-row similarity reason and since N3 it marks the rows the
match run actually found, so the card restated — one level less precisely, and for the whole row
rather than per record — what the reviewer can now read against each candidate.

**Nothing server-side changed.** `outcome_note`, `related_payments` (renamed `related_records` at #1253) and `bank_reference_no` are all
still written, still returned and still read elsewhere. Only the one rendering is gone.

`suppressOutcomeNote` went with it — it answered "should the dialog stop printing the stored note?",
and with no printer there is no question. ⚠️ This is deliberately unlike `orderBySuggestion`, which
is KEPT as a documented-unused export: that one still implements a rule the server applies, this one
did not.

**The scrollbar.** Two nested scrollers exist by design — the dialog body (`max-h-[85vh]`) and the
record table. The table's bound was a fixed `420px`, which is right about the table and wrong about
the SCREEN: on a short viewport the body overflowed, and **"Clear selection", which sits below the
table, went under the fold**. It was then unreachable, because the thing that scrolled it out of
view was the thing you would scroll to reach it.

`max-h-[min(420px,38vh)]` keeps today's size at 1080p and lets the table give way first on a short
screen, so only the INNER scroller is ever used. ⚠️ **Do not simplify to a bare `vh`** — the 420px
ceiling stops the table filling a very tall monitor and pushing the same controls down again.

### D3 — duplicate identity is `(transfer_id, amount, date)`

> ⚠️ **AMENDED BY D4 (2026-08-17), AND THE AMENDMENT IS NOT TO THE KEY.** The identity below is
> UNCHANGED. What changed is which STORED ROWS are allowed to be a duplicate at all — see
> [D4](#d4--a-stored-row-must-be-terminal-before-it-can-be-a-duplicate-2026-08-17). Read both
> before touching either.

**What it was:** `transfer_id` alone — one column, read verbatim from the sheet's *Transfer Id*
header, `.strip()`ed. Not a computed fingerprint. No amount, no date, no beneficiary, no reference.

**What it is now:** the triple, owned by `duplicates.row_identity`.

⚠️ **WIDENING MEANS STRICTER, AND THE INSTINCT RUNS THE OTHER WAY.** A longer key matches FEWER
things, so this catches FEWER duplicates than before. A statement re-issued with the same transfer
id but a corrected amount now imports as **new work** instead of being silently skipped. That is the
point — a different amount is a different fact — but it is a live behaviour change, not a tightening.

Four rules, each for its own reason:

- **The amount compares EXACTLY. No tolerance.** `AMOUNT_TOLERANCE` is the SETTLE window — what may
  be WRITTEN against a record — and has no business deciding whether two rows are the same row: at
  ₹5 two genuinely different ₹3 transfers would collapse and the second would never import.
  `amounts.py` also guards this structurally by failing any `Decimal` constant declared outside it.
- **The DATE, not the datetime.** `added_on` is a Datetime and two exports of one transfer can carry
  different clock times; comparing the timestamp would make every re-export look like new work.
- ⚠️ **A MISSING DATE FALLS BACK TO id + amount** (owner ruling) — `dates_agree`, deliberately NOT
  SQL `NULL = NULL`. The parser tolerates an unreadable Added On and stages the row anyway, so under
  NULL semantics a sheet whose dates we failed to read would stop being recognised on re-upload and
  **import a second time, silently**. A missing date is our failure to read the sheet, not evidence
  of a different transfer. It is symmetric — either side may be the unreadable one.
- **The in-file check widened identically.** `_stage_batch`'s `seen_in_file` and the parser's
  `_duplicate_transfer_ids` both key on the identity now. ⚠️ The parser still RETURNS ids, because
  `duplicate_transfer_ids` is an API payload field typed `string[]` on the client.

**The SQL still narrows on `transfer_id` only; the triple is applied in Python.** Twice deliberate:
`transfer_id` is the indexed column and stays the cheap first cut, and `amount` is a **Currency**
column — a float in Postgres — so an `=` against it in SQL is exactly the binary-floating-point
comparison that `normalize_amount` returning `Decimal` exists to avoid.

`find_earlier_batches_for_transfers` was **renamed** to `find_earlier_batches_for_rows` and takes
rows. The old name is deliberately not kept as an alias: a caller passing ids would otherwise keep
getting the old, looser answer with nothing failing.

⚠️ **THE TWO KEYS ARE NOW DIFFERENT, AND MUST STAY DIFFERENT.** `Outflow Row Match`'s unique
constraint is `(transfer_id, target_doctype, target_name)` — untouched, and still the real
guarantee that one transfer cannot settle one record twice. Do not "align" them: widening the
constraint to a triple would let the same transfer settle the same record twice under a corrected
amount.

⚠️ **EVERY PRE-EXISTING `test_upload` TEST PASSED UNCHANGED WHEN THE KEY WIDENED.** A suite that
cannot tell the old behaviour from the new is evidence of neither, so six tests were added and
three of them were **proven to fail** against a temporarily reverted key before being accepted. The
other three assert behaviour that is the same either way (same-day different time still duplicate,
the missing-date fallback, an unchanged re-upload) and are regression guards, not change-detectors.

---

### D4 — a stored row must be TERMINAL before it can be a duplicate (2026-08-17)

**The defect, found in production data.** A transfer still `QUEUED` when a statement was exported
stages with **no bank reference** and settles nothing. Nothing about its identity changes when it
later completes — same `transfer_id`, same amount, same *Added On* — so the next export's `SUCCESS`
row matched the queued placeholder on all three axes of D3 and was skipped as *"Already imported in
batch X."*

The money then **never reached a record, and could not**:

- `Skipped` is in `review._FROZEN_ROW_STATUSES`, so `match_batch` never revisits it;
- there is no unskip endpoint;
- `expenses._load_settleable_row` **refuses** a skipped row outright;
- every later export repeats the same collision.

So the loss is **permanent, not late**. Measured live on `OFI-26-00002`: **2 transfers stranded**
(₹8,142 *IN Engineering Works*, ₹7,500 *PARVATHAMA LABOUR CONTRACTOR*), both against payments still
sitting at `Approved`.

⚠️ **THE USER-FACING SYMPTOM IS MISLEADING, WHICH IS WHY IT WENT UNNOTICED.** On the sheet it reads
as *"two rows, same vendor, same amount, different UTRs, both skipped"* — one a genuine repeat, one
the completed transfer. Nothing on screen distinguishes them, and the reported cause ("already
imported") is true of the wrong one.

**The fix — eligibility, not identity.** `duplicates.row_identity` is **untouched**. A queued row and
its later success ARE the same transfer, and saying otherwise would be a lie that happened to produce
the right outcome. The corrected question is whether the stored row is the **final account** of that
transfer. Both duplicate lookups now require it:

| Site | Source |
|---|---|
| `candidates.find_earlier_batches_for_rows` | Cashfree |
| `api/outflow_import/cashbook._already_imported` | Cashbook |
| `upload._stage_batch`'s `seen_in_file` | the in-file half of the same rule |

⚠️ **TERMINAL, *NOT* SUCCESSFUL — and the first cut got this wrong.** Filtering on `= SUCCESS` is the
intuitive reading and is a **regression**: a `FAILED` transfer moved no money either, but it is
final (a retry gets a NEW transfer id), so excluding it stops a re-uploaded statement being
recognised as fully imported. `assess_duplicates` then sees one "new" row that is skipped anyway,
declines to refuse, and stages a batch with nothing in it to action — precisely what the refusal
exists to prevent. **Nine `test_upload` tests went red at once**, which is what the negative half of
a guard is for.

`parser.BANK_TERMINAL_STATUSES` = `{SUCCESS, FAILED, REJECTED, REVERSED}`, with
`parser.is_terminal_status` as its predicate, bound into SQL rather than spelled — the same
discipline `review.get_import_summary` already applies to `BANK_SUCCESS_STATUS`.

⚠️ **AN UNRECOGNISED STATUS IS TREATED AS IN FLIGHT, DELIBERATELY.** The two mistakes are not
symmetric: calling an in-flight status final **loses real money with no trace and no way back**,
while calling a final status in-flight costs a re-staged row that is skipped anyway. Only one is
recoverable, so the unknown case falls on the recoverable side.

**Direction of risk:** this can only ever make the guard **looser** — more rows import, never fewer.
Safe for the same reason the D3 period narrowing is: the real backstop against paying twice is the
`Outflow Row Match` unique constraint, untouched. ⚠️ **That last sentence is CASHFREE-SCOPED.** On
the Cashbook path the constraint cannot fire at all (a create mints a new `target_name`), so the
looseness there is held by `_already_imported` + `_already_booked` and by nothing else — see
"The Cashbook duplicate guard" above.

#### The repair patch — and why a re-upload cannot do it

`patches/v3_0/unstrand_outflow_queued_reimports.py` re-opens rows the defect froze, setting them back
to `Pending match run`; the reviewer then presses **Run match**. It writes no money — a patch that
settled at migrate time, with no screen showing what it chose, would be doing the reviewer's job
unasked.

⚠️ **RE-UPLOADING THE STATEMENT DOES NOT RECOVER THESE ROWS.** The obvious move, and it fails: the
stranded row is itself stored `SUCCESS` (it was skipped for being a duplicate, not for failing), so
under the corrected rule it is a valid duplicate **of itself** — a re-upload finds every row already
imported, `new == 0`, and `assess_duplicates` **refuses** the file. A newer statement hits the same
wall. Only re-opening the stored row works.

The predicate is narrow on purpose — skipped-as-already-imported **and** itself terminal **and** the
batch named in its own `skip_reason` holds that transfer id still in flight. All three together
describe only rows this defect created; on the owner's database that is 2 rows beside 34 correct
duplicates that must be left exactly as they are.

⚠️ **POSTGRES GOTCHA, AND IT FAILED SILENTLY.** `SUBSTRING(string FROM x)` is **overloaded**: with an
`INTEGER` it is the positional form, with `TEXT` it is the **POSIX-regex** form. A bound parameter
arrives typed as text, so `FROM 27` was read as the pattern `/27/` and matched the `27` inside
`OFI-26-00271`, yielding the batch name `27`. Nothing errored — the `EXISTS` simply never matched,
the `UPDATE` touched 0 rows, and the patch reported success while repairing nothing. **The
`::integer` cast is load-bearing.** Caught only because `TestUnstrandPatch` builds a row it is
supposed to fix and then checks that it did.

#### Tests

`TestQueuedThenSuccessfulReimport` + `TestUnstrandPatch` (`test_upload.py`, 37 → 39) and
`TestPendingThenSuccessfulReimport` (`test_cashbook_import.py`). Each pairs the fix with its
**negative**: a successful row must still block a re-upload, a `FAILED` row must still count as
imported, and the patch must leave genuine duplicates alone.

⚠️ **`TestUnstrandPatch` BUILDS THE STRANDED STATE BY HAND**, because the corrected code can no
longer produce it — a patch tested only against a database that cannot contain its target is a patch
nobody has run. It is also the one test in that file whose writes are **not scoped to its own
fixtures**: `execute()` sweeps the whole table by design, so it also repairs any genuinely stranded
row the site carries. Acceptable because that is the repair it exists to perform and it is
idempotent — but a future edit widening the patch's `WHERE` widens this blast radius with it.

#### ~~Still open~~ — fixed at #1253

`expenses._load_settleable_row` (and `_load_allocatable_row`) used to tell a user *"This row was
skipped. Re-run the match to reconsider it."* — but `match_batch` treats `Skipped` as frozen, so
re-running the match **never** reconsiders it. The message named a remedy that does not exist. Both
now raise the one `expenses.SKIPPED_ROW_REFUSAL`: the skip is final, a re-run does not reopen it, and
an admin corrects a mistaken skip in Desk. ⚠️ **Superseded at #1274:** a skip BY HAND is unskipped
from the Skipped popup (`review.unskip_row`), and the refusal now says so; a system skip stays final.

---

## Three more, and the production link defect (slices E1–E3, 2026-08-12)

### E1 — the screen opens on ALL TIME

`outflowPeriod.DEFAULT_PERIOD` is now `null`. ⚠️ **This REVERSES the 2026-08-09 worklist ruling**,
and the reasoning it reverses is kept in the code rather than deleted, because it was not wrong —
it was a trade decided the other way. The old default (`last 30 days`) was justified by first-paint
cost and by burying a fresh statement under settled history; **both costs are now accepted**,
because a reviewer looking for an older transfer was shown nothing with no reason to suspect a date
filter.

⚠️ **The first paint now scales with the whole table.** If that bites, the fix is paging or a
server-side cap — **not** quietly reinstating a default period. An invisible filter is
indistinguishable from missing data, which is the whole reason this changed.

`activeFilterCount` still excludes the period, but for the reason that always mattered more (it has
its own always-visible control), not the one that expired (it is always set).

### E2 — `Approval Date`, as a badge over the date

The column was headed `Approved` and the cell read `approved 12-Jul-2026` — the qualifier a
lowercase word mid-cell, in the same weight as the date. `recordDateLabel` is replaced by
`recordDateParts`, returning `{kind, date}`; the cell renders an **Approved** (solid) or **Updated**
(muted outline) badge above the full date.

⚠️ **The rule is unchanged and this makes it LOUDER.** Only `Project Payments` carries an approval
date; both expense ledgers contribute a modification timestamp. Under a column now headed *Approval
Date*, the badge is what stops that reading as an approval on two thirds of the list.
`recordSortDate` still merges the two for ORDERING, which claims nothing about meaning.

### E3 — the payment and expense links did not work in production

**Two defects, one confirmed as production-only.**

**① A raw `<a href>` cannot survive the router's basename.** `App.tsx` sets
`basename: /${VITE_BASE_NAME}` — `""` in `.env`, `'frontend'` in `.env.production`. React Router
prepends it; a raw anchor does not, so `/project-payments` resolved to the **server root** and 404'd
in production while working perfectly in dev. `ApprovedRecordsPanel` was the one outflow site doing
this. ⚠️ **Anything navigating in-app from this feature must go through the router.** (One other
raw internal anchor exists in the app — `TDSRepository/components/TdsCreateForm.tsx` — deliberately
left alone, out of scope.)

**② The feature had invented its own link scheme.** `paymentHref` pre-seeds the payments TABLE's
search params with the payment name, and only lands correctly while **four** things agree: the tab
name, the url-sync key format, `name` being a searchable field, and the table reading the seeded
params before overwriting them. Its own docstring already recorded that it *"fails SILENTLY by
landing on an unfiltered table"*.

**The fix is the app's own convention.** Twelve call sites across reports, approved quotations,
invoices and the payments screen navigate to `/project-payments/<PO-or-SR id>` with slashes escaped
as `&=`; `OrderPaymentSummary` reverses that with `id.replace(/&=/g, "/")`. `settlementLink` now
takes an optional order and builds that route (`orderPaymentsHref`).

⚠️ **THE TRADE, STATED:** the order route lands on the PO/SR page listing that document's payments,
**not** on the individual payment row. Less precise than what the old scheme *promised* — more
precise than what it *delivered*. `paymentHref` remains the FALLBACK when no order is known, so a
payload predating the field keeps its link rather than losing it.

**The row payload had to grow the order id.** Matches, related payments and the stored suggestion
all travel as `(doctype, name)` pairs naming the PAYMENT, so `review._payment_order_names` +
`_with_order_names` stamp `order_name` onto the two lists and `suggested_order_name` onto the row —
**one lookup for all three**, at BOTH `get_batch_rows` and `get_outflow_rows`. ⚠️ **Both reads or
neither**: the master table is where most of these links are clicked, and enriching only the batch
view would leave the route working in one place and not the other, which is harder to diagnose than
it not working at all.

⚠️ **EXPENSES ARE STRUCTURALLY LIST-ONLY, and that is not an omission.** `PE_SEARCHABLE_FIELDS` and
`NPE_SEARCHABLE_FIELDS` cover description, comment, type, vendor, amount — never the record id — and
there is no `/expense/:id` route. Also **`document_name` holds the expense TYPE on both expense
ledgers**, so an order id passed there would be a category name; `settlementLink` never routes an
expense to the payments route whatever it is handed.

⚠️ **A SECOND, UNFIXED CAUSE IS ON RECORD.** `paymentHref`'s docstring documents that a COLD LOAD
bounces: opening any of these links in a fresh tab redirects to `/` because the app navigates before
auth resolves. That hits `<Link>` sites too, is not addressed here, and is the next suspect if links
still fail.

### ⚠️ All three slices' tests were checked against a reverted implementation

Every pre-existing test passed unchanged after each change — the `settleBlocker` fixtures carry no
`target_doctype`, the fixture payments carry no `document_name`, and the `activeFilterCount` test
was passing `DEFAULT_PERIOD`, which became `null` and is skipped by the null guard before the period
rule is ever reached. **A test that passes before and after is evidence of neither.** The
change-detecting tests were run against a temporarily reverted implementation and confirmed RED
(3 frontend, 2 backend + 1 error) before being accepted, and the `activeFilterCount` test was
rewritten to use a real period value instead of the default.

---

## Which settlements the machine actually found (slice Q1, 2026-08-13)

**The question could not be answered at all**, and three things stood in the way.

### ⚠️ The money record claimed a human found everything

`row_settlement.record_settlement` hardcoded `match_basis = "Manual"` on EVERY settlement. It was not
merely lazy: **`Outflow Row Match.match_basis` was a Select whose options were
`Bank reference / Vendor+amount+date / Manual`, and neither of the first two is a tier the matcher
produces** — so `Manual` was the only value that would validate. Measured before the fix: **849
settlements, all stamped `Manual`, of which 843 had been found by the machine.**

The Select now carries the matcher's own vocabulary (`reference` / `account+IFSC` /
`project in remark` / `Manual`) — the same one `Outflow Import Row.match_basis` has always used.

### ⚠️ `auto_matched` does not mean "auto-matched"

It is `1 if suggestion else 0` — **"this row HAS a suggestion"**, a fact about a proposal, not an
outcome. It is test-pinned to track `suggested_name` exactly, and `suggested_name` is blanked on
every re-run that no longer finds a single candidate. It was accurate on live data by luck (843,
matching the derived count) because nobody had ever overridden a suggestion; the moment somebody
does, it still reads 1. **It is untouched — renaming means a migration and Desk filters — and it is
NOT the field to read.**

### The new fact: `settlement_origin`

Three values, on BOTH `Outflow Row Match` and (denormalised) `Outflow Import Row`:

| Value | Means |
|---|---|
| `Suggestion accepted` | The matcher proposed this record; a person confirmed it unchanged |
| `Suggestion overridden` | The matcher proposed a different record; the person chose this one |
| `No suggestion` | The matcher offered nothing; the person found it |

⚠️ **DELIBERATELY NOT CALLED "AUTO".** A human clicks confirm on every settlement this feature
makes, so *accepted* is true where *automatic* would not be.

⚠️ **A BLANK SUGGESTION IS NOT A MISMATCHED ONE.** A fan-out has no single suggestion by design and
a row the matcher never touched has none either — both are "the person found it", a different fact
from "the person disagreed with us". Collapsing them reports every hand-found settlement as a
disagreement with a machine that never spoke.

⚠️ **`match_basis` AND `settlement_origin` ARE TWO QUESTIONS SIDE BY SIDE** — *how was it found* and
*did a person accept that*. A row can legitimately read `account+IFSC` + `Suggestion overridden`:
the matcher found something on a strong tier and the reviewer still chose otherwise.

**The verdict lives in `status.settlement_origin`** — pure, and shared by three callers (the settle
path, the summary aggregate, the backfill patch). ⚠️ **It is in `services/` and had to be**:
`api/expenses.py` imports from `api/review.py`, so `review.py` importing back for the summary's
count would be a cycle. api → service is the one legal direction.

### The 849 historical settlements were RECOVERED, not written off

`patches/v3_0/backfill_outflow_settlement_origin.py`. ⚠️ **This was only possible because a match
run touches OPEN rows only** (`WHERE row_status IN %(open)s`) and `Settled` is terminal — so a
settled row keeps its `suggested_name` indefinitely. **Do not "tidy" the match run into clearing
terminal rows.** Idempotent (only blank rows are touched), dry-run verified to reproduce the
measured **843 / 6 / 0** split before writing, and it uses `set_value(update_modified=False)` so an
audit does not read as though all 849 were edited today.

### Surfacing it

**Filter:** one line in `_FACET_COLUMNS`. Every consumer inherits it — page query, its count, the
tab counts, the facet values AND the summary — because they all read `_row_filters`. That is the
payoff of the shared builder, and it needed no new query.

⚠️ **The column is HIDDEN BY DEFAULT because in this table a FILTER IS A COLUMN HEADER.** The owner
asked for a filter and a summary number, not a column; the funnel lives in the `<th>`, so
hidden-by-default is the honest resolution. **Do not add a second filter path to avoid the column** —
the single builder is what stops the panel and the tabs disagreeing.

**Summary:** `settled_from_suggestion` on the tally and the summary dict. ⚠️ **NOT `with_suggestion`**,
which counts rows *carrying* a pick (only ever non-zero on `Matched`) — work waiting to be
confirmed. A row moves from one to the other by being confirmed, so summing them double-counts the
same transfer at two moments of its life. The hand-found count is the remainder and is deliberately
**not** sent as its own key: two numbers that must sum to a third are two chances to disagree.

Verified end to end on live data: summary **849 / 843 / 6**, facet filters to 843 and 6.

### ⚠️ Migrate-carrying

Two new fields plus a widened Select. Pullers need `bench --site localhost migrate`. The
`patches.txt` wiring line is added EXTERNALLY by the maintainer, per this repo's convention.

### ⚠️ What the browser walk found that every green suite missed (2026-08-13)

Three defects, none visible to any test. Recorded because each is a CLASS, not a one-off.

**① A FACET NEEDS THREE LISTS, AND MISSING ONE FAILS SILENTLY.** `settlement_origin` was added to
`OUTFLOW_COLUMNS` (draws the funnel) and `review._FACET_COLUMNS` (lets the server apply it) but not
to `outflowTableModel.SERVER_FACET_COLUMNS` — which is the only one that decides whether the
selection is ever **sent**. The tick box registered, "Clear filters (1)" appeared, and the row set
did not move. Each list was internally consistent, so nothing could see it. Now pinned by a test
comparing the lists in both directions.

**② `_FACET_COLUMNS` DOES NOT SHIP A COLUMN TO THE SCREEN.** That map governs FILTERING; the SELECT
lists in `get_outflow_rows` and `_load_rows` govern what a row CARRIES. Q1 changed only the first,
so the "Settled via" column rendered an em dash on all 849 settled rows while the summary beside it
correctly reported 843 auto-matched. ⚠️ **Asserting the KEY is present is the test that catches
this** — a value assertion passes on a payload that omits the key, because `.get()` returns None
either way.

**③ THE STALE TDS SENTENCE HAD THREE HOMES, AND D1 FIXED ONE.** *"A deduction such as TDS looks like
this; settle it in the payments screen"* also lived in the record verdict line and the amount-mark
tooltip. It was not simply wrong — outside the 0.95–2.05% service band the payments screen IS still
the answer — it stated unconditionally something slice TD had made conditional. Both now read the
ONE shared `AMOUNT_GAP_HINT`, which points at the affordance instead of predicting the outcome.
⚠️ **Slice TD's removal makes the old sentence unconditionally true again, and `AMOUNT_GAP_HINT` was
deliberately NOT reverted** — the affordance-not-outcome wording was its second, independent reason
(browser walk 2026-08-13) and stays correct either way; reverting re-opens a settled decision.

**⚠️ AND A PRE-EXISTING ONE, NOT FIXED: the `time` column's funnel does nothing.** It renders a value
DERIVED in the client from `added_on`; there is no `time` column to filter on, so it appears in
neither facet list. It is named in `DEAD_FUNNELS` in the test rather than silently exempted, so the
rule stays enforced for every other column. Fixing it means faceting on an expression or dropping
the funnel — out of scope, and now written down.

### ⚠️ The scrollbar fix (D2) is PARTIAL, and the recommendation behind it was wrong

Measured in the browser at three viewport heights:

| Viewport | "Clear selection" |
|---|---|
| 816px+ | visible |
| 677px (laptop) | **below the fold** |
| 557px | **below the fold** |

Capping the table (`max-h-[min(420px,38vh)]`) saves ~160px and is a real improvement, but the
dialog's FIXED chrome — header, search, count line, verdict line, footer — plus even a shrunken
table still exceeds the 85vh body cap on a laptop. **The option rejected as "belt-and-braces" (move
the control into the sticky footer) is the one that actually closes it**, because a footer control
cannot be scrolled away at any height. Recorded so the next reader does not re-derive the same
wrong conclusion from the same reasoning.

---

## Known limits, accepted with numbers

- **A GROSS payment against a net transfer will not MATCH** — the matcher is untouched and a
  deduction-sized gap reaches no tier. ⚠️ **Slice TD's hand-settle route is REMOVED**, so such a row
  has no terminal state here and belongs in the payments screen. This matters far less than it did:
  since `services/payment_tds.py` nets SR payment amounts AT APPROVAL, an approved SR payment now
  EQUALS its transfer and matches on the ordinary tiers — the case survives only for **POs**, whose
  tax is still hand-entered at fulfilment. Measured 2026-08-12: **671 of 7,642** Paid payments carry
  a legacy TDS figure (the 709 / 7,421 recorded here on 2026-08-10 is superseded). A tolerance pass
  (Q11) is still **next version**.
- ~~**No undo of a settle** from inside the import (Q9).~~ **REVERSED by ADR-0022** (#1275 for Project
  Payments; expenses, import-created records and part payments follow in their own slices).
- **Fan-out is report-only** (Q4) — which is why the existing UTR guard is never challenged. Chunk E
  did NOT change this: a fan-out disqualifies its whole stack rather than being paired.
- ~~**N transfers summing to ONE record is not built**~~ **SOLVED FROM THE OTHER END, 2026-08-12
  (slice PS).** The struck-through analysis below was correct about the design it examined and is
  kept because the next reader is entitled to see why that design was abandoned rather than built:
  *"It cannot reuse `settle_row`: transfer 1 of ₹2L against a ₹5L payment fails
  `AmountMismatchError`, and transfers 2..N would fail `AlreadyPaidError`. It needs one new atomic
  write taking N rows, a group id on the row (the per-row `suggested_*` pair cannot express a
  group), and a bounded search — finding which transfers sum to a payment is subset-sum, where the
  danger is false positives, not compute. `Project Payments.utr` is `varchar(140)`, so ~10
  slash-joined references before Frappe hard-fails."*
  **PS inverts it: SPLIT THE RECORD FIRST, then settle each half as an ordinary 1-to-1.** Every one
  of those four walls disappears rather than being climbed — `settle_payment` is unchanged, each
  half carries its own UTR in its own field, no group id is needed, and there is no search at all
  because the reviewer names the record and the bank names the amount. Two invariants survive
  untouched, which is the strongest argument for the shape: `_enforce_single_claim` sees two records
  claimed by two transfers, and `Outflow Row Match`'s unique `(transfer_id, target_doctype,
  target_name)` sees two different targets.
  **The remaining limits are stated in the PS section below**, and the sharp one is that TDS and a
  part payment are indistinguishable in the data.
- ~~**The paise difference is not recorded.**~~ **REVERSED 2026-08-09 (slice X1).** It used to say:
  *"Settling an ₹18,678.69 payment from an ₹18,679.00 transfer leaves the payment at ₹18,678.69.
  Accepted explicitly."* The record now takes the **bank's** amount, in **both directions**, on all
  three ledgers — see the invariant below. Kept struck through rather than deleted: both positions
  were held deliberately, and the next reader is entitled to see that.
- **There is no reverse view.** `get_reconciliation_report` was deleted at V5, and with it the answer
  to "is every payment we recorded backed by a real transfer?". The tabs answer only "is this
  transfer recorded?". Deliberate scope decision, not an oversight.
- ~~**Unreconciling a Service Request payment can WITHHOLD TDS and net its amount — left unchanged by owner
  ruling (#1270, recorded at #1275).**~~ **FIXED at #1288 (ADR-0022 Amendment A); the ruling is RETIRED.**
  `unreconcile._revert_payment` saved the payment `Paid -> Approved` through the document layer at the time
  (it writes `Paid -> Reconciliation Pending` from #1289 on -- ADR-0022 Amendment B -- so it no longer
  enters `Approved` from this path at all), but
  `integrations/controllers/project_payments.on_update` no longer treats ANY transition into `Approved` as
  an approval: it asks `payment_tds.is_approval_from_an_earlier_step`, which is true only for
  `Requested` / `CEO Pending` / `Rejected` -> `Approved`. **So an unreconcile writes no deduction and
  changes no amount.** What it used to do, kept because it is what the pins now assert the absence of:
  an SR payment with no `Payment TDS Deduction` row (paid before SR-TDS, or inserted with
  `from_adjustment`) had a deduction banked and its `amount` NETTED inside the reversal's own save —
  observed PAY-01393-018 ₹25,000 -> ₹24,500, and 50,000 -> 49,000 in the #1283 reproduction — after which
  the bank's gross figure no longer matched (outside ±₹5) and re-linking the right transfer was
  impossible. A part payment's leftover was taxed the same way (38,000 -> 37,240) and then jammed the
  split's undo behind the "Leftover taxed" refusal. **Now pinned the other way** by
  `test_unreconcile_payments.TestUnreconcileNeverWithholdsTds` and the four end-to-end regressions in
  `test_unreconcile_tds.py` (real endpoints, `TaxedWorkOrderFixture`, so the tax code is actually
  reachable). `unreconcile_row` still returns `amount_after` beside `reversed_amount`, and
  `unreconcileNotice` still states a difference — as a BACKSTOP; on the ordinary path the two are equal
  and it stays quiet. The legacy `tds`-field refusal that used to sit in `leg_verdict` was RETIRED on
  2026-09-16 with the field (ADR-0022 Amendment C); "Leftover taxed" now keys on a deduction row only.
- **Fixtures stay synthetic — the repo is public.** Real statements carry live beneficiary names,
  accounts and IFSC codes.

---

## Tests

| Suite | How |
|---|---|
| pure services (**878** tests, measured 2026-09-11) | `python -m unittest discover -s nirmaan_stack/services/outflow_import -t . -p "test_*.py"` — no bench needed (862 before #1244, 441 before D3, 409 before PS) |
| api (`test_upload`/`test_review`/`test_expenses`/`test_settle_payment`/`test_approved`) | `bench --site localhost run-tests --app nirmaan_stack --module nirmaan_stack.api.outflow_import.<module>` — measured 2026-09-11: `test_upload` **83** (76 before #1244), `test_review` **258** (251 before #1243), `test_expenses` **45**, `test_settle_payment` **63** (56 before #1244), `test_approved` **29**, `test_cashbook_import` **35** (34 before #1244), `test_cashbook_rules` **13**, `test_inflows` **44**, `test_allocate_row` **17**, `test_reverse_allocation` **17**, `test_match_record` **12**, `test_match_line` **26** (#1272) |
| ⚠️ a suite against a WORKTREE | `bench` resolves `nirmaan_stack` through the MAIN checkout, so worktree backend code is invisible to it. Set `PYTHONPATH=<worktree root>` — it wins, and the doctype JSON follows (Frappe locates it from the module's `__file__`). The binary is `/home/frappe/.local/bin/bench`, NOT under `env/bin`. |
| the SHARED split (CEO + partial settlement) | `… --module nirmaan_stack.api.payments.test_payment_split` — **31** (26 before PS-1; those 26 are the proof the CEO path is unchanged) |
| frontend | `yarn test` (vitest, `node` environment — pure helpers only). **639** across 12 files under `src/pages/outflow-import` (622 across 11 before #1243); **3,504** repo-wide (3,487 before #1243). ⚠️ The older figure recorded here was *"317 across this feature"*, counted before several suites joined the folder — read the folder total, not a remembered number. ⚠️ `POAdjustment/writeOffControl.test.ts` has a PRE-EXISTING flake unrelated to this feature -- one case `await import`s the very large `SheetPricingPage` and trips vitest's 5s default on a loaded machine; it passes at `--testTimeout=60000`. |
| frontend DOM (`*.dom.test.tsx`, jsdom) | **86** across 3 files: `outflowTableFlow` (the table end to end: search, funnels, Clear filters, sort, paging, through the real `swr` against a fake server over 120 rows), `useOutflowRows` (request counts while typing, scope applying at once, late answers), `components/OutflowRowsTable` (header kept, skeleton, which empty message, the failure row). **1,227** across 43 files under `src/pages/outflow-import` (2026-10-29). ⚠️ The container's `node_modules` has no `jsdom` yet, so these fail to start; until `yarn install` runs there, link a separately installed copy into `node_modules/jsdom` for the run and remove it after. |

⚠️ **A TEST THAT PASSES BEFORE AND AFTER A BEHAVIOUR CHANGE IS EVIDENCE OF NEITHER.** Every
pre-existing `test_upload` test stayed green when the duplicate key widened at D3, because none of
them varied an amount or a date. The change-detecting tests added there were **run against a
temporarily reverted key and confirmed RED** before being accepted. Do this for any change to the
identity, the windows, or the gates — a green suite is the easiest thing in this feature to obtain
by accident.

⚠️ **The pure suite needs the BENCH env python, not the container's system python**
(`/workspace/development/frappe-bench/env/bin/python -m unittest discover …`, run from the app root).
The system interpreter has no `firebase_admin`, so it dies importing `nirmaan_stack/__init__.py`
before reaching a test — a failure that does not look like a test failure.

⚠️ **Both runners must be invoked INSIDE the dev container.** The host has no `firebase_admin`, so
`python -m unittest` fails at `nirmaan_stack/__init__.py` before reaching a test; and the host
`node_modules` is linux-arm64, so `yarn vitest` dies on a missing rolldown binding. Neither failure
looks like a test failure.
⚠️ **`tsc --noEmit` over the whole project is NOT a gate** — the repo carries ~3,200 pre-existing
errors elsewhere. Grep the output for the paths you touched.

⚠️ **Never run the bench suite and a browser session against localhost together** — they collide on
the `tabSeries` naming lock.
⚠️ **The api suites write to the LIVE dev database** and purge in teardown. If `setUpClass` raises,
residue survives — clean with `frappe.db.delete` on the three doctypes filtered to
`source_file LIKE '%test-statement.csv'`.
⚠️ **The api suites also SEE the live ledger.** An assertion that pins an exact candidate count will
fail when real data drifts; assert partitions and invariants, and where a specific amount matters,
assert the precondition so a drift reports itself instead of looking like a broken deriver.

⚠️ **Every fixture payment in `test_review` carries its own row's bank reference, so the bulk of that
suite exercises TIER 0 and nothing else.** `TestTheTierLadderEndToEnd` is the deliberate exception —
it plants junk-UTR payments plus a fabricated vendor and project to drive tiers 1 and 2 through the
real endpoint. It exists to cover the WIRING (that `_load_pools` loads a project index and that it
reaches `match_row`), which every pure test would pass without. Its **control** — row 0006, identical
in every respect except that its remark names no project, and which must stay `Mismatched` — is the
assertion that fails first if tier 2 ever stops requiring one.

---

## Cashbook — the second source (2026-08-13)

**A Cashfree import PAYS what someone approved. A Cashbook import CREATES what a wallet already
spent.** Same screen, opposite job. The prime directive at the top of this doc stopped being
absolute here — it became **source**-scoped, and at the bank statement it became **direction**-scoped
too (ADR-0016). The reasoning, the measurements and the four accepted risks are in
**[ADR-0015](../../../docs/adr/0015-cashbook-import-creates-expenses.md)**, which is the document to
read before changing any of this.

### The three phases, and nothing is written until the third

```
preview_cashbook_statement   parse -> plan -> rollup      WRITES NOTHING
confirm_cashbook_import      save file, stage, enqueue    batch + rows only
_cashbook_worker             create the expenses          one row, one transaction
get_cashbook_status          counts the rows; asks the    reads only
                             queue whether the job runs
resume_cashbook_import       re-queue the same job id     nothing itself (#1589)
```

An abandoned import leaves no trace. Confirm RE-PLANS from the re-posted file and trusts nothing
the browser computed — the preview renders the server's decision, it is never an input to it.

### What a row becomes

| Step | Rule |
|---|---|
| Importable? | `Wallet Spend` + `SUCCESS` + amount > 0 + not already imported. Anything else is a VISIBLE skip carrying its own sentence |
| Ledger | remark names exactly one project → `Project Expenses`, else `Non Project Expenses`. **There is no third answer** (R2) |
| Expense type | keyword rules **for that ledger**, longest match wins, ties → `Petty Cash` |

⚠️ **Ledger is decided BEFORE type, and they are not independent.** 12 expense types are
project-only, 25 non-project-only, 2 carry both — so `Material Transportation Charges` does not
exist for a Non-Project Expense at all. `Courier charges veeva project` is Material Transportation
Charges; `Courier charges` alone is Postage & Courier.

⚠️ **A keyword matches at the START OF A WORD.** People write "unloading" where the rule says
"unload" and "printout" where it says "print", so whole-word matching would miss most of a real
statement — but a bare substring finds "print" inside "blueprint". No regex: the haystack is
space-normalised and padded, so a word start is exactly a preceding space.

### Invariants that break silently

1. **It must never run `match_batch`.** A wallet statement has no UTR and no account, so the ladder
   can find nothing — except a real approved payment sharing an amount. Pinned by a test that reads
   the module's **AST, not its source text**: the first version scanned raw source and failed on
   the docstring explaining the prohibition, and a prose scan cannot tell a prohibition from a
   violation.
2. **The plan is STORED on the row, not recomputed by the job.** `suggested_doctype`,
   `resolved_project` and `suggested_expense_type` are written at confirm time. Re-planning would
   be a second computation of the decision a person just approved — an alias edited in the seconds
   between is all it would take — and the row is the only place a reviewer can see the decision
   afterwards.
3. **The worker commits PER ROW.** Killed at row 60 it leaves 59 durable expenses; re-running picks
   up only what is still pending, and `Outflow Row Match`'s unique key refuses a second settlement
   even if it did not. A failing row marks itself `Error` and the run CONTINUES — the reviewer
   approved the whole batch, and halting would leave them unable to tell what went through.
4. **`payment_by` and `payment_ref` come from the STATEMENT, not the importer.** A wallet names who
   actually spent (`From`) and issues no UTR, so its transaction id is the only value that finds
   the spend again. The live run caught this: 115 expenses were created with a blank reference
   before `payment_ref` became a parameter. Cashfree keeps both defaults.
5. **`Petty Cash` must carry BOTH `project` and `non_project`.** It is the fallback on either
   ledger, and `settle._assert_type_scope` refuses a type lacking the flag for its side. It ships as
   a fixture; without it a Cashbook import writes nothing at all.
6. **The lookup tables are DOCTYPES because their rows name other records.** A JSON asset would keep
   a dead name after a rename and either throw mid-batch or quietly book everything to the fallback.
   `docs/outflow-import/cashbook-expense-rules.md` is GENERATED from them by
   `scripts/generate_cashbook_rules_doc.py` — re-run it after editing rules in Desk.
7. **`Outflow Import Row.source` is denormalised and needs its backfill.** The Source funnel filters
   `r.source`; `_row_filters` builds single-table clauses shared by five readers, not all of which
   carry the batch join. All 1,043 pre-existing rows were blank until
   `v3_0.backfill_outflow_row_source` — shipping the facet without it would have drawn a funnel
   offering one option reading "(blank)".

### `patches.txt` lines

`seed_cashbook_import_rules` runs under `[post_model_sync]` (#1756; the owner approved its list on 2026-11-25, recorded
in a comment on #1756). It inserts only a missing row and never touches one a person changed. `backfill_outflow_row_source` still needs its line (maintainer):

```
nirmaan_stack.patches.v3_0.backfill_outflow_row_source
```

---

## ICICI Bank Statement — the third source, and the first that carries money IN (2026-09-07)

**Cashfree PAYS what someone approved. Cashbook CREATES what a wallet spent. ICICI CREATES in BOTH
directions and settles nothing.** Same screen, a third job, and a direction the module never had.
The reasoning, the measurements and the accepted risks are in
**[ADR-0016](../../../docs/adr/0016-bank-statement-import-creates-inflows.md)**, which is the
document to read before changing any of this. Slice-by-slice as-built + the owner-ruling register:
`frontend/.claude/plans/bank-statement-ingestion-plan.md`.

The prime directive at the top of this doc is now scoped by **source AND direction**, not just by
source — see the table there. **Nothing here creates a `Project Payment`**; a vendor refund is recorded
as `Vendor Refunds` (see the 2026-09-17 section at the end).

### What a row becomes

| Direction | Rows | Value | Offered on the screen |
|---|---:|---:|---|
| Debit | 711 | ₹8.28 Cr | create a `Project Expense` / `Non Project Expense` |
| Credit | 158 | ₹18.00 Cr | create a `Project Inflow`, a `Non Project Inflow` (#1266) **or** `Vendor Refunds` |

405 further rows are excluded by rule at stage time and never become work
(`services/outflow_import/bank_exclusions.py`).

### ⚠️ MATCHING IS DEAD ON THIS SOURCE — all three tiers, for three different reasons

The single most important finding in the feature, measured against the live DB twice. **Do not
re-derive it, and do not "fix" it.** Full numbers in ADR-0016 § 2.

1. **Tier 1 is STRUCTURALLY UNREACHABLE.** `matcher.account_ifsc_vendors` only sets `ifsc_matches`
   inside the `index.by_account` loop, and an ICICI narration carries **no beneficiary account
   number**. 517 debit rows carry an IFSC and not one can reach tier 1. ⚠️ **Tier 1 must not be
   loosened** — it may auto-suggest precisely because it stands on the strong account+IFSC pair, and
   Cashfree has live settled data depending on that (Q25).
2. **Tier 0 CANNOT SETTLE, by construction — and this is NOT ICICI-specific.**
   `Project Payments.utr` is written only at **fulfilment**, so every UTR belongs to an already-`Paid`
   payment while `SETTLEABLE_STATUSES` is `Approved`-only. Measured: **7,643 of 7,644 `Paid`** carry a
   UTR; **0 of 1 `Approved`, 0 of 131 `CEO Pending`, 0 of 24 `Requested`**. `candidates.py` already
   records the same observation for Cashfree. **It survives as the DUPLICATE GUARD — 41 of 711 real
   rows (5.8%), every hit an auto-skip — and the owner explicitly KEPT it (Q31a).** ⚠️ **Since #1257
   the ICICI duplicate guard is the CONTAINS-guard, not this exact compare** — 196 skips on the real
   statement, every one of the exact guard's 40 among them. See the #1257 section.
3. **Tier 2 fires ZERO times, and the 7 rows that WOULD fire are ALL FALSE POSITIVES.**
   `CLG/MR SAYED ALI/SBI` resolves to a project literally named `SBI` — but in a `CLG/` narration that
   segment is the cheque **drawee bank code**, which `parser._ICICI_DRAWEE_BANK_CODE` documents as
   such; the other two match off the payee's company name. ⚠️ **The small Approved pool is NOT the
   explanation and this was tested:** re-run against all 11,128 records as if every one were Approved,
   the amount agrees on **497 rows (69.9%)** and the full tier-2 predicate is **still 0**. Amount
   agreement is abundant; the **project axis is dead**. ⚠️ **Do NOT "fix" this by loosening the project
   rule — any widening makes wrong settlements MORE likely, not right ones more numerous.** Widening
   `GENERIC_PROJECT_TOKENS` or adding aliases cannot help: there is no field in an ICICI narration
   where a project name lands, so there is nothing to alias.

⚠️ **HAND-LINKING IS DELIBERATELY KEPT (owner ruling).** `get_row_candidates` still offers ranked
browse candidates when a person opens one row, and `search_settleable_records` still returns the whole
approved pool. **The fence — `sources.source_has_settlement_path` — is on the AUTOMATIC path only.**

### Invariants that break silently

1. **Rows land `Mismatched`, and that choice is load-bearing.** `review._FROZEN_ROW_STATUSES` is
   `(Skipped, Settled, Partially Allocated)` (the third joined at ADR-0020) and `match_batch` filters on it, so a `Mismatched` row is still examined by a
   later match run — which is what keeps the Q31a duplicate guard alive. **Landing them `Skipped`
   would have frozen them and silently deleted that guard.** The landing note says *"no settlement
   path"* and never *"the matcher never runs"* — there is a NEGATIVE pin
   (`test_the_landing_note_does_not_claim_the_matcher_never_runs`) so a later reader cannot harden the
   weaker claim into the stronger one. **No source gate exists anywhere on the match run itself.**
2. **The duplicate key is source-aware, and its DEFAULT is the guarantee.** See the manifest row. The
   old triple loses 5 real rows of 1,274; Cashfree and Cashbook keep it byte-identically.
3. **A credit becomes a `Project Inflow` or a `Non Project Inflow` — nothing else (#1266, ADR-0016
   Amendment A).** It used to become a NEGATIVE `Non Project Expense` (decision 3, superseded): money in
   on a list called Expenses, silently shrinking the dashboard's reported spend. The receipt endpoint,
   service, dialog card and tests are **removed**; the READ side stays (`Non Project Expenses` in
   `RECEIVED_LEDGER_DOCTYPES`, `allocation.allocated_of`'s `abs()`) because rows the old path wrote may
   exist. See the #1266 section.
4. **`Project Inflows` HAS NO STATUS AND EVERY CONSUMER SUMS IT UNFILTERED.** That sum feeds
   `cashflow_gap` and therefore **CEO Hold**, so a created inflow is **live the instant it is written**
   — no draft state, no approval queue, nothing downstream that holds it back. The owner ruled
   (Q8, option c) that **the bank row IS the review gate**: a credit is not written until a person
   opens that row and chooses a disposition, and **no status is added to `Project Inflows`** to
   compensate. Adding one would mean auditing every unfiltered consumer.
5. **Customer-required is enforced in the IMPORT ENDPOINT, never on the doctype (Q13).** A
   `Project Inflow` needs a customer, and the obvious home — `Project Inflows.validate` — is exactly
   wrong: `validate` fires for **every** writer, so putting it there would start rejecting saves from
   screens nobody asked to change, months later, with the refusal blaming a doctype rather than an
   import.
6. **The `Outflow Row Match` unique key CANNOT guard a create.** `(transfer_id, target_doctype,
   target_name)` never contends when a freshly created record gets a new `target_name` every time.
   Cashbook needed two extra lookups instead (`_already_imported` + `_already_booked`), and the second
   caught a real hole: 17 live Non Project Expenses carrying a wallet id nobody had imported. **Every
   disposition on this source is a create, so all of them need this.**
7. **The payer is the SECOND-TO-LAST narration segment** — IMPS is 69% of the file and comes in both
   5-segment and 6-segment shapes. Two rules were measured wrong and must not return: `p[4]` (the
   original spec) returns the **IFSC** on 122 rows; "last segment that is not an IFSC" returns the
   **bank name** on the 6-segment shape. ⚠️ The payee field is TRUNCATED per channel and the cap is
   silent (IMPS at 10 chars, ICICI internal at 15/20, CLG around 25), so **any match against a master
   list must allow a PREFIX match, never equality**.

### Screen + route

**Renamed at B8a: `/bulk-import-transactions`, heading "Bulk Import Transactions"** (Q1, Q9, Q27) —
screen and route only, no redirect, no folder/module/doctype rename. See the header of this doc.

---

## Slices D5–D11 (2026-09-08) — the inflow half of the screen catches up with the inflow half of the data

Nine B-slices taught this module to CREATE money-in. The SCREEN was still written as if every row
were money-out: a deposit rendered under a column headed *Amount Paid*, the summary had no figure
for receipts at all, and — the one that mattered — **the settle dialog offered a credit row the
entire debit-side surface and the server accepted it.** These slices close that gap. Owner
decisions were taken up front and are recorded per slice below; none of them is re-openable
without a fresh ruling.

### ⚠️ D6 — A CREDIT ROW COULD SETTLE A DEBIT-SIDE APPROVED PAYABLE, AND NOTHING STOPPED IT

The most important thing in this section. **Measured, then proven RED before the fix**, on both
sides:

- **Client:** `isConfirmable`'s settle branch was `return Boolean(decision.target && decision.linkTo)`
  and its `new`-expense branch was likewise direction-blind. Three new cases run against the
  unmodified function returned `true` where `false` was required — a credit row was genuinely
  confirmable against an approved payable.
- **Server:** `expenses.settle_row`, `expenses.create_expense` **and `expenses.settle_row_partial`**
  had no direction guard at all; `_load_settleable_row` checked only `row_status`. With the guard's
  three call sites disabled, `test_a_credit_can_never_settle_an_approved_expense` **succeeds** — the
  deposit is booked as a payment out, everything else about the settlement being valid. That single
  test is the cleanest statement of the bug.

⚠️ **THE THIRD DOOR WAS FOUND DURING THE FIX, NOT PLANNED FOR.** `settle_row_partial` also performs
surgery on a PO's payment terms via `split_payment`, so an unguarded credit would have left a split
sanction behind it as well as a wrongly-`Paid` record. **A guard on this path must always be applied
to all three entry points; guarding two of three is the same defect with a smaller footprint.**

⚠️ **THE GUARD IS THE EXACT NEGATION OF `status.is_received_direction`, NEVER A SECOND RULE.**
`_guard_is_a_debit` imports that predicate rather than re-spelling `direction == "Credit"`. A second
copy is free to drift, and **the drift presents as money settled on the debit side and then reported
under Received** — the two halves of this feature disagreeing about which way the money went.
Pinned by `test_expenses.TestTheGuardIsOnePredicate`.

⚠️ **A BLANK DIRECTION MUST STILL SETTLE, AND THIS IS THE HALF THAT BREAKS UNDER "TIDYING".**
Cashfree and Cashbook state no direction at all; a guard refusing anything not explicitly `Debit`
would refuse every row from both sources — the two the feature was built for. There is deliberately
**no service-layer twin** on the debit side: `settle_payment` / `link_lines_to_expense` /
`create_expense_from_row` take no `direction` argument, because direction chooses a *sign* only on
the credit paths. Do not "restore symmetry" by inventing one.

⚠️ **`test_a_blank_direction_still_settles` NOW STATES ITS INPUT INSTEAD OF ASSERTING A FIXTURE
FACT.** It first asserted that the Cashfree fixture stores no direction. **It stores `"Debit"`** — so
the test failed while the guard was working perfectly, and, worse, had the fixture happened to agree,
the blank case would have been covered *by luck* and would have stopped being covered the day the
fixture changed. It now sets `direction = ""` explicitly, exactly as its `Debit` sibling always did.
**A fixture's incidental value is not the fact under test.**

### D5 — one named predicate, replacing four hand-written copies

`(row.direction ?? "") !== "Credit"` appeared twice in `outflowTableModel.ts` and
`row.direction === "Credit"` twice in `DecisionDialog.tsx`. Four copies, none named. Now:
`outflowTableModel.isCreditRow(row)` (**it TRIMS**, mirroring the server's `is_received_direction`
exactly) and `availableDecisionTargets(row)` — credit → `["inflow","receipt"]`, debit/blank →
`["Project Payments","Project Expenses","Non Project Expenses","new"]`, **disjoint, and their union
is the whole `DecisionTarget` union** (pinned).

⚠️ The refactor closed a live disagreement: `isCreditRow` trims and the inline compares did not, so a
`" Credit "` row had its inflow cards HIDDEN by the dialog while `isConfirmable` treated it as a
credit.

### D7 — the dialog hides what the row cannot become, and SAYS SO

`<LinkPaymentSection>` and the create-expense card are now **conditionally MOUNTED** on
`availableDecisionTargets` membership. ⚠️ **NOT via the existing `dimmed` prop** — `dimmed` only
lowers opacity and does not prevent selection, which is precisely the failure mode. A credit row
gets one line in their place, in the D1 refusal register, naming the rule and pointing at the two
cards that do apply. **A hidden option with no explanation reads as a broken screen**, and
`isConfirmable` alone would have produced exactly that: a selectable list above a permanently
disabled Confirm.

### D8 — "Amount Paid" → "Amount", plus a per-row direction marker

`amount` is stored as a **positive magnitude on every row by design**, so a deposit rendered as a
plain positive number under a header reading *Amount Paid*. The column is now `"Amount"` and each
cell carries a `Received` / `Paid` marker from `isCreditRow`.

⚠️ **THE MARKER LEADS THE FIGURE, AND THAT IS ARITHMETIC, NOT TASTE.** "Received" is wider than
"Paid", so a trailing marker shifts each row's digits by a different amount and destroys the
`tabular-nums` column. ⚠️ `column.get` is **byte-untouched** — it feeds sort, the range funnel,
`get_outflow_facet_values` and the CSV export, whose header legitimately becomes "Amount".
⚠️ Blank lands on `Paid` as a **consequence** (the receipt write paths refuse non-`Credit`), never as
a claim that blank means Debit.

### D9 — `Total transferred` → `Total paid out` + `Total received` (owner ruling Q14 (a))

`derive_import_summary` grew the direction axis it deliberately lacked: `StatusTally.direction`
(**defaulted**, on the `SettledLedgerEntry` precedent, so every existing positional construction
still lands on Paid), **one** extra `SELECT` and `GROUP BY` term on the **same** `get_outflow_summary`
query under the **same** `_row_filters` clause, and four new totals.

⚠️ **THEY PARTITION `total_rows` / `total_value` — NOT `settled_rows` / `settled_value`.** Every row
the panel counts, whatever its status. Proven live: `246 = 241 + 5`, `13,920,686.20 = 9,651,806.00 +
4,268,880.20`. They share the *axis* of `settled_by_direction` and **nothing else**; `status.py`
carries an explicit warning that the two deliberately total DIFFERENT money. **An earlier version of
the TypeScript comment on these very keys claimed the settled population** — exactly the confusion
that warning exists to prevent, and it was caught by a reader, not a test.

⚠️ **READ AS SENT, NEVER DERIVED.** Neither figure may be obtained by subtracting the other from
`total_value`, or a rounding disagreement becomes a number nothing on the server ever computed.
⚠️ **`Total received` renders only when it holds rows, and is APPENDED so `Total paid out` never
moves** — the same rule the settled blocks follow, for the same reason: Cashfree and Cashbook are
single-direction, so a zero-filled Received tile would claim receipts were possible where none can
occur. ⚠️ All four keys are **optional**, and an older server falls back to the single
`Total transferred` tile — checked with `!== undefined`, never falsiness, because **a real `0` and an
unsent key are different facts**.

### D10 — Remarks wrap at 64 instead of clipping

Pure `wrapRemarks` + `REMARKS_WRAP_CHARS = 64` beside `shortReference`, plus the `title` tooltip the
sibling cells always had and this one did not.

⚠️ **THE WRAP RUNS BEFORE `Highlight`, NEVER AFTER.** `highlightSegments` computes offsets over the
RAW string; feeding it text with inserted breaks corrupts them. A search hit spanning a wrap boundary
becomes two `<mark>`s — accepted, and commented as such.
⚠️ **A CONTENT WIDTH WAS REQUIRED, NOT OPTIONAL.** This table is AUTO-LAYOUT (`OutflowRowsTable`
states it in full at its own `OUTCOME_CELL_WIDTH`), so `<th style={{width}}>` is only a hint: a
64-char line is ~380px against a declared 230px and the column would simply have widened, stealing
space from Reference / Status / Outcome. `REMARKS_CELL_WIDTH = "w-[214px]"` is kept in step with that
230px minus `px-2` each side.

### D11 — the Record column drops the id; Vendor becomes Vendor / Description

Two **deliberately unshared** surfaces, two edits: `SettleableRecordTable` (the Link-payment picker)
and `ApprovedRecordsPanel`. Record now reads `Against <PO/WO>` for `Project Payments` and the expense
type for the two expense ledgers; the ledger badge, the `candidate` chip and the N2 `reasonCaption`
all stay.

⚠️ **`expense_type` IS A NEW FIRST-CLASS KEY, AND THE OLD OVERLOAD STAYS.** The value was reachable
only as `document_name`, a field the client types and documents as *"the PO/SR this payment is
against"*. The overload is **kept** because `recordPickerView.matchesText` has it in its search
haystack — removing it would silently stop a reviewer finding an expense by typing its type. A test
pins the two equal on the expense ledgers so they cannot drift apart before a deliberate removal.
⚠️ **THE MISSING-VALUE FALLBACK IS THE RECORD ID, NOT A DASH.** A dash would leave the row with
nothing naming it — strictly worse than the id this change replaced. `record.name` also moved to the
cell `title`, so search-by-id still finds it *and* the reviewer can still see what they searched for.
⚠️ **IN THE APPROVED PANEL THE NEW LABEL BECOMES THE `<Link>`** (owner decision) — dropping the id
without rehoming the link would have removed that panel's only navigation affordance. The
`<Link>`-vs-`<a>` E3 comment is untouched.
⚠️ **`Non Project Expenses` RENDER THE DESCRIPTION ALONE, WITH NO EM-DASH** (owner decision): that
ledger has no vendor column at all, and a leading "—" reads as missing data rather than as
not-applicable. The dash now appears only when the cell would otherwise be entirely empty.
⚠️ **THE CSV EXPORTS THE RAW DESCRIPTION**, never `vendorDescriptionLabel`'s capped/wrapped form — a
truncated description in a spreadsheet has nothing beside it to catch it.

`vendorDescriptionLabel` caps the **description alone** at 48 chars (owner decision — the vendor name
is not part of that budget) then wraps at 16.

### ⚠️ A LIVE-DATA TRAP THIS WORK SURFACED (not caused)

`test_review.TestTheOrderNameForLinking.test_the_master_table_carries_it_too` read
`get_outflow_rows(scope="all", limit=200)` **unscoped**. `_MAX_PAGE_SIZE` caps that read at 200 while
this suite runs against the LIVE dev database — which has passed 200 open rows (899 total / 246
non-skipped, measured) and pushed the fixture off the first page. It failed as `StopIteration`,
**reporting a broken deriver when nothing was broken**. It is now scoped with the `batch` filter:
that changes WHICH rows come back, not WHICH FUNCTION returns them, so "both reads or neither" is
tested exactly as before. **Passing on an empty DB and failing on a full one was never evidence about
`suggested_order_name`** — this is the same hazard the Tests section warns about, arriving as a
paging bound rather than a count.

### Test state

| Suite | Result | Baseline |
|---|---|---|
| `services/outflow_import` (pure) | **800 OK** | 790 |
| `api…test_review` | **227 OK / 1 skip** | 216 / 1 |
| `api…test_expenses` | 45 run, **2 failures — PRE-EXISTING**, both present in `HEAD` | 2 pre-existing |
| `api…test_approved` | **29 OK** | 26 |
| `api…test_upload` / `test_inflows` / `test_cashbook_import` / `test_cashbook_rules` | 76 / 44 / 34 / 13 OK | unchanged |
| frontend `vitest` (whole repo) | **3250 passing / 87 files** | 3221 / 87 |
| `tsc --noEmit` | **0 errors** under `src/pages/outflow-import/` and on `OutflowImportBatch.ts` | — |

⚠️ **NONE OF THE RENDERING ABOVE IS COVERED BY A TEST.** `vitest.config.ts` is `environment: "node"`
by deliberate choice, so the direction marker, the wrapped remarks, the hidden dialog cards, the two
summary tiles and both record tables are verified by **nothing but their code**. Every decision that
could be phrased as "given this input, what does the screen say" was pushed into the pure model and
IS covered; the JSX is not. **A live browser pass is owed** — and it is owed on top of the C1–C8 pass
that was already outstanding.

---

## Slices D12–D14 (2026-09-09) — direction gets its own column, and the summary gets two bands

Three owner rulings, one of which REVERSES a D8 placement decision from the day before.

### D12 — the `Paid`/`Received` marker moves OUT of the Amount cell into a `Direction` column

⚠️ **SUPERSEDED 2026-09-14:** the column was removed again once the direction tabs (#1264) shipped; the Amount cell is coloured by direction instead. See *The screen*.

⚠️ **THIS REVERSES D8's PLACEMENT, NOT ITS SUBSTANCE.** D8 put the marker inside the amount cell and
had to lead the figure with it, because "Received" is wider than "Paid" and a trailing marker shifts
each row's digits by a different amount, destroying the `tabular-nums` column. **The owner moved the
marker to its own column, so that constraint is gone with it** — the Amount cell is a plain figure
again and `AmountCell` was deleted rather than left as a component whose docstring described
behaviour it no longer had. **The `amount` column entry is byte-unchanged** (title, `get`,
`filter: "range"`, `align`, width).

⚠️ **A `filter: "facet"` COLUMN NEEDS *THREE* REGISTRATIONS OR IT FAILS SILENTLY** — the column entry,
the frontend `SERVER_FACET_COLUMNS`, and the backend `_FACET_COLUMNS`. Miss the second and the funnel
draws, "Clear filters (1)" appears, and the row set never moves. That is the slice Q1 defect
("the 'Settled via' column rendered an em dash on all 849 settled rows while the summary beside it
reported 843") arriving from the other direction. A test caught it here; nothing else would have.

⚠️ **THE FACET IS THE DERIVED TWO-VALUE LABEL, NEVER THE RAW COLUMN.** Registered as an EXPRESSION
(the map already held a correlated subquery, so this is an established shape):
`CASE WHEN TRIM(r.direction) = 'Credit' THEN 'Received' ELSE 'Paid' END`.
The stored field has THREE values — `Debit`, `Credit` and **blank** — while the screen shows TWO
badges. On the raw column the funnel grows a **third, unlabelled option**, and a `Debit` tick
**silently drops every blank row whose own badge reads `Paid`**.
⚠️ **MEASURED 2026-09-09: the live table holds `Debit` 894 / `Credit` 5 / blank 0 — raw and derived
are INDISTINGUISHABLE on production data today. That is exactly why the raw form would have shipped
green and broken later.** The tests PLANT the blank row for that reason; a test that passes because
the failing case is absent proves nothing. One expression serves both the `IN (...)` WHERE and the
`SELECT DISTINCT` funnel read, so what is offered and what is matched cannot drift.

⚠️ **THE `TRIM()` IS THE MIRROR, NOT TIDINESS — AND IT WAS MISSING WHEN THE SLICE FIRST LANDED.**
`status.is_received_direction` is `(direction or "").strip() == "Credit"`, and the client's
`isCreditRow` trims for the same reason (D5 named that rule precisely because four untrimmed copies
had drifted). Without `TRIM`, a `" Credit "` row renders a **Received** badge and is filed by the
facet under **Paid** — so ticking `Received` **hides a row whose own badge says Received**, and the
summary band counts it on the opposite side from the funnel. No production row carries padding, so it
would have shipped green and stayed green. Caught by a cross-file review of the two spellings, not by
a suite. Pinned by `test_a_PADDED_credit_is_Received_on_both_sides_of_the_wire` and by
`test_the_facet_agrees_with_the_python_predicate_on_every_stored_spelling`, which asserts through the
REAL endpoint rather than re-implementing the `CASE` in Python — a test that re-spells the rule to
check the rule passes whenever the two spellings match each other, which is not the question. **Both
were verified RED against the untrimmed expression.**
⚠️ Widening that fixture broke two sibling pins that hardcoded "exactly one credit row"; they were
**widened to a set**, via a single `CREDIT_ROWS` accessor, so planting another spelling later carries
the expectations with it instead of leaving a stale literal.

⚠️ `get` RETURNS THE DERIVED LABEL, and that is **not** a breach of the `shortReference` rule. That
rule forbids a *display transform* reaching `get` (which feeds sort, the funnel, the facet values and
the CSV). Here the two-value label IS the column's value, and the CSV must read `Paid`/`Received`,
never a blank.

### D13 — Vendor / Description widens to 24 / 72

`VENDOR_DESCRIPTION_WRAP_CHARS` 16 → **24**, `VENDOR_DESCRIPTION_MAX_CHARS` 48 → **72**. The 72 still
measures the **description alone**.
⚠️ **A WIDTH REBALANCE WAS REQUIRED, NOT OPTIONAL:** 24 chars at `text-sm` is ≈168px against a 164px
content box. `RECORD_COLUMNS` moves `vendor` 180→**220px** and `record` 210→**190px** (it lost its
document id at D11, so it had the room to give). Sum **850px** against the unchanged pinned cap of
876; the test now pins the sum exactly as well as the cap.
⚠️ **TWO TESTS WOULD HAVE GONE ON PASSING WHILE TESTING NOTHING** — `"Site wiring materials"` (21
chars) no longer wraps at 24, and the hard-break token `SUPERCALIFRAGILISTIC` (20 chars) now *fits*
inside 24. Both were inverted, and the token test now pins `token.length > WRAP_CHARS` so it cannot
silently decay again the next time the width moves.

### D14 — the summary becomes two bands (owner ruling)

`PAID OUT` and `RECEIVED`, each holding **Total · Settled · Still open**, with **Decided shared**
below. ⚠️ **WHEN ONLY ONE DIRECTION HOLDS ROWS THE BAND HEADERS ARE DROPPED AND TODAY'S FLAT ROW
RENDERS, UNCHANGED** (owner ruling) — every import staged to date is debit-only, so this is the
common case, and a `PAID OUT` heading over the only band is noise implying a missing section.

⚠️ **ONLY *STILL OPEN* IS A NEW FIGURE. SETTLED IS NOT RE-DERIVED.** `settled_by_direction` already
provides it **with the per-ledger breakdown lines the card renders**; a second tally-derived settled
figure would be two keys totalling the same money — the thing this feature's rules forbid. The four
new keys are `open_paid_rows` / `open_paid_value` / `open_received_rows` / `open_received_value`,
from a `by_status_direction` dict filled **in lockstep with the existing `by_status` bucket** and
**summed over `OPEN_ROW_STATUSES`, never subtracted** (the rule `open_value` already states). They
reach the wire with **zero change to `review.py`** — `_jsonable_summary` is generic.

⚠️ **THE BAND'S THREE CARDS COME FROM TWO DIFFERENT QUERIES, SO THE RECONCILIATION WAS MEASURED
BEFORE THE PANEL WAS BUILT, NOT ASSUMED.** `settled_&lt;dir&gt; + open_&lt;dir&gt; == &lt;dir&gt;_total`, verified
live across the whole system **and all 19 imports**: paid `146 + 95 = 241` rows /
`3,798,616.00 + 5,853,190.00 = 9,651,806.00`; received `0 + 5 = 5` / `0 + 4,268,880.20 = 4,268,880.20`.
**A band whose three cards do not add up is worse than no band.**

⚠️ **A DIRECTION WITH ROWS BUT NOTHING SETTLED RENDERS "nothing settled yet", NOT `₹0`** — the server
SUPPRESSES that `settled_by_direction` block, and manufacturing the zero would be the panel counting,
which its docstring forbids. This is the live Received case today (5 rows, 0 settled). Total equalling
Still open is the reader's own proof. Making it a hard `₹0` means the SERVER zero-filling the block in
a band context, not the client inventing it.
⚠️ The flat-row fallback also fires when a settled block names an **unknown** direction: the flat row
renders such a block verbatim, but a band looks blocks up BY NAME and would silently drop it.
⚠️ `Decided` is built ONCE and used by both layouts, so the two cannot drift.

### Test state

| Suite | Result | Baseline |
|---|---|---|
| `services/outflow_import` (pure) | **811 OK** | 800 |
| `api…test_review` | **237 OK / 1 skip** | 227 / 1 |
| `api…test_expenses` | 45 run, **2 failures — PRE-EXISTING**, both in `HEAD` | same 2 |
| `api…test_approved` / `test_upload` / `test_inflows` / `test_cashbook_*` | 29 / 76 / 44 / 34 / 13 OK | unchanged |
| frontend `vitest` (whole repo) | **3262 passing / 87 files** | 3250 / 87 |
| `tsc --noEmit` | **0 errors** under `src/pages/outflow-import/` and on `OutflowImportBatch.ts` | — |

Live end-to-end: the funnel offers exactly `['Paid', 'Received']`; ticking Paid returns 241 and
Received 5; both ticked returns 246, equal to the unfiltered total — a partition.

⚠️ **NONE OF THE RENDERING IS COVERED BY A TEST** (`vitest.config.ts` is `environment: "node"`,
deliberate). The band/flat fork especially is a render decision inside a component and is
structurally untestable here. **The live browser pass is owed, and now larger.**

### ⚠️ Found, not fixed — the `direction` doctype description is stale

`Outflow Import Row.direction`'s description says a gateway export "stages blank". `parser
._CASHFREE_COLUMNS` maps the amount through `_StatesWhenPopulated(..., label=DIRECTION_DEBIT)`, so a
Cashfree row stages **`Debit`** today — which the 894/5/0 live split confirms. **The RULE is
unaffected** (blank is still possible, from a Cashbook top-up or a both-columns-filled ICICI row, and
must still never read as Debit), so nothing in code changed. Correcting the description is the
root `CLAUDE.md` sanctioned description-only exception and **requires a `bench migrate`** — left for
the owner rather than done silently.

---

## Slices D15–D17 (2026-09-09) — three small corrections, two of them to sentences rather than code

### D15 — the `Decided` tile is REMOVED (owner ruling, for a cleaner panel)

It rendered `decided_percent` over `decided_rows of total_rows settled`. Nothing replaced it: Settled and
Still open are the two halves of that ratio and sit side by side, so the fact stays legible.

⚠️ **`decided_rows` / `decided_percent` ARE STILL DERIVED AND STILL ON THE WIRE, deliberately.** They
carry their own load-bearing rule in `derive_import_summary` — Skipped rows leave `total_rows`, so
`decided_rows` is SETTLED ONLY or the percentage could exceed 100 — and that rule is worth keeping
proven whether or not a tile shows it. **A screen dropping a figure is not a reason to stop computing
it; deleting the keys would take their tests with them.**
⚠️ The tile-count arithmetic moved in the same edit (`+ 2` → `+ 1`). A stale count would not error —
it would ask for one more column than there are tiles and stretch the row.

### D16 — "Re-run reaches N open imports" described ONE action while the button did TWO

⚠️ **THE ENGINE WAS ALREADY CORRECT, AND THE FIRST ANSWER TO THIS REQUEST WAS TO CHANGE NOTHING.**
The ask was to stop the matcher running on ICICI statements. `match_batch` **already forks above
everything** on `source_has_settlement_path`: such a batch never loads a settlement pool and never
calls `match_row` — it runs the duplicate guard and returns. There was no matcher work to remove and
no wasted pass to save. **What was wrong was the caption**, which counted a bank statement
identically to a gateway one and so named the wider action for every statement in the set — the
"button 688, table 893" failure this very sentence was written to prevent, arriving from a third
direction.

⚠️ **THE DUPLICATE GUARD IS KEPT (owner decision, re-affirming Q31a).** Excluding ICICI from Re-run
outright would have dropped it, and it is not idle: it compares each row's bank reference against
already-`Paid` payments, a set that grows all day as people tick payments by hand, so a duplicate
invisible at import time surfaces only on a later re-run.

`_imports_in_scope` now ships **`has_settlement_path`** per batch. ⚠️ **THE DERIVED BOOLEAN, NEVER
`b.source`** — the rule has an owner and the fork reads the same function, so the caption and the
fork cannot come to disagree about a source. Handing the client the string would put a second copy of
"which sources match" in the frontend, free to drift the day a fourth source lands. ⚠️ A legacy batch
answers `""`, which `source_has_settlement_path` treats as HAVING a path — stated because the default
decides the caption too: such a batch is a gateway import, and calling it duplicate-checked-only
would understate the button.

Wording: `Re-run matches 2 open imports; 1 duplicate-checked only.` — and, when every statement is a
bank one, `Re-run duplicate-checks N open imports; none will be matched.` ⚠️ **That last form is NOT
silenced at a single import**, unlike the reach sentence: the single-import silence rule is about
REACH, and this sentence is instead the only thing on screen saying the button will not match at all.
⚠️ **A FINISHED bank statement counts on NEITHER side** — `match_period` skips it, so calling it
duplicate-checked would name an action that does not run. ⚠️ **An ABSENT flag means MATCHED**, never
duplicate-checked: the other default would report every gateway import as doing almost nothing.
⚠️ The tooltip keeps its **whole list** and qualifies it — a bank statement IS touched, so dropping
its name would understate the reach, which is the opposite of that sentence's job. Only the VERB was
wrong. A regression pin asserts the gateway-only wording is byte-identical to before the split.

### D17 — a settled expense linked to a tab it could not be in

The Outcome column's expense link went to the bare list page, landing on each page's **default** tab
— which is role-based and **never `Paid`**: `Requested` for most users, `Approved` for an Accountant.
A settled expense is `Paid` by definition, this import having just written it, so the reviewer was
sent to a tab that provably could not contain it, with nothing on screen explaining the empty table.
**Exactly the defect the payment branch beside it already records finding live.**

Both lists read a namespaced status param documented in their own files as supporting an external
deep link — `pe_status` (`ProjectExpensesList`) and `npe_status` (`NonProjectExpensesPage`) — so the
href now carries it.

⚠️ **THE TAB FOLLOWS `settled`; IT IS NOT HARDCODED TO `Paid`.** A SUGGESTION has settled nothing and
its expense is still `Approved` (`SETTLEABLE_STATUSES` is Approved-only), so pinning `Paid` would
reproduce the same defect pointing the other way. Verified RED: hardcoding it fails three tests.
⚠️ **`exact` STAYS `false`, AND THE TAB DOES NOT CHANGE THAT.** `exact` means "this lands on the
record". Neither table has the id in its searchable fields (`PE_SEARCHABLE_FIELDS` /
`NPE_SEARCHABLE_FIELDS` cover description, type, vendor, amount — never `name`) and there is no
`/expense/:id` route, so the reviewer still arrives at a filtered LIST. **Narrowing the tab must not
be mistaken for pinpointing the row**; making it exact means adding the id to those two lists, which
is a visible change to two other pages' search dropdowns and was NOT done here.
⚠️ The param keys are pinned as literals **because they are a contract with another module** — they
are namespaced there precisely so they cannot collide with a project page's own `?tab=`. A rename
there would silently strand this link on the default tab, so it must break a test here.

### Test state

| Suite | Result | Baseline |
|---|---|---|
| `services/outflow_import` (pure) | **811 OK** | 811 |
| `api…test_review` | **239 OK / 1 skip** | 237 / 1 |
| frontend `vitest` (whole repo) | **3275 passing / 87 files** | 3262 / 87 |
| `tsc --noEmit` | **0 errors** in `src/pages/outflow-import/` + `OutflowImportBatch.ts` | — |

⚠️ The 22 `tsc` errors under `ProjectExpenses` / `NonProjectExpenses` are **PRE-EXISTING** — those
files were READ for their param contract and never edited (`git status` shows them unmodified).

---

## The selector split and the fan-out seams (2026-09-10) — SHIPPED, BROWSER-VERIFIED 2026-09-11

✅ **SHIPPED.** Everything this section describes was built and passed an 18-step browser walk plus a
final re-test (spec #1236 and walk #1245, both closed; the walk record is `docs/browser-walk-1245.md`).
This section was written *before* any of it was built, and its banner said so — that banner is retired
here because it stopped being true. The measurements below are kept because several decisions rest on
them. The authority for WHAT was built remains **`docs/adr/0020-one-transfer-many-payments.md`
§ Amendment B**, and each slice's as-built detail sits in the sections the implementing sessions added.

### The one-line version

The fan-out arithmetic (ADR-0020) is sound. Every defect found was at a **seam** where it met a
pre-existing flow, and every one of them was invisible to the branch's own suites — which is the
standing rule in root `CLAUDE.md` doing exactly what it says: *"A test on each side of a boundary is
not a test of the boundary."*

### Measured facts — expensive to re-derive, cheap to record

All measured against the live `localhost` DB on 2026-09-10.

| Fact | Value | Why it mattered |
|---|---|---|
| `Partially Allocated` rows in existence | **1** of 2,511 | killed the batch-exemption decision outright (Amendment B6) |
| Batches: total / open | 79 / 16 | |
| Batches where every remaining active row is partly allocated | **0** | the "true no-op" case is unreachable |
| Batches reading `Partially Settled` with NO partly-allocated row | **15 of 16** | the status is driven by SKIPPED rows, with no threshold |
| Settled bank rows settling against an EXPENSE | **236 of 574 (41%)** | the Split control is inapplicable on a large share of rows |
| Rows whose candidate pool mixes ledgers | **44 of 44** | the pool is never ledger-scoped |
| Open rows giving NO amount signal in any ledger | **26 of 44** | so the control cannot be hidden by inference |
| Multi-leg rows in production | **2**, both created 2026-09-10 | fan-out has no production history yet — it is all test data |
| Cashfree rows with a blank `bank_reference_no` | **61** (not 17) — **all `Skipped`** | the blank-`utr` defect has ZERO live instances |
| Blank-`utr` payments among 344 settled legs | **0** | |
| Distinct `reference_id` values across 2,237 Cashfree rows | **523** | `reference_id` is NOT unique |
| Settled Cashbook expenses carrying the wallet `transfer_id` | **222 of 222** | Cashbook is already remedied, differently |

### Load-bearing things a future reader will otherwise get wrong

- **Routing must read INTENT, not tick count.** A single tick on a fresh row went to `settle_row`
  and its whole-transfer guard, so a first-leg-then-second-leg workflow had no path. The mode radio
  is the fix, and Split ALWAYS routes via `allocate_row` — even a full-amount tick. ⚠️ The reason
  once given here, "`settle_row` writes no leg", is FALSE (corrected at #1271): `settle_row` writes
  a leg too (`record_settlement`). The two paths differ in their GUARD (whole-transfer vs
  remainder) and in slice X1's amount rewrite, which a reversal cannot put back (Ruling O).
- **`bar.over` and the part-payment detour fire on the SAME band.** `SETTLE_WINDOW` and
  `AMOUNT_TOLERANCE` are literally the same constant, so a Confirm gate on `bar.over` made the
  TDS / part-payment detour unreachable from the product. Narrow the gate to the allocate path; do
  not delete it. `legsUnknown` is a separate, innocent concern.
- **The refusal on a partly-allocated row must stay on THREE callers** — `settle_row`,
  `settle_row_partial` and `create_expense` — because all three write the whole transfer amount and
  nothing downstream is leg-aware. It is unpinned by any test. On the two INFLOW callers it is dead
  code (credit rows can never become partly allocated) and stays, with a comment.
- **`search_settleable_records` derives its comparison amount at ONE line**, and every consumer
  below takes it as a parameter. The "ten sites" framing over-states the work by an order of
  magnitude.
- **`get_row_candidates` re-runs the matcher LIVE with no frozen guard**, on every dialog open. It
  is the one matcher-shaped surface a partly-allocated row can reach. Suppress its marker
  client-side; do NOT make it remainder-aware (the ranker is test-pinned out of the matcher).
- **A full reversal returns the row to `Matched`/`Mismatched` and every gate unlocks for free** —
  verified in code, in an existing test, and on live row `OFR-26-002185`. The status is RE-DERIVED,
  never restored. There is no stuck-row trap.
- ⚠️ **`inflows.py` was BROKEN by the Task 3 status-derivation commit** — 44 tests, 3 failures,
  4 errors — and `create_non_project_receipt` lost its only duplicate guard as a result. Live blast
  radius zero (no credit rows exist). Fixed first. See Amendment B7.
- ⚠️ **The blank-reference field must be WRITE-ONLY, and FIVE surfaces must never read it** —
  `normalize_reference`, `candidates._payments_by_reference`, `matcher.match_by_reference`, the
  parser's stored `normalized_reference` column, and `reference_guard.assert_reference_is_free`.
  The last is the one earlier notes missed, and given `reference_id`'s non-uniqueness it is where a
  mis-wire bites first.

### Verification shape

⚠️ **Most of the frontend half is STRUCTURALLY untestable here** — nothing pins `confirmDisabled`,
and this repo has no DOM environment (`frontend/CLAUDE.md`, deliberate). A green suite proves
nothing about the mode radio, the narrowed gate or the error copy. The honest verification is a live
browser A/B: revert, reproduce, restore, re-verify. The manual walk lands at the end of the mode-split
slice, **except** the two-browser concurrency check, which exercises the Amendment A1 server lock and
is pulled forward.

⚠️ **A baseline is only as good as its coverage.** The branch's gate was *"no NEW failures vs BASE"*
and the recorded baseline named `test_expenses` and `test_settle_payment` as though complete.
`test_inflows` was never run, and that is how B7 shipped unnoticed.

---

## Slice 0 (2026-09-10) — the inflow row-status regression, repaired; and the branch baseline, measured

**AS-BUILT.** Issue #1238, ADR-0020 § B7 + B7a. The first slice of the selector-split spec above.

### What was wrong, and what it took to fix

`inflows.py` never referenced `refresh_row_allocation`, because the commit that moved the `Settled`
flip out of `record_settlement` predates nothing in that module — it simply missed it. Both credit
endpoints wrote their leg and then wrote no status at all, so a recorded credit stayed `Mismatched`.

**Two changes, and the second is the one a reader will not predict:**

1. `create_inflow` and `create_non_project_receipt` each call
   `refresh_row_allocation(staged.name, actor, result)` immediately after `record_settlement`,
   **inside the savepoint** — the same shape as all five outflow call sites. `result` is passed so
   `allocation_note` renders **"Recorded"** rather than "Settled": both credit paths CREATE their
   record.
2. `allocation.allocated_of` now sums **`abs(target_amount)`**. See ADR-0020 § B7a for the full
   reasoning. The short version: a non-project receipt's leg is legitimately NEGATIVE (it writes a
   negative `Non Project Expense`) while a row's amount is a MAGNITUDE by ADR-0016's explicit
   decision, so a signed sum made `remaining_of` read `2X` and pinned every recorded receipt at
   `Partially Allocated` for ever — taking the duplicate protection down with it, since that
   protection IS the status flip. `abs()` is a no-op on every outflow path (all legs are positive by
   construction), so it is a units fix, not a loosening.

The duplicate protection returns as a **consequence**: `_load_settleable_row` refuses a row already
reading `Settled`, so `create_non_project_receipt` — which by design had no duplicate lookup of its
own (closed at #1260, see the end of this doc) — is once again callable exactly once per staged row. The module header's claim is true again.

### ⚠️ The honest baseline — every suite in the area, measured both sides

Run per module, `bench --site localhost run-tests --module <mod>`, against the live `localhost` site
on 2026-09-10. **29 modules, 1,556 tests.** This replaces the recorded baseline that named two
suites as though the list were complete.

| | Before slice 0 | After slice 0 |
|---|---|---|
| Modules failing | **2** | **1** |
| `api.outflow_import.test_inflows` | 44 tests — **3 failures, 4 errors** | **44 OK** (2 skipped) |
| `api.outflow_import.test_expenses` | 45 tests — **2 failures** | 45 tests — **2 failures** (unchanged) |
| Every other module (27) | OK | OK |
| `services.outflow_import.test_allocation` | 35 OK | **38 OK** (+3 new sign pins) |

**No new failures. Seven fixed.**

⚠️ **The two surviving `test_expenses` failures are PRE-EXISTING and unrelated to this branch, and
the spec mis-stated their cause.** They are NOT "a hardcoded project fixture whose tendering status
refuses payment creation" — they are `test_a_requested_project_expense_is_refused` and
`test_a_requested_non_project_expense_is_now_refused_too`, both failing with `WrongStatusError not
raised`. Cause: `_make_expense(..., status="Requested")` plants an expense at the open row's own
amount, and the expense doctype's create-time ladder **auto-approves anything at or below
`AUTO_APPROVE_LIMIT`** — so the planted expense is `Approved` by the time the settle runs, and the
settle is correctly allowed. It is **data-dependent** on which row the fixture picks. Fixing it is
not this slice's business; naming it correctly is.

⚠️ **Four of the seven `test_inflows` failures were CASCADES, not independent defects**, and the
cascade is worth knowing because it will recur. `_next_credit_row` filters on
`row_status not in ("Settled", "Skipped")`. A row that never flips is never consumed, so every test
in the class recorded against the SAME row — and the second one hit the duplicate guard, reporting
"already recorded" rather than the missing flip. **A fixture that consumes rows by status turns one
status defect into a suite-wide failure that names the wrong cause.**

### Tests

- `services.outflow_import.test_allocation` — three new pins on the pure side: a negative leg counts
  as the money it moved; a recorded receipt leaves `remaining_of` at zero, `is_fully_allocated`
  true and `status_for_allocation` at `Settled`.
- `api.outflow_import.test_inflows` — **not modified except for one stale comment.** Its
  `test_the_row_flips_to_settled_and_gets_a_match_record` (both classes) and
  `test_a_settled_row_cannot_be_recorded_twice` already crossed the boundary and were already red;
  green is the gate, exactly as the spec asked. The corrected comment used to claim the leg amount
  "is NOT summed anywhere" — true when written, stale the day status became derived.

---

## Slice 1 prefactor (2026-09-10) — the single-select picker is restored, the fan-out moves out, and the decision model keeps BOTH pick fields

**Issue #1240** (parent #1236, ADR-0020 Amendment B § B3). **No user-visible change**, deliberately:
this is the "make the next change easy" half of slice 1, landed before the mode radio so the risky
part can be reviewed on its own.

### What moved, and the proof that nothing else did

| File | Change |
|---|---|
| `components/SettleableRecordTable.tsx` | **restored to `develop`** — the single-select `<input type="radio">` picker, byte-identical apart from one added docstring paragraph naming its twin |
| `components/FanOutRecordTable.tsx` | **NEW** — the multi-select checkbox table Task 7 had converted `SettleableRecordTable` into, moved out verbatim. Diff against the pre-change file: the header path comment, the exported name, one `@see` word, and one added docstring paragraph. Nothing else. |
| `components/DecisionDialog.tsx` | one import site + one JSX site repointed; `RecordPicker` is otherwise untouched and still renders the fan-out table, which is what makes this invisible on screen |
| `outflowTableModel.ts` | `RowDecision.linkTo` restored beside `linkTargets`; new `decisionLinkKeys`; `isConfirmable` + `decisionOrigin` read through it |
| `OutflowMasterPage.tsx` | `settleOne` builds its `targets` through `decisionLinkKeys` instead of reading `linkTargets` |

⚠️ **THE DUPLICATION IS SANCTIONED AND MUST NOT BE CONSOLIDATED** (owner ruling, the same one
`GridColumnFilter` carries against `RateMasterDataViewer`'s `ColumnFilter`). Task 7 converted the
single-select table **in place**, which is why the dialog ended up with no way to offer the ordinary
one-record settle at all. Merging the two behind a `multiple` flag would put the control that decides
where money is written behind a boolean, and would re-couple two things that are free to diverge: the
fan-out side is payments-only, ranks against a REMAINDER rather than the transfer, and withholds rows
its endpoint would refuse. None of that belongs in the ordinary settle.

### ⚠️ `decisionLinkKeys` — the one reader, and why a field read is the trap

`RowDecision` now carries **both** pick fields, optional: `linkTo` (Normal, a bare name under
`target`'s ledger) and `linkTargets` (Split, whole `recordKey`s). **The readers of those fields serve
the BULK "confirm all matched" path, which has no dialog and therefore no mode** — so neither field
can be read directly:

- reverting a reader to `decision.target && decision.linkTo` **rejects every fan-out decision**
  (`decisionOrigin` stopped comparing `target` at Task 7, and the fan-out picker clears `target` on
  every tick);
- leaving it at `linkTargets` alone **rejects every Normal decision** once the mode radio lands.

All three readers — `isConfirmable`, `decisionOrigin`, `settleOne` — now normalise through
`decisionLinkKeys` first. `decisionOrigin` compares normalised **key sets**, never field against
field, so a person picking the suggested record in Normal mode (`linkTo`) still reads as
`suggested` against a suggestion banked as a `linkTargets` singleton.

⚠️ **PRECEDENCE + THE WRITER CONTRACT, which are one rule in two halves.** A non-empty `linkTargets`
wins; `linkTo` speaks only when nothing is ticked. That is safe **only** because each picker owns one
field and clears the other. The fan-out picker now clears `linkTo` on every tick and on Clear
selection (added here). **The Normal picker must clear `linkTargets` on every pick** — a seeded
decision arrives carrying `linkTargets`, so a Normal picker that forgets would settle the machine's
old record instead of the person's new one, silently and with the right record named on screen.

`suggestedDecision` is deliberately **unchanged** — it still emits the `linkTargets` singleton, and
its two `toEqual` pins stay byte-green. Making it emit both fields would have been the other way to
fix `decisionOrigin`; normalising at the reader keeps one shape being produced and two being accepted.

### Tests

`outflowTableModel.test.ts` +10 (380 → 390). A new `decisionLinkKeys` block (both shapes, the
half-written and non-settleable-`target` cases, the emptied Split selection, and both precedence
directions), plus the Normal shape added to the `isConfirmable`, `decisionOrigin` and `seedDecisions`
blocks — the last of which pins that a `linkTo: null` clear is not re-seeded, the mirror of the
already-pinned empty-`linkTargets` clear.

**Measured both sides.** `src/pages/outflow-import/`: 567 → **577**, all green. Whole frontend suite:
baseline **3431 passed / 1 failed**, after **3441 passed / 1 failed** — the same failure both sides,
`POAdjustment/writeOffControl.test.ts > mirrors the sibling admin predicates`, a **5 s timeout on a
test that takes ~2.1 s alone**: a load flake under 90-file parallelism, not a regression. `tsc` over
`src/pages/outflow-import/`: **0 errors** (the repo carries many pre-existing errors elsewhere).

⚠️ **The two browser acceptance criteria are NOT met by this record.** Bulk "confirm all matched" on
an ordinary row, and the existing fan-out flow, are React semantics with no DOM test environment in
this repo — they are verified by a live walk, and that walk needs a signed-in session. What IS
established here is that the fan-out table is byte-identical to its pre-move self, that the dialog's
only behavioural diff is two `linkTo: null` writes on a field nothing reads yet, and that every
decision shape the app can currently produce normalises to exactly what the old field reads returned.

### The review of this prefactor — three taken, one refused

⚠️ **Every finding was about the CONTRACT this slice leaves behind, not about the code it ships.**
The reviewer independently confirmed the move is verbatim and the normalisation byte-equivalent for
every decision shape the app can currently produce. That is the shape a good prefactor review takes:
the risk is not in what runs today, it is in what the next slice inherits.

1. **`Clear selection` was gated on `linkTargets.size > 0`** — byte-equivalent today, but once the
   Normal picker lands its pick leaves `linkTargets` empty, the control stops rendering, and **a
   `<input type="radio">` cannot be un-ticked by clicking it**: no way back to undecided, while the
   bulk bar still counts the row as ready against a record the reviewer rejected. Now gated on
   `decisionLinkKeys(decision).size > 0`.
2. **The prune effect is a THIRD writer of `linkTargets`, and it is not a picker** — it rewrites the
   set when a ticked record leaves the approved pool, and never touched `linkTo`. If it prunes to
   empty, a leftover `linkTo` becomes the effective pick with nothing on screen showing it. It now
   writes `linkTo: null` too. **The writer contract has to hold for every writer, not just the two
   that look like pickers.**
3. **A new pin was banking a shape the server refuses** — `isConfirmable` on a `Partially Allocated`
   row with a `Project Expenses` `linkTo`. A single tick on that status routes to `allocate_row`,
   which refuses every non-payment target; the fan-out picker withholds those rows via
   `tickAllowedForFanOut`, but a single-select picker has no equivalent. The pin now uses a payment
   and says in its own comment that **the Normal picker owes that withholding when it lands**.

⚠️ **REFUSED, DELIBERATELY: `<tbody role="radiogroup">` in `SettleableRecordTable`.** It overrides
the implicit `rowgroup` role and drops table semantics for assistive tech, and the native
`name="settleable-record"` grouping already supplies the group — a real defect. But it is
**pre-existing on `develop`**, and the whole value of this slice rests on the restored file being
provably its pre-branch self: the diff against `develop` is comments only, which is the evidence that
no post-Task-7 fix was silently reverted with it. Trading that for an a11y correction is the wrong
exchange **in this slice**. It is a standalone fix, and the checkbox twin carries the same defect as
`role="group"` — fix both together or neither.

### The browser walk — run 2026-09-10, signed in as Administrator, against the worktree on :8081

⚠️ **A SECOND VITE ON :8081 IS THE WAY TO WALK A WORKTREE WITHOUT DISTURBING THE OWNER'S :8080.**
The devcontainer publishes 8000-8005, 8080, 8081, 9000, 9001, so a worktree can serve itself:
`docker exec -w <worktree>/frontend -e NODE_OPTIONS=--max-http-header-size=8192 <container>
./node_modules/.bin/vite --host 0.0.0.0 --port 8081 --strictPort`, after symlinking the worktree's
`frontend/node_modules` at the main checkout's (the host copy is linux-arm64 and cannot run vite).
Cookies ignore port, so the session is shared with :8080. ⚠️ **`/login` renders BLANK on a cold
load; `/` redirects to it and renders** — do not read the blank page as a broken build.

**Verified on the seeded `ZTEST` fixture world, WITHOUT confirming anything:**

| Reader changed | What was observed |
|---|---|
| `isConfirmable` (`linkTargets`, open row) | ticking one record on `ZTEST Bank Match Co` ₹44,393 armed the footer button |
| `isConfirmable` (`Partially Allocated`) | `ZTEST Fanout Traders` ₹1,00,000 with ₹40,000 + ₹25,000 legs: ticking the ₹35,000 record armed **"Allocate 1 record · completes this transfer"** — the remaining-balance arithmetic intact |
| `decisionOrigin` | the row's Outcome cell flipped to the **Decided / Review** badge on tick, and back on untick |
| `decidedRows` (**the bulk path, which has no dialog**) | selecting the decided row raised the bar reading **"1 selected · 1 decided"** with **"Confirm 1 decided"** enabled |
| the moved `FanOutRecordTable` | checkbox table, 52 records, `off by ₹X` marks, the verdict line, and `disabledKeys` still **dimming the `Project Expense` rows** on the partly-allocated row |
| review fix 1 (`Clear selection` on `decisionLinkKeys`) | rendered on the first tick and cleared every tick, the badge and the button |

Console across the whole walk: **one** exception, the pre-existing `index.html` jinja placeholder
(`frappe.boot = {{ boot }}`, line 32) that any vite dev server raises because it serves the RAW
template — it fires identically on :8080. No React errors.

⚠️ **WHAT THE WALK DELIBERATELY DID NOT DO: click Confirm.** `settleOne`'s target-building is the one
changed reader a click would exercise, and **a whole-transfer settle cannot be reversed from the
screen** — irreversible even on fixture data. (⚠️ Corrected at #1271: the reason is NOT that
`settle_row` writes no leg — it writes one — but that the screen offers Reverse only on a
`Partially Allocated` line, never a `Settled` one.) The
evidence standing in its place: the "1 decided" count the bar shows comes from the SAME
`decisionLinkKeys` call `settleOne` builds its `targets` from, and the swap it replaced
(`decision.linkTargets ?? []`) returns the identical Set for every shape the app can produce today.

---

## The Confirm gate is a pure predicate returning a REASON (#1239, prefactor — 2026-09-10)

**No user-visible change.** The rule deciding whether Confirm is available moved out of
`DecisionDialog` and into `allocationView.confirmGate`, the module that already owns the allocation
view's pure logic. It was an inline OR-expression in the footer:

```ts
busy || !isConfirmable(row, decision) || (isLinkDecision && (bar.over || legsUnknown))
```

which this repo has **no way to test where it sat** — there is no DOM environment, by deliberate
choice (`frontend/CLAUDE.md`) — and that is how it survived four review passes while making the
part-payment and TDS-deduction detours unreachable from the product (#1236 defect 1). The narrowing
that fixes that is a later ticket; this one only moves the rule somewhere a test can see it.

### It returns a reason, not a boolean, and the reason is ONE value with the message

`ConfirmGate` = `{ reason, balanceReason, balanceMessage }`. The gate and the sentence beside it
used to be derived at two different places — the gate in the footer, the wording as two separate
JSX conditions in the balance bar — with nothing tying them together, so a change to one could
silently stop describing the other. One call now answers every part, and a test asserts
`reason === balanceReason` whenever the balance is what disables. **Do NOT re-derive any of them
from `bar.over` / `legsUnknown` at a render site.** THREE readers take it: the button's `disabled`,
the bar's branch + text, and the button's LABEL (whose completion claim used to read raw
`legsUnknown`).

⚠️ **THERE IS DELIBERATELY NO `disabled: boolean` ON `ConfirmGate` — the button reads
`gate.reason !== null`.** A convenience projection is exactly what lets a caller take the boolean
and never consult the reason, which is the "bare boolean" shape this ticket exists to remove; the
requirement is that the dialog render the disabled state FROM the reason. **Do not add one back** —
the "nothing blocks" test is a WHOLE-OBJECT `toEqual`, so it goes red if anyone does.

⚠️ **`reason` IS TOTAL, which is why `busy` and `decision-incomplete` are members** even though
nothing on screen says either out loud today (neither had a message before this change, and this is
a prefactor with no user-visible change). Without them `reason` would read `null` — "Confirm is
available" — on a row where the button is plainly dead, and the narrowing ticket needs to know WHICH
blocker won in order to narrow the right one. Branch ORDER is precedence and nothing else: every
branch yields the same `reason !== null`, because the expression this replaced was a plain OR.

⚠️ **`balanceMessage` IS NOT ONE SHAPE, and the caller still asks WHICH reason before rendering it.**
`balance-unknown` is a standalone sentence filling the whole bar (with no balance to print, there is
nothing for a figure to sit beside); `over-allocated` is a trailing fragment that follows the
figures, em dash included. Both are the pre-change strings, byte-for-byte.

`ConfirmGateReason` is `busy | decision-incomplete | balance-unknown | over-allocated`, in that
precedence. `balance-unknown` outranks `over-allocated`, matching the bar's own short-circuit — an
over-tick measured against a balance nobody has read is not a fact worth reporting.

### ⚠️ `balanceReason` is DELIBERATELY NOT GATED ON `balanceGoverns`, and that asymmetry is the design

`disabled` respects which path is being confirmed (`balanceGoverns`, today `isLinkDecision`);
`balanceReason` does not. A `Partially Allocated` row whose reviewer has opened the "create a new
expense" card still has legs nobody has read yet, and the bar must keep saying so — collapsing the
two would print a confident `allocated ₹0 · left ₹<the whole transfer>` there, which is the exact
false-confidence defect **review fix 1** removed. Both still come out of ONE call, which is what
stops the gate and the message disagreeing.

`balanceGoverns` is an INPUT, not a constant: the narrowing ticket will pass "the allocation endpoint
is the one being called" (reusing `chooseSettleEndpoint`) with no change to this module.

⚠️ **THE ONE THING STILL ALLOWED TO READ `legsUnknown` RAW IS THE BAR'S VISIBILITY**
(`canLinkPayment && (legsUnknown || ticks > 0 || allocatedLegs.length > 0)`). That is LAYOUT —
whether the bar is on screen at all — and it is deliberately WIDER than the gate, for the same
reason `balanceReason` is: it must render on a linkable row whose reviewer has opened a
"create something new" card. Reasons and visibility are different questions; only reasons come from
`gate`.

### Pinned by

`allocationView.test.ts` — 12 new cases: a **combinatorial pin** walking all 32 input combinations
and asserting `reason !== null` equals the inline expression this replaced; a pin that
`balanceReason === "balance-unknown"` tracks `legsUnknown` on BOTH sides of `balanceGoverns` (the
equivalence the label's swap relied on); and the whole-object `toEqual` guarding against a
re-added `disabled`.

Full suite after the change: **3454 passed / 90 files**. ⚠️ `writeOffControl.test.ts` FLAKES in a
worktree on a cold vite cache — its dynamic import of `SheetPricingPage` takes ~4.8 s against a 5 s
`testTimeout`; it passes on a warm cache and in the main checkout. Not this change.
⚠️ **`tsc --noEmit` is NOT clean on this repo and never was** — 3770 pre-existing errors, of which
**0 are in `outflow-import`**, and every importer of `allocationView` lives in that folder.
`residence_check.py` is unchanged from the branch baseline (its two ✗ lines pre-date this work —
identical counts on the untouched checkout).

### The browser walk — run 2026-09-10, Administrator, worktree on :8081

Four states walked on `ZTEST Fanout Traders` ₹1,00,000 (legs ₹40,000 + ₹25,000, ₹35,000 remaining),
**without clicking Confirm** — same discipline as the walk above:

| State | What was observed |
|---|---|
| no tick (`decision-incomplete`) | `Confirm → Paid` greyed; bar neutral **`allocated ₹65,000 · left ₹35,000`** |
| tick that fits (available) | button armed, reading **`Allocate 1 record · completes this transfer`**; bar **`allocated ₹1,00,000 · left ₹0`**, neutral |
| over-tick (`over-allocated`) | button greyed, label drops the completion claim; bar RED reading **`allocated ₹1,30,100 · left ₹-30,100 — untick something before confirming`** |
| the `balanceGoverns: false` corner | selecting **Create a new expense** clears the ticks, dims the picker, and returns the footer to `Confirm → Paid` disabled **by the form** — the balance no longer governs while the bar still reports |

Console: the pre-existing `{{ boot }}` jinja placeholder exception, plus the pre-existing Radix
`DialogContent requires a DialogTitle` a11y warning already recorded above as a standalone fix. No
new errors. ⚠️ **The `balance-unknown` neutral box was NOT reproduced in the browser** — it needs the
legs fetch in flight or failed, which the fixture world does not hold still for; it is covered by
the unit test and by the branch condition being mechanically equivalent to the one it replaced.

The fitting-tick and over-tick states were **re-walked after the two-axis review's fixes** (the
button reading `gate.reason !== null`, the label reading `gate.balanceReason`) and rendered
identically, which is the point of re-walking: those fixes touched render code the first walk had
already signed off.

⚠️ **A `--port 8081` vite started through `docker exec` SURVIVES stopping the exec client** — the
process keeps running in the container and a restart then fails with `Port 8081 is already in use`.
It also keeps WATCHING, so it serves current code; verify with
`curl -s localhost:8081/src/<path> | grep <a token only the new version has>` rather than assuming
either way. Kill it with `docker exec <container> pkill -f "port 8081"`.

---

## The settlement reference, resolved once at ingest (#1244 / ADR-0020 B9 — 2026-09-11)

The last slice of the fan-out arc, sequenced last because it had **zero live instances**: 61 Cashfree
rows carry a blank `bank_reference_no`, all 61 are `Skipped`, and blank-`utr` payments in the database
were 0 of 344 settled legs. Latent, not bleeding.

### What was wrong

`settle_payment` read ONE field, `row.bank_reference_no`, and wrote it `if reference:` — **a blank
reference was a silent skip, not an error.** The row also carried `reference_id`, the gateway's own
reference, extracted since the first slice and never used. With no group id by deliberate design, a
shared reference is the only thing linking the several payments of one transfer on the Payments
screen, so the blank cost an accountant the only handle they had. It was **five write sites**, not
one — the other four already wrote an explicit `None`.

### The shape

A new **`Outflow Import Row.settlement_reference`** (Data, read-only), resolved ONCE at ingest by the
new pure leaf `services/outflow_import/settlement_reference.resolve_settlement_reference`:

| rung | value | scope |
|---|---|---|
| 1 | `bank_reference_no` | every source |
| 2 | `reference_id` | every source |
| 3 | `transfer_id` | **`sources.TRANSFER_ID_REFERENCE_SOURCES` only — today `{"Cashbook"}`** |

⚠️ **THE PER-SOURCE RUNG LIVES IN THE RESOLUTION, NEVER AT A WRITE SITE.** That is the whole point of
resolving once. The wallet's old remedy — `cashbook.py` passing `payment_ref=transfer_id` into the
EXPENSE path by hand — is exactly the per-path divergence this replaces, and it is why the PAYMENT
path stayed broken for that source: a remedy at one write site fixes one write site. Both the
`payment_ref` parameter on `create_expense_from_row` and the `utr` parameter on
`create_inflow_from_row` were **deleted** in the same change; re-adding either puts a second answer
back in the codebase, free to drift.

The third rung asks a NAMED capability question (`sources.source_transfer_id_is_its_reference`),
following that module's own stated convention. ⚠️ Its default for an unknown source is **`False`** —
the OPPOSITE of `source_has_settlement_path`'s, deliberately: that one keeps an unrecognised source on
the path it has always been on; this one declines to WRITE a value into the ledger on a source nobody
has thought about yet.

### Two ingest sites, one resolver

`upload._stage_batch` (gateway + passbook) and `cashbook._stage` (the wallet's own staging path) both
call it. The wallet path always lands on rung 3, so writing `raw.transfer_id` there directly would
produce the identical string today and be the **second definition of the ladder** — at the very source
that made the ladder necessary.

### ⚠️ THE LOAD-BEARING CONSTRAINT — THE MATCHER NEVER READS IT

`reference_id` is **NOT unique**: 2,237 Cashfree rows carry 523 distinct values, and one value
(`2386126381`) was measured on three separate rows. Five surfaces are **byte-unchanged** and none may
ever be pointed at the new field — `normalize_reference`, `candidates._payments_by_reference`,
`matcher.match_by_reference`, the parser's stored `normalized_reference` column, and
`reference_guard.assert_reference_is_free`. No file among `normalize.py` / `candidates.py` /
`matcher.py` / `reference_guard.py` / `parser.py` appears in this slice's diff.

**`settle_payment` therefore GUARDS on `bank_reference_no` and WRITES `settlement_reference`** — two
values, two jobs. Collapsing them back into one variable is the mis-wire, and the COLLISION GUARD is
where it bites first: a gateway id fed to it would refuse the second of two unrelated transfers
outright, with a message about a duplicate that is not one.

Accepted cost (owner, unchanged): a gateway id in `Project Payments.utr` is invisible to tier 0 and to
the re-import duplicate guard. Invisible-but-present loses nothing against the blank it replaces.

### ⚠️ IT IS FIVE WRITERS AND ONE READER — the sixth site the spec did not count

`expenses.reverse_allocation` READS BACK what the payment write site wrote: `_revert_payment` refuses
to unwind a payment whose `utr` is not this transfer's. It compared `bank_reference_no`. After B9 a
blank-bank-reference row settles with its GATEWAY reference, so that guard would see a stored `GW-…`
against an expected `""` and refuse — **the exact 61 rows this slice exists for would settle and then
be PERMANENTLY UN-REVERSIBLE**, with a message blaming a third party for re-pointing the payment.

It now reads the same resolved value. **Found by the spec review, not by a test** — no suite settled
such a row and then reversed it. `test_reverse_allocation.TestReversingALegSettledWithAResolvedReference`
now does, with the re-pointed guard as its positive control, and was confirmed RED against the old line.

### ⚠️ THE DEPLOY-WINDOW FLOOR — one function, both readers, and it keeps every rung

`settlement_reference_of_row(doc)` takes the stored column and recomputes the ladder **only when it is
blank**. Both api readers (`review.StagedRow`, `expenses.reverse_allocation`) call it. **Without it
this slice is a REGRESSION**: the backfill's `patches.txt` wiring is added by the maintainer, by this
repo's own convention, so the code can be live while the column is still NULL on every existing row,
and reading the column alone would settle every one of them with a BLANK.

⚠️ **The recompute goes through `resolve_settlement_reference`, never a shorter ladder.** A first draft
floored on `bank_reference_no` alone; it looked harmless and silently dropped the WALLET rung, so a
pre-backfill wallet row would have written a blank where the deleted per-site override wrote its
transaction id — the very source B9 exists to reach. Caught by the spec review.

⚠️ **REMOVAL CONDITION** (on the function): delete the recompute once the backfill is wired into
`patches.txt` and has run everywhere. Pinned by
`test_allocate_row.test_every_leg_carries_the_RAW_bank_reference`, whose fixture builds a row the
pre-B9 way — `_staged_row`'s default shape is deliberately NOT modernised for that reason.

`review._load_rows` gained `settlement_reference` and `source`: `StagedRow` builds the value for every
row it adapts, and a projection omitting them would silently hand the wallet rung a blank.

### The backfill

`patches/v3_0/backfill_outflow_settlement_reference.py`: one `UPDATE … FROM`, `has_column` guard,
idempotent, source names spelled literally rather than imported (a patch is append-only history).
**Run against the live dev database 2026-09-11: 2,511 rows, 2,237 Cashfree + 274 Cashbook, blanks
2,511 → 0, and a second run changed nothing.** All 61 of the blank-bank-reference rows resolved on
**rung 2** (`reference_id`); none needed rung 3. A post-run audit found **0** non-wallet rows stamped
with their own transfer id.

⚠️ **The `patches.txt` wiring IS part of this change**, unlike its two siblings — the maintainer
asked for it inline (2026-09-11), so the `[post_model_sync]` line ships in the same commit. That
closes the deploy window on THIS database only; the floor stays, because a database that has not yet
run the migrate still has the column NULL on every row.

### Tests — and every new one was proven to go RED

| suite | before → after |
|---|---|
| pure services | 862 → **883** |
| `test_upload` | 76 → **84** (the ingest ladder, per rung + per source; the backfill patch, incl. its scope negative and a resolver-vs-SQL parity pin) |
| `test_settle_payment` | 56 → **63** (the five write sites; the collision negative + its positive control; the deploy-window floor) |
| `test_reverse_allocation` | 17 → **19** (the sixth site — settle with a resolved reference, then reverse; plus the re-pointed guard as control) |
| `test_cashbook_import` | 34 → **35** (the wallet's own ingest site) |
| unchanged and green | `test_review` 251, `test_expenses` 45, `test_inflows` 44, `test_approved` 29, `test_allocate_row` 17, `test_match_record` 12, `test_cashbook_rules` 13, `payments/test_payment_split` 31 |

⚠️ **THE SQL RESTATEMENT IS PINNED AGAINST THE RESOLVER.** The patch restates the ladder rather than
importing it (deliberate — a patch is append-only history), and the two never meet at runtime: the
resolver runs at ingest, the SQL once at migrate. Each side's own tests would stay green through a
divergence. Verified against **all 2,511 live rows — 0 mismatches** — and pinned per rung and per
source by `test_the_sql_restatement_agrees_with_the_resolver_on_every_rung`.

⚠️ **THE MOST IMPORTANT TEST IS THE NEGATIVE ONE, AND IT WAS PROVEN.** Three deliberate breaks were
run and each produced the expected red:

| break | went red |
|---|---|
| guard re-pointed at `settlement_reference` | `test_a_colliding_gateway_reference_does_not_block_the_settle` |
| payment write reverted to `bank_reference` | that one, plus `…_settles_with_the_gateway_reference` and `…_carries_its_wallet_reference` |
| backfill's `b.source = 'Cashbook'` unscoped to `1 = 1` | `test_it_never_gives_a_gateway_row_its_own_transfer_id` |
| the sixth site reverted to `row.bank_reference_no` | `test_a_leg_settled_with_the_gateway_reference_reverses`, with the live refusal text |

Proving the write works is the easy half; proving the read stayed put is the half that protects
matching. The collision test ships with a **positive control** — the same colliding value in
`bank_reference_no` must still raise `DuplicateReferenceError` — so it cannot pass because the guard
was switched off or the planted holder never found.

⚠️ **`dataclasses.replace` does NOT re-derive.** Clearing `bank_reference_no` on a parsed `RawRow`
leaves `normalized_reference` holding the old value — a row no parser could produce. The ingest test
that pins the matcher's column blanks both, and said so; an earlier draft asserted against a fixture
that lied.

### Running a suite against a worktree

`bench` resolves `nirmaan_stack` through the main checkout, so a worktree's backend code is invisible
to it by default. **`PYTHONPATH=<worktree root>` wins** — verified by printing `nirmaan_stack.__file__`
— and the doctype JSON follows, since Frappe locates it from the module's own `__file__`. The bench
binary is at `/home/frappe/.local/bin/bench`, not under `env/bin`. A single doctype can be synced with
`frappe.reload_doctype(...)` instead of a full migrate.

`residence_check.py`: B1/B2/B3 hold at baseline. Its two ✗ lines are **F2 and F5, both frontend
rules**, and this slice's diff contains **zero frontend files** — pre-existing branch drift.

---

## Slice 1 (2026-09-11) — the mode radio: routing reads INTENT, not tick count

**Issue #1241** (parent #1236, ADR-0020 Amendment B § B3). This is the owner's actual blocker: a
reviewer could not tick one approved payment worth less than the bank transfer, confirm it as the
first leg, and come back in a later sitting for the next. The dialog chose its endpoint from the
NUMBER of ticked records, so a single tick on an untouched row always went down `settle_row`, whose
guard demands the record equal the WHOLE transfer.

### The routing rule now takes a mode, and the old pins were INVERTED, not deleted

`allocationView.chooseSettleEndpoint` keeps its single home and gains `mode?: SettleMode`:

```ts
if (ticks <= 0) return null;
if (effectiveSettleMode(mode, rowStatus) === "split") return "allocate_row";
if (ticks > 1) return "allocate_row";   // a CAPACITY rule now, see below
return "settle_row";
```

- **Split always routes through `allocate_row`, including a single tick that equals the whole
  transfer.** The function cannot see an amount at all, which is what makes an amount-based shortcut
  impossible rather than merely discouraged. Both endpoints write a leg (the old claim that
  `settle_row` writes none was FALSE, corrected at #1271), but they differ in their amount guard and
  in slice X1's rewrite, which a reversal cannot put back — so a shortcut would make two
  identical-looking actions behave differently with nothing on screen saying which one you got.
- ⚠️ **The `ticks > 1` clause is NOT the old tick-count rule surviving.** It is a CAPACITY rule:
  `settle_row` takes ONE target, so routing a multi-pick there would settle the first record and
  silently DROP the rest. Normal's picker is single-select by construction, so the shape is
  unreachable from the product; the clause exists so that a writer which ever produced it lands on
  the endpoint that can EXPRESS it and is refused loudly, rather than half-written in silence.
- ⚠️ **An ABSENT mode means Normal, and that default is load-bearing.** The BULK "confirm all
  matched" path has no dialog and therefore no radio; it calls `settleOne(row, decision)` with no
  mode and keeps taking `settle_row`'s stricter path. **Permanently** — do not give the bulk caller
  a mode to pass.
- ⚠️ **The old `describe("chooseSettleEndpoint")` block asserted the rule this replaces. It was
  RETIRED BY INVERSION** (`allocationView.test.ts`), per the repo's standing rule: each case now
  states the NEW truth about the very inputs the old rule got wrong, so a revert to counting ticks
  fails loudly instead of passing on a suite that no longer mentions the question. Two cases carry an
  `INVERTED:` prefix and the retired clause carries its own explanatory case. **A deleted pin checks
  nothing.**

### The status clause survives as a CONSEQUENCE, not a rule of its own

`settleModeLocked(rowStatus)` is `rowStatus === ROW_PARTIALLY_ALLOCATED`; `effectiveSettleMode`
forces `"split"` there. So the old "a single tick on a `Partially Allocated` row goes to
`allocate_row`" behaviour is byte-identical — including on the bulk path, which passes no mode —
but it now falls out of the mode rule rather than sitting beside it.

**On such a row the radio is LOCKED, not hidden**, with the reason beside it ("This transfer already
has money allocated against it… Reverse every allocation above to get the choice back"). Only the
OTHER option is disabled: greying the chosen one too would grey out the answer the reviewer needs to
read. The lock **unlocks for free after a full reversal** — every gate keys off `row_status`, and
`refresh_row_allocation` re-derives it back to `Matched`/`Mismatched`. Verified in code, in
`test_reversing_every_leg_returns_the_row_to_an_open_status`, and on live row `OFR-26-002185`.

### Where the mode lives, and why

**On the PAGE (`OutflowMasterPage.settleMode`), not in the dialog.** `settleOne` is on the page, so
the mode must be readable at confirm time; a copy in the dialog would have to be shipped up on every
change and trusted to agree at the one moment it decides where money is written.

- **Reset rides the OPEN** (`openDecisionRow`), not an effect on `openRow`: "opening a row" and "the
  mode it opens on" are then one action and cannot come apart. `closeDecisionRow` resets too, but
  that is belt-and-braces — every route back in goes through the open. **Mode is never remembered
  between rows**; a sticky mode is how a transfer gets split by accident.
- **Switching mode CLEARS the pick** (`handleSettleModeChange`), and clears **BOTH** fields. The two
  modes store the pick in different fields and mean different things by it — one record that settles
  the whole transfer, versus one leg of several. `decisionLinkKeys` lets a non-empty `linkTargets`
  win, so a `linkTo` left behind is invisible while ticks exist and speaks again the moment the last
  one comes off. Same writer contract every other writer of these fields holds.
- The dialog receives the CHOSEN mode and derives `effectiveMode` / `modeLocked` **once**, handing
  `effectiveMode` down to `LinkPaymentSection` → `RecordPicker`. The picker must never re-derive it,
  or the control collecting the pick and the rule routing it could disagree about the endpoint.

### The picker forks on the mode — two components, still not consolidated

`RecordPicker` renders `SettleableRecordTable` (Normal: one `<input type="radio">`, all three
ledgers) or `FanOutRecordTable` (Split: checkboxes). The duplication stays sanctioned by owner
ruling — see either file's header.

- **Normal's `onSelect` writes `linkTo` + `target` and CLEARS `linkTargets`.** A seeded decision
  arrives carrying `linkTargets` (`seedDecisions` writes a singleton set), which
  `decisionLinkKeys` lets WIN — so a Normal pick that forgot to clear it would settle the machine's
  old record instead of the person's new one, silently, with the person's choice on screen.
- **`selectedRecords` now resolves through `decisionLinkKeys`, not `decision.linkTargets`.** Same
  reason: a seeded suggestion would otherwise be invisible in the Normal table while the footer still
  counted the row as decided. The prune effect, `disabledKeys` and both tables' `selected` prop all
  read that one memoised `linkKeys`, so the ticked boxes and the balance bar can never count
  different things. **`EMPTY_LINK_TARGETS` was deleted** — `decisionLinkKeys` already returns a
  module-level empty set, so the identity stability is inherited from the one function that had to
  have it. Do not add a second.

### Split lists payments only — a narrowing, with two sentences

`recordPickerView.splitCandidates(pool)` keeps only `Project Payments`, applied **before** any
filter, facet or sort runs, so the count line, the facets and the "Showing N of M" arithmetic all
describe the list the reviewer can act on.

- It **adds no rule** — `allocate_row` throws on the first non-payment target and
  `tickAllowedForFanOut` already withheld the checkbox. It stops OFFERING what would be refused.
- **No fallback to the whole pool when it comes back empty.** That would offer the very records the
  endpoint refuses, on the screen whose job is to stop that.
- `SPLIT_PAYMENTS_ONLY_NOTE` renders **always in Split**, not only when something was dropped: a
  reviewer hunting an expense they can SEE in Normal needs the reason at the moment they look for it.
- `SPLIT_NO_CANDIDATES_NOTE` replaces the Normal empty sentence when the narrowed pool is empty — a
  silent empty list, or "there are no approved payments or expenses to link to" over a pool that
  still holds expenses, both read as a broken screen. It NAMES the way out (switch back to Normal).
- ⚠️ **`disabledKeys` / `tickAllowedForFanOut` are now belt-and-braces and are KEPT ON PURPOSE.**
  Nothing can fire them while the pool is narrowed. They stay because they mirror a SERVER refusal,
  not because they decorate the narrowing: if the pool is ever widened again the withholding has to
  already be in place rather than be remembered.
- **Filters and sort reset on a mode change**, as they already did on a row change. Split narrows
  before the facets are computed, so a vendor filter set in Normal can survive into a Split facet
  list that no longer offers it — an active filter with no chip on screen, exactly the shape that
  reset exists to prevent.

### ⚠️ Two changes NOT in the ticket that the slice could not ship without

1. **The amount-window detour is gated on Normal mode.** `handleConfirmClick` ran `settleBlocker`
   whenever exactly one record was ticked. `suggested` is false for any record outside the settle
   window of the FULL transfer, so **a deliberate first leg would have opened "this record is
   ₹2,19,000 away from the transfer" instead of being allocated** — acceptance criterion 1
   unreachable. Task 7 had already exempted a multi-tick fan-out ("governed by the balance bar
   instead"); Split is that same fan-out at ONE tick, so the exemption follows the MODE, not the
   count.
2. **The Confirm label says "Allocate" only when it is going to allocate.** It keyed on `ticks > 0`
   alone, so a single pick routed to `settle_row` still read `Allocate 1 record`. Survivable while
   the routing was invisible; with a mode radio directly above it, "Allocate" one line under a chosen
   "Normal" is a straight contradiction. Normal keeps `Confirm → Paid`, which is also what the
   endpoint actually does.

### The label must not say "partial", and the ban is MECHANICAL

The same dialog renders `PartialIntentChoice`'s radio labelled **"A part payment"**, belonging to the
INVERSE feature (one approved payment split across several TRANSFERS). Two radio groups in one dialog
with near-identical labels and opposite meanings is the worst available outcome. The visible copy
lives in `allocationView.SETTLE_MODE_LABEL` / `SETTLE_MODE_HINT` and a test in
`recordPickerView.test.ts` asserts that neither those nor either split note contains
`part payment` or `partial`. **Do not move the copy inline** — the ban would become a note somebody
has to remember.

### The radio's placement

Directly ABOVE the picker it governs, BELOW `AlreadyAllocatedSection`, and **gated on
`canLinkPayment`**. That is "the top of the settle dialog" in the only sense that is true: a CREDIT
row has no settle picker at all (it is recorded as an inflow or a receipt), so the question there
would be offering a choice about a control that is not on the screen. It sits below the legs for the
same reason those sit above the picker — the money already written against the transfer is the
evidence for why the mode is locked.

### Verification

- `vitest run` — **90 files, 3465 tests, all green** (baseline before the slice: 3454 with one
  container-timing flake in `POAdjustment/writeOffControl.test.ts`, which passes on a re-run). Eleven
  new tests: the inverted routing block, `effectiveSettleMode` / `settleModeLocked`, `splitCandidates`
  and the copy ban.
- `tsc --noEmit` — **zero errors under `src/pages/outflow-import/`** (the repo carries a large
  pre-existing backlog elsewhere).
- ⚠️ **NOT verified in a browser by this slice.** Everything the mode touches that a unit test can
  see is pinned; everything it touches that a unit test CANNOT see — the radio rendering, the lock,
  the mode switch clearing a tick, the Normal radio table, and the first-leg-then-second-leg walk
  itself — is a React semantic in a repo with no DOM environment, by deliberate choice. **Issue
  #1245 is the browser walk and is where those criteria are actually discharged.**

### The two-axis review wave (same day) — AC10 answered, and one reachable defect found

The Standards axis and the Spec axis were run as separate agents against `d13aecdc`. Between them
they produced one real defect, one documented-standard breach and the acceptance criterion the first
pass had missed. All three are fixed in the follow-up commit; the rest were judgement calls, recorded
below with the reason they were not taken.

#### AC10 — the ledger-withholding gap: **ANSWER 2 IS TAKEN, and this is the record of it**

The ticket offers two ways to close it and demands one be chosen deliberately:

> either the radio picker withholds non-payment rows with a reason, or a test pins that a
> `Partially Allocated` row can never reach the radio picker

**Answer 2** — proved unreachable. `tickAllowedForFanOut` + `disabledKeys` are wired ONLY to
`FanOutRecordTable`; the restored `SettleableRecordTable` has no equivalent, so if it could render on
a `Partially Allocated` row a reviewer could pick an expense, press Confirm, and be refused by the
server for a reason nothing on screen hinted at.

⚠️ **The ticket forbids answering "it can't happen" without pinning it**, and the pin has to be of
the JOIN, not of either half: `effectiveSettleMode` forcing `"split"` and the render fork consuming
it are two facts that can both be true while the wire between them is cut. So the fork was extracted
out of the JSX into `allocationView.settlePickerFor(mode): "radio" | "checkbox"`, and
`allocationView.test` pins the composition the screen actually runs —
`settlePickerFor(effectiveSettleMode(chosen, "Partially Allocated")) === "checkbox"` for **every**
chosen mode, plus the negative half so the pin cannot pass on a function that returns `"checkbox"`
for everything. Same reason `PricingGrid` keeps `selectRenderPath` outside its JSX: this repo has no
DOM environment, so a ternary in a render is beyond every test it has. **Do not inline it back.**

Answer 1 was rejected: it would add a `disabledKeys` prop to a component restored byte-identical one
commit earlier, to withhold rows that can never be shown — dead code standing in for a proof.

#### ⚠️ A REACHABLE DEFECT: a decision OUTLIVES the dialog, but the mode does not

**Tick two payments in Split, close the dialog WITHOUT confirming, reopen.** The mode resets to
Normal on every open; the decision does not reset at all — it lives in the page's `decisions` map. So
the radio table renders showing ONE of the two, while `settleOne` still reads both through
`decisionLinkKeys` and, by the capacity rule, posts them to `allocate_row`. **The screen would show
one record and settle two.** No mode switch is involved, so `handleSettleModeChange`'s clearing never
fires; reversing every leg of a `Partially Allocated` row reaches the same shape by a second route.

Fixed at the open: `openDecisionRow` drops a pick the opening mode cannot represent, via the pure
`outflowTableModel.pickFitsSingleSelect`. ⚠️ **It CLEARS, it never truncates** — taking the first key
would silently settle one of two records the reviewer deliberately chose, and a wrong write is worse
than a lost selection, which the reviewer can at least see.

#### ADR-0010 F4 — the clearing rule moved out of the page

`handleSettleModeChange` spelled the clearing inline as `{...current, target: undefined, linkTo: null,
linkTargets: new Set()}` — a domain rule about `outflowTableModel`'s own two-field shape, living in a
page component where this repo cannot test it, while every neighbouring rule in the same commit
(`effectiveSettleMode`, `settleModeLocked`, `splitCandidates`) had been extracted and pinned. It is
now `outflowTableModel.clearedPick`, pinned in `outflowTableModel.test` — including that `linkTo` is
present-and-`null` (a deliberate clear) rather than dropped (never picked), which `seedDecisions`
reads.

#### Judgement calls NOT taken, and why

- **`isPartiallyAllocated` and `settleModeLocked` are the same comparison three lines apart.** Kept
  as two, with a note. They are two different questions — "does this transfer already have legs?"
  (gating the legs fetch and the already-allocated section) and "does the reviewer get a choice of
  mode?" — that happen to share one answer today. The mode question must read the function
  `chooseSettleEndpoint` also reads, or a change to the locking rule would move the routing and leave
  the radio behind.
- **The mode copy lives in `allocationView` while the split notes live in `recordPickerView`.** Each
  constant sits with the concept it describes — the mode vocabulary, and the pool view. The
  "partial"-ban test spans both deliberately, because the ban is about the DIALOG, not either module.
- **Effect deps carry a `Set` and an array** (`linkKeys`, `selectedRecords`). Both are `useMemo`'d,
  so identity is stable; the standing rule is about inline objects/arrays minting a new identity per
  render.
- **Three `setOpenRow(null)` closes** (reverse / partial-settle / skip) do not call
  `closeDecisionRow`. Harmless because the reset rides the OPEN and every route back in goes through
  `openDecisionRow` — which is also where the multi-pick guard now sits, so those paths inherit it.

#### Two further scope items the Spec axis flagged, both deliberate

- The `decisionLinkKeys` / `linkKeys` rewrite of `selectedRecords`, the prune effect and
  `disabledKeys` is **required**, not incidental: the Normal table takes a SCALAR `selected`, and
  `seedDecisions` writes its suggestion into `linkTargets` on a row that opens in Normal mode — so
  reading `decision.linkTargets` alone would have left every seeded suggestion invisible in the
  Normal table while the footer still counted the row as decided.
- The `LinkPaymentSection` subtitle follows the mode because the old line ("the approved record(s)
  this transfer paid — payment or expense") is false in both halves under Split, and it sits directly
  above the control it describes.

**Verification after the wave:** `vitest run` — 3471 of 3472 green; the one failure is
`POAdjustment/writeOffControl.test.ts` timing out at 5s under full-suite parallelism in the
container, **which passes 19/19 in isolation and is present in the pre-slice baseline** — unrelated.
`src/pages/outflow-import` alone: **10 files, 607 tests, all green** (600 before the wave).
`tsc --noEmit`: zero errors under `src/pages/outflow-import/`.


---

## Slice 1b (2026-09-11) — the Confirm gate is NARROWED to the allocation path

**Issue #1242** (parent #1236, ADR-0020 Amendment B § B4). The gate disabled Confirm whenever a
ticked record exceeded the transfer by more than the tolerance. On a fresh row `banked = 0`, so
`bar.over` reduces to *"the ticked record exceeds the transfer by more than the tolerance"* —
**algebraically the same condition** that opens the part-payment / TDS detour, since the settle
window and `AMOUNT_TOLERANCE` are literally the same constant. That detour's ONLY trigger is
`handleConfirmClick`, which a disabled button never fires. **So every pick that could open the
detour was a pick whose Confirm was dead**, and both paths sat live in source and unreachable from
the product.

⚠️ **Two corrections to the record, for anyone bisecting.** The clause was **not** introduced by the
"six review fixes" commit — that added only the `|| legsUnknown` disjunct, which is innocent. It came
from the **feature commit** and was present from the start. And it was **plan-mandated, not a review
finding**: the design spec said *"over-ticking is allowed; Confirm is not"*, a rationale entirely
about WHICH control disables. Nothing in the plan, brief, report or four review passes considered
its effect on the single-tick path. **So narrowing it reopens nothing.**

### The routing rule IS the predicate — `confirmGate` takes the endpoint, not a boolean

`confirmGate` gains `endpoint: SettleEndpoint | null` — `chooseSettleEndpoint`'s own return value,
passed straight through from `DecisionDialog` off the same chosen `settleMode` the page routes the
confirm with. Inside:

```ts
const allocationGoverns = balanceGoverns && endpoint === "allocate_row";
```

⚠️ **THE ENDPOINT IS PASSED, NOT A BOOLEAN DERIVED AT THE CALL SITE.** ADR-0020 B4: *"the predicate
already exists and is already single-homed."* A boolean built in the dialog would be a second,
untestable copy of "does allocation govern here?" — the exact shape #1239 removed — and it is the
pass-through that makes the narrowing pinnable at all, which is why #1239 ran first.

**Nothing is lost.** `settle_row` keeps its strict whole-transfer guard server-side and refuses an
oversized tick regardless; the client gate was never the boundary.

### ⚠️ `legsUnknown` is NOT narrowed, and the two terms must not be folded back together

`balance-unknown` keeps `balanceGoverns` alone; only `over-allocated` reads `allocationGoverns`:

```ts
busy -> "busy"
!decisionConfirmable -> "decision-incomplete"
balanceGoverns && legsUnknown -> "balance-unknown"
allocationGoverns && over -> "over-allocated"
```

`legsUnknown` is innocent (ADR-0020 B4, explicitly): it is already scoped to `Partially Allocated`
rows, so it is always false on a fresh one, and such a row is FORCED to Split and therefore inside
the narrowed set anyway. Ruling U — *never draw a confident balance over an unknown leg set* — must
keep biting on every endpoint. ⚠️ **Branch order is no longer merely cosmetic**: the last two carry
DIFFERENT conditions now, so re-ordering them changes which reason is NAMED (though still never, on
any input, whether Confirm is available).

### The red bar survives; only the instruction changes

The bar still goes red and still says the ticks exceed the transfer — the over-tick is a real fact on
a money screen whichever endpoint is about to be called. But *"— untick something before confirming"*
is advice about a tick-set the gate is REFUSING, and beside a live button it is simply wrong, so the
message tracks whether the gate bites:

| Path | `balanceMessage` |
|---|---|
| gate bites (`allocationGoverns`) | `— untick something before confirming` (unchanged) |
| narrowed away | `— press Confirm to see your options` |

Both still come out of the ONE `confirmGate` call, which is what stops the gate and the message
disagreeing — the whole point of #1239's one-value shape.

### The server refusal names Split mode, not TDS

`settle.py`'s payment amount-mismatch throw dropped *"A deduction such as TDS looks like this; settle
it in the payments screen."* It sent a reviewer off the screen for a problem most of them do not
have: the commonest arrival here is now a DELIBERATE first leg — a payment smaller than the transfer,
which Split mode allocates and this whole-transfer path is right to refuse. A real deduction is
answered on the screen itself by `AmountOutsideWindowDialog`, which opens when the record is LARGER
than the transfer. It now reads:

⚠️ **THE REMEDY IS DIRECTION-AWARE, and it has to be — the throw fires on BOTH directions.** An
unconditional *"choose Split"* would be a newly-wrong sentence for half its arrivals: Split allocates
several records against one transfer, so a record LARGER than the transfer would be over-allocated by
following it. `settleBlockText` already splits the two cases client-side (`bank_paid_more` vs
`record_larger`); this now matches:

| Direction | What it says |
|---|---|
| record **smaller** than the transfer (`amount < bank_amount`) | *To settle it as one part of this transfer, choose 'Split across several payments' on the row.* |
| record **larger** | *This record is larger than the transfer. Open the row and confirm the pick to see the options for the difference.* |

⚠️ **That second row is NOT redundant with the dialog.** The BULK *"confirm all matched"* button
reaches this function with no dialog in front of it to intercept the pick, so the sentence has to
carry the answer itself.

⚠️ **The quoted label MIRRORS `allocationView.SETTLE_MODE_LABEL.split`, AND IS NOW PINNED** —
`settleModeLabelParity.test.ts` reads `settle.py` as text and asserts the TypeScript label appears in
it, that the retired TDS sentence does not, and that the record-larger branch still answers. Naming a
control the reviewer cannot find is the same defect as naming the wrong screen, and a comment saying
*"reword both together"* is prose where this repo mandates a test (root `CLAUDE.md`'s
`INFLOW_DOCTYPE` precedent; ADR-0010 F1). Two properties of that pin are load-bearing: its FIRST case
asserts the file was actually found and is non-trivial (every other case is a substring check, so a
rotted path would make them all vacuously pass), and the absence check scans the file **with `#`
comment lines stripped** — `settle.py` deliberately quotes the retired sentence in the comment
explaining why it went, and the naive check went red on the very change it protects.

⚠️ **HONEST LIMIT: `vitest` is a LOCAL gate, not run by CI** (`frontend/CLAUDE.md`), which runs the
Python suite only. A bench-side twin would run in CI but would have to read the TypeScript file as
text in the other direction; one pin, not two, is the rule, and this is the side that could be run
and proven at the moment it was written.

The EXPENSE mismatch throw (`settle_existing_expense`'s) never cited TDS and is untouched.

### ⚠️ The gate predicts with the reader the PAGE routes with, not the picker's count

`DecisionDialog` holds TWO tick counts and they diverge **by design** (REVIEW FIX 3): `ticks` comes
from `pickedRecords` — the records the pool actually resolved — and drives the button LABEL and the
bar, which must agree with each other. `OutflowMasterPage` routes the confirm from
`decisionLinkKeys(decision)` instead, which counts every ticked KEY including one the pool has not
resolved yet or no longer holds.

A gate that PREDICTS the endpoint has to read what the confirm will read, so it is fed
`decisionLinkKeys(decision).size`. Feeding it `ticks` left a real hole: an unresolved key reads as
`endpoint === null`, the over-tick guard is skipped, and the row it is skipped on is one whose
ALREADY-BANKED legs exceed the transfer — precisely the row that must not be confirmed. It is also
the same reader `isConfirmable` uses, so a `null` endpoint can never outlive a confirmable decision,
and the test suite pins that composition rather than only the bare input.

### Parked with a ruling (do not rediscover as new)

On a `Partially Allocated` row with a single tick, the detour's own comparisons read the WHOLE
transfer rather than the remainder. B1 makes that shape unreachable — such a row is forced to Split,
and `handleConfirmClick` gates the detour on `effectiveMode === "normal"` — **so the bug dies rather
than being fixed.**

### Verification

`allocationView.test` grew a `confirmGate — the narrowing` block; the pre-existing *"matches the
inline expression it replaced"* pin was **RETIRED BY INVERSION, never deleted** — it now asserts the
old algebra still holds on `allocate_row` AND that the same formula **with `over` struck out** is the
truth on `settle_row`. **Mutation-checked:** reverting `allocationGoverns` to plain `balanceGoverns`
fails 5 of the new cases.

`vitest run` (in-container): **91 files, 3487 tests, all green.** `src/pages/outflow-import` alone:
11 files, 622 tests. `tsc --noEmit`: zero errors anywhere under `src/pages/outflow-import/`.

The label parity pin is **mutation-checked too**: rewording `SETTLE_MODE_LABEL.split` to *"Split
across many payments"* turns it red. It also went red once for a REAL reason during the change — on
`settle.py`'s own comment quoting the retired TDS sentence — which is the best evidence available
that it is reading the file it claims to read.

✅ **AC1 + AC2 ARE OWNER-VERIFIED IN THE BROWSER (2026-09-11): the dialog opens.** That is the
verification this slice was gated on, and it is recorded here because nothing else can hold it —
the dialog is STRUCTURALLY untestable in this repo (no DOM environment, deliberate), so *"Confirm is
clickable on a single oversized tick and the amount-window dialog opens"* is pinned only at the
predicate. Before the walk, the runtime path had merely been traced by hand (gate → `disabled` →
`handleConfirmClick` → `settleBlocker` → `setBlocked`, with `SHOW_PARTIAL_SETTLE = true` and
`partialOffer` firing on the same over-tick shape). ⚠️ **A later change to any link in that chain
re-opens the question and needs its own walk** — a green suite will not notice, which is the whole
reason the gate was able to make two features unreachable in the first place.

⚠️ **STILL OWED: the `settle.py` throw is not EXERCISED.** Its COPY is pinned by
`settleModeLabelParity.test.ts` and it is syntax-checked, but no bench suite was run against it —
and CI runs the Python side, so the first real exercise will be a genuine amount mismatch on a live
row. The direction-aware branch is the half to watch: a record LARGER than the transfer, arriving
through bulk *"confirm all matched"*, is the shape with no dialog in front of it.

---

## Slice 1c (2026-09-11) — the picker measures the REMAINING BALANCE, not the full transfer

**Issue #1243** (parent #1236, blocked by #1241 — the mode had to exist before the picker could
measure differently inside it).

On a partly-allocated transfer the record picker was answering a question nobody had asked. The
payment that would **complete** the row scored zero on the amount axis, came back
`suggested: False`, and therefore sorted **below every record too large to fit** — because
settleability is a HARD SPLIT above the score (`similarity.ranked_records`). It was then labelled
with a large "off by" figure, and a single tick on it was refused with a message untrue of the
balance actually left. The one record the reviewer needed was presented as the least plausible.

⚠️ **FAR SMALLER THAN THE HANDOFF'S "TEN SITES" FRAMING.** The endpoint derives its comparison
amount at **ONE point** and every consumer below it already takes it as an **argument** — the
per-ledger SQL `ORDER BY`, the `suggested` flag, the ranker's hard split (which rides in on
`suggested`, never recomputed) and `_amount_score`. **One substitution moves all four**, which is
exactly what preserves the existing invariant that there is ONE amount-opinion per record.

### The shape: a parameter on the existing endpoint, never a second endpoint

`search_settleable_records(..., compare_amount=None)`. The dialog already computes the remainder
client-side, so the parameter costs **zero additional requests**. A new read endpoint would have put
a serialised round trip on this dialog's critical path to fetch a number already in memory one
component up — and would not even have removed the direct `Outflow Row Match` read that appears to
justify it.

- **`_comparison_amount(row_amount, compare_amount)` FAILS BACK, NEVER THROWS.** Blank, zero,
  negative or unparseable → the transfer's own amount, byte-identically to before. This figure only
  ORDERS and MARKS a list a person then confirms; `settle_row` / `allocate_row` re-read every leg
  under a row lock and re-assert the real fit, so denying the reviewer the screen over a garbled
  query parameter would trade a slightly worse ordering for no ordering at all.
- ⚠️ **A NON-POSITIVE FIGURE IS REFUSED ON BOTH SIDES, AND THE PAIR IS PINNED** (`if wanted <= 0` on
  the server; `remaining > 0 ? remaining : null` on the client; `comparisonAmountParity.test.ts`
  holds them together). No approved record can be "within ₹5" of a negative or zero target, so
  honouring one would return a list in which NOTHING is settleable, with no sentence on screen
  saying why. ⚠️ **The first cut kept the negative on the client and refused it on the server, and a
  review pass caught it after both suites were green**: the two then measured DIFFERENT THINGS on
  the same row — an emerald "this can be settled" from the server beside a large client-side "off
  by" — which is exactly the contradiction this slice exists to remove. An over-allocated row is not
  hidden by this: the **balance bar** reports it, in the words written for it.
- ⚠️ **THE CONSEQUENCE THAT MAKES THE CALLER SAFE: a non-`null` `pickerComparisonAmount` is ALWAYS
  POSITIVE.** That is what lets `pickerBankAmount = compareAmount ?? row.amount` stand without a
  second `> 0` test — and a second test is how one rule becomes two copies free to drift. A test
  asserts the property directly, not just the cases.
- ⚠️ **`normalize_amount` ALREADY RETURNS `Decimal("0")` FOR RUBBISH** rather than raising, so
  "blank" and "unparseable" arrive as the same falsy zero. Do not wrap it in a `try` expecting an
  exception that cannot come.
- ⚠️ **`_rank_browse_records` NOW TAKES THE TWO TEXT FIELDS EXPLICITLY, NOT THE WHOLE ROW.** Once
  `bank_amount` may differ from `doc["amount"]`, handing both to the ranker would put two
  disagreeing amounts one argument apart — a trap for the next reader.

### Rank once per dialog open, against the BANKED remainder — never live per tick

`allocationView.pickerComparisonAmount(rowAmount, legs)` returns the banked remainder, or **`null`**
when the row has no settled legs.

- ⚠️ **`null` IS NOT `rowAmount`, AND THE DIFFERENCE IS THE WHOLE OF AC4.** They are arithmetically
  equal on an untouched row, but `null` is what lets the caller send the params and the SWR key it
  has always sent. A number there would mint a new parameter and a new cache key on **every open row
  in the system**, to say something the endpoint already knew.
- ⚠️ **IT TAKES NO TICKS, AND THE ABSENT PARAMETER IS THE ENFORCEMENT.** `allocationBar` folds ticks
  in because the bar must move live; this must not, because a list that re-ranks under the cursor
  mid-selection is worse than a static answer — and the bar beside it already shows the live figure.
  There is no third parameter for a caller to pass ticks through by accident. A test pins
  `pickerComparisonAmount.length === 2`.
- **It shares `allocationBar`'s arithmetic rather than repeating it**, so the remainder the reviewer
  READS and the remainder the picker RANKS BY cannot disagree about the same row.
- ⚠️ **THE SWR KEY CARRIES THE AMOUNT, AND IT HAS TO.** SWR caches on the key alone, so a remainder
  that arrives after the first render — which is every partly-allocated row, because the legs are a
  SECOND fetch — would otherwise never reach the server at all. **And the key is `null` while the
  balance is unknown**, which is what stops that being a race: fetching against a provisional
  whole-transfer figure would cache the wrong ranking under the wrong key and leave the reviewer
  reading it. The banked legs do not move when a box is ticked, so neither does the key.
- ⚠️ **AN UNKNOWN BALANCE IS LOADING, NOT EMPTY** (`poolLoading = isLoading || compareUnknown`).
  With a `null` key SWR never fires, so `isLoading` is `false` and `data` is `undefined` — which
  would fall through to *"There are no approved payments or expenses to link to."* on a row that has
  plenty. Same `legsUnknown` distinction the bar already draws, one component further down: **absent
  is not unknown.**
- ⚠️ **BUT `compareUnknown` IS THE LOADING HALF OF `legsUnknown` ONLY — NEVER THE ERROR HALF**
  (review finding). `legsUnknown` is `legsLoading || legsError`, and **the error half never clears
  while the dialog is open**, so passing all of it withheld the record fetch permanently: the picker
  read *"Loading records…"* forever, with the count line and Clear control hidden, on a row whose
  pool had loaded fine before this slice. **That is strictly worse than the defect being fixed** —
  the reviewer could see and link nothing at all. On a failed legs fetch the honest fallback is the
  ORDINARY list ranked against the whole transfer, which is what `compareAmount` already is there
  (`allocatedLegs` is `[]`); the bar still says the balance is unknown and `confirmGate` still
  refuses the click, so nothing can be written off the wrong number.
- ⚠️ **THE CLIENT "off by" MARK IS FED THE SAME FIGURE** (`pickerBankAmount = compareAmount ??
  row.amount`, one const, three render sites). `AmountMark` renders the SERVER's `suggested` beside a
  CLIENT-computed difference; measuring them against different amounts would print "off by ₹65,000"
  on the record the server has just flagged as the one that fits.

### The matcher-found marker is SUPPRESSED on a partly-allocated row

⚠️ **The automatic matcher is out of scope and stays out.** Partly-allocated rows are frozen from
matching and the ranker is architecturally forbidden from feeding the matcher (pinned both ways in
`test_similarity`). **One exception leaked:** `get_row_candidates` re-runs the match LIVE on every
dialog open with **no frozen-status guard**, so on such a row it marked records against the WHOLE
transfer — including records **already settled as legs of that very row**.

`matcherMarksVisible(rowStatus)` (`= !settleModeLocked(rowStatus)`) suppresses them client-side.

- ⚠️ **SUPPRESSED, NEVER MADE REMAINDER-AWARE** (owner ruling). That would push RANKING into the
  matcher, which is the one fence this feature never crosses.
- ⚠️ **THE COUNT SENTENCE GOES WITH IT, AND THAT IS WHY IT IS ONE VARIABLE.**
  `matcherCandidateLine` reads `.size` off the same set, so an empty set silences the sentence too.
  Suppressing the marks while leaving *"6 approved records match this transfer … pick which one it
  settled"* on screen would recreate the **slice-N3 defect the marks were built to fix**: an
  instruction pointing at nothing.
- It reads the SAME status `settleModeLocked` reads, so the marks and the mode can never come to
  describe different rows — pinned as a composition, the same guard `settlePickerFor` carries.

### ⚠️ A comment in the dialog was FALSE, and is corrected rather than deleted

It claimed *"the `legs` a write returns only cover THAT write"*. **`allocate_row` returns every LIVE
leg on the row, and therefore an authoritative balance.** The real reason the dialog reads
`Outflow Row Match` directly is that it needs the balance **before any write** — on open, with
nothing submitted. Left corrected in place, with the old sentence quoted: it was load-bearing enough
to be believed, and the next reader is entitled to know it was wrong.

### ⚠️ What the review pass caught, after both sides' suites were green

Both findings were **cross-seam**, which is the standing warning in this repo's testing conventions:
a test on each side of a boundary is not a test of the boundary. Each side's suite was green and
each side was internally consistent; only the JOIN was wrong.

1. **The client kept a non-positive remainder the server refuses.** Covered above and now pinned by
   `comparisonAmountParity.test.ts`, a dedicated FE↔BE parity file on the `rateFieldParity` /
   `settleModeLabelParity` precedent. The old client case was **retired by INVERSION, never
   deleted**: it now asserts `null` AND `not.toBe(-60)`.
2. **A failed legs fetch hung the picker on "Loading records…" permanently**, because
   `compareUnknown` was handed all of `legsUnknown` including its never-clearing error half. Covered
   above. ⚠️ **It was a REGRESSION STRICTLY WORSE THAN THE DEFECT BEING FIXED** — the reviewer could
   see and link nothing at all, where before they at least got a whole-transfer-ranked list. Worth
   recording as a shape: a new gate wired onto an existing "unknown" flag inherits every state that
   flag can be stuck in, and `legsError` persists until the dialog is closed.

### Verification

- `test_review` **258** (251 before), including a `#1243` block: an absent/zero/blank/rubbish
  `compare_amount` leaves the payload **byte-identical**; the `suggested` flag follows the figure;
  the completing record **outranks where it sat before**; it never sits below a record that can no
  longer fit; the **score axis** reports "the amount is identical"; and the value arrives as a
  **string**, the way Frappe hands every whitelisted argument over from HTTP.
- `vitest run`: **92 files, 3,504 tests** (3,487 before); `src/pages/outflow-import` alone **12
  files, 639 tests** (11 files / 622 before). `tsc --noEmit`: zero errors under
  `src/pages/outflow-import/`.
- Pure services suite unchanged at **883**. All ten original frontend cases were confirmed **RED**
  before the helpers existed, and all seven backend cases RED against the old signature; the seven
  added for the two review findings were written against the fixed behaviour, with the inverted case
  carrying an explicit `not.toBe(-60)` so the retired claim stays failing.
- ⚠️ **`scripts/residence_check.py` fails on this branch for PRE-EXISTING drift** (`f5` 116→119,
  `f2` 207→223). Both are frontend FILE-COUNT rules and the two files this slice touches contain
  **zero** `updateDoc` / `JSON.parse` occurrences, so it cannot have moved either count. The
  baseline has not been refreshed since the branch diverged; do not `--init` it to go green, that
  would hide real drift.

### ⚠️ STILL OWED: a browser walk on a partly-allocated row

The dialog is STRUCTURALLY untestable in this repo (no DOM environment, deliberate), so every
acceptance criterion here is pinned at the PREDICATE and at the ENDPOINT, and the join between them
— *does the computed remainder actually reach the request?* — is exactly the cross-seam shape the
standing rule says a test on each side does not cover. What a walk must observe on a
`Partially Allocated` row: the completing payment **first** in the list, marked `same` rather than
`off by`, the candidate chips **gone**, the ordering **unmoved** while boxes are ticked, and an
untouched row's list **unchanged**.

---

## #1253 prefactor (2026-09-14) — a duplicate note and its link can name ANY of the four ledgers

The first slice of #1252 (skip statement rows whose money is already recorded). **No new row is
skipped.** The existing Cashfree/ICICI already-Paid-payment guard produces the same statuses as
before; only its sentence and its link data widened, so the guards that follow can point at a
Project Expense, Non Project Expense or Project Inflow without touching the screen again.

### What changed

- **Notes name the ledger** (`status._record_sentence` / `_records_phrase`, pure). A payment reads
  `Project Payment PAY-1` (`Project Payments PAY-1, PAY-2` for a fan-out). ⚠️ **An expense is never
  shown as its id** — both expense doctypes autoname a random hash nobody can search for — so it is
  DESCRIBED: `Project Expense "<description, 60 chars>" of 2935.00 paid on 12-Sep-2026`. Ledgers in one
  note are separated by `;` (a description may hold commas).
- **Wording follows the ledger.** An all-inflow group reads `SKIP_REASON_ALREADY_RECEIVED`
  ("Already recorded as received on …"), never "Paid"; its amount-off note says "received" /
  "arrived in". **The TDS hint appears only when a Project Payment is among the records.** A group
  mixing inflows with anything else is unreachable under direction scoping and reads a neutral
  "Already recorded on …" rather than calling an inflow Paid.
- **`related_payments` → `related_records`, RENAMED not widened in place** (the `settled_ledgers`
  precedent). `review._related_records` feeds both `get_batch_rows` and `get_outflow_rows`; entries are
  `{target_doctype, target_name}` for any of the four ledgers (payments also carry `order_name`).
  ⚠️ **Its source must stay the duplicate guard's source** — today that is Paid payments only, so a
  guard widened to another ledger widens this loader in the same change.
- **Frontend:** `settlementLink` gained a `Project Inflows` branch → `inflowHref(name)`
  (`/in-flow-payments`, searched by `name`, `exact: true`). The url-sync key now has ONE builder,
  `buildInflowUrlSyncKey`, read by `InFlowPayments` and by the link. `rowSettlementLinks` reads
  `related_records`; a stale `related_payments` key renders nothing (pinned).
- **Skipped-row refusal corrected:** `expenses.SKIPPED_ROW_REFUSAL` (both loaders) says a skip is
  final and an admin fixes a mistaken one in Desk — the old "Re-run the match to reconsider it" named
  a remedy that does not exist. (#1274 rewords it again: a hand skip is unskipped from the Skipped list.)
- **Doc drift fixed:** `_FROZEN_ROW_STATUSES` is `(Skipped, Settled, Partially Allocated)`.

### Verification

- Baseline `test_review` **258 OK** before starting (inside the container). After: `test_review`
  **259**, and every outflow api suite green (expenses 45, settle_payment 54, allocate_row 23,
  inflows 44, upload 84, approved 29, cashbook_import 35, cashbook_rules 13, match_record 12,
  reverse_allocation 19). Pure services **887** (12 new/inverted status tests shown RED first).
- vitest `outflow-import` + `inflow-payments`: **13 files, 656 tests** (8 new/inverted shown RED
  first). Full run 3712/3713 — the one failure, `POAdjustment/writeOffControl.test.ts`, passes alone
  (19/19) and is untouched. `tsc`: zero errors in touched files.
- Browser: the Skipped dialog on `OFI-26-00005` renders payment links from `related_records` (live
  payload has the new key, not the old), a link click lands on the order's payments page, and the
  inflow href lands on exactly `PAYIN-00190-01`. ⚠️ No real row carries an inflow related record yet
  (no guard produces one), so the in-dialog inflow link is pinned by vitest and the href by hand.
- `scripts/residence_check.py`: backend rules B1/B2/B3 hold; `f5` 119 / `f2` 224 fail **identically
  with this slice's changes stashed** — pre-existing branch drift, not introduced here.

---

## #1257 (2026-09-14) — the ICICI contains-guard: a line whose money is already recorded is skipped

The second guard slice of #1252. **This is a duplicate guard, not a settle tier: nothing new settles.**

### ⚠️ The owner ruling this rests on

A **fresh owner ruling (2026-09-13/14) allows a HEURISTIC skip, for ICICI only.** It supersedes, for
this guard alone, the older principle that a duplicate guard never skips on a heuristic — every other
guard still obeys that (the Cashfree ones stay whole-string exact; `matcher.match_by_reference` is not
widened). The reason: a passbook carries no clean reference of its own, so the reference a person typed
onto a payment sits somewhere INSIDE a narration like `MMT/IMPS/600219693408/…`. Said in the module
docstring of `services/outflow_import/contains_guard.py`.

### The rule (all in the pure `contains_guard.py`)

1. **Ledgers by direction.** Withdrawal (`Debit`) → Paid Project Payments, Paid Project Expenses, Paid
   Non Project Expenses. Deposit (`Credit`) → every Project Inflow (no status). Never crossed. A line
   with NO direction reaches nothing (the parser leaves it blank only when it refuses to guess).
2. **Eligible tokens.** A stored reference is split on non-alphanumerics; the whole string (upper-cased,
   all whitespace removed) is kept too. A token counts if it is ≥ 6 characters, has a digit, is not
   a `BULD`+digits batch id and (since 2026-10-15) is not a bank branch code `^[A-Z]{4}0[A-Z0-9]{0,6}$`;
   a reference starting `DUMMY-` gives no token at all. So `ICICI`, `refund`, `Cashbook`,
   `TDS Receivable`, `0003`, `HDFC0000240` and `HDFC00000` never hit.
3. **Hit** = a token EQUALS the line's transfer id, or APPEARS INSIDE its match surface.
4. **Match surface** (`match_surface`) = the narration; when the narration has no run of 6+ digits and
   the cheque column is filled, narration + cheque number — so two identical-looking cheque lines stay
   apart. ⚠️ ONE function; #1259 stores this same text on settle.
5. **Date window** `CONTAINS_GUARD_WINDOW_DAYS = 15`, inclusive, between the line's date and the
   record's `payment_date`. A record with no payment date never hits. This guard only.
6. **Verdict** (`pick_recorded_group`, then the shared `status.derive_duplicate_guard_outcome`). Skip
   when, in order, ONE hit record (closest amount, then nearest date, then ledger + name), a
   SAME-REFERENCE group, or ALL hits agrees within ±₹5 (the settle window, listed in `amounts.py`).
   Otherwise `Mismatched` naming every hit with its ledger.

⚠️ **A line with a BLANK direction is checked against nothing** — narrower than the old exact guard,
which checked every ICICI row against Paid payments. Deliberate: a blank means the parser saw figures
in BOTH money columns and refused to guess, and any ledger choice would be the crossing the ruling
forbids. Live data had 0 such rows when this shipped.

**One record ⇒ one line across all imports** landed at #1258 — see the next section.

### Where it sits in the run

`match_batch` → `_guard_duplicates_only` (the ICICI fork, above the tier ladder): one call to
`candidates.load_recorded_by_contains(unfrozen rows)`, then per row `_recorded_group_for` →
`derive_duplicate_guard_outcome` → `_persist_row_outcome`. Frozen rows (Skipped / Settled / Partially
Allocated) are never read. The exact `load_paid_payments_by_reference` guard no longer runs on ICICI —
the replay proved the contains-guard catches every row it did. `_related_records` calls the SAME
`_recorded_group_for` for bank-statement rows, so a line links exactly the records its note names
(any of the four ledgers); gateway rows keep `_paid_duplicate_pools`.

### The query (`candidates.load_recorded_by_contains`)

- Filters ONLY on hit + eligibility + status + direction — **no amount, no date** (the pure module
  owns both, and an amount-off hit must come back to be named).
- Lines go in as a `VALUES` list with explicit placeholders, pre-normalised by `normalize_reference`.
- `amount::text` on every ledger, parsed by `normalize_amount`: works whether `Project Inflows.amount`
  is text or numeric, and a junk text value reads as 0 instead of failing the query.
- ⚠️ **The `gram` pre-filter is an index, not a rule**: a token can only be inside a surface if its
  first 6 characters are, so tokens whose opening 6 characters appear in no line are dropped before
  `strpos`. Without it the real 869-line statement took **37 s**; with it **1.2–1.9 s**, same 247-record
  pool.
- ⚠️ **`tok` and `near` are `AS MATERIALIZED`, and the keyword is load-bearing.** Inlined, PostgreSQL
  crossed every record with every line first and re-tokenised each reference inside that loop — 1.2
  million regex splits, **8.4 s for the 170-line August batch** (the 869-line statement happened to get
  a better plan, which is why the replay alone did not catch it). Materialised: 20 lines ~1 s, 170 lines
  1.8 s.
- ⚠️ **Page-load cost:** `_related_records` runs this query for the bank-statement rows on a page, so a
  page carrying ICICI rows pays ~1 s (the ledger is tokenised per call). A full 170-row batch's links
  took 0.8 s.
- ⚠️ **Known limit — NON-ASCII in a stored reference.** PostgreSQL's `\s` and `[0-9]` see less than
  Python's, so a reference holding a non-breaking space or a non-Latin digit can lose its WHOLE-STRING
  token in SQL (its ASCII pieces still hit). `TestTheContainsQueryMirrorsThePureTokens` pins the two
  tokenisers equal on the ASCII cases.
- Ledgers are a `ContainsLedger` table (`CONTAINS_LEDGERS`) so a test can point one at a scratch table.

### Replay of the real statement (read-only, 2026-09-14)

`sites/localhost/private/files/jan 26 to till date icici statement.xlsx`: 1,274 lines, **869 after
exclusions** (711 debit, 158 credit), parsed and excluded exactly as upload does, nothing written.

| | skips | Mismatched notes |
|---|---|---|
| old exact guard | 40 | 4 |
| contains-guard | **196** | **9** |

- **0 of the old 40 skips lost.**
- **Date gaps of the 196 skips: 192 same day, 3 at 1 day, 1 at 6 days** — none past 7, matching the
  measurement behind the 15-day window. 193 single-record skips; the 3 group skips are same-day
  bulk-upload records sharing one `INF/INFT/…/BULD…` or RTGS reference. No false skip found.
- ⚠️ **Divergence from "~6 Mismatched": 9.** Three are ONE case the spec already names as out of scope —
  the ₹4,21,606 Project Inflow `PAYIN-00076-03` whose reference covers three separate `NEDDLE AND THRE`
  credit lines (cross-row fan-in), each line reading `Mismatched` naming it. The other **6** are the
  expected noise: a stored `043572728741/BULD…` reference on two payments, a CGTMSE fee, a negative
  Non Project Expense (-₹10,46,393) whose reference holds an account number, two bulk Non Project
  Expenses (₹1,97,778 and ₹60,540) listing many IMPS references, and one inflow of ₹1 against a
  ₹1,17,688 cheque.

### Tests

- Pure `test_contains_guard.py` (**40**): normalisation, tokens, junk refs, `DUMMY-`, `BULD`, a 6-digit
  cheque, `610415565123 ICICI` via its piece, cheque twins, a line matching its own stored surface,
  SGST/CGST legs on a transfer id, 15 in / 16 out, direction, grouping order, and a purity fence.
  **23 rule-breaks run, every one RED**; one redundant sort key found this way and deleted.
- `test_review.TestTheICICIContainsGuard` (**17**): a synthetic statement with random references dated
  2031 so live data cannot interfere — each of the four ledgers skips by direction, a deposit never hits
  a payment, amount off → Mismatched naming the record, transfer-id equality, junk refs, 16 days out,
  a frozen row untouched, links on both row reads, re-run idempotent and a stale note cleared.
  **8 wiring/rule breaks run: 7 RED**; the `DUMMY-` break stays green at this level only because the
  query filters `DUMMY-` too — the pure suite catches it.
- `test_review.TestTheContainsQueryReadsATextOrNumericAmount` (**2**): the query over a varchar and a
  numeric scratch `amount` column.
- `test_review.TestTheContainsQueryMirrorsThePureTokens` (**1**): 14 tricky references through BOTH the
  SQL tokeniser and `find_hits` over one scratch table; the hit sets must be EQUAL (and equal a named
  set, so it cannot pass on two empties). **5 SQL rule-breaks run, every one RED** — one first stayed
  green, which added the `6002 1969 3408` whole-string-only case.
- `TestABankStatementIsDuplicateGuardOnly.test_the_guard_only_path_names_none_of_the_settlement_machinery`
  INVERTED: the exact guard's helpers are now forbidden on that path; the contains pool and picker are
  required.
- ⚠️ **An IMPS narration ending in `IDFB0020101` is EXCLUDED at upload** (`platform_cashfree`, a wallet
  top-up). A fixture built on one never reaches the match run; the exclusion note lands in
  `skip_reason`, not `outcome_note`.

## #1258 (2026-09-14) — ICICI duplicate skip: one record justifies one line, across all imports

**Why.** A counterparty's bank ACCOUNT NUMBER typed as a payment's reference sits inside every
narration to that counterparty. Under #1257 alone, last month's record would silently skip next
month's genuine payment of the same amount. Now a ledger record can justify skipping at most ONE
statement line — in this batch or any other. ICICI contains-guard only; the exact Cashfree guards are
unchanged. Re-importing the SAME line is still caught at upload (already-imported check).

### What counts as "already used" (a `contains_guard.RecordClaim`)

- **The basis of a duplicate skip** — `Outflow Import Row.duplicate_basis`, a JSON list of
  `{target_doctype, target_name}`, read only while the row is `Skipped` (an admin un-skip in Desk
  releases the records with no edit).
- **A settlement** — a `Settled` `Outflow Row Match` (every settle and every create-from-import writes
  one). A `Reversed` leg claims nothing.
- A line's OWN claim never blocks it (matched on `import_row`), so re-running a batch keeps its skips.

⚠️ **Why a row field, not a new `Outflow Row Match.match_kind`.** A match record means money was
written: `allocation` sums it, several readers join/EXISTS it on that premise, the controller only
creates `Settled`, and its partial unique index on `Settled` is the idempotency guarantee. A skip
writes no money. Do not "tidy" the basis into that table.

### The rule (pure, `contains_guard.pick_recorded_group(row, hits, claims)`)

1. Drop claims whose `import_row` is this line.
2. Run the #1257 precedence (one record → same-reference group → all hits) over the UNCLAIMED hits.
   If that agrees within ±₹5, skip on it — so a genuine second payment recorded under the same
   reference still skips on its OWN record (the SGST/CGST legs now take one record each).
3. Otherwise run it over EVERY hit. If that agrees only because of a claimed record, return the group
   with `used_by` set → `status.derive_duplicate_guard_outcome` makes the line `Mismatched` with
   `SKIP_BLOCKED_RECORD_USED`: *"Not skipped: Project Payment X already accounts for another statement
   line (a line skipped in batch B / recorded from batch B). One record can justify skipping only one
   line -- check whether this is a second, genuine payment."* (`receipt` for an inflow).
4. An amount-off hit reads the #1257 delta note whether or not its record is used.

⚠️ **Which line keeps a shared record is ORDER, not date.** Inside one run, lines claim in
`_load_rows` order (added_on, name). Across batches, the batch whose match runs FIRST keeps the record
— even if a later-matched batch holds an earlier-dated line. The spec allows this; the note on the
blocked line names the batch, so a reviewer can find the other line.

**The basis shape has ONE owner (ADR-0010 B2):** `contains_guard.encode_basis` / `decode_basis` /
`basis_entries` and the key names `BASIS_DOCTYPE_KEY` / `BASIS_NAME_KEY` (which the claims SQL reads);
`contains_guard.skip_basis` decides whether an outcome has one. `review.py` only calls them.

### Where it sits in the run

`_guard_duplicates_only`: pool → `candidates.load_record_claims(pool)` (one query: Skipped bases via
`json_array_elements` + Settled matches) → per row, in `_load_rows` order (added_on, name):
`_recorded_group_for(row, pool, claims)` → outcome → `_skip_basis` → `_persist_row_outcome(...,
duplicate_basis=)` (written on EVERY run, blank unless this run skipped on a group) → the skip's claims
are appended so later lines in the same run see them. `_related_records`: a Skipped line with a stored
basis links that basis; every other bank line derives through the same pool + claims, so a blocked
line links the record its note names.

⚠️ **Known gap: skips made BEFORE #1258 have no basis and claim nothing.** Dev had 0 such ICICI rows
(88 Cashfree duplicate skips, out of scope). Any older ICICI duplicate skips on production (not measured
here) would not block a later line — the #1261 preview counts them ("Older ICICI skips with no stored basis") before the first production run.

### Replay of the real statement (read-only, 2026-09-14)

Same 869 lines as #1257, in match-run order: **196 skips without the rule, 196 with in-run claims,
196 with stored + in-run claims** (0 stored claims on the 247 pool records). Cost 0, as measured.

### Tests

- Pure `test_contains_guard.TestOneRecordJustifiesOneLine` (**11**) + the SGST/CGST test now asserts each
  leg takes its own record. **All 12 RED** under reverted rules (claims ignored: 5; own-claim blocks /
  no amount check / any claim blocks: 3; a skip claiming only its first record: 1; no unclaimed-first
  pass / no `is_success` check / no basis validation: the 3 added after review, which pin that unused
  records adding up WIN over a used single record, that only an unblocked skip has a basis, and that
  a junk stored basis reads as empty).
- `test_review.TestOneRecordJustifiesOneLineAcrossImports` (**9**): basis persisted and blank otherwise;
  a second line in the same batch, a line in a LATER batch, and a line on a record a Cashfree row
  SETTLED are all Mismatched naming the record; twins skip on distinct records; blocked lines link
  the record; re-running both batches changes nothing; no match record is written. ⚠️ The re-run test holds partly
  because `Skipped` is FROZEN, so "a line never blocks itself" is not reachable through the API — the
  pure `test_a_line_is_never_blocked_by_its_own_claim` is what pins that check. Wiring probes:
  claims off (5 RED), stored claims off (4), settlements not claiming (2), basis not persisted (4),
  blocked group unlinked (1). `test_a_skip_writes_no_match_record...` is a design pin (green under
  every probe by nature).
- Helper `_stage_icici_statement` now builds every synthetic ICICI statement in `test_review`.

## #1259 (2026-09-14) — ICICI settles store the full bank narration as the reference

**What.** When an ICICI row settles a record or creates one, `utr` / `payment_ref` now holds the line's
whole MATCH SURFACE -- `contains_guard.match_surface`: the narration, plus the cheque number on a
cheque-clearing line with no run of 6+ digits -- instead of the short reference the parser extracts.
Cashfree keeps its clean bank reference; Cashbook keeps its transaction id. Why: the parser extracts no
reference at all from many lines (a GST challan `GIB/<number>/DTAX ...`, FD closures), so their record
stored nothing a later statement could find; storing the surface lets the contains-guard find it again.

### ⚠️ The ordering rule

**The full-narration write must never ship ahead of the contains-match (#1257).** An exact compare of
a short reference against a stored narration finds nothing, so every exact guard goes blind to an
ICICI-settled record. Every guard that reads a stored reference therefore sees a narration now:

| Reader | Before | Now |
|---|---|---|
| ICICI match run | contains-guard (#1257) | unchanged |
| Manual UTR / import collision guard (`reference_guard.assert_reference_is_free`) | `utr = typed` | `utr = typed` **or** the stored `utr` CONTAINS an eligible token of it (`contains_guard.reference_is_inside`, same token rules). Both call sites (`_fulfil_payment`, `settle._assert_reference_is_free`) get it -- one function. SQL `strpos` pre-filter, pure predicate confirms |
| Create inflow's second duplicate lookup (`inflows._already_booked`) | exact `BTRIM(utr) = bank_reference_no` + identity | the contains-match: same pool, same picker with #1258 claims, same verdict (`derive_duplicate_guard_outcome` → `skip_basis`). Refuses exactly when the match run would SKIP. Amount-off hits do not refuse (the "anyway?" flow is #1260) |
| Reversal (`reverse_allocation` → `unreconcile.leg_verdict`, the re-point refusal; `_revert_payment` until #1271) | stored `utr` == one value | stored `utr` in `settlement_references_of_row(row)`: the current surface AND the pre-#1259 value, so earlier ICICI settles stay reversible |
| Cashfree guards (`load_paid_*_by_reference`) | whole-string exact | **unchanged** (owner ruling) -- a Cashfree row cannot see an ICICI-settled narration; accepted |

### No backfill

`settlement_reference_of_row` recomputes the surface from the row's own `remarks` + `reference_id` for
a passbook row EVEN WHEN the column is filled -- a row staged before #1259 stored the short reference.
New uploads store the surface at ingest through the same resolver (`remarks` is now a REQUIRED keyword
of `resolve_settlement_reference`, so no caller can silently drop the rung). The B9 backfill patch is
append-only history and still restates the old ladder; for ICICI the read-time rung supersedes it.

### ⚠️ A re-imported line is RECOGNISED, not SKIPPED

The ticket said "re-importing ... → Skipped by the contains-match". Under #1258 a record created or
settled by an import row cannot skip a DIFFERENT line, so a later statement's line on that money lands
`Mismatched` with *"... already accounts for another statement line (recorded from batch B)"* and links
the record. Re-uploading the very same line is still caught at upload by its identity. #1258 is the
newer owner rule and was kept.

### ⚠️ Cheque twins -- the cheque number only helps when no payee piece is a token

Two cheques with identical narration and amount stay apart because the stored whole token ends in the
first cheque's number. But a payee PIECE that is itself an eligible token (6+ chars with a digit, e.g.
`INFRA2021`) matches both lines regardless -- that is #1257's token rule, not changed here.

### ⚠️ Two consequences of putting containment in the ONE UTR guard (flagged at review, kept)

- **It also runs when an import settles a payment** (`settle_row` / `allocate_row`, Cashfree too), not only
  on the manual fulfil. `reference_guard`'s standing rule is that its two call sites MOVE TOGETHER -- a
  guard only one of them knows about refuses a person on a value the other path wrote. So a Cashfree bank
  reference sitting inside another payment's stored ICICI narration is now a hard refusal on settle, like
  an exact collision always was. The "…anyway?" confirmation for Create/Link is #1260's; if the owner
  wants the import side confirmable rather than refused, that is where it goes.
- **A typed reference is split into pieces**, the same eligibility rules as the contains-guard: typed
  `610415565123 ICICI` is found by its `610415565123` piece. A typed value with an unrelated 6+-char
  digit-bearing piece (`INV 2024-000123` → `000123`) refuses wherever that piece appears in a stored `utr`.
  Accepted as "same eligibility rules" (#1252); narrow to the whole typed token if it misfires in use.

### Tests (every new one shown RED under a reverted rule)

- Pure: `test_settlement_reference` (`TestTheBankStatementRung`, read-time rung, `TestWhatASettleMayHaveWritten`),
  `test_sources.TestTheMatchSurfaceQuestion`, `test_contains_guard.TestAReferenceInsideAStoredOne`.
- API: ICICI settle to a payment / cheque line / Cashfree control (`test_settle_payment`), settle to an
  expense / create expense / cheque line / Cashfree control (`test_expenses`), create inflow + non-project
  receipt pins INVERTED to the surface (`test_inflows`), the UTR guard inside a narration + the import
  side + an unrelated UTR (`test_settle_payment`), Create-inflow contains-match (narration, words-around;
  amount-off and junk no longer refuse -- two pinned tests inverted), reversal of a narration leg, a
  pre-#1259 leg, and a re-pointed control (`test_reverse_allocation`), and a later statement's line
  recognised + a cheque twin not matched + the SAME line re-uploaded lands Skipped (a pin on the upload
  identity check, green by nature) (`test_review.TestAnICICISettleIsFoundAgainWhenItsMoneyReappears`),
  and the UTR guard's SQL pre-filter finds a lower-case, space-split narration the pure rule finds
  (`test_the_sql_pre_filter_finds_what_the_pure_rule_finds`, RED with an un-normalised `strpos`).
- RED probes: ICICI rung off (16 RED, Cashfree controls green); cheque number dropped (4); containment
  off (5); inflow lookup back to exact (2); reversal accepting only the current value (1).
- ⚠️ Refusal tests in `test_inflows` go through `_refusal` and plant with a per-test purge: a bare
  `assertRaises` LEAKED real inflows when the guard was reverted, and a planted record left for the class
  refused the next test's (same, still-open) row.

## #1260 (2026-09-14) — Link, Allocate and Create refuse a line whose money is already recorded

**What.** The five buttons that record money from a line -- **Link** (`settle_row`), **Allocate**
(`allocate_row`), **Create expense** (`create_expense`), **Create inflow** (`create_inflow`) and **Create
non-project receipt** (`create_non_project_receipt`, since replaced by `create_non_project_inflow` at #1266;
`create_vendor_refund` and `link_lines.link_rows_to_expense` joined later) -- now ask the match run's own
question before they write, even if no match run ever ran:

| The match run would… | The endpoint… |
|---|---|
| **Skip** the line (the money is already recorded) | refuses with `MoneyAlreadyRecordedError`, naming the record(s). Nothing is written |
| leave it **Mismatched** naming a record (amount off by more than ₹5, or #1258's record already used by another line) | refuses with `RecordedMoneyNeedsConfirmationError` **unless** the call carries `confirm_mismatch` |
| find nothing | proceeds exactly as before |

**`settle_row_partial` runs it too** (added at review): it is Link to a larger Approved payment from the
same dialog, and without the guard a line already Paid on an expense could be part-settled onto a payment
-- `settle_payment`'s UTR guard sees only references on other PAYMENTS.

The screen catches the second error (by `exc_type`), shows **"Create anyway?"** / **"Link anyway?"** with the
server's own sentence, and re-calls with `confirm_mismatch: 1` (the partial settle takes the same dialog). A duplicate is never overrulable. The bulk
confirm cannot ask, so its failure line adds *"Open the transfer to record it anyway."*

### The shape -- one verdict, one group, one guard

- **Pure verdict:** `status.derive_recorded_money_verdict(row, group)`. It reads `_already_recorded_outcome`,
  the rule-3 branch factored out of `_failed_or_already_paid` -- the SAME branch the match run reads -- and
  returns the run's own note. `TestRecordedMoneyVerdict.test_it_agrees_with_the_match_run_on_every_shape`
  pins Skipped ↔ refuse and Mismatched ↔ ask. The refactor moved #1258's `used_by` check into that branch
  (after the failed-transfer rule, which is equivalent); the whole pure suite is unchanged.
- **Group:** `review._recorded_money_group(row, batch, writing)` -- the fork `match_batch` takes, on the
  BATCH source: a bank statement asks the ICICI contains-guard (with claims), every other source (Cashfree,
  Cashbook, legacy) the exact Paid-reference guard (`_paid_duplicate_for`).
- **Guard:** `expenses._guard_money_not_recorded(staged, doc, confirm_mismatch, writing)`, after the direction
  guard and BEFORE the savepoint. It only reads, so a refusal writes nothing.

### ⚠️ Two exclusions, both load-bearing

- **A record this line already settled is not its duplicate.** An Allocate leg writes the line's reference
  onto a Paid payment; without the exclusion every second Allocate on a partly allocated transfer refused
  itself (`test_a_line_s_own_earlier_legs_never_refuse_its_next_one`, RED without it). The match run never
  meets this -- a partly allocated row is frozen there.
- **Nor is a record the call is about to write (`writing`).** A Link target already Paid is refused by the
  settle with `AlreadyPaidError`, the distinct "somebody beat you to it" error a bulk confirm reads.
  `test_settle_payment.test_an_already_paid_payment_is_refused_DISTINCTLY` went red when the guard counted
  the target. No hole: such a target is refused either way.

### ⚠️ ACCEPTED RACE -- two lines of the same money, recorded at the same moment (#1262, owner ruling 2026-09-14)

The ticket says the guard runs "under the row lock". `allocate_row` runs it under its `FOR UPDATE` row lock.
`settle_row`, `settle_row_partial` and the three creates take NO row lock today, by the decision recorded on
`settle_row` (#1250 deliberately did not add one: it changes the lock order and the concurrent-refusal
shape). A second concurrent write on the SAME row still fails at the row update.

**What is not serialised, on ANY path including Allocate:** two reviewers recording two DIFFERENT lines that
describe the same money, at the same moment. Both guards can read "not yet recorded" before either commits.

**⚠️ A ROW LOCK DOES NOT CLOSE THIS, and #1262 found that the ticket's own first option would not have.**
Each line takes its OWN row lock, so neither reviewer waits for the other -- which is also why
`allocate_row`'s lock leaves it open. The only fix is ONE lock shared by all six callers (a
transaction-scoped Postgres advisory lock taken before any other lock, so the lock order stays uniform),
at the cost of serialising every record-money write and re-measuring the #1246 / #1250 concurrent tests.

**The owner chose to ACCEPT the race for now** (#1262): it needs two reviewers acting on two lines of the
same money inside the same split second. Nothing in the code changed; the guard's docstring records the
ruling. If it is ever revisited, do not add a per-row lock believing it closes this.

### The known gap is closed

`inflows.py`'s header recorded that `create_non_project_receipt` and `create_expense` had no ledger
duplicate check. Both run the shared guard now; the note is replaced. What remains is the owner's ruling,
not a gap: a deposit reads Project Inflows (and, since #1268, Non Project Inflows) only, so a receipt
booked earlier as a negative Non Project Expense is not found. `inflows._already_booked` is deleted -- the shared guard does its job and more.
`create_inflow` keeps `_already_created_by_import` (it names the batch) and runs it first.

`settle_expense` (the deprecated alias) passes `confirm_mismatch` through to `settle_row`.

### Tests (every new refusal shown RED under a reverted rule)

- Pure: `test_status.TestRecordedMoneyVerdict` (6).
- API, new `test_recorded_money_guard.py` (13): the worked example (a Cashfree ₹5,000 line Paid on one
  expense cannot Link another Approved ₹5,000 expense), Link amount-off refused then confirmed, ICICI Link
  via the narration, Allocate duplicate + amount-off + own-legs, Create expense Cashfree-on-a-payment +
  ICICI + amount-off confirmed; three clean-row controls; the partial settle refusal on the REAL split
  fixture (`PartialSettlementFixture`, so without the guard the split succeeds -- a first draft on a
  bare PO went red for the wrong reason); and an F1 parity pin that the frontend matches the exception
  class name. `test_settle_payment.test_a_failed_settle_rolls_the_split_back_and_leaves_no_orphan` now
  passes `confirm_mismatch`: its decoy Paid payment is also amount-off recorded money, and the guard
  would otherwise stop the call before the settle failure it exists to test. The planted "already recorded" record is an
  EXPENSE wherever the target is a payment, so `settle_payment`'s UTR guard cannot answer first.
- API, `test_inflows.TestTheDuplicateGuards`: booked-by-hand refusals now raise `MoneyAlreadyRecordedError`;
  `test_a_different_amount_on_the_same_reference_is_not_refused` INVERTED to
  `..._asks_before_recording` (refused, then recorded with the flag); receipt duplicate + receipt amount-off.
- Vitest (`outflowTableModel.test.ts`, 5): `needsRecordAnywayConfirmation` keys on the class name only,
  `recordAnywayWording` (Create for new/inflow/receipt, Link otherwise), `bulkRecordAnywayHint`.
- RED probes: guard a no-op → 8 of 11 new API tests + all 6 inflow/receipt guard tests fail (clean controls
  pass); own-legs exclusion off → the own-legs test fails; partial guard off → the partial test fails with
  "MoneyAlreadyRecordedError not raised".
- Residence check: backend rules B1/B2/B3 hold. F2/F5 fail identically with and without this change
  (224/207, 119/116 -- pre-existing drift in other files).
- Browser (dev, Administrator, :8080): a Cashfree ₹4,321 line with a Paid ₹5,321 expense on its reference →
  Create expense showed "Create anyway?" naming the expense and the ₹1,000 gap; Cancel left the row
  Mismatched with no match record; "Create anyway" settled it. Fixture data deleted afterwards.


## #1261 (2026-09-14) — read-only production preview of the duplicate skips, run BEFORE the first match run

**The step.** Before the first match run on production (or any site that has not yet run the #1256–#1258
rules), the owner runs the preview and reads it. A skip cannot be undone from the screen; this is where
it is seen first.

```bash
bench --site <site> execute nirmaan_stack.api.outflow_import.duplicate_preview.run > duplicate-preview.txt
# one import only:
bench --site <site> execute nirmaan_stack.api.outflow_import.duplicate_preview.run --kwargs "{'batch': 'OFI-26-00001'}"
```

It prints, per batch (in "Match all" order, oldest uploaded first), every unfrozen row the guards would
**SKIP** or leave **MISMATCHED naming a record**: row, date, amount, narration (60 chars), the verdict
sentence the run would write, and the record(s) with their ledger and amount. `(unchanged)` marks a row
already carrying that verdict. Then a count summary, plus **older ICICI duplicate skips with no stored
basis** (#1258's known gap — they claim no record, so that record can still justify a second line).

### ⚠️ It writes nothing, and the DATABASE enforces it

`run()` does `frappe.db.rollback()` → `frappe.db.begin(read_only=True)`, checks `SHOW transaction_read_only`
is `on` (else refuses to run), builds the report, rolls back, then prints. A write anywhere inside raises
`frappe.InReadOnlyMode`. `bench execute` commits after the call — the rollback leaves it nothing.
`build_preview()` is the report as data (also read-only by construction, but only `run` holds the fence).

### ⚠️ It asks the run's own questions — no copy

- ICICI: `review._contains_guard_outcomes(batch, matchable, carried_claims)` — the loop was LIFTED out of
  `_guard_duplicates_only`, which now persists from it. One loop, so the preview cannot drift from the run.
- Every other source: `review._paid_duplicate_for` over `review._paid_duplicate_pools` (the gateway run's pools).
- Verdict: new `status.derive_guard_verdict(row, group)` = rules 2 + 3 (`_failed_or_already_paid`), the branch
  BOTH match-time derivers take first. `None` → not listed.
- Rows: everything not in `review._FROZEN_ROW_STATUSES` (so Matched and Error rows too — the run takes them),
  not only Mismatched / Pending as the ticket worded it.
- **Cross-batch claims are simulated.** A real run persists each ICICI skip's basis and a later batch reads
  it (#1258); the preview persists nothing, so it carries those claims to later batches itself. Matching
  batches one at a time in a DIFFERENT order can move which of two lines keeps a shared record.
- Not simulated: the gateway stack pass can rewrite the note of a guard-Mismatched row. It never touches a
  skip (a Skipped row is frozen).

### Verification

- API `test_duplicate_preview` (13): whole-table snapshot identical before/after `run()`; a write inside
  the preview raises `InReadOnlyMode`; every verdict kind present (Cashfree expense skip + amount-off, ICICI
  skip + amount-off, a later-batch line blocked by an earlier batch's preview skip); frozen + no-hit rows not
  listed; records named; then a REAL `match_batch` over the suite's batches equals every entry (status and
  note) and nothing unlisted is skipped; the basis-less ICICI skip is counted; output grouped by batch with
  the summary; `run` returns `None`; single-batch mode; a mistyped batch is REFUSED (an empty report would read as
  "nothing will skip" -- both reviewers flagged it). Pure `test_status.TestGuardVerdict` (2).
- Pin in blast radius: `test_review.test_the_guard_only_path_names_none_of_the_settlement_machinery` now reads
  `_guard_duplicates_only` AND `_contains_guard_outcomes`, and asserts the run calls the shared loop (RED when
  the run inlines its own loop again).
- Gates: pure outflow suite 971, all 15 outflow API suites green in the container. Residence B1-B3 hold; F2/F5
  fail with the same pre-existing frontend drift (224/207, 119/116) -- no frontend touched.
- RED probes: read-only transaction removed → "InReadOnlyMode not raised"; claims not carried → 4 fail;
  frozen filter removed → 2 fail; verdict reduced to rule 3 → the pure failed-transfer shape fails.
- Localhost real data (2026-09-14): `run()` wrote nothing (snapshot equal); 14 open batches / 152 rows, 0
  verdicts — the earlier slices' runs already skipped them. So, non-vacuously, inside one ROLLED-BACK
  transaction with commit blocked: all 107 existing duplicate skips reopened → preview 107 skips → real
  `match_batch` over the same 16 batches: 259 rows compared, **0 disagreements**; database identical after.

## #1252 browser walk (2026-09-14) — what the screen showed, and two text fixes

Walked on dev with a planted `WALK1261` fixture (every record deleted afterwards, residue checked 0).
**Passed on screen:** a Skipped ICICI deposit links to its Project Inflow and the link opens exactly it;
long UTR / payment_ref cells truncate with a full-text tooltip (Inflows, Payments Done) and search inside
them; Link on an amount-off line asks "Link anyway?" naming the record (Cancel writes nothing, confirm
settles and stores the full narration); Link and Create on a line recorded AFTER the match run are refused
with no "anyway"; Allocate on an amount-off line asks, then settles both legs; partial Link on a duplicate
line is refused and writes nothing; the "Not skipped: … already accounts" note is readable on hover.
Not done on screen: the voucher PDF download (a file download needs the owner's OK; the 40-char cap is unit
tested) and the Create inflow / receipt refusals (API tested).

**Fixed from the walk:**
- **The amount-off note printed raw amounts** — "500.000000000" from a Currency column, "900.0" on the
  Allocate path. `status._delta_note` now prints both `:.2f`; pinned by
  `test_status.TestTheAmountOffNoteReadsAsMoney` (3, RED before the fix).
- **"already recorded as Paid by hand" on the Skipped figure was false for most of it** — the figure also
  holds a received Project Inflow, lines excluded as not spending, lines imported before, and lines a person
  skipped. The chip hint, the Skipped dialog sentence and its filter button now read **"skipped on purpose"**
  / **"On purpose"** from ONE constant pair in `outflowTableModel.ts` (`SKIPPED_ON_PURPOSE_PHRASE` /
  `_LABEL`), pinned by vitest. Browser-checked on `OFI-26-00005`.

**Logged, not fixed:** #1269 — partial Link asks "Settle and carry the rest?" before saying the money is
already recorded (safe — nothing is written — but the refusal should come first).

## #1269 (2026-09-14) — a partial Link says "already recorded" BEFORE it asks "settle and carry the rest?"

**The defect.** Normal mode, one Approved payment LARGER than the line. `settleBlocker` fires and the screen
opened "This record is larger than the transfer — Settle ₹X and carry the rest?" without asking the server
anything. Only when the reviewer pressed it did `settle_row_partial` run the #1260 guard and refuse. Nothing
was written, but the reviewer answered a question about a split that could never happen. The ordinary Link
and Create already refused at the first click.

**The fix.** A read-only endpoint `expenses.check_partial_settle(row, target_name)` → `{"ok": True}` or the
same exception the write would throw. `DecisionDialog.handleConfirmClick` awaits it (through the page's
`handleCheckPartialSettle`) ONLY when the split would be offered (`partialShape` non-null); a refusal lands
in the dialog footer, like any refused settle, and the question never opens. A pick with no offer opens
"cannot be settled here", which asks nothing, so it is not checked.

- **⚠️ ONE HELPER, NOT A COPY.** `_guard_partial_preconditions(row, target_name, confirm_mismatch)` holds
  `_load_settleable_row` → `_guard_is_a_debit` → `_guard_money_not_recorded(writing=[payment])`, and BOTH
  `settle_row_partial` and the check call it. The check cannot pass a line the write refuses on those guards.
- **⚠️ AN AMOUNT-OFF HIT PASSES THE CHECK (`confirm_mismatch=True`).** It is a question the reviewer may answer
  yes to, so the order stays: split question, then "Link anyway?". Only the refusals nobody can overrule go
  first. If the owner wants the amount-off question first too, that is a new ticket.
- **⚠️ `_assert_partially_settleable` IS NOT IN THE CHECK.** It takes a row lock inside the write's savepoint.
  The screen's `partialOffer` mirrors that gate; a payment that changed between the two still refuses after
  the question, as before.
- **Fail closed.** A dropped check request shows "Could not check this transfer." and keeps the question shut.
- **Stale answers are dropped.** The dialog compares `row|record` before and after the await (a ref), and a
  second click while a check is out does nothing — an answer about one record never opens the question for another.
- **Tests:** `test_recorded_money_guard.TestPartialSettleRefusesRecordedMoney` +3 (the check refuses the
  worked example and writes nothing; a clean line passes and writes nothing; an amount-off hit passes the
  check and the write still asks). The refusal test was shown RED with the guard removed from the check.
  The ORDERING is a React callback (no DOM env), so it was verified live on dev: a planted ₹10,000 Cashfree
  line with a Paid Non Project Expense on its reference, picked against `PAY-00107-110` (₹34,031) → the footer
  refusal, no split dialog; the expense removed → the split dialog opens; Cancel; nothing written; fixtures purged.

---

## #1266 (2026-09-14) — a bank credit settles as a Non-Project Inflow

ADR-0016 Amendment A-D2. The Decision Dialog's "non-project receipt (stored as a negative non-project
expense)" card is replaced by **"Create a non-project inflow"**. A credit row now offers exactly two
cards: *Create a project inflow* and *Create a non-project inflow*.

**Endpoint** `api/outflow_import/inflows.create_non_project_inflow(row, inflow_type, description=None,
confirm_mismatch=False)` — the `create_inflow` pipeline: access → load a settleable row → credit guard →
recorded-money guard (#1260) → savepoint → create → `record_settlement` → `refresh_row_allocation` →
batch rollup → commit → attach the statement file. **Service** `settle.create_non_project_inflow_from_row`
writes `inflow_type`, `description`, a **positive** `amount` (the bank magnitude), `payment_date` = the
line date, `utr` = the full `settlement_reference`, and the statement into `inflow_attachment`.

**Refusals, each writing nothing:** a non-credit row (endpoint AND service, `InflowNotRecordableError`),
a zero/negative magnitude (`AmountMismatchError`), a missing or unknown type and Others without a
description (`InflowNotRecordableError`), an already-settled row (`_load_settleable_row`).

- ⚠️ **The type rule has ONE home: `services/non_project_inflows.inflow_type_problem`** (pure). The
  doctype's `validate` and the service both ask it, so the import cannot accept a pair the doctype
  refuses. ~~The description is NOT defaulted server-side; the dialog prefills it~~ — **superseded
  2026-10-15**: the dialog starts it EMPTY and the server fills a blank one ("payer - narration",
  `settle._default_description`) only AFTER the type rule has judged the TYPED value, so a blank on
  Others still refuses. See invariant 17.
- `Non Project Inflows` joined `ledgers.RECEIVED_LEDGER_DOCTYPES` (display order: Project Inflows,
  Non Project Inflows, Non Project Expenses), `LEDGER_NOUNS`, and `settle._STATEMENT_ATTACHMENT_FIELDS`
  (`inflow_attachment`). It is NOT in `LEDGER_DOCTYPES` / `SETTLEABLE_STATUSES` — created, never settled.
- **Screen model:** `DecisionTarget` `"receipt"` → `"nonProjectInflow"`, form `newNonProjectInflow
  {inflowType, description}`. `isConfirmable` needs a credit row, an open status, one of the page's
  `INFLOW_TYPES`, and a description when `descriptionRequired` (both read from
  `pages/non-project-inflows/nonProjectInflowModel.ts`, never restated). `settlementLink("Non Project
  Inflows", …)` lands ON the record via `nonProjectInflowHref` (the page's URL-synced name search).
  `receiptStoredAmount` is deleted.
- **Settled lines link their record (owner pick A, found on the live walk).** `review.get_outflow_rows` — the screen's ONLY row read — sent `matches: []` on every row, so a line settled by CREATING a record (Project Inflow, Non-Project Inflow, new expense) showed no link. It now sends each page row's live `Settled` legs through `review._settled_matches_by_row`, the one query `get_batch_rows` shares, and `_with_order_names` stamps payment legs as before.
- **Not here:** the credit-side duplicate pool did not yet read `Non Project Inflows` — closed by #1268 below.
  No back-link field on any doctype; the manual expense dialogs and existing negative expenses are
  untouched (A-D3).
- Tests: `api/outflow_import/test_inflows.py` (`TestTheNonProjectInflow`, `…Refusals`,
  `TestTheReceiptPathIsGone`, the ported recorded-money cases); `outflowTableModel.test.ts`.

---

## #1268 (2026-09-15) — the duplicate check covers Non-Project Inflows

ADR-0016 Amendment A-D2, closing R4 "Project Inflows only, for now" of `outflow-duplicate-skip-plan.md`.
A bank credit already recorded as a `Non Project Inflow` is now handled exactly like one recorded as a
`Project Inflow`.

- **Match run (ICICI contains-guard).** `contains_guard._LEDGERS_BY_DIRECTION[Credit]` is
  `(Project Inflows, Non Project Inflows)`, and `candidates.CONTAINS_LEDGERS` reads
  `tabNon Project Inflows.utr` (no status filter — inflows have none). Same token rules, same 15-day
  window, same ±₹5: amount agrees → `Skipped` "Already recorded as received on Non Project Inflow NPI-…";
  amount off → `Mismatched` naming the record. One record, one line (#1258) holds unchanged — the
  claims read every `Outflow Row Match`, whatever the target doctype.
- **"Received", not "Paid".** `status._is_receipt_group` / `_record_sentence` key on
  `ledgers.INFLOW_DOCTYPES` (both inflow books; also the contains-guard's Credit ledgers). ⚠️ NOT `ledgers.RECEIVED_LEDGER_DOCTYPES` — that display
  order also holds `Non Project Expenses` (the removed B7 negative receipts), and a doctype test over it
  would call every Paid Non Project Expense "received".
- **Create time.** `create_non_project_inflow` now runs `_guard_not_already_recorded` before the
  recorded-money guard, like `create_inflow`. `inflows._already_created_by_import` looks for a match
  record of EITHER inflow doctype for the transfer id, so both endpoints refuse a credit an earlier
  import already recorded in either book (`InflowNotRecordableError`, naming the record and its batch).
  A person-entered record is refused by the shared recorded-money guard, which now reads both books.
- **Links.** `review._related_records` needed no code change — it reads the same guard group — so a
  skipped line links its Non Project Inflow.
- Tests: `services/outflow_import/test_contains_guard.py` (`TestDirection`, `TestOneRecordJustifiesOneLine`
  NPI cases); `api/outflow_import/test_review.py` `TestTheICICIContainsGuard` (`npi`, `npi_off`,
  `npi_twin1/2` lines; `TestInflowDoctypeSpelling` pins `NON_PROJECT_INFLOW` too);
  `api/outflow_import/test_inflows.py` `TestTheNonProjectInflowDuplicateGuards`. The one-record rule
  ACROSS batches is pinned purely and at create time; the bench match-run case is same-batch (the
  claim reader is doctype-agnostic).
  Every bench case shown RED with the ledger row and the create-time guard reverted.


## #1271 (2026-09-15) — unreconcile prep: one decision module, one all-or-nothing write path

No user-visible change. First slice of #1270 (Unreconcile, Skip and Unskip).

- **Decision:** `services/outflow_import/unreconcile.py` (pure). `leg_verdict(LegFacts)` returns
  `revert_payment` or `refused` (reason sentence + title + `fix_at`). It reproduces every refusal
  `reverse_allocation` made, byte for byte and in the same order: already Reversed, not a Project
  Payments leg, payment not found, non-zero TDS, balance half of a split, settled half of a split,
  amount differs from the leg (exact), status not Paid, reference not one of
  `settlement_references_of_row`. `_guard_leg_is_plainly_reversible` is gone; its reasoning moved
  into the module docstring.
- **Write:** `api/outflow_import/unreconcile.unreconcile_row(row, legs | "all", reason)`. **Not
  whitelisted yet** — the narrower Admin + Accountant Lead gate comes in a later slice, and until then
  the only way in is `reverse_allocation`. Lock order row → legs → targets (sorted), the same
  row-then-payment order as `allocate_row`; before #1271 a reversal took no row lock. Verdicts are
  computed for every leg before any write; one refusal throws that leg's sentence and writes nothing.
  Writes go in one savepoint; then `refresh_row_allocation`, the batch rollup, commit.
- **Concurrency:** wrapped in `concurrent_writer_refusal_as_sentence`, so a concurrent writer now gets
  `CONCURRENT_ALLOCATION_MESSAGE` on a reversal too (it used to get raw database text).
- **`reverse_allocation`** keeps its URL, arguments, response and sentences; it is a wrapper with one
  leg. It imports `unreconcile` inside the function because `unreconcile` imports `expenses`.
- **Docs corrected:** a whole-transfer `settle_row` DOES write a leg. The Split-routing rationale in
  this doc, ADR-0020 and `allocationView.ts` said otherwise.
- **Tests:** `services/outflow_import/test_unreconcile.py` (13, fact-snapshot table),
  `api/outflow_import/test_unreconcile_row.py` (14: two legs one refused writes nothing, `"all"`,
  foreign leg, one bare name, a verdict with no write rolls back, concurrency sentence on both entry
  points, mid-write rollback). A mutation that writes
  the good legs and skips the refused one fails exactly the two all-or-nothing tests.
  `test_reverse_allocation.py` (22) passes unchanged.

## #1272 (2026-09-15) — unskip prep: the matcher runs on ONE line

No user-visible change. Prep for Unskip (#1270), which must re-check a line straight away.

- **Entry point:** `review.match_line(row)`. **Not whitelisted** — the unskip endpoint will own
  access, the re-open write and the COMMIT; `match_line` commits nothing. Returns the line's
  `row_status`, `outcome_note`, `suggested_doctype`, `suggested_name`, `duplicate_basis`, with the
  run's counters under `run`.
- **One body, two scopes:** the old `match_batch` body is now `_match_rows(batch, matchable)`.
  `match_batch` passes every unfrozen row and commits; `match_line` passes `[that row]`. The per-row
  loop, the four passes and the ICICI contains-guard are the same code. `_load_rows` takes an
  optional `row` so both adapt the same projection. `_guard_duplicates_only` no longer commits.
- **Refusals:** `match_line` throws (writes nothing) on a frozen line (Settled, Skipped, Partially
  Allocated) and on a Cashbook line.
- **Cashbook fence (new, both paths):** `sources.source_runs_the_matcher` (set
  `NEVER_MATCHED_SOURCES`). Before this, nothing stopped `match_period` reaching an open Cashbook
  batch: its rows sit `Pending match run` until the job runs, and the run would have cleared the
  stored plan (`suggested_doctype`) the job writes from. Now `_match_rows` returns zero counters and
  writes nothing — not even the rollup. `duplicate_preview` takes the same fence, so it reports
  nothing for a Cashbook batch either.

### Where one line differs from a batch run — pinned, not silent

Measured by: run the batch, re-open the line, `match_line`; re-open again, `match_batch`; compare.
**Identical** for an exact-reference skip (Cashfree), a contains-guard skip with its basis (ICICI), an
ICICI line whose record another line's skip claims (stays Not-Matched), a claim-pass loser (stays
`Matched`, no pick, claim note), a single suggestion, a fan-out, and no candidate.

The rule behind every difference: **a one-line run never re-decides a sibling.** A batch run
re-derives every open line; a one-line run sees the siblings as they stand.

1. **Claim contest.** Line A (earlier) was skipped, so B took the shared record. A comes back. A batch
   run hands the record to A and strips B. `match_line(A)` may release only A (`Claim.releasable`),
   so B keeps it and A gets the claim note. Pinned:
   `TestAOneLineRunNeverTakesARecordFromASibling`.
2. **Stack.** Two transfers paired against two identical payments; a third identical transfer was
   skipped and comes back. A batch run sees 3 vs 2 (unbalanced): nothing pairs, both siblings lose
   their picks, all three get the surplus note. `match_line` leaves both pairs standing; the returning
   line finds both records spoken for and reads `several_found_note(2)`. Pinned:
   `TestAOneLineRunNeverUnpairsAStack`.
3. **ICICI one-record-one-line claim.** Claims come from the database (skips' `duplicate_basis`,
   Settled legs). Two lines carry one reference; the later was hand-skipped before the money was
   recorded; then one Paid record appears and the later line comes back. A batch run re-checks the
   EARLIER open line too, which claims the record first, so the returning line stays Not-Matched.
   `match_line` does not run the earlier line, so the returning line skips on the record instead.
   Pinned: `TestAOneLineRunNeverLetsAnOpenSiblingClaimFirst`.
4. **Option B picks.** `_disambiguate_matched` counts every open line's STORED pick as claimed. Two
   transfers with no account, two identical approved records; the earlier transfer was skipped, so
   the later one took the first by name (M3). The earlier one comes back. A batch run clears both
   picks and re-picks in date order: earlier → first record, later → second. `match_line` sees the
   later one's pick as claimed: the returning line takes the SECOND record and the sibling keeps the
   first. The same holds for M1/M2/M4: a rule whose preferred record a sibling holds abstains, and the
   line can be swept to "several found". Pinned: `TestAOneLineRunNeverTakesATwinASiblingPicked`.

⚠️ The parity cases above are measured from a line that took part in the previous batch run. Unskip's
real start is a line that was SKIPPED while its siblings ran — which is exactly where 1–4 appear.

Unskip reports whatever `match_line` wrote, so its notice is true for the line as it now stands.

- **Tests:** `api/outflow_import/test_match_line.py` (26).

## #1273 (2026-09-15) — Skip returns for Admin and Accountant Lead, with a skipped-by-hand marker

Reverses the 2026-08-10 hidden-skip ruling and ADR-0016 R6. Record: **ADR-0022**. Mockups: scenes 4, 5.

- **Access:** `permissions.require_outflow_undo_access` — `Administrator`, `Nirmaan Admin Profile`,
  `Nirmaan Accountant Lead Profile`, layered on `require_outflow_access`. Now guards `skip_row`,
  `reverse_allocation` and `unreconcile_row`. A plain Accountant gets "Only an Admin or an Accountant
  Lead can skip, unskip or undo a transfer." Frontend: `outflowImportStatus.canUndoOutflow`, parity-pinned
  (`outflowUndoAccessParity.test.ts` reads `permissions.py` and `sources.py` as text).
- **`Outflow Import Row.skip_origin`** (Select: blank / System / Manual, read-only) — **[MIGRATE]**.
  - **System** on every derived skip: `RowOutcome.skip_origin` is a property of the status, and the two
    writers of a derived outcome — `upload._stage_batch` and `review._persist_row_outcome` (which serves
    BOTH the gateway loop and the ICICI contains-guard) — write it. `cashbook._stage` stamps it too.
    `_persist_row_outcome` writes it on every run, NULL when not skipped.
  - ⚠️ An insert lands a blank Select as `''`, a `set_value` as `NULL`. Both mean blank; every read
    here uses `COALESCE(skip_origin, '')` or truthiness.
  - **Manual** in one place only: `review.skip_row`.
- **`review.skip_row(row, reason)`** now: undo access → reason → row `FOR UPDATE` → refuse via the pure
  `skip_origin.manual_skip_refusal` (Settled / Partially Allocated / **already Skipped** / any other
  non-open status / Cashbook by BATCH source) → `doc.save(ignore_permissions=True, ignore_version=False)`
  setting `row_status`, `skip_origin=Manual`, `skip_reason`, **`outcome_note = reason`**, `decided_at`,
  `decided_by` → a `Comment` ("Skipped by hand by <user>: <reason>") → the scoped Settled-leg delete →
  rollup → commit, all inside `concurrent_writer_refusal_as_sentence`.
  - ⚠️ **`ignore_version=False` is required.** Frappe defaults it to `frappe.flags.in_test`, so without it
    no Version row is written under the test runner and the audit goes untested (found live: 0 Versions).
  - ⚠️ Accepting an already-Skipped line was the hole: it relabelled a system skip as a hand skip, which
    with Unskip coming would open a duplicate path.
- **Skipped scope filter:** `get_outflow_rows` / `export_outflow_rows` take `skip_origin`
  (`System`/`Manual`; anything else filters nothing) through `_row_filters`, and both return
  `skip_origin`, `decided_by`, `decided_at`. `get_outflow_summary` adds **`skipped_by_hand_rows`**
  (`skip_origin = Manual`, failed excluded) — deliberately NOT `manually_skipped_rows`, which keys on a
  decider that an old re-skipped system skip also has.
- **Back-fill patch:** `patches/v3_0/backfill_outflow_skip_origin.py` (wiring line added by the
  maintainer, `[post_model_sync]`). Rule: `skip_origin.classify_skip_origin` — Manual only when
  `decided_by` set AND `outcome_note` is not a `SYSTEM_SKIP_SENTENCES` sentence AND `skip_reason` is not
  one AND the source runs the matcher (not Cashbook) AND `status_raw` is SUCCESS. The last rule is ours,
  not the ticket's: a refused transfer re-skipped by hand kept no sentence. Only blank-origin Skipped
  lines are read; a raw `UPDATE` (no `doc_events` on this doctype, no derived field) leaves `modified`
  alone; a second run writes nothing. **Dev dry run (rolled back): Manual 7 (all the "walk C14" hand
  skips), System 1,945; second run `{}`.** Known limit: an old repeat/exclusion upload skip re-skipped by
  hand back-fills Manual (none on dev).
- **Frontend:** `SHOW_SKIP_ROW` deleted. `SkipTransferBox` ("Nothing to link?", reason required, red
  outline "Skip transfer", server refusal shown inline) sits LAST in the dialog body under a dashed
  divider, gated by `outflowImportStatus.canSkipByHand(row, role, user_id)` (undo role + open status +
  not in `NEVER_MATCHED_SOURCES`). The old footer skip control is gone. Skipped popup: fourth segment
  "Skipped by hand" (`failed` filter value `manual` → `serverQuery.skip_origin = "Manual"`, count from
  `skipped_by_hand_rows`), and the Outcome cell shows `skippedByHandLine` ("Skipped by hand · user ·
  dd-MMM-yyyy") under the reason — keyed on `skip_origin`, never `decided_by`.
- **Reverse button:** `AlreadyAllocatedSection` takes `onReverse` only when `canUndoOutflow` -- the
  button is withheld from a plain Accountant rather than offered and refused (found at code review).
- **Not in this slice:** Unskip and its column — shipped at #1274, below.
- **Tests:** `services/outflow_import/test_skip_origin.py` (25: every derived skip is System, the
  refusal rule, the back-fill classifier); `api/outflow_import/test_skip_row.py` (18: access on skip and
  reverse, refusals write nothing, Manual + reason + who/when + Version + Comment + rollup, the Skipped
  scope shows the typed reason, the by-hand filter and count); `test_skip_origin_backfill.py` (4: the
  five shapes, re-run changes nothing, an existing origin and an open line untouched); one System test
  per writer in `test_upload`, `test_review` (gateway + contains-guard) and `test_cashbook_import`;
  vitest `outflowUndoAccessParity.test.ts` (11) + serverQuery / `skippedByHandLine` cases in
  `outflowTableModel.test.ts`.

## #1274 (2026-09-15) — Unskip a hand-skipped line from the Skipped popup

"Skips are final" is reversed **for hand skips only**. Record: **ADR-0022**. Mockups: scenes 5, 6.

- **`review.unskip_row(row, reason)`** (POST): undo access → reason required (`UNSKIP_REASON_REQUIRED`)
  → row `FOR UPDATE` → refuse via the pure `skip_origin.unskip_refusal(row_status, skip_origin, source)`
  (not Skipped / Cashbook by BATCH source / not Manual — a blank origin counts as System) →
  `doc.save(ignore_version=False)` back to `Pending match run`, clearing `skip_origin`, `skip_reason`,
  `outcome_note`, `decided_at`, `decided_by`, `settlement_origin`, `duplicate_basis` → a `Comment`
  ("Unskipped by <user>: <reason>") → **`match_line(row)`** → commit, all inside
  `concurrent_writer_refusal_as_sentence`. Returns `{row, status, outcome_note, suggested_doctype,
  suggested_name, batch_status}`.
  - ⚠️ **The re-open and the re-check are ONE transaction.** A failing re-check rolls the re-open back
    with it, so a line is never left open with no outcome.
  - **Skipped again → System.** `_persist_row_outcome` writes `outcome.skip_origin` on every run, so a
    line whose money was recorded since lands `Skipped`/`System` and can never be unskipped again.
  - **The claim is released by the status, not by the field.** `candidates.load_record_claims` reads a
    basis only while the line is `Skipped`; clearing `duplicate_basis` as well keeps a stale basis from
    ever being read as this line's. Pinned: the blocked twin skips on its next run.
  - **No second rollup refresh:** `_match_rows` ends with `refresh_batch_rollup`, so a Completed import
    reopens through the re-check. The one-line differences written up under #1272 apply here.
- **`expenses.SKIPPED_ROW_REFUSAL`** reworded: a hand skip is unskipped from the Skipped list (no more
  "correct it in Desk").
- **Frontend:** the pure `unskipView.ts` —
  - `unskipBlockReason(row)`: `null` for a hand skip; otherwise, in this order, "Cashbook rows can't be
    unskipped." / "The bank never moved this money." (`status_raw` not SUCCESS, blank counts as refused)
    / "A bank rule excluded it." / "The same transfer is in an earlier statement." (already imported,
    or repeated in the file) / "This money is already recorded." (everything else). The causes are told
    apart by `UNSKIP_SENTENCE_MARKERS`, which `unskipView.test.ts` reads against `status.py` as text.
    Convenience only: the server refuses every system skip the same way.
  - `unskipNotice(result)`: "Unskipped. It now needs a record." / "Unskipped. It matched <name>." /
    "Unskipped, then skipped again. Its money is already recorded as Paid on <records>. It can't be
    unskipped now." — the last reuses the matcher's "Already recorded …" note, which already names each
    record with its ledger. A Matched line with no single pick reads "needs a record".
- **Skipped popup:** for `canUndoOutflow` only, an **Unskip** column (via `OutflowRowsTable`'s new
  optional, memoized `actionColumn`) — a live outline button for a hand skip, a disabled one with the
  reason in words beneath for every other line — plus a description sentence. The button opens
  `UnskipConfirm` (reason required, server refusal shown inline, closes only on success); the notice
  renders above the table, emerald or amber; the popup's table and the page (`onChanged={refreshAll}`)
  refresh. A plain Accountant sees the popup unchanged.
  - ⚠️ The notice and any open confirm are cleared when the popup CLOSES (`handleOpenChange`). The
    dialog stays mounted all session, so without it a reopened popup still showed an old "Unskipped…"
    notice (found on the #1274 browser walk).
- **Browser walk (2026-09-15, throwaway walk import, deleted afterwards):** matched notice, skipped-again
  notice (and that line's button turning grey with "This money is already recorded."), a server refusal
  shown inline in the confirm then a retry from the same confirm, needs-a-record with the line back in the
  worklist, and every disabled reason on real rows (Cashbook 52, bank rule 32, already recorded,
  earlier statement, bank refused). Not walked: a plain Accountant's view (needs that user's login).
- **Tests:** `services/outflow_import/test_skip_origin.py` +5 (`TestUnskipRefusal`);
  `api/outflow_import/test_unskip_row.py` (10: refused for a plain Accountant / System / Cashbook /
  not Skipped, writing nothing; reason required; Not-Matched + cleared stamps + the import reopens;
  Version + Comment with the reason; Matched with the suggestion; skipped again as System and then
  refused; the duplicate claim released for the blocked twin); vitest `unskipView.test.ts` (17).

## #1275 (2026-09-15) — Unreconcile a line settled against Project Payments

Reverses Q9 for Project Payments. Record: **ADR-0022**. Mockups: scenes 1, 2 (and 3's list shape).

- **Decision (pure):** `leg_verdict` gains a **Cashbook** refusal, asked FIRST (a fact about the whole line):
  `CASHBOOK_REFUSAL` = "Cashbook rows can't be unreconciled yet.", keyed on the BATCH source via
  `sources.source_runs_the_matcher`. Every non-refused verdict carries `what_happens` —
  `revert_payment`: "Goes back to Approved. Its UTR and payment date are cleared." The earlier refusal
  sentences and their order are unchanged.
- **`unreconcile.get_unreconcile_plan(row)`** (whitelisted, undo access, no lock, writes nothing): row facts
  (`amount`, `beneficiary_name`, `reference`, `added_on`, `row_status`), `allocated`, `refused_count`, and per
  Settled leg `match`, `target_doctype`, `target_name`, `target_amount`, `matched_at`, `verdict`,
  `what_happens`, `reason`, `title`, `fix_at`. It shares `_read_facts` with the write; the write re-reads under
  its locks, so the plan is never trusted.
- **`unreconcile.unreconcile_row(row, legs | "all", reason)`** is now **whitelisted POST**. Additions inside
  the savepoint: a line **Comment** "Unreconciled by <user>: <reason> (<N> record(s): <names>)". The response
  adds `batch_status` and, per reversed leg, **`amount_after`** (read back after the commit). The leg save
  passes `ignore_version=False`. `reverse_allocation` still wraps it with one leg, so it comments too.
- **`Outflow Row Match.track_changes` 0 -> 1** — a direct doctype JSON edit, recorded as a sanctioned
  exception in root `CLAUDE.md`'s Don't-Touch notes; **[MIGRATE]**. Verified `track_changes = 1` after migrate.
- **Every settle path frees the payment** (tests): a confirmed suggestion re-opens `Matched` with its old
  `suggested_name`; a hand Link re-opens `Mismatched`; a Split reverses per leg (`Partially Allocated`) or all
  (open). Each ends with the payment settled against a different line.
- **Frontend.**
  - `unreconcileView.ts` (pure): `legOutcomeLine` (blue `back` / grey `refused` with "Can't be undone here." /
    `other` for a verdict the screen has no colour for yet — never blank), `recordsHeading`, `reverseAllLabel`,
    `reverseAllBlockedSentence` (`REVERSE_ALL_BLOCKED_ONE` for one, counted for more), `unreconcileNotice`
    (count, "It now needs a record." / "₹X of it is unallocated again.", and "PAY-x is now ₹A, not ₹B." for a
    changed amount), `unreconcileAffordance(row, canUndo)` (`button` | `cashbook` | null; Settled only). The
    test reads `CASHBOOK_REFUSAL` and the verdict names out of the Python.
  - `components/UnreconcileDialog.tsx`: `UnreconcilePanel` (fetches the plan; record list; one required reason;
    per-record Reverse; destructive "Reverse all N", disabled with the footer sentence when any record is
    refused; server refusal inline; posts `unreconcile_row`) and `UnreconcileDialog` (title, description, facts
    strip, panel).
  - `OutflowRowsTable`: new optional, stable `onUnreconcile` — **presence is the gate** (the page passes it
    only when `canUndoOutflow`). A Settled line shows the Unreconcile button under its record links; a Cashbook
    Settled line shows the sentence instead.
  - `DecisionDialog`: on a Partially Allocated line the undo roles get `UnreconcilePanel` under "Already
    allocated"; a plain Accountant keeps the read-only `AlreadyAllocatedSection`. `ReverseAllocationDialog`,
    `onReverseAllocation` and the page's `reverse_allocation` call are **deleted** (the endpoint stays), and so
    is `allocationView.reversalNotice` — `unreconcileNotice` replaces it.
  - `OutflowMasterPage`: `handleUnreconciled` closes both dialogs, sets the notice (title bold + body) and
    refreshes.
- **Browser walk (2026-09-15, throwaway `WALK1275` data, deleted afterwards):** scene 1 (button on two Settled
  lines), scene 2 (three records, one refused as changed elsewhere, footer sentence, Reverse all 3 off), a
  single Reverse -> "1 record came off this transfer and went back to Approved. ₹90,000 of it is unallocated
  again." and the line in Partly Allocated, the same list inside that line's decision dialog, Reverse all on a
  one-record line -> "It now needs a record." and the line in Not Matched, and a real Cashbook Settled line
  showing the sentence with no button. DB after: both comments with reasons, reversed legs with Version rows,
  payments Approved with UTR / payment date cleared. Not walked: a plain Accountant's view (needs that login).
- **Tests:** `services/outflow_import/test_unreconcile.py` +5 (Cashbook first, `what_happens`);
  `api/outflow_import/test_unreconcile_payments.py` (14: confirmed suggestion / hand Link / Split, each
  re-settled elsewhere; the plan and that it writes nothing; one leg of three; Reverse all with a refused leg
  writes nothing and returns its reason; `amount_after`; Versions for payment and leg + the comment; plain
  Accountant refused on both endpoints, Accountant Lead allowed; whitelisting; Cashbook refused; the TDS pin);
  vitest `unreconcileView.test.ts` (19). `PaymentSettlementFixture.tearDown` now also purges match-record
  Versions and line Comments.

## #1276 (2026-09-15) — Unreconcile clean-up: nothing derived from a reverted payment is left stale

`unreconcile_row` now calls **`api/outflow_import/unreconcile_cleanup.restore_derived_state(payments,
statement)`** once, inside its savepoint, after every leg is written and before the line's status is
re-derived. Nothing there commits, and a failure rolls every leg back. Every figure is RECOMPUTED from
source, never rolled back from memory.

- **Vendor credit.** The payment hook recalculates only on `Approved -> Paid`. The clean-up calls
  `recalculate_vendor_credit` ONCE PER VENDOR over the reverted payments' Procurement Orders (it sums every
  PO, so a second call would only add a zero entry). Ledger entry: `entry_type` **"Payment Unreconciled"**,
  `po_id` = the POs joined with ", ", `project` only when every PO shares one. Service Request payments do
  not touch vendor credit.
- **CEO Hold.** `trigger_check`'s per-request `ceo_hold_checked:<project>` flag skips the second payment of
  one project in a Reverse all, so the hold was judged on a gap that still counted it. The clean-up calls
  **`sync_cashflow_reason(project)` directly**, once per project, LAST (after amount_paid and vendor credit),
  under `outflow_import_write()` so the manual-hold notify branch cannot commit. ⚠️ Unlike `trigger_check`
  it does NOT swallow a failure: a stale hold is the defect, so the reversal rolls back instead.
- **Latest payment date.** `services/outflow_import/settle.recompute_latest_payment_date` — beside its
  advance-only twin — per parent (PO or SR, where the column exists): `MAX(payment_date)` over its remaining
  **Paid** payments, blank when none, written with `set_value(update_modified=False)`, the same bypass the
  settle's advance uses; no `doc_events` handler watches this field.
- **`_carry_out` returns the payments it reverted**, so the next verdict (#1270) reports what it touched in
  one place rather than a second verdict filter at the call site.
- **Statement attachment.** `services/outflow_import/settle.clear_statement_attachment(doc, url)` — the
  inverse of `apply_statement_attachment` — clears the field on the payment's revert save ONLY while it
  still equals the batch's `source_file`; a proof attached by hand stays. The import's statement **`File`
  row** on each reverted payment (`file_url` = statement, attached to that payment) is removed.
  ⚠️ **A RAW `frappe.db.delete`, ON PURPOSE.** `frappe_gcp_attachment`'s `File.on_trash` deletes the blob by
  `content_hash`. The link rows carry NULL there (all 235 on the local site, 2026-09-15), which throws when
  cloud deletes are on; a row carrying the key would delete the statement the batch and every other
  settled record still use. The batch's own `File` row is attached to the batch and is never matched.
- **Tests:** `api/outflow_import/test_unreconcile_cleanup.py` (7, all shown RED before the change):
  credit used == a fresh `_compute_credit_used` + one "Payment Unreconciled" entry with the delta; two
  payments of one project with the flag cleared leave the cashflow reason == a fresh evaluation; latest
  date when the latest is reverted, when a non-latest is reverted over a stale stored value (recompute,
  not rollback), and blank after Reverse all; statement cleared + link `File` row gone + batch `File` row
  kept; a hand-replaced attachment and its `File` row left alone. Unchanged and green: unreconcile
  payments (14) / row (14), reverse allocation (22), settle payment (62), allocate (23), expenses (50),
  inflows (55), skip (18), unskip (10).

## #1277 (2026-09-15) — Unreconcile a line settled against an existing expense

Reverses ADR-0020 B2's "reverse is payments only". Record: **ADR-0022**.

- **Decision (pure, `services/outflow_import/unreconcile.py`).** New verdict **`revert_expense`** with
  `what_happens` `WHAT_HAPPENS_REVERT_PROJECT_EXPENSE` = "Goes back to Approved. Payment date, reference and
  'paid by' are cleared." or `WHAT_HAPPENS_REVERT_NON_PROJECT_EXPENSE` = "Goes back to Approved. Payment date
  and reference are cleared." An expense leg is judged in `_expense_verdict`, after Cashbook and Already
  reversed: not found -> amount differs ("Correct the expense by hand.") -> status not Paid -> reference
  re-pointed -> **not proven existing** ("<name> may have been recorded by this import, and a record the
  import created can't be undone yet."). The three "Changed elsewhere" refusals carry `fix_at` =
  `FIX_ON_EXPENSES_SCREEN`; "not found" and "can't be undone yet" carry none (no screen fixes them). It never reads the payment-only facts (TDS, split).
  - ⚠️ **The old "Not a payment" refusal is now "Can't be undone yet"** — "A <doctype> record can't be
    unreconciled here yet." — for any other ledger (today: inflows). Its pin was inverted, not deleted.
  - `LegFacts.created_by_import: bool | None`. **`expense_created_by_import(created_before_import=,
    status_changes_before_match=)`** returns `False` on proof and `None` otherwise — NEVER `True`. Proof: the
    expense is older than the import batch, or a status change dated no later than the match had an old value
    other than Paid. A created expense can meet neither: `create_expense_from_row` inserts it Paid and an
    insert writes no Version. The verdict refuses `None` and `True` alike (`is not False`). When the stored
    created flag lands (a later #1270 slice) the reader sets this field from it.
- **Write (`api/outflow_import/unreconcile.py`).** `_read_facts` now reads expense legs too
  (`_read_expense_facts`: `status`, `amount`, `payment_ref`, `creation` under `FOR UPDATE` on the write, plus
  the batch `creation` and `_status_changes_before` — the `status` entries of the expense's Version `changed`
  lists with `creation <= leg.matched_at`). `_revert_expense` saves through `doc.save(ignore_version=False)`
  under `outflow_import_write()`: status Approved, `payment_date` / `payment_ref` / (`payment_by` where the
  field exists) cleared, `clear_statement_attachment`. The amount is not restored (Ruling O).
  `_carry_out` now returns `(doctype, name)`.
- **Clean-up (`unreconcile_cleanup.restore_derived_state(reverted, statement)`)** now takes `(doctype, name)`
  pairs: the statement `File` link rows are deleted per doctype; payments keep the latest-date and vendor
  credit steps; a **Project Expense's `projects`** joins the CEO Hold re-sync set, still once per project and
  last. An expense has no parent date and no vendor credit.
- **Frontend.** `unreconcileView.ts`: `VERDICT_REVERT_EXPENSE`; `legOutcomeLine` shows it blue (`back`) and
  `unreconcileNotice` counts it as "went back to Approved". The sentences are the server's; the test reads
  them and the verdict name out of the Python.
- **Tests (all shown RED before the change):** `services/outflow_import/test_unreconcile.py` (28: the expense
  verdict and both sentences, every expense refusal, order, the proof helper; the inverted "Can't be undone
  yet" pin); `api/outflow_import/test_unreconcile_expenses.py` (11: Project and Non-Project hand Link revert
  and re-settle elsewhere, the plan, statement attachment + `File` row, cashflow hold == a fresh evaluation
  with the hook's flag already claimed by the settle — shown RED with the expense re-sync removed; amount
  edit refused, status no longer Paid refused, re-pointed reference refused, an import-created expense refused as not yet; proof by an
  older-than-upload expense with no Version, and a younger one with no Version refused); vitest
  `unreconcileView.test.ts` (+5). `test_unreconcile_row`'s unknown-verdict case now uses `delete_created`.

## #1278 (2026-09-15) — Unreconcile a line whose record the import created

Reverses ADR-0016 AR3 ("an import-created inflow cannot be undone"). Record: **ADR-0022**.

- **Stored flag.** `Outflow Row Match.created_by_import` (Check, default 0, read-only; migrate). Written in the
  leg's insert by `row_settlement.record_settlement` (`1 if result.created`, so create expense / create inflow /
  create non-project inflow set it and every settle of an existing record leaves 0) and by
  `cashbook._write_one`. The controller's derived freeze covers it with no code change.
- **Back-fill.** `patches/v3_0/backfill_outflow_match_created_flag.py`, wired in `patches.txt`
  [post_model_sync]. Expense legs at 0 only; the rule is `unreconcile.leg_created_the_record`
  (`CREATED_WINDOW_SECONDS = 60` between expense `creation` and leg `matched_at`, expense `owner` ==
  `matched_by`, not older than the batch, no status in Versions up to the match that was ever not Paid).
  Raw UPDATE (the controller freezes the field; no `doc_events`). Idempotent; prints
  `{'created': n, 'not created': m}`. Local database, dry run and real migrate: **created 222, not created 15**
  — the 222 were all Cashbook creates (0–5 s, same user, no Version), the 15 all Cashfree hand Links (minutes
  to days older, with a Version). ⚠️ **Not yet read on production** — the migrate prints the same counts there.
- **Decision (pure).** New verdict **`delete_created`**; `LegFacts` gains `created_by_import: bool`,
  `matched_at`, `versions` (`(when, fieldnames)` per Version). An inflow leg (`INFLOW_DOCTYPES`) is
  always created: not found -> edited since -> delete. An expense leg keeps #1277's order (not found, amount,
  status, reference) and then asks the flag: set -> edited since -> delete; unset -> `revert_expense`.
  - **Edited since** = the earliest Version dated strictly after `matched_at` touching any field outside
    `IMPORT_WRITTEN_FIELDS` (`payment_attachment`, `inflow_attachment`); an unknown `matched_at` counts every
    Version. Title "Edited since", no `fix_at`: "Someone edited it on 17-Sep-2026, after the import made it.
    Delete or fix it on its own screen."
  - `WHAT_HAPPENS_DELETE` = "Will be deleted."; `WHAT_HAPPENS_DELETE_PROJECT_INFLOW` adds "The project's cash
    position updates straight away."
  - ⚠️ **`expense_created_by_import` (the #1277 proof rule) is GONE.** An unflagged expense reverts with no
    history at all; its two pins were inverted.
- **Write (`api/outflow_import/unreconcile.py`).**
  - `_read_facts` reads inflow legs (existence under `FOR UPDATE`, `edits_of`) and, for a flagged expense,
    `edits_of` too. `_LEG_FIELDS` carries `created_by_import`.
  - ⚠️ **Each leg is stamped Reversed BEFORE its verdict is carried out** (all verdicts): the leg's save
    validates its Dynamic Link, which fails once the target is deleted. Same savepoint either way;
    `test_unreconcile_row`'s unknown-verdict pin (now `unsplit_payment`) proves the stamp rolls back too.
  - `_carry_out` returns `CarriedOut(doctype, name, project, deleted)`.
  - **`api/outflow_import/unreconcile_created.py`** (new, keeps the orchestrator under ~500 lines) holds
    `edits_of`, `delete_created` and the series helpers. `delete_created`: reads the project
    (`ledgers.project_field_of`, new — `TARGET_SNAPSHOT_FIELDS` plus `Project Inflows`), **raw-deletes the statement `File` link rows
    first** (`unreconcile_cleanup.delete_statement_file_links`, now public), then
    `frappe.delete_doc(force=True, ignore_permissions=True)` under `outflow_import_write()`.
    - ⚠️ WHY FIRST: `delete_doc` -> `remove_all` deletes attached `File`s through the document layer, and
      `frappe_gcp_attachment` / `frappe_s3_attachment` `File.on_trash` deletes the blob by `content_hash`.
    - ⚠️ **NAMING-SERIES REWIND.** `delete_doc` -> `update_naming_series` winds the series back when the deleted
      record is the newest, so the next record took the deleted name (found by the re-record test:
      `NPI-26-00372` came back). `_series_counters_for` / `_restore_series_counters` snapshot every
      `tabSeries` row whose prefix the name starts with (`LEFT(name, LENGTH(prefix)) = prefix`, never `LIKE`) and
      put it back with `GREATEST`.
    - The trash hooks still run: `generate_versions` writes a `Nirmaan Versions` copy; `delete_dynamic_links`
      removes the record's Versions and Comments.
- **Clean-up.** `restore_derived_state(carried, statement)` adds a deleted record's project to the CEO Hold
  re-sync set (a `Project Inflows` trash hook evaluates before the row is gone); a deleted record gets no
  `File` link step (already done) and no latest-date / vendor-credit step.
- **Re-record fix.** `inflows._already_created_by_import` filters `m.match_kind = 'Settled'`.
- **Frontend.** `unreconcileView.ts`: `VERDICT_DELETE_CREATED`, tone `deleted` (red `text-red-700`, bin icon in
  `UnreconcileDialog`); the notice says "came off this transfer and was/were deleted", or for a mix
  "N went back to Approved and M was/were deleted".
- **Tests (key ones shown RED by removing the fix):** `services/.../test_unreconcile.py` (40: created
  verdicts, edited-since cases, back-fill rule table, inverted pins); `api/.../test_unreconcile_created.py`
  (12: every create path sets the flag and a hand Link does not; Project Inflow deleted, leg kept Reversed,
  line open, gap == fresh evaluation with the cashflow source raised — RED without the deleted-project re-sync;
  the same credit recorded again for both inflow kinds — RED without the Settled filter; the statement file
  survives with both cloud `delete_from_cloud` hooks patched to fail — RED without the raw link delete first;
  created expense of each kind deleted; edited-since refused for an inflow and an expense; an
  attachment-only Version still deletes; attachment fields == `statement_attachment_field` over every
  ledger); `test_cashbook_import` asserts the Cashbook writer's leg is flagged; `api/.../test_created_flag_backfill.py` (3); `test_unreconcile_expenses` (two pins inverted);
  vitest `unreconcileView.test.ts` (29).

## #1279 (2026-09-15) — Unreconcile a Part payment: the split is undone

Narrows ADR-0020 A3's blanket split refusal to "untouched leftover only". Record: **ADR-0022**.

- **Service.** `services/payment_split.unsplit_payment(original, leftover, *, expect_leftover_status="Approved")`,
  the inverse of `split_payment`, beside it (B1). Locks both payments (name order) and the PO, one savepoint:
  1. PO terms first — `_merge_po_terms` adds the balance term's amount to the original's term, recomputes
     `percentage`, removes the balance row, renumbers `idx`; the label is the original's. No balance term ->
     nothing (the split's orphan case). A balance term with no term for the original -> throws.
  2. Original amount = kept + leftover (not re-rounded), saved with `flags.split_approval`.
  3. `_delete_leftover` — `frappe.delete_doc(force=True)`: a Reversed leg of a transfer that once paid the
     leftover keeps a Dynamic Link to it.
  Refuses a leftover that is not `split_from` the original, at another status, or split again. Does not touch
  the original's status. SR payments: no terms, amount only.
- **Decision (pure).** New verdict **`unsplit_payment`** in `unreconcile.leg_verdict`; the split questions live
  in the new pure **`services/outflow_import/unsplit.py`** (`SplitChild`, `minted_for_the_match`,
  `leftover_of_this_settle`, `is_balance_of_a_part_settle`, `leftover_refusal`, `LEFTOVER_WRITTEN_FIELDS`,
  `LEFTOVER_PAID_TITLE`; `CREATED_WINDOW_SECONDS` moved here, re-exported by `unreconcile`). `LegFacts` loses
  `split_balance` and gains `split_children`, `target_created`, `parent_settled_at`; `LegVerdict` gains
  `leftover`, `leftover_amount`, `restored_amount` (Decimal), `joins_terms` (= the leftover has a PO term).
  - **Which child is the leftover:** created within `CREATED_WINDOW_SECONDS` (60) BEFORE the leg's `matched_at`
    — `settle_row_partial` writes the split, then the leg, in one request. A CEO partial approval's balance, a
    child minted after the match, or any missing time -> no leftover -> the old "Split by a partial settlement".
  - **Untouched, in this order:** no Settled leg on it ("Leftover paid": *"Its leftover X was paid by another
    transfer on 14-Sep-2026. Unreconcile that transfer first."*, no `fix_at`); no `tds` figure and no
    `Payment TDS Deduction` row ("Leftover taxed": *"Its leftover X has TDS on it. Fix the tax on the Payments
    screen first."*); status Approved ("Leftover changed"); nothing edited ("Leftover edited": *"Its leftover X
    was edited on <date>, after the split. Fix it on the Payments screen first."*) = a Version after creation
    touching a field outside {status, utr, payment_date, payment_attachment}, or `amount` when the amount is not
    the one it was created with. ⚠️ **AMOUNT BY VALUE, NOT BY VERSION** (review): a leftover part-settled by
    another transfer that was then unreconciled has `amount` Versions but its figure back; refusing it would make
    "Unreconcile that transfer first" a dead end. `created_amount` = the oldest `amount` Version's old value.
  - **The balance half** keeps "Part of a split payment" UNLESS a Settled leg on its `split_from` parent was
    matched in the request that created it (`is_balance_of_a_part_settle`) — the leftover the paid refusal
    points at. ⚠️ Narrowed at review: a CEO split's balance stays refused.
  - **Order within the payment checks:** TDS on the original, balance half, leftover refusals (or "Split by a
    partial settlement"), amount / status / reference, then `unsplit_payment` or `revert_payment`.
  - `WHAT_HAPPENS_UNSPLIT` = "The split is undone:" — the lead-in only; the screen lists the consequences.
- **Write.** `api/outflow_import/unreconcile_split.py` (new): `read_payment_facts` (moved out of `_read_facts`),
  `split_children_of` (locks children on the write; Versions, created amount, TDS row, Settled legs, PO term),
  `settled_at_of`, `unsplit_fields` (the plan / response keys) and `join_leftover_back` (series snapshot/restore
  around `unsplit_payment` under `outflow_import_write`, then a comment on the original: *"Partial settlement
  undone by <user>: <reason>. The leftover X (₹…) was deleted and this payment's amount restored to ₹…"* — the
  partial-provenance comments stay). `unreconcile_created`'s series helpers are now public
  (`series_counters_for`, `restore_series_counters`). `_carry_out` takes the whole verdict plus actor/reason:
  un-split FIRST, then `_revert_payment` (an SR revert nets TDS on the whole sanction once).
- **Frontend.** `unreconcileView.ts`: `VERDICT_UNSPLIT_PAYMENT`, `WHAT_HAPPENS_UNSPLIT`, `LEFTOVER_PAID_TITLE`
  (lead "Can't be undone yet." for it; every other refusal keeps "here"), tone `split`, `unsplitConsequences`
  (*"PAY-X goes back to ₹1,00,000, Approved"*, *"the leftover PAY-Y (₹40,000) is deleted"*, *"the PO's two
  payment terms join back into one"* only when `joins_terms`). `UnreconcileDialog` renders it amber
  (`text-amber-800`, merge icon, bullet list; the line wrapper is now a `div`). The notice counts an un-split as
  back to Approved, adds *"The split on PAY-X was undone and its leftover PAY-Y deleted."*, and compares
  `amount_after` against `restored_amount` to the paisa.
- **Tests.** `services/.../test_unreconcile.py` (53: the verdict, every untouched shape incl. amount-by-value,
  the four refusals and their order, which child counts, which balance reverts); `api/payments/test_payment_split.py`
  (+9: split then un-split restores payment and terms exactly, awkward amounts, CEO shape, SR, four guards,
  rollback on a failed delete); `api/outflow_import/test_unreconcile_part_payment.py` (8: the ₹1,00,000 /
  ₹60,000 acceptance case end to end, comments, re-settle elsewhere, paid / edited / taxed refusals writing
  nothing, the paid refusal's instruction followed through to a successful un-split, a CEO-shaped balance still
  refused); vitest `unreconcileView.test.ts` (37).

### #1279 browser walk (2026-09-15, local data, then purged)

A ₹1,00,000 PO payment part-settled by ₹60,000 (untouched leftover), and a second ₹1,00,000 part-settled by
₹70,000 whose ₹30,000 leftover was then paid by a third line. All seen on screen and read back from the database:

1. **Paid leftover:** grey, "Can't be undone yet. Its leftover PAY-… was paid by another transfer on 15-Sep-2026.
   Unreconcile that transfer first.", Reverse and Reverse all off.
2. **Untouched leftover:** amber "The split is undone:" + the three bullets with the right figures. Reversed -> notice
   "…went back to Approved. It now needs a record. The split on … was undone and its leftover … deleted."
3. **Following the instruction:** the balance line showed blue "Goes back to Approved…" and reversed; the refused
   line then showed amber and un-split.
4. **Database after:** both payments ₹1,00,000 Approved with no UTR / date, both leftovers gone, the PO back to its
   two original terms (₹1,00,000 each, sum = PO total), `amount_paid` 0, three legs Reversed with their reasons,
   partial-settle comments kept plus one "Partial settlement undone by …" each.

⚠️ **Seen, then FIXED (the glitch pre-dated #1279):** re-opening a line's dialog after undoing a DIFFERENT
line first painted the plan SWR had cached at its last opening (key `unreconcile-plan-<row>`), so the old "paid by
another transfer" refusal flashed for under a second before the refetch replaced it. `UnreconcilePanel` now keys
the plan per OPENING (`unreconcile-plan-<row>-<n>`, `n` from a module counter held in `useState`, so the
post-reverse `mutate` still hits the same entry): a re-opened panel shows "Loading the records on this transfer…"
until the server's current verdicts arrive. Browser A/B on the same steps: before, an instant screenshot showed the
stale grey refusal; after, it shows the loading line, then the amber un-split. Reverse from that dialog still works.
No unit test: it is a React/SWR cache semantic, which the node-only vitest environment cannot see.

## #1280 (2026-09-15) — Confirm by hand: an unreconciled line stays out of "Confirm all matched"

Record: **ADR-0022** § *Confirm by hand*. Closes the #1270 slice list.

- **Schema [MIGRATE].** `Outflow Import Row.confirm_by_hand` (Check, read-only, default 0).
- **Set / clear — one writer.** `row_settlement.refresh_row_allocation`(..., *, confirm_by_hand=False)` writes it on
  every call, beside `row_status`. Every settle path ends there (`settle_row`, `settle_row_partial`,
  `allocate_row`, `create_expense`, `create_inflow`, `create_non_project_inflow`), so the default CLEARS;
  `unreconcile_row` is the one caller passing `True`. Inside each caller's savepoint, so a rolled-back settle
  leaves it alone. `review._persist_row_outcome` (the match run) never names it.
- **Bulk refusal.** `settle_row(..., bulk=False)`; `_settle_and_commit` refuses `sbool(bulk)` on a marked line
  with `expenses.CONFIRM_BY_HAND_REFUSAL` (title "Confirm by hand"), before the savepoint, writing nothing. No
  `bulk` = a hand confirm, which succeeds and clears.
- **Bulk reads.** `get_confirmable_rows` selects `confirm_by_hand`, ships it on every entry, and files a marked
  line under `needs_you` BEFORE the target lookup (a live pick would otherwise make it `ready`). The summary's
  grouped query adds `AND COALESCE(r.confirm_by_hand, 0) = 0` to both `with_suggestion` and `suggested_value`,
  so `confirmable_rows == len(ready) + len(stale)` still holds.
- **Table read.** `get_outflow_rows` ships `confirm_by_hand`, `unreconciled_at` and `unreconciled_targets` from
  `review._last_unreconcile_by_row` (one query, marked rows only): the latest `reversed_at` on the row's
  `Reversed` legs and the targets reversed within one second of it. `unreconcile_row` now stamps every leg
  of one call with ONE `reversed_at` (`stamp_reversed` takes it); the second's tolerance is for legs reversed
  before #1280, which each took their own timestamp microseconds apart.
  `get_batch_rows` / the export do not carry these keys.
- **Frontend.**
  - `unreconcileView.ts`: `CONFIRM_BY_HAND_CHIP`, `CONFIRM_BY_HAND_REFUSAL` (pinned to the Python by test),
    `confirmByHandNote(row)` — `null` unless marked AND open; lead *"Unreconciled on 15-Sep-2026."* (or
    *"Unreconciled."* with no date); *"Same pick as before:"* only when `suggested_name` is in
    `unreconciled_targets`, else *"Now matched:"*, else no pick; `splitNeedsYou(rows)`.
  - `OutflowRowsTable` Outcome cell: the note (2-line clamp, full text on `title`) replaces the "Matched X" line,
    then the amber chip, then the usual Review / Confirm button.
  - `ConfirmMatchedPanel` sends `bulk: 1`; its funnel line and its lists split `needs_you` into "matched more than
    one record" and *"N to confirm by hand"* / an amber *"N was unreconciled"* box.
  - `OutflowMasterPage.settleOne` gains a 5th `bulk` argument, sent to `settle_row` only.
    `handleBulkConfirm` (the table's tick bar) passes it when `decisionOrigin` is `suggested` — a pick changed in
    the dialog is a hand decision. ⚠️ A refused row there lands in that bar's existing `alert()` failure list.
- **Tests.** `api/outflow_import/test_confirm_by_hand.py` (14; +every record of a multi-record unreconcile named): unreconcile sets it (whole line and one split leg);
  bulk refused and writes nothing (int and `"true"`); hand confirm clears; unmarked bulk unchanged; any
  `allocate_row` by hand clears it (it is a settle, even if the line stays Partially Allocated); `match_batch` keeps it; `needs_you` not `ready` with the funnel still adding up;
  summary count and value leave it out and equal ready + stale; the table read's three keys. Nine of them shown
  RED with the three guards reverted. Vitest `unreconcileView.test.ts` (46, +9). Outflow-import backend suites:
  50 files, 1,988 tests, all OK.

### #1280 browser walk (2026-09-15, local data, then purged)

A ₹61,234 line settled against its suggestion and a ₹41,999 ordinary matched line, in one import:

1. Before: "Confirm 1 matched". Unreconcile (Reverse all, reason typed) -> the line reads Matched with
   *"Unreconciled on 15-Sept-2026. Same pick as before: TEST-OFI-…"* and the amber **Confirm by hand** chip; the
   button still says "Confirm 1 matched" over 2 matched.
2. Confirm all matched: *"2 matched · 1 ready to confirm · 1 to confirm by hand"*, only the ordinary line ticked,
   the unreconciled one in its amber box. ⚠️ **Seen, then fixed on the walk:** the funnel line first said
   *"1 matched more than one record"* for the unreconciled line (it counted all of `needs_you`).
3. Confirm 1 transfer -> "1 settled" (the ordinary line, sent with `bulk: 1`); button "Confirm 0 matched".
4. Review on the marked line -> the old pick pre-selected -> Confirm → Paid: Settled, chip gone. Database:
   `confirm_by_hand = 0`, the reversed leg kept with its reason.

Not walked: the tick bar's refusal (it reports through a browser `alert()`, which would block the automation);
covered by the server test.

⚠️ `scripts/residence_check.py` fails F5 (116 -> 120) and F2 (207 -> 224) — **identically at HEAD before this
slice**; nothing here adds an `updateDoc` or a `JSON.parse`.

---

## #1286 (2026-09-16) — Total Unreconciled Outflow on the Payments summary card

The Payments screen's summary card now reports, in its **Outflow** column and on the mobile summary,
how much bank money has left the account and still owes somebody a decision — **Total Unreconciled
Outflow**, with a line count. Before this, that number was reachable only by opening Bulk Import.

**It is the same number as Bulk Import's `PAID OUT / STILL OPEN`, and that is the requirement, not a
coincidence.** Walked live 2026-09-16: card **₹1,06,41,945 (272)**; Bulk Import, unfiltered,
**₹1,06,41,945 · 272 undecided**.

### Where it comes from — ONE query, ONE deriver, ONE population rule

`review.get_outflow_summary`'s grouped query was extracted into **`review._summary_groups(where,
params)`** + **`review._summary_tallies(grouped)`**, and a new **`review.unmatched_outflow_totals()`**
calls both with `_row_filters(...)` and **every filter absent**, returning
`{"amount": open_paid_value, "rows": open_paid_rows}` off `status.derive_import_summary`.

⚠️ **THE EXTRACTION IS THE POINT.** A second query in `api/payments/` written to the same
specification is exactly how the card and the import screen would come to disagree about the same
money, and neither screen would look wrong. The population rule now has one home; only the WHERE
clause differs between the two readers. `get_outflow_summary`'s own behaviour is byte-unchanged
(`test_review`: 321 OK, unchanged).

⚠️ **EVERY EXCLUSION IS INHERITED, NOT RESTATED.** `open_paid_value` is summed over
`ACTIVE_ROW_STATUSES` (pending match run, matched, mismatched, error, partially allocated) on the
paid side of `is_received_direction`. Settled and skipped rows are out because they are not in that
set; a transfer the bank refused never reaches the deriver's buckets at all. Nothing in
`get_project_payment_summary.py` re-states any of that — it is a pass-through of two numbers.

⚠️ **NO NEW PERMISSION GATE (ticket ruling).** `unmatched_outflow_totals` is deliberately **not**
whitelisted and does **not** call `require_outflow_access`: it is called in-process by
`get_payment_dashboard_stats`, which carries its own `@frappe.whitelist`. Everyone who sees the card
sees the figure. Adding the import gate here would blank the figure for PMO / Project Lead /
Procurement, who can see the card but not Bulk Import.

### The payload and the screen

`get_payment_dashboard_stats` gains `total_unreconciled_outflow_amount` /
`total_unreconciled_outflow_count`, declared in `PaymentStats` in `PaymentSummaryCards.tsx`.

⚠️ **IT IS ALL TIME, SITTING INSIDE A COLUMN HEADED "Outflow (30 Days)".** It renders **below a
rule**, in violet, and is **NOT** added to that column's 30-day total above it — summing the two
would add two different periods into one figure. Its label carries no `labelLong` short variant:
it must read *Total Unreconciled Outflow* at every width, which is the wording the ticket asks the
card to show. On mobile it takes its own full-width row under the 30-day grid, for the same reason.

### Tests

`api/payments/test_payment_dashboard_stats.py` gains `TestTotalUnreconciledOutflow` (7):

- **the equality** — plants five statuses, both directions and two sources (Cashfree + ICICI) across
  two batches, then asserts the payload equals `get_outflow_summary()["totals"]["open_paid_value"]` /
  `["open_paid_rows"]`. ⚠️ It asserts against the **real endpoint**, never a re-implementation of the
  rule in the test: a test that re-spells the rule passes whenever the two spellings agree, which is
  not the question.
- every status in `ACTIVE_ROW_STATUSES` counted (iterated over the set itself, so a status added
  later cannot silently fall out); a blank direction counts as paid out;
- an inflow line, a settled line, a skipped line and a transfer that failed at the bank each counted
  **0**, as deltas.

## 2026-09-21 — Total Unreconciled Inflow (the #1286 twin)

The card also reports **Total Unreconciled Inflow**: bank money that has ARRIVED and still owes a
decision — Bulk Import's unfiltered *Still open / Received*. **Same one call, no new query:**
`unmatched_outflow_totals()` now also returns `received_amount` / `received_rows`, read off the SAME
`derive_import_summary` (`open_received_value` / `open_received_rows`). The deriver's own invariant
`open_paid + open_received == open` keeps the two halves disjoint. Payload keys
`total_unreconciled_inflow_amount` / `_count`, set inside the SAME `try` as the outflow pair (a Bulk
Import failure zeroes both, never the whole card). Screen: under a rule at the foot of the **Inflow
(30 Days)** column — ALL TIME, never summed into the 30-day inflow figures; on mobile the violet row
became two boxes, Inflow | Outflow. Tests (+3 in `test_payment_dashboard_stats.py`, 14 OK): equality
with `open_received_*` over a mixed fixture; an open Credit line moves inflow by its amount and
outflow by 0; a settled Credit line counts 0.

Suite: 11 OK. `test_review` 321 OK (unchanged). Frontend `tsc --noEmit` — the same three pre-existing
errors in `PaymentSummaryCards.tsx` before and after, none new. Vitest 3,878 OK (one unrelated
`writeOffControl.test.ts` 5 s timeout under full-suite load; passes alone).

### Two review fixes, applied before the commit

⚠️ **THE CALL CARRIES ITS OWN `try` IN `get_payment_dashboard_stats`, AND IT IS NOT DEFENSIVE
HABIT — IT IS A FAILURE DOMAIN THIS FIGURE BROUGHT WITH IT.** Everything else that endpoint reads
is a payment, expense or inflow ledger; this one reads `tabOutflow Import Row` through raw SQL
naming eight columns. The endpoint's outer `except` rolls back and re-throws, and
`PaymentSummaryCards` turns ANY error from it into one *"Error Loading Summary"* panel — so a site
where the outflow-import migration has not run, or a later rename of `confirm_by_hand` /
`skip_origin` / `settlement_origin` / `status_raw` / `direction`, would blank pending approvals,
amounts due, paid today / 7 days and both 30-day cash-flow figures, none of which have anything to
do with Bulk Import. The fallback is the honest zero already initialised in `stats`, and the failure
is `frappe.log_error`'d, never swallowed silently. **It is safe here for a reason the 30-day figures
could not claim:** this number's own screen is where the work gets done, so a 0 on the card
understates a backlog rather than hiding money nothing else reports. ⚠️ **It does not weaken the
suite** — the equality test would compare 0 against a real `open_paid_value` and fail loudly.

⚠️ **THE TEST FIXTURE SWEEPS BY `transfer_id` PREFIX AT `setUpClass` AS WELL AS `tearDownClass`.**
Unlike the inflow fixtures beside it, these rows are staged with an OPEN status on the paid side, so
they land in an ALL-TIME, UNFILTERED figure a real person reads on two screens — a run interrupted
between a commit and the teardown would inflate both permanently, with nothing to tell the leftovers
from real bank lines except the `TEST-1286-` prefix. Sweeping first makes a previous crashed run
self-heal. The batch is swept by its own `original_filename` marker, **never by "has no rows left"**:
a real import whose rows all settled has no open rows either. Verified after a run — 0 leftover rows,
0 leftover batches, live figure back to ₹1,06,41,945 / 272.

---

## #1287 (2026-09-16) — Gross Outflow counts money OUT only; Gross Inflow is new

The upload screen's **Gross Outflow** was **withdrawals plus deposits** on any statement that carries
money in. Measured on the one live ICICI import, `OFI-26-04616`: stored **₹4,51,73,447.94**, which is
**₹2,01,55,492.44** out plus **₹2,50,17,955.50** in. Corrected to ₹2,01,55,492.44 by the patch below.

### The rule now lives in ONE pure function

**`parser.gross_by_direction(rows) -> (gross_outflow, gross_inflow)`**, called once from `_parse`.
`ParseResult.gross_amount` keeps its name (it is the figure the screen calls *Gross Outflow* and the
batch stores) and gains a sibling `gross_inflow_amount`, defaulted so every hand-built `ParseResult`
in the suites still constructs.

⚠️ **A BLANK DIRECTION IS IN NEITHER TOTAL.** `RawRow.direction` is `""` where the statement did not
say; counting such a row as a debit "by default" is the thing `parser.py` forbids in as many words.

⚠️ **THE TWO FILTERS ARE ASYMMETRIC ON SUCCESS, AND THAT IS THE CONTRACT.** Outflow counts SUCCESSFUL
debits (a failed transfer's money never left). Inflow counts EVERY credit, because it exists to be
checked against the bank's own deposit total, **including the lines this import will later skip by
rule**. On every shipped source the two readings coincide and cannot be told apart — the only source
that carries credits is ICICI, whose rows all state the synthetic `SUCCESS`
(`_ICICI_SYNTHETIC_STATUS`). So it is PLANTED in `TestGrossByDirection`, never left as a claim.

⚠️ **CASHFREE AND CASHBOOK ARE BYTE-IDENTICAL** — `source_can_carry_credit` is False for both, so
their gross is unchanged (57,727.50 / 6,750, both already pinned) and their upload screen does not
change at all.

### The payload carries TWO keys, and the count is not redundant

`preview_outflow_statement` gains **`gross_inflow_amount`** and **`inflow_rows`**
(`ParseResult.inflow_count`).

⚠️ **THE SECTION RENDERS OFF `inflow_rows`, NEVER `gross_inflow_amount > 0`.** "Has this statement any
receipts?" is a question about LINES. Reading it off the money hides a zero-value receipt and answers a
row question with a money answer — the same class of mistake the D14 band rules already fence off.
⚠️ Both are **OPTIONAL and checked with `!== undefined`, never for truthiness** — a real `0` and an
unsent key are different facts, and an older server must leave the screen at its pre-#1287 shape.
⚠️ **NOT STORED.** No schema change; there is no `gross_inflow_amount` column and a test asserts its
absence. A second stored figure for the same statement is the two-keys-for-one-money shape `status.py`
warns about, and there would be no history to correct it on.

### The screen

`outflowTableModel.statementCredit(preview)` returns `{inflow, rows}` or **`null`** — null is the "do
not render" answer, deliberately not a zero. `ImportStatementDialog` **APPENDS** a
`CAME INTO THE BANK` section after `Left the bank`, which therefore never moves (the D9/D14 rule).
⚠️ **It does NOT foot into a total the way the debit column does** — the bank takes its fee on money
going out, so there is no second figure on the way in and a "Total credited" line over one number
would imply one is missing.

Walked live 2026-09-16 on the ICICI fixture: *Gross Outflow* **₹37,27,536** · *Gross Inflow*
**₹53,54,387** · *Money-in lines* **7**, beside the warning that row 17 had a figure in both money
columns. Cashfree in the same session: ₹57,728 / ₹95 / ₹57,822, **no money-in section** — unchanged.

### The Import History pair moved WITH it

⚠️ **`review.list_imports`'s `successful_rows` GAINED THE SAME DIRECTION TERM, AND HAD TO.** That
count exists to describe *exactly* the population `gross_amount` sums — its own docstring forbids
"a count and an amount describing different populations on one line". Narrowing the amount without
the count re-opened that split on a new axis: `OFI-26-04616` would have printed **170 transfers**
beside an amount covering **147** of them, with ₹2,50,17,955 of deposits inside the count and
outside the money. **The pair must always move together.** Measured 2026-09-16, the narrowing moves
nothing on the other two sources — all 2,205 Cashfree and 274 Cashbook successful rows already state
`Debit`. An undirected row leaves both, correctly: the parser blanks amount and direction together,
so it contributed 0 to the amount anyway. `total_rows` is untouched and still reports the whole file.
Pinned by `test_review.TestTheHistoryCountFollowsTheDirectionSplit` (3), which plants its own
ICICI-shaped batch — the shared Cashfree fixture cannot produce a credit row, so a test over it would
pass because the failing case is absent. The two notes that asserted the old rule
(`OutflowImportBatch.ts`, `ImportHistoryDialog.tsx`) were updated in the same change.
⚠️ **Gross inflow is still ABSENT from this reader** — history reports what left the account, and
adding the money-in figure there is a decision, not a fill-in (parent spec, out of scope).

⚠️ **The upload preview has the MILDER form of the same split and it is closed with COPY, not a
figure.** "In this file" counts the whole file while "Left the bank" is money-out only, so on a
both-directions statement the column gains one line: *Gross Outflow counts money-out lines only.*
Gated on the same `credit !== null`, so a single-direction statement is unchanged. A "Money-out
lines" FIGURE was rejected: it would have to be **read as sent** (deriving it from Successful minus
the money-in count invents a number nothing computed, and the undirected row is in neither), meaning
a payload key this ticket did not ask for. The two sections are headed differently and are not a
pair on one line — which is why a sentence suffices here and did not in `list_imports`.

### The patch

**`v3_0.recompute_icici_gross_outflow`** (wired into `patches.txt`). Recomputes `gross_amount` from
the batch's OWN staged rows, `SUM(amount) WHERE TRIM(direction) = 'Debit'` — **recomputed from
source, never a delta**, which is what makes a second run provably a no-op.

⚠️ **SCOPED TO `ICICI Bank Statement`, AND THE SCOPE IS LOAD-BEARING.** Cashfree and Cashbook rows may
legitimately read BLANK on `direction`, so a debit-only row sum over them would silently **shrink** a
correct total. The source name is written out rather than imported, on the `backfill_outflow_row_
direction` reasoning: a patch is append-only history.
⚠️ **NO STATUS TERM, DELIBERATELY** — an ICICI row's `SUCCESS` is synthetic, so `AND status_raw =
'SUCCESS'` would be true of every row and would read as a guard against a case that cannot occur.
⚠️ **`modified` IS NOT BUMPED.** The batch was not edited; a stale derivation was corrected.
⚠️ `recompute_gross_outflow(batches=...)` exists so the suite can scope itself — `execute()` is the
unscoped call. `batches=[]` and `batches=None` are **different instructions**; collapsing them is how
a scoped test recomputes the whole site.

### Tests

| Suite | Result |
|---|---|
| `services/outflow_import` (pure) | **1077 OK** (was 1066) |
| `api…test_upload` | **90 OK** (was 85) |
| `api…test_icici_gross_outflow_patch` (new) | **9 OK** |
| `api…test_review` | **324 OK / 1 skip** (was 321) — +3 for the history pair |
| `api…test_cashbook_import` | 36 OK — unchanged |
| frontend vitest | **3,883** — 1 failure, the pre-existing `writeOffControl.test.ts` 5 s timeout under full-suite load; passes alone (19 OK) |
| `tsc --noEmit` | 0 errors under `src/pages/outflow-import/` and on `OutflowImportBatch.ts` |

- `test_parser.TestAmounts.test_gross_sums_successful_debit_rows_only` is the **INVERTED** old pin: it
  used to re-derive the sum with no direction term, which was the defect itself.
- `test_the_two_figures_no_longer_add_up_to_the_old_single_total` states the bug rather than the fix —
  if ₹90,81,923 ever reappears as either figure, the split has been undone.
- `TestGrossByDirection` plants rows, because **the fixtures cannot prove the rule that matters most**:
  every marker form fills amount and direction in one resolution, so a row that loses its direction
  loses its amount with it (ICICI row 17 is exactly that), and excluding a zero is arithmetically free.
- `TestPreviewPayloadCarriesBothDirections` is the one class in `test_upload` that calls the **real
  endpoint**, faking only the multipart transport with a genuine `werkzeug` `FileStorage`. The payload
  keys are built inline in the endpoint, so a test one layer down would prove the parser returned the
  figure and never that it ARRIVES — the standing cross-seam rule.

---

## #1289 (2026-09-16) — the import settles at *Reconciliation Pending*, including part payments

**The anchor moved one step, and it MOVED rather than widened.** `ledgers.SETTLEABLE_STATUSES` was
`Approved` on all three ledgers since V1; it is now `Reconciliation Pending`. The payment and expense
lifecycle gained that step at #1282: an Accountant presses **Mark as Done** when the money has
actually gone out, and only then is the record waiting for its bank line.

**Two defects, and the second is why accepting BOTH statuses was not an option.** Settling from
`Approved` marks Paid money nobody has confirmed left the bank. The sharper one is the other way
round: a bank line for a record already marked done found NOTHING, sat unmatched, and a reviewer
pressing Create recorded the same money a second time. Keeping `Approved` in the map would have left
that hole open.

**One map, and it reaches everything.** `candidates.py`'s three pools, both lock-and-assert gates in
`settle.py`, `partial_settle.partial_eligibility`, `ledger_read` (so the inbox follows), and
`review`'s record search all read `settleable_statuses`. Three modules kept a PRIVATE
`_APPROVED = "Approved"` beside it and each is now derived from the map:
`api…expenses._SETTLEABLE_STATUS`, `services…unsplit._LEFTOVER_UNTOUCHED_STATUSES` and
`api…unreconcile_split._SETTLEABLE_STATUS`. ⚠️ **Those copies did not DISAGREE until the day the map
changed** — a value comparison could never have caught them, which is why
`test_ledgers.test_no_write_path_spells_the_settleable_status_for_itself` is a SOURCE-level scan of
all four write-path modules. The old one-copy test hunted for the single v2 literal pair and went
blunt the moment the value moved.

**The `Paid`-only guards are UNTOUCHED.** A `Reconciliation Pending` record is the thing a line
settles, never a duplicate finding; adding it to the duplicate or recorded-money guards would skip
exactly the lines this change exists to settle.

**An `Approved` record is refused BY NAME.** `settle._not_settleable_message` is one sentence shared
by the payment and the expense gate (the payment gate used to say "not Approved"; the expense gate
said nothing about status at all, so one situation read two ways). Every other refused status is a
dead end for the person holding the statement; `Approved` is one press away from working, so it says
so — *"still Approved … Mark it as done on the record first"*. Without that, the likeliest next act
is Create, which is the double-recording this whole change closes.

### Part payments

`expenses.settle_row_partial` now passes all three statuses explicitly — `expect_status`,
`remainder_status` and, for the first time, **`keep_status`** (the parameter #1284 added). ⚠️ **The
default `keep_status="Approved"` is right for the CEO part-approval and wrong here in two ways**: it
moves the kept half BACKWARDS a step, and on a Work Order payment any save into `Approved` withholds
TDS a second time on money already taxed at its first approval. `settle_payment` writes `Paid` over
it a moment later, so the status is momentary; the tax row it would have minted is not.

The leftover is created at `Reconciliation Pending` and the PO's balance term mirrors it (one
parameter drives payment and term, by `payment_split`'s own design). `unreconcile_split` passes
`expect_leftover_status` to match — the default would have refused to undo every split the import had
just made, while `unsplit.leftover_refusal`, reading the same map, said the leftover was fine.

### Vendor credit

`controllers/project_payments.on_update` recalculates vendor credit on exactly one transition,
`Approved -> Paid`, and neither of this feature's writes is that transition any more. The controller's
branch is **deliberately left alone** — widening it would change behaviour for every screen that
fulfils a payment by hand, on a ticket about a bank import. Instead `api/outflow_import/
vendor_credit_refresh.py` owns the repair for both directions: `recompute_for_settled_payment` at each
of the three `settle_payment` call sites, and `recompute_vendor_credit` for the unreconcile clean-up
that already needed it (#1276). A Service Request payment has no PO and reads as a quiet no-op.

### Unreconcile came with it (owner ruling, mid-slice)

#1289 filed Unreconcile's target as a separate ticket, and that could not stand: a reverted record
landed at `Approved` while a settle needed `Reconciliation Pending`, so **unreconciling a line made it
unsettleable until somebody pressed Mark as Done again** — caught by two existing `test_confirm_by_hand`
tests. `unreconcile._REVERT_STATUS` now reads the same map. The two statuses are a pair: a revert goes
back to wherever a settle comes from, and sharing the map keeps that true through the next move too.
All three `WHAT_HAPPENS_REVERT_*` sentences changed with it.

⚠️ **EVERY "Approved" QUOTED IN AN EARLIER SLICE RECORD ABOVE IS HISTORICAL FROM HERE ON.** The slice
narratives for #1275 / #1277 / #1279 / #1280 quote the copy as it read at the time -- "Goes back to
Approved", "went back to Approved", "N went back to Approved and M was/were deleted", the leftover's
"not Approved" refusal. Each of those sentences now names **Reconciliation Pending**. They are kept
verbatim rather than rewritten, because a slice record's job is to say what that slice shipped; this
note is the one place that says they have all moved. Source of truth for the current wording is
`services/outflow_import/unreconcile.py` (`WHAT_HAPPENS_REVERT_*`), `unsplit.leftover_refusal` and
`unreconcileView.ts` -- and the target itself is `unreconcile._REVERT_STATUS`, never a literal.

### The frontend

Copy: the record picker's four notes, both settle-mode hints, the decision dialog's labels and
counts, the wizard's no-match sentences, the inbox's headline / button / empty state, and the export
stem (`outflow-approved-not-yet-paid` → `outflow-awaiting-bank-line`).

**A suggested PAYMENT now deep-links to the Reconciliation Pending tab** (`paymentHref`), which is the
tab that actually holds it; it went to "All Payments" only because the settleable status had no tab.

⚠️ **AN EXPENSE GETS NO LINK AT ALL** (owner ruling, parked). Every destination died with the status:
the `Approved` tab can no longer contain a settleable expense, neither expense list has a
*Reconciliation Pending* tab, and the screen that does lists Project Payments only. A link landing on
an empty table reads as "the record is gone", which is worse than no link — so `settlementLink`
returns `null` for both expense ledgers, settled or suggested, until the destination is decided. The
pins are INVERTED rather than deleted, so restoring a link turns them red.

### Tests

| Suite | Result |
|---|---|
| `services/outflow_import` (pure) | 399 OK across status/matcher/disambiguate/stacks/unreconcile; `test_ledgers` **12 OK**, `test_partial_settle` 20 OK |
| `api…test_settle_payment` | **64 OK** (was 63) |
| `api…test_review` | **324 OK / 2 skip** |
| `api…test_expenses` · `test_approved` | 50 OK · 29 OK |
| every `test_unreconcile_*`, `test_allocate_row`, `test_match_line`, `test_recorded_money_guard`, `test_confirm_by_hand`, `test_reverse_allocation` | OK |
| `api…test_payment_split` · `test_taxed_work_order_fixture` · `services…test_payment_tds` | 41 · 7 · 39 OK — unchanged |
| frontend vitest | **3,882 OK / 104 files** |

**Every pin was INVERTED, never deleted** — `test_ledgers.test_approved_is_settleable_from_nowhere_any_more`,
`test_partial_settle`'s gate (now refusing `Approved`), `test_settle_payment`'s partial-refusal list and
its new `test_an_approved_payment_is_refused_and_told_to_be_marked_done_first`, `test_review`'s
picker exclusion (with a new `pay_sanctioned_only` fixture, since without a row carrying `Approved`
the assertion passed on an empty set), and the frontend's expense-link and copy pins.

**Two pre-existing fixture defects were fixed on the way, because AC #4 could not pass over them.**
`PaymentSettlementFixture` takes `frappe.db.get_value("Projects", {}, "name")` — an ARBITRARY live
project, `Tendering` on 114 of 218 — and the part-settle's balance is the one payment inserted through
the DOCUMENT layer, so it met `validate_won` and the whole partial class errored or passed on the row
order of a table nobody controls (8 errors on the unchanged baseline). It now reuses the throwaway
`Won` project the allocation helpers already mint. And `test_approved` read the live ledgers for its
payment and union assertions, which is empty at the new status until Accountants start pressing Mark
as Done; it plants a payment of its own.

`TaxedWorkOrderFixture.mark_as_done` is the new step the tax suites needed — through `doc.save()`, not
`set_value`, so the transition itself is part of what those tests prove: the money is taxed once, at
the CEO's approval, and nothing downstream withholds again.

### Review follow-ups (same day)

A `/code-review high` raised five findings. One was **refuted** and four were fixed.

**REFUTED — "expenses can never reach *Reconciliation Pending*, so their settle pool is now
permanently empty."** The expense pages themselves do go `Approved → Paid` and have no Mark as Done,
which is what the finding saw. But **Mark as Done is not on the expense pages** — it is on the
UNIFIED approval queue: `api/approvals/get_approval_queue.py` unions both expense tables into the
same result set with their own `doctype` column, and `ProjectPayments/update-payment/
AccountantTabs.tsx` writes `status` back to `row.doctype`, never a hard-coded one. Confirmed on live
data: one Project Expense and one Non-Project Expense were moved there by a real user, by hand, on
the day this shipped.

**FIXED — `paymentHref`'s unsettled tab.** The slice had pointed it at *Reconciliation Pending*,
which reads well for the import and breaks a SHARED helper: `PaymentTDSDeductions` passes `false`
precisely BECAUSE a deduction row carries no status, relying on the destination having no status
filter. Reverted to "All Payments" and the reason written at both ends. Nothing in #1289 asked for
that change.

**FIXED — a pre-#1289 leftover could not be un-split.** Every balance minted before this slice was
created at `Approved` (the old `remainder_status`) and nothing migrates them, so `leftover_refusal`
told the reviewer to "fix it on the Payments screen" about an untouched record, with no control there
that would do it. `unsplit.LEFTOVER_UNTOUCHED_STATUSES` now carries `Approved` as a HISTORICAL
TOLERANCE and `payment_split.unsplit_payment`'s `expect_leftover_status` accepts a tuple, so the
screen's pre-check and the write read the SAME set. ⚠️ Safe only because `is_balance_of_a_part_settle`
gates this path on a 60-second creation window first — a CEO part-approval's balance reaches
`Approved` at its own later approval, days later, and can never arrive here. The refusal SENTENCE
names only the current status: the tolerance is compatibility, not somewhere to put a record.

**FIXED — the PO balance term was invisible to the revision gate.** A term mirrors its payment 1:1,
so the part settle now creates one at `Reconciliation Pending`, which was in neither
`REDUCIBLE_TERM_STATUSES` nor `MID_APPROVAL_TERM_STATUSES`: `assess_decrease` counted no capacity AND
built an empty `blocking`, reporting a real overpayment instead of naming the live balance payment.
Added to `MID_APPROVAL_TERM_STATUSES`, which is exactly what it means — unpaid, carrying a live
request. ⚠️ **`repair_po_adjustments.py` keeps its OWN copy of that tuple** and will still flag such
terms as `STRAY`; left alone as out of scope, but it is a second copy of one vocabulary.

**FIXED — comments describing deleted code** in `outflowTableModel.ts`, including the paragraph a
reader would have restored the expense tab link from.

### A test-isolation leak, fixed on the way

`PaymentSettlementFixture.tearDown` purged `self.payments` and the `TEST-` prefix — but **a split
child is in neither.** `payment_split` inserts it through the naming series, so it lands as a real
`PAY-…` and survived every purge. A live `Paid` leftover then made the NEXT suite's
`_guard_money_not_recorded` refuse settles that had nothing to do with it. It cost four red runs that
each looked like a defect in the code under test. The base fixture now sweeps by `split_from`, so
every suite inheriting it is covered (`test_unreconcile_tds` part-settles through it too), and the
suites pass back-to-back with no purge between them.

---

## 2026-09-17 — a bank credit can be recorded as vendor refunds

A credit row offers a THIRD card, **"Create a vendor refund"**: money a vendor paid back. The reviewer
picks a vendor (suggested from the remarks) and, OPTIONALLY, a project (won, not Completed). "Refund
against" is **MULTI-select**: ticking PO and/or WO shows each list (with no project, the vendor's
documents on EVERY project, each row naming its project), and ticking **Misc. Expense** adds one part
against NO document that takes **whatever the ticked POs / WOs leave** (derived, never typed; a
description box sits on its line). On Confirm each ticked document -- and the Misc. Expense -- becomes
**one `Vendor Refunds` record** (three POs + misc -> four records), all in ONE savepoint, one match leg
each (`created_by_import = 1`, `target_amount` = the part).

Doctype **`Vendor Refunds`** (`VRF-.YY.-.#####`, `track_changes`, a `status` since #1398 (below), Non Project Inflows'
DocPerms): `vendor` (required), `project` (optional), `document_type` (required Select: Procurement
Orders / Service Requests / **Misc. Expense**), `document_name` (Dynamic Link, mandatory only when the
type is not Misc. Expense -- a misc record stores NULL, so the link is never resolved), `amount` (the
part), `utr` (the line's settlement reference), `payment_date` (the line date), `refund_attachment` (the
statement), `description` (Small Text; the Misc. Expense line's text, blank on PO / WO parts).

- ⚠️ **Project is recorded from the DOCUMENT, never from the picker:** a PO / WO part stores its PO's /
  WO's own `project` (`vendor_refunds.document_project`; the controller fills a blank one on a Desk
  save too). A Misc. Expense stores the chosen project, or none. Choosing a project only narrows the
  lists; changing it keeps the ticks on documents of the new project, and clearing it keeps them all.
- ⚠️ **It creates NO `Project Payment` or `Project Expense`** (a same-day negative-payment design was
  rejected), **but a PO / WO refund LOWERS that document's `amount_paid`** (REVERSED later on 2026-09-17 —
  the first cut moved no paid amount). The stored figure is **`vendor_refunds.amount_paid_of` = Paid
  payments − Vendor Refunds**, recomputed from source, never decremented. ALL THREE writers ask it:
  `Project Payments.update_parent_amount_paid`, `_payment_utils._recalculate_amount_paid`, and the
  `Vendor Refunds` doc_events hook `integrations/controllers/vendor_refunds.recompute_document_amount_paid`
  (`on_update` + `after_delete`; recomputes BOTH documents when a refund is re-pointed; skips an edit that
  moves no money; `amount_due` follows; never commits, so the import savepoint holds). Undo deletes via
  `frappe.delete_doc`, so it restores the paid amount. ⚠️ A RAW delete of a refund runs no hook (the
  refund tests capture + restore their POs' figures for this). ⚠️ Recording the same money through the PO
  Adjustment "Vendor has refund" flow too lowers it twice. ⚠️ Refunds saved BEFORE this change are not
  netted until something recomputes their document.
- ⚠️ **STATUS (#1398, ADR-0032): `Reconciliation Pending` / `Received` / `Cancelled`**, a required Select
  with no JSON default (Frappe gives a creator that sets nothing the FIRST option, Reconciliation Pending).
  A bank-line refund is set `Received` explicitly in `settle.create_vendor_refund_from_row`; rows from
  before were set Received by the patch `v3_0.set_vendor_refunds_received`. **Only Received lowers
  `amount_paid`** (`LOWERS_PAID_STATUSES`, so `paid_of` adds back only Received); **the cap counts
  Received + Reconciliation Pending** (`TAKES_REFUNDABLE_STATUSES`); Cancelled counts for nothing.
  `refunded_on(..., statuses)` takes the status set with no default, so each caller says which meaning it
  wants. The hook also watches `status`, and after the paid recompute it **recounts the vendor's credit**
  for the PO(s) touched (`vendor_credit_refresh.recompute_vendor_credit`; ledger entries
  `Vendor Refund Recorded / Changed / Deleted`) -- the ONE place a refund save recounts credit. Refund
  tests restore the vendor's credit with `api/vendor_refunds/credit_fixture`.
- ⚠️ **A RECEIVED REFUND SETTLES ITS PO'S ADJUSTMENT BALANCE BY ITSELF (#1399, ADR-0032).** On a PO the
  hook's recompute IS the refund sync step `api/po_adjustments/refund_links.sync_po_refund_links(po_names,
  credit_entry_type=None)`: paid amount + amount due, then the PO Adjustment's `Vendor Refund` entries with
  `PO Adjustment Items.vendor_refund` set (rule: `services/refund_links.plan_refund_links`: oldest Received
  refund first, each up to the still-unsettled NEGATIVE balance of the ledger's other entries), then the
  vendor's credit when an entry type is passed. Recomputed from source; it saves the adjustment only when
  an entry changes, so a second run writes nothing. Such an entry creates no Project Payment and no term.
  Revision approval calls it after `_create_or_update_adjustment` (no credit entry: linking moves no paid
  amount). `on_trash` drops the refund's entries first (`unlink_refund`), or Frappe's link check refuses a
  Desk delete; Unreconcile's `delete_doc(force=True)` and a status flip both reach the same sync through
  the hooks. A writer using raw SQL on refunds, or LOWERING a ledger's base balance, calls the step itself.
  The rest beyond the balance is `get_po_refund_links(po_id).over_balance`, the PO page's warning. ⚠️ Tests
  that refund REAL POs pick POs with no `PO Adjustments`, since their raw purge cannot undo a link.
- ⚠️ **A CREDIT LINE MAY BE MATCHED TO WAITING REFUNDS INSTEAD (#1401, ADR-0032).**
  `waiting_refund_match.match_waiting_refunds(row, refunds)` matches the line to one or more existing Reconciliation
  Pending refunds of one vendor (pool: `get_waiting_vendor_refunds(vendor)` ->
  `services/vendor_refunds.matchable_refunds`). Their amounts must add up to the line EXACTLY
  (`waiting_match_problem`; owner 2026-10-13: no partial allocation for credit lines). Each refund turns
  `Received` with the line's reference and date (`settle.match_waiting_refunds_to_row`, a `doc.save` that
  writes a Version and runs the PO sync through the hook). Nothing is created; each leg has
  `created_by_import = 0`. **That flag decides Unreconcile**: a Vendor Refunds leg with 0 gets
  `unmatch_refund` (the refund goes back to the status, UTR and date of the match Version, and is kept;
  `api/outflow_import/unreconcile_refund.py`), with 1 still `delete_created`. **The credit duplicate guard
  counts only `Received` refunds** (`candidates.CONTAINS_LEDGERS`, `ContainsLedger.status`): a waiting
  refund whose typed UTR is the line's reference must not get its own line skipped. The dialog's "Match a
  waiting Vendor Refund" card sits above "Create a vendor refund", which warns when the vendor has waiting
  refunds (`waitingRefundMatch.ts`). **A matched refund's UTR is fixed while its leg is live**
  (`vendor_refunds.utr_edit_problem`, asked by `waiting_refunds.update_waiting_refund`; the refund rows
  carry `bank_matched`): `unmatch_refund` refuses a refund whose UTR is no longer one of the line's
  references as "Changed elsewhere", so a paperwork edit must not change it. Unreconcile first.
- ⚠️ **"RECEIVED WITH NO BANK LINE" IS STILL WAITING FOR ITS LINE (#1403, ADR-0032).** An Admin's
  `waiting_refunds.mark_received_without_bank_line(refund, reason)` makes a waiting refund Received at once
  (it counts) with `no_bank_line = 1` ("No bank proof") and `no_bank_line_by` / `_at` / `_reason`. While
  marked it is in the match pool (`vendor_refunds.is_matchable`) and is NOT recorded money for the credit
  duplicate guard (`ContainsLedger.still_waiting`). The match clears `no_bank_line` (by/at/reason stay as
  history) and moves no money. Unreconcile of that leg puts `no_bank_line = 1` back and keeps it Received:
  `unreconcile_refund` decides by `no_bank_line_by`, and `fields_before_match` recognises the match Version
  by the cleared mark (the status did not change). `waiting_refunds.cancel_waiting_refund` (creator or
  Accountant) makes a waiting refund Cancelled; the refund hook moves nothing for it.
  `waiting_refunds.delete_cancelled_refund` (Admin or material Procurement, `REFUND_DELETE_PROFILES`;
  owner, 2026-10-13, ADR-0032 amendment) deletes a Cancelled refund, refused when any `Outflow Row Match`
  (even reversed) names it. It moves no money, and `_delete_keeping_its_number` puts the `VRF-` series
  counter back so the number is never reused (`frappe.delete_doc` winds it back for the newest record).
- ⚠️ **THE BANK-STATEMENT RUN SUGGESTS A WAITING REFUND FOR A CREDIT LINE (#1402, ADR-0032).** The pure
  rule `services/outflow_import/refund_suggestion.suggest_waiting_refunds`: (a) the line's bank reference
  equals the UTR typed on one or more waiting refunds, all one vendor's (the only rule that may suggest a
  group; two vendors suggest nothing and stop the ladder), else (b) the line's account AND IFSC are a
  vendor's Payee's (`matcher.account_ifsc_vendors`) and EXACTLY ONE of that vendor's waiting refunds agrees within
  `TIER1_TOLERANCE`. Never a group from amounts, never a name-only vendor. ICICI has no account/IFSC
  columns, so only (a) is live today. `review._guard_duplicates_only` asks it for each open credit line
  the contains-guard left `Mismatched` with no recorded group (`api/outflow_import/refund_suggestions.
  suggester`, pool `vendor_refunds.every_matchable_refund`, the same membership as `matchable_refunds`).
  It lands in **`Outflow Import Row.suggested_refunds`** (JSON `{vendor, basis, refunds: [names]}`,
  written every run, blank when none) and the outcome note; **never in `suggested_doctype` /
  `suggested_name`**, which bulk confirm reads. The line stays `Mismatched`. `get_outflow_rows` ships
  `waiting_refund_suggestion` (`shown_suggestions`: current amounts and POs, `None` once any refund stopped
  waiting or the line is not open), and `seedDecisions` opens the dialog on the match with those refunds
  ticked. The accountant still clicks Match (`match_waiting_refunds`).
- ⚠️ **The rules have ONE home: `services/vendor_refunds.py`.** `refund_document_problem` (one record:
  a PO / WO is that vendor's, on the chosen project WHEN one is chosen, not a **Merged** PO, **paid > 0**
  (`paid_of` = stored `amount_paid` **+ every refund stored against it**, since the stored figure is net)
  and `0 < amount <= refundable`, where **refundable = paid − earlier Vendor Refunds on it**; a **Misc. Expense** names no document and needs only `amount > 0`, no cap) is asked by
  the doctype `validate` AND for each part by `refund_allocation_problem` (one credit: vendor, at least
  one part, no document twice, **at most one Misc. Expense**, parts adding up **to the paisa** to the BANK
  ROW's amount), which `settle.create_vendor_refund_from_row` asks first. `refund_documents(vendor,
  project=None)` builds the dialog's lists, newest `creation` first, with `paid`, `refunded`,
  `refundable`, `project` and `project_name` per row (plus the PO / WO figures the details panel shows).
- ⚠️ **Project Expenses are NO LONGER a refund target** (owner, same day): the earlier "Misc. Expense"
  list of paid `Project Expenses` was replaced by the document-less Misc. Expense part.
- **Endpoints** (`api/outflow_import/inflows.py`): `create_vendor_refund(row, vendor, project,
  allocations, confirm_mismatch)` (allocations = JSON list of `{document_type, document_name, amount}`;
  the misc part is `{"Misc. Expense", "", amount, description?}`; `project` optional) and
  `get_vendor_refund_documents(vendor, project=None)`.
- **Joined the credit-book registry**, which every guard reads: `ledgers.VENDOR_REFUND_DOCTYPE` in
  `INFLOW_DOCTYPES` (contains-guard, received notes, `_already_created_by_import`, the unreconcile
  delete-created path), `RECEIVED_LEDGER_DOCTYPES`, `LEDGER_NOUNS`, `candidates.CONTAINS_LEDGERS`
  (`tabVendor Refunds.utr`), `settle._STATEMENT_ATTACHMENT_FIELDS` and `unreconcile.IMPORT_WRITTEN_FIELDS`
  (`refund_attachment`). `_already_created_by_import` keys its identity on the ROW's amount (a split
  refund's legs each carry only a part). **Undo deletes the records -- ALL of them, never some.** A line carrying a vendor refund is
  undone whole (`services/outflow_import/unreconcile.reverse_all_only`): the plan sends
  `reverse_all_only` (the dialog hides the per-record Reverse) and `unreconcile_row` refuses a request
  naming only some live legs. ⚠️ Why: a part-reversed line reads Partially Allocated, which
  `create_vendor_refund` refuses, while the refunds left on it count as already recorded -- a dead end
  (hit on the first real test, 2026-09-17).
- **Screen:** `DecisionTarget` `"vendorRefund"`, form `newVendorRefund {vendor, project?, refundAgainst[]
  (PO / WO / Misc. Expense, multi), allocations[{documentType, documentName, label, project, paid,
  refundable, amount}], miscDescription?}`, changed only through `withRefundPick` (new vendor clears
  every tick; new project keeps only that project's ticks; cleared project keeps all),
  `toggleRefundAgainst` (unticking PO / WO drops that list's ticks), `toggleRefundAllocation` (a new tick
  prefills what the other DOCUMENTS leave, capped at refundable -- the misc part never holds a tick back)
  and `setRefundAllocationAmount`. `refundMiscAmount` derives the misc part; `refundAllocationProblem` is
  the confirm gate (misc with nothing left is refused, never sent negative); `refundAllocationsPayload`
  builds the posted parts. Vendor default = `suggestRefundVendor` (payer + `/`/`-`
  pieces of the remarks, prefix match, exactly one vendor or nothing). Each PO / WO row carries the
  shared `ItemsHoverCard` (book icon, items) and a details popover (`RefundDocumentDetails`, figures from
  the list row, link to `/project-payments/<order>`) -- one `RefundDocumentIcons` component, on the list
  row AND the Selected line; both stop the click so they never tick the row.
- **Where refunds are READ:** as their own rows in the PO's and the WO's Transaction Details table,
  beside the payments, sorted in by payment date: teal-tinted row, a **Refund** tag under the amount,
  its status (Received, Reconciliation Pending or Cancelled, with "No bank proof" under a Received one
  marked with no bank line) and, on the PO table, Cancel / Mark Received / Delete (Cancelled only) in the
  last cell (no voucher; `components/vendor-refunds/VendorRefundTableRow` +
  `mergePaymentsAndRefunds`, fed by
  `api/vendor_refunds/list_refunds.get_vendor_refunds(document_type, document_name)`; this replaced the
  old "View Refunds" button + dialog) and a **Vendor
  Refunds** tab on the vendor page (`pages/vendors/components/VendorRefundsTab`, the shared server data
  table on the doctype -- search, Type / PO-WO / Project facets, date filter, export; Misc. Expense
  included). ⚠️ The doctype's **READ DocPerms mirror `Project Payments`' read roles** (write stays with the
  accountants), and both reads are permission-aware, so a project-scoped user sees only their projects'
  refunds -- plus Misc. Expense refunds saved with no project, exactly as a blank link passes user
  permissions anywhere.
- **The UTR opens the attachment** on the vendor page's tab only (`components/vendor-refunds/RefundAttachmentLink`;
  the PO / WO Transaction Details rows show the UTR as plain text, like the payment rows). An
  imported refund's attachment is the bank statement `.xlsx`, which a browser can only download, so a
  `.xlsx` / `.csv` opens IN-APP: `api/vendor_refunds/attachment_preview.get_refund_attachment_preview(refund)`
  (read-permission on the refund; reads the bytes server-side because the storage URL is cross-origin;
  `parser._read_grid`, first 2,000 rows) and the refund's own row is highlighted by its UTR. PDFs and
  images still open in a new tab.
- Tests: `test_inflows.py` (`TestTheVendorRefund`, `TestTheVendorRefundRefusals`);
  `doctype/vendor_refunds/test_vendor_refunds.py` (the paid-amount hook: insert / edit / re-point / delete,
  a payment recompute keeping the refund off, the cap reading gross paid); `outflowTableModel.test.ts`
  (`vendorRefund` branch, `suggestRefundVendor`, `vendor refund allocations`).
## Skip Type — the Skipped popup's column, filter and direction tabs (2026-09-17)

Owner-confirmed. Branch `feature/outflow-skip-type`. Three commits: store, read, popup.

**What changed on screen.** The popup's Outcome column is REPLACED by **Skip Type** (a facet funnel).
The kind shows in the cell, the full reason sentence rides its hover, and the record links and the
"Skipped by hand · who · when" line stay. The four segments are gone; the popup has **All / Inflow /
Outflow** tabs instead. The CSV keeps Outcome AND adds Skip Type. The page's own table is unchanged —
`SKIPPED_COLUMNS` is a separate list, so no blank Skip Type column appears in the page's Columns menu.

**Stored, not derived (owner pick B).** `Outflow Import Row.skip_kind` (read-only Select; JSON added by a
sanctioned CC edit — root CLAUDE.md). Vocabulary: `services/outflow_import/skip_kinds.py`, a leaf with no
imports so both `status.py` and the fenced-off `cashbook.py` can name it. 17 values: Already imported ·
Repeated in same file · Bank refused · No amount · Outflow Already Recorded · Inflow Already Recorded ·
one per bank-exclusion rule (the two GL-transfer rules share "Bank internal transfer") · Cashbook
internal movement · Skipped by hand.

**Writers — each sets the kind in the SAME branch as the sentence:** `status.RowOutcome.skip_kind`
(upload staging, match run, contains-guard) → `upload._stage_batch` and `review._persist_row_outcome`;
`cashbook._skip_reason` returns `(reason, kind)` → `api/outflow_import/cashbook.py`; `review.skip_row`
writes Skipped by hand; `unskip_row` clears it (a re-check that skips again writes its new kind).

**Rulings encoded.**
- A line both bank-refused AND already imported is **Already imported** — the sentence wins (140 local rows).
- Cashbook "Already booked as …" is **Outflow Already Recorded** (same meaning as "already paid").
- The mixed "Already recorded on …" group (unreachable today) has no kind of its own; it follows the
  LINE's direction (`status._recorded_skip_kind`).
- ⚠️ A new `bank_exclusions` rule needs a kind in `SKIP_KIND_BY_EXCLUSION_CATEGORY` in the same change —
  `test_skip_kinds` fails otherwise, and the staging deriver would `KeyError`.

**History.** `patches/v3_0/backfill_outflow_skip_kind.py` reads the kind back out of the stored sentence
through `skip_kind_backfill.classify_stored_skip_kind` (the ONLY place a kind is read from text).
Manual origin → Skipped by hand; else `skip_reason`, then `outcome_note`. ⚠️ It REFUSES — writes nothing,
names the lines — if any Skipped line names no known kind. Local run: Already imported 2239 · Bank
refused 92 · Outflow Already Recorded 87 · Cashbook internal movement 62 · Cashfree wallet top-up 10 ·
No amount 1 (= all 2,491).

**Reads.** New scopes `skipped_outflow` / `skipped_inflow` (`_SCOPE_STATUSES` + `_SCOPE_DIRECTION`), so
the tab counts ride `tab_counts` under the popup's filters; no page tab maps to them (test-pinned both
sides). `_FACET_COLUMNS["skip_kind"] = "r.skip_kind"`; `SERVER_FACET_COLUMNS` carries it; the funnel
parity test now walks `OUTFLOW_COLUMNS` + `SKIPPED_COLUMNS`. The frontend no longer sends `failed` /
`skip_origin` (server params kept). `get_outflow_summary.skipped_by_hand_rows` is now read by nothing on
screen.

### Follow-up (same day): fewer columns, the document behind each skip, and Unskip by kind

- **The popup also drops Status and Ledger** (`SKIPPED_COLUMNS`): every row is Skipped and settles
  nothing. The CSV keeps both.
- **The Skip Type cell names the document behind the skip** and a hover card lists its facts plus the
  full reason (`skipSourceView.skipSourceSummary`, pure + vitested; the card is PORTALLED so the
  popup's `overflow-auto` box cannot clip it). The server sends `skip_source` on every Skipped row
  (`api/outflow_import/skip_sources.py`, read-only): the earlier import (`prior_import_sightings` +
  `find_prior_sighting`, the pair upload decided with), the earlier line of the same file
  (`duplicates.row_identity`, lowest row name = earliest in file), the records already on the books
  (the SAME `related_records` the links use; a Cashbook "already booked" row looks up the expense by
  `payment_ref`), and a plain-words rule description (`skip_kinds.SKIP_KIND_RULE_DESCRIPTIONS`). A
  document that cannot be found yields nothing; the card falls back to the reason.
- ⚠️ **UNSKIP IS DECIDED BY SKIP KIND (ADR-0022 Amendment C, reversing "hand skips only").**
  `skip_origin.unskip_refusal(row_status, skip_kind, source)` refuses: not Skipped; **any Cashbook line**
  (B1); the four `UNSKIP_LOCKED_KINDS` — Already imported, Repeated in same file, No amount, **Bank
  refused** (A1: the re-check would skip it again at once); a blank/unknown kind. Everything else comes
  back. Recorded kinds stay safe through the same-transaction re-check (still recorded → skipped again,
  same kind; a second Unskip is allowed and does the same). ⚠️ **A bank-rule kind has no re-check** —
  exclusions are upload-only — so it lands as open work; the Unskip box shows `unskipView.unskipWarning`.
  The frontend mirror (`skipKinds.ts`) is pinned to `skip_kinds.py` + `skip_origin.py` by
  `skipKinds.test.ts`.

## #1301 (2026-09-18) — the duplicate guards see a part-linked expense's own bank lines (ADR-0027 R3)

The "already recorded" guards read **Paid** records only, so a bank line already linked to a
**Reconciliation Pending** expense was invisible to them. An overlapping statement bringing that line
again could link the same money twice and still fit under the amount (the Q16 over-limit refusal only
catches over-payment). Parent #1295 story 29.

**A part-linked expense enters the guard ONCE PER LIVE SLIP, not once as a whole.** That is the whole
design, and it is what "compare a line with *that line's* slip" means:

- `candidates.load_recorded_by_contains` gains a second UNION branch for the two expense ledgers
  (`ContainsLedger.part_linked`): every `Reconciliation Pending` expense with a live `Settled` slip
  contributes one row per slip — the **expense's** `doctype`/`name` (so a note, a link and a claim all
  name the record), that **slip's** `target_amount`, the settled **line's** `added_on` date, and the
  settled line's **match surface** as the reference. The `CASE` mirrors `contains_guard.match_surface`
  (the cheque column is appended only when the narration carries no run of 6+ digits).
- ⚠️ **THE MATCH SURFACE IS THE POINT.** A 1:1 settle writes its line's narration onto `payment_ref`,
  which is exactly what lets this guard recognise the money on a later statement. A run's lines have
  nowhere to write theirs — one expense, one reference field — so the slip stands in for it and the
  narration is read off the line. The expense's own `payment_ref` is **deliberately not read while it
  is part-linked**: on a run it is the shared bulk id, which is not an eligible token — and if it were,
  every line of the run would be a duplicate of every other.
- `TargetRef.import_row` carries the slip's line. Blank on every settle candidate and on every
  whole-record duplicate candidate, which is what keeps Paid behaviour byte-unchanged. ⚠️ **It travels
  through `tok` → `near` → `hit` into the FINAL JOIN**: without it a hit on ONE slip returned the
  whole run's slips, putting several rows of one expense in front of `pick_recorded_group`, which
  could then sum two lines' money into one "already recorded" total. Pinned by
  `test_one_hitting_slip_does_not_drag_its_whole_run_into_the_pool`, verified to FAIL without the
  join clause.
- ⚠️ **The `CASE` is a SECOND builder of a match surface, so it is pinned like the tokeniser is.**
  `TestTheSlipBranchMirrorsTheMatchSurface` drives BOTH branches (a narration with a long number
  stands alone; a cheque-clearing narration takes the cheque column) against the pure
  `contains_guard.match_surface` and asserts equality — the mirror rule the residence table states for
  `match_surface`, and the same rule `test_review.TestTheContainsQueryMirrorsThePureTokens` enforces
  for the tokeniser. PostgreSQL's `[0-9]` is ASCII where Python's `\d` is Unicode, so the SQL falls
  into the append branch in a SUPERSET of cases — never narrower, which is the direction that is safe.
- ⚠️ **A SLIP CANDIDATE IS NEVER CLAIMED** (`contains_guard.is_slip_candidate`, read by
  `pick_recorded_group`). One-record-one-line (#1258) exists because a stored reference — a
  counterparty's account number — sits in many unrelated narrations, so one record must not hide a
  second genuine payment; a slip is found by its own line's narration and can hide nothing but the same
  transfer. Leaving slips claimable would also be self-defeating: **every slip is claimed by its own
  line**, so the rule would block the duplicate skip it exists to enable.
- ⚠️ **`review._recorded_money_group`'s `writing` MUTE NO LONGER COVERS THE TARGET'S OWN SLIPS.** The
  mute exists so an already-Paid Link target keeps its distinct `AlreadyPaidError` ("somebody beat you
  to it") sentence, on the argument that such a target is refused either way. **That argument expired
  for a part-linked expense**: one with room is not refused by the settle — room is what linking needs
  — so muting the guard on the target let `link_rows_to_expense` link the same line to the same run
  twice. Only SLIP candidates survive the mute; the whole-record candidate of a `writing` target stays
  muted, and a record THIS ROW already settled is still dropped outright. Pinned by
  `test_recorded_money_guard.test_the_same_line_cannot_be_linked_to_the_same_run_twice`, which was
  verified to FAIL with the exemption removed.
- **The note never calls a part-linked expense Paid.** `status.SKIP_REASON_ALREADY_LINKED` —
  *"Already linked to …, which is still being reconciled."* — is read by `_record_sentence` when
  **every** record in the group is a slip (`_is_slip_group`). A MIXED group keeps the Paid sentence:
  something in it genuinely is Paid, and understating that would be worse. `status.py` gains
  `contains_guard` as its fourth permitted pure-sibling import so "is this a slip?" has one definition.

**Unchanged on purpose:** `load_record_claims` (it already read every live `Settled` slip whatever the
record's status), the skip kind (`Outflow Already Recorded` — no new kind, ADR-0027 R1), the Cashfree
exact guards, and every Paid record's behaviour.

**Known limit:** the hit is the settled line's narration, so a re-export whose narration shares no
eligible token with the original is missed here — the same blind spot the upload duplicate check has,
since its identity includes `remarks`.

**Also touched:** `test_status.TestPurity.test_every_sibling_it_imports_is_itself_bench_free` gains
`contains_guard` (and `normalize`) — its own docstring is the standard: *"Any further sibling import
must be added here in the same edit."*

**Tests:** `services/outflow_import/test_contains_guard.TestAPartLinkedExpensesOwnLines` (7 pure) and,
in `api/outflow_import/test_recorded_money_guard`, `TestPartLinkedExpensesAreSeen` (8 bench — the
duplicate refusal, the same-line-twice refusal through `link_rows_to_expense`, the fan-out pin, the
unrelated-line and Paid-unchanged controls, a Reconciliation Pending expense with **no** slips blocking
nothing, and a `Reversed` slip not counting) plus `TestTheSlipBranchMirrorsTheMatchSurface` (2).

## #1302 (2026-09-18) — four server rules protect an expense its bank lines settle (ADR-0027 Q11/Q22)

An expense can now be settled by many bank lines, so an ordinary edit could silently break the links:
lower the amount below what the lines already moved, mark it Paid before its money is all in, or delete
it and leave the slips pointing at nothing. Parent #1295 stories 33–38.

**The rules sit on the DOCUMENT, not on the endpoints (Q22b).** Mark Reconciled on the Payments tab, the
old expense pages' Mark as Paid / Edit / Delete, Desk, Data Import and the import's own settle and
unreconcile all reach an expense through `doc.save()` / `frappe.delete_doc()`. An endpoint guard would
have left every door without an endpoint wide open.

- **Wiring.** `hooks.py` → `integrations/controllers/expense_bank_links.py`, the SAME controller on both
  expense doctypes (`validate` + an additional `on_trash` beside the existing
  `delete_doc_versions.generate_versions`). ⚠️ **ONE controller, not a twin per doctype.** `amount`,
  `status` and `payment_date` are spelled identically on `Project Expenses` and `Non Project Expenses`,
  and nothing here reads what differs (a project, a vendor, `payment_by`); two files would be two copies
  of one rule (ADR-0010 F3/B1). ⚠️ **`on_trash` comes FIRST in the list** so a refused delete never mints
  a version row for a document that is still there.
- **Logic in `services/outflow_import/expense_links.py`** — the ticket-1 module that already owns "is
  this expense fully linked". Three new PURE functions returning the sentence a person should read, or
  `None`: `amount_below_links_refusal` (rule 1), `paid_while_short_refusal` (rule 2),
  `delete_while_linked_refusal` (rule 3). Rule 4 is the existing `derive_expense_status`.
- ⚠️ **EVERY RULE IS INERT UNTIL THE EXPENSE HAS LIVE `Settled` SLIPS, and that gate is the safety of
  the whole change.** An expense no bank line has touched — nearly all of them — behaves exactly as it
  did before this feature existed, because `line_count == 0` returns before anything is read or written.
  It is also what lets `unreconcile._revert_expense` put an expense back to Reconciliation Pending after
  reversing its only slip: by then there are no live slips, so rule 4 does not fire and overwrite the
  revert. The gate lives in the controller ONCE, not as a `line_count` test repeated inside each rule.
- ⚠️ **RULE 2 ASKS ABOUT A TRANSITION, RULE 4 ABOUT A STATE — confusing them breaks rule 4.** An expense
  that is ALREADY Paid and whose amount is then raised must FLIP to Reconciliation Pending (Q8: fixing an
  amount is an ordinary edit). If rule 2 fired on that save the edit would be refused and the only way out
  would be to unreconcile the whole run. So rule 2 is asked only when the status is ARRIVING at Paid —
  `_is_arriving_at_paid`, over `doc.get_doc_before_save()`, which Frappe loads in
  `run_before_save_methods` immediately before `validate`.
- ⚠️ **RULE 1 TESTS THE VALUE, NOT THE CHANGE.** A save leaving the expense claiming less money than its
  own lines moved is wrong whoever caused it. The ₹5 leeway is `amounts.AMOUNT_TOLERANCE`, the same window
  the linking guard allows in the other direction — rounding, not a shortfall.
- ⚠️ **RULE 3's "LIVE" IS COUNTED AFTER A REVERSED STAMP**, which is what keeps Unreconcile's own delete
  of an import-created expense working: `unreconcile_row` stamps the slip `Reversed` *before* it carries
  the verdict out, so by the time `delete_created` runs this reads zero. Counting before the stamp would
  make the undo refuse itself. ⚠️ `delete_created` passes `force=True`, which skips Frappe's own
  dynamic-link check (the kept Reversed slip still names the expense) but **NOT** `on_trash` — so rule 3
  is the real guard on that path, and the refusal test drives it with `force=True` for exactly that
  reason: a plain delete would pass for a reason that has nothing to do with rule 3.
- ⚠️ **RULE 4 REWRITES `payment_date`, NOT ONLY `status`, AND THAT IS SPECIFIED** (the ticket: *every
  save re-works-out Paid ⇄ Reconciliation Pending **and the payment date***). Worth stating because it
  is the **one SILENT effect** in this change: a person correcting a settled expense's date by hand, in
  Desk or on the old expense pages, sees the save succeed and the field revert to the latest linked
  line's date in the same transaction. The date belongs to the bank lines here, so it is re-derived
  rather than refused — the other three rules all refuse out loud, and that asymmetry is deliberate.
  Pinned by `test_a_hand_edited_payment_date_is_re_derived_from_the_lines`, verified to FAIL with the
  assignment removed.
- ⚠️ **RULE 4 IS UNCONDITIONAL, NOT ONLY BETWEEN THE TWO STATUSES IT NAMES.** A status the links
  contradict — an expense with live bank lines saved as `Rejected` — is exactly the state it exists to
  make unreachable (story 25: *its status always matches its lines*). ⚠️ **A Paid expense whose lines
  carry no date KEEPS the date it has:** `latest_line_date` is read from the import rows behind the slips,
  and if those rows were purged the aggregate returns `None`; blanking a settled expense's payment date on
  an unrelated save would destroy a fact rather than re-derive one. Reconciliation Pending always clears
  it — there, the absence IS the fact.
- ⚠️ **NO BYPASS FLAG FOR THE IMPORT** (ADR-0027 Consequences). Its writes satisfy the rules by
  construction — the slips are inserted BEFORE the expense is saved, so the save sees its own linked
  total, and `settle._derive_status_and_save` sets exactly what rule 4 would derive. A flag would have
  made that agreement untested, and the agreement is what proves the rules are right.

**Also moved:** `settle._rupees` → `amounts.rupees` (public). `settle.py` imports `expense_links`, so the
rules could not import the formatter back without a cycle; `amounts.py` is the pure leaf both sides
already import, which makes it the one place a money figure in a sentence is spelled. `settle.py` binds
it as `_rupees` on import, so its three call sites are unchanged.

**Locking — both rules read under a lock they do not take, and each depends on a DIFFERENT frappe
call taking it.** `validate` is reached through `Document._validate` → `check_if_latest()` →
`load_doc_before_save(raise_exception=True)`, which does `frappe.get_doc(..., for_update=True)`; that
same call is what populates `get_doc_before_save()`, so **naming `check_if_latest` rather than
`run_before_save_methods` matters** — a reader who relocates rule 2 to a hook outside `_save` gets
`before is None`, which makes `_is_arriving_at_paid` always true and turns rule 2 into a refusal of
exactly the Q8 raise-the-amount edit rule 4 exists to permit. `on_trash` is reached through
`frappe.model.delete_doc.delete_doc`, which does `frappe.db.get_value(doctype, name, for_update=True,
wait=False)` — `SELECT … FOR UPDATE NOWAIT` — **before** it loads the document and runs the hook. So a
concurrent `link_rows_to_expense` (same row lock, via `settle._lock_settleable_expense`) either blocks
until the delete commits or already holds the lock and makes the delete fail fast; without it the count
rule 3 reads would be stale by the time the `DELETE` ran, and the expense could go with live slips
pointing at it. Neither hook takes a lock of its own — a second lock on a row this transaction already
holds buys nothing — but **either rule moved off its current call site needs one.**

**Cost, stated:** `validate` now runs one indexed aggregate (`ofm_match_target_idx`) on every expense
save. The `doc.is_new()` short-circuit keeps it off inserts, which can have no slips.

**Tests:** `services/outflow_import/test_expense_links` gains 13 pure cases (each rule's boundary at
exactly ₹5 and a paisa past it, and the sentence naming the expense, the linked total, the line count and
what is left). `api/outflow_import/test_expense_document_rules` is 21 bench cases driven at the DOCUMENT
seam — `doc.save()` and `frappe.delete_doc()`, never an endpoint, because that is the seam the rules were
put on — covering all four rules on both doctypes, the no-slips control for each, the import's own settle
and undo passing under the rules, and an existing 1:1-settled expense saving and staying Paid (story 41).

## #1303 (2026-09-18) — the expense's bank lines, read-only on the Payments & Expenses table (ADR-0027 R5)

A reimbursement run leaves the bank as 30 lines and is recorded as ONE expense. Until now nothing on the
Payments & Expenses table said which lines had paid it, so a row sitting at *Reconciliation Pending* gave
the reader no way to see what was still to link. Parent #1295 stories 30–32.

**The card is a click-to-open popover on the Against cell, the same shape a payment row already has.**
R5 ruled out a read-only section inside the Mark Reconciled dialog: links are read far more often than
they are changed, and the dialog is only reachable from one tab.

- **Trigger — `ExpenseBankLinesPopover` (`pages/ProjectPayments/components/`)**, reusing
  `DetailPopovers.DETAIL_TRIGGER_CLASS`. On this table a dotted underline already means "there is more
  behind this"; a second affordance for the same promise would read as a different one. A payment row
  keeps its document card; an expense row with no live slips keeps today's description hover.
- ⚠️ **THE TRIGGER IS GATED ON `bank_line_count`, NEVER ON THE STATUS.** An expense no line has reached
  shows no trigger at all, so nobody opens a card to be told it is empty (story 31). The count rides the
  queue row: `get_approval_queue`'s two expense branches gained
  `COALESCE(l."line_count", 0) AS bank_line_count` through **`expense_links.linked_totals_join`** — the
  same aggregate `candidates`, `ledger_read` and `review` read, never a count written here, or a second
  definition of "live slip" could offer a card on an expense whose links had all been reversed. The
  payments branch selects a literal `0`: a payment is settled by exactly one line and has no card.
  The join groups by target, so it can only add columns to a row, never duplicate one (pinned).
- ⚠️ **THE CARD REPLACES THE Against HOVER ON THE ROWS IT RENDERS ON, SO IT CARRIES THE WHOLE OF IT.**
  That hover showed `against_full` with its line breaks PLUS `comment_text`; about a third of expense
  descriptions carry a line break and the extra lines are BANK DETAILS. Both are passed into the card and
  rendered `whitespace-pre-wrap` in a scrollable block — never truncated to a one-line subtitle, which is
  what the first cut did and would have been a silent regression on exactly the rows this feature is for.
  Neither needs a fetch: the queue row already carries them.
- ⚠️ **NOTHING IS FETCHED UNTIL THE CARD IS OPENED** (one trigger renders PER ROW). The lines come from
  `useFrappeGetCall(..., open ? undefined : null)` — the third argument is the swrKey, `null` = do not
  fetch — the same on/off switch the Against / Vendor / Project cards use. The queue's count is one extra
  column on a query that already ran; the 30 lines behind it are a query only on open, cached by SWR.
- **Read endpoint — `api/approvals/expense_bank_lines.get_expense_bank_lines(doctype, name)`,** a thin
  orchestrator (ADR-0010 B4): gate, read, shape. Returns the expense's own facts (`status`, `amount`,
  `payment_date`), the derived `linked_total` / `line_count` / `remaining`, and `lines` oldest first
  (`match`, `import_row`, `import_batch`, `added_on`, `beneficiary_name`, `reference`, `amount`).
- ⚠️ **BOTH READS BELONG TO `services/outflow_import/expense_links.py`, WHICH OWNS WHAT A LIVE LINK IS.**
  `load_expense_links` totals the slips; the new **`list_expense_lines`** itemises the SAME slips, and it
  sits beside the aggregate on purpose (ADR-0010 B2) — written in `api/` it would have needed a third
  spelling of the two doctype names and its own `match_kind` filter, free to drift from the figure
  printed above it on the same card. A test asserts the column sums to the headline.
- ⚠️ **A LEFT JOIN ONTO THE IMPORT ROW, LIKE `load_expense_links`.** A slip whose import row was deleted
  still counts towards the linked total there, so an inner join would return fewer lines than the total
  is made of, with nothing on screen to explain the gap. It comes back with blank line facts instead.
- ⚠️ **`Reversed` SLIPS ARE NOT LISTED** (`match_kind = 'Settled'`). A reversed slip is an undone link and
  contributes nothing to the total above it. The card then also explains why the expense left Paid.
- ⚠️ **THE GATE IS "CAN YOU READ THIS EXPENSE", NOT `require_outflow_access`.** This card renders on the
  approvals screen, whose readers include roles that never open Bulk Import Transactions; the module gate
  would have hidden it from most of the people the screen is for. Read permission on the expense is the
  honest rule — see which bank lines paid an expense you may already read. It is also why the module lives
  in `api/approvals/` and not beside the outflow endpoints, every one of which is gated the other way.
- ⚠️ **THE PERMISSION TEST COMES BEFORE ANY READ OF THE NAME, AND THE ORDER IS THE POINT.** Checked after,
  the "not found" refusal answers *does this expense exist?* for somebody who may not read a single one of
  them — an enumeration oracle. So the DOCTYPE-level test runs first (a document-level one needs the
  document loaded, which is the read being gated), then the load, then the document-level test on top for
  any User Permission narrowing it. Two bench cases pin that a real name and an invented one refuse
  identically.
- **Pure display helpers — `expenseBankLinesView.ts`.** `linkedProgress(figures)` gives the one progress
  line (`₹1,38,633` · `of ₹1,60,113 linked · 25 lines` · `₹21,480 still to link`) and the bar's width and
  tone; `statusTone(status)` is a TOTAL map with a neutral fallback, the idiom
  `outflow-import/outflowImportStatus.ts` already sets — a status this card was not designed around (a
  Rejected expense that still carries links) must not borrow the colour of one it was.
- ⚠️ **"WHAT IS LEFT" HAS ONE OWNER: THE SERVER'S `remaining`.** `linkedProgress` takes it as sent and
  never recomputes `amount − linked_total`; the server measures it in Decimal, from the same aggregate the
  settle guard measures room against, so the sentence under the bar cannot contradict the refusal the next
  link would get. A test hands the helper figures that disagree, to prove which one governs.
- ⚠️ **The ₹5 is `linkLinesView.LINK_TOLERANCE`, IMPORTED, never a second 5** — that constant is the
  frontend's one mirror of `amounts.AMOUNT_TOLERANCE` and is pinned to it by `linkLinesParity.test.ts`; a
  copy could call an expense short that the server reads Paid. `complete` is the same ONE-SIDED test as
  `derive_expense_status`: only a shortfall past ₹5 is short. ⚠️ The bar is CLAMPED at both ends — a blank
  or zero amount would divide by zero, and CSS drops a `NaN%` width silently, so a fully linked row would
  render an EMPTY bar reading as "nothing linked".
- **What makes the Paid look a Paid look is the DATE, not the colour.** `payment_date` is the latest
  linked line's (ADR-0027), so a Paid card reads *"Paid on 18-Aug-2026, the latest linked line."* and a
  short one shows nothing there — the absence is the fact. Colour alone would have left the two looks
  distinguishable only by hue. Paid green, Reconciliation Pending orange: the mockups' proposal, since the
  app still has no colour for that status.
- **Layout:** the line list scrolls (`max-h-56`) rather than pushing the footer off, because the footer is
  where the reader is told what to do next. The mockup's "Show all 30 lines" collapse was dropped for the
  scroll — one fewer state, and every line is reachable.
- ⚠️ **READ-ONLY, AND THAT IS THE DESIGN, NOT AN OMISSION** (Q15). The module writes nothing and takes no
  lock. Links come off in ONE place — Unreconcile on Bulk Import Transactions — because the verdict that
  decides whether a line MAY come off lives there (`unreconcile._expense_verdict`); the footer says so and
  links to the screen rather than leaving the reader to wonder.

**Deliberately NOT extracted: `DetailPopovers.CardShell`.** It takes a required `to` / `linkLabel` and
renders a two-column field grid; this card is a progress bar over a five-column table. Widening the shell
to cover both would have made it a parameter bag serving two shapes — the four cards look alike because
they share the TRIGGER and the popover chrome, which they do share.

**Tests:** `api/approvals/test_expense_bank_lines` — 15 bench cases driven through the endpoint the card
calls, on expenses linked by `link_rows_to_expense` exactly as the screen links them: a filled run lists
every line with its five facts and adds up to the headline, oldest first; a part-linked expense reads
Reconciliation Pending with what is left and no date; a Project Expense reads the same way; an expense no
line has reached has nothing to open; a reversed line is neither listed nor counted; a payment, a missing
expense and an unpermitted reader are each refused by name. The queue's `bank_line_count` is asserted in
the SAME file — it is the OTHER half of "no slips, no trigger", and the card's own emptiness is never seen
if that number is wrong — including that the join never duplicates a row. Frontend:
`expenseBankLinesView.test.ts`, 9 vitest cases over the progress line and the tone map, including both
clamps, the ₹5 boundary read through `LINK_TOLERANCE`, and the server-`remaining`-governs case.

## 2026-09-19 — payments on one cheque share their reference (the reference guard's second sibling set)

A Project Payment can now be a **cheque**, and one cheque may cover several payments (owner). It clears as
ONE bank line, so every payment on it carries the same reference — the cheque number (the manual
reconcile pre-fills it) or the clearing line's UTR. Before this, the second such payment was refused
"Bank reference … is already recorded on payment …".

- **`reference_guard.cheque_siblings_of(target)`** — the other Cheque payments linked to the target's
  Cheque (the `cheque` link; until #1419 it was every payment with the target's `cheque_no`, which made
  two banks' cheques with one number siblings), and only when the target is itself `mode_of_payment =
  Cheque` with a Cheque. `assert_reference_is_free` unions it with
  the transfer siblings. It is computed INSIDE the guard from the target, never passed by a caller, so the
  import (`settle._assert_reference_is_free`) and the manual fulfil (`project_payments._fulfil_payment`)
  cannot disagree — the "two call sites must move together" rule holds by construction.
- **Scope, and why it is safe:** the same shape as the transfer set. A holder of the reference that is NOT
  on the same cheque still blocks; an online payment has no cheque siblings, so its rule is unchanged.
  The pure `reference_is_blocked` is untouched.
- **Where a cheque sits for the import:** a cheque payment reaches *Reconciliation Pending* as soon as it
  is approved (`services/cheque_payments.move_to_reconciliation`), so it is already settle-able by a bank
  line; no Mark as Done is involved.
- Tests: `api/payments/test_cheque_payments.py` (payments on one cheque both reconcile against its number;
  another payment holding the reference still blocks a cheque; online keeps the strict rule);
  `services/outflow_import/test_reference_guard.py` unchanged and green.


## #1314 (2026-09-24) — Unreconcile, Skip and Unskip for Cashbook lines

Owner rulings Q1–Q12 (grilling 2026-09-24). ADR-0022 **Amendment D** + ADR-0015 **Amendment A**.
Admin + Accountant Lead only; one line at a time. No schema change, no migrate.

**What a Cashbook line can do now.**

| Action | Rule | Where |
|---|---|---|
| Unreconcile a Settled line | the created expense is DELETED (`delete_created`, #1278, same refusals); the line lands **Not Matched** (`Mismatched`), `confirm_by_hand` set, no pick | `services/.../unreconcile.leg_verdict` (source no longer asked); `api/.../unreconcile._drop_a_pick_that_was_deleted` |
| Settle a reopened line | Create / Link / Project Payment / Split, like Cashfree — by hand only; the matcher stays off. **Since #1587 every one of them refuses a line still `Pending match run`** (`cashbook_pending_line_refusal(batch)`, naming the line's import since code review S7): the job owns it until it writes it, and a hand write then is written again by the job | `skip_origin.own_import_refusal`, asked by `expenses.guard_not_an_own_import_line` in every main-table loader; the Confirm blocker shows the same sentence (`isCashbookLineItsJobOwns`) |
| Create | pre-filled from the plan (`newExpenseSeed.ts`); Paid by = statement `From` (`expenses._statement_spender`, shown read-only) | `create_expense`, `DecisionDialog` |
| Skip by hand | any OPEN line except `Pending match run` (the job has not written it yet → `cashbook_pending_line_refusal(batch)`, the one sentence every main-table write gives since #1587) (an open Collect payment too, since #1708) | `skip_origin.manual_skip_refusal` → `own_import_refusal`, `review.skip_row`, `canSkipByHand` |
| Unskip | only kind **Skipped by hand**; every system kind stays locked (`UNSKIP_REFUSED_CASHBOOK`) | `skip_origin.unskip_refusal`, `unskipBlockReason` |

**The four traps (each has a test that goes red without its fix — `api/outflow_import/test_cashbook_undo.py`).**

1. **Stale pick.** `cashbook._write_one` stores `suggested_name = <created expense>`; after the delete the
   line would read Matched to a record that is gone. The unreconcile clears a pick that names a record it
   just deleted (keyed on the deletion, so a surviving pick on any source keeps its #1280 meaning).
2. **The Cashbook job.** `_cashbook_worker` picks up every `Pending match run` line with a plan, and the
   plan is kept for the pre-fill. So a reopened or unskipped Cashbook line is NEVER `Pending match run`.
3. **The unskip re-check.** `match_line` refuses Cashbook (and keeps doing so). `review.unskip_row`
   branches: Cashbook → `_unskip_cashbook_line` → `cashbook.booked_elsewhere(row)`: an expense with this
   wallet id (`_booked_index`, the same query `_already_booked` runs for a whole statement), or a live leg
   on another line with this transfer id. Booked → Skipped / System / **Outflow Already Recorded**,
   "Already booked as <ledger> <name>"; else **Mismatched** with `CASHBOOK_UNSKIPPED_OPEN_NOTE`. One save,
   one Version row.
4. **Paid by.** `create_expense` passes `payment_by=_statement_spender(doc)`: the `From` column on a
   source in `sources.SPENDER_NAMED_SOURCES` (Cashbook), `None` elsewhere (the actor, as before).

**Kept.** `NEVER_MATCHED_SOURCES` and the `match_line` / `_match_rows` fences; `settlement_origin` is the
settle's own (never `Suggestion accepted`); a hand Create writes `created_by_import = 1` so a second
unreconcile deletes it again; a hand Link reverts to Reconciliation Pending like any source.

**Screen.** `unreconcileAffordance` returns `"button" | null` (the Cashbook sentence and
`UNRECONCILE_CASHBOOK_SENTENCE` are gone). `get_outflow_rows` now ships `suggested_expense_type`.
Frontend sets mirrored + parity-pinned: `NEVER_MATCHED_SOURCES`, `SPENDER_NAMED_SOURCES`
(`outflowUndoAccessParity.test.ts`).

## 2026-09-24 — part-reconciled money is dated by its NEWEST bank line, all or nothing

**Owner ruling, reversing the 2026-09-23 "no date of its own means inside the window".** A Reconciliation
Pending record that bank lines part-cover carries no `payment_date` (`derive_expense_status` withholds it),
so the Payments summary card counted its confirmed part in "Outflow (30 Days)" **however old its lines were**
(measured: the July salary run `ahn0k1hrsc`, lines all dated 1 Aug, ₹32,35,376, was still "last 30 days" on
24 Sep), while the Outflow Reports dated the same money line by line. Two rules, neither the Paid rule.

- **ONE home: `services/outflow_import/expense_links.py`.** `load_part_reconciled(doctype)` = every
  `Reconciliation Pending` record with a non-zero live-slip total (now carrying `latest_line_date`);
  `latest_line_in_range(links, from, to)` = the date rule. The card (`get_payment_dashboard_stats` 2h2) and
  the reports (`api/reports/partially_reconciled.py`) both read these; neither may date this money itself.
- **The rule:** the whole confirmed part counts when the record's newest bank line (`Outflow Import Row.added_on`)
  falls in the window/range, and not at all otherwise — the same date the record inherits as `payment_date`
  when it goes Paid, so the figure never jumps at the flip. No range = all time (everything counts). With a
  range, a record whose lines have no date (import rows deleted) is out. The card's pending row still nets off
  the confirmed part ALL TIME.
- **`load_linked_totals` lost its `from_date`/`to_date`** (the line-by-line window); its only windowed caller was
  the report.
- **Rejected: stamping `payment_date` on part-reconciled expenses.** Audited 2026-09-24: ~13 readers assume
  "a date on an expense ⇒ Paid" (Paid Today / 7 days on the card count it at FULL amount with no status test,
  the Bank lines card's "Paid on", the Reconciliation Pending tab's "Paid on" column + sort, the Non-Project
  page's date filter) and 10 tests pin "pending ⇒ no date". `payment_date` keeps meaning "fully paid on".
- **Bug fixed alongside:** the card's 30-day PO/WO payment outflow had no status filter, so a Reconciliation
  Pending payment carrying a `payment_date` was counted in full as outflow AND on the pending row. It now
  reads `status == 'Paid'` like the expense queries; the `outflow_window_records` skip it needed is gone.
- **Report dialog:** clicking "+ Partially Reconciled (n)" (`PartiallyReconciledLines`) opens
  `PartiallyReconciledDialog` — record, type/description, project, bill, bank-matched, still pending, newest
  bank line, line count; the record id opens the shared `ExpenseBankLinesPopover`. The dialog's Bank-matched
  total IS the headline addend (`items[].amount`). The Excl. GST tile passes `withDetails={false}` (its figure
  is GST-stripped, so an incl.-GST list would not add up to it). Still summary-only: the tables stay Paid rows.
- **Not a code defect, measured:** the `:8000` bundle (built 23 Sep 18:57) predates `82dc3e8eb`, so the reports
  show no Partially Reconciled line there until `yarn build`. The Project report is honestly ₹0 today — a
  payment part-match splits (slips sit on the Paid kept part), and no Project Expense is part-linked.
- Tests: `test_payment_dashboard_stats.TestPartReconciledOutflow` (two 2026-09-23 pins INVERTED, bug-fix pins),
  `test_partially_reconciled` (two INVERTED range pins + dialog fields), `test_expense_links.TestLatestLineInRange`.

## #1319 (2026-09-25) — Bulk unreconcile 1: tick Settled lines and preview (read only)

Parent #1317. Nothing is written and there is no run button yet (next ticket).

- **Server.** `bulk_unreconcile.get_bulk_unreconcile_plan(rows)` — behind `require_outflow_undo_access`, up to
  50 distinct names (JSON list or list), refuses none / >50. Returns `{"lines": [...]}`, each entry EQUAL to
  `get_unreconcile_plan(row)` — pinned by comparison in `test_bulk_unreconcile_plan.py` (a split, a refused leg,
  a Cashbook-source line). `get_unreconcile_plan`'s body moved to `unreconcile.plan_of_line` so both share it. A name that no
  longer exists reads `not_found: True` with no legs (greyed "left out") rather than failing the whole step.
- **Tick mode** (`tickMode.ts`, pure, 11 tests). Empty selection: open lines + Settled lines (undo roles, only on
  *Matched / Settled – Outflow* and *Settled – Inflow*); select-all ticks the OPEN lines, with a hint. Open mode:
  Settled boxes greyed. Settled mode: open boxes greyed, select-all ticks the Settled lines. Partially Allocated
  and Skipped are never tickable. The mode is read from what each line was ticked AS (`tickKindRef` on the page),
  so it survives paging and a refetch.
- **Toolbar.** Settled mode shows N selected, the ₹ totals, Clear and an outline red **Unreconcile N** (`Undo2`);
  Link, Confirm decided and "N decided" are hidden. One page at a time through `offPageTicks` (verb
  "Unreconcile"); otherwise the amber note is `SETTLED_MODE_NOTE`.
- **Check step** (`BulkUnreconcileDialog`, `bulkUnreconcileView.bulkCheckSummary`). One read of the bulk plan per
  opening. Each line: amount, beneficiary, reference, date, then each record with the one-line dialog's
  sentence (`LegOutcomeText`, lifted out of `UnreconcileDialog` so both render it). A line with a refused record
  (or no longer Settled, or nothing settled) is greyed, marked "left out" and listed last. Pills: "N will be undone
  · ₹X" and "M can't be undone · left out". Only Cancel.
- **Memo shield.** Rows still get only booleans: `rowSelectable` plus the new `rowLocked` (greyed box).

## #1320 (2026-09-25) — Bulk unreconcile 2: undo the ticked lines (reason, run, result)

Parent #1317. ADR-0022 **Amendment F** (the ticket said "E"; that letter was already the Skip/Unskip ruling of
the same day — the ADR also has two sections headed "Amendment C", renumbering left to the owner).

- **Server.** `bulk_unreconcile.bulk_unreconcile_rows(rows, reason)` — POST only, behind
  `require_outflow_undo_access`. Refuses an empty reason and none / >50 names for the WHOLE request, before
  anything is written. Then, per line, in the order sent: lock the row, re-read its status, and call
  `unreconcile.unreconcile_line(legs="all", bulk_of=N)` — which commits that line alone. Returns
  `{"count": N, "lines": [...]}`: `{row, undone: True, ...the one-line response}` or
  `{row, undone: False, reason}`.
  - **"Refuses a non-Settled line" is PER LINE, not per request.** A line that is not Settled when its turn comes
    is blocked with `NOT_SETTLED_REFUSAL` ("This transfer is <status> now, not Settled, so it was left as it is.")
    and the others go ahead. Refusing the whole request would let one line that changed after the check step stop
    every other line, which the ticket rules out ("each line stands on its own").
  - **A refusal** (any `ValidationError`, incl. the concurrent-writer sentence) is rolled back — `unreconcile_line`
    throws most refusals with the line's locks still held — and its own sentence is returned. The message
    `frappe.throw` queued for the screen is DROPPED (`message_log` truncated), or the screen would pop the first
    blocked line's refusal as if the whole run had failed.
  - **Any other error** is rolled back too, logged to Error Log (title `Bulk unreconcile: <row>`), and returned as
    `UNEXPECTED_REFUSAL`. Earlier lines are already committed; the loop carries on.
  - ⚠️ **A failure AFTER `unreconcile_line`'s commit** (reading its response back) would otherwise read as "nothing
    changed". `_undone_after_all` re-reads the line: Settled at its turn and not Settled now → reported undone,
    with `reversed: []`.
  - The not-Settled sentence names the status as the screen does (`Mismatched` → "Not-Matched", `STATUS_LABELS`).
  - **Comment.** `_comment_on_line` appends `unreconcile.bulk_note(N)`, "(bulk unreconcile of N lines)". The
    one-line undo passes no `bulk_of` and is byte-unchanged. No new field, no migrate.
- **Screen** (`BulkUnreconcileDialog`). The check step gains one reason box and a red **Unreconcile N transfers**
  (N = lines NOT blocked in the plan; only those are sent). Running: a blocking spinner "Unreconciling N
  transfers…", no X, Escape and outside-click ignored, Close disabled. Result: `bulkResultSummary` — title
  "N transfers unreconciled, M blocked", *Undone* grouped by the server's `row_status` (Matched first, with a
  Confirm by hand chip; then Not-Matched), each record in a few words; *Blocked, still Settled* with each reason — INCLUDING lines the check step left out, which were never sent;
  the Confirm-by-hand note when any line landed Matched. A failed request says so, refetches the table
  immediately, and explains that finished lines stay done. Closing after a run (or a failure) clears every tick
  and refetches table + summary (`OutflowMasterPage.handleBulkUnreconciled`).
- **Production web timeout (verified 2026-09-25).** The deployed image (`Nirmaan-app/frappe_docker`, branch
  `performance`, `images/layered/Containerfile` → `resources/start.sh`) runs gunicorn with
  `--timeout=${GUNICORN_TIMEOUT:-120}`, and nginx with `PROXY_READ_TIMEOUT` defaulting to 120 (`compose.yaml`
  sets both `${…:-120}`). So **120 s** unless the host `.env` overrides it (not visible from the repo). Measured
  50 lines ≈ 5–15 s; a killed request is safe because every line commits alone.
- **Tests.** `test_bulk_unreconcile.py` (21): three lines one refused; the undone entry carries the one-line
  response; Matched + Confirm by hand; reason stamped and the bulk note on each comment (and absent on a one-line
  undo); no queued message on a refusal; a line changed after the plan / no longer Settled / gone is blocked at write
  time; an error on a line's second leg rolls back only that line; an error after the commit still reads undone; empty reason, >50, a non-Settled line, a plain
  Accountant refused, an Accountant Lead allowed, POST-only; vendor credit + CEO Hold equal a fresh recompute with
  one ledger entry per line; a whole Cashbook import lands Not-Matched with no pick; a vendor-refund line undone
  whole. Vitest `bulkUnreconcileView.test.ts` +5 (labels, result-box grouping / blocked reasons incl. left-out lines /
  titles).
- **Live walk (2026-09-25, local).** Cashbook import `OFI-26-00124`: all 14 Settled lines ticked (select-all after
  one tick), check step, reason, run → all 14 Not-Matched, expenses deleted, ticks cleared, table + summary
  refetched. Cashfree `OFI-26-00130`: 2 lines → result box "2 transfers unreconciled", both Matched + Confirm by
  hand. The spinner showed Close disabled and no X.


## #1321 (2026-09-25) — Bulk unreconcile 3: select-all follows the tick mode

- The behaviour itself shipped with #1319 (`tickMode.tickRules.selectAll` / `selectAllHint`); this slice pins it
  and fixes one hint. Nothing ticked → the top box ticks the open lines (unchanged for a plain Accountant); one
  Settled line ticked → it ticks every Settled line on the page; open lines ticked → open lines, as before.
- ⚠️ **The hint is now withheld in OPEN mode.** With open lines ticked every Settled box is greyed, so "tick one
  Settled line first" was a step the user could not take. It shows only with nothing ticked, only for the undo
  roles, only on *Matched / Settled – Outflow* and *Settled – Inflow*, and only when the page holds a Settled line.
- Tests: `tickMode.test.ts` — plain Accountant select-all in every mode/tab, the none → Settled → none walk,
  page order in Settled mode, `selectAll` under the tab gate.
- **Live walk (2026-09-25, local, Administrator, Matched / Settled – Outflow, 2 open + 48 Settled):** empty →
  select all ticked the 2 open lines (Settled greyed); one Settled ticked → select all ticked all 48 ("Unreconcile
  48"); cleared → select all ticked the 2 open lines again. Hint present on the two tabs, absent on *All* and
  *Not Matched – Outflow*, absent once an open line is ticked.
- **Plain-Accountant walk (same day, `Nirmaan Accountant Profile`):** Matched / Settled – Outflow — Settled lines
  have NO box, select all ticks the 2 open lines and unticks them, no hint. Not Matched – Outflow — select all ticks
  all 36, no hint. Settled – Inflow — no checkbox column at all (nothing tickable), as before #1319.

## 2026-10-15 — the create forms show the reference they save; Description starts empty; a Comment box

**What.** The decision dialog's create forms (Create Expense, Project Inflow, Non-Project Inflow,
Vendor Refunds) show as "Payment reference" the value the server WRITES. Create Expense gains an
optional Comment. Description starts empty on Create Expense and on Non-Project Inflow. **Nothing
about what any reference field stores changed** (owner: the full ICICI narration stays, #1259).

### ⚠️ The form reads `settlement_reference`, never `bank_reference_no` / `referenceValue`

The forms used to show the parser's short reference (`624419924169`) while the server saved the
whole narration: the screen and the record disagreed. `get_outflow_rows` and `get_batch_rows` now
ship `settlement_reference` computed by `settlement_reference_of_row` (the writers' own function,
so an ICICI row staged before #1259, whose column still holds the short value, also shows the
narration). The frontend reads it through `referenceToSave`, rendered by `PaymentReferenceField`. `referenceValue` is unchanged: it
is the table's Reference cell, and search, sort and the CSV export key on it.

### Description and Comment

- **Empty description → server default.** `settle._default_description` ("payee - narration") now
  also fills a blank `Non Project Inflow` description. ⚠️ It is applied AFTER `inflow_type_problem`,
  which reads the TYPED value: defaulting first would let generated text satisfy *Others*. The
  frontend helper `nonProjectInflowDescriptionSeed` is deleted.
- **Comment = typed + note.** `services/outflow_import/import_comment.py` (pure) composes
  `"<typed> · Imported from <batch>"`, or the note alone; the Cashbook job uses the same function.
  `comment` is a 140-char Data field, so `create_expense` refuses an over-long one BEFORE writing;
  the dialog caps typed text at `NEW_EXPENSE_COMMENT_MAX` = 100, joined to the server's text by
  `commentCapParity.test.ts` (reads `import_comment.py` and the batch autoname; shown RED at 112).

### Tests

`test_import_comment` (pure, 9), `test_review.TestTheRowCarriesTheReferenceItWillSave` (4, both
endpoints), `test_expenses.TestTheTypedComment` (4), `test_inflows.TestTheNonProjectInflowDefaultDescription`
(2); vitest `referenceToSave`, the empty seed, `commentCapParity`. Every new backend test was run RED first.

**Browser walk (2026-10-15, Administrator, :8080, throwaway ICICI import staged then deleted).** The
HTTP read carried the narration on all 200 live ICICI rows sampled. Create Expense (IMPS debit), Project
Inflow, Non-Project Inflow and Vendor Refunds (NEFT credit) each showed the full narration as Payment
reference; both Description boxes opened empty; the Comment box showed its "Imported from" hint.
⚠️ Not shown: wrapping at phone width — at 420px the WHOLE dialog overflows (pre-existing, not this
field), so the screenshot could not isolate it.

## 2026-10-15 — the false "Create anyway?" warnings: bank branch codes, and records other lines account for

**The defect.** Creating a Project Inflow from an ICICI credit asked *"Check before recording"* with the
match run's note: *"The bank received 1441114.00 MORE than the recorded total of 28886.00 … Already recorded
as received on Vendor Refund VRF-26-00004."* Replayed read-only over the 51 local ICICI credit lines: the
guard's 26 duplicate verdicts were all right (the line's own UTR, exact amount and date); its 7
needs-confirmation verdicts were ALL false. Every one hit through a token #1259 made possible -- a record
made from an ICICI line stores the whole narration, which ends in the payer's IFSC -- and every one named a
record another line had created (`created_by_import = 1`, a Settled leg on a different row). Two owner
rulings and a wording change, all in the SHARED verdict (match run, #1261 preview, row links and every
button change together), both directions:

1. **A bank branch code is never a token** (`contains_guard._BANK_BRANCH_CODE`, `^[A-Z]{4}0[A-Z0-9]{0,6}$`
   over the upper-cased token, so a cut-short `HDFC00000` matches too; mirrored in the
   `load_recorded_by_contains` SQL). Measured: removes all four codes behind the false hits
   (`HDFC0000240`, `HDFC0000001`, `HDFC00000`, `JAKA0ARAKHO`) and none of the 26 references behind
   genuine duplicates (`HDFCR5…`, `HDFCH0…`, `YESB…`, `S84610896`, `M3163210` -- the fifth character is
   never `0`). ⚠️ It also narrows `reference_is_inside`, so the typed-UTR guard (`reference_guard`) no
   longer refuses a UTR that is only a branch code. Account numbers still count (owner, Q9).
2. **A record other lines account for in full is never "recorded differently"** (rule 7 of the
   `contains_guard` docstring; `_fully_accounted`). Only on the AMOUNT-OFF branch of
   `pick_recorded_group`: hits whose claims from OTHER lines are a skip basis, or settled legs adding up to
   the record's amount (`amounts_match`, or past it), are dropped and the group re-picked from the rest;
   nothing left → `None`. `RecordClaim.amount` carries the leg's `target_amount` (`None` for a skip basis,
   which claims the whole record) from `load_record_claims`. ⚠️ A record other lines pay only IN PART stays
   (a salary run four lines in -- the next line may be more of it), as does every unclaimed record (the
   person-entered fan-in `PAYIN-00076-03`, the one real case this branch exists for). Slip candidates are
   never claimed, so they always stay. The agreeing-but-used branch (#1258 "Not skipped") is unchanged.
3. **The button speaks the moment of recording** (`status._record_anyway_prompt` → `RecordedMoneyVerdict.prompt`;
   `_guard_money_not_recorded(..., action=)` keyword-only and required, `RECORDED_ACTION_CREATE` /
   `RECORDED_ACTION_LINK`): *"Project Inflow PAYIN-00076-03 (₹4,21,606, 12-Sep-2026) has this credit's
   reference, but its amount is ₹1,40,000 more. If it already includes this money, a new inflow counts the
   money two times. Open it to check, or create anyway."*; the used case names the other bank line and its
   batch. The row's `outcome_note` is unchanged. No frontend change: the dialog renders the server text.

Not done: no patch -- open lines' stale notes are rewritten on the next match run; the 7 lines already
created with "Create anyway" were all separate money. The Cashfree/Cashbook exact guards are untouched
(the contains-guard is ICICI-only).

Tests (every new one shown RED on the old code first): `test_contains_guard.TestABankBranchCodeNeverHits`
(5), `TestAFullyAccountedRecordIsNotRecordedDifferently` (8; `test_an_amount_off_hit_reads_the_delta_note_…`
INVERTED to `…_on_a_record_another_line_skipped_on_is_no_hit`); `test_status.TestTheRecordAnywayPrompt` (9);
`test_review.TestOnlyARecordNoLineAccountsForIsRecordedDifferently` (4, a synthetic statement replaying the
four shapes) and the IFSC cases in `TestTheContainsQueryMirrorsThePureTokens`; `test_inflows.TestTheDuplicateGuards`
(3: the prompt text, a branch-code-only inflow, an inflow another line accounts for).


## Porter Statement — the fourth source (designed 2026-10-15; upload built at #1443, validation at #1444, review at #1446, create at #1445, re-uploads and Discard at #1447, placement signals at #1448, rectify at #1449, the rest NOT BUILT YET)

Decisions: **[ADR-0032](../../../docs/adr/0032-porter-statement-import.md)** (owner grilling, Q1–Q36).
Terms: `GLOSSARY.md` § *Porter deliveries*. The design below is the target; § *As built* at the end of
this section says which parts exist in code. Each later slice of spec #1442 moves its part there.

**What it is.** Porter's monthly CSV, one line per delivery order. Each completed order becomes ONE
`Project Expenses` / `Non Project Expenses` row at `Paid`. Like Cashbook, it creates and never settles, so
it joins `NEVER_MATCHED_SOURCES`. It closes the gap `bank_exclusions.platform_porter` opened on purpose:
that rule skips the wallet top-ups and stays unchanged.

**Owner-locked rulings** (each one breaks something silently if "tidied"):

1. **Expense `amount` = the Porter fare** (`invoice_order_fare`), NEVER fare + tax. Porter's GST is reverse
   charge. The tax lives on the Porter Order as reverse-charge GST.
2. **Two new doctypes, and the expense owns the link.** `Porter Invoice` is one per invoice link and holds
   the PDF, what Gemini read and the comparison. `Porter Order` is one per CRN and holds every statement
   order column. The expense points at its order through one `porter_order` Link. No marker fields on the
   expense doctypes.
3. **The validation gate is all or nothing, with NO override.**
   - **Only the Porter fare and the invoice date decide (#1559, spec #1554).** Failed: the fare is more
     than ₹1 off, or the PDF's invoice date is outside [first order date, last order date +
     `porter_verdict.INVOICE_DATE_SLACK_DAYS` (7)], the period being the batch's `period_from` /
     `period_to`. Error: the PDF was not downloaded or read, or the fare or the date was not read.
     Passed otherwise.
   - Invoice number, Porter GSTIN, customer GSTIN and tax (±₹1) differences, and unreadable values for
     them, are **warnings only**, stored on `Porter Invoice.validation_warnings`: the GST on a Porter Order
     comes from the statement whatever the PDF says.
   - Compared against the statement's **completed** orders only. A cancelled order is a skipped row and
     counts toward nothing.
   - Measured on the 2026-09 file: all 10 invoices pass. The tax rounding gap was at most ₹0.18.
4. **Steps:** Upload (sync) → Validate (background, 3 invoices at a time) → Review (editable) → Create
   (a button, then background).
   - **Validate:** each invoice goes Downloading → Reading → Comparing. Progress is committed per invoice
     and read by polling. A Failed or Error invoice can be retried: it is downloaded, read and judged
     again (#1562). There is still no override.
   - **Create:** order by order, Cashbook-style, so it can resume.
   - **What exists before Create:** only the batch, its rows, the Porter Invoices and their PDFs. A failed
     or abandoned import is Discarded, whole, by any module user: Accountant, Accountant Lead or Admin
     (#1557); refused for everyone once Create has created anything, and while a job of it runs.
   - **Re-uploads:** an uncreated import blocks a re-upload of its invoices.
5. **Identity is the invoice number.** Already-imported invoices are left out and counted (ADR-0031
   shape). An already-imported invoice now listing different orders BLOCKS the upload.
6. **The invoice PDF is stored ONCE**, as a `File` attached to its Porter Invoice. Its expenses share
   the URL. NEVER one `File` row per expense: `frappe_gcp_attachment.delete_from_cloud` deletes the
   stored object by key, with no check for other rows sharing it. There is no URL-to-File download
   helper in the repo yet; build it from `hod/binder._download` and `store_file`.
7. **Project placement uses no aliases and no Gemini.**
   - **Signals, in order:**
     - `project_match`, Won only.
     - Typo and initials tolerance.
     - Site-address match. It overrides a name only when most of a remark group's orders agree.
     - Earlier confirmed or rectified Porter Orders.
   - **How suggestions are shown:** weak ones are marked "Check". Orders with no remark are reviewed one
     by one. Since #1560 only the orders that need a person are listed, and a blank is no longer
     Non-Project: a person chooses **Not a project**, and Create is refused until every order is placed
     (see "As built — #1560").
   - **Measured on the 2026-09 file:** 144 of 158 placed.
   - ⚠️ Index **Won projects only**, as Cashbook's `_build_plan` does. Indexing every project makes the
     Tendering duplicate "EXL KOCHI" hide the Won "EXL Kochi".
8. **Corrections use Rectify, next to Unreconcile** (same lines, same roles).
   - **Moves:** Non-Project → project, project → project, project → Non-Project.
   - **How:** it REPLACES the expense and reverses the old match with a reason. It is never an in-place
     project edit, because `Outflow Row Match` is frozen after insert.
   - **Description:** rewritten for the new placement, unless someone has hand-edited it.
   - **On the expense screens**, the project field is locked on Porter expenses.
9. **Porter lines are EXCLUDED from `not_matched_totals`.** That keeps them out of *Total Unreconciled
   Outflow* and *Still open*, which must stay equal. They are not bank lines.
10. **What each expense gets:**
    - `type` = `Material Transportation Charges`, which gains the Non-Project flag as a fixture change.
    - `payment_date` = the date in `order_completion_time`.
    - `payment_ref` = the CRN.
    - `invoice_ref` / `invoice_date` from the invoice.
    - `payment_by` = `customer_name`, trimmed.
    - `vendor` left blank.
    - Description: "Porter Delivery raised by {customer_name} for {project_name}". On a Non-Project
      Expense it is just "Porter Delivery raised by {customer_name}".
11. **Import period** = the first to the last order completion date (the CSV declares no period). It
    gets its own *Porter* tab in Import History.
12. **The upload screen checks the CSV in the browser first, by the parser's own rules** (#1555).
    `porterPrecheck.checkPorterFile` reads the header and rows and counts orders, invoices, order dates
    and Cancelled Porter orders. It takes the required columns and the completed status from
    `porter.get_porter_statement_rules`, which returns `parser.PORTER_STATEMENT_COLUMNS` and
    `PORTER_ORDER_COMPLETED`. ⚠️ **Never copy the column list into the frontend.** The parser stays the
    authority: the upload re-reads the file, and its refusals still show.

**Every place the new source string must be added** (pinned together by test, like `ICICI Bank Statement`):
- `parser._ADAPTERS`
- the `Outflow Import Batch.source` Select
- `sources.NEVER_MATCHED_SOURCES` and the frontend `outflowImportStatus.ts` mirror
- `SOURCE_OPTIONS`
- `SOURCE_FLOWS`
- `ImportStatementDialog` (`SOURCES`, `SOURCE_SHAPE`, `SOURCE_REPORT`)
- `OutflowImportBatch.source`
- a new `Outflow Row Match.match_basis` value
- a new `skip_kind` for "Porter order cancelled"

### As built — #1443: upload a Porter Statement and see its invoices (2026-10-15)

**Where it lives.** Pure rules: `services/outflow_import/porter.py`. Endpoints:
`api/outflow_import/porter.py` — `upload_porter_statement` (POST, multipart `file`) and
`get_porter_status(batch)` (reads only; the upload returns the same shape). Both use
`require_outflow_access`. Later slices extend these two modules; nothing Porter-shaped lives elsewhere
except the source string and the guards listed below.

**The source string** `"Porter Statement"` is `sources.PORTER_STATEMENT_SOURCE`, and is in: `parser._ADAPTERS`,
the `Outflow Import Batch.source` Select, `NEVER_MATCHED_SOURCES` (+ `outflowImportStatus.ts`),
`TRANSFER_ID_REFERENCE_SOURCES` (the CRN is the settlement reference), the new `CREATE_GATED_SOURCES`,
`SOURCE_OPTIONS`, `OutflowImportBatch.source`, `importWizard.IMPORT_SOURCES` (the dialog's list, moved out
of `ImportStatementDialog`) and `SOURCE_FLOWS`, and the dialog's `SOURCE_SHAPE` / `SOURCE_REPORT`. Pinned by
`test_sources`, `test_upload.TestSourceVocabulary`, `outflowTableModel.test.ts`, `outflowUndoAccessParity.test.ts`
and `porterImport.test.ts`.

**Parsing.** A parser adapter like every source's, plus capability 7: a column map may name a field
`RawRow` has no slot for, kept in `RawRow.extra`. Porter maps all 22 of its columns that way (all
REQUIRED), and the generic fields: `crn` → `transfer_id`, `order_completion_time` → `added_on`,
`invoice_order_fare` → `amount` (Debit), `customer_name` → `added_by_raw`, `customer_remarks` → `remarks`,
`billing_entity` → `beneficiary_name`. ⚠️ `status_raw` is `SUCCESS` for a `completed` order (derivation,
as ICICI's) and verbatim (`cancelled`) otherwise, so every summary's success/failed split reads a cancelled
order as money that never moved. The statement's own word stays in `porter_line["order_status"]`.

**Refusals, all before `store_file`:** missing column, no rows (parser); a line with no invoice link, a
CRN twice, a completed order with no completion time, an invoice link whose lines disagree on invoice
number / Porter GSTIN / customer GSTIN / billing entity, one invoice number under two links
(`read_porter_statement`); the invoice-level repeat rules (`porter_repeats`, #1447 below).

**What upload saves.** The CSV (private File attached to the batch); the batch (`period_from/to` = first /
last completion date of the completed orders, `gross_amount` = their fare); one `Porter Invoice` per
invoice link, **named by its invoice number**, holding the statement's figures over completed orders
only, `validation_status` `Queued`; one `Outflow Import Row` per order, in file order:
- cancelled → `Skipped`, `skip_kind` **Porter order cancelled** (locked in `skip_origin.UNSKIP_LOCKED_KINDS`
  and its frontend mirror, checked before the Cashbook rule), `skip_origin` System;
- completed → `Pending match run`, `suggested_doctype` / `resolved_project` / `placement_reason` /
  `placement_strength` from the placement signals over **Won projects only, no aliases** (#1448, below;
  #1443 had the name matcher alone), `suggested_expense_type` = Material Transportation Charges on both
  ledgers, `match_basis` `porter statement`, `auto_matched` 1.
Every Porter row carries `porter_invoice` (Link) and `porter_line` (JSON: the 22 columns verbatim, read
only through `porter.statement_line`). Four new `Outflow Import Row` fields; see `CODING_STANDARDS.md`
§ Don't touch. Upload then enqueues validation (#1444, below).

**Its open lines are not bank lines.** `review._row_filters` leaves out every line of a
`CREATE_GATED_SOURCES` source that is neither `Settled` nor `Skipped`, so they are in no tab, no facet,
not in *Still open* and not in *Total Unreconciled Outflow* — one clause, every reader. A cancelled line
stays visible in the Skipped popup. Create / Settle / Allocate / Link refuse a Porter line in their
loaders (`expenses.guard_not_an_own_import_line`), Skip refuses it (`skip_origin.manual_skip_refusal`), all
with `porter.OWN_IMPORT_LINE_REFUSAL`, which points to the Porter import. The generic
`upload_outflow_statement` refuses the Porter source.

**The matcher is never called** by either Porter module: `test_porter_import.TestTheMatcherIsNeverCalled`
runs the Cashbook AST guard (`TestItNeverSettlesAnExistingRecord.forbidden_imports/forbidden_calls`) over them.

**Screen.** "Porter Statement (deliveries)" in the Import statement dialog; steps Upload → Check invoices →
Review projects → Create (`PORTER_STEPS`); one upload request (no preview), then `PorterImportSummary`
(orders · invoices · cancelled, period, fare, one row per invoice with its state). Done closes and
refreshes — it does not pin the table to the import, whose lines are not shown there. Import History gets a
Porter Statement tab through `SOURCE_OPTIONS`; the batch lists under its Statement month.

**Tests.** `services/outflow_import/test_porter.py` (pure: adapter, grouping and refusals, suggestion,
skip and unskip refusals), `api/outflow_import/test_porter_import.py` (bench, endpoint-driven, `store_file`
stubbed), `frontend/src/pages/outflow-import/porterImport.test.ts`. Fixture
`services/outflow_import/tests/fixtures/porter_sample.csv` is synthetic (4 invoices, 2 billing entities,
IGST and CGST/SGST cities, 1 cancelled order, a ₹0.01 tax rounding gap).

### As built — #1444: validate a Porter import against Porter's invoices (2026-10-15)

**Where it lives.** The job and the download helper: `api/outflow_import/porter_validation.py`
(`validate_porter_import(batch, actor)`, `validate_invoice`, `fetch_invoice_pdf`, `enqueue_validation`).
The endpoints stay in `api/outflow_import/porter.py`: `upload_porter_statement` now enqueues the job,
`retry_porter_invoice(invoice)` (POST) is new, `get_porter_status` reports the import's state and what was
read. The pure rules are in `services/outflow_import/porter.py`: `judge_invoice`, `import_state`,
`rupees`, the `INVOICE_*` / `IMPORT_*` constants, `InvoiceFigures` / `InvoiceRead` / `InvoiceVerdict`.

**The job.** Upload commits, then `frappe.enqueue(..., queue="long", job_id="porter-validate-<batch>",
deduplicate=True)`. The job takes every `Queued` Porter Invoice of the import and runs up to
`VALIDATION_CONCURRENCY` (3) at once in threads, **each thread on its own frappe connection**
(`frappe.init` + `connect`, as a second worker would; Gemini takes 30 s to minutes per invoice). Invoices
queued while it runs (a Retry) are picked up before it ends; each invoice is attempted once per run.
- **Claim first.** `_claim` reads the invoice `FOR UPDATE` and moves on only a `Queued` one, so the
  upload's job and a Retry's job may overlap without reading one invoice twice, and a re-run never
  touches a decided invoice. The claim also clears the `read_*` fields of an earlier attempt.
- **Each step commits** (`Downloading` → `Reading` → `Comparing` → `Passed` / `Failed` / `Error`), so the
  dialog's poll shows it. Raw `set_value` throughout: `Porter Invoice` has no `doc_events`, and nothing is
  derived from these fields except on read.
- **Download** (`fetch_invoice_pdf`, the seam tests fake): `https://` only, `stream=True` with a
  `MAX_INVOICE_PDF_BYTES` (10 MB) cap and a `(10, 60)` s timeout, and the bytes must start `%PDF-`.
  Refusals raise `InvoiceDownloadError`. The PDF is stored ONCE by `store_file(dt="Porter Invoice",
  dn=<invoice>, df="invoice_file", is_private=1)`, attached at insert (the storage key is derived from the
  attachment), and its URL written to `invoice_file`. Frappe's `File` parses a PDF on insert (a JavaScript
  check), so a canned test PDF must be a real one.
- **Read**: the shared `extract(content, "pdf", settings, doc_kind="invoice")` with the shared Document AI
  Settings model; the invoice-autofill pick keys (`INVOICE_NO_KEYS`, `NET_AMOUNT_KEYS` for the fare, the GST
  components through `derive_gst` for the total tax — the IGST / CGST+SGST split is irrelevant). Stored on
  the invoice as `read_*`. ⚠️ `read_fare` / `read_tax` are NOT NULL Currency columns, so a figure not read is
  stored 0; `porter.what_gemini_read`, the one reader, reads 0 back as "not read" (a Porter invoice always
  bills a fare and its GST) and returns None until the invoice has been read.
- **Compare** (`judge_invoice`, pure): invoice number; supplier GSTIN = Porter GSTIN; receiver GSTIN =
  customer GSTIN (spacing and case ignored); fare and tax each within `amounts.PORTER_INVOICE_TOLERANCE` = ₹1.00
  inclusive (₹1.00 passes, ₹1.01 fails). **Failed** names every figure that disagrees, invoice first:
  "Invoice 36SM… disagrees with the statement. Tax: invoice ₹31.66, statement ₹30.65." A figure Gemini did
  not read, with nothing disagreeing, is **Error** ("could not read the tax off the PDF. Retry it."): a
  read glitch decides nothing. A disagreement outweighs an unread figure.
- **Errors.** A download refusal, a stored PDF that cannot be read back, a Gemini failure (its
  `frappe.throw` is caught; the message log is cleared) or an exception of any kind rolls back and marks
  the invoice `Error` with a sentence naming the invoice and the step; the stored PDF is kept.

**Retry** (`retry_porter_invoice`, `require_outflow_access`): re-reads the invoice under its row lock,
refuses anything but `Error` (a `Failed` invoice: "…is final and cannot be retried or overridden"), sets
it `Queued` and enqueues the job with a per-invoice id (`porter-validate-<batch>-<invoice>`, so an upload
job still running cannot swallow it). The job then goes straight to Reading on the stored PDF: **a stored
PDF is never downloaded twice**. There is no other path that moves a `Failed` invoice: **no override.**

**The import's state is derived, never stored.** `import_state(statuses)`: `Validating` while any invoice
is Queued / Downloading / Reading / Comparing; `Validated` only when there are invoices and all Passed;
otherwise `Validation failed` (a Failed invoice is final, an Error one waits for its Retry).
`porter_records.porter_import_states(batches)` derives it in one query; **`porter_records.is_validated(batch)` is the gate
Review (#1446) and Create (#1445) ask.** `Outflow Import Batch.status` keeps its bank-line rollup;
`review.list_imports` replaces it with the derived state for a Porter batch, so Import History reads
Validating / Validated / Validation failed instead of "Partially Settled" (`importStatusTone`: Validated
emerald, Validation failed red). #1445 extended `import_state` with Creating / Created (below).

**Screen.** `get_porter_status` returns `state` and, per invoice, `can_retry`, `has_pdf`, `porter_gstin`,
`customer_gstin` and `read` (None until read). The dialog reads it through SWR by batch and polls every
`PORTER_STATUS_POLL_MS` (2 s) while `Validating` — no socket, following Cashbook. `PorterImportSummary`
shows the import's state with one sentence (`porterStateNote`), then one card per invoice: Downloading →
Reading → Comparing → outcome (`invoiceProgress`; an Error marks the step it broke in, read off what the
invoice holds — no PDF: download; PDF, nothing read: Gemini; read: the comparison), the message, Retry on
an Error only (`canRetryInvoice`), and the statement's figures beside what was read
(`invoiceFigureRows`; a differing read is highlighted, the verdict stays the server's). **Resume:** the
page holds the batch in the URL as `?porter=OFI-…` (`PORTER_URL_KEY`, written through `urlStateManager`
like the period and source params), so a reload reopens the dialog on it; closing clears it; clicking a
Porter import in Import History opens the dialog on it instead of pinning the table.

**Tests.** `services/outflow_import/test_porter.py` (pure: every mismatch kind, the ₹1 edges, unread vs
disagreeing, Indian grouping, `import_state`); `api/outflow_import/test_porter_validation.py` (bench: the
job called directly; fakes only Gemini — `GeminiExtractor._build_client`, replying by which PDF it was
handed — and `fetch_invoice_pdf`; the helper's own refusals against a canned HTTP response; 3-at-a-time
measured with a slowed download; the storage apps' `File.after_insert` uploads are stubbed so no test file
reaches a bucket); `frontend/src/pages/outflow-import/porterImport.test.ts` (states pinned to the doctype
and the server, progress, figures, Retry). `test_porter_import._upload` now records `frappe.enqueue`: the
Redis queue is shared with the main bench.

**Known limits.** An invoice whose worker is killed mid-step (RQ timeout, a container restart) stays in
that step, and the import reads `Validating` until it is discarded (#1447); there is no stale-claim sweep.

### As built — #1446: review and correct projects before Create (2026-10-15)

**Where it lives.** Endpoints: `api/outflow_import/porter_review.py` — `get_porter_review(batch)` (GET) and
`set_porter_placement(batch, rows, project)` (POST), both `require_outflow_access`. Pure: the group key
`porter.remark_group_key(remarks, city)` and `porter.REASON_REVIEW`. Screen logic:
`frontend/src/pages/outflow-import/porterReview.ts`; panel `components/PorterReviewPanel.tsx`.

**The gate.** Both endpoints refuse an import that is not Validated (`porter_records.is_validated`; "every invoice
has to pass its check against Porter's own PDF first"), so review is closed while invoices are checked and
for good once one Failed. ⚠️ `is_validated` asks the invoices only (#1445), so it stays true once Create has
started: what stops an edit then is the per-line rule below (a line no longer `Pending match run` is
refused). The screen offers the step on `state == "Validated"` (`porterReviewOffered`), and again on a
stopped *Creating* import with orders still to create (review fixes, below); the stepper moves to *Review
projects* through `ImportFlowState.validated`.

**What it shows.** Every completed order (cancelled ones are not placed), in file order, with `crn`,
`completed_on`, `fare`, `remarks`, `city`, `from_address`, `to_address` (from `porter_line` through
`statement_line`), `booked_by`, its placement (`ledger`, `project`, `project_name`, `reason`, `strength`),
`editable` (Create would still write it: `porter_state.CREATE_LINE_STATUSES`, review fixes) and `group_key`; plus the Won projects, the only ones offered.
- **Group key** (server, so #1448's group-majority rule uses the same one): city + remark, case-folded,
  punctuation and spacing collapsed; **blank when the remark is blank** — such an order is reviewed on its
  own, with its addresses and who booked it.
- **Order** (`reviewItems`, screen): *Check* first (a weak suggestion, or a group whose orders are placed
  differently), then items with no project found (they would become Non-Project), then the rest; within a
  tier, bigger groups, then the earlier order. `keepShownOrder` keeps an item where it was after an edit
  changes its tier, until the dialog is reopened.
- **Reason / strength** are shown as stored. `reasonLabel` names `name` and `review`; ⚠️ a reason it does
  not know is shown verbatim, never hidden (#1448 adds reasons; `porterReview.test.ts` reads every
  `REASON_*` in `porter.py` and fails until each has a label). Strength: plain when Strong, a *Check* badge
  when weak.

**Editing writes the plan Create reads.** `set_porter_placement` takes a group's line names (or one), reads
them `FOR UPDATE`, refuses a line of another import, a cancelled order or one no longer `Pending match run`
("already created … Move a created order with Rectify"), refuses a project that does not exist or is not
Won, then writes on every line `suggested_doctype` (Project Expenses with a project, Non Project Expenses
without), `resolved_project`, `suggested_expense_type` (Material Transportation Charges) — the fields the
Create job reads — and `placement_reason` `review` with no `placement_strength` (a person decided it), and
commits. Raw `set_value`: `Outflow Import Row` has no doc_events and the row status does not move. It
returns the review, which the panel puts in its SWR cache. Saved per choice: there is no Save button and a
reload shows the edit. Clearing the project (the clear button, or *No project (Non-Project expense)*) makes
the orders Non-Project.

**Screen.** Step 3 of the Porter dialog, below the import summary, whose invoice cards fold under one line
once Validated. One card per group (“remark” · city · N orders · fare, its placement and reason, a
searchable project select, the orders behind a disclosure) or per order without a remark (CRN, date, booked
by, fare, from → to).

**Tests.** `api/outflow_import/test_porter_review.py` (bench: the gate while Validating and after a Failed
invoice; what the review lists; a group assigned at once and read back; clearing; refusals; access);
`services/outflow_import/test_porter.py` (`remark_group_key`); `frontend/.../porterReview.test.ts`
(grouping, labels, ordering, keeping the shown order, the gate, the stepper, reason parity).
"Create honours review edits" is proved here by the lines holding the edit; the end-to-end check is
`test_porter_create.TestCreateHonoursTheReviewedPlan` (#1445).

### As built — #1445: create Porter expenses from a validated import (2026-10-15)

**Where it lives.** `api/outflow_import/porter_create.py`: the endpoint `create_porter_expenses(batch)`
(POST, `require_outflow_access`) and the job `create_porter_import(batch, actor)`. Pure, in
`services/outflow_import/porter.py`: `import_state(invoice_statuses, line_statuses)` (Creating / Created),
`CREATE_LINE_STATUSES`, `expense_description`, `porter_order_fields`. The writer is the shared
`settle.create_expense_from_row`, extended with keyword-only `invoice: ExpenseInvoice` (number, date, file
URL → `invoice_ref` / `invoice_date` / `invoice_attachment`) and `porter_order`.

**Schema** (see `CODING_STANDARDS.md` § Don't touch): the new `Porter Order` doctype (named by `crn`,
unique; links `porter_invoice` and `import_row`; `completed_at`, `vehicle_type`, `city`, `from_address` /
`to_address` / `waypoint_addresses`, `distance_km`, `travel_duration`, `waiting_time`, `booked_by` (+
`_mobile`, `_email`), `remark`, `order_status`, `fare`, `rcm_gst`; all read-only; System Manager, Accountant,
Accountant Lead, like `Porter Invoice`); one read-only, indexed `porter_order` Link on `Project Expenses` and
`Non Project Expenses`; `porter statement` added to `Outflow Row Match.match_basis`; `Material Transportation
Charges` carries `non_project: 1` in `fixtures/expense_type.json` (pinned by `test_fixture_completeness`).

**The gate.** The endpoint refuses unless `porter_records.is_validated(batch)` (every Porter Invoice Passed; the
refusal names the state: Validating / Validation failed), and refuses an import already Created. ⚠️
`is_validated` asks the INVOICES only, so it stays true while Creating: a re-run passes the same gate. The
job asks again before it writes, so a job enqueued any other way writes nothing on an unvalidated import.
It enqueues `create_porter_import` on `long`, `job_id = porter.create_job_id(batch)`
(`porter-create-<batch>`), `deduplicate=True`, and returns `porter_status(batch)`.

**Per line, one transaction, committed before the next** (Cashbook's `_write_one` shape): the line is
re-read `FOR UPDATE` and skipped unless its status is in `CREATE_LINE_STATUSES`; its Porter Order is
inserted from `porter_line` (through `statement_line` → `porter_order_fields`) or, if one exists for the
CRN, reused; the Expense via `create_expense_from_row(StagedRow(row), …)` with the line's
`suggested_doctype` / `resolved_project` **as the line holds them** (Review's edits, never re-planned),
`type` = Material Transportation Charges, description `expense_description(customer_name, project_name)`,
comment `import_comment(None, batch)`, `payment_by` = trimmed `customer_name` (Project side only),
`statement_file_url=None` (no `payment_attachment`: the CSV holds staff contact details), the invoice's
number / Gemini-read date / stored PDF URL, and `porter_order`; then a Settled `Outflow Row Match`
(`match_basis` `porter statement`, `settlement_origin` Suggestion accepted, `created_by_import` 1, plus
`target_project` / `target_vendor` from `target_snapshot`, frozen for Rectify's history); then the line →
`Settled` with `suggested_name`, `outcome_note`, `decided_at/by`, `confirm_by_hand` 0. A failing line rolls
back, is marked `Error` ("Could not create this expense. Run Create again."), and the run carries on.
Amount = `row.amount` = the Porter fare; the GST stays on the Porter Order as `rcm_gst`.

**Re-runs and Unreconcile (#1449).** `CREATE_LINE_STATUSES` = Pending match run, Error, Mismatched: a re-run
creates exactly the lines not yet created — a line a dead or failed run left behind, and a line
Unreconcile reopened (a Porter line never runs the matcher, so `Mismatched` means only that). A Settled line
is never written twice (row lock + status re-check). Unreconcile deletes only the Expense — the Expense owns
the link — so the re-run reuses the line's Porter Order: one Porter Order per CRN for good. Pinned by
`TestAnUnreconciledLineIsCreatedAgain` through the real `unreconcile_row`.

**No File row per expense.** ⚠️ The PDF URL is written to `invoice_attachment` by a raw `set_value` AFTER the
insert: Frappe's `"*"` on_update hook `file.utils.attach_files_to_document` otherwise inserts a `File` row
for any Attach value under `/files` or `/private/files` (a local-storage site; a cloud URL is
`/api/method/…` and skipped), one per expense, sharing the invoice's stored object. Nothing is derived from
`invoice_attachment`. A later ordinary save is kept from minting one too by
`integrations/controllers/expense_files` (review fixes, below).

**CEO-Hold.** The insert hook's check is de-duplicated per request per project (`trigger_check`) and the whole
job is one request, so only the first expense of a project would count. The job calls
`unreconcile_cleanup.resync_cashflow_hold(project)` once per project it wrote to, after the last line.

**State and progress** (derived, never stored). `import_state` over the invoices, then the lines (Skipped
aside): no line touched → Validated; every completed line Settled → **Created**; anything between (running,
a line in Error, a line reopened) → **Creating**. `porter_import_states` adds one `SELECT DISTINCT
import_batch, row_status` query, so Import History reads Creating / Created (`importStatusTone`: Created
muted like Completed, Creating amber). `get_porter_status` adds `to_create` (lines in
`CREATE_LINE_STATUSES`), `created`, `failed` and `create_running` (`frappe.utils.background_jobs.is_job_enqueued`
on the job id).

**Screen.** The Porter dialog's footer shows **Create N expenses** (or *Create the remaining N*) when
`canCreatePorter`: state Validated or Creating, something to create, the job not running. It posts, seeds
the status, and polls (`porterPolling`: Validating, or `create_running`). The summary shows
`createProgress` ("Creating… 4 of 11 created.", "10 of 11 created. 1 could not be created: press Create
again to retry it.", "All 11 expenses created, at Paid.") and the state note for Creating / Created. The
stepper reaches *Create* through `ImportFlowState.createStarted` (`porterCreateStarted`).

**Tests.** `api/outflow_import/test_porter_create.py` (bench: upload → validation job with Gemini and the
download faked → Create endpoint → job called directly; the gate; the full record set — one Porter Order and
one Expense per completed order, none for the cancelled one, every expense field, shared PDF and no new
File row, Settled matches with the Porter basis; review edits through `set_porter_placement`; an interrupted
run resumed without duplicates; an unreconciled line re-created on the same Porter Order; the cashflow gap
and its hold after the run); `services/outflow_import/test_porter.py` (Creating / Created, description,
Porter Order fields); `api/expense_requests/test_fixture_completeness.py` (both flags, file and DB);
`frontend/.../porterImport.test.ts` (Create offer, label, polling, progress, stepper), `outflowTableModel.test.ts`
(tones). The AST guard in `test_porter_import` covers `porter_create` too.

**Known limits / left for later.** A Porter Expense's invoice PDF is a private File attached to its Porter
Invoice, which only Admin, Accountant and Accountant Lead can read: other roles who can open the expense get
403 on the raw URL (story 53). Since #1450 the expense screens open it through
`porter_expense.porter_invoice_pdf`, keyed on the expense's own read permission (`expenses.md` § Porter
expenses). Since the review fixes an `Error` line can be re-placed in Review before a re-run.

### As built — #1448: project suggestions from typos, initials, site addresses and earlier imports (2026-10-15)

**Where it lives.** Pure: `services/outflow_import/porter_placement.py` — `build_placement_master(projects,
sites, earlier)` and `place_orders(orders, master)`, the signals `typo_project`, `initials_project`,
`address_project` (and the history in the master), the inputs `OrderFacts`, `SiteAddress`, `EarlierPlacement`,
the output `Placement` (moved here from `porter.py`; `porter.suggest_placement` is gone). The vocabulary stays
in `porter.py`: `REASON_NAME`, `REASON_TYPO`, `REASON_INITIALS`, `REASON_ADDRESS`, `REASON_CONFLICT`,
`REASON_HISTORY`, `REASON_REVIEW`, `STRENGTH_STRONG` / `STRENGTH_CHECK`. The upload
(`api/outflow_import/porter._placement_master`) reads the master and the history ONCE, then places every
completed order of the file in one call (an order's suggestion depends on its remark group). **No alias table
and no AI call** (pinned: `TestPurity` and the AST guard in `test_porter_import`).

**The signals.** Each is counted over the Won master as it stands — nothing to maintain, a new project takes
part at once (`_sole_owners`: a key claimed by two projects means neither).
1. **Name** — `project_match` (whole name, else one word unique to a project). Ambiguous here STOPS 2–3.
2. **Typo** — a remark word exactly one edit (change, add or drop a letter) from a keyword unique to one
   project and **5+ letters as written** (`TYPO_MIN_WORD_LENGTH`; "telus" counts though it compares as
   "telu"). A remark word that is a word of any project name, or a generic word, is never a typo.
3. **Initials** — two or more single letters in a row ("v r mall", "e y", "e.y") read as one word, matched
   to a word of one project's name ("vr") or to one project's initials, noise words aside ("ey" of Ernst &
   Young). Letters typed together ("ey") are NOT read: too many short words are someone's initials.
4. **Site address** — `Projects.project_address` → `Address` (`address_line1`, `address_line2`, `pincode`;
   `city` / `state` / `country` only as words to ignore). Evidence at one address end (from or to) = words of
   one site's address lines that no other site has (city/state/country words of every site, the order's own
   city and generic words excluded) plus that site's pincode if no other site has it. **Two pieces of
   evidence** name a site; the two ends naming two projects name neither.
5. **Earlier imports** — see below. Read FIRST, though listed last: it is a person's decision, and the name
   matcher would otherwise repeat a corrected mistake every month (story 30).

**Combination** (`place_orders`), per remark group (`remark_group_key`; an order with no remark is its own):
name = 5, else 1–3 on the remark; each order's address vote; the group majority = the one project voted by
≥ max(2, ceil(n/2)) orders.
- the name gives a project, and a majority votes ANOTHER project → **no suggestion**, reason `conflict`,
  Check (Non-Project until a person places it);
- else the name's project: **Strong** when an address agrees (the order's own vote or the majority; reason
  `<name reason>+address`, e.g. `name+address`), else **Check** for a loose reading (one unique word, typo,
  initials), else Strong (whole name, history);
- history kept the remark Non-Project → Non-Project, reason `history`, Strong (a majority for a project →
  `conflict`);
- no name → the order's own address vote (reason `address`, Check), else blank (Non-Project, no reason).
A single noisy address never moves a name: only a group majority can, and only to "decide it yourself".

**Signal 5 reads exactly this** (for #1449 to check against): every `Porter Order`'s `remark` and `city`,
joined to the LIVE Expense that links to it — `Project Expenses.porter_order` → its `projects`, or
`Non Project Expenses.porter_order` → Non-Project — keyed by `remark_group_key(remark, city)`. Per key, the
placement held by MORE than half of those orders wins; an even split says nothing; a project no longer Won is
not counted. Every created order counts (Create after review = confirmed). A Rectify that replaces the Expense
(same Porter Order) is therefore read as the new placement with no code of its own; an Unreconcile deletes the
Expense, and the order drops out (pinned: `test_porter_create.TestTheNextImportRemembersThePlacement`). ⚠️ So
from the second month most orders read `history`, Strong — including a Check suggestion that was created
without being corrected.

**Screen.** `porterReview.ts` `reasonLabel` names every reason ("Project name misspelt in the remark",
"Project initials in the remark", "Its site address", "Kept so in an earlier Porter import", "Name and most
addresses point to different projects") and a joined one part by part ("Project name in the remark, and its
site address"); an unknown part is still shown as it is. A `conflict` line is Check, so it is listed first.

**Tests.** `services/outflow_import/test_porter_placement.py` (pure, every signal and the combination; the
table `TestTheSeptemberRemarkGroups` over a synthetic master mirroring the 2026-09 measured cases — telus
name+address, cignus typo, v r mall / e y initials, a conflict, an ambiguous name falling back to address,
no-remark orders, history kept Non-Project — and the two known misplacements, "cheque to xinergy
innovation" → Schneider Innovation and "exl and qburst project" → QBurst, both reason `name`, Check);
`api/outflow_import/test_porter_import.py` (`TestAnOrderIsPlacedByItsProjectsSiteAddress`: the Address join
at upload); `test_porter_create.py` (`TestTheNextImportRemembersThePlacement`: review → Create → next upload;
Unreconcile forgets); `frontend/.../porterReview.test.ts` (labels; every `REASON_*` parity).

### As built — #1447: re-uploads and Discard (2026-10-15)

**Where it lives.** Pure: `services/outflow_import/porter_repeats.py` (`leave_out_repeats`, `HeldInvoice`,
`RepeatJudgement`, `PorterRepeatRefusal`; kept out of `porter.py` so the parallel slices do not collide).
Upload: `api/outflow_import/porter.py` `_leave_out_repeats` / `_held_invoices`, and `created_imports(batches)`
/ `created_anything(batch)`. Discard: `api/outflow_import/porter_discard.py` `discard_porter_import(batch)`
(POST). The File delete: `services/stored_files.delete_files(filters)` (generalised out of
`api/tds/submit.delete_row_datasheet`, which now calls it).

**"Created" is per IMPORT** (`created_imports`): any `Outflow Row Match` of the batch (Settled, or Reversed by
Unreconcile / Rectify) or any `Porter Order` of its invoices. Both outlive every correction, so an import
that has created once stays created: past Discard, and its invoices left out of every later upload. An
import between (Creating, a line in Error) is created too — its own Create re-run finishes it.

**Repeat rules, at invoice level, in `upload_porter_statement` BEFORE `store_file`.** The invoice number is
the Porter Invoice's name, so a number is held by at most one import. Per invoice of the file:
- held by a created import, **same CRN set** (cancelled orders included) → left out: no line, no Porter
  Invoice, never downloaded or read again; its lines counted in the batch's `repeats_not_saved` (written once
  at staging, shown in Import History as "N already imported, not saved" and in the Porter summary). The
  batch's period and fare are the kept invoices' alone.
- held by a created import, **different CRNs** → refused: "Invoice X was already created in OFI-…, and this
  file lists different orders on it (not in that import: CRN…; missing from this file: CRN…). Porter may
  have re-issued it: check it with Porter."
- held by an import that created nothing → refused: "Already uploaded in OFI-…: open it or discard it
  (invoice X)." — one sentence per holding import.
- every invoice left out → refused: "Not imported. All N invoices in '<file>' were already created in
  OFI-…. Nothing in this file is new, so nothing was saved."
Every blocking invoice is named in one refusal (re-issued first). Title "Already imported".

**Discard.** Who may: every module user, `require_outflow_access` (Accountant, Accountant Lead, Admin;
widened from Admin/Accountant Lead at #1557, spec #1554 stories 23-25, so a failed check is no dead end
for an Accountant). Nothing settled exists before Create, so it is not an undo action. Whole import only:
there is no per-invoice or per-line discard. Locks the batch row, then every line `FOR UPDATE` (a Create line in flight
commits first), then refuses: not a Porter import; `created_anything` ("… Correct its lines with Rectify
or Unreconcile instead."); any job of the import queued or running — `porter.create_job_id`,
`porter_validation.validation_job_id(batch)` and the per-invoice Retry ids (`validation_job_id(batch,
invoice)`, now the one source of both ids), read with `is_job_enqueued` (RQ status queued or started).
Discard is the way out of the #1444 gap (an import stuck Validating), with one wait: a job whose worker
died still reads *started* until RQ's registry cleanup fails it (at most the job's 1-hour timeout), and a
job queued with no worker running stays queued; the refusal says to wait. Deletes, raw (no `doc_events` on any
of them; `frappe.delete_doc` would trash attached Files through the document layer): the lines, the Porter
Invoices and the batch, with their `Version` and `Comment` rows; then, LAST, every File attached to its
Porter Invoices and to the batch (the CSV) through `delete_files`, which removes only the record when
another File shares the `content_hash`. Then commits. The statement can be uploaded again at once.

**Status.** `porter_status` adds `repeats_not_saved` and `discardable` (= not `created_anything`; who may
discard is the screen's question).

**Screen.** `PorterDiscardButton` in the Porter dialog's footer (left), shown when
`porterDiscard.canDiscardPorter`: `discardable` and the Create job not running (no role check; #1557) — in
Validating too. Its label is "Discard this import". It confirms with `discardConfirmation` ("Discard OFI-…? This removes the whole import: its 12
orders, its 4 Porter invoices and their PDFs. …"), posts, then closes the dialog like Done. `PorterImportSummary` shows
`repeatsLeftOutNote` ("9 orders on invoices already created were left out: they are not saved again.").
A refused upload shows the server's sentence in the dialog's error box; "open it" means Import History →
Porter Statement tab.

**Tests.** `services/outflow_import/test_porter_repeats.py` (unit: each rule, the kept statement's totals,
one refusal naming every block); `api/outflow_import/test_porter_reupload.py` (bench: created import →
left out + counted + not read again, re-issued invoice blocked, nothing new refused; uncreated import
blocked; Discard removes exactly its records and Files, keeps bytes another File shares, refused once
created (an Accountant too, with the same message) / while a job of it runs (Accountant too) / for a
user outside the module, allowed for an Accountant and an Accountant Lead, works on an import stuck Validating, and
the same statement uploads again); `frontend/.../porterDiscard.test.ts`.

### As built — #1449: Rectify (and Unreconcile) a Porter expense (2026-10-15)

**Where it lives.** `api/outflow_import/porter_rectify.py`: `get_porter_rectify_plan(rows)` (GET, reads only)
and `rectify_porter_rows(rows, project, reason)` (POST). Both use `require_outflow_undo_access` (Admin,
Accountant Lead). Pure, in `services/outflow_import/porter.py`: `booked_by(statement)` (Create uses it too),
`rectified_description`, `description_hand_edited`. `porter_records` (since the review fixes; `porter_review` before) exports `won_projects()` and
`refuse_unless_won(project)`, shared by Review and Rectify.

**One endpoint for one line and for ticked lines.** `rows` is a JSON list (at most `RECTIFY_LIMIT` = the bulk
Unreconcile cap, 50); every line goes to the ONE placement chosen (`project` blank = Non-Project). Refused
outright, writing nothing: no reason, no lines / too many, a project that does not exist or is not Won.
Per line it returns `{row, rectified: True, from, to, description_kept}` or `{row, rectified: False,
reason}`: a refused line never stops the others and pops no message (the bulk Unreconcile shape). Line
refusals: not a Porter line, not Settled, not exactly one live leg that the import created on an expense
("Unreconcile it instead"), already on that project / already Non-Project.

**Per line, one savepoint, committed before the next** (lock order row → leg → expense, Unreconcile's):
1. the Settled leg → Reversed with the reason (`unreconcile.stamp_reversed`) — FIRST, or the bank-links rule
   refuses the delete;
2. the replacement through `create_expense_from_row`, built FROM THE OLD EXPENSE (`_ExpenseAsRow`: amount,
   `payment_date`, `payment_ref`) plus its `type`, `comment`, `invoice_ref` / `invoice_date` /
   `invoice_attachment` (`ExpenseInvoice`), `porter_order`, and `payment_by` (kept; on a move from
   Non-Project, the booked-by name), `vendor` kept on Project → Project;
3. any attachment a person added moves with it: `payment_attachment` copied raw after the insert, and every
   `File` row attached to the old expense re-pointed raw to the new one — otherwise `delete_doc` would trash
   it and the storage app would delete the stored object;
4. the old expense deleted through `unreconcile_created.delete_created` (series counter kept);
5. a new Settled match: `match_basis` `porter statement`, `created_by_import` 1, `settlement_origin`
   Suggestion overridden, `target_project` snapshot;
6. the line follows: `suggested_doctype`, `resolved_project`, `suggested_name`, `outcome_note` "Moved to
   …" (the screen's word for Rectify; #1554 review), `decided_at/by`, `settlement_origin`; status stays Settled (no rollup). So a later Unreconcile + Create
   re-creates it where it was rectified to. A comment on the line: "Rectified by <user>: <reason> (<old> on A
   -> <new> on B)";
7. `resync_cashflow_hold` for BOTH projects (the insert / delete hooks' check is de-duplicated per request).
A failure anywhere rolls the whole line back to its savepoint: old expense, Settled match and line untouched.

**Description rule.** Rewritten (`expense_description(booked_by, new project name)`) only when the stored text
is still exactly what Create generated for the old placement (whitespace aside) or blank; anything else is a
hand edit and is kept word for word. No Version history is read. A project renamed since Create makes the
stored text differ, so it is kept (safe direction).

**Always allowed.** No "edited since" refusal: a Paid expense's money, date and reference cannot change in
the app, and the one editable thing Rectify rewrites (the description) follows the rule above.

**The Porter Order never changes**, and the replacement links the same one, so the earlier-imports placement
signal (#1448: the live expense behind a Porter Order) reads the rectified project from then on.

**Unreconcile on a Porter line** needed no code: it deletes the created expense (unless edited since, the
Cashbook rule), keeps the Porter Order (the expense owns the link), and reopens the line `Mismatched`, which
Create re-creates (#1445).

**Screen.** `porterRectify.ts` (pure, `porterRectify.test.ts`): `rectifyAffordance` (Settled + Porter
Statement + undo roles), `rectifyButtonState` ("Rectify N" beside "Unreconcile N" in the Settled toolbar,
shown once a Porter line is ticked, off while a non-Porter line or an off-page line is ticked),
`placementText`, `linesToMove` / `staysNote` (refused or already there), `rectifyOutcome`. The Outcome cell
shows **Rectify** beside **Unreconcile** on a Settled Porter line (`OutflowRowsTable` `onRectify`, passed only
for `canUndo`). `components/RectifyDialog.tsx`: each line's current placement, a hand-edited-description
note, a Won-project picker (with "No project"), a required reason, then the result box. ⚠️ Its picker's menu
is portaled to `body` with `pointerEvents: "auto"`: a modal dialog sets `pointer-events: none` on the body,
and without it a click picked the wrong project on the walk.

**Tests.** `api/outflow_import/test_porter_rectify.py` (bench: the three moves, every kept field, reversed +
new match, the line, the description rule, refusals and roles, atomicity, both projects' CEO-Hold reasons,
ticked lines with a refused one, the plan, Unreconcile on a Porter line, an added attachment that moves and is
never cloud-deleted, the live expense behind the Porter Order); `services/outflow_import/test_porter.py`
(description rule); the Porter AST guard in `test_porter_import` covers `porter_rectify`.

**Since #1754 (spec #1753): the steps above are a source-neutral core.** `porter_rectify.plan_rectify(source, rows)` and `rectify_rows(source, rows, project, reason)` run them for any `rectify_sources.RectifySource`; Porter's endpoints are the core with `PORTER`, contract and wording unchanged. The core refuses per line in the source's own words (`RectifyWording`); a line of another source is refused with `not_this_source`. The core stays in `porter_rectify.py` because spec #1753 makes this module the one Move. Pinned by `test_rectify_core` (a made-up second source).

### As built — the spec/1442 review fixes (2026-10-15)

**Module map after the split** (no re-exports; every caller imports the owner):
- `services/outflow_import/porter.py` — the statement: `read_porter_statement`, `statement_line`, `REASON_*`
  / `STRENGTH_*`, `remark_group_key`, `EXPENSE_TYPE`, `MATCH_BASIS`, `OWN_IMPORT_LINE_REFUSAL`.
  `porter_state.py` — `INVOICE_*`, `IMPORT_*`, `CREATE_LINE_STATUSES`, `import_state`. `porter_verdict.py` —
  `judge_invoice` and its dataclasses (figures printed by `amounts.rupees(…, paise=True)`, the one rupee
  formatter). `porter_wording.py` — `expense_description`, `booked_by`, `rectified_description`,
  `description_hand_edited`, `porter_order_fields`. The frontend parity tests read `REASON_*` from
  `porter.py` and the import states from `porter_state.py`.
- `api/outflow_import/porter_records.py` — the import doctypes (`BATCH_DOCTYPE`, `ROW_DOCTYPE`, `SOURCE`),
  `WON`, `won_projects`, `won_refusal`, `refuse_unless_won`, `refuse_unless_porter_import(batch,
  for_update=)`, `line_names`, `porter_import_states`, `is_validated`, `create_job_id`, `created_imports`,
  `created_anything`. `porter_upload.py` — the upload's steps (`read_upload`, `read_statement`,
  `leave_out_porter_repeats`, `held_invoices`, `placement_master`, `stage`). `porter.py` keeps the three
  endpoints (`upload_porter_statement`, `retry_porter_invoice`, `get_porter_status`) and `porter_status`.
  Create and Rectify write their match through `porter_matches.record_porter_match`. The two Porter
  doctype constants live in `services/outflow_import/porter.py`; the PDF reads (`invoice_pdf_url`,
  `is_invoice_pdf`) in `services/outflow_import/porter_pdf.py`.
- The cancelled-order sentence is `status.SKIP_REASON_PORTER_CANCELLED`, in `SYSTEM_SKIP_SENTENCES` and the
  skip-kind back-fill.

**The shared invoice PDF (story 52).** No expense ever owns a `File` for a Porter Invoice's PDF:
`integrations/controllers/expense_files.refuse_invoice_pdf_copy` (`File` `before_insert`) refuses the copy
Frappe's attach hook tries on every save of a local-path Attach value; that hook swallows the refusal and
logs "Error Attaching File", and the save goes through. Every expense delete (list page, Unreconcile's
`delete_created`, Rectify) runs the expense's own Files through `stored_files.delete_files`
(`expense_files.delete_attached_files`, `after_delete` on both expense doctypes, so after Frappe's link
checks and before its `remove_all`). Rectify's `_move_attachments` never carries a File whose URL is the
invoice PDF (`porter_pdf.invoice_pdf_url`). Pinned by `test_porter_rectify`
`TestTheSharedInvoicePdfSurvivesEveryCorrection`.

**Behaviour changes.**
- Paid by: a blank booked-by name leaves Paid by blank (`create_expense_from_row(…,
  blank_payment_by_is_actor=False)` from Create and Rectify), never the importer (story 47).
- Create re-checks every Project line's project with `won_refusal`; a project no longer Won stops that line
  in Error with "<name> (<id>) is <status>, not Won. Choose a Won project for this order, then try again."
  (worded for the result's "Choose project" fix since #1561). Nothing moves it to Non-Project.
- Review accepts every line in `CREATE_LINE_STATUSES` (waiting, Error, reopened `Mismatched`), still refusing
  Settled and cancelled ones. The screen offers Review again on a *Creating* import that is not running and
  has `to_create > 0`; a group's choice places only its still-editable orders (`ReviewItem.toPlace`).
- Upload takes `.csv` only, server (`porter_upload.read_upload`) and picker (`importWizard.acceptedExtensions`;
  the export path is `importWizard.sourceExportPath`).
- The expense lists, both edit dialogs and the approval detail open a Porter Expense's invoice through
  `porter_expense.porter_invoice_pdf` (`utils/porterExpense.invoiceAttachmentUrl`), so a reader without
  Porter Invoice access gets the PDF, not a 403 (story 53).
- Choosing a Porter import from the Import selector or Import History opens its Porter dialog
  (`porterImport.isPorterImport`), never the pinned table.
- Review and Rectify share one project picker, `components/PorterProjectSelect.tsx`: its menu is portaled to
  `body` with `menuPosition="fixed"`, and `FuzzySearchSelect`'s shared theme (`getSelectStyles`) gives the
  portal `zIndex` 9999 and `pointerEvents: "auto"` (no styles of its own). Walked on both: the option clicked
  is the project saved.

### As built — #1556: the progress bar (spec #1554, 2026-10-25)

- **One summary, one reader.** `porter_records.porter_progress(batches)` (grouped queries over the pure
  `porter_state.import_progress`) is `progress` on `get_porter_status` and on each Porter row of
  `review.list_imports`; the dialog's bar and Import History's chips read only it. Phases: `upload` (orders,
  invoices, cancelled), `check` (invoices, passed, in_progress, to_retry = Error, not_matching = Failed,
  seconds_left), `projects` (orders, placed_automatically, placed_by_person, needs_person), `create` (orders,
  created, waiting, failed, reopened, running). Each phase is a flat dict: later tickets ADD keys, never reshape.
- **Placement kinds** (`porter_state.placement_kinds`): `review` reason = by a person; Strong = automatic;
  anything else (Check, or no placement) = needs a person. #1560 widens needs-a-person to remark groups in
  doubt (below).
- **`seconds_left`** is a rough estimate: in-progress invoices ÷ `VALIDATION_CONCURRENCY` ×
  `CHECK_SECONDS_PER_INVOICE` (60 s), None once nothing is in progress.
- ⚠️ **"Creating" only while a Create job is queued or running** (`create.running`). The stored-state word
  `state` still reads Creating for a partly created import (the gates use it); the bar
  (`porterProgress.progressPhases`) shows such an import's Create phase as needing a person, and the state
  badge in the dialog and Import History shows `porterProgress.shownPorterState` ("Needs you").
- The review panel's `onPlaced` re-reads the status, so a placement moves the Choose-projects count at once.
- The bar replaces `WizardSteps` for Porter only; `importSteps`/`currentStepIndex` still decide the body.

### As built — #1559: only the fare and the date can fail an invoice (spec #1554, 2026-10-25)

- **The verdict** (`services/outflow_import/porter_verdict.judge_invoice`, pure) takes `InvoiceFigures`, now
  with `first_order_date` / `last_order_date`, and returns `InvoiceVerdict(status, message, warnings)`. It
  needs no download, so an invoice can be judged again from its stored `read_*` fields (#1562). A None
  period leaves the date unchecked. `invoice_date_window` is the one place the window is computed.
- **Warnings** (`InvoiceWarning(figure, statement, read)`, `read` None = not read) are stored by the job's
  final `_move` on `Porter Invoice.validation_warnings` (JSON, `{"warnings": [...]}`, NULL when none;
  `stored_warnings` / `warnings_from_stored`). Every other move clears them. `get_porter_status` returns
  them per invoice as `warnings`, plus `invoice_date_window` {from, to}, so the screen marks a failing date
  without a copy of the 7 days.
- **Progress:** `check.passed_with_warnings` = Passed invoices whose `validation_warnings IS NOT NULL`.
- `porter_validation._read_invoice` now turns the read date into a `date` (`normalize_date` answers a string).
- **Screen** (`porterImport.ts`, `PorterImportSummary.tsx`): badges "Couldn't read the PDF" (Error, amber) /
  "Doesn't match" (Failed, red) / "Passed"; a red banner per Failed invoice naming the fare or date (statement
  vs PDF) and the next step; a Fare / Invoice date table on Failed and read Error cards, the failing row
  highlighted; one grey "GST taken from the statement. …" line on a Passed card with warnings; plain Passed
  cards folded under "N more invoices passed". Retry is still Error-only until #1562.

### As built — #1562: retry a Failed invoice, re-judge old ones (spec #1554, 2026-10-25)

- **Retry takes Failed and Error** (`porter_state.INVOICE_RETRYABLE`; `retry_porter_invoice`,
  `can_retry`). It queues the invoice (warnings cleared), so the import is Validating and the bar counts
  it in progress until the job decides it. A fare or date that still disagrees stays Failed.
- ⚠️ **Every attempt downloads the PDF** (`porter_validation._download_pdf`), a retry included: the new
  copy replaces the stored one (same bytes = the same File; a different one deletes the old through
  `stored_files.delete_files`, after the commit). Safe because a Failed or Error invoice blocks Create,
  so no Expense shares its URL yet. If the link no longer serves the PDF, the copy kept is read, so an
  expired link never strands an invoice downloaded once.
- **Patch `v3_0.rejudge_failed_porter_invoices`** re-judges every Failed invoice from its stored reading
  (`porter_validation.rejudge_from_stored`: 0 in `read_fare`/`read_tax` = not read), no download. Imports
  in `porter_records.created_imports` are skipped. Raw `_move`, no recount: `Porter Invoice` has no
  `doc_events` and the import state is derived on read. A never-read date becomes Error (retryable).
- **Screen:** the card button reads "Read the PDF again" on Failed and "Try again" on Error
  (`porterImport.retryLabel`, replacing `canRetryInvoice`).

### As built — #1560: Choose projects lists only the orders that need a person (spec #1554, 2026-10-25)

- ⚠️ **ONE needs-a-person rule: `porter_state.placement_kinds`** (pure), read through
  `porter_records.porter_placements(batches)` (one query). Review's filter (each line of `get_porter_review`
  carries its `placement` kind: `placed_automatically` / `placed_by_person` / `needs_person`), Create's refusal (`orders_needing_a_person`) and the progress bar's
  `projects.needs_person` all come from it; never write a second copy (the screen reads `placement` through
  `porterReview.needsPerson` / `placedByPerson`; it never re-derives "chosen by a person" from `reason`). An open order (Create would still write it) needs a person when no person chose it
  and it is not Strong, or its remark group is in doubt: any open order of the group is Check or unplaced,
  or the group's open orders go to different destinations. Strong placements, Strong Non-Project from
  history included, need no one. A created order never needs a person and casts no doubt on its group.
- **Not a project** (GLOSSARY) is `set_porter_placement` with a blank project: reason `review`, no project,
  Non-Project ledger. The screen offers it as its own button; the project picker lists Won projects only.
- ⚠️ **Create is refused while any order needs a person** ("N orders still need a project. …"). This
  replaces "a blank becomes Non-Project at Create": upload still stages an unplaced order on the
  Non-Project ledger, but no such order reaches Create unless a person chose it. Old imports already
  Validated with Check or unplaced orders now need those orders chosen before Create.
- **Screen.** `PorterReviewPanel` lists `porterReview.choiceItems` (groups with an order that needs a person,
  plus groups a person already chose and can still change); heading and note from `choiceSummary` ("N orders
  need a project" / "M orders were placed automatically. …", or "All N orders placed automatically."). The
  footer on a Validated import reads "Save and close" and `nextConfirmLabel` ("Next: confirm (N left)"),
  N = `progress.projects.needs_person`, disabled until 0; Next opens Confirm & create (#1564).
  A Creating import (re-run after Error / Unreconcile) keeps the old Create button.
- Tests: `services/outflow_import/test_porter.TestWhichOrdersNeedAPerson` (pure), DB
  `test_porter_review.TestWhichOrdersNeedAPerson`, `test_porter_create.TestCreateWaitsForEveryOrderThatNeedsAPerson`;
  `PorterCreateCase._press_create` confirms every order that needs a person first (`confirm_first=False` to
  test the refusal). Vitest: `porterReview.test.ts`.

### As built — #1563: faster project picking (spec #1554, 2026-10-25)

- **Per-order choice.** `set_porter_placement` already takes any set of line names, so one order inside a
  remark group is placed on its own with `rows` = that one name (no second endpoint). Splitting a group
  makes it "placed differently", so its other open orders need a person until each is chosen
  (`placement_kinds`). The screen's "Choose per order" (groups of 2+) gives each order its own control.
- **Two likely projects.** `porter_placement.Placement.likely`: every project the signals named for the
  remark group, the remark's (or history's) project first, then the address votes, most voted first.
  ⚠️ Never stored: `get_porter_review` re-runs `place_orders` over the CURRENT master
  (`porter_upload.placement_master`) on the whole remark group of each order that needs a person, and
  returns it as `likely_projects` (empty otherwise; no master read when nobody is needed). The screen
  (`porterReview.likelyChoices`) shows one-click buttons only when exactly two are named and both still
  Won, plus "Other…" for the picker.
- **Badges** (`porterReview.listedBecause`), first that applies: a `conflict` reason → "Name and address
  disagree"; a mixed group → "Orders placed differently"; no reason on any undecided order → "No match";
  an `address` reason → "Only the address matched"; else "Loose name match". No bare "Check".
- Note under the list: "Only Won projects can take expenses. If a project is missing, check its status."
- Tests: pure `test_porter_placement.TestTheLikelyProjects`; DB `test_porter_review.TestChoosingPerOrder`,
  `TestTheLikelyProjects`; vitest `porterReview.test.ts` (badges, two likely projects).

### As built — #1564: Confirm & create before Create (spec #1554, 2026-10-25)

- **Next opens Confirm & create** (`PorterConfirmPanel`); its footer is "Back" (to Choose projects) and
  `createButtonLabel` ("Create N expenses"), which runs the existing Create. Screen-only: no endpoint changed.
  The screen is view state in the dialog (`porterConfirmAsked`), shown only while the server still says
  Validated and `canCreatePorter`, so a Create started elsewhere, or a discard, takes it away.
- **The table** is `porterReview.confirmSummary(lines)`: orders and fare per project (largest fare first),
  then Not a project, then the total; only lines Create would still write (`editable`). The closed accordion
  lists `automaticLines` (open, not `needs_person`, reason not `review`) with CRN, remark and `placedOn`; its
  Change places that one order through `set_porter_placement`, the call Choose projects uses. A changed order
  stays listed until the screen is left.
- ⚠️ **Changing one order of a remark group splits the group**, so the server marks the rest as needing a
  person (`placement_kinds`). The screen then says "N orders now need a project. Go Back to choose." and
  Create stays disabled until `progress.projects.needs_person` is 0 (the server refuses it too).
- ⚠️ **`porterReviewOffered` is false while a Create job is queued or running**, Validated included: a job
  just queued writes no line yet, so the import still reads Validated, and offering placements then would let
  a person edit lines the job is about to write.
- Vitest: `porterReview.test.ts` ("what Confirm & create totals", "which orders Confirm & create folds away").

### As built — #1561: the orders Create could not create (spec #1554, 2026-10-25)

- **One reader.** `porter_records.failed_lines(batch)` is `failed_lines` on `get_porter_status` (the result) and
  on `get_porter_review`: each Error line's `name`, `crn`, `note` (its stored `outcome_note`), `fix`, `project`,
  `project_name`.
- ⚠️ **The fix is derived from the line as it stands now, never parsed from the note and never stored.**
  `re-place` (`FIX_REPLACE`) when the line is a Project Expense line whose project is not Won or no longer
  exists; `retry` (`FIX_RETRY`) otherwise. Placing a refused line on a Won project (Review's
  `set_porter_placement`, which leaves the line in Error) turns its fix to `retry` with nothing else written.
- The screen (`porterResult.porterResult`, `components/PorterResult.tsx`) shows nothing before Create and while
  its job runs; then "N orders couldn't be created" with a CRN / Why / fix table ("Choose project" opens a Won
  project picker for that one line; "Try again" presses Create again), or "All N expenses created.". "View
  the N expenses" opens the created Expenses in their own lists: `get_porter_status.created_expenses` names the
  import's Porter Orders that have an Expense, by the doctype each is on now (`porter_records.created_expenses`),
  and `utils/porterExpense.createdExpenseLinks` opens each list's Paid tab with a `porter_order` column filter
  in the list's own URL state (one link per list the expenses are on). "Move an order to another project"
  closes the dialog on Bulk Import pinned to the import, on its Settled tab, where each line carries Move. ⚠️ It
  goes through the page's own pin (`onImported` with the Porter source,
  `postImportTab` maps it to `matchedOutflow`), not a `navigate` of their own: the index and `:id` routes
  render the same page without remounting it, so a tab carried in router state alone was ignored (walked).
  The Move link shows only to those the lines' Move button shows to (`canUndoOutflow`: Admin, Accountant
  Lead); an Accountant gets the expenses link alone. `porterImport.createProgress` no longer words the failed or all-created
  cases; the result does.


## Credit Card Statement — the fifth source (spec #1565; upload, Review and Discard built at #1566, credit sorting at #1567, type edit and Create at #1568, type suggestion and merchant memory at #1569, invoices at #1570, the rest NOT BUILT YET)

Decisions: **[ADR-0039](../../../docs/adr/0039-credit-card-statement-import.md)**. Terms: `GLOSSARY.md`
§ *Company credit cards*. Source string `ICICI Credit Card Statement` (`sources.CARD_STATEMENT_SOURCE`).

**What it is.** A company card's monthly ICICI PDF. Each *Card spend* becomes ONE *Paid* `Non Project
Expenses` row (Create, #1568). It creates and never settles: it is in `NEVER_MATCHED_SOURCES`. It is the
other half of `bank_exclusions`' card-bill rules, which stay unchanged.

**Load-bearing invariants (each one breaks something silently if "tidied"):**

1. **The reader is pure and the gate is all or nothing.** `services/outflow_import/card_statement.read_card_statement`
   takes the text `card_pdf.statement_text` extracts (pypdf; pages joined by a newline) and refuses with
   `CardStatementError`: not this layout,
   or spends != *Purchases / Charges* + *Cash Advances* or credits != *Payments / Credits* to the paisa (both figures in the
   message, `amounts.rupees(paise=True)`). A locked PDF: "This PDF is password-locked. Unlock it and upload
   again." No override exists. A PDF encrypted with an EMPTY user password (an owner password only) opens
   without one, so `statement_text` tries `decrypt("")` first and refuses only if that fails.
   ⚠️ **A cash advance is not refused** (ADR-0039 Amendment C): a withdrawal is a line without CR, so it is read,
   staged and created as a spend like any other; only the gate's sum counts *Cash Advances* in.
   ⚠️ **The company is shown, never checked** (ADR-0039 Amendment B, 2026-11-04): the line under the holder is
   the company only when it ends PVT / PRIVATE / LTD / LIMITED / LLP (`_is_company_line`), else blank and
   Review shows *Not printed* (`creditCardImport.cardCompanyLabel`).
2. **Layout, measured on the 2026-10-01 statement** (fixture `services/outflow_import/tests/fixtures/icici_card_statement.txt`,
   names faked): pypdf reads the rupee sign as `Á`. The holder is the line under `State Code:`, honorific
   dropped; the company is the line under the holder when it ends in a company word, else blank (invariant 1).
   ⚠️ This is the text of pypdf 6.13.3 (Frappe's pin). pypdf 3.17.4 joins lines (`State Code: 29MR <HOLDER>`,
   `Corporate GSTIN -October 1, 2026`, both money lines into one) and misreads holder, company, statement date
   and Total Amount Due; it came from a stale `scripts/devenv/python.lock.txt` (2026-11-04). The summary is the line under `Previous Balance
   Purchases / Charges Cash Advances Payments / Credits`. A summary figure or Total Amount Due printed with `CR`
   (a Previous Balance in credit, `Á52,423.55 CR`) is read and stored as a negative amount, and Review shows it as
   printed (`creditCardImport.cardTotalFigure`, #1771). *Total Amount Due* is the larger by size of the two
   standalone money lines on page 1 (the other is the minimum due). Statement date is the earlier of the two
   standalone long dates. A line is `DD/MM/YYYY SerNo(11) details points [intl] amount [CR]`; lines dated
   before the period or out of order are kept as printed. The card-number headings are never read.
   ⚠️ **A line may be split over two or three rows** (pypdf breaks details too wide for their column; read by
   `_match_line_at`): a row that opens
   with date + SerNo but does not end the line is joined with the one or two rows under it, words joined with one
   space. Only a place row (city and country code, or the code alone; a foreign merchant's code starred, `US*`)
   or a points-and-amount row (its foreign amount and currency included, `18 20 USD 1,933.78`) is joined on
   (`_RUN_ON`), never the next line's opening row, a card heading or an invoice number. A line not complete in
   three rows is unread and the gate refuses the file.
   ⚠️ **An international line** (#1751) prints `points <foreign amount> <CUR> <rupee amount> [CR]`, the foreign
   amount with 0, 1 or 2 decimals (`12 12.7 USD 1,086.93`, `19 20 USD 1,702.10`). Its amount is the rupee amount,
   printed last; the foreign amount and currency are not stored (owner, 2026-11-25). Shape 1 is one row. Shape 2 is
   three rows: the opening row ends in the foreign amount, with any decimals (`... US* 9 10.25`, `... US* 19 20`),
   then the currency alone (`USD`), then the rupee amount and any `CR` alone (`877.60`). `_match_line_at` joins
   exactly those two rows on, tried first, after the opening row or after the rows a split line runs on to (whose
   last row may then hold only points and the foreign amount, `9 20`); a row that reads whole joins nothing else.
   A shape-2 line cut short reads its foreign amount (2 decimals) or is unread (0 or 1), and the gate refuses the
   file either way. The older currency-first form (`USD 10.25 877.60`) is still read, so no line reads differently.
3. **Merchant key** (`card_statement.merchant_key`): drop a trailing 2-letter country code (or one with a
   star, `US*`, #1751) AND the city
   before it (and `NEW` / `NAVI` before that), then punctuation, then trailing PVT / P / LTD / LIMITED /
   INDIA / PRIVATE (never to nothing). The three MakeMyTrip spellings give `MAKEMYTRIP`. A line with no
   country code (a payment received, a cashback) keeps every word. #1567 pairs refunds on it; #1568 keys
   merchant memory on it.
4. **Identity.** One `Credit Card Statement` per holder + period (`refuse_same_period`, backed by the unique
   index `credit_card_statement_holder_period_unique` in the doctype's `on_doctype_update`). A line is its
   SerNo, scoped to this source: a SerNo already staged is left out and counted in the batch's
   `repeats_not_saved`; a file with nothing new is refused naming the import that holds it.
5. **Nothing is saved before the whole file is read** (`card_import.upload_card_statement`): every refusal
   runs before `store_file`. The PDF is ONE private `File`, attached to the `Credit Card Statement`
   (`statement_file`). ⚠️ `card_upload.stage` inserts the batch WITHOUT `source_file` and writes it raw after
   the statement is inserted: Frappe's Attach hook (`attach_files_to_document`) would otherwise attach the
   File to the batch and then COPY it for the statement — two Files for one PDF.
   **A password-locked PDF** (ADR-0039 Amendment A, 2026-10-27): the optional `password` form field is popped
   by `card_upload.read_password` and opens the PDF in memory (`card_pdf.statement_text`); the stored File is
   `card_pdf.unlocked_copy` (no encryption). ⚠️ The two refusals (`PASSWORD_NEEDED`, `WRONG_PASSWORD`) are what
   make the dialog show its PDF password field (`creditCardImport.cardAsksForPassword`), pinned word for word
   against `card_pdf.py` by `creditCardImport.test.ts`: reword them on both sides together.
6. **Staging.** Spend: `Pending match run`, `direction` Debit, `match_basis` `card statement` (a new
   `Outflow Row Match.match_basis` option), `suggested_doctype` `Non Project Expenses`, `auto_matched` 1,
   `suggested_expense_type` *Misc. Expenses* with `type_source` Fallback (#1568; #1569's suggestion job
   replaces it, invariant 17). Credit: sorted at upload (invariant 14); an unpaired merchant credit (an *Unpaired card
   refund*, #1673) is staged with the same plan as a spend, `Pending match run`. Every line: `status_raw` SUCCESS,
   `remarks` = details, `settlement_reference` = "{details} - {SerNo}" (`card_statement.line_reference`,
   the Expense's payment_ref, ADR-0039 decision 6). Batch `gross_amount` = the staged spends.
7. **Spends and refunds are not bank lines (#1567, #1673, ADR-0039 Amendment D).** The gate is PER LINE:
   `sources.line_waits_for_its_own_create(source, direction, match_basis)` is True for every Porter line, a card
   SPEND, and a card refund (`sources.is_card_refund`: a CREDIT carrying Create's plan, `match_basis` =
   `sources.CARD_PLAN_BASIS`); False for any other card credit (`CREDITS_WAIT_ONLY_WITH_A_PLAN`: an auto-debit sent back to
   Mismatched, a credit decided on the main table before #1673 and reopened). `review._row_filters` states the
   same split in SQL, so an open card spend or refund is in no tab and in neither *Total Unreconciled* figure.
   ⚠️ THE PLAN IS THE MARKER, NOT THE DIRECTION: Unreconcile keeps `match_basis`, so a reopened refund goes back
   to Review, not to the main table. The guards `expenses.guard_not_an_own_import_line`,
   `skip_origin.manual_skip_refusal(direction=, match_basis=)` and `internal_transfer_rules.mark_refusal` ask the
   same predicate; a card spend is refused with `card_credits.CARD_SPEND_REFUSAL`, a refund with
   `CARD_REFUND_REFUSAL`. The generic upload still refuses the source ("imported through its own import").
8. **Discard** (`card_import.discard_card_import`): Admin and Accountant Lead; refused once any `Outflow Row
   Match` names the batch (`created_anything`) or a job in `card_import.job_ids` (`card-suggest-<batch>`,
   `card-create-<batch>`) is queued. Raw deletes of lines, statement and batch, then
   `stored_files.delete_files` last.
9. **Screens.** `frontend/src/pages/outflow-import/creditCardImport.ts` (pure, pinned by
   `creditCardImport.test.ts`). The import dialog takes `.pdf` only and has three steps (Upload → Review →
   Create); Review is `components/CardImportReview.tsx` (each spend's type editable, #1568). The page holds the open import as
   `?card=OFI-…`. Import History's tab reads **Credit Card** (`outflowTableModel.sourceLabel`) and lists each
   statement by its holder (`list_imports` returns `card_holder`) and period. Discard uses the shared
   `components/ImportDiscardButton.tsx` (Porter's button wraps it too). Review lists the lines still to work
   (`cardCreditsView.cardWorkLines`) and, beneath, the skipped lines with kind and reason
   (`components/CardSkippedLines.tsx`); `get_card_import` returns `skip_kind` / `skip_reason` per line.
10. **A spend's type** (#1568, ADR-0039 ruling 5) lives on the line: `suggested_expense_type` and
    `type_source` (new read-only Select, options = `services/outflow_import/card_types.TYPE_SOURCES`, pinned by
    `test_card_types`: Earlier statement / AI / Fallback / Chosen on Review). "Check" on Review is
    `card_types.needs_check` = Fallback. *Misc. Expenses* (`card_types.FALLBACK_EXPENSE_TYPE`) is in
    `fixtures/expense_type.json` (it existed live only; a migrate re-imports the fixture). Review retypes through
    `card_review.set_card_expense_type` (Bulk Import gate; a live `non_project` type only; refuses a credit,
    another import's line, or a spend not in `card_types.CREATE_LINE_STATUSES`), writing `type_source`
    Chosen on Review. `get_card_import` returns per line `expense_type`, `type_source`, `check`, `editable`,
    `expense`, `outcome_note`, and per import `created` / `failed` / `to_create` / `create_running` and
    `expense_types` (the live Non-Project list, the only one offered).
11. **Create** (`api/outflow_import/card_create.py`, #1568): `create_card_expenses` (Bulk Import gate: Admin,
    Accountant Lead, Accountant) enqueues `create_card_import` on `long`, job id `card_import.create_job_id` =
    `card-create-<batch>` (deduplicated; Discard waits for it); refused once no spend is left. The job is
    Porter's shape: each line carrying the plan (`match_basis` = `card statement`: a spend or, since #1673, an
    unpaired refund; ⚠️ never a credit decided on the main table, which is open at `Mismatched` too) in
    `CREATE_LINE_STATUSES`, re-read `FOR UPDATE`, one transaction each: `settle.create_expense_from_row`
    (Paid; amount; `payment_date` = transaction date; `payment_ref` = `settlement_reference`; type as the line
    holds it; description `card_types.spend_description` "Card spend at {merchant_key}, {holder}'s card";
    no vendor; no attachment — the PDF stays the statement's one File; the new `credit_card_statement=` kwarg
    sets `Non Project Expenses.credit_card_statement`, a new read-only indexed Link) → a Settled `Outflow Row
    Match` (`card statement`, `created_by_import`) → line Settled. A failing line rolls back and goes to Error
    ("Could not create this expense. Run Create again."); a re-press creates only Error / reopened lines.
    ⚠️ NO PAID BY: Non Project Expenses has no such field (spec ruling 1); the holder is in the description
    and behind the link. Discard is refused from the first match (`created_anything`).
11a. **Unpaired card refunds (#1673, ADR-0039 Amendment D).** Create writes a refund through
    `settle.create_expense_from_row(card_refund=True)`: a Paid Non-Project Expense of MINUS the line amount,
    description `card_types.refund_description` "Card refund from {merchant}, {holder}'s card", the same
    payment_ref and statement link, no link to any one spend. ⚠️ `card_refund` is the one way past the create
    path's "zero or less" guard, refused without `credit_card_statement` on a Non-Project Expense. The match
    record's `target_amount` is the Expense's own (negative) amount: the Expense's bank-link guard
    (`expense_links.amount_below_links_refusal`) and Unreconcile both compare it with the Expense. A refund never
    teaches the merchant memory (`card_create` skips `remember`; `card_memory.merchant_of_expense` reads Debit
    lines only), but the suggestion types it like a spend. It needs no bill: `services/card_invoices.is_card_spend`
    (amount > 0) keeps it out of the Credit Card invoice queue, the Expense bill pill (`bill_rows.KINDS["card"]`
    = `CARD_SPEND_SQL`) and `expense_bills.receive.is_wallet_or_card_spend`. The one-time patch
    `v3_0.card_credits_to_unpaired_refunds` gave open pre-#1673 card merchant credits the plan, then queued each
    touched import's type suggestion; a decided one, or one with a live match or a pick, was left (the latter
    printed). It picks its lines by its own copy of the card words, as they were on 2026-11-08.
12. **Unreconcile** of a created spend is the generic path (`unreconcile.unreconcile_row`): the Expense is
    deleted, the line reopens (`Mismatched`, Confirm by hand), Review offers it editable again and Create
    re-creates it. It stays out of the main table (gated source).
13. **Screens (#1568).** `pages/outflow-import/cardCreate.ts` (pure, pinned by `cardCreate.test.ts`: Create
    offered / label / progress, stepper on Create once started, "Check" badge) and `useCardImport.ts` (reads
    the import, polls every 2 s while `create_running`, retype + Create). The dialog footer holds Create beside
    Discard and Done.
14. **Credit sorting (#1567, ADR-0039 decision 4).** Pure: `services/outflow_import/card_credits.sort_card_lines(lines)`
    → `{serno: LineSort(kind, partner)}`, kinds SPEND, CARD_PAYMENT, CASHBACK, REFUND, REFUNDED_SPEND,
    UNPAIRED_CREDIT. Only CREDITS are read for words: a merchant key matching `PAYMENT RECD|PAYMENT RECEIVED`
    or starting `AUTO DR RETN` is a payment; `CASHBACK` / `CASH BACK` is cashback. Any other credit pairs with
    an open spend of the SAME merchant key and EXACTLY the same amount dated on or before it, the latest one
    (date, then print order); credits pair in date order; a spend is cancelled at most once; a spend after the
    credit never pairs, nor one dated the same day but printed after it. ⚠️ Sorting runs over the lines STAGED in this import (`new.lines`), not the whole
    statement: a refund never pairs with a spend left out as an earlier import's repeat. `card_credits.skip_values`
    stages each skip as `Skipped` / `System` with its kind and sentence (both `skip_reason` and `outcome_note`):
    kinds `Card payment received`, `Card cashback`, `Card refund pair` (new `skip_kind` options), sentences
    `status.SKIP_REASON_CARD_*` (in `SYSTEM_SKIP_SENTENCES` and taught to `skip_kind_backfill`). A paired spend
    keeps its Create plan (`Pending match run` fields) underneath the skip. Each line of a pair names the
    other in its sentence (`partner_label`: SerNo, date, amount) AND links it through the new read-only
    `Outflow Import Row.card_refund_partner` (Link to the row), written raw after both rows exist.
15. **Unskip (#1567, README ruling 5).** `skip_origin.unskip_refusal` asks the card kinds BEFORE the
    never-matched "only by hand" rule: `Card payment received` / `Card cashback` are in `UNSKIP_LOCKED_KINDS`
    (own sentences), `Card refund pair` is allowed. `review.unskip_row` routes a pair to
    `api/outflow_import/card_refund_pairs.unskip_refund_pair` before the Cashbook path: it locks the partner,
    refuses unless the partner is still Skipped as the pair and links back, then reopens BOTH lines (credit
    → `Mismatched`, spend → `Pending match run`), clears kind / origin / reason / note / decided / partner,
    saves each with a Version row and a comment, one commit. A card credit skipped by hand unskips through the
    Cashbook path (`_unskip_cashbook_line`, reopens `Mismatched`). The frontend mirror is `unskipView.ts` +
    `skipKinds.ts` (pinned to the Python by `skipKinds.test.ts`).
16. **Invoices (#1570, ADR-0039 ruling 8).** A card Expense waits in Vendor Invoice Recon -> *Pending Invoices
    Upload* -> **Credit Card** (`?upload_tab=card`, `components/CardInvoiceUploads.tsx`; its own table, NOT the
    Reports "Pending Invoices" report the PO / WO sub-tabs mount) while `credit_card_statement` is set,
    `invoice_attachment` is blank and `no_invoice_by` is blank. Endpoints `api/expenses/card_invoices.py`:
    `get_card_invoice_queue` (rows with date, `merchant` = `merchant_key` of the line details, `details`
    = payment_ref with " - SerNo" taken off by `services/card_invoices.card_line_details`, amount, type, holder,
    statement, `statement_month` "YYYY-MM" of the statement date) and `attach_card_invoice` (file required,
    number and date optional) are gated by `role_profiles.PENDING_INVOICE_UPLOAD_PROFILES` (the tab's own
    set: approvers + PMO + procurement); `mark_card_no_invoice` by `CARD_NO_INVOICE_PROFILES` (Admin, Accountant
    Lead), a typed reason required, writing the new read-only `Non Project Expenses.no_invoice_reason` /
    `no_invoice_by` (Link User) / `no_invoice_at`. Both writes re-read the Expense `FOR UPDATE`, refuse by
    `services/card_invoices` (`attach_problem`, `no_invoice_problem`: not a card spend, already invoiced, already
    marked) and save through the document layer (Version row kept). Holder and month filters are client-side
    (`pages/tasks/invoices/utils/cardInvoicesView.ts`). Attach reuses `UpdateInvoiceDetailsDialog` with its
    `cardSave` prop (file required, ref and date optional, saved through the endpoint). The file is uploaded
    against the Expense (`attached_to_*`), so it stays one `File`. An invoice attached anywhere else (the Non
    Project Expenses page) also takes the spend off the list. No undo of *No invoice* exists.

17. **Type suggestion and merchant memory** (#1569, ADR-0039 ruling 5). The upload, after its commit, enqueues
    `card_suggest.suggest_card_types` on `long`, job id `card-suggest-<batch>` (deduplicated; Discard waits for
    it). Per merchant key, every spend of it alike: `card_memory.recall` first (`Earlier statement`), else ONE
    Gemini call for every merchant memory lacks, given the live Non-Project list
    (`services/extraction/merchant_types.gemini_type_merchants`, text-only, beside `mapping.py`; it builds its
    client through `GeminiExtractor._build_client` and calls `_generate`, so tests fake it there), else the
    fallback. The choice is pure: `card_types.choose_type` — a remembered type no longer live is ignored; an AI
    answer counts only when on the live list, not the fallback itself, and at confidence >= `AI_MIN_CONFIDENCE`
    (0.7). ⚠️ AI off (`get_extraction_settings().enabled` false), a failed call or a malformed reply is "no
    answer": spends stay Fallback ("Check"), and nothing blocks. ⚠️ The job writes only Debit lines still at
    `type_source` Fallback and not Settled, and its raw UPDATE re-asks that in the WHERE, so a type chosen on
    Review meanwhile is never overwritten; Skipped spends (a paired refund, #1567) are typed too, so an
    unskipped one reaches Create typed. `get_card_import` returns `suggest_running` (Review polls while it
    is set; Create is refused while it is) and each spend's `merchant` (credit: null).
    **Memory** is the new doctype `Card Merchant Memory` (name = merchant key; `expense_type`,
    `confirmed_by`, `confirmed_at`; all read-only; System Manager full, Accountant / Accountant Lead read),
    written only by `services/outflow_import/card_memory.remember` (latest confirmation wins; a racing insert
    falls back to update): by `card_create._create_one` for EVERY created spend (the fallback too — Create is
    the confirmation), with the Create actor; and by the `Non Project Expenses` on_update hook
    `integrations/controllers/card_merchant_memory.on_expense_update` when a card Expense
    (`credit_card_statement` set) is saved with a different `type` (the insert is not an edit), with the
    session user. The Expense's merchant is read back through its Settled match record
    (`card_memory.merchant_of_expense`).
    Desk: `Credit Card Statement` and `Card Merchant Memory` are READ-ONLY to Accountant and Accountant Lead
    (System Manager full): only the import's code writes them, with `ignore_permissions` or raw SQL.
18. **Screens (#1569).** `cardCreate.ts`: `cardPolling` also while `suggest_running`, `cardSuggestNote`,
    `canCreateCard` false while suggesting, `typeSourceTitle` (the badge's title names the source; the fallback
    badge reads "Check"), `merchantRetype(lines, line)` — the link "Use for all N {MERCHANT} spends" under a
    retypable spend not at "Check" (a chosen, remembered or AI type; there is nothing to spread from the fallback)
    whose merchant has another retypable spend of a different type; it calls the existing
    `card_review.set_card_expense_type` with every such line (`useCardImport.retype(line, type, rows)`).
    Story 29 in one choice: `merchantScope(lines, line)` (every retypable spend of the merchant, when more than
    one) puts a "This spend" / "All N {MERCHANT} spends" toggle under the picker of ANY of them, "Check" ones
    included; with "All" chosen, the type picked is saved on all of them in one call.
    The Non Project Expenses table's Invoice Ref column shows a marked spend (#1570) as "No invoice" with
    "{who}, {date}: {reason}" (`utils/expenses/noInvoiceView.noInvoiceNote`).

**Tests.** `services/outflow_import/test_card_statement` (unit, the fixture and a PDF built from it by
`tests/card_pdf_builder.pdf_from_text`), `api/outflow_import/test_card_import` (DB: upload, refusals, repeats,
Review, History, not-matched totals, Discard, the matcher AST guard), `services/outflow_import/test_card_types`
(unit), `api/outflow_import/test_card_create` (DB: types on Review, retype refusals, Create fields, permissions,
resume, Unreconcile and re-create, Discard refused after Create, the AST guard over every card module),
`services/outflow_import/test_card_credits` (unit: the fixture's 7 credits, pairs, the two identical spends),
`api/outflow_import/test_card_credits` (DB: staging kinds and reasons, Review's skipped list, payments/cashback
never unskip, an open credit on the main table and skippable, a spend refused, a pair skipped / unskipped from
either line), frontend `cardCreditsView.test.ts`, `unskipView.test.ts`,
`services/test_card_invoices` (unit) and `api/expenses/test_card_invoices` (DB: the list, attach, No invoice and
their permissions), vitest `pages/tasks/invoices/utils/cardInvoicesView.test.ts`,
`api/outflow_import/test_card_suggest` (DB, Gemini faked at `GeminiExtractor._build_client`: the job queued at
upload, AI answer, one call with the live list, off-list / low-confidence / failed / AI-off -> fallback, Review
choice kept, memory hit and no call when all known, memory on Create, next month typed from it, memory on an
Expense type edit and not on another edit). `CardImportCase` records the upload's enqueue (`self.enqueued`)
and clears + restores the fixture merchants' memory per test.


## #1485 (2026-10-17) — an ICICI cheque line clears its Payment cheque (spec #1477, ADR-0035)

**What.** In the ICICI match run (`review._guard_duplicates_only`), BEFORE the contains-guard, every line
goes through the cheques service's cheque pass, `services/cheques/bank_import.clear_from_line`:

- A **cheque line** is an ICICI statement **debit** whose cheque column (`reference_id`) is filled
  (`cheques/bank_import_rules.bank_cheque_key`; remark shape irrelevant). A credit never is.
- It looks up **Payment cheques on ICICI Bank, not Old-type**, whose number equals the line's with leading
  zeros and a spreadsheet `.0` dropped (`rules.cheque_no_key`), and takes the one within ₹5 of the line
  (`bank_import_rules.pick_bank_cheque`). A Security Deposit cheque is never found.
- The match goes through THE cheque clear (`cheques/status.clear`, `cleared_by = Bank import`, clearance
  date = the line's date), one savepoint per line: Issued → Cleared; Pending → the import approves the
  payments (approval / CEO approval date = line date), the cheque is Issued with history "approved by
  bank import", then cleared; Cancelled → Rejected payments revived (a comment on each), cleared with
  history "…: cancelled, but the bank paid it", and the line's note names every payment on its POs raised
  after the cancel (`bank_import.double_payment_suspects`, "Check for double payment"). A cheque already
  **Cleared by hand** with no line gets the line linked (`status.link_bank_line`): match records only,
  nothing paid again, history untouched.
- Every paid payment gets **its own `Outflow Row Match`** (`match_basis = "cheque number"`, the option
  added to the Select at #1485); the line ends `Settled` (frozen) with the cheque sentence as its note.
  The statement is linked to each payment after the run's commit (`frappe.db.after_commit`).
- **Nothing settled, line `Mismatched` with the reason:** number found but amount off, two cheques fit,
  the cheque already cleared by another line, or the clear refused (a line with no payment yet, a held
  payment, …). A refusal rolls the whole cheque back.
- A cheque line no Payment cheque claims goes on to the contains-guard as before; if it lands
  `Mismatched` its note says "No Payment cheque N on ICICI Bank…".
- The one-record-at-Reconciliation-Pending settle rule is bypassed for cheque lines only. ADR-0031
  repeats are unchanged, and lines settled to Online payments before #1485 are frozen, never re-run.

**Load-bearing.**
- ⚠️ **A Cleared cheque has no undo, so Unreconcile refuses its payments.** `unreconcile.leg_verdict`
  refuses a payment leg whose payment is on a Cleared cheque ("On a cleared cheque";
  `LegFacts.cleared_cheque`, read by `unreconcile_split.read_payment_facts` through
  `cheques/status.cleared_cheque_of`). Refusing was chosen over reversing the cheque: it is the smaller
  safe option, and no hand path moves a cheque out of Cleared.
- ⚠️ **`Cheques.bank_line` stays a Link to `Outflow Import Row`.** A line a cheque records always has live
  match records too, so Frappe's delete check already refuses deleting it, out loud (`LinkExistsError`).
  No code path raw-deletes an ICICI line (Porter Discard deletes Porter lines only; the ADR-0031 repeat
  patches have run).
- The pass runs on `match_batch`, `match_period` and `match_line` alike (one `_match_rows`), so a line
  re-checked after Unskip may clear its cheque too. The production preview (`duplicate_preview`) does not
  run it: it writes nothing.
- Review screen: both row reads carry `cheque_outcome` (`bank_import.cheque_outcomes`: cheque, number,
  where it started per `bank_import_rules.bank_start`, double payments) for Settled lines; the Outcome cell renders it
  as a chip into the Cheque Tracker plus the amber warning (`pages/outflow-import/chequeOutcomeView.ts`).
- ⚠️ **A Pending or Cancelled cheque that fails the approval conditions is not cleared.** The bank import
  brings such a cheque forward only when every line names a payment and the lines add up to the cheque
  amount within ₹5 (`status.clear` asks `approval_rules.approval_problem`); otherwise nothing is settled and the
  line lands `Mismatched` with the reason.
- ⚠️ **A cheque payment is never settled alone.** The decision dialog's hand settle refuses a payment on a
  live (Pending / Issued, not Old-type) Payment cheque (`settle._lock_and_assert_payment_settleable` asks
  `cheques/decide.pay_alone_problem`), and so does the payments screen's fulfil: the cheque is cleared in
  the Cheque Tracker, where the bank line can be linked. `status.clear` pays through its own `_pay`, not
  `settle_payment`, so the refusal never reaches it.

**Tests.** `api/outflow_import/test_cheque_bank_import.py` (planted ICICI statement → `match_batch`: each
outcome, deposit / Old-type never matched, a credit is no cheque line, rollback, unreconcile refused,
delete refused, re-run idempotent); pure `services/cheques/test_bank_import_rules.py`;
`services/outflow_import/test_unreconcile.TestAPaymentOnAClearedChequeStaysPaid`.
