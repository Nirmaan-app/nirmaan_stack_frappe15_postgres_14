"""Snapshot what `merged_rows_job.run()` may touch, as one JSON line, for the spec #1773 walk of old BoQs.

    devenv.sh script <task> .claude/skills/verify/bin/boq_merged_rows_job_db.py [BOQ ...] > snap.json

Taken before and after the job (and after a second run), `walk_boq_merged_rows_job.py` compares two of them:
- `entered`: per doctype a person enters (BoQ Cell Pricing, BoQ Row BCS Rate, BoQ Row Category, BoQ Cell Remark,
  BoQ Cell Color, BoQ Cell Dismissal, BoQ Cell Reconciliation Choice), its row count and a digest of every row's
  every field. The job never reads or writes them (stories 28, 29).
- `marked`: current nodes and review rows with a mark, in all, and per BoQ.
- `finished`: the BoQs the job recorded as finished; `boqs` all BoQs, `committed_boqs` those with a current committed
  data sheet (the ones the job reads).
- `nodes`: for each named BoQ, every current node's row, mark and figures (qty, rates, amounts), so the walk can say
  which figures were zeroed as copies and which a person's value kept.
"""

import hashlib
import json
import sys

import frappe

from nirmaan_stack.api.boq.wizard.merged_rows_job import _FINISHED_PARENT
from nirmaan_stack.services.boq_parser.merged_row_copies import NODE_FIGURES

ENTERED = ("BoQ Cell Pricing", "BoQ Row BCS Rate", "BoQ Row Category", "BoQ Cell Remark", "BoQ Cell Color",
           "BoQ Cell Dismissal", "BoQ Cell Reconciliation Choice")


def digest(doctype: str) -> dict:
    rows = frappe.get_all(doctype, fields=["*"], order_by="name asc")
    blob = json.dumps(rows, default=str, sort_keys=True).encode()
    return {"count": len(rows), "sha": hashlib.sha256(blob).hexdigest()}


def marked_per_boq(doctype: str, filters: dict) -> dict:
    return {r.boq: r.n for r in frappe.get_all(
        doctype, filters={**filters, "merged_into_row": [">", 0]}, fields=["boq", "count(name) as n"],
        group_by="boq")}


nodes_marked = marked_per_boq("BOQ Nodes", {"is_current": 1})
review_marked = marked_per_boq("BoQ Review Row", {})
named = sys.argv[1:]
print(json.dumps({
    "entered": {d: digest(d) for d in ENTERED},
    "marked": {"nodes": sum(nodes_marked.values()), "review_rows": sum(review_marked.values()),
               "boqs": len(nodes_marked), "nodes_per_boq": nodes_marked, "review_per_boq": review_marked},
    "finished": sorted(frappe.get_all("DefaultValue", filters={"parent": _FINISHED_PARENT}, pluck="defkey")),
    "boqs": frappe.db.count("BOQs"),
    "committed_boqs": len(set(frappe.get_all("BoQ Sheet", filters={"is_current": 1, "treat_as": "data"}, pluck="boq"))),
    "nodes": {boq: frappe.get_all(
        "BOQ Nodes", filters={"boq": boq, "is_current": 1},
        fields=["sheet", "source_row_number", "merged_into_row", *NODE_FIGURES],
        order_by="sheet asc, source_row_number asc") for boq in named},
}, default=str))
