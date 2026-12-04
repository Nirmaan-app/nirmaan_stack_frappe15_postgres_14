# Assets — Reference

Company assets (Project tools such as meters and drills; IT devices such as laptops and tabs), who holds each one,
the holder's signed declaration, the monthly audit, and every change to an asset in its history.

Users work with assets in two places:
- the Assets page (`/asset-management`, not `/assets`, which Frappe serves as static files): Project Assets / IT
  Assets tabs with sub-tabs All, Assigned, Unassigned, Lost/Damaged, Pending Declaration and Asset Audit; plus
  Categories, Departments and History;
- the holder's own profile (`/users/<id>?tab=assets`): one card per held asset with Sign declaration and Submit
  audit. While anything there is pending, the app access gate locks the rest of the app (below).

The detailed rules live in the code's own docstrings, cited below; this page is the map and the owner-locked rules.

## Load-bearing invariants (owner-locked)

- **No new doctype for assets or audits.** The audit lives on fields of `Asset Management` and rows of the
  `Asset History` child table (owner, 2026-10-14). Every schema addition here was ruled field by field and is
  listed in root `CODING_STANDARDS.md` § Don't touch (the sanctioned doctype-JSON exceptions).
- **The asset history is append-only and written in one place:** `services/asset_history.add_history`.
  - Each new row moves the asset's `modified` (review #11, 2026-10-15), so a Desk form opened before it gets
    Frappe's "changed after you opened it" instead of the history guard. Batch runs (the 28th / 7th jobs, a
    category's audit switched on) wrap their work in `touch_assets_at_the_end()` so the dates move in one
    statement right before the commit and no asset row is held while they work; a clash skips the date only.
  - One exception, run once: `patches/v3_0/backfill_first_asset_history` (owner, 2026-10-16) gave every asset
    held from before the history its first entries, with the old records' who and when: "Assigned" (by whoever
    created the assignment), and "Declaration Signed" by the HOLDER when a paper form is on file (the uploader
    is not named; the File record keeps them). Both carry "Recorded from the assignment made before asset
    history started", the only mark of an old paper form. They take idx 1 / 2 because the history card orders by idx.
  - `Asset History.assigned_to` / `done_by` are **Data, not Link**, so the history never blocks deleting a
    person. A rename does not follow them on its own: `services/asset_history.rename_person` (called from
    `api/users.rename_user_email`) moves them.
  - The history is a child table and access is by role profile, which DocPerms can't express, so screens read it
    through `api/assets/history.py`, never the generic list API.
- **Who sees the history:** Admin, HR Executive, HR Lead (`role_profiles.ASSET_HISTORY_PROFILES`, mirrored in
  `frontend/src/pages/Assets/utils/permissions.ts`). The audit events alone are also readable by the Asset Audit
  tab's viewers (`ASSET_AUDIT_VIEW_PROFILES`: Admin, PMO, HR Executive, HR Lead, Procurement) for its Fulfilled list.
- **Who assigns:** Admin, HR Executive, HR Lead and PMO assign and unassign every asset; Procurement only Project assets
  (`ASSET_ASSIGN_ALL_PROFILES` / `ASSET_ASSIGN_PROJECT_PROFILES`, checked by `services/asset_assign_access`). One
  holder per asset (`AssetManagement.validate`). Unassign asks a reason (`services/asset_unassign`).
- **HR Lead = HR Executive in assets** (owner, 2026-10-15): every asset permission, frontend
  (`ASSET_HR_ROLES` in `permissions.ts`, the sidebar's Assets link) and server (`ASSET_ASSIGN_ALL_PROFILES`,
  `ASSET_AUDIT_VIEW_PROFILES`). Not the Users page.
- **A project only on a Project asset, and only a Won one** (owner, 2026-10-15): `services/asset_project.check_asset_project`,
  checked by `assign_asset` before it writes and by `AssetMaster.validate` when the project changes (an asset booked
  earlier to a project no longer Won still saves). The dialogs already list only Won projects.
- **No move into an inactive department:** assigning refuses with "The X department is inactive. Report it to the
  admin." (`AssetManagement.decide_department_move`). Departments are never switched off in practice.
- **Two people at once get a plain message:** every row lock (assign, the category audit switch,
  submit audit) catches PostgreSQL's serialization failure (`asset_audit_open.is_serialization_failure`) and says
  "just changed ... Reload the page", never a database error.
