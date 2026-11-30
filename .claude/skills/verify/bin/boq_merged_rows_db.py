"""Print each BoQ Review Row of one BoQ as JSON (#1774, #1788).

    devenv.sh script <task> .claude/skills/verify/bin/boq_merged_rows_db.py <boq name>

`ROWS`: [Excel row, merged_into_row, qty_total]. `STRUCTURE`: [Excel row, effective classification, the effective
parent's Excel row or null], read through the review screen's own resolve_effective.
"""

import json
import sys

import frappe

from nirmaan_stack.api.boq.wizard.review_screen import resolve_effective

rows = frappe.get_all(
    "BoQ Review Row",
    filters={"boq": sys.argv[1]},
    fields=["row_index", "source_row_number", "merged_into_row", "qty_total", "classification",
            "human_classification", "parent_index", "human_parent", "human_is_root"],
    order_by="row_index",
)
print("ROWS " + json.dumps([[r.source_row_number, r.merged_into_row or 0, r.qty_total] for r in rows]))
excel_by_index = {r.row_index: r.source_row_number for r in rows}
structure = []
for r in rows:
    eff = resolve_effective(r)
    structure.append([r.source_row_number, eff["effective_classification"],
                      excel_by_index.get(eff["effective_parent_index"])])
print("STRUCTURE " + json.dumps(structure))
