# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# See license.txt

"""Test-only: open statement lines staged directly, alike in everything but what the caller varies.

A test helper, not a test module: imported by `test_icici_one_expense_per_line` and the match record's own
`test_outflow_row_match`. Two lines staged with one Txn Id and one remark are two copies of one bank line, as two
statements that overlap stage it; with two remarks they are two different lines that share a Txn Id.

NOTHING IS COMMITTED HERE. A caller that needs the lines on another connection commits, and purges them.
"""

from datetime import datetime

import frappe

from nirmaan_stack.services.outflow_import.settlement_reference import resolve_settlement_reference
from nirmaan_stack.services.outflow_import.sources import ICICI_STATEMENT_SOURCE
from nirmaan_stack.services.outflow_import.status import ROW_MISMATCHED

BATCH_DOCTYPE = "Outflow Import Batch"
ROW_DOCTYPE = "Outflow Import Row"
LINE_DATE = datetime(2026, 9, 1, 11, 0, 0)
LINE_AMOUNT = 4250.0


def stage_batch(source: str = ICICI_STATEMENT_SOURCE) -> str:
    """An import of `source` in review, with no lines."""
    batch = frappe.new_doc(BATCH_DOCTYPE)
    batch.update({"source": source, "status": "In Review"})
    batch.insert(ignore_permissions=True)
    return batch.name


def stage_line(batch: str, transfer_id: str, remarks: str, source: str = ICICI_STATEMENT_SOURCE) -> str:
    """One open debit line of `batch`: `LINE_AMOUNT` on `LINE_DATE`, with this Txn Id and these remarks."""
    row = frappe.new_doc(ROW_DOCTYPE)
    row.update(
        {
            "import_batch": batch,
            "source": source,
            "transfer_id": transfer_id,
            "amount": LINE_AMOUNT,
            "direction": "Debit",
            "added_on": LINE_DATE,
            "remarks": remarks,
            "settlement_reference": resolve_settlement_reference(
                bank_reference_no="",
                reference_id="",
                transfer_id=transfer_id,
                remarks=remarks,
                source=source,
            ),
            "row_status": ROW_MISMATCHED,
        }
    )
    row.insert(ignore_permissions=True)
    return row.name
