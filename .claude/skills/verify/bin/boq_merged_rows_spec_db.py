"""Print what the spec #1773 walk reads back from one fixture BoQ, as JSON lines.

    devenv.sh script <task> .claude/skills/verify/bin/boq_merged_rows_spec_db.py <boq name>

`REVIEW` [[Excel row, merged_into_row, description, unit, qty_total, rate_combined, amount_total, qty Block A], ...]
from the BoQ Review Rows (the parse), `NODES` the same from the current committed BOQ Nodes (with node_type last,
empty when the BoQ is not committed), `CV` the current commit version (0 when none), `GATE` the category gate's blank rows, `SUMMARY` the freeze summary's two blank
counts and its frozen flag, `POPULATION` the Excel rows the rate-suggest population holds
(extraction.assemble_population), `MATCH` the rows rate matching would card (cards.sheet_items), `CATEGORIES`
[[Excel row, final_category_id, human_category_id], ...] (current records), `SNAPSHOT` the Excel rows of the latest
freeze's truth snapshot batch, `RECORDS` per input doctype the Excel rows that hold a current record.
"""

import json
import sys

import frappe

from nirmaan_stack.api.boq.wizard.classify import get_freeze_summary
from nirmaan_stack.services.boq_category import persist
from nirmaan_stack.services.boq_parser.tests.fixtures import merged_items as fx
from nirmaan_stack.services.boq_rate_master import extraction
from nirmaan_stack.services.boq_rate_match import cards

boq = sys.argv[1]
sheet = fx.SHEET_NAME


def area_qty(raw) -> float | None:
    data = json.loads(raw) if isinstance(raw, str) and raw else (raw or {})
    return data.get(fx.AREA) if isinstance(data, dict) else None


review = frappe.get_all(
    "BoQ Review Row", filters={"boq": boq, "sheet_name": sheet},
    fields=["source_row_number", "merged_into_row", "description", "unit", "qty_total", "rate_combined",
            "amount_total", "qty_by_area"],
    order_by="row_index",
)
print("REVIEW " + json.dumps([[r.source_row_number, r.merged_into_row or 0, r.description or "", r.unit or "",
                               r.qty_total, r.rate_combined, r.amount_total, area_qty(r.qty_by_area)] for r in review]))

cv = frappe.db.get_value("BoQ Sheet", {"boq": boq, "sheet_name": sheet, "is_current": 1}, "commit_version")
print("CV " + json.dumps(cv or 0))
if not cv:
    print("NODES []")
    sys.exit(0)

nodes = frappe.get_all(
    "BOQ Nodes", filters={"boq": boq, "is_current": 1},
    fields=["name", "source_row_number", "merged_into_row", "description", "unit", "qty", "combined_rate",
            "total_amount", "node_type"],
    order_by="source_row_number",
)
area = {r.parent: r.qty for r in frappe.get_all("BOQ Node Qty By Area", filters={"parent": ["in", [n.name for n in nodes]]},
                                                fields=["parent", "qty"])} if nodes else {}
print("NODES " + json.dumps([[n.source_row_number, n.merged_into_row or 0, n.description or "", n.unit or "", n.qty,
                              n.combined_rate, n.total_amount, area.get(n.name), n.node_type] for n in nodes]))

summary = get_freeze_summary(boq_name=boq, sheet_name=sheet)
print("GATE " + json.dumps(len(persist.blank_category_eligible_rows(boq, sheet, cv))))
print("SUMMARY " + json.dumps({k: summary[k] for k in ("uncategorised_preambles", "uncategorised_line_items", "frozen")}))
print("POPULATION " + json.dumps(sorted(r["excel_row"] for r in extraction.assemble_population(boq, sheet)[1])))
print("MATCH " + json.dumps([er for er, _item in cards.sheet_items(boq, sheet)[1]]))

cats = frappe.get_all("BoQ Row Category", filters={"boq": boq, "sheet_name": sheet, "is_current": 1},
                      fields=["excel_row", "final_category_id", "human_category_id"], order_by="excel_row")
print("CATEGORIES " + json.dumps([[c.excel_row, c.final_category_id or "", c.human_category_id or ""] for c in cats]))

batch = frappe.get_all("BoQ Category Truth Snapshot", filters={"boq": boq, "sheet_name": sheet},
                       fields=["snapshot_batch"], order_by="creation desc", limit=1, pluck="snapshot_batch")
print("SNAPSHOT " + json.dumps(sorted(frappe.get_all(
    "BoQ Category Truth Snapshot", filters={"boq": boq, "snapshot_batch": batch[0]}, pluck="excel_row")) if batch else []))

records = {}
for doctype in ("BoQ Cell Pricing", "BoQ Row BCS Rate", "BoQ Cell Remark", "BoQ Cell Color", "BoQ Cell Dismissal",
                "BoQ Cell Reconciliation Choice"):
    filters = {"boq": boq, "sheet_name": sheet}
    if frappe.get_meta(doctype).has_field("is_current"):
        filters["is_current"] = 1
    records[doctype] = sorted(set(frappe.get_all(doctype, filters=filters, pluck="excel_row")))
print("RECORDS " + json.dumps(records))
