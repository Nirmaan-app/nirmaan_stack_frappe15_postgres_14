# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""What an Expense bill holds beside its number and date: its total, base, GST, supplier name and supplier GSTIN
(spec #1812, #1814, GLOSSARY *Expense bill*). The one place a person's values for them are checked and put on a
bill (Approve, the Payment Done approve-at-once upload; Confirm, #1816, extends it), and the one place the reader's
values fill them (`fill_from_reading`).

Named as on Vendor Invoices (ADR-0045): `invoice_amount`, `invoice_base_amount`, `invoice_gst_amount`,
`supplier_name`, `supplier_gstin`; the reader's own values sit apart in `read_total`, `read_base_amount`,
`read_gst_amount`, `read_supplier_name`, `read_supplier_gstin`.

⚠️ A CURRENCY COLUMN HOLDS 0, NEVER NULL (Frappe makes every Currency column NOT NULL DEFAULT 0). So "not given" is
0: a total of 0 is no total, and the base and GST are given together or not at all, both 0 meaning the split was not
given, as on a Vendor Invoice (ADR-0030). A GST of 0 beside a base is a real value: a shop with no GST.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

import frappe

from nirmaan_stack.services.expense_bills import APPROVED, BILL_DOCTYPE, PENDING
from nirmaan_stack.services.expense_bills.bill_check import MATCHED, MISMATCHED, BillVerdict, money
from nirmaan_stack.services.vendor_by_gstin import accepted_gstin, put_vendor, resolve_vendor

#: The bill's own fields a person gives (Approve) and a Matched reading fills, in the order a form shows them.
DETAIL_FIELDS = ("invoice_amount", "invoice_base_amount", "invoice_gst_amount", "supplier_name", "supplier_gstin")

TOTAL_REQUIRED = "Enter the bill's total."
BASE_REQUIRED = "Enter the bill's base amount."
GST_REQUIRED = "Enter the bill's GST (0 when the bill has none)."
SPLIT_REQUIRED = "Enter the bill's base amount; base and GST cannot both be 0."
NOT_NEGATIVE = "The bill's {figure} cannot be negative."
# Confirm refused: the bill would stay listed as Vendor not confirmed (#1820).
VENDOR_NAME_REQUIRED = "No Vendor holds GSTIN {gstin} yet. Enter the supplier name: its Expense Vendor is named with it."
GSTIN_UNFIT = (
    "GSTIN {gstin} cannot name a Vendor: it is not 15 characters with a correct check digit, or it is one of the "
    "company's own GSTINs. Correct it, or clear it for a shop with no GSTIN."
)


@dataclass(frozen=True)
class BillDetails:
    """A person's values for a bill: the total, base and GST are required (GST may be 0), the supplier name and
    GSTIN optional (an unregistered shop has no GSTIN)."""

    total: Decimal
    base: Decimal
    gst: Decimal
    supplier_name: str | None = None
    supplier_gstin: str | None = None


def require_details(
    invoice_amount=None, invoice_base_amount=None, invoice_gst_amount=None, supplier_name=None, supplier_gstin=None
) -> BillDetails:
    """A person's typed values as `BillDetails`, or a refusal naming the first one missing or negative: the total (not
    0), the base and the GST (0 allowed, but not both 0). Text that is not a finite number ('NaN') counts as missing.
    The supplier name and GSTIN are optional and kept trimmed."""
    total = _amount(invoice_amount)
    if not total:
        frappe.throw(TOTAL_REQUIRED, title="Bill total required")
    base = _amount(invoice_base_amount)
    if base is None:
        frappe.throw(BASE_REQUIRED, title="Bill base amount required")
    gst = _amount(invoice_gst_amount)
    if gst is None:
        frappe.throw(GST_REQUIRED, title="Bill GST required")
    for figure, value in (("total", total), ("base amount", base), ("GST", gst)):
        if value < 0:
            frappe.throw(NOT_NEGATIVE.format(figure=figure), title="Bill amount negative")
    if not base and not gst:
        frappe.throw(SPLIT_REQUIRED, title="Bill base amount required")
    return BillDetails(
        total, base, gst, (supplier_name or "").strip() or None, (supplier_gstin or "").strip() or None
    )


def put_details(bill, details: BillDetails) -> None:
    """A person's `details` onto Expense bill `bill` (unsaved): they are the bill's own values from now on, and no
    later reading replaces them (`fill_from_reading` fills only a bill nobody decided).

    The person's GSTIN is the trusted one and re-matches the bill (#1820, spec #1812 story 17): its Vendor becomes
    the one that GSTIN names, created as an Expense Vendor with the person's supplier name when none holds it
    (`vendor_by_gstin.resolve_vendor`). A Vendor the bill had from a reading is replaced; no GSTIN, or one no Vendor
    can be found or made by, leaves the bill with none."""
    bill.update(
        {
            "invoice_amount": details.total,
            "invoice_base_amount": details.base,
            "invoice_gst_amount": details.gst,
            "supplier_name": details.supplier_name,
            "supplier_gstin": details.supplier_gstin,
        }
    )
    put_vendor(bill, resolve_vendor(details.supplier_gstin, details.supplier_name, trusted=True))


def fill_from_reading(bill, verdict: BillVerdict) -> None:
    """The fill rule (GLOSSARY *Bill check*): a verdict's total, and a Matched one's supplier name, GSTIN, base and GST,
    onto bill `bill` (unsaved, undecided: Pending, or approved on arrival by the system), each only where nobody gave
    it. The base and GST fill together. Never called on a bill a person decided."""
    if verdict.total is not None and not bill.invoice_amount:
        bill.invoice_amount = verdict.total
    if not verdict.matched:
        return
    bill.supplier_name = bill.supplier_name or verdict.supplier_name or None
    bill.supplier_gstin = bill.supplier_gstin or verdict.supplier_gstin or None
    if verdict.split and not has_split(bill.invoice_base_amount, bill.invoice_gst_amount):
        bill.invoice_base_amount, bill.invoice_gst_amount = verdict.split


def read_split_fields(split: tuple[Decimal, Decimal] | None) -> dict:
    """The read base and GST as the bill keeps them: both, or both 0 when the reader did not read both."""
    base, gst = split or (None, None)
    return {"read_base_amount": base or 0, "read_gst_amount": gst or 0}


def has_split(base, gst) -> bool:
    """Were a base and GST given? Both 0 means not (the module docstring)."""
    return bool(money(base) or money(gst))


def details_missing_sql(alias: str) -> str:
    """SQL, true on Expense bill `alias` when it is in Details missing (GLOSSARY *Details missing*): its Expense's
    latest bill, approved (by a person or the system), and lacking its total, or its base and GST (`has_split`'s
    rule: both 0), or *Vendor not confirmed* (`vendor_not_confirmed_sql`, #1820). The one rule the All Invoices
    filter and Confirm read. Each reason a bill is listed for is one clause of `reasons`."""
    reasons = (
        f"{alias}.invoice_amount = 0",
        f"({alias}.invoice_base_amount = 0 AND {alias}.invoice_gst_amount = 0)",
        vendor_not_confirmed_sql(alias),
    )
    return f"({alias}.is_latest = 1 AND {alias}.status = '{APPROVED}' AND ({' OR '.join(reasons)}))"


def vendor_gstin_of(bill) -> str | None:
    """The supplier GSTIN Expense bill `bill`'s Vendor follows (#1819, #1820, #1825): its own; else, on a bill not
    Rejected whose details no person gave, the one read. A person gives them with the base and GST: Approve, Confirm
    and the approve-at-once upload always give both (`require_details`), and only a Matched reading otherwise fills
    them, with the GSTIN beside them. So a Pending bill, one only the system approved, and one a person approved
    before spec #1812 gave Approve the base, GST and GSTIN (its base and GST are blank: that person could give no
    GSTIN, #1825) all follow the read GSTIN. Once a person gave the details, the bill's own GSTIN is the only one: one
    they left blank names no Vendor (spec #1812 story 17). Its SQL twin is in `vendor_not_confirmed_sql`."""
    own = (bill.supplier_gstin or "").strip()
    if own:
        return own
    if bill.status in (PENDING, APPROVED) and not has_split(bill.invoice_base_amount, bill.invoice_gst_amount):
        return (bill.read_supplier_gstin or "").strip() or None
    return None


def vendor_not_confirmed_sql(alias: str) -> str:
    """SQL, true on approved Expense bill `alias` when its Vendor is not confirmed (#1820, GLOSSARY *Vendor not
    confirmed*): it has a supplier GSTIN, no Vendor, and did not read Matched, so no Vendor may be made from its
    GSTIN until a person confirms it. Its GSTIN is the one its Vendor follows (`vendor_gstin_of`, the twin of this
    SQL for an approved bill): its own, else, while no person gave its base and GST (only the system approved it, or
    a person did before spec #1812, #1825), the one read. A bill with neither is never listed for its Vendor."""
    read_counts = f"{alias}.invoice_base_amount = 0 AND {alias}.invoice_gst_amount = 0"
    gstin = (
        f"COALESCE(NULLIF(BTRIM({alias}.supplier_gstin), ''), "
        f"CASE WHEN {read_counts} THEN NULLIF(BTRIM({alias}.read_supplier_gstin), '') END)"
    )
    return f"({gstin} IS NOT NULL AND COALESCE({alias}.vendor, '') = '' AND {alias}.bill_check <> '{MATCHED}')"


def confirm_bill(name: str, details: BillDetails) -> None:
    """Confirm (#1816): a person's `details` onto Expense bill `name`, which must be in Details missing; the bill
    leaves the list. Its approval (status, who approved, when) stays as it is. Its Vendor is the one the person's
    GSTIN names, linked or created (`put_details`, #1820). Saved through the document layer (a Version is kept);
    does not commit. Refused, naming why, when the bill would stay listed as Vendor not confirmed: a GSTIN no Vendor
    can be found or made by.

    Locks the bill's Expense first, then the bill: THE ONE LOCK ORDER (the package docstring)."""
    expense_doctype, expense = frappe.db.get_value(BILL_DOCTYPE, name, ["expense_doctype", "expense"]) or (None, None)
    if not expense_doctype:
        frappe.throw(f"Expense bill {name} not found.", frappe.DoesNotExistError)
    frappe.get_doc(expense_doctype, expense, for_update=True)
    bill = frappe.get_doc(BILL_DOCTYPE, name, for_update=True)
    if not _in_details_missing(name):
        frappe.throw(f"Expense bill {name} is not in Details missing; there is nothing to confirm.")
    put_details(bill, details)
    bill.save(ignore_permissions=True)
    if _in_details_missing(name):
        # The figures are given (`require_details`), so only its Vendor keeps it listed.
        gstin = details.supplier_gstin
        frappe.throw(
            VENDOR_NAME_REQUIRED.format(gstin=gstin) if accepted_gstin(gstin) else GSTIN_UNFIT.format(gstin=gstin),
            title="Vendor not confirmed",
        )


def _in_details_missing(name: str) -> bool:
    return bool(
        frappe.db.sql(f'SELECT 1 FROM "tab{BILL_DOCTYPE}" b WHERE b.name = %s AND {details_missing_sql("b")}', name)
    )


def prefill_sql(alias: str) -> dict[str, str]:
    """SQL expressions (column name -> expression) of the values an Approve form starts from, for Expense bill
    `alias`: the bill's own where given, else what the reader read. The total offers a read total only on a compared
    bill (Matched or Mismatched); the base and GST come as a pair; NULL where neither has one."""
    own_split = f"({alias}.invoice_base_amount <> 0 OR {alias}.invoice_gst_amount <> 0)"
    read_split = f"({alias}.read_base_amount <> 0 OR {alias}.read_gst_amount <> 0)"

    def pair(own: str, read: str) -> str:
        return f"CASE WHEN {own_split} THEN {alias}.{own} WHEN {read_split} THEN {alias}.{read} END"

    return {
        "invoice_amount": f"""COALESCE(NULLIF({alias}.invoice_amount, 0),
            CASE WHEN {alias}.bill_check IN ('{MATCHED}', '{MISMATCHED}') THEN NULLIF({alias}.read_total, 0) END)""",
        "invoice_base_amount": pair("invoice_base_amount", "read_base_amount"),
        "invoice_gst_amount": pair("invoice_gst_amount", "read_gst_amount"),
        "supplier_name": f"COALESCE(NULLIF({alias}.supplier_name, ''), NULLIF({alias}.read_supplier_name, ''))",
        "supplier_gstin": f"COALESCE(NULLIF({alias}.supplier_gstin, ''), NULLIF({alias}.read_supplier_gstin, ''))",
    }


def _amount(value) -> Decimal | None:
    """A typed amount as rupees to the paisa; None when blank or not a finite number ('NaN', 'Infinity')."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    try:
        amount = money(str(value).replace(",", "").strip())
    except InvalidOperation:
        return None
    return amount if amount.is_finite() else None