- **Pending asset tasks lock the app** (owner, 2026-10-21). While the signed-in person has a declaration to sign or
  an audit to send, the sidebar shows only Dashboard, every page but `/`, their own profile and the pages of the
  assets they hold goes back to `/`, and `/` shows one card with the counts and "Open my assets". Every holder,
  Admin included; an audit locks as soon as it opens (the 28th). It counts with the same rules as the Sign and Submit
  audit buttons (`useMyPendingAssetActions`), so nobody is locked on something they can't clear. Screens only. It
  is one rule of the app access gate, `frontend/src/utils/appAccess.ts` (the other: no project assigned,
  `frontend/.claude/context/role-access.md` § Project requirement); the old sidebar / Profile-menu warning icons
  were removed. The profile keeps its own markers (tab icons, header counts, card colours).
- **Declarations:** every holder signs their own in the app, Admin included
  (`api/assets/declaration.sign_declaration`). No screen offers a scanned-declaration upload (owner, 2026-10-15);
  older "Declaration Uploaded" history rows stay. A declaration arriving ticks `received` and opens the month's
  audit if one is due.
- **No returns** (removed 2026-10-26): an asset comes back only through Unassign (Admin / HR), which is never
  blocked by an audit. `returned` / `returned_on` stay on the doctype, unused; the audit no longer reads them. The
  history events "Return Requested" / "Return Rejected" were removed from `Asset History.event`; the patch
  `v3_0.remove_asset_returns` cancelled the returns still waiting (the owed audit opened), deleted every return
  history row, and dropped the "· return rejected" note from the audits a rejection had opened. An approved
  return was a normal Unassign, so those "Unassigned" rows stay.

- **Lost/Damaged is one state, set and cleared only by Admin and HR** (owner, 2026-10-31; `api/assets/lost_damaged.py`,
  rules in `services/asset_lost_damaged.py`, `role_profiles.ASSET_LOST_DAMAGED_PROFILES`, mirrored by
  `canMarkLostDamaged`). Not PMO, not procurement, not the holder (they tell HR).
  - Lost and Damaged are deliberately ONE state (`Asset Master.lost_damaged`); what counts is whatever the reason says.
    Both directions need a reason of at least 10 characters; no attachment.
  - **Marking unassigns at once**, in the same transaction (`assign.end_assignment`, the Unassign path): an
    "Unassigned" row (reason "Lost/Damaged") then an "Asset Lost/Damaged" row naming the holder. The holder's open
    audit ends with the assignment, with NO "Audit Missed". Before confirming, the dialog shows the holder's last
    audit (month, date, answers) and what is open -- information only, never a block.
  - While Lost/Damaged: no Assign (`AssetManagement.check_not_already_assigned`, so screen, API and Desk alike), no
    audit (`asset_audit_open.due_assignments`), not in Unassigned (its own sub-tab and summary count). Edit and
    Delete stay as before. The flag never changes through a save (`AssetMaster.keep_lost_damaged_unchanged`).
  - **Found/Repaired returns it to Unassigned**, never to the last holder: it is assigned again through the normal
    flow, with a fresh declaration, and audits restart from there.
  - The Unassign reasons "Lost or stolen" and "Damaged – sent for repair" STAY (owner, Q5): a plain unassign with them
    does not mark the asset. Past unassigns with them were not converted, and the Condition field is untouched.
  - The asset page's assignment card shows the newest "Asset Lost/Damaged" row (who had it, by whom, why) to every
    viewer of the page; the Lost/Damaged sub-tab's "Marked" column reads the history API, so Admin and HR only.
  - Lost/Damaged is never counted as Unassigned (owner, 2026-12-02): the Categories tab has Assets · Assigned ·
    Unassigned · Lost/Damaged columns (Unassigned = Assets − Assigned − Lost/Damaged, as the summary cards), and a
    category's page has three tabs, Assigned · Unassigned · Lost/Damaged. One rule for both:
    `categoryAssetGroup` / `unassignedAssetCount` in `src/utils/assetLostDamaged.ts`.

### Monthly audit

- **Only assigned assets whose category has `audit_required` ticked owe an audit.** The switch is Admin only
  (`ASSET_CATEGORY_AUDIT_PROFILES`; `api/assets/audits.set_category_audit`). Ticking it opens the month's audits
  at once; unticking stops new ones and leaves open ones to be sent.
- **The 28th / 7th cycle.** From the 28th an audit belongs to the NEXT month (`services/asset_audit.cycle_month`).
  - 28th 06:00 `tasks/asset_audit.open_next_month_audits`: everyone up to date gets next month's audit.
  - 7th 06:00 `tasks/asset_audit.close_last_month_audits`: last month's unsent audits are recorded "Audit Missed"
    and move to this month; whoever sent late in the grace days gets this month's.
  - Which assignments owe an audit is decided in ONE query: `services/asset_audit_open.due_assignments` (its
    docstring lists every condition). Never add a second rule elsewhere.
