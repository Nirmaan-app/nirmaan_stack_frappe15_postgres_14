# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""Fill old Expense bills from what the reader already read (#1825, spec #1812 stories 58-60).

Before spec #1812 an Expense bill kept the reader's supplier name, supplier GSTIN, net amount and GST lines only
inside its stored reader output (`reader_output`). This gives every bill that has one what a reading gives a bill
today, from that output alone: NO AI CALL, nothing is read afresh.

WHAT EACH BILL GETS
    * Its read fields (`read_supplier_name`, `read_supplier_gstin`, `read_base_amount`, `read_gst_amount`), derived
      from the stored entities as the reader derives them (`reading.bill_read_from_entities`, the GST by
      `invoice_autofill.gst_from_entities`) and kept as the reader keeps them (`reading.read_fields`).
    * Its own supplier name, GSTIN, base and GST (and total), by the fill rule (`bill_details.fill_from_reading`):
      only on a bill whose Bill check is Matched and that no person decided (`reading.nobody_decided`), and only where
      nobody gave them.
    * Its Vendor, by the reader's rule (`reading.link_vendor`): a Vendor of any type holding its GSTIN is linked; an
      Expense Vendor is created only for a Matched bill nobody decided. Any other bill with a GSTIN no Vendor holds
      waits with none (an approved one that did not read Matched shows as *Vendor not confirmed*) until a Vendor
      comes to hold it. Its GSTIN is the one read, as on a bill nobody decided, also when a person approved it
      before spec #1812: Approve then asked for no GSTIN, base or GST, so its blank ones are no person's choice
      (`bill_details.vendor_gstin_of`).

WHAT IT NEVER TOUCHES
    A bill's status, who approved it and when, its Bill check, number and date, and its read total. A Pending bill
    that reads as one the reader would approve today stays Pending: the patch decides nothing.

THROUGH THE DOCUMENT LAYER
    Each changed bill is saved (a Version keeps the change; `Expense Bill` has no doc_events). Its Vendor is set by
    `vendor_by_gstin.put_vendor`, which also gives a paid Project Expense with no vendor its bill's Vendor (#1823), so
    the bill's Expense is locked before the bill (THE ONE LOCK ORDER, `services/expense_bills/__init__`). A Vendor
    created is committed on a connection of its own, and its creation links the other bills already waiting with its
    GSTIN (`waiting_bills.link_waiting_bills`).

IDEMPOTENT
    A bill already filled gets the same read values, has no empty own field the rule may fill, and has its Vendor
    (or still none to link), so it is not saved again: a second run changes nothing.

BATCHES
    `BATCH_SIZE` bills per transaction, committed after each, so a large table holds no one long transaction. A bill
    that fails is rolled back to its savepoint, logged and counted; the rest go on.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

import frappe
from frappe.utils import now_datetime

from nirmaan_stack.services.expense_bills import APPROVED, BILL_DOCTYPE, PENDING, SYSTEM_APPROVER
from nirmaan_stack.services.expense_bills.bill_check import MATCHED, BillRead, BillVerdict, money
from nirmaan_stack.services.expense_bills.bill_details import DETAIL_FIELDS, fill_from_reading
from nirmaan_stack.services.expense_bills.reading import (
    Reading,
    bill_read_from_entities,
    link_vendor,
    nobody_decided,
    read_fields,
)

BATCH_SIZE = 200

#: The read fields spec #1812 added: the ones a bill read before it lacks.
READ_FIELDS = ("read_supplier_name", "read_supplier_gstin", "read_base_amount", "read_gst_amount")
_AMOUNTS = {"read_base_amount", "read_gst_amount", "invoice_amount", "invoice_base_amount", "invoice_gst_amount"}
_WATCHED = (*READ_FIELDS, *DETAIL_FIELDS, "vendor")


@dataclass
class BackfillReport:
    """What one run did: bills it saved, of them the ones whose own fields it filled and the ones it gave a Vendor,
    the Expense Vendors it created, and the bills that failed."""

    saved: int = 0
    filled: int = 0
    linked: int = 0
    vendors_created: int = 0
    failed: list[str] = field(default_factory=list)
    linked_vendors: set[str] = field(default_factory=set)

    def text(self) -> str:
        return (
            f"Expense bills filled from their stored reading: {self.saved}; own fields filled: {self.filled}; "
            f"Vendor linked: {self.linked} (Expense Vendors created: {self.vendors_created}); failed: {len(self.failed)}"
        )


def execute():
    """The patch: every bill with a stored reading, then the counts."""
    print(backfill_bills().text())


def backfill_bills(names: list[str] | None = None) -> BackfillReport:
    """Fill each Expense bill with a stored reader output (only those of `names` when given), `BATCH_SIZE` per
    committed transaction. Returns the counts."""
    started = now_datetime()
    report = BackfillReport()
    bills = bills_with_reading(names)
    for start in range(0, len(bills), BATCH_SIZE):
        for bill in bills[start : start + BATCH_SIZE]:
            _backfill_one(bill, report)
        frappe.db.commit()
    if report.linked_vendors:
        report.vendors_created = frappe.db.count(
            "Vendors", {"name": ["in", list(report.linked_vendors)], "creation": [">=", started]}
        )
    return report


