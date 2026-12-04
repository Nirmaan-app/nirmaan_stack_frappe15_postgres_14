# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""The Credit Card sub-tab of Vendor Invoice Recon -> Pending Invoices Upload (spec #1565, #1570, ADR-0039 ruling 8).

URLs: /api/method/nirmaan_stack.api.expenses.card_invoices.<get_card_invoice_queue | attach_card_invoice |
mark_card_no_invoice>

A card spend (an Expense with `credit_card_statement` set) waits here until its invoice file is attached or it is
marked *No invoice*. The import books every card spend Non Project; a person may Move one to a Won project, where it
keeps its statement link (#1761, ADR-0039 Amendment F), so both ledgers are read and both writes name the ledger.
Gates: the list and attach follow the Pending Invoices Upload tab (`role_profiles.PENDING_INVOICE_UPLOAD_PROFILES`);
No invoice is Admin and Accountant Lead (`CARD_NO_INVOICE_PROFILES`). The rules are `services/card_invoices.py`.
Both writes re-read the expense `FOR UPDATE` and save through the document layer (its `doc_events` run, and
`track_changes` keeps a Version). The gates and the two writes (`require_profile`, `save_invoice`,
`save_no_invoice`) are shared with the Cashbook sub-tab (`cashbook_invoices.py`, #1592) and live in
`services/expense_invoices.py`.
"""

import frappe

from nirmaan_stack.services.card_invoices import (
    CARD_SPEND_SQL,
    CardExpenseFacts,
    card_line_details,
    is_card_spend,
    statement_months,
)
from nirmaan_stack.services.expense_bills.approval import last_rejection_sql
from nirmaan_stack.services.expense_invoices import (
    require_profile,
    require_upload_access,
    save_invoice,
    save_no_invoice,
)
from nirmaan_stack.services.outflow_import.card_statement import merchant_key
from nirmaan_stack.services.role_profiles import CARD_NO_INVOICE_PROFILES

PROJECT_EXPENSE = "Project Expenses"
NON_PROJECT_EXPENSE = "Non Project Expenses"
EXPENSE_DOCTYPES = (PROJECT_EXPENSE, NON_PROJECT_EXPENSE)

_QUEUE_SQL = """
    SELECT e.name, e.payment_date, e.amount, e.type AS expense_type, e.payment_ref,
           e.credit_card_statement, s.holder, s.statement_date, s.period_from, s.period_to,
           {project} AS project, {project_name} AS project_name,
           {last_bill_rejected} AS last_bill_rejected
    FROM "tab{doctype}" e
    JOIN "tabCredit Card Statement" s ON s.name = e.credit_card_statement
    {project_join}
    WHERE {card_spend}
      AND COALESCE(e.invoice_attachment, '') = ''
      AND COALESCE(e.no_invoice_by, '') = ''
"""


def _queue_rows(doctype: str) -> list[dict]:
    if doctype == PROJECT_EXPENSE:
        parts = {
            "project": "e.projects",
            "project_name": "p.project_name",
            "project_join": 'LEFT JOIN "tabProjects" p ON p.name = e.projects',
        }
    else:
        parts = {"project": "NULL", "project_name": "NULL", "project_join": ""}
    return frappe.db.sql(
        _QUEUE_SQL.format(
            doctype=doctype,
            card_spend=CARD_SPEND_SQL,
            last_bill_rejected=last_rejection_sql("e", "%(doctype)s"),
            **parts,
        ),
        {"doctype": doctype},
        as_dict=True,
    )


@frappe.whitelist()
def get_card_invoice_queue() -> list[dict]:
    """Every card spend still waiting for its invoice, on either ledger: no invoice file, not marked No invoice.
    Newest first.

    Each row: `name`, `doctype` (the ledger), `payment_date`, `amount`, `expense_type`, `details` (the statement
    line), `merchant` (its merchant key), `holder` (the card holder: who spent it), `credit_card_statement`,
    `statement_date`, `period_from`, `period_to`, `project` and `project_name` (None on a Non Project spend),
    `last_bill_rejected` (the reason its latest Expense bill was rejected, else None) and `statement_months` (every
    "YYYY-MM" its period overlaps, GLOSSARY *Statement month*; a statement always has both period dates, the doctype
    requires them). The screen filters by holder and statement month itself: the list is one or two statements'
    worth of spends.
    """
    require_upload_access()
    rows = []
    for doctype in EXPENSE_DOCTYPES:
        for row in _queue_rows(doctype):
            row["doctype"] = doctype
            row["details"] = card_line_details(row.pop("payment_ref"))
            row["merchant"] = merchant_key(row["details"]) if row["details"] else ""
            row["statement_months"] = statement_months(row["period_from"], row["period_to"])
            rows.append(row)
    rows.sort(key=lambda r: (str(r["payment_date"] or ""), r["name"]), reverse=True)
    return rows


def _locked_facts(expense: str, doctype: str):
    if doctype not in EXPENSE_DOCTYPES:
        frappe.throw(f"'{doctype}' is not an expense ledger.")
    doc = frappe.get_doc(doctype, expense, for_update=True)
    facts = CardExpenseFacts(
        name=doc.name,
        is_card=is_card_spend(doc.get("credit_card_statement"), doc.amount),
        invoice_attachment=doc.invoice_attachment,
        no_invoice_by=doc.no_invoice_by,
    )
    return doc, facts


@frappe.whitelist(methods=["POST"])
def attach_card_invoice(
    expense: str,
    invoice_attachment: str,
    invoice_ref: str | None = None,
    invoice_date: str | None = None,
    doctype: str = NON_PROJECT_EXPENSE,
    bill_count: int = 1,
) -> dict:
    """File `invoice_attachment` (a File URL already uploaded against the expense) as card spend `expense`'s
    invoice, on ledger `doctype` (a moved card spend is a Project Expense); `invoice_ref` and `invoice_date` are
    optional (a food receipt may have neither). The spend then leaves the list. Refused: no file, a future date, not
    a card spend, already invoiced or marked No invoice.
    `bill_count`: how many picked files the dialog joined into the file; two or more make its bill Not checked.

    Example: `{"expense": "NPE-0042", "invoice_attachment": "/private/files/zomato.pdf"}` -> `{"name": "NPE-0042"}`.
    """
    user = require_upload_access()
    doc, facts = _locked_facts(expense, doctype)
    return save_invoice(doc, facts, invoice_attachment, invoice_ref, invoice_date, user, bill_count)


@frappe.whitelist(methods=["POST"])
def mark_card_no_invoice(expense: str, reason: str, doctype: str = NON_PROJECT_EXPENSE) -> dict:
    """Mark card spend `expense` (on ledger `doctype`) *No invoice*: it will never have one, for the typed `reason`.
    Records who and when on the expense, which then leaves the list. Admin and Accountant Lead only.

    Example: `{"expense": "NPE-0042", "reason": "Toll booth, no receipt"}` -> `{"name": "NPE-0042"}`.
    """
    user = require_profile(CARD_NO_INVOICE_PROFILES, "Only an Admin or an Accountant Lead can mark a card spend No invoice.")
    doc, facts = _locked_facts(expense, doctype)
    return save_no_invoice(doc, facts, reason, user)
