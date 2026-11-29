# Bulk Import Transactions

An accountant imports a bank, card, cashbook, Cashfree or Porter statement, and each statement line is matched to
the payment or expense it settles, or skipped. The page lists every line by match state; Import history lists the
past imports by source and month.

## Sub-features

- `bit-tabs` the line tabs, each with a count: `All`, `Not Matched – Outflow`, `Not Matched – Inflow`,
  `Matched / Settled – Outflow`, `Skipped`, `Awaiting Bank Line`, and `Internal Transfers` after the Settled tabs
  (spec #1619; see [Internal Transfers](./internal-transfers.md)).
- `bit-filter` the column filters (`Filter Source`, `Filter Status`, `Filter Amount`, …) and the date range
  (`All time`).
- `bit-import` `Import statement` opens the dialog `Import a bank statement` with a `Source` combobox.
- `bit-history` `Import history` opens a dialog with one tab per source (`Cashfree`, `Credit Card`,
  `ICICI Bank Statement`, `Cashbook`, `Porter Statement`) and a `Statement month` combobox.
- `bit-confirm` `Confirm <n> matched` settles the ticked matches (disabled at 0).
- `bit-cashbook-resume` a pinned Cashbook import whose job stopped part-way shows `Stopped: N lines still waiting`
  (or `Stopped: M bills still to copy`, or both, when it died before its late bill copies) and
  `Resume` above the tabs; while its job runs, `Creating… X created, N still waiting.` (#1589, code review S1, S2).
  Once the job is done, the same panel lists any bill not copied with its reason (code review S3).
- `bit-cashbook-invoices` a Cashbook Review says `N spends: A with 1 file, B with 2–4 files (merged), C will wait for an
  invoice`; after Create each spend's bills are its Expense's invoice (Paid tab `Edit Inv`, or `View invoice` in the
  Expenses list), and the finished job lists any spend whose bills were not copied (#1591). An env cannot reach the
  bill storage: seed with `DEVENV script`, running `_cashbook_worker` with `cashbook_bills.fetch_bill` patched.
- `bit-cashbook-collect` a Collect payment is a wallet spend like any other (#1708, ADR-0015 Amendment C): a Cashbook
  Review counts it in `N expense records` and lists it in its ledger group (no amber `shop-requested payments` box),
  and the import's job creates its Expense (Cashbook marker, `payment_ref` = its Txn Id) with its bills as the
  invoice. Walked by `BIN/walk_cashbook_collect.py` (seed `BIN/cashbook_collect_seed.py`, DB read
  `BIN/cashbook_collect_db.py`), as an Accountant.
- `bit-cashbook-refunds` a Cashbook Review lists `N paired wallet
  refunds …` (a refund giving back a whole Wallet Spend or Collect Payment on the same statement: both lines Skipped,
  no Expense). A wallet credit is no longer an open line (#1720, `cashbook-credits.md`); a line unreconciled or
  re-opened by hand sits on `Not Matched – Inflow` with `Choose`, which
  offers the card-credit choices (project / non-project inflow, waiting or new vendor refund, Skip transfer) (#1594).
  The summary's `Received` counts them (all deposits, all undecided) and its counter matches the Inflow tab: a
  refund's raw status REFUNDED is money that moved, not a failed transfer (story 42).
  A non-project inflow needs the File folders `Home/Attachments`; a template without them refuses it with
  `Could not find Folder` (seed them with `frappe.core.doctype.file.utils.make_home_folder`).
- `bit-cashbook-refund-expense` an unpaired wallet refund (#1709, ADR-0015 Amendment D) is listed apart on Review
  (`N wallet refunds will be booked as minus expenses: each where its spend is booked, or else where its remark
  says`, each with `reduces <spend Txn Id> (<its Expense> | no Expense yet | created by this import)`, its ledger,
  project and type); the header
  (`N expense records`, ₹) counts the spends only. The job books it as a Paid Expense of minus its Credit on the
  spend's Expense's ledger, project and type, else where its remark places it (a project it names, else a Non Project
  Expense typed from it, else Petty Cash; #1720). It
  reads green `−₹…` on Project / Non-Project Expenses -> Paid, has no Upload / Edit Inv on Payment Done (nor does a
  card refund), is not in Pending Invoices Upload -> Cashbook, and Unreconcile (Admin, Accountant Lead) on
  `Settled – Inflow` deletes it and reopens the line on `Not Matched – Inflow`.
- `bit-cashbook-cutoff` a Cashbook line dated before 1 Apr 2026 is left out and not stored (#1707): Review, the
  Create progress and the import's Import history row say `N lines before 1 Apr 2026 left out`; a file of only such
  lines reads `Not imported. All N lines in '<file>' are dated before 1 Apr 2026 …` with `Create 0 records` disabled.
  Such a line counts toward neither the import period nor a ₹0-record fill (#1715, `cashbook-cutoff.md`).
- `bit-cashbook-1711` the stories above, with a Collect payment's pairing and its Skip by hand once open, are walked
  by `BIN/walk_cashbook_refunds.py` (seed `BIN/cashbook_refunds_seed.py`, DB read `BIN/cashbook_refunds_db.py`), as
  an Accountant and an Accountant Lead. Its step 12 (`--part tier-export` alone) exports Project Payment & Expense
  -> Payment Done / Reconciliation Done and holds the CSV's Tier to the DB: SYSTEM on every Expense an import made
  (#1710; the screen shows no Tier column since 7c9bcdf81, only the export), AUTO / L1 / L1+L2 on the rest
  (`BIN/approval_tier_export_db.py`).

- `bit-cashbook-move` Move a Cashbook spend's expense (#1757, spec #1753; the domain's Rectify). On a Settled Cashbook
  line whose expense the import created, Admin and Accountant Lead see `Move to a project` (a Non Project Expense)
  or `Change project` (a Project Expense), with no Unreconcile beside it where Move accepts the line (#1762); ticked Cashbook lines get the same in the toolbar, or
  `Move N expenses` when their ledgers are mixed. An Accountant sees none. The dialog (titled the same) shows each
  line's Txn Id, amount, `Now: <placement> (<expense>)`, then `Date`, `Spent by` / `Paid to` (`Back to` / `From` on
  money coming back), `Remark`, and `Bill: Open <verdict>: <remark>`; then `Move to` (Won projects and `No project
  (Non-Project expense)`), `Expense type` (the ledger's types, its own when it fits), `Reason (required)`, and the
  run button in the title's words. The result reads `N expense(s) moved to <project | Non Project>.` A refused line
  says why before confirm (not Paid, a Reimbursement's, an Expense Request's, a Payment TDS Deduction, a split line, a
  bill being read, a spend without its refund ticked). The same dialog opens from a Cashbook expense's edit dialog
  (Project or Non-Project Expenses -> Paid -> the pencil): its Project row is locked, with the link `Change project` /
  `Move to a project` to the line in Bulk Import (`?move=<line>`), for the undo roles only. Walked by
  `BIN/walk_cashbook_move.py` (seed `BIN/cashbook_move_seed.py`, DB read `BIN/cashbook_move_db.py`), as an
  Accountant Lead and an Accountant. The Expense lists have no Txn Id search: the walk searches by `Comment`,
  `Imported from <batch>`.
- `bit-card-move` Move a card spend's expense to a Won project (#1761, spec #1753 stories 4, 43, 55-59; ADR-0039
  Amendment F). On a Settled Credit Card line, the same button, toolbar, dialog and run as `bit-cashbook-move`, for the
  same roles. The dialog's details row reads `Date`, `Card holder`, `Merchant`, `Statement: <months> · <statement>`;
  a card spend's type (Misc. Expenses) is Non Project only, so `Expense type` starts blank on a move to a project. A
  card refund's line is refused ("This is a card refund, which stays a Non Project Expense. ..."). The moved spend
  keeps its statement link and is still listed in Vendor Invoice Recon -> Pending Invoices Upload -> `Credit Card`,
  its Holder the card holder (the Project Expense's Paid by). A card spend's edit dialog (either ledger) locks its
  Project row with the link `Change project` / `Move to a project` to its line, as a Cashbook expense's. Walked by `BIN/walk_card_move.py` (seed
  `BIN/card_move_seed.py`, a made-up card import Created inline; DB read `BIN/card_move_db.py`), as an Accountant
  Lead. The Settled tab's search finds the card line by its SerNo; the Credit Card tab's by the holder.

- `bit-cashbook-move-transfer` Move a Cashbook spend to Internal Transfer (#1762, spec #1753 stories 13, 27-28, 53-54).
  The Move dialog's `Move to` list ends with `Internal Transfer` on Cashbook lines. Chosen, it asks no type: `From`
  (the wallet, `Cashbook Employee Wallet`, fixed) and `To` (a place select, `#move-it-other`) for a spend, the other
  way round for money coming back, `Own side` / `Other end` for a spend ticked with its refund; `Detail`
  (`#move-it-detail`) starts as the wallet holder. The run button reads `Move to Internal Transfer`; the result
  `1 expense moved to Internal Transfer.` The expense is gone, the line moves to the `Internal Transfers` tab, and its
  record (the violet link in the Outcome cell, opening Desk) shows the bill as `Proof`. A Settled line Move accepts
  shows no `Unreconcile` (the row's `can_move`); a refused line, or one Linked to an existing record, keeps it. Ticked,
  the toolbar's `Unreconcile N` stays (owner ruling 2026-11-26: the last correction for a created expense Move cannot
  fix, such as a Link to an existing record). Walked by `BIN/walk_move_to_transfer.py` (seed `BIN/cashbook_move_seed.py`,
  DB read `BIN/move_to_transfer_db.py`; the Linked line is read from the env's own data), as an Accountant Lead.

- `bit-bank-move` Move an expense a person created from a bank or Cashfree line with Create (#1760, spec #1753). On a
  Settled ICICI Bank Statement or Cashfree line whose one live match was created by the import (Create), the undo
  roles see `Move to a project` / `Change project` beside Unreconcile, by the Cashbook label rule; a line Linked to a
  payment or an existing expense shows none (the row's `matches[].created_by_import`). Ticked lines of one statement
  move together; another statement's line ticked with them turns the toolbar button off. The dialog shows each line's
  UTR, amount, `Now: <placement> (<expense>)`, then `Date`, `UTR`, `Beneficiary`, `Remark`; then `Move to`,
  `Expense type`, `Reason (required)`. A line settled to more than one record is refused. Every Move (any source)
  keeps the old expense's pay-to account, approval dates and comments (owner, 2026-11-26). Walked by
  `BIN/walk_bank_move.py` (seed `BIN/bank_move_seed.py`, DB read `BIN/bank_move_db.py`), as an Accountant Lead; the
  Bulk Import search finds a line by its UTR.

- `bit-create-shared-tran-id` Create an expense from ICICI Bank Statement lines that share one Tran. Id. An open
  debit line's `Choose` opens the decision dialog; `Create a new expense` shows the form (`Kind`, `Expense type`,
  `Description`), and `Confirm → Paid` records it and the line leaves `Not Matched – Outflow`. Two different lines of
  one Tran. Id (same amount, date and direction, a remark each) each take their own expense. One bank line staged
  again by a second import takes none: `Confirm → Paid` first asks `Create anyway?` (its money is already recorded,
  naming the first copy's line and import), and `Create anyway` is refused in the dialog with `This transfer was not
  recorded.` and `Already imported in batch <import> as Non Project Expenses <the first copy's expense>.` Walked by
  `BIN/walk_icici_one_expense.py` (seed `BIN/icici_one_expense_seed.py`, DB read `BIN/icici_one_expense_db.py`), as
  an Accountant Lead; the Bulk Import search finds the lines by the Tran. Id.

- `bit-porter-move` Move a Porter order's expense (#1449, ADR-0032; wording and details #1759). A Settled Porter line's
  button, the toolbar, the dialog's title and run button, and a Porter expense's locked-project link follow the same
  rule as Cashbook: `Move to a project` (Non Project), `Change project` (Project), `Move N expenses` (mixed). Each line in
  the dialog shows `CRN`, booker, amount, `Now: <placement> (<expense>)`, then one row `From → To`, `City`, `Fare`,
  `Reverse-charge GST`, `Invoice <number>` and an `Invoice PDF` link (read per line from
  `porter_expense.get_porter_expense`). Walked read-only by `BIN/walk_porter_move.py` (DB read
  `BIN/porter_move_db.py`, which picks the env's own Settled Porter lines, one per ledger) as an Accountant Lead: it
  opens each dialog and cancels. Project Expenses has no Payment Ref (CRN) search, so the walk searches
  `Amount` and takes the row holding the CRN. The browser collapses runs of spaces in a Porter address: compare with
  whitespace normalised.

- `bit-cashbook-phrase` A Move to a project learns the remark's phrase (#1758, spec #1753 stories 47-52). Once `Move
  to` is a Won project (not `No project`), the Cashbook Move dialog shows a ticked box `Next time, put spends that
  mention “<phrase>” on this project` above the reason, with the phrase in a field (`Phrase`) pre-filled from the
  remark: the longest run of remark words that are words of the project's name, skipping a run whose every word one
  other Won project's name holds too; when no remark word is in the name, the remark word closest in spelling to one
  (one slip in five letters), unless another Won project's name spells it as near; else blank (then the run button
  waits for a phrase or an unticked box). Unticked, the field goes and nothing is learned. The result adds
  `Next time, spends that mention “<phrase>” go to <project>.`; a phrase another project already holds refuses the
  Move in a plain sentence (`'<phrase>' already puts spends on <project>, ...`). DB: an active `Outflow Import Project
  Alias` (phrase -> project, owner the mover). The box never shows for `No project` or `Internal Transfer`, nor for a
  Porter, card, bank or Cashfree line, and the write refuses a phrase sent with those sources' lines. The next
  Cashbook import places a remark holding the phrase on that project. Walked by `BIN/walk_cashbook_phrase.py` (seed `BIN/cashbook_phrase_seed.py`: two made-up Won projects
  sharing a word, so the remark names neither until the phrase is learned, a third whose name word is one letter off a
  remark word, for the close spelling, and `again` for the next import; DB read
  `BIN/cashbook_phrase_db.py`), as an Accountant Lead.

## How to get to it (user POV)

- The sidebar entry `Bulk Import Transactions` (Admin, Accountant Lead, Accountant).

## Driving it with drive.py

Preconditions:

- An Accountant that `free_users.py` lists (on the 2026-10-08 template: `urgouroji@gmail.com`; every Accountant
  Lead there is locked). `free_users.py` counts any asset holder as locked; on the 2026-11-17 template it lists none,
  yet `swathi@nirmaan.app` (Accountant) and `deepa@nirmaan.app` (Accountant Lead) sign in unlocked (no declaration
  or audit due).

- **Open the page.** `sidebar(page, "Bulk Import Transactions")`. The URL is `/bulk-import-transactions` and
  `heading "Bulk Import Transactions"` shows.
- **Choose a tab.** Click `get_by_role("button", name=re.compile(r"^Not Matched – Outflow \d+$"))`. The URL does not
  change: prove the tab by the rows.
- **Import dialog.** Click `Import statement`. `dialog "Import a bank statement"` opens with `combobox "Source"`.
  Close it with `Escape`.
- **History.** Click `Import history`. `dialog "Import history"` opens with the source tabs.
- **Resume a stopped Cashbook import.** Seed one with `DEVENV script`: stage the fixture
  (`cashbook._stage`) and run `_cashbook_worker` with `_write_one` patched to raise a `BaseException` after two
  lines. Open it from `Import history` → `Cashbook` → its month → the file name; the page pins it. Press `Resume`.
  ⚠️ An env runs no RQ worker: drain the queue with `DEVENV run <task> worker --queue long` (it does not exit; wrap
  it in `timeout`). Delete the batch afterwards (`test_cashbook_import._purge`): its fixture Txn Ids break tests.

## Gotchas

- The Import statement dialog opens on the source last used in the page: a second Cashbook import in one session
  opens as `Import a petty cash statement` at once, with no `Import a bank statement` step.
- The `Matched / Settled – Outflow` tab's name continues with its counts (`… 0 matched 0 settled`): match its start.
- Unreconcile shows only to Admin and Accountant Lead; its dialog's button is `Reverse all <n>`.

- The tab names hold an en dash (`–`), not a hyphen.
- The tab is not in the URL, so a reload returns to the default tab.
- A real import needs a statement file. Use a fixture with names changed (see `api/outflow_import` tests), never a
  real statement in the evidence folder.