- **"Already audited" is by the month an audit was FOR, not the day it was sent:** an "Audit Fulfilled" whose
  text has `for MM/YYYY` in its place (`services/asset_audit.for_month_pattern`; remarks never count).
- **No missed count is shown** (owner rejected "N missed"). Overdue = `audit_overdue_since`, the first month of an
  unbroken run of misses, cleared when an audit is sent. Never red during the grace days.
- **One question, and it lives ONLY in the frontend:** `frontend/src/utils/assetAuditQuestions.ts` asks every asset,
  Project and IT alike, "Is it working?" -- "Yes, it is working" / "No, it is not working" (owner, 2026-10-21; before,
  4 questions per category type). No JSON file, no server copy, no questions endpoint.
  - Each answer is sent WITH its question and choice text (`[{id, q, a, flag?, text?}]`) and kept as sent, so
    rewording a question never changes an old audit.
  - The server checks the SHAPE only (`services/asset_audit.clean_answers`: 1–10 answers, id/q/a present, ≤300
    characters, no id twice, a note ≤200 characters kept only on a red answer).
  - "No" (the red, `flag` choice) needs a description: the dialog keeps Submit off and `clean_answers` refuses it
    without one -- also on a direct save that changes the audit, never on an unrelated save, so older audits whose
    red answers had no note still save.
- **The audit never sets the asset's condition** (owner, 2026-10-15): the answers show any issue and managers read
  them. Old history rows that start with a condition (`Poor · was Good · for 11/2026`) are still read correctly.
- **Answers are stored as `{"answers": [...]}`, never a bare list** — on the assignment (latest audit, replaced
  each month, gone on unassign) and on the month's "Audit Fulfilled" history row. A bare list breaks every later
  save of the document (root `CODING_STANDARDS.md` § Writing backend Python, the JSON-field gotcha).
- **No photo is required** (owner, 2026-10-21). "Yes" offers optional remarks and no image; "No" offers one optional
  image of the problem, for reference, instead of the remarks. An image is kept in `audit_proof` and in the history
  row's `declaration` field (labelled "File"); an audit without one simply shows no View photo link.

## Doctypes

| Doctype | What it holds |
|---|---|
| **Asset Category** | `category_type` Project / IT; `audit_required` (Admin switch) |
| **Asset Master** | The asset; `current_assignee` (read-only, synced from the assignment), `department`, `asset_condition`, `lost_damaged` (read-only Check, written only by `api/assets/lost_damaged.py`), IT credentials (Password fields); `asset_history` child table |
| **Asset Management** | The current assignment: holder, declaration, `received` (+ date; `returned` + date unused since 2026-10-26), and the open audit: `audit_status`, `audit_month` (`MM/YYYY`), `last_audit_on`, `audit_proof`, `audit_overdue_since`, `audit_answers` |
| **Asset History** (child of Asset Master) | One row per change: `event`, `assigned_to`, `done_by`, `done_on`, `declaration` ("File"), `from_department` / `to_department`, `reason`, `audit_answers` |

History events: Asset Added, Assigned, Declaration Signed, Declaration Uploaded, Unassigned, Department Set,
Audit Requested, Audit Fulfilled, Audit Missed, Asset Lost/Damaged, Asset Found/Repaired.

`audit_month` is Data `MM/YYYY`: compare it for equality or as a date (`to_date(audit_month, 'MM/YYYY')`), never in
text order.

## Backend map

