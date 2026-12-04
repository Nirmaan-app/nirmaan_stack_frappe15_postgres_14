# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""THE ONE VENDOR-RESOLUTION RULE (spec #1812, #1819; ADR-0056): the Vendor a supplier GSTIN names, found or created.

Every caller uses it: the bill reader (`expense_bills.reading.record_check`), Approve and Confirm (#1820), the Porter
invoice check (#1822) and the backfill (#1825).

1. The GSTIN is normalised (`vendor_gstin.normalize_gstin`) and accepted only when it is 15 characters with a correct
   check digit (`vendor_gstin.has_check_digit`) and is none of the company's own GSTINs (the `Project GST` records):
   a reader that swapped supplier and receiver must not make the company its own Vendor.
2. A Vendor of any type that holds it is the answer.
3. Otherwise, only when the caller trusts the GSTIN (a Matched read, a person's approval or confirm, a Porter Invoice
   from its statement) and the supplier name is not blank, an Expense Vendor is created with that name.
4. A create that loses the race to the unique rule (`Vendors.GSTIN_UNIQUE_INDEX`) answers the Vendor that won, with
   no error.

⚠️ AN EXPENSE VENDOR IS CREATED AND COMMITTED ON A CONNECTION OF ITS OWN (`_on_own_connection`), not in the caller's
transaction. A connection's first transaction runs at REPEATABLE READ (psycopg2's own `BEGIN`; a web request's is
one), every later one at READ COMMITTED (`api/outflow_import/cashbook._lock_pending_line`). At REPEATABLE READ, once
another transaction commits a Vendor after the caller's first statement, the caller can neither read it (the winner
of a GSTIN race) nor take the next `VEN-Expense-` number (the series row it updated is a serialization failure to
lock). A short transaction of its own, tried again on a lost race, sees both, whatever the caller's level. So the
Vendor stays even if the caller's transaction rolls back (an Expense Vendor no bill links is left for a person to
remove, spec #1812), and the caller's own transaction may not see the Vendor it is given: put the answer on a
document with `put_vendor`, which then skips Frappe's link check for it.
"""

from __future__ import annotations

from contextlib import contextmanager

import frappe
from psycopg2.errors import TransactionRollbackError

from nirmaan_stack.services.data_field import fit_data_field
from nirmaan_stack.services.expense_bills.expense_vendor import take_bill_vendor
from nirmaan_stack.services.outflow_import.concurrency import is_unique_refusal_by_index
from nirmaan_stack.services.vendor_gstin import has_check_digit, normalize_gstin
from nirmaan_stack.services.vendor_types import EXPENSE_VENDOR

#: How often a create refused by a concurrent writer (a lost GSTIN race, a serialization failure on the series) is
#: tried again, each in a fresh transaction that sees what the other committed.
_ATTEMPTS = 5

#: The own connection never waits forever on a lock the caller's transaction holds (a self-deadlock PostgreSQL
#: cannot see, as the two connections are one process). A backstop only: no caller holds what the create takes (its
#: callers lock an Expense, a bill or a Porter Invoice, never a Vendor row or the `VEN-Expense-` series row, and the
#: new Vendor's auto-link skips locked bills), so a timeout here is a fault to see in the log, not a wait to retry.
_LOCK_TIMEOUT = "20s"


def accepted_gstin(gstin) -> str:
    """`gstin` in normal form when a Vendor may be found or created by it (rule 1); `""` when not."""
    normal = normalize_gstin(gstin)
    if not normal or not has_check_digit(normal) or normal in own_gstins():
        return ""
    return normal


def own_gstins() -> set[str]:
    """The company's own GSTINs, in normal form: every `Project GST` record."""
    return {normalize_gstin(g) for g in frappe.get_all("Project GST", pluck="gstin")}


