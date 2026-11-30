"""What a priced download of one BoQ must hold, read from the DB, plus the BoQ's original workbook.

    devenv.sh script <task> .claude/skills/verify/bin/boq_merged_rows_download_db.py <BOQ> [<dir>]

With `<dir>`, fetches the BoQ's stored workbook once, the way the parse and the downloads fetch it, and copies it to
`<dir>/<BOQ>-original.xlsx`, not again while that file is there. `<dir>` must be a folder the container sees,
such as the task env's own `tmp/`.
`walk_boq_merged_rows_job.py` compares each download with it. Prints one line: `DOWNLOAD <json>`, with
the BoQ's title and project, and for each current committed data sheet:
- its column role map, header row and whether BCS is on;
- its merged rows, {Excel row: top row};
- the records each download reads (the current version's filled rates, colours, remarks and BCS cost rows), as
  `[excel_row, col_letter, value]`.
Reads only.
"""

import json
import os
import shutil
import sys

import frappe

from nirmaan_stack.api.boq.wizard.commit_pipeline import _as_json_dict
from nirmaan_stack.api.boq.wizard.parse_run import _fetch_boq_file_to_tempfile

boq, folder = sys.argv[1], (sys.argv[2] if len(sys.argv) > 2 else None)
info = frappe.db.get_value("BOQs", boq, ["boq_name", "project", "source_file_url"], as_dict=True)
original = None
if folder:  # a bucket fetch: only for a BoQ whose downloads the owner approved; once, kept for reruns
    original = f"{folder}/{boq}-original.xlsx"
    if not os.path.exists(original):
        shutil.move(_fetch_boq_file_to_tempfile(info.source_file_url), original)

sheets = []
for s in frappe.get_all("BoQ Sheet", filters={"boq": boq, "is_current": 1, "treat_as": "data"},
                        fields=["name", "sheet_name", "commit_version", "column_role_map", "header_row",
                                "bcs_enabled"], order_by="sheet_order asc"):
    keys = {"boq": boq, "sheet_name": s.sheet_name, "committed_version": s.commit_version, "is_current": 1}
    role_map = _as_json_dict(s.column_role_map)
    sheets.append({
        "sheet": s.sheet_name, "boq_sheet": s.name, "header_row": s.header_row, "bcs_enabled": s.bcs_enabled,
        "roles": {c: (e or {}).get("role") for c, e in role_map.items()},
        "merged": {r.source_row_number: r.merged_into_row for r in frappe.get_all(
            "BOQ Nodes", filters={"sheet": s.name, "merged_into_row": [">", 0]},
            fields=["source_row_number", "merged_into_row"])},
        "rates": [[p.excel_row, p.col_letter, p.rate] for p in frappe.get_all(
            "BoQ Cell Pricing", filters={**keys, "is_filled": 1}, fields=["excel_row", "col_letter", "rate"])],
        "colors": [[c.excel_row, c.col_letter, c.color] for c in frappe.get_all(
            "BoQ Cell Color", filters=keys, fields=["excel_row", "col_letter", "color"])],
        "remarks": [[r.excel_row, None, r.remark] for r in frappe.get_all(
            "BoQ Cell Remark", filters=keys, fields=["excel_row", "remark"])],
        "costs": [[c.excel_row, None, [c.supply_rate, c.install_rate, c.combined_rate]] for c in frappe.get_all(
            "BoQ Row BCS Rate", filters=keys, fields=["excel_row", "supply_rate", "install_rate", "combined_rate"])],
    })
print("DOWNLOAD " + json.dumps({
    "boq": boq, "title": info.boq_name, "project": frappe.db.get_value("Projects", info.project, "project_name"),
    "original": original, "sheets": sheets,
}, default=str))
