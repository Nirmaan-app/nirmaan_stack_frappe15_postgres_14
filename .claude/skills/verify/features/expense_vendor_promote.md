# Promote an Expense Vendor

Add Vendor (`/vendors/new-vendor`) given a GST number an Expense Vendor holds (#1821, spec #1812) names that Expense
Vendor under the GST field, refuses the GST, and offers `Promote this Expense Vendor`. Accepting fills the shop name
and PAN (when blank), lets the GST through, and turns Submit into `Promote`: the form is saved onto the same record,
which keeps its `VEN-Expense-####` ID, takes the chosen type and gets the Address, contact and Payee a new vendor
gets (`api/create_vendor_and_address`, `promote`). The server promotes only an Expense Vendor holding that GST, for
the roles that add vendors. A GST an ordinary Vendor holds is still refused (`vendors.md` `gstin_held`).

## Sub-features

- `offer` the offer box (`data-testid="promote-expense-vendor"`) and the GST message
  `This GST belongs to the Expense Vendor <name> (<id>). Promote it below to add it as a Vendor.`
- `promote` accepting, filling the rest, `Promote`: toast `Vendor promoted successfully.`; the DB keeps the ID.
- `po-picker` the promoted Vendor is offered by the RFQ page's `Add Vendors` select and can be picked.

## How to get to it (user POV)

As a Procurement Executive: sidebar `Vendors` -> `New Vendor` -> Vendor_Type `Material` -> type the GST ->
`Promote this Expense Vendor` -> contact, address, PIN, phone -> `Use a payee already on record` -> `Use this payee`
-> tick -> `Yes, use …` -> `Promote`. Then sidebar `Procurement Requests` -> `In Progress` -> a PR -> `Add Vendors`.

## Driving it with drive.py

`python3 BIN/walk_expense_vendor_promote.py --task <task> --user <email> --password <pw>` seeds a fresh Expense
Vendor and a Payee named like it (`BIN/expense_vendor_promote_db.py`, a made-up shop and GSTIN, the IFSC lookup
answered offline), walks all three sub-features, reads the DB back, prints PASS or FAIL per claim and exits 1 on any
failure. Each run promotes a new Expense Vendor.

## Gotchas

- The user needs a PR In Progress for the picker part: on the 2026-11-28 backup `priyanka.yr@nirmaan.app` has one;
  other free Procurement Executives may have none.
- `Contact No` also matches `Alternate Contact No (optional)`: match the placeholder exactly.
- The PO picker's options are not `-option` divs a click reaches reliably: pick with Enter after the search leaves
  one, and read the choice from `[class*=singleValue]`.
