# BoQ merged rows on the review screen

When a client's BoQ merges a Unit, Qty, Rate or Amount cell down over several rows, each row below the merge's top
is a merged row (#1774). The parse stores the top's Excel row on it (`merged_into_row`), and the review screen shows
a grey `Merged into row N` pill at the start of its Description cell and its quantity blank. The top row keeps its
own quantity, rate and amount.

## Sub-features

- `merged-pill` each merged row's Description cell starts with `Merged into row N`; its hover text says its figures
  belong to row N. A top row or any other row has no pill.
- `merged-qty-blank` a merged row's quantity cell (Total Quantity, or a per-area Quantity) is blank, not 0. The top
  row shows its real quantity.
- `merged-db` the BoQ Review Rows hold the same `merged_into_row` (0 = not merged).

## How to get to it (user POV)

As an Estimates Executive: sidebar `Projects` -> search the project -> its `BoQ` tab -> `Edit BoQ` on the BoQ ->
the sheet's `Review` button.

## Driving it with drive.py

Seed once: `devenv.sh script <task> BIN/boq_merged_rows_seed.py` makes the BoQ `Merged rows walk` from the shared
fixture workbook (`services/boq_parser/tests/fixtures/synthetic_merged_items.xlsx`) and prints `BOQ` and `PROJECT`.
Then `BIN/walk_boq_merged_rows.py --task <task> --user <email> --password <pw> --boq <BOQ> --project "<PROJECT>"`.
It asserts the pill and a blank Total and Block A quantity on rows 8, 10, 11 and 16, the tops' quantities (7: 1, 9: 3,
15: 6) in both, and the DB's `merged_into_row` (`BIN/boq_merged_rows_db.py`, saved as `db.txt`). It exits 1 on a miss.

## Gotchas

- On an env with no background worker the screen says `The automatic check is still running on this sheet`; that
  does not hide the rows or the pill.
- At 390px the Description column is off-screen until the table is scrolled sideways.
