# Ordinary expense bills: every invoice on an Expense is an Expense bill

Every invoice put on a Project or Non Project Expense becomes an Expense bill (spec #1812, ticket #1818, GLOSSARY
*Expense bill*), not only a wallet or card spend's. Five paths file it through `expense_bills.receive.receive_bill`:
the edit dialogs (Edit Project Expense, Edit Non-Project Expense, Update Invoice Details, both Update Payment
Details, all through `api/expenses/expense_edit.save_expense_edit`), Expense Request approval, Mark as Paid, the
Payment Done upload, and the raiser adding the invoice later. A card or wallet refund takes no bill; a Porter
expense's invoice is its Porter Invoice. An ordinary expense's bill has no statement line and is compared with the
Expense's own amount (*Bill check*). Vendor Invoice Recon -> All Invoices and -> Pending Invoice Approvals list these
bills under the **Other expenses** pill; an unpaid Expense's Spend date reads `--`.

## Sub-features

- `edit-dialog` Project Expenses -> Approved -> Edit (pencil) -> Invoice Ref and a file -> Save Changes: DB: one
  Expense bill, latest, Pending, no statement line, `line_amount` the Expense's amount, `uploaded_by` the editor.
- `all-invoices` All Invoices -> Other expenses: the bill's row (Expense ID, Checking until read, Pending).
- `pending` Pending Invoice Approvals -> Other expenses: the bill's row with Approve / Reject once its Bill check is
  past Checking.
- `request-approval` an Expense Request approved by someone who also approves Expense bills: the approve dialog asks
  for the bill's figures and the bill is Approved at once. Not walked; `api/expense_requests/test_request_bill.py`.

## How to get to it (user POV)

Edit: Dashboard -> Project Expenses card -> tab Approved -> the row's pencil (Edit). Role: an Accountant or
Accountant Lead (Accounts edit until paid; Admin and Accountant Lead edit a paid one's details).
Lists: Sidebar Vendor Invoice Recon -> tab All Invoices or Pending Invoice Approvals -> pill Other expenses. Role: an
Accountant (Admin, Developer, Accountant Lead also).

## Driving it with drive.py

```bash
devenv.sh script <task> .claude/skills/verify/bin/office_rent_seed.py      # once per env: the free Accountant
devenv.sh run <task> set-password walk-accountant@example.com <pw>
python3 .claude/skills/verify/bin/walk_ordinary_expense_bills.py --task <task> --password <pw>
```

It seeds a made-up Approved Project Expense of ₹1,180 paid by bank (`ordinary_expense_bills_seed.py <stamp>`), walks
`edit-dialog`, `all-invoices` and `pending`, and reads the Expense and its bills after each write
(`expense_bills_db.py`).

## Gotchas

- The env serves no worker: the walk runs one burst worker on the `long` queue after the upload. The env's reader
  key is refused, so the bill ends Not read ("The reader failed (ValidationError).").
- Search both lists by Paid by (the seeded `payment_by`): Pending Invoice Approvals shows no Expense ID column.
- The Edit dialog requires an Invoice Ref once a file is attached (`#invoice_ref_edit`).