def resolve_vendor(gstin, supplier_name, *, trusted: bool) -> str | None:
    """The Vendor (its name) that holds `gstin`, created as an Expense Vendor named `supplier_name` when none does and
    `trusted`; None when the GSTIN is not accepted, or none holds it and it is not trusted or the name is blank. The
    module docstring's rules; a created Vendor is committed on its own connection."""
    from nirmaan_stack.nirmaan_stack.doctype.vendors.vendors import vendor_holding_gstin

    normal = accepted_gstin(gstin)
    if not normal:
        return None
    holder = vendor_holding_gstin(normal)
    if holder:
        return holder.name
    name = fit_data_field(supplier_name)  # the Vendor's name, a Data field: a statement's or a reader's text
    if not trusted or not name:
        return None
    return _create_expense_vendor(normal, name)


def put_vendor(doc, vendor: str | None, fieldname: str = "vendor") -> None:
    """Set `doc.<fieldname>` (unsaved) to `vendor`, an answer of `resolve_vendor`. A Vendor the caller's transaction
    cannot see (committed after its snapshot) exists all the same, so the save skips the link check.

    An Expense bill's Vendor is also taken by its Expense when that is a paid Project Expense with no vendor
    (`expense_bills.expense_vendor.take_bill_vendor`, #1823): the caller locks the Expense before the bill."""
    doc.set(fieldname, vendor)
    if vendor and not frappe.db.exists("Vendors", vendor):
        doc.flags.ignore_links = True
    take_bill_vendor(doc)


def _create_expense_vendor(gstin: str, name: str) -> str:
    """The Vendor holding `gstin` once this returns: a new Expense Vendor named `name`, or the one another writer
    committed first. Each attempt is one committed transaction on the own connection."""
    from nirmaan_stack.nirmaan_stack.doctype.vendors.vendors import is_gstin_taken, vendor_holding_gstin

    messages = len(frappe.local.message_log or [])
    with _on_own_connection() as own:
        for attempt in range(_ATTEMPTS):
            try:
                holder = vendor_holding_gstin(gstin)
                if holder:
                    own.rollback()
                    return holder.name
                doc = frappe.get_doc({
                    "doctype": "Vendors",
                    "vendor_name": name,
                    "vendor_type": EXPENSE_VENDOR,
                    "vendor_gst": gstin,
                }).insert(ignore_permissions=True)
                own.commit()
                return doc.name
            except Exception as exc:
                own.rollback()
                if attempt + 1 == _ATTEMPTS or not (is_gstin_taken(exc) or _is_concurrent_refusal(exc)):
                    raise
                # A lost race is no error: its refusal's message is not the caller's.
                del frappe.local.message_log[messages:]


#: The key of Frappe's naming-series table. Before the first Expense Vendor exists, two creates at once (the Porter
#: invoice check's threads, #1822) both insert the `VEN-Expense-` row (`naming.getseries`); the loser's next try finds
#: the row and takes the next number.
_SERIES_KEY = "tabSeries_pkey"


def _is_concurrent_refusal(exc: BaseException) -> bool:
    """A refusal that trying again in a fresh transaction can get past: a serialization failure or deadlock, or a
    lost race to start the series."""
    return isinstance(exc, (TransactionRollbackError, frappe.QueryDeadlockError)) or is_unique_refusal_by_index(
        exc, _SERIES_KEY
    )


@contextmanager
def _on_own_connection():
    """`frappe.db` is a new connection to the site's database for the block, then the caller's again. The block
    commits or rolls back its own work; whatever it leaves open is rolled back."""
    caller = frappe.local.db
    conf = frappe.local.conf
    own = frappe.database.get_db(
        socket=conf.db_socket, host=conf.db_host, port=conf.db_port,
        user=conf.db_name, password=conf.db_password, cur_db_name=conf.db_name,
    )
    own.connect()
    frappe.local.db = own
    try:
        own.sql(f"SET lock_timeout = '{_LOCK_TIMEOUT}'")
        own.commit()  # a session setting made in a transaction that rolls back is undone with it
        yield own
    finally:
        try:
            own.rollback()
            own.close()
        finally:
            frappe.local.db = caller
