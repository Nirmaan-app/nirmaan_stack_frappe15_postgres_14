# Details missing: approved bills lacking their total, base or GST, and Confirm

All Invoices -> Cashbook / Credit Card gains a Details column with a filter, Details missing (spec #1812, ticket
#1816, GLOSSARY *Details missing*). A bill is in it when it is its Expense's latest bill, approved (by a person or by
the system, as a Cashbook import bill is on arrival), and has no total, or no base and GST (both 0). Its row says
Details missing and offers Confirm. Confirm opens the bill's file beside Supplier name, Supplier GSTIN, Base amount,
GST and Total (incl. GST), prefilled with the bill's own values, else the read ones, and refuses Confirm until the
total, base and GST are given (GST may be 0; the GSTIN is optional). A confirmed bill keeps its approval (status, who
approved it and when) and leaves the list. The rule is one SQL predicate, `bill_details.details_missing_sql`; the
list and Confirm both read it.

## Sub-features

- `filter` the Details column's filter -> Details missing: every row says Details missing; a complete, Pending,
  Rejected or replaced bill is never listed.
- `view` Confirm on a listed bill: the file (an image, or a PDF in a frame) beside the five prefilled fields.
- `refuse` Confirm with the base or the GST blank (or both 0, or no total): the field's message, the dialog stays,
  the bill stays listed (the server refuses it too, and refuses a bill not in the list).
- `confirm` Confirm with the figures: the dialog closes and the row leaves the filtered list. DB: the bill's own
  `invoice_amount`, `invoice_base_amount`, `invoice_gst_amount`, `supplier_name`, `supplier_gstin` as given;
  `status`, `auto_approved`, `approved_by`, `approved_on` unchanged.

## How to get to it (user POV)

Sidebar Vendor Invoice Recon -> tab All Invoices -> pill Cashbook (or Credit Card) -> the Details column header's
filter icon -> Details missing -> the bill's row -> Confirm. Role: an Accountant (Admin, Accountant Lead and the
Software Developer profile also confirm; nobody else sees these pills).

## Driving it with drive.py

```bash
devenv.sh script <task> .claude/skills/verify/bin/office_rent_seed.py      # once per env: the free Accountant
devenv.sh run <task> set-password walk-accountant@example.com <pw>
python3 .claude/skills/verify/bin/walk_details_missing.py --task <task> --password <pw>
```

It seeds two made-up Cashbook imports (`cashbook_bills_seed.py`; the LATE spend's bill lands approved by System and
reads Mismatched) and made-up read figures on that bill (`expense_bill_details_seed.py`), then walks `filter`, `view`,
`refuse` and `confirm`, reading the bill after each write (`details_missing_db.py`).

## Gotchas

- In vite's dev mode `SITEURL` is `http://localhost:8000`, the main bench, so the Confirm view's file does not load on
  an env; the walk serves those requests from the env's own origin, as production's `SITEURL` would.
- The env's data already holds many approved Cashbook bills with no base and GST (every bill before #1814), so the
  filter is long: search the row by its Expense.
- The dialog's fields are labelled as the Approve dialog's; match `^GST\s*\*?$`, or `GST` also finds `Supplier GSTIN`.
