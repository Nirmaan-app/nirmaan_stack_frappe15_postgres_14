# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""Queue the job that marks the merged rows of every BoQ committed before #1774 (spec #1773, #1778, #1790).

The patch does no marking itself: reading every stored workbook inside migrate was killed (exit 137) on a DB with
451 BoQs. It only queues `api/boq/wizard/merged_rows_job.run` on the long queue, which marks one BoQ at a time,
records each finished BoQ, and says in its module docstring what it writes and why.
"""

from nirmaan_stack.api.boq.wizard import merged_rows_job


def execute():
    merged_rows_job.queue()
