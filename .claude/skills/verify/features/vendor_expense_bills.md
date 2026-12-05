# Vendor Expense Bills: a Vendor's Expense bills, and Expense Vendors listed for cleanup

A Vendor that Expense bills link (`Expense Bill.vendor`, spec #1812, ticket #1824) shows an Expense Bills tab on its
Vendor page: every bill linking it, on any pill (Cashbook, Credit Card, Other expenses), latest and replaced, with its
invoice number and date, spend date, Expense, total, base, GST, status and a View link to its file. A Vendor no bill
links has no such tab. The vendor ledger, balances, credit and Payments tab are unchanged. The Vendors list gains
"Expense Vendors to clean up": the Expense Vendors that no Expense bill and no Porter Invoice links (left behind by a
re-match), each linking its Vendor page for a person to check and remove; the app deletes none. The cleanup list is
shown to whoever may list Expense bills on All Invoices (Admin, Accountant, Accountant Lead, the Software Developer
profile); the Expense Bills tab also to HR Executive, HR Lead and every procurement profile (owner rulings 2026-12-04
and 2026-12-05), as
their endpoints (`api/expenses/vendor_expense_bills.py`) require.

## Sub-features

- `cleanup-list` Vendors -> Expense Vendors to clean up lists an Expense Vendor nothing links, and not one bills link.
- `no-tab` an Expense Vendor no bill links has no Expense Bills tab.
- `tab` a Vendor bills link has an Expense Bills tab listing each bill with its total, base, GST, status and file,
  matching the DB.
- `nothing-deleted` DB: both Vendors still exist after the walk.

## How to get to it (user POV)

Sidebar Vendors -> the "Expense Vendors to clean up" button above the list (beside "PO/WO Vendors" and "Expense
Vendors") -> search -> a row's link opens the Vendor page. Sidebar Vendors -> Expense Vendors -> a Vendor's row -> its
Vendor page -> the Expense Bills tab. Role: an Accountant.

## Driving it with drive.py

```bash
devenv.sh script <task> .claude/skills/verify/bin/office_rent_seed.py      # once per env: the free Accountant
devenv.sh run <task> set-password walk-accountant@example.com <pw>
python3 .claude/skills/verify/bin/walk_vendor_expense_bills.py --task <task> --password <pw>
```

It seeds two made-up Cashbook imports (`cashbook_bills_seed.py`) and two made-up Expense Vendors
(`vendor_expense_bills_seed.py`, new GSTINs per run): one that the ONE and LATE spends' bills link, one nothing links.
It walks `cleanup-list`, `no-tab`, `tab` and `nothing-deleted`, reading the Vendors, their bills and their cleanup
list membership with `vendor_expense_bills_db.py`.

## Gotchas

- Each run leaves two Expense Vendors in the env DB (the walk's own made-up GSTINs); nothing removes them, and the
  unlinked one stays on the cleanup list.
- The view buttons are plain `button`s: "PO/WO Vendors", "Expense Vendors" (each with its count in a span beside the
  label once the count call answers) and "Expense Vendors to clean up". Match the Expense Vendors tab with
  `^Expense Vendors\s*(?:\d|$)`, or a plain substring also finds the clean-up button. The choice is kept in `?tab=`;
  the sidebar's Vendors link carries none, so it opens PO/WO Vendors. An Expense Vendor is listed only under
  Expense Vendors.
- The Vendor page's tab strip shows Expense Bills only once the count call answers: wait for the page's network to
  settle before reading the tabs.
