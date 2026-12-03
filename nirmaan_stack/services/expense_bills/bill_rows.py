# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""The Expense bills of one pill, as Vendor Invoice Recon shows them (spec #1637, GLOSSARY *Expense bills*): the one
SQL both screens read. All Invoices -> Cashbook / Credit Card / Other expenses lists every row (#1646, #1818); Pending
Approval -> the same pills lists the ones that wait for a person (#1644).

A pill is the Cashbook import's marker on the spend, a card statement, or neither (Other expenses: an ordinary expense,
paid by bank, #1818). One row per Expense bill, latest and history, with:

* `bill_check`: a bill whose reading stopped shows Not read, with `reading.READING_STOPPED` as its reason (#1645);
* `approval`: the bill's status, and Auto-approved for a Matched bill the system approved (`bill_list`);
* `read_total`: only on a compared bill (Matched or Mismatched), else NULL (the column holds 0 when nothing was read);
* `invoice_no` / `invoice_date`: the bill's own; on the latest bill, else the ones typed on the Expense, which
  mirrors its latest bill;
* `details_missing`: 1 when the bill is in Details missing (`bill_details.details_missing_sql`, #1816), else 0;
  `vendor_not_confirmed`: 1 when it is listed there because its Vendor is not confirmed (#1820), else 0;
* `vendor` / `vendor_name`: the Vendor the bill links (#1819, #1820), else NULL;
* `invoice_amount` / `invoice_base_amount` / `invoice_gst_amount`: the bill's own total, base and GST (0 when not
  given, `bill_details`), as the Vendor page's Expense Bills tab shows them (#1824);
* `paid_by`: the card holder, or the wallet holder on the statement line (else a Project Expense's own Paid by, as on
  an ordinary expense).
"""

from __future__ import annotations

from typing import NamedTuple

from nirmaan_stack.services.card_invoices import CARD_SPEND_SQL, CASHBOOK_SPEND_SQL
from nirmaan_stack.services.expense_bills import BILL_DOCTYPE
from nirmaan_stack.services.expense_bills.bill_check import MATCHED, MISMATCHED
from nirmaan_stack.services.expense_bills.bill_details import details_missing_sql, vendor_not_confirmed_sql
from nirmaan_stack.services.expense_bills.bill_list import EXPENSE_DOCTYPES, LIST_FIELD_SQL, STOPPED_SQL
from nirmaan_stack.services.expense_bills.reading import READING_STOPPED, stopped_before

PROJECT_EXPENSE, NON_PROJECT_EXPENSE = EXPENSE_DOCTYPES
DETAILS_MISSING_SQL = details_missing_sql("b")
VENDOR_NOT_CONFIRMED_SQL = vendor_not_confirmed_sql("b")


class Pill(NamedTuple):
    """One pill of expense bills: the ledgers its spends are on, and the SQL condition that puts a spend on it."""

    ledgers: tuple[str, ...]
    condition: str


#: An ordinary expense: neither the Cashbook marker nor a card statement (#1818). A refund of a wallet or card spend
#: carries one of them, so it is never here (it needs no bill, #1673, #1709).
OTHER_EXPENSE_SQL = "COALESCE(e.cashbook_batch, '') = '' AND COALESCE(e.credit_card_statement, '') = ''"

#: The three pills: a wallet spend, a card spend (a refund of either needs no bill, #1673, #1709), and any other
#: expense (#1818). Each is on either ledger: a card spend the import booked Non Project may be moved to a Won project
#: (#1761, ADR-0039 Amendment F).
KINDS = {
    "cashbook": Pill((PROJECT_EXPENSE, NON_PROJECT_EXPENSE), CASHBOOK_SPEND_SQL),
    "card": Pill((PROJECT_EXPENSE, NON_PROJECT_EXPENSE), CARD_SPEND_SQL),
    "other": Pill((PROJECT_EXPENSE, NON_PROJECT_EXPENSE), OTHER_EXPENSE_SQL),
}

_ROWS_SQL = f"""
    SELECT b.name, b.expense, b.expense_doctype, e.payment_date, b.line_amount,
           CASE WHEN b.bill_check IN ('{MATCHED}', '{MISMATCHED}') THEN b.read_total END AS read_total,
           {LIST_FIELD_SQL["bill_check"]} AS bill_check,
           CASE WHEN {STOPPED_SQL} THEN '{READING_STOPPED}' ELSE b.bill_check_reason END AS bill_check_reason,
           {LIST_FIELD_SQL["bill_approval"]} AS approval,
           b.approved_by, ua.full_name AS approved_by_name, b.approved_on,
           b.rejected_by, ur.full_name AS rejected_by_name, b.rejected_on,
           b.rejection_reason, b.is_latest,
           COALESCE(NULLIF(b.invoice_no, ''), CASE WHEN b.is_latest = 1 THEN e.invoice_ref END) AS invoice_no,
           COALESCE(b.invoice_date, CASE WHEN b.is_latest = 1 THEN e.invoice_date END) AS invoice_date,
           {{paid_by}} AS paid_by, {{project}} AS project, {{project_name}} AS project_name,
           b.uploaded_by, u.full_name AS uploaded_by_name, b.bill_file, b.creation,
           CASE WHEN {DETAILS_MISSING_SQL} THEN 1 ELSE 0 END AS details_missing,
           CASE WHEN {DETAILS_MISSING_SQL} AND {VENDOR_NOT_CONFIRMED_SQL} THEN 1 ELSE 0 END AS vendor_not_confirmed,
           b.vendor, v.vendor_name, b.invoice_amount, b.invoice_base_amount, b.invoice_gst_amount
    FROM "tab{BILL_DOCTYPE}" b
    JOIN "tab{{doctype}}" e ON e.name = b.expense
    LEFT JOIN "tabOutflow Import Row" r ON r.name = b.statement_line
    LEFT JOIN "tabUser" u ON u.name = b.uploaded_by
    LEFT JOIN "tabUser" ua ON ua.name = b.approved_by
    LEFT JOIN "tabUser" ur ON ur.name = b.rejected_by
    LEFT JOIN "tabVendors" v ON v.name = b.vendor
    {{joins}}
    WHERE b.expense_doctype = '{{doctype}}' AND {{kind}}
"""


def bill_rows_sql(kind: str) -> tuple[str, dict]:
    """(the SQL of every Expense bill on pill `kind`, its parameters). Its columns are the module docstring's, plus
    `name`, `expense`, `expense_doctype`, `payment_date` (the spend date), `line_amount`, `bill_check_reason`,
    `approved_by`, `approved_by_name`, `approved_on`, `rejected_by`, `rejected_by_name`, `rejected_on` (who decided it,
    their full name and when; "System", with no name, on an auto-approved one), `rejection_reason`, `is_latest`,
    `project`, `project_name`, `uploaded_by`, `uploaded_by_name`, `bill_file`, `creation`, `details_missing`,
    `vendor_not_confirmed`, `vendor`, `vendor_name`, `invoice_amount`, `invoice_base_amount`, `invoice_gst_amount`.
    The ledger names are this module's constants, never input."""
    if kind not in KINDS:
        raise ValueError(f"'{kind}' is not a pill of expense bills.")
    parts = [_ledger_rows_sql(kind, doctype) for doctype in KINDS[kind].ledgers]
    return " UNION ALL ".join(parts), {"stopped_before": stopped_before()}


def vendor_bill_rows_sql() -> tuple[str, dict]:
    """(the SQL of every Expense bill, on any pill, that links the Vendor `%(vendor)s`; its parameters without
    `vendor`, which the caller adds). The columns are `bill_rows_sql`'s: the Vendor page's Expense Bills tab (#1824)."""
    parts = [
        f"{_ledger_rows_sql(kind, doctype)} AND b.vendor = %(vendor)s"
        for kind, pill in KINDS.items()
        for doctype in pill.ledgers
    ]
    return " UNION ALL ".join(parts), {"stopped_before": stopped_before()}


def _ledger_rows_sql(kind: str, doctype: str) -> str:
    if kind == "card":
        paid_by, joins = "s.holder", 'LEFT JOIN "tabCredit Card Statement" s ON s.name = e.credit_card_statement'
    else:
        # Who paid is the wallet holder on the statement line; else the Project Expense's own Paid by.
        payment_by = "e.payment_by" if doctype == PROJECT_EXPENSE else "NULL"
        paid_by, joins = f"COALESCE(NULLIF(BTRIM(r.added_by_raw), ''), {payment_by})", ""
    if doctype == PROJECT_EXPENSE:
        project, project_name = "e.projects", "p.project_name"
        joins += ' LEFT JOIN "tabProjects" p ON p.name = e.projects'
    else:
        project, project_name = "NULL", "NULL"
    return _ROWS_SQL.format(
        doctype=doctype, kind=KINDS[kind].condition, paid_by=paid_by, joins=joins,
        project=project, project_name=project_name,
    )
