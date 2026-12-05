# Ordinary expense bills: every invoice on an Expense is an Expense bill

Every invoice put on a Project or Non Project Expense becomes an Expense bill (spec #1812, ticket #1818, GLOSSARY
*Expense bill*), not only a wallet or card spend's. Five paths file it through `expense_bills.receive.receive_bill`:
the edit dialogs (Edit Project Expense, Edit Non-Project Expense, Update Invoice Details, both Update Payment
Details, all through `api/expenses/expense_edit.save_expense_edit`), Expense Request approval, Mark as Paid, the
Payment Done upload, and the raiser adding the invoice later. A card or wallet refund takes no bill; a Porter
expense's invoice is its Porter Invoice. An ordinary expense's bill has no statement line and is compared with the
Expense's own amount (*Bill check*). Vendor Invoice Recon -> All Invoices and -> Pending Invoice Approvals list these
bills under the **Other expenses** pill; an unpaid Expense's Spend date reads `--`. Two or more files picked in a
dialog are joined into one PDF named `<expense>-invoice.pdf`, and its bill is Not checked at once and never read
(owner, 2026-12-05).

## Sub-features

- `edit-dialog` Project Expenses -> Approved -> Edit (pencil) -> Invoice Ref and a file -> Save Changes: DB: one
  Expense bill, latest, Pending, no statement line, `line_amount` the Expense's amount, `uploaded_by` the editor.
- `all-invoices` All Invoices -> Other expenses: the bill's row (Expense ID, Checking until read, Pending).
- `pending` Pending Invoice Approvals -> Other expenses: the bill's row with Approve / Reject once its Bill check is
  past Checking.
- `request-approval` an Expense Request approved by someone who also approves Expense bills: the approve dialog asks
  for the bill's figures and the bill is Approved at once. Not walked; `api/expense_requests/test_request_bill.py`.
- `joined-edit-pe` Edit Project Expense -> Invoice Ref, two files -> Save Changes: DB: the Expense holds one 2-page PDF
  `<expense>-invoice.pdf`, and one Expense bill on it, Not checked, Pending, against the Expense's ₹1,180.
- `joined-edit-npe` Edit Non-Project Expense -> Invoice Details, date, ref, two files -> Save Changes: DB as above.
- `joined-payment-done` Payment Done -> Upload Inv as the Accountant Lead, two files: Save Invoice with the bill's
  figures blank is refused on screen ("Enter the bill's total."); with them the bill is Not checked and Approved by
  the Lead with those figures.
- `joined-not-read` a worker run after the three saves leaves every joined bill Not checked, never claimed by a reader.
- Not walked: Pending Invoices Upload (Credit Card, Cashbook) and Record Invoice on Non Project Expenses send the same
  count; only their server side is tested (`api/expenses/test_ordinary_expense_bills.py`, `test_expense_bills.py`).

## How to get to it (user POV)

Edit: Dashboard -> Project Expenses card -> tab Approved -> the row's pencil (Edit). Role: an Accountant or
Accountant Lead (Accounts edit until paid; Admin and Accountant Lead edit a paid one's details).
Payment Done: Sidebar Project Payment & Expense -> tab Payment Done / Reconciliation Done -> the paid row's Upload
Inv. Role: the Accountant Lead (an approver of Expense bills, so the bill's figures are asked for).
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

The joined-file walk, after the seed above has made the free Accountant Lead:

```bash
devenv.sh run <task> set-password walk-accountant-lead@example.com <pw>
python3 .claude/skills/verify/bin/walk_joined_invoice_bills.py --task <task> --password <pw>
```

It seeds three made-up ordinary expenses of ₹1,180 (`joined_invoice_bills_seed.py`), writes two made-up one-page PDFs
per dialog, walks `joined-edit-pe`, `joined-edit-npe`, `joined-payment-done` and `joined-not-read`, and reads each
Expense, its file's pages and its bills (`joined_invoice_bills_db.py`).

## Gotchas

- The env serves no worker: the walk runs one burst worker on the `long` queue after the upload. The env's reader
  key is refused, so the bill ends Not read ("The reader failed (ValidationError).").
- Search both lists by Paid by (the seeded `payment_by`): Pending Invoice Approvals shows no Expense ID column.
- The Edit dialog requires an Invoice Ref once a file is attached (`#invoice_ref_edit`).
- Pick the files through the last `input[type="file"]` and wait for the numbered rows of the "Invoice files" list: the
  pages join in the order picked.