| Where | What |
|---|---|
| `api/assets/assign.py` | `assign_asset`, `unassign_asset`; `end_assignment` (shared with Mark as Lost/Damaged) |
| `api/assets/lost_damaged.py` | `mark_lost_damaged`, `mark_found_repaired` (Admin / HR; row lock first) |
| `services/asset_lost_damaged.py` | Pure Lost/Damaged rules: `lost_damaged_refusal`, `reason_text` |
| `api/assets/declaration.py` | `sign_declaration` (holder; Redis lock while the PDF renders), `read_declaration_form` (holder; the blank form, whatever the project) |
| `api/assets/audits.py` | `submit_audit` (holder), `set_category_audit` (Admin) |
| `api/assets/history.py` | `get_asset_history` (named filters; the Fulfilled list), `get_asset_history_table` + `get_asset_history_facets` (the History tab's data table and its filter counts; share `_table_conditions`) |
| `api/assets/mine.py` | `get_my_assets`: the caller's own assets, whatever project they are booked against |
| `api/assets/projects.py` | `get_won_projects`: the Assign dialog's project picker |
| `services/asset_audit.py` | Pure audit rules: cycle month, history texts, `clean_answers`, `submit_refusal` |
| `services/asset_audit_open.py` | Opens / rolls audits: `due_assignments`, `open_due_audits`, `roll_missed_audits` |
| `services/asset_history.py` | `add_history`, `rename_person` |
| `tasks/asset_audit.py` | The 28th and 7th jobs (`hooks.py` scheduler) |
| `integrations/controllers/asset_management.py`, `asset_master.py`, `asset_category.py` | Doc events: history rows, holder sync, audits opening on a declaration or a category switch |

## Frontend map

| Where | What |
|---|---|
| `src/pages/Assets/AssetsPage.tsx`, `AssetsRoute.tsx` | The Assets page and its route guard (`canViewAssets`) |
| `src/pages/Assets/utils/permissions.ts` | Every asset permission; mirrors `services/role_profiles.py` |
| `src/pages/Assets/components/SubmitAuditDialog.tsx` | The holder's audit form (the question; remarks on Yes, description + optional image on No) |
| `src/pages/Assets/components/AssetAuditList.tsx`, `AuditFulfilledList.tsx` | Asset Audit tab: Pending / Fulfilled (List and Answers views) |
| `src/pages/Assets/components/AssetHistoryList.tsx` (+ `hooks/useAssetHistoryFacets.ts`) | History tab: server data table, header filters with counts |
| `src/pages/Assets/components/AssetHistoryCard.tsx`, `AuditAnswers.tsx`, `AuditStatusRow.tsx` | The asset page's history, the answers dialog, the audit line on a card |
| `src/pages/users/components/UserAssetsTab.tsx` | The holder's profile cards |
| `src/utils/assetAuditQuestions.ts` | The audit question (the only copy) |
| `src/utils/appAccess.ts`, `src/hooks/useAppAccess.ts`, `src/components/layout/AppAccessGate.tsx`, `AccessBlockedCard.tsx` | The app access gate: pending asset tasks (and no project) lock the app |
| `src/utils/assetAudit.ts`, `assetHistory.ts` | Audit / history display rules (cycle mirrors `services/asset_audit.py`) |
| `src/pages/Assets/components/LostDamagedDialog.tsx`, `LostDamagedNotice.tsx`, `hooks/useLostDamagedMarks.ts`, `src/utils/assetLostDamaged.ts` | Mark as Lost/Damaged / Found/Repaired (with the holder's audit record), the assignment card of a marked asset, the Lost/Damaged sub-tab's "Marked" column (the sub-tab itself is `UnassignedAssetsList` with `lostDamaged`) |

## Tests

Backend (run each with `--module`; they hit the live localhost DB and roll back their own fixtures):
`services.test_asset_audit`, `services.test_asset_unassign`, `services.test_asset_department`,
`services.test_asset_project`, `api.assets.test_audits`, `test_history`, `test_first_history_patch`,
`test_declaration`, `test_mine`, `test_assign_access`, `test_projects`, `test_returns_removed`, `test_lost_damaged`, and the doctype
tests `asset_management` (plus `asset_master` and `asset_category`, which hold no tests yet).

Frontend (vitest, in the container): `src/utils/appAccess.test.ts`, `assetAudit.test.ts`, `assetAuditAnswers.test.ts`,
`assetHistory.test.ts`, `assetDeclaration.test.ts`, `assetDepartment.test.ts`, `assetUnassign.test.ts`, `assetLostDamaged.test.ts`,
`ownAssets.test.ts`; `src/pages/Assets/returnsRemoved.test.ts`, `utils/assetListLinks.test.ts`,
`utils/permissions.test.ts`.

**Returns removed (2026-10-26) -- guard tests:** `api/assets/test_returns_removed.py` (backend) and
`frontend/src/pages/Assets/returnsRemoved.test.ts` fail at once if anything of returns comes back (the endpoints,
the Return button / tab / badge, the two history events, the audit skipping a `returned` row, the return note) and
if what must stay goes with it (Unassign's "Returned – no longer needed", Received, the other sub-tabs and audit
notes, the unused `returned` columns). Each failure message says what was removed and why.

### Residence check (`python3 scripts/residence_check.py`, from the app root)

It counts violations across the whole working tree against `scripts/` baselines, so it fails on unrelated work too.
Never raise a baseline to make it pass. Asset files that already carry violations, so a change there must not add
to them:
- `frontend/src/pages/users/components/UserAssetsTab.tsx` -- S1 (over 500 lines: 710 after returns were removed,
  818 before) and A1 (one `catch (error: any)` in the Unassign handler; `unknown` is the fix).

Removing returns (2026-10-26) added no violations: no new `any` in the changed files, no file newly over 500
lines. The check still failed then (S1 338 -> 342, A1 1754 -> 1756) from outside assets: the baseline already
fails on committed `develop`.
