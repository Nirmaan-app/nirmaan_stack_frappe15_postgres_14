"""Run the merged-rows job (`merged_rows_job.run`) in place, timed, for `walk_boq_merged_rows_job.py`.

    devenv.sh script <task> .claude/skills/verify/bin/boq_merged_rows_job_run.py              > run-1.log  # every BoQ
    devenv.sh script <task> .claude/skills/verify/bin/boq_merged_rows_job_run.py              > run-2.log  # again
    devenv.sh script <task> .claude/skills/verify/bin/boq_merged_rows_job_run.py BOQ-.. BOQ-.. > run-3-forced.log

With BoQs named, it first drops their finished records (`forget_finished`), so the run reads them again, then runs
on those BoQs only. It fetches each BoQ's workbook from the bucket, as the queued job does: run it only with the
owner's OK. Prints the job's own lines and, last, `SUMMARY <json>`: the seconds taken, this process's peak memory,
the count per summary key and the summary itself.
"""

import json
import resource
import sys
import time

import frappe

from nirmaan_stack.api.boq.wizard import merged_rows_job

boqs = sys.argv[1:] or None
for boq in boqs or []:
    merged_rows_job.forget_finished(boq)
frappe.db.commit()
started = time.monotonic()
summary = merged_rows_job.run(boqs=boqs)
print("SUMMARY " + json.dumps({
    "seconds": round(time.monotonic() - started, 1),
    "peak_rss_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1),
    "counts": {k: len(v) for k, v in summary.items()}, "summary": summary,
}, default=str))
