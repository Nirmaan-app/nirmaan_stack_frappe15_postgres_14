# Expense Vendor

An Expense Vendor (spec #1812, #1817) is a Vendor the app makes from a bill's supplier GSTIN: Vendor type
`Expense Vendor`, id `VEN-Expense-####`, its PAN taken from its GSTIN, no address. The screens that read Vendors
treat it as its own kind: Total Vendors counts it and shows the ordinary / Expense split, the Vendors list gives it
an amber `Expense Vendor` badge, an `E-####` id and a Type filter value, Edit Vendor asks it for no address, and no
order vendor picker offers it (`frontend/src/utils/orderVendorTypes.ts`, #1813).

## Sub-features

- `dashboard-split` the Total Vendors card (Procurement Dashboard; also the Admin, Project Lead, Work Order,
  Estimates and Billing dashboards) counts every Vendor and shows `<n> ordinary · <m> Expense`.
- `list-badge` the Vendors list shows the Expense Vendor's badge and `E-` id; the Type column filter offers
  `Expense Vendor`.
- `po-picker` the RFQ page's `Add Vendors` select does not offer it.
- `edit-vendor` Edit Vendor on it shows no address fields and no type switch, and Update saves a new name.

## How to get to it (user POV)

- As a Procurement Executive: the dashboard after login (Total Vendors); sidebar `Vendors`, type the shop's name in
  the search box; the Type column header's filter icon; sidebar `Procurement Requests` -> `In Progress` -> a PR's
  link -> `Add Vendors` -> type the shop's name in the select.
- As an Accountant: sidebar `Vendors` -> search -> the shop's link -> the pencil `Edit Vendor Details` -> `Update`.

## Driving it with drive.py

`DEVENV script <task> BIN/expense_vendor_db.py` makes the walk's Expense Vendor once (a made-up shop and GSTIN,
through the `Vendors` document) and prints the split the card must show. Then
`python3 BIN/walk_expense_vendor.py --task <task> --procurement-user <email> --accountant-user <email> --password <pw>`
walks all four sub-features, prints PASS or FAIL per claim and exits 1 on any failure. Each run toggles the shop's
name between `Walk Corner Hardware Shop` and the same with ` (edited)`.

## Gotchas

- The env DB holds no Expense Vendor until something makes one: without `expense_vendor_db.py` the card shows
  `0 Expense` and the Type filter has no Expense Vendor value (its values come from the rows).
- Admin and PMO reach Vendors under `Admin Options`; the walk's two roles have `Vendors` at the top of the sidebar.
