# Order vendor pickers

Every vendor picker that starts an order offers only the Vendor types offered for orders, from one shared list
(`frontend/src/utils/orderVendorTypes.ts`, #1813): a Purchase Order picker Material and Material & Service, a Work
Order picker Service and Material & Service, the Custom PR and Delivery Challan pickers all three. A Vendor of any
other type (an Expense Vendor, spec #1812) is never offered for an order. The New Expense Request dialog shares the
Delivery Challan's vendor select and offers every Vendor.

## Sub-features

- `po-picker` the RFQ page's `Add Vendors` dialog offers the Material and Material & Service vendors.
- `dc-picker` an ITM delivery note's Vendor Delivery Challan dialog offers the order vendor types.
- `wo-picker`, `custom-pr-picker` (not yet walked): the Work Order form's vendor step, New Custom PR's vendor select.

## How to get to it (user POV)

- PO picker, as a Procurement Executive: sidebar `Procurement Requests` -> tab `In Progress` -> a PR's link ->
  `Add Vendors` (or `Add More Vendors`) -> open the select.
- Delivery Challan picker, as a Project Manager (the dashboard that links Delivery Notes): the dashboard card
  `Delivery Notes` -> `View Existing DN` -> `Select Project` -> `Transfer Memos` -> an ITM's link -> a note's
  printer button (title `Vendor Delivery Challan DN-<n>`) -> open the `VENDOR` select.

## Driving it with drive.py

`BIN/walk_order_vendor_pickers.py --task <task> --procurement-user <email> --pm-user <email> --password <pw>`
walks both and prints, per picker, the `Vendors` lists the page fetched (filter and row count) and the options shown.
`DEVENV script <task> BIN/order_vendor_pickers_db.py` prints the counts per Vendor type and what each picker
offered before #1813; the walk's rows must equal them. On the 2026-11-28 backup: PO 850 (Material 756 + Material &
Service 94), DC 1222 (every Vendor), users `priyanka.yr@nirmaan.app` (a PR In Progress) and
`anandrajsinghmuz@gmail.com` (ITM-2026-00034 on his project).

## Gotchas

- A PR on the `New PR Request` tab opens a summary with `Continue`, which moves it on: use `In Progress`, where the
  RFQ page opens without a write.
- The sidebar's `Internal Transfer Memos` also matches a `Transfer Memos` button name: scope to `main`, exact.
- The Delivery Challan select is a `FuzzySearchSelect` that renders only some options: count the fetched list's
  rows, not the menu.
