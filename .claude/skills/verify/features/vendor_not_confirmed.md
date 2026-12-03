# Vendor not confirmed: a bill's Vendor waits for a person, and Confirm links or creates it

An approved Expense bill (its Expense's latest) with a supplier GSTIN, no Vendor and no Matched read is *Vendor not
confirmed* (spec #1812, ticket #1820, GLOSSARY *Vendor not confirmed*): its GSTIN is not trusted, so no Expense
Vendor is made from it until a person confirms it. It is one more reason a bill is in Details missing
(`bill_details.details_missing_sql`, clause `vendor_not_confirmed_sql`). Its row's Details column says Details
missing and, under it, Vendor not confirmed. All Invoices -> Cashbook / Credit Card / Other expenses has a Vendor
column naming the Vendor each bill links ("--" when none), and the Confirm dialog shows it above the fields.

Confirm (and Approve on Pending Invoice Approvals) re-matches the bill by the GSTIN the person gave: the Vendor that
holds it, of any type, else a new Expense Vendor named with the supplier name. A GSTIN no Vendor can be found or made
by (a wrong check digit, one of the company's own, or a new GSTIN with no supplier name) is refused with the reason.
A bill confirmed or approved with no GSTIN has no Vendor. Whenever a Vendor comes to hold a GSTIN (created, or its
GSTIN edited), the bills waiting with it link to it.

## Sub-features

- `listed` the Details filter lists the bill; its row says Vendor not confirmed and its Vendor column shows "--".
- `view` Confirm says Vendor: Vendor not confirmed, with the supplier name and GSTIN prefilled (the read ones).
- `confirm` Confirm with the figures: the dialog closes, the bill leaves the filtered list. DB: it links a new
  `VEN-Expense-####` named with the supplier name and holding the GSTIN; its approval is as it was.
- `vendor-shown` with the filter cleared, the bill's row names its new Vendor; the Confirm view names it too.

## How to get to it (user POV)

Sidebar Vendor Invoice Recon -> tab All Invoices -> pill Cashbook (or Credit Card, Other expenses) -> the Details
column header's filter icon -> Details missing -> the bill's row -> Confirm. Role: an Accountant (Admin, Accountant
Lead and the Software Developer profile also confirm).

## Driving it with drive.py

```bash
devenv.sh script <task> .claude/skills/verify/bin/office_rent_seed.py      # once per env: the free Accountant
devenv.sh run <task> set-password walk-accountant@example.com <pw>
python3 .claude/skills/verify/bin/walk_vendor_not_confirmed.py --task <task> --password <pw>
```

It seeds two made-up Cashbook imports (`cashbook_bills_seed.py`; the LATE spend's bill lands approved by System and
reads Mismatched) and a made-up supplier and GSTIN no Vendor holds in that bill's read fields
(`vendor_not_confirmed_seed.py`, a new GSTIN per run), then walks `listed`, `view`, `confirm` and `vendor-shown`,
reading the bill and its Vendor after each write (`vendor_not_confirmed_db.py`).

## Gotchas

- Each run makes one Expense Vendor in the env DB (the walk's own made-up GSTIN); nothing removes it.
- To clear the Details filter the walk opens the list's URL again without its `filters` param (the list keeps its
  filter and search in the URL), searching by Expense. An active filter's header icon bounces: click it with `force=True`.
- The env's data already holds many approved Cashbook bills with no base and GST, so search the row by its Expense.