def bills_with_reading(names: list[str] | None = None) -> list[str]:
    """The Expense bills that keep a reader output (within `names` when given): first the ones that may create their
    Vendor (Matched, nobody decided: `reading.nobody_decided`'s rule), then the rest, each oldest first.

    ⚠️ THE ORDER IS WHAT MAKES ONE RUN ENOUGH. A bill that may only link waits for a Vendor; one created later in the
    run links the bills waiting with its GSTIN (`waiting_bills.link_waiting_bills`), but on its own connection,
    which cannot see a bill this run filled and has not committed yet. Created first, the Vendor is there when such a
    bill is filled, so a second run finds nothing left to link."""
    scope = "AND name IN %(names)s" if names is not None else ""
    return frappe.db.sql_list(
        f"""SELECT name FROM "tab{BILL_DOCTYPE}" WHERE reader_output IS NOT NULL {scope}
            ORDER BY (bill_check = %(matched)s
                      AND (status = %(pending)s OR (status = %(approved)s AND approved_by = %(system)s))) DESC,
                     creation, name""",
        {"names": tuple(names or ("",)), "matched": MATCHED, "pending": PENDING, "approved": APPROVED,
         "system": SYSTEM_APPROVER},
    )


def _backfill_one(name: str, report: BackfillReport) -> None:
    savepoint = f"backfill_bill_{frappe.generate_hash(length=8)}"
    frappe.db.savepoint(savepoint)
    try:
        outcome = backfill_bill(name)
    except Exception:
        frappe.db.rollback(save_point=savepoint)
        frappe.local.message_log = []
        frappe.log_error(title=f"Expense bill {name}: not filled from its stored reading")
        report.failed.append(name)
        return
    frappe.db.release_savepoint(savepoint)
    if outcome is None:
        return
    filled, vendor = outcome
    report.saved += 1
    report.filled += filled
    if vendor:
        report.linked += 1
        report.linked_vendors.add(vendor)


def backfill_bill(name: str) -> tuple[bool, str | None] | None:
    """Fill Expense bill `name` from its stored reader output (the module docstring). None when nothing changed
    (nothing saved); else (whether its own fields were filled, the Vendor it was given or None). Does not commit."""
    head = frappe.db.get_value(BILL_DOCTYPE, name, ["expense_doctype", "expense", "is_latest"], as_dict=True)
    if head.is_latest:
        # The Expense before the bill (THE ONE LOCK ORDER): `put_vendor` may give it the bill's Vendor (#1823). A
        # lock only: a retired bill's Expense may be gone, and a gone one is simply not locked.
        frappe.db.sql(f'SELECT 1 FROM "tab{head.expense_doctype}" WHERE name = %s FOR UPDATE', head.expense)
    bill = frappe.get_doc(BILL_DOCTYPE, name, for_update=True)
    output = _stored_output(bill.reader_output)
    if output is None:
        return None
    read = bill_read_from_entities(output["entities"])
    before = _watched(bill)

    bill.update({key: value for key, value in read_fields(Reading(read, output)).items() if key in READ_FIELDS})
    matched_and_undecided = bill.bill_check == MATCHED and nobody_decided(bill)
    if matched_and_undecided:
        fill_from_reading(bill, _matched_verdict(read))
    had_vendor = bool(bill.vendor)
    link_vendor(bill, trusted=matched_and_undecided)

    after = _watched(bill)
    if after == before:
        return None
    # An old bill may name an Expense or a statement line deleted since (a retired bill's, `receive.retire_bills`):
    # history the patch neither writes nor repairs, so the save does not check those links. Its Vendor is one
    # `resolve_vendor` gave, which exists.
    bill.flags.ignore_links = True
    bill.save(ignore_permissions=True)
    filled = any(before[f] != after[f] for f in DETAIL_FIELDS)
    return filled, (bill.vendor if bill.vendor and not had_vendor else None)


def _stored_output(value) -> dict | None:
    """The stored reader output as {"entities": [...], ...}; None when there is none or it holds no entity list."""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return None
    if not isinstance(value, dict) or not isinstance(value.get("entities"), list):
        return None
    return value


def _matched_verdict(read: BillRead) -> BillVerdict:
    """The verdict of a bill whose recorded Bill check is Matched, with what its stored reading gives to fill. The
    recorded check stands (it is not judged again): the patch only reads what the reader read then."""
    return BillVerdict(
        MATCHED,
        "",
        (read.invoice_no or "").strip(),
        read.invoice_date,
        read.total,
        (read.supplier_name or "").strip(),
        (read.supplier_gstin or "").strip(),
        read.split,
    )


def _watched(bill) -> dict:
    """The fields the patch may change, comparable across a reload (amounts to the paisa, blanks as None)."""
    return {f: money(bill.get(f)) if f in _AMOUNTS else (bill.get(f) or None) for f in _WATCHED}
