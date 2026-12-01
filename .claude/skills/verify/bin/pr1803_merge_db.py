"""Read-only: the merged rows of the PR #1803 merge walk's merged-rows BoQ, and every record stored on them.

    devenv.sh script <task> .claude/skills/verify/bin/pr1803_merge_db.py <merged-rows BoQ name>

The BoQ is the one develop's `boq_merged_rows_pricing_seed.py` makes. Prints `MERGED <json>`: its merged rows (Excel row ->
top row) and the Excel rows of every rate, BCS cost and category stored on them, so the walk can show the screen hides
them and the walk added nothing.
"""

import json
import sys

import frappe

boq = sys.argv[1]
sheet = frappe.db.get_value("BoQ Sheet", {"boq": boq, "is_current": 1}, ["name", "sheet_name"], as_dict=True)
merged = {
    n.source_row_number: n.merged_into_row
    for n in frappe.get_all("BOQ Nodes", filters={"boq": boq, "sheet": sheet.name, "is_current": 1},
                            fields=["source_row_number", "merged_into_row"])
    if n.merged_into_row
}
stored = {
    doctype: sorted(frappe.get_all(doctype, filters={"boq": boq, "excel_row": ["in", list(merged) or [0]]}, pluck="excel_row"))
    for doctype in ("BoQ Cell Pricing", "BoQ Row BCS Rate", "BoQ Row Category")
}
print("MERGED", json.dumps({"boq": boq, "sheet": sheet.sheet_name, "merged": merged, "stored_on_merged": stored}, default=str))
