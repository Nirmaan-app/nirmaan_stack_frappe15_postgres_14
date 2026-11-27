# BoQ merged rows: the review screen, the pricing editor and the Category column

When a client's BoQ merges a Unit, Qty, Rate or Amount cell down over several rows, each row below the merge's top
is a merged row (#1774). The parse stores the top's Excel row on it (`merged_into_row`), and the review screen shows
a grey `Merged into row N` pill at the start of its Description cell and its quantity blank. The top row keeps its
own quantity, rate and amount.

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

## Sub-features

- `merged-pill` each merged row's Description cell starts with `Merged into row N`; its hover text says its figures
  belong to row N. A top row or any other row has no pill. The review screen and the pricing editor share it.
- `merged-qty-blank` on the review screen, a merged row's quantity cell (Total Quantity, or a per-area Quantity) is
  blank, not 0. The top row shows its real quantity.
- `merged-db` the BoQ Review Rows and the committed BOQ Nodes hold the same `merged_into_row` (0 = not merged).
- `pricing-lock` in the pricing editor each merged row shows the lock, its hover text and the grey tint; no other row
  does.
- `pricing-blank` a merged row's Qty, Rate and Amount cells are blank, and it has no rate box.
- `pricing-price-any-row` with `Price any row` on, every other row (the Preamble too) has a rate box; a merged row
  still has none.
- `pricing-paste-refused` copying a top row's rate and pasting it onto a merged row's rate writes nothing: the screen
  says `Wrote 0 cells; skipped 1 …`, the cell stays blank, and the DB holds no BoQ Cell Pricing on a merged row.
- `category-locked` on a sheet where every other item row has a category, no banner says rows still need one; a
  merged Line Item's or Preamble's Category cell is not amber, shows no pointer and opens no picker on a click, while
  a top row's opens it. The DB's category gate and freeze summary count 0 blank rows, and no merged row holds a
  category.

## How to get to it (user POV)

As an Estimates Executive: sidebar `Projects` -> search the project -> its `BoQ` tab -> `Edit BoQ` on the BoQ ->
the sheet's `Review` button (review screen), or the hub's `Tendering` button (pricing editor, committed BoQs only).

## Driving it with drive.py

Seed once: `devenv.sh script <task> BIN/boq_merged_rows_seed.py` makes the parsed BoQ `Merged rows walk`,
`devenv.sh script <task> BIN/boq_merged_rows_pricing_seed.py` the committed BoQ `Merged rows pricing walk` (with a
formula and categories, so the top rows can be priced), and `devenv.sh script <task>
BIN/boq_merged_rows_category_seed.py` the committed BoQ `Merged rows category walk` (merged rows 8 and 10 retyped to a
Line Item and a Preamble, every other item row categorised), all from the shared fixture workbook
(`services/boq_parser/tests/fixtures/synthetic_merged_items.xlsx`). Each prints `BOQ` and `PROJECT`.
Then `BIN/walk_boq_merged_rows.py --task <task> --user <email> --password <pw> --boq <review BOQ> --pricing-boq
<pricing BOQ> --category-boq <category BOQ> --project "<PROJECT>"`. On the review screen it asserts the pill and a
blank Total and Block A quantity on rows 8, 10, 11 and 16, and the tops' quantities (7: 1, 9: 3, 15: 6). In the
pricing editor it asserts the lock, hover text, tint, pill, blank figures and no rate box on those rows and no lock,
tint or pill on every other row from 5 to 17 (each item row with a rate box), then `Price any row` and the refused
paste of row 7's 100000. On the category BoQ it asserts `category-locked` on rows 8 and 10 and a picker on row 7.
DB reads: `BIN/boq_merged_rows_db.py` (`db.txt`), `BIN/boq_merged_rows_pricing_db.py` (`db-pricing.txt`) and
`BIN/boq_merged_rows_category_db.py` (`db-category.txt`). It exits 1 on a miss.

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

## The carries (#1783)

Copy-forward and the revision carry land nothing on a merged row of the version they write to: no rate, BCS cost,
category, remark, colour or dismissal. Each such skip is reported under the merged-row reason.

- `carry-copy-forward` in the copy-forward dialog each merged row is `Skipped` with the reason `Merged into row N in the
  current version -- not copied.` (N its top row: row 11's is 9), and a layer
  that had a record on a merged row notes its merged-row skips.
- `carry-revision` in the revision carry dialog the sheet's `skipped` count includes the merged rows, its "not carried"
  list labels each one `Merged into row N`, and the layers note their merged-row skips.

Seed: `devenv.sh script <task> BIN/boq_merged_rows_carry_seed.py` (prints `COPY_BOQ`, `REVISION_BOQ` and `PROJECT`).
Walk: `BIN/walk_boq_merged_rows_carry.py --task <task> --user <email> --password <pw> --project "<PROJECT>"`. It opens
each dialog through `Tendering` (copy-forward: the Version picker, then Version 1, then `Copy rates forward`; revision:
`Carry rates from original`) and applies nothing. The writes are proven by `api/boq/wizard/test_merged_rows_carry.py`.
