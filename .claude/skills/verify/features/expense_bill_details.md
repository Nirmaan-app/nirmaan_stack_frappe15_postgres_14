# Expense bill details: supplier, GSTIN, base and GST

An Expense bill holds the supplier's name and GSTIN, and the bill's base amount and GST beside its total (spec
#1812, ticket #1814, GLOSSARY *Expense bill*). The reader keeps what it read in the bill's `read_*` fields; a Matched
bill nobody typed takes them as its own. In Vendor Invoice Recon -> Pending Invoice Approvals -> Cashbook / Credit
Card, the Approve dialog shows Supplier name, Supplier GSTIN, Base amount, GST and Total (incl. GST), prefilled with
the bill's own values, else the read ones, and refuses Approve until the total, base and GST are given (GST may be 0;
the GSTIN is optional). An Admin's or Accountant Lead's new bill on a paid wallet or card spend (Payment Done, Edit
Inv / Upload Inv) is approved at once, so that dialog asks for the same figures once a new file is chosen.

## Sub-features

- `prefill` Approve on a waiting bill: the five fields prefilled from the bill's own values, else what was read
  (the total from the read total only on a Matched or Mismatched bill; base and GST as a pair).
- `refuse` Approve with the base or the GST blank (or both 0, or no total): the field's message, the dialog stays,
  the bill stays Pending (the server refuses it too).
- `approve` Approve with GST 0 and no GSTIN: the row leaves. DB: Approved, the bill's own `invoice_amount`,
  `invoice_base_amount`, `invoice_gst_amount`, `supplier_name`, `supplier_gstin` as given; the `read_*` fields as
  read.
- `paid-done` Project Payment & Expense -> Payment Done / Reconciliation Done -> Edit Inv / Upload Inv as an Admin or
  Accountant Lead on a wallet or card spend, a new file chosen: the five fields show and the same rule holds.
  Not walked by `walk_expense_bill_details.py`; `walk_expense_bills.py --part paid-replace` fills them.

## How to get to it (user POV)

Sidebar Vendor Invoice Recon -> tab Pending Invoice Approvals -> pill Credit Card (or Cashbook) -> the bill's row ->
Approve. Role: an Accountant (Admin and Accountant Lead also approve).

## Driving it with drive.py

```bash
devenv.sh script <task> .claude/skills/verify/bin/office_rent_seed.py      # once per env: the free Accountant
devenv.sh run <task> set-password walk-accountant@example.com <pw>
python3 .claude/skills/verify/bin/walk_expense_bill_details.py --task <task> --password <pw>
```

It seeds a made-up card spend read Mismatched (`expense_bill_approval_seed.py`) with made-up read figures
(`expense_bill_details_seed.py`), then walks `prefill`, `refuse` and `approve`, reading the bill after each write
(`expense_bill_details_db.py`).

## Gotchas

- The env's reader key is refused, so a real reading ends Not read: the read figures are seeded, never read.
- The dialog's fields are labelled `Supplier name`, `Supplier GSTIN`, `Base amount`, `GST`, `Total (incl. GST)`;
  a required one ends in ` *`, so match `^GST\s*\*?$`, or `GST` also finds `Supplier GSTIN`.
- A Currency column holds 0, never NULL: a bill whose base and GST are both 0 has no split, and the dialog shows
  them blank.
