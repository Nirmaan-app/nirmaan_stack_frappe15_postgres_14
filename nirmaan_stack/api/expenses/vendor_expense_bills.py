# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""A Vendor's Expense bills, and the Expense Vendors listed for cleanup (#1824, spec #1812 stories 39 and 45,
GLOSSARY *Expense Vendor*). Both in the data-table contract (`services/list_page.py`).

* `get_vendor_expense_bills`: the Vendor page's Expense Bills tab. The Vendor comes as the filter
  `["vendor", "=", <Vendor>]`; rows are All Invoices' (`services/expense_bills/bill_rows.py`), on every pill.
* `get_unlinked_expense_vendors`: Vendors -> Expense Vendors to clean up (`services/expense_bills/unlinked_vendors`).
  Read only: the app deletes no Vendor; each row links its Vendor page.

Gates: the tab, `VENDOR_EXPENSE_BILL_PROFILES` (who may list Expense bills on All Invoices, plus HR Executive, HR Lead
and every procurement profile, owner rulings 2026-12-04 and 2026-12-05); the cleanup list, `INVOICE_APPROVAL_PROFILES` (Admin, Developer,
Accountant, Accountant Lead).
"""

import frappe

from nirmaan_stack.services.expense_bills.bill_rows import vendor_bill_rows_sql
from nirmaan_stack.services.expense_bills.unlinked_vendors import UNLINKED_EXPENSE_VENDORS_SQL
from nirmaan_stack.services.expense_invoices import require_profile
from nirmaan_stack.services.list_page import ListSpec, page, split_filters
from nirmaan_stack.services.role_profiles import INVOICE_APPROVAL_PROFILES, VENDOR_EXPENSE_BILL_PROFILES

NOT_PERMITTED = "Only an Admin or an Accountant can list expense bills."
VENDOR_BILLS_NOT_PERMITTED = "Only an Admin, an Accountant, HR or Procurement can list a Vendor's expense bills."

BILLS_SPEC = ListSpec(
    filterable=frozenset({"bill_check", "approval", "is_latest", "expense", "expense_doctype"}),
    dates=frozenset({"payment_date", "invoice_date", "creation"}),
    searchable=("invoice_no", "expense", "project_name", "name"),
    sortable=frozenset({"invoice_amount", "invoice_base_amount", "invoice_gst_amount", "invoice_no", "name"}),
    default_order='q."creation" DESC, q."name" DESC',
)

CLEANUP_SPEC = ListSpec(
    filterable=frozenset(),
    dates=frozenset({"creation"}),
    searchable=("vendor_name", "vendor_gst", "name"),
    sortable=frozenset({"vendor_name", "vendor_gst", "name"}),
    default_order='q."creation" DESC, q."name" DESC',
)


@frappe.whitelist()
def get_vendor_expense_bills(
    doctype=None,
    fields=None,
    filters=None,
    order_by=None,
    limit_start=0,
    limit_page_length=None,
    search_term=None,
    current_search_fields=None,
    for_export=False,
    **kwargs,
) -> dict:
    """One page of the Expense bills that link the Vendor `filters` names (`["vendor", "=", <Vendor>]`), newest
    first. Each row has All Invoices' columns (`all_expense_bills.get_all_expense_bills`), with the bill's own
    `invoice_amount`, `invoice_base_amount` and `invoice_gst_amount`.

    Example: `filters=[["vendor","=","VEN-Expense-0007"]]` ->
    `{"data": [{"name": "EB-2026-00042", "invoice_amount": 1180.0, ...}], "total_count": 1, ...}`.
    """
    require_profile(VENDOR_EXPENSE_BILL_PROFILES, VENDOR_BILLS_NOT_PERMITTED)
    own, rest = split_filters(filters, {"vendor"})
    vendor = own.get("vendor")
    if not vendor:
        frappe.throw("Name the Vendor whose Expense bills to list.")
    rows_sql, params = vendor_bill_rows_sql()
    return page(BILLS_SPEC, rows_sql, {**params, "vendor": vendor}, rest, order_by, limit_start,
                limit_page_length, search_term, current_search_fields, for_export)


@frappe.whitelist()
def get_unlinked_expense_vendors(
    doctype=None,
    fields=None,
    filters=None,
    order_by=None,
    limit_start=0,
    limit_page_length=None,
    search_term=None,
    current_search_fields=None,
    for_export=False,
    **kwargs,
) -> dict:
    """One page of the Expense Vendors that no Expense bill and no Porter Invoice links, newest first: `name`,
    `vendor_name`, `vendor_gst`, `creation`. Nothing is deleted.

    Example: `{"data": [{"name": "VEN-Expense-0003", "vendor_name": "...", ...}], "total_count": 1, ...}`.
    """
    require_profile(INVOICE_APPROVAL_PROFILES, NOT_PERMITTED)
    _, rest = split_filters(filters, set())
    return page(CLEANUP_SPEC, UNLINKED_EXPENSE_VENDORS_SQL, {}, rest, order_by, limit_start, limit_page_length,
                search_term, current_search_fields, for_export)
