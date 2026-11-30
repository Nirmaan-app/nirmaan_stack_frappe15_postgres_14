# ADR 0054 — Old BoQs get their merged rows marked by a one-time background job

**Status:** Accepted · 2026-11-30 (owner's yes) · built 2026-11-27 to 2026-11-30 (spec #1773: #1778, replaced by
#1790, and the code-review fixes)

ADR-0053 stores a merged row's mark at parse. A BoQ committed before that has no marks, and its merged rows still carry
the Qty, Rate and Amount the parser copied down from the top row. The owner ruled (2026-11-26 and 2026-11-27) that old
BoQs are fixed too, automatically, with nothing a person typed cleared.

We decided:

1. **The upgrade only queues a background job.** The patch `patches/v3_0/mark_merged_rows_on_committed_sheets.py`
   calls `api/boq/wizard/merged_rows_job.queue()` and reads no workbook. If the queue cannot be reached, it writes an
   Error Log entry naming the command to queue it.
2. **The job reads each stored client workbook's merge ranges, without a parse,** one BoQ at a time, and applies the
   same rule as the parse (`reader.covered_rows`). It sets `merged_into_row` on the current committed nodes and on the
   sheet's review rows, so a later re-commit or a template keeps the marks.
3. **It blanks only copies.** A Qty, Rate or Amount on a marked row is set to 0 only when a covered cell fed it, no
   cell of the row's own fed it, and it still equals the top row's figure. A value a person typed over the copy is
   kept and logged.
4. **Nothing a person entered is read or written.** Prices, BCS costs, categories, remarks, colours, dismissals and
   reconciliation choices stored on a merged row stay in the database as **dormant values**: no screen shows them and
   no download writes them.
5. **It runs once and resumes.** Each finished BoQ is recorded, so a rerun skips it. A BoQ whose workbook cannot be
   fetched or read, a template-origin BoQ, and a sheet with no stored layout are skipped and logged.

## Considered options

- **Parse every stored workbook inside the upgrade (the first #1778 patch).** Rejected: it was killed for memory
  (exit 137) inside `bench migrate` on a laptop copy of 451 BoQs.
- **A "Re-scan merges" button per BoQ, with a list of values to confirm.** Rejected by the owner (2026-11-27): the
  marking should happen without a person.
- **Clear the values people entered on merged rows.** Rejected by the owner: nothing a person typed is removed.

## Consequences

- Measured on a copy of production (backup 2026-11-28): 459 BoQs read (452 real, 7 made-up test BoQs) in 794.6 s, peak
  memory 966 MB; 322 rows of real BoQs marked on 50 sheets of 44 BoQs; a second run changes nothing.
- A zeroed copy cannot later be told apart from a 0 a person typed.
- Dormant values stay in the database. A reader who finds a rate or remark on a merged row that counts nowhere finds
  the reason here.
- Changing the merged-row rule later means running the job again; it unmarks rows the new rule frees and re-reads every
  BoQ when its finished records sit under a new parent name.
