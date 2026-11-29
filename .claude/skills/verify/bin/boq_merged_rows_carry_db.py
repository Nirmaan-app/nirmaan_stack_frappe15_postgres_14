"""Print, per carried doctype, the Excel rows holding a current record on one BoQ's current committed version (#1783).

    devenv.sh script <task> .claude/skills/verify/bin/boq_merged_rows_carry_db.py <boq name>

Prints `MERGED <json>` (the current nodes' {Excel row: top row}) and `RECORDS <json>` ({doctype: [Excel rows]}).
"""

import json
import sys

import frappe

from nirmaan_stack.services.boq_parser.tests.fixtures import merged_items as fx

boq = sys.argv[1]
cv = frappe.db.get_value("BoQ Sheet", {"boq": boq, "sheet_name": fx.SHEET_NAME, "is_current": 1}, "commit_version")
merged = frappe.get_all("BOQ Nodes", filters={"boq": boq, "is_current": 1, "merged_into_row": [">", 0]},
                        fields=["source_row_number", "merged_into_row"])
print("MERGED " + json.dumps({m.source_row_number: m.merged_into_row for m in merged}))
records = {}
for doctype in ("BoQ Cell Pricing", "BoQ Row Category", "BoQ Cell Remark", "BoQ Cell Color"):
    filters = {"boq": boq, "sheet_name": fx.SHEET_NAME, "committed_version": cv}
    if frappe.get_meta(doctype).has_field("is_current"):
        filters["is_current"] = 1
    records[doctype] = sorted(set(frappe.get_all(doctype, filters=filters, pluck="excel_row")))
print("RECORDS " + json.dumps(records))
