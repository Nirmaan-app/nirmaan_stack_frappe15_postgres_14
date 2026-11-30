# ADR 0052 — A priced download keeps every merge of the client's file

**Status:** Accepted · 2026-11-27 (owner's yes on the result) · built 2026-11-27 (box/s1773-keepmerges for #1789;
spec #1773) · supersedes [ADR-0051](0051-a-priced-download-splits-the-vertical-merges-over-figure-columns.md)

Both priced downloads, the client one (`api/boq/wizard/export_writeback.py`) and the internal one with BCS
(`export_bcs_writeback.py`), are a copy of the client's own workbook with our figures written in. ADR-0051 had them
split the vertical merges over unit, qty, rate and amount columns, so a merged item's rows each got a cell, and copy
each split cell's look from the merge. That changed the client's layout, the one structural change the client
download ever made, and it needed its own style-copying code to hide the change.

We decided:

1. **Neither download splits a merge.** Every merge of every sheet comes back as the client drew it. The client
   module's founding rule holds again: it writes rates and our own annotations, never amounts, formulas or
   structure.
2. **Every figure goes in the top cell of its merge.** A merged item's rate, and in the internal download its BCS
   Cost, BCS Total Amount and % Margin, sit on its top row. The BCS columns and Nirmaan Remarks are added only in a
   column no merge covers from the header row down (`export_merges.column_is_free`, #1786), so their top-row cells
   are always free.
3. **What cannot be written is left out and counted, never a crash.** A rate or BCS cost stored on a merged row is
   left out (`export_merges.drop_merged_row_records`, reading the committed nodes' `merged_into_row`), and
   so is a remark or colour stored on one (#1773 review). A rate aimed at
   a covered cell of a merge (any cell of it but its top-left) is never written either; both go through
   `export_merges.leave_out_merged`, which is what keeps a BoQ whose merged rows are not marked yet from crashing on openpyxl's read-only `MergedCell`. Both
   counts, with the remarks and colours, go into the response's `merged_row_values_skipped`; BCS costs into
   `merged_row_costs_skipped`. The download's result note says per sheet how many were left out.
4. **The fidelity check expects the merge count unchanged**, as it did before ADR-0051. Any merge lost or added
   refuses the download.

## Considered options

- **Keep splitting (ADR-0051).** Rejected: it changes the client's document, and the look of each split cell had to
  be rebuilt by hand (border, fill, number format, alignment, font), a list that only grows.
- **Skip only rates on marked merged rows.** Rejected: a BoQ committed before its merged rows were marked would
  still crash on a covered cell. The covered-cell skip makes the download safe without the mark.

## Consequences

- The client gets their merges back unchanged; a rate on a merged item shows in the merged cell as one figure.
- A rate entered on a row that a merge covers never reaches the file; the download says how many were left out.
- No value is ever written inside a merge below its top cell. Every later writer goes through the top cell, or
  through a column `column_is_free` passes. (A user colour stored on a covered cell is still applied: a fill
  changes no value, and Excel draws the merge in its top cell's fill, so it does not show.)
- On a BoQ whose merged rows are not marked yet, nothing tells a BCS cost stored on a merged row from any other,
  so the internal download writes it on that row, in its own BCS column. It never crashes, because no merge
  covers that column; marking the merged rows (the queued merged-rows job, #1790) leaves it out as on every other BoQ.
