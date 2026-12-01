# BoQ tendering tools: the BoQ summary, the Calculator, the BCS columns, and AI Suggest Records

On an upload-origin BoQ, an Estimates Executive and an Admin (and a Software Developer, ADR-0055) see the BoQ summary
(every sheet's BoQ amount, our BCS cost and the margin) on the BoQ main page. On a sheet with BCS on, the pricing
editor's action row has `Sheet summary`, `BoQ summary` and `Calculator`; the last two open floating windows, and the
grid carries the BCS cost columns, `BCS Total Amount` and `% Margin`. Admin and the Software Developer have the
sidebar item `AI Suggest Records` directly under `Rate Master`; other profiles have neither. A merged row (#1773)
keeps its rate, category and BCS cost locked on these screens, and the values stored on it before it was known to be
merged show nowhere.

## Sub-features

- The BoQ summary block on the BoQ main page (`region` "BoQ summary"), for Admin and Estimates.
- The pricing editor's action row: `Sheet summary`, `BoQ summary`, `Calculator`; each of the last two opens its window
  (`dialog` named as the button, closed by `Close <name>`).
- The BCS columns on an Electrical sheet: `BCS Cost (Supply)`, `BCS Cost (Installation)`, `BCS Total Amount`,
  `% Margin` (a combined-rate sheet has one `BCS Cost`).
- The sidebar: `AI Suggest Records` right after `Rate Master` for Admin and the Software Developer; neither for
  Estimates. As Admin the item opens `/suggest-records`.
- Merged rows on a sheet with BCS on: no rate box, no BCS cost box (its title "Merged with row N in the client's file.
  Make changes on row N."), a Category cell that opens no picker, the dormant BCS cost hidden; the top row keeps both
  boxes. The DB read shows the walk added no record on a merged row.
- Not walked here: the BCS margin figures leaving merged rows out (vitest `mergedRowsBcsMargins.test.ts`), the
  helper-edit refusal on a merged row (`api/boq/wizard/test_merged_rows_helper_edits.py`), the AI Suggest store not
  pricing a merged row (`services/boq_suggest_store/test_rates_merged_rows.py`): none has a screen a person reaches.

## How to get to it (user POV)

- Electrical sheet: sidebar `Projects` (Admin: `Admin Options` -> `Projects`) -> search the project -> its `BoQ` tab ->
  `Edit BoQ` on the BoQ -> the BoQ main page (the BoQ summary) -> `Tendering` (opens the BoQ's first committed sheet).
- Merged rows: the same way to develop's seeded BoQ "Merged rows pricing walk" (sheet `HVAC BOQ`).
- AI Suggest Records: sidebar, directly under `Rate Master`.

## Driving it with drive.py

```bash
devenv.sh script <task> .claude/skills/verify/bin/boq_merged_rows_pricing_seed.py   # prints BOQ (merged rows)
devenv.sh script <task> .claude/skills/verify/bin/software_developer_seed.py        # a made-up developer
devenv.sh script <task> .claude/skills/verify/bin/pr1803_merge_seed.py              # BCS on; prints ELECTRICAL
python3 .claude/skills/verify/bin/walk_pr1803_merge.py --task <task> --password <pw> \
    --estimates <email> --admin <email> --developer <email> \
    --elec-project "<project_name>" --elec-boq-title "<BoQ title>" --elec-sheet "<sheet>" \
    --merged-project "<project_name>" --merged-boq <BOQ name>
```

Users: `BIN/free_users.py` per profile, a password set on the env only. `BIN/pr1803_merge_db.py <BOQ>` is the DB read
the walk saves as `db-merged.txt`.

## Gotchas

- A project with no status is not in the Projects list, so its BoQs cannot be reached that way: the seed picks a sheet
  on a listed project.
- The hub has one `Tendering` button; it opens the first committed sheet. The walk checks the URL names the sheet.
- Column headers carry a `ƒ` formula button in their text: match headers by "contains", not "starts with".
- Admin's `Projects` is under `Admin Options`; Estimates have it at the top level.
