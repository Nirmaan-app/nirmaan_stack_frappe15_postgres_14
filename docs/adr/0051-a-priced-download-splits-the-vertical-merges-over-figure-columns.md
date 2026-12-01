# ADR 0051 — A priced download splits the vertical merges over unit, qty, rate and amount columns

**Status:** Superseded by [ADR-0052](0052-a-priced-download-keeps-every-merge-of-the-clients-file.md) (#1789: both downloads keep every merge) · was Accepted · 2026-11-27 (owner ruling on #1776) · built 2026-11-26 (box/s1773-export; spec #1773) · makes the one
exception to the client priced workbook's founding rule ("NEVER writes amounts, formulas, or structure")

The client priced workbook (`api/boq/wizard/export_writeback.py`) is a copy of the client's own file with our rates
stamped in. Until now it changed no structure, and its fidelity check refused a download whose merged-range count
moved. A client sheet can merge a Unit, Qty, Rate or Amount cell down over several rows: one item whose description
runs on. The rows below the merge's top are merged rows (#1774). A rate stored on one crashed the download, because
openpyxl will not write a covered cell (`'MergedCell' object attribute 'value' is read-only`).

We decided:

1. **On each sheet being downloaded, the download splits exactly the vertical merges (more than one row) below the
   header row whose columns overlap a unit, qty, rate or amount column** of the committed `column_role_map`, using
   the role list the parser uses for merged rows (`orchestrator.MERGE_ROLE_ROLES`). Every other merge stays:
   title and header-row merges, single-row merges such as Rate-and-Amount across, Description-only merges, and
   every merge on a sheet that is not being downloaded. The helper is `export_merges.split_role_column_merges`,
   kept outside the client module so the internal download with BCS (`export_bcs_writeback`) uses it too
   (#1782): both downloads split the same merges.
2. **Each split cell keeps its look:** it keeps its own border (the merge's edges) and takes the merge's top cell's
   fill, number format, alignment and font, because Excel drew the top cell's style over the whole merge (owner,
   2026-11-27, for fill). The unmerge otherwise leaves an unstyled cell.
3. **Rates land on top rows only.** A rate still stored on a merged row is never written; the response counts it
   per sheet (`merged_row_values_skipped`). Which rows are merged is the committed nodes' `merged_into_row`, read
   through `persist.merged_into_row_by_node`, never re-read from the workbook, and the rate's Excel row decides,
   so a rate stored without its node is left out too. The internal download leaves out a BCS cost stored on a
   merged row the same way and counts it, one per stored cost row (`merged_row_costs_skipped`), so BCS Cost, BCS Total Amount and % Margin
   sit on top rows only (#1782).
4. **The fidelity check stays exact:** it expects the merged-range count to fall by exactly the number of merges
   split, and formulas, sheets and defined names unchanged. One split too many or too few still refuses the
   download.

## Considered options

- **Leave the merges and only skip merged-row rates.** Rejected: the rows below a merge's top then have no cell of
  their own, so nothing can ever be written or coloured there, and every later writer must know about covered cells.
- **Split every vertical merge.** Rejected: title and Description merges carry no figure, and changing them alters
  the client's document for no gain.

## Consequences

- The client's merged figure cells come back split. Excel draws the merge's outer border on each piece, so the box
  looks the same.
- openpyxl drops a covered cell's own style on load and keeps only the merge's edge borders, so everything but the
  border is read off the top cell. A rate the client later types into a split cell shows in the merge's format.
- A priced top cell gets the teal "we wrote a rate here" fill, while the split cells below keep the client's fill.
