# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""Mark the merged rows of every BoQ committed before #1774, once, at upgrade (spec #1773, ticket #1778).

Since #1774 the parser finds a merged row (a row below the top of a vertical merge over Unit, Qty, Rate or Amount)
and the commit stores its top row on the node (`BOQ Nodes.merged_into_row`). A BoQ committed earlier has none of
this: its merged rows are unmarked and carry the Qty, Rate and Amount the parser copied down from the top row.
Owner decision (2026-11-27): they are marked automatically, once, here; nothing a person entered is cleared.

WHICH SHEETS
    Every current committed data sheet of a BoQ whose client workbook is stored (`BOQs.source_file_url`): uploads
    and revisions alike. The workbook is fetched with the fetch and repair the parse uses, and the merged rows are
    found by the parse's own rule (`orchestrator.detect_merged_rows`, on the sheet's committed config), so this
    marks exactly the rows a fresh parse would.

WHAT IS WRITTEN
    On each merged row's node of the current committed version: `merged_into_row` = its top row, and the copied
    Qty, Rate and Amount set to 0, the per-area ones included -- what a commit since #1774 stores for a merged row
    (0 is how Frappe stores an empty Float or Currency; the columns are NOT NULL). Nothing else. Every record a
    person entered -- BoQ Cell Pricing, BoQ Row BCS Rate, BoQ Row Category, BoQ Cell Remark, BoQ Cell Color, BoQ Cell
    Dismissal, BoQ Cell Reconciliation Choice -- stays exactly as it is: a value already on a merged row goes
    dormant, because the editor hides it, the counts skip it and the downloads never write it (#1775, #1776).

SKIPPED, AND LOGGED WITH ITS BOQ AND SHEET
    A template-origin BoQ or one with no stored workbook (there is nothing to read); a sheet with no stored column
    layout; a workbook that cannot be fetched or read. Each is printed in the migrate output and written to the
    `merged_rows_patch` log, and the patch goes on: one bad sheet never fails the migrate. Each sheet commits on
    its own, so a failure rolls back that sheet alone.

IDEMPOTENT
    A sheet that already has a marked row (marked by its parse, or by an earlier run) is left alone, so a second run
    reads nothing it marked. A sheet with no merged rows is read again and changes nothing.

RAW `set_value`, NOT `doc.save` -- AND WHY SKIPPING THE LIFECYCLE IS CORRECT HERE (CODING_STANDARDS rule 1)
    BOQ Nodes carries doc_events. `validate` re-checks the tree (type, parent, level) and a Line Item's qty, none of
    which this changes (0 is a set qty, as the commit writes for an item with none). `before_save` re-derives
    `path` from the parent, which is unchanged. `on_update` writes the edit audit of a reviewer's change; these
    values were never entered by anyone -- they are the parser's copies of the top row's cells, which the top row
    keeps and the workbook still holds. No recompute is needed: the committed controllers are capture-only (no
    amount or parent rate is derived from these fields), and a merged row carries no amount of its own. The child
    table `BOQ Node Qty By Area` has no doc_events.
"""

from __future__ import annotations

import os

import frappe

from nirmaan_stack.api.boq.wizard.parse_run import _fetch_boq_file_to_tempfile
from nirmaan_stack.api.boq.wizard.revision_carry import _committed_data_sheet
from nirmaan_stack.services.boq_parser.config import SheetConfig
from nirmaan_stack.services.boq_parser.orchestrator import detect_merged_rows

# ⚠️ Spelled here as they were on 2026-11-27: a patch is history, and a later change to the live code must not
# change what it writes on a site that runs it late.
_NODE = "BOQ Nodes"
_NODE_AREA = "BOQ Node Qty By Area"
_COPIED_CELLS = ("qty", "supply_rate", "install_rate", "combined_rate",
                 "supply_amount", "install_amount", "total_amount")


def execute():
    mark_merged_rows()


def mark_merged_rows(boqs: list[str] | None = None) -> dict:
    """Mark the merged rows of every committed sheet the module docstring's WHICH SHEETS names (only those of
    `boqs` when given). Commits each sheet on its own. Returns {"marked": [(boq, sheet, rows marked)],
    "skipped": [(boq, sheet, reason)]}."""
    filters = {"is_current": 1, "treat_as": "data"}
    if boqs:
        filters["boq"] = ["in", boqs]
    by_boq: dict[str, list] = {}
    for s in frappe.get_all("BoQ Sheet", filters=filters, fields=["name", "boq", "sheet_name"],
                            order_by="boq asc, sheet_order asc"):
        by_boq.setdefault(s.boq, []).append(s)

    summary = {"marked": [], "skipped": []}
    for boq, sheets in by_boq.items():
        _mark_boq(boq, sheets, summary)
    print(f"Merged rows marked on {len(summary['marked'])} committed sheet(s); "
          f"{len(summary['skipped'])} sheet(s) skipped.")
    return summary


def _skip(summary, boq, sheet, reason) -> None:
    summary["skipped"].append((boq, sheet, reason))
    message = f"Merged rows not marked: BoQ {boq}, sheet {sheet!r}: {reason}"
    print(message)
    frappe.logger("merged_rows_patch", allow_site=True).warning(message)


def _mark_boq(boq, sheets, summary) -> None:
    info = frappe.db.get_value("BOQs", boq, ["origin", "source_file_url"], as_dict=True) or {}
    to_read = [s for s in sheets if not _already_marked(s.name)]
    if not to_read:
        return
    if info.get("origin") == "template" or not info.get("source_file_url"):
        reason = ("a template-origin BoQ has no client workbook" if info.get("origin") == "template"
                  else "the BoQ has no stored workbook")
        for s in to_read:
            _skip(summary, boq, s.sheet_name, reason)
        return
    try:
        path = _fetch_boq_file_to_tempfile(info["source_file_url"])
    except Exception as exc:  # noqa: BLE001 -- one unreadable workbook never fails the migrate
        frappe.db.rollback()
        for s in to_read:
            _skip(summary, boq, s.sheet_name, f"the workbook could not be fetched ({exc})")
        return
    try:
        for s in to_read:
            try:
                count = _mark_sheet(boq, s, path)
                frappe.db.commit()
            except Exception as exc:  # noqa: BLE001 -- one unreadable sheet never fails the migrate
                frappe.db.rollback()
                _skip(summary, boq, s.sheet_name, f"the workbook could not be read ({exc})")
                continue
            if count is None:
                _skip(summary, boq, s.sheet_name, "the sheet has no stored column layout")
            elif count:
                summary["marked"].append((boq, s.sheet_name, count))
                print(f"Merged rows marked: BoQ {boq}, sheet {s.sheet_name!r}: {count} row(s)")
    finally:
        os.unlink(path)


def _already_marked(sheet_doc) -> bool:
    return bool(frappe.db.exists(_NODE, {"sheet": sheet_doc, "is_current": 1, "merged_into_row": [">", 0]}))


def _mark_sheet(boq, sheet, path) -> int | None:
    """Mark one sheet's merged rows; the count marked, or None when it has no stored column layout."""
    committed = _committed_data_sheet(boq, sheet.sheet_name)
    if committed is None:
        return None
    merged = detect_merged_rows(
        path, SheetConfig.model_validate({**committed.config, "sheet_name": sheet.sheet_name})
    )
    if not merged:
        return 0
    nodes = frappe.get_all(
        _NODE, filters={"sheet": sheet.name, "is_current": 1, "source_row_number": ["in", list(merged)]},
        fields=["name", "source_row_number"],
    )
    for node in nodes:
        # Raw writes: the module docstring says why skipping the BOQ Nodes hooks is correct.
        frappe.db.set_value(
            _NODE, node.name,
            {"merged_into_row": merged[node.source_row_number], **{f: 0 for f in _COPIED_CELLS}},
        )
        for child in frappe.get_all(_NODE_AREA, filters={"parent": node.name, "parenttype": _NODE},
                                    pluck="name"):
            frappe.db.set_value(_NODE_AREA, child, {f: 0 for f in _COPIED_CELLS})
    return len(nodes)
