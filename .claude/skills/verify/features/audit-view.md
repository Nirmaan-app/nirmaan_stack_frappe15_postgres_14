# Audit View

Reports -> Audit View (#1732) lists every order, approved invoice and paid payment in a date range, for Admin,
Accountant and Accountant Lead only. The user picks a range first; then the Orders, Invoices and Payments tabs each
carry a count, and Payments shows Amount Paid + TDS = Net Paid. #1736 renamed the Report Types, kept the type, range
and tab across a refresh, replaced "Show details" with summary cards, and matched the columns to the Payments page. #1747 keeps the Report Type when you come back from another report
tab, names the Non Projects Data card after its tab, and lets search find an expense by its record name again.
The 2026-12-02 change (branch `feat/audit-view-merged`) removed the Report Type select: Invoices and Payments now hold
project and non-project rows in one table whose first column, Report Type (`Project data` / `Non Project data`), has a
filter; Invoices gained Vendor GST, Vendor PAN, Nirmaan Billing GST, Created On, Invoiced excl GST and GST Amount, and
Invoice Amount became Invoice incl GST. The server's `get_audit_view_rows` and
`get_audit_view_summary` (`nirmaan_stack/api/reports/audit_view.py`) select the rows and enforce the roles.

Last walked (walk_audit_view.py): 2026-11-24 UTC at 52f34a5c1, passed.

**Stale since 2026-12-02:** `walk_audit_view.py` still drives the removed Report Type select (`labels`, `datebox`,
`refresh` and `audit_steps`); update it when branch `feat/audit-view-merged` graduates. Until then the merged screen is
walked by its PR walk, `.claude/skills/pr-walk/bin/walk_branch_audit_view_merged.py` (claims c1-c11, before = develop,
after = the branch; second run 2026-12-02 on develop 64e696ddb: 96 of 96 checks, no pins).

## Sub-features

- `audit` the Audit View tab shows for Admin, Accountant and Accountant Lead, and not for Procurement Lead or PMO.
  After a range is picked, each tab's count equals the server's summary for that range, and Payments' Amount Paid,
  TDS and Net Paid equal the server's to the rupee, with Net Paid = Amount Paid + TDS.
- `labels` there is no Report Type select on Audit View. Invoices and Payments open with a `Report Type` column
  (`Project data` / `Non Project data`) whose filter gives what the old All Project / Non Project views gave. A
  link that still carries `report=All Project View` or `report=Non Project View` opens the page normally.
- `datebox` the date box reads `Pick a date range` until a range is picked.
- `refresh` a refresh keeps the range (ALL too: `audit_range=1` in the URL) and the open tab.
- `cards` no `Show details`. The cards above the table: the first is named after the tab (Orders, Invoices,
  Payments) and splits its amount by type (Invoices and Payments: PO, WO, Project Expense, Non-Project Expense).
  The counts and totals cover project and non-project rows together. No %.
- `columns` Type is the pill with the expense type under it; Against is the PO / WO number or an expense's
  description (first line). Every tab has Vendor Code right before Vendor (owner 2026-12-05; `—` with no vendor or no GSTIN, an `N/A` filter
  choice). Invoices: Report Type · Type · Against · Invoice No. · Project · Vendor Code · Vendor · Vendor GST ·
  Vendor PAN · Nirmaan Billing GST · Invoice date · Created On · Invoiced excl GST · GST Amount · Invoice incl GST;
  Vendor GST and Vendor PAN have filters with an `N/A` choice for an empty cell; Nirmaan Billing GST's filter has no
  empty choice (never empty: Bengaluru is the fallback); an old invoice with no typed
  split shows `—`. Search also matches the row's record name, contains and any case (`auditIdMatches`, #1747),
  since an expense's name is in no column.

## How to get to it (user POV)

- Sidebar `Reports` -> the `Audit View` button -> the date box (it reads `Pick a date range`) -> a preset such as
  `FY 26-27` -> Escape. Then the `Orders`, `Invoices` and `Payments` tabs. On Invoices and Payments, the
  `Report Type` column's filter picks Project data or Non Project data.

## Driving it with drive.py

- **Whole walk.** `python3 -I BIN/walk_audit_view.py <env> <out dir>`. It reads the FY 26-27 summary from the env
  DB first (`<out dir>/db/`), walks the report as an unlocked Admin, then opens Reports as an Accountant, an Accountant
  Lead, a Procurement Lead and a PMO. `audit_steps` switches Report Type, reads the Non Projects Data cards with
  ALL picked, refreshes, and comes back from another report. Parts: `audit_admin`, `audit_steps`, `audit_roles`; a part run leaves the stamp alone.
- **Date box.** A button whose text is `Pick a date range`, `ALL`, a preset or a range. On develop, `Report Type` is
  the first combobox in `main`; on the merged screen Audit View has no combobox: Report Type is the first table
  column, picked through its header filter.
- **Merged screen (PR walk).** `python3 .claude/skills/pr-walk/bin/walk_branch_audit_view_merged.py <out dir>
  setup|before|after|finish --after <env> --before <env>`, both envs served; its header says the rest.
- **Tab counts.** `get_by_role("tab")`; each reads `Orders 1,234` at desktop width (a phone shows `1.2K`).
- **Payments figures.** The page text holds `AMOUNT PAID ₹… + TDS ₹… = NET PAID ₹…`.
- **Card headings** are upper-cased by CSS: `inner_text` reads `INVOICES`, so compare without case.

## Gotchas

- The date picker's Apply stays disabled after a preset: press Escape.
- The screen rounds Amount Paid, TDS and Net Paid each to the rupee, so the shown sum can be ₹1 off the shown
  Net Paid (for example ₹100.40 + ₹0.40 shows as ₹100 + ₹0 against ₹101). The walk holds the
  formula to the server's figures in paise.
