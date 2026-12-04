# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""The Bill check's verdict: does an expense bill's total agree with its statement line? (#1639, spec #1637)

PURE MODULE -- no `frappe`, no database, in the shape of the Porter verdict (`outflow_import.porter_verdict`).
The reading job (`expense_bills.reading`) hands it what the reader found and the line's amount. GLOSSARY
*Bill check* names the results.

THE READER'S OWN CONFIDENCE IS NOT USED. The Gemini reader scores every field it returns 1.0, so it tells
nothing; only the total's agreement with the line decides.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from nirmaan_stack.services.outflow_import.amounts import rupees

CHECKING = "Checking"
MATCHED = "Matched"
MISMATCHED = "Mismatched"
NOT_READ = "Not read"
NOT_CHECKED = "Not checked"

#: A total within this of the line amount is Matched, both ends included: paisa round-off on a bill is not a
#: difference (spec story 3).
TOLERANCE = Decimal("1")

#: What a bill's total is compared with, as the Mismatched reason names it: a wallet or card spend's statement line,
#: or the expense's own amount when it has no line (an ordinary expense, #1818; GLOSSARY *Bill check*).
STATEMENT_LINE = "the statement line"
THE_EXPENSE = "the expense"


def money(value) -> Decimal:
    """`value` as a Decimal in rupees, to the paisa (a Currency column, a float, a string; None as 0): the one
    shape every amount takes before it meets `check_bill`."""
    return Decimal(str(value or 0)).quantize(Decimal("0.01"))


@dataclass(frozen=True)
class BillRead:
    """What the reader found on the bill. `total` (incl. GST) is None when it read none; `base` and `gst` are None
    when it read none (`gst` is the GST derived from the total tax or the IGST / CGST / SGST lines, as the PO invoice
    autofill derives it, and None when that derivation is unsure; spec #1812)."""

    total: Decimal | None
    invoice_no: str = ""
    invoice_date: date | None = None
    supplier_name: str = ""
    supplier_gstin: str = ""
    base: Decimal | None = None
    gst: Decimal | None = None

    @property
    def split(self) -> tuple[Decimal, Decimal] | None:
        """(base, GST) when the reader read both, else None: a bill's base and GST are kept together or not at all
        (both 0 means not given, as on a Vendor Invoice, ADR-0030)."""
        return (self.base, self.gst) if self.base is not None and self.gst is not None else None


@dataclass(frozen=True)
class ReadFailed:
    """The reader gave nothing back: an error, a timeout, reading switched off. `reason` says why, as a person
    reads it."""

    reason: str


@dataclass(frozen=True)
class BillVerdict:
    """`result` and its `reason` (blank on Matched); `invoice_no`, `invoice_date`, `total`, `supplier_name`,
    `supplier_gstin` and `split` (base, GST) are what to fill, empty unless the result allows it."""

    result: str
    reason: str = ""
    invoice_no: str = ""
    invoice_date: date | None = None
    total: Decimal | None = None
    supplier_name: str = ""
    supplier_gstin: str = ""
    split: tuple[Decimal, Decimal] | None = None

    @property
    def matched(self) -> bool:
        """A Matched bill fills the bill's own fields nobody typed (GLOSSARY *Bill check*)."""
        return self.result == MATCHED

    @property
    def auto_approves(self) -> bool:
        """A Matched bill whose base and GST were read is approved by the system (GLOSSARY *Expense bill
        approval*, spec #1812 story 19); every other bill waits for a person."""
        return self.matched and self.split is not None


def check_bill(
    read: BillRead | ReadFailed, line_amount: Decimal, bill_count: int = 1, against: str = STATEMENT_LINE
) -> BillVerdict:
    """The Bill check of one bill against `line_amount`, the amount of the statement line that recorded the spend, or
    the expense's own amount when it has none (`against` names which, `THE_EXPENSE`, for the Mismatched reason).

    * Not checked -- the spend carries several bills (`bill_count` > 1): a merged file gives one guessed total, so
      the line amount is taken as its total and no number or date is filled. The reader's output is ignored.
    * Not read -- the reader failed (`ReadFailed`, its reason kept), or read no total.
    * Matched -- the total is within `TOLERANCE` of the line. Its number, date, total, supplier, GSTIN and split are
      the ones to fill.
    * Mismatched -- further off, a credit note's negative total included. Nothing is filled.
    """
    if bill_count > 1:
        return BillVerdict(
            NOT_CHECKED,
            f"The spend carries {bill_count} bills; its total is taken as the line amount.",
            total=line_amount,
        )
    if isinstance(read, ReadFailed):
        return BillVerdict(NOT_READ, read.reason)
    if read.total is None:
        return BillVerdict(NOT_READ, "No total was read on the bill.")
    if abs(read.total - line_amount) > TOLERANCE:
        return BillVerdict(
            MISMATCHED,
            f"The bill's total is {rupees(read.total, paise=True)}; {against} is "
            f"{rupees(line_amount, paise=True)}.",
        )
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
