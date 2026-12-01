# BoQ merged rows: the review screen, the pricing editor and the Category column

When a client's BoQ merges a Unit, Qty, Rate or Amount cell down over several rows, each row below the merge's top is
a merged row (#1774; under a merge over no Rate or Amount cell, a row with its own Qty or Rate is not, owner
2026-11-28): the review screen shows it as a Note under its top row with a `Merged into row N` pill and a
blank quantity, or its own quantity, read-only, from a cell the merge does not cover (#1788; Q2), and the pricing
editor locks it by every path, rate, BCS cost, remark, colour, category, Looks
OK and document-vs-formula choice alike (#1775, #1780, #1781), and shows none of the values stored on it before it was
known to be merged (#1773 review), as does the read-only sheet viewer; the carries land nothing on it (#1783), and the downloads leave its stored values
out and say how many.

## Sub-features

What each part proves, and where the server side is proven instead of here:

A merged row is a Note under its merge's top row (#1788), whatever its own cells hold. On the review screen it has
no expand caret (the cell stays, empty), so its detail panel cannot be opened and its type and parent cannot be
changed there; every other row keeps its caret. The `Change row type` confirm on a top row names the merged rows
that stay under it (`Rows 10 and 11 are merged into this row and stay under it.`); the restructure modal, for a top
row that also has rows to place, shows the same line. The server's refusal of a type or
parent change on a merged row is proven by `api/boq/wizard/test_merged_rows_note.py`, not by this walk.

In the pricing editor (#1775) a merged row's rate is locked by every path, even under `Price any row`: the row shows a
lock in its Excel-row cell (hover text `Merged with row N in the client's file. Price it on row N.`), a grey tint, the
same `Merged into row N` pill, and blank Qty, Rate and Amount; it has no rate box and a paste onto it is skipped. The
server also refuses a rate saved on it; that is proven by `api/boq/wizard/test_merged_rows_pricing.py`, not by this
walk (the screen never lets a save reach it).

A merged row takes no category (#1780): its merge's top row carries the item and its category. In the pricing editor
its Category cell is never amber, and a click or Enter on it opens no category picker. It never counts as a row that
needs a category, so the banner, Check Category, the category gate and the freeze summary leave it out. The server's
refusal of a category saved on it, the classify run's `merged` skip reason and the freeze's stamps are proven by
`api/boq/wizard/test_merged_rows_category.py`, not by this walk.

Nothing else is entered on a merged row either (#1781): no BCS Cost box (hover text `Merged with row N in the client's
file. Make changes on row N.`), no remark editor, no colour picker
(cell or whole row), no document-vs-formula chooser, and no entry in the review list. A paste, cut or fill onto one is skipped and counted `on merged rows`. BCS cost on every other
row, a qty-less Preamble included, is unchanged. The server refuses all five saves on a merged row, naming its top
row (`TestMergedRowInputsRefused` in the same test module).

Dormant values (#1773 review): a remark, colour, BCS cost or category stored on a merged row before it was known to be merged stays in the DB but shows nowhere in the pricing editor, the Summary panel's cost side skips it, and a merged row has no review-list entry (it gets no flag, and its remark is hidden). Both priced downloads leave its rate, remark, colour and BCS cost out and their result notes say per sheet how many values (and BCS costs) on merged rows were left out; `walk_boq_merged_rows_job.py` walks that on a real BoQ (`job-download`), and `api/boq/wizard/test_export_merged_rows.py` proves it too.

Copy-forward and the revision carry land nothing on a merged row of the version they write to: no rate, BCS cost,
category, remark, colour or dismissal. Each such skip is reported under the merged-row reason.

- `merged-pill` each merged row's Description cell starts with `Merged into row N`; its hover text says its figures
  belong to row N. A top row or any other row has no pill. The review screen and the pricing editor share it.
- `merged-qty-blank` on the review screen, a merged row's quantity cell (Total Quantity, or a per-area Quantity) is
  blank, not 0. The top row shows its real quantity.
- `merged-own-qty` (owner decision Q2) on the `Merged rows own qty walk` BoQ, Rate and Amount are merged down rows 6-8
  and each row has its own Qty: merged rows 7 and 8 show 3 and 2 on the review screen and in the pricing editor,
  read-only (no box), with Rate and Amount blank and no rate box; top row 6 shows 4. The DB's nodes agree. On the review
  screen rows 7 and 8 raise no flag (no `Check type`, no "rows to check" box): a merged row gets no review flag.
- `viewer-dormant-hidden` (#1773 review Q9) the read-only sheet viewer (a click on the BoQ's row on a Won project's
  BoQ tab) shows none of merged row 8's dormant remark, BCS cost, category or colour; top row 7's yellow shows.
- `merged-db` the BoQ Review Rows and the committed BOQ Nodes hold the same `merged_into_row` (0 = not merged).
- `merged-note` on the review screen rows 8, 10, 11 and 16 are a Note with parent `↑ N` (their top row) and no
  expand caret; rows 5-7, 9, 12-15 and 17 keep their caret, and row 7's opens its detail panel. The DB's Review Rows
  agree (type note, parent the top row).
- `merged-confirm-line` picking another type for row 9 opens the `Change row type` confirm with `Rows 10 and 11 are
  merged into this row and stay under it.`, row 7's with `Row 8 is merged into this row and stays under it.`, and
  row 6's with no such line. The walk cancels each, so nothing is written.
- `pricing-lock` in the pricing editor each merged row shows the lock, its hover text and the grey tint; no other row
  does.
- `pricing-blank` a merged row's Qty, Rate and Amount cells are blank, and it has no rate box.
- `pricing-price-any-row` with `Price any row` on, every other row (the Preamble too) has a rate box; a merged row
  still has none.
- `pricing-paste-refused` copying a top row's rate and pasting it onto a merged row's rate writes nothing: the screen
  says `Wrote 0 cells; skipped 1 on merged rows.`, the cell stays blank, and the DB holds no BoQ Cell Pricing on a
  merged row.
- `category-locked` on a sheet where every other item row has a category, no banner says rows still need one; a
  merged Line Item's or Preamble's Category cell is not amber, shows no pointer and opens no picker on a click, while
  a top row's opens it. The DB's category gate and freeze summary count 0 blank rows, and no merged row holds a
  category.
- `inputs-bcs` a merged row has no BCS Cost box and its hover text names the top row; the Preamble and every item row
  keep theirs. Row 7 takes a cost; pasting it onto row 8, or filling it down over rows 7-8, writes nothing
  (`Wrote 0 cells; skipped 1 on merged rows.`). The right-click menu's Cut is disabled on row 8's cost cell (enabled
  on row 7's), and Ctrl+X there says `Cut 0 cells; skipped 1 (not writable).`. The DB holds no BoQ Row BCS Rate on a
  merged row.
- `inputs-remark` a merged row has no remark editor. Row 7 takes a remark through
  its editor; pasting it onto row 8 writes nothing, the menu's Cut is disabled on row 8's remark, and row 8's stored
  remark is unchanged.
- `inputs-colour` hovering a top row's Amount cell shows the colour picker; a merged row's never does. The whole-row
  apply lives inside that picker, so it is gone with it.
- `inputs-choice` row 14 (Rate and Amount merged across one row, so not a merged row) shows the document-vs-formula
  chooser in its Amount cell; a merged row's Amount cell has none.
- `inputs-review-list` merged row 8 has no entry in the review list; row 7's keeps Looks OK. The DB holds no
  dismissal or choice on a merged row, and no colour or cost beyond the seeded dormant ones.
- `dormant-hidden` merged row 8's seeded remark, BCS cost, Amount colour and category show nowhere (blank cells, no colour
  border), while top row 7's yellow border and category show. The DB keeps the seeded records.
- `carry-copy-forward` in the copy-forward dialog each merged row is `Skipped` with the reason `Merged into row N in the
  current version -- not copied.` (N its top row: row 11's is 9), and a layer
  that had a record on a merged row notes its merged-row skips.
- `carry-applied` applied with the Remarks and Cell colours layers ticked, each carry lands rates on top rows 6, 7, 9
  and 15 and the remark and colour on row 7, and no record on a merged row; a merged row has no `Copy row N` box.
- `spec-parse` (S1-S3, S6, S7) on the review screen each merged row keeps its own description and shows no qty; the
  top rows keep their unit and qty; rows 12-14 (the Description-only merge and the merge across Rate and Amount) are
  unmarked with the reader's values, and rows 1-3 (title merges) are no data rows. The Review Rows agree.
- `spec-counts` (S15) on the spec BoQ the count reads `7 of 8 priceable lines priced`, `Unpriced only` lists row 17 and
  no merged row, the review list flags row 17 `Needs rate` and has no merged-row entry, and the Summary's grand total
  is 304,200 (the workbook's item amounts, row 17 at 0), though merged row 8 keeps a qty of 1 and an amount of 100,000.
- `spec-suggest` (S16) a merged row has no tick box; `Suggest rates` asks about the whole sheet's 8 rows (cancelled);
  the suggestion population and the matching cards hold no merged row.
- `spec-refusals` (S13) each per-row save (rate, with and without Price any row; BCS cost; remark; colour; Looks OK;
  document or formula; category), POSTed as the walk's user on merged row 8, is refused with a message naming row 7,
  and nothing is stored.
- `spec-freeze` (S18) Freeze Classification banks a snapshot with no merged row and stamps no category on merged row 8
  (it holds a dormant one); top row 7 is stamped. Unfreeze follows.
- `spec-rate-gestures` (S9) the menu's Cut is disabled on merged row 8's rate (enabled on row 7's), Ctrl+X there cuts
  nothing, and filling row 7's rate down onto it says `Wrote 0 cells; skipped 1 on merged rows.`.
- `spec-revision` (S34) `Merged rows spec walk revision`, a revised upload of the spec BoQ from a workbook with C:F
  unmerged on rows 7-8 and merged down rows 12-13, marks rows 10, 11, 13 and 16 by its own parse (its original keeps
  8, 10, 11 and 16), and its pricing editor locks exactly those.
- `carry-revision` in the revision carry dialog the sheet's `skipped` count includes the merged rows, its "not carried"
  list labels each one `Merged into row N`, and the layers note their merged-row skips.
- `job-run` (S27-S29, S31) `merged_rows_job.run()` over every BoQ marks old committed BoQs; not one record a person
  entered (rates, BCS costs, categories, remarks, colours, dismissals, choices) changes or goes (a digest of every row
  of each doctype, before and after); on the named old BoQs a marked row's figures are kept or zeroed and no unmarked
  row's figure moves; a second run skips every finished BoQ, and a forced rerun of two BoQs marks nothing; the DB is
  then as the first run left it.
- `job-locks` (S27, S28, S32) on real old BoQs (`BOQ-26-00430` `MATRIX HVAC BOQ`, 15 rows), the pricing editor, scrolled
  through its whole virtualised grid, locks exactly the rows the job marked, each lock naming its top row; no merged
  row shows a rate or amount, and its Total Quantity shows only its own stored qty (#1773 Q2), else blank.
- `job-download` (S21-S26, S32) both priced downloads of `BOQ-26-00430` and `BOQ-26-00034`, saved and compared cell by
  cell with the BoQ's original workbook: the sheet's merges are exactly the original's; every stored rate on a row
  that is not merged is in its cell, and a merged row's figure cells keep the original's values; no cell's border or
  number format changes; the BCS columns hold each top row's cost and nothing on a merged row (a sheet with BCS off
  gets none, and the download says why); the count left out equals the DB's records on merged rows, and the result
  note says it in the hub's words (`<sheet>: N values and M BCS costs on merged rows were left out.`). The client
  download also checks that the job's marks are the merged rows the workbook itself holds, read by the spec's words.

## How to get to it (user POV)

As an Estimates Executive: sidebar `Projects` -> search the project -> its `BoQ` tab -> `Edit BoQ` on the BoQ ->
the sheet's `Review` button (review screen), or the hub's `Tendering` button (pricing editor, committed BoQs only).

The carries: the committed copy-forward BoQ's `Tendering` -> the Version picker -> Version 1 -> `Copy rates forward`, and the revision BoQ's `Tendering` -> `Carry rates from original`. The downloads: the hub's `Export` -> `Download priced tender`, or `Download priced tender with BCS` (admin and estimation only).

## Driving it with drive.py

Seed once: `devenv.sh script <task> BIN/boq_merged_rows_seed.py` makes the parsed BoQ `Merged rows walk`,
`devenv.sh script <task> BIN/boq_merged_rows_pricing_seed.py` the committed BoQ `Merged rows pricing walk` (with a
formula and categories, so the top rows can be priced), and `devenv.sh script <task>
BIN/boq_merged_rows_category_seed.py` the committed BoQ `Merged rows category walk` (merged rows 8 and 10 retyped to a
Line Item and a Preamble, every other item row categorised), all from the shared fixture workbook
(`services/boq_parser/tests/fixtures/synthetic_merged_items.xlsx`), and `devenv.sh script <task>
BIN/boq_merged_rows_own_qty_seed.py` the committed BoQ `Merged rows own qty walk` (its own made-up workbook, written to
the site's private files). Each prints `BOQ` and `PROJECT`.
Then `BIN/walk_boq_merged_rows.py --task <task> --user <email> --password <pw> --boq <review BOQ> --pricing-boq
<pricing BOQ> --category-boq <category BOQ> --own-qty-boq <own qty BOQ> --project "<PROJECT>"`. On the review screen it asserts the pill and a
blank Total and Block A quantity on rows 8, 10, 11 and 16, and the tops' quantities (7: 1, 9: 3, 15: 6). In the
pricing editor it asserts the lock, hover text, tint, pill, blank figures and no rate box on those rows and no lock,
tint or pill on every other row from 5 to 17 (each item row with a rate box), then `Price any row` and the refused
paste of row 7's 100000. Then the other inputs (#1781): the cost boxes, remark editors, colour pickers and choosers
on every row, a cost of 500 and a remark typed on row 7, and the refused cost paste, cost fill-down and remark paste
onto row 8, and the review list. The pricing seed turns BCS on and stores row 8's old note as a plain record (the
screen can no longer save one there). On the category BoQ it asserts `category-locked` on rows 8 and 10 and a
picker on row 7. DB reads: `BIN/boq_merged_rows_db.py` (`db.txt`), `BIN/boq_merged_rows_pricing_db.py`
(`db-pricing.txt`, which also lists the current BCS, remark, colour, dismissal and choice records) and
`BIN/boq_merged_rows_category_db.py` (`db-category.txt`). Then `merged-own-qty` (the own-qty seed's `NODES` line,
`db-own-qty.txt`) and `viewer-dormant-hidden`: on a project not yet Won the row click opens the hub, and the walk
prints `NOT WALKED viewer`. It exits 1 on a miss.

Seed: `devenv.sh script <task> BIN/boq_merged_rows_carry_seed.py` (prints `COPY_BOQ`, `REVISION_BOQ` and `PROJECT`).
Walk: `BIN/walk_boq_merged_rows_carry.py --task <task> --user <email> --password <pw> --project "<PROJECT>"`. It opens
each dialog through `Tendering` (copy-forward: the Version picker, then Version 1, then `Copy rates forward`; revision:
`Carry rates from original`), ticks the Remarks and Cell colours layers (both unticked by default), and applies it
(`Copy N changes forward`, `Carry`). `BIN/boq_merged_rows_carry_db.py` reads each destination back
(`db-copy-forward.txt`, `db-revision.txt`). The seed clears both destination versions on each run, so the walk reruns
onto the same empty version. BCS cost, category and dismissal carries are proven by
`api/boq/wizard/test_merged_rows_carry.py`.

The spec's other stories: seed `devenv.sh script <task> BIN/boq_merged_rows_spec_seed.py` (the committed BoQ `Merged
rows spec walk`: merged rows 8 and 10 retyped to a Line Item and a Preamble, a dormant category and a kept qty, rate and
amount on row 8, row 17's rate and amount 0, BCS on; and its revision `Merged rows spec walk revision` from its own
workbook in the site's private files; prints `BOQ` and `REVISION_BOQ`), plus the review seed above. Walk:
`BIN/walk_boq_merged_rows_spec.py --task <task> --user <email> --password <pw> --review-boq <Merged rows walk>
--spec-boq <BOQ> --revision-boq <REVISION_BOQ> --project "<PROJECT>"`. Each check names its user story (`S1` .. `S34`). It reads
`BIN/boq_merged_rows_spec_db.py` (`db-review.txt`, `db-spec-*.txt`, `db-revision.txt`) and saves the refusals'
messages as `refusals.json`. It freezes the spec BoQ's classification and unfreezes it again, so a rerun starts
unfrozen (the snapshot batch each freeze banks is kept by design).

Old BoQs (the job and the downloads; both fetch client workbooks from the bucket, so only with the owner's OK): into
one folder, `devenv.sh script <task> BIN/boq_merged_rows_job_db.py <BOQ ...>` (its last line) as `snap-0-before.json`;
`devenv.sh script <task> BIN/boq_merged_rows_job_run.py` (the job over every BoQ, timed, printing `SUMMARY <json>`)
as `run-1.log`; the snapshot again as `snap-1-after.json`; the runner again as `run-2.log`; the runner with the
download BoQs named (it forgets them first, so they are read again) as `run-3-forced.log`; the snapshot as
`snap-2-rerun.json`. Then `BIN/walk_boq_merged_rows_job.py --task <task> --user <email> --password <pw>
--job-dir <folder> --lock "<BOQ>:<sheet>" ... --download <BOQ> ...`. It reads `BIN/boq_merged_rows_download_db.py`
for each BoQ (with a folder, it also fetches the original workbook into the env's `tmp/`, once), saves each download
and its response beside the screenshots, and compares them in the env with `BIN/boq_merged_rows_download_check.py`.

## Gotchas

- On an env with no background worker the review screen says `The automatic check is still running on this sheet`;
  that does not hide the rows or the pill.
- At 390px the review screen's Description column is off-screen until the table is scrolled sideways, and the
  pricing grid is squeezed beside the Rate suggestions panel; the walk asserts at desktop width and saves 768px and
  390px screenshots.
- A seed's formula save takes the single-editor lock as the script's user; the pricing and category seeds free it, or
  the sheet opens read-only ("being priced by Administrator").
- The browser's own hover text does not show in a headless screenshot; the walk reads the `title` instead.
- The parser types every merged row of the fixture as a note, which no category surface counts, so the category seed
  retypes rows 8 and 10 on every run. The walk detects an open picker by Radix's popper wrapper
  (`[data-radix-popper-content-wrapper]`), and its row 7 check proves that detection works.
- Not walked, with the reason:
  - Undo/redo onto a merged row: no write ever lands on one, so no history entry points at one. The replay gate
    (`isBcsDeltaWritable`, through `isBcsWritableRow`) is covered by vitest.
  - Looks OK and Restore on a merged row: a merged row has no review-list entry (no flag, and its remark
    is hidden), so neither shows. `priceability.test.ts` proves it gets no flag or divergence entry.
  - The server refusals through the screen: the screen never lets a save reach them. `walk_boq_merged_rows_spec.py`
    POSTs each save as the walk's user (`spec-refusals`), and `TestMergedRowInputsRefused` proves them too.
  - A template made from a committed BoQ (S33): `Set as master template` replaces the env's one master template in
    place, removing the rows of the master copied from production, and making a BoQ from it needs the clone worker
    an env does not run. `test_template_merged_rows.py` proves it.
- The job and the downloads fetch client workbooks from the bucket: run `walk_boq_merged_rows_job.py` only with the
  owner's OK. A seeded BoQ cannot stand in: its `source_file_url` is the local fixture, and the download refuses it
  (`Cannot derive S3 key from source_file_url`).
- A real project may be a tendering project: the walk tries `Won Projects`, then `Tendering Projects` (which clears the
  search), and its tab reads `BOQs`, not `BoQ`. Its name can hold runs of spaces and tabs, which an accessible name
  collapses. The hub's `Export` button needs `exact=True`, or it hits a card's `Export CSV`.
- The host's Python has no openpyxl, so the workbook comparison runs in the env (`devenv.sh script`).
- The clipboard message clears itself after 4 s, and the paste and fill checks expect the same text: the walk closes
  the message before each gesture so a check can never read the previous one.
- The remark typed on row 7 carries the run's evidence folder name: an unchanged remark leaves the editor's Save
  disabled, so a fixed text would stall a rerun.
- A review-list entry's text runs its row number into its badge (`Row 17NEEDS RATE`), so `\b` after the number
  never matches: match `^Row 8(?!\d)`.
- A BoQ list row filtered by `has_text="Merged rows spec walk"` also matches `Merged rows spec walk revision`; the
  spec walk matches the title with `(?! revision)` after it.
- The carry dialogs' Remarks and Cell colours layers start unticked; an apply without ticking them carries rates only.
- Fill down is driven by keyboard (row 7's cost box, Escape, Shift+ArrowDown, Ctrl+D); a shift-click on the merged
  row's read-only cell does not extend the selection.
