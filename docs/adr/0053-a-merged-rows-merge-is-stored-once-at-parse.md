# ADR 0053 — A merged row's merge is stored once, at parse

**Status:** Accepted · 2026-11-30 (owner's yes) · built 2026-11-26 to 2026-11-30 (spec #1773: #1774, #1779, #1788,
code-review fixes)

A client workbook often merges a figure cell down over several rows: one Rate cell for a group of items, or one Unit
cell over an item and its description lines. A **merged row** is a data row below the top of such a vertical merge
(see `GLOSSARY.md`). Every part of the BoQ tool must treat it the same way: the pricing editor locks it, the Summary
and the downloads leave it out, the carries skip it, the match pool drops it.

We decided:

1. **The merge is read once, when the sheet is parsed, and stored as a mark:** `merged_into_row`, the Excel row of
   the row it is priced on, on `BoQ Review Row`, on the committed `BOQ Nodes`, and on `BoQ Template Row`. The one
   rule that decides it is `services/boq_parser/reader.covered_rows`.
2. **Every reader asks the stored mark, never the workbook.** Pricing, categories, the carries, both priced
   downloads, the viewer, rate suggestion and the match pool all read `merged_into_row`
   (`services/boq_category/persist.merged_into_row_by_node` and its siblings).
3. **The mark moves with its row.** A commit copies it from the review row to the node; a template keeps it and
   renumbers it when rows move (`row_renumber.remap_merge_marks`); a removed top row clears its merged rows' marks.
4. **A merged row's structure follows from the mark:** it is a Note under the row it is priced on, takes no review
   edit, and gets no review-screen flag.

## Considered options

- **Read the workbook's merges each time a screen or download needs them.** Rejected: every reader would need the
  client file and its column map; a template, and a BoQ made from one, has no workbook; and the readers could
  disagree with each other.
- **Let a reviewer mark merged rows by hand.** Rejected: the workbook already says which rows are merged; a hand mark
  can be wrong or forgotten.

## Consequences

- One stored field is read across pricing, categories, carries, downloads and matching. Changing the rule means
  changing `covered_rows` and re-marking stored rows, as ADR-0054's job does.
- BoQs committed before the mark existed have no mark until ADR-0054's job runs.
- A reader who wonders why the screens ignore the workbook's merges finds the answer here: the parse already read them.
