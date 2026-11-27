# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""Mark the merged rows of every BoQ committed before #1774, once, at upgrade (spec #1773, ticket #1778).

Since #1774 the parser finds a merged row (a row below the top of a vertical merge over Unit, Qty, Rate or Amount)
and the commit stores its top row on the node (`BOQ Nodes.merged_into_row`). A BoQ committed earlier has none of
this: its merged rows are unmarked and carry the Qty, Rate and Amount the parser copied down from the top row.
Owner decision (2026-11-27): they are marked automatically, once, here; nothing a person entered is cleared.

WHICH SHEETS
    Every current committed data sheet of a BoQ whose client workbook is stored (`BOQs.source_file_url`): uploads
    and revisions alike, since a revision is an uploaded workbook too. The workbook is fetched with the fetch and
    repair the parse uses, and the sheet is parsed again, by `parse_boq` itself, on its committed config -- so the
    merged rows and their figures are exactly what a commit since #1774 would store.

WHAT IS WRITTEN, ON EACH MERGED ROW'S NODE OF THE CURRENT COMMITTED VERSION
    `merged_into_row` = its top row. And a Qty, Rate or Amount field (per area too) is set to 0 -- how Frappe stores
    an empty Float or Currency; the columns are NOT NULL -- only when BOTH hold:
      * the fresh parse leaves it empty (its cell sits under the merge), and
      * the node still holds exactly its top row's value for that field (it is the parser's copy).
    So a value the client wrote in an unmerged cell of the row stays, and so does one a person typed over the copy
    (it no longer equals the top's): that one is kept and logged. Every record a person entered -- BoQ Cell Pricing,
    BoQ Row BCS Rate, BoQ Row Category, BoQ Cell Remark, BoQ Cell Color, BoQ Cell Dismissal, BoQ Cell
    Reconciliation Choice -- is not read or written at all: a value already on a merged row goes dormant, because
    the editor hides it, the counts skip it and the downloads never write it (#1775, #1776).

SKIPPED, AND LOGGED WITH ITS BOQ AND SHEET
    A template-origin BoQ or one with no stored workbook (there is nothing to read); a sheet with no stored column
    layout; a workbook that cannot be fetched or parsed; any other error on one BoQ. Each is printed in the migrate
    output and written to the `merged_rows_patch` log, and the patch goes on: one bad sheet never fails the
    migrate. Each sheet commits on its own, so a failure rolls back that sheet alone.

IDEMPOTENT
    A sheet that already has a marked row (marked by its parse, or by an earlier run) is left alone, so a second run
    changes nothing it marked. A sheet with no merged rows is read again and changes nothing.

RAW `set_value`, NOT `doc.save` -- AND WHY SKIPPING THE LIFECYCLE IS CORRECT HERE (CODING_STANDARDS rule 1)
    BOQ Nodes carries doc_events. `validate` re-checks the tree (type, parent, level) and a Line Item's qty, none of
    which this changes (0 is a set qty, as the commit writes for an item with none). `before_save` re-derives
    `path` from the parent, which is unchanged. `on_update` writes the edit audit of a reviewer's change; the
    values zeroed here were never entered by anyone -- they are the parser's copies of the top row's cells, which
    the top row keeps and the workbook still holds. No recompute is needed: the committed controllers are
    capture-only (no amount or parent rate is derived from these fields), and a merged row carries no amount of
    its own. The child table `BOQ Node Qty By Area` has no doc_events.
"""

from __future__ import annotations

import os

import frappe

from nirmaan_stack.api.boq.wizard.commit_pipeline import _explode_area_children
from nirmaan_stack.api.boq.wizard.parse_run import _fetch_boq_file_to_tempfile, flatten_resolved_row
from nirmaan_stack.api.boq.wizard.revision_carry import _committed_data_sheet
from nirmaan_stack.services.boq_category.persist import merged_into_row_by_node
from nirmaan_stack.services.boq_parser.config import MappingConfig, MasterBoqMetadata, SheetConfig
from nirmaan_stack.services.boq_parser.orchestrator import parse_boq

# The doctype names and the review-row -> node field mapping as the commit used them on 2026-11-27
# (commit_pipeline._build_node), spelled here so the patch reads plainly.
_NODE = "BOQ Nodes"
_NODE_AREA = "BOQ Node Qty By Area"
_NODE_FROM_PARSE = {
    "qty": "qty_total",
    "supply_rate": "rate_supply",
    "install_rate": "rate_install",
    "combined_rate": "rate_combined",
    "supply_amount": "amount_supply",
    "install_amount": "amount_install",
    "total_amount": "amount_total",
}
_AREA_FIELDS = tuple(_NODE_FROM_PARSE)  # a per-area child carries the same seven names


def execute():
    mark_merged_rows()


def copies_to_blank(row: dict, top: dict, fresh: dict, fields) -> tuple[list[str], list[str]]:
    """Which of `fields` on a merged row are the parser's copies to set to 0, and which hold a value a person must
    have typed. `row` and `top` are the stored values of the row and of its top row; `fresh` is what a parse since
    #1774 gives the row. A field is a copy when the fresh parse leaves it empty and the row still holds exactly the
    top's value; one the fresh parse leaves empty that differs from the top's is typed, and is kept.
    Returns (copies, typed)."""
    copies, typed = [], []
    for f in fields:
        stored = row.get(f) or 0
        if not stored or fresh.get(f):
            continue
        (copies if stored == (top.get(f) or 0) else typed).append(f)
    return copies, typed


def mark_merged_rows(boqs: list[str] | None = None) -> dict:
    """Mark the merged rows of every committed sheet the module docstring's WHICH SHEETS names (only those of
    `boqs` when given). Commits each sheet on its own. Returns {"marked": [(boq, sheet, rows marked)],
    "kept": [(boq, sheet, excel row, field)], "skipped": [(boq, sheet, reason)]}."""
    filters = {"is_current": 1, "treat_as": "data"}
    if boqs:
        filters["boq"] = ["in", boqs]
    by_boq: dict[str, list] = {}
    for s in frappe.get_all("BoQ Sheet", filters=filters, fields=["name", "boq", "sheet_name"],
                            order_by="boq asc, sheet_order asc"):
        by_boq.setdefault(s.boq, []).append(s)

    summary = {"marked": [], "kept": [], "skipped": []}
    for boq, sheets in by_boq.items():
        try:
            _mark_boq(boq, sheets, summary)
        except Exception as exc:  # noqa: BLE001 -- one bad BoQ never fails the migrate
            frappe.db.rollback()
            for s in sheets:
                _log(summary["skipped"], (boq, s.sheet_name, f"an error stopped it ({exc})"))
    print(f"Merged rows marked on {len(summary['marked'])} committed sheet(s); "
          f"{len(summary['kept'])} typed value(s) kept; {len(summary['skipped'])} sheet(s) skipped.")
    return summary


def _log(into: list, entry: tuple) -> None:
    into.append(entry)
    boq, sheet, *rest = entry
    message = f"Merged rows: BoQ {boq}, sheet {sheet!r}: " + " ".join(str(x) for x in rest)
    print(message)
    frappe.logger("merged_rows_patch", allow_site=True).warning(message)


def _mark_boq(boq, sheets, summary) -> None:
    to_read = [s for s in sheets if not _already_marked(s.name)]
    if not to_read:
        return
    info = frappe.db.get_value("BOQs", boq, ["origin", "source_file_url"], as_dict=True) or {}
    if info.get("origin") == "template" or not info.get("source_file_url"):
        reason = ("skipped: a template-origin BoQ has no client workbook" if info.get("origin") == "template"
                  else "skipped: the BoQ has no stored workbook")
        for s in to_read:
            _log(summary["skipped"], (boq, s.sheet_name, reason))
        return
    try:
        path = _fetch_boq_file_to_tempfile(info["source_file_url"])
    except Exception as exc:  # noqa: BLE001 -- one unreadable workbook never fails the migrate
        frappe.db.rollback()
        for s in to_read:
            _log(summary["skipped"], (boq, s.sheet_name, f"skipped: the workbook could not be fetched ({exc})"))
        return
    try:
        for s in to_read:
            try:
                count = _mark_sheet(boq, s, path, summary)
                frappe.db.commit()
            except Exception as exc:  # noqa: BLE001 -- one unreadable sheet never fails the migrate
                frappe.db.rollback()
                _log(summary["skipped"], (boq, s.sheet_name, f"skipped: the workbook could not be read ({exc})"))
                continue
            if count is None:
                _log(summary["skipped"], (boq, s.sheet_name, "skipped: the sheet has no stored column layout"))
            elif count:
                summary["marked"].append((boq, s.sheet_name, count))
                print(f"Merged rows: BoQ {boq}, sheet {s.sheet_name!r}: {count} row(s) marked")
    finally:
        os.unlink(path)


def _already_marked(sheet_doc) -> bool:
    nodes = frappe.get_all(_NODE, filters={"sheet": sheet_doc, "is_current": 1}, pluck="name")
    return bool(merged_into_row_by_node(nodes))


def _fresh_parse(boq, sheet_name, path) -> dict | None:
    """{Excel row: the review-row dict a parse since #1774 gives it}, for the sheet's merged rows only; None when
    the sheet has no stored column layout."""
    committed = _committed_data_sheet(boq, sheet_name)
    if committed is None:
        return None
    config = MappingConfig(
        project=boq, master_boq=MasterBoqMetadata(boq_name=boq),
        sheets=[SheetConfig.model_validate({**committed.config, "sheet_name": sheet_name})],
    )
    rows = {}
    for parsed in parse_boq(path, config).sheets:
        for i, resolved in enumerate(parsed.resolved_rows):
            d = flatten_resolved_row(resolved, sheet_name, i)
            if d["merged_into_row"]:
                rows[d["source_row_number"]] = d
    return rows


def _areas(node_name) -> dict:
    return {a.area_name: a for a in frappe.get_all(
        _NODE_AREA, filters={"parent": node_name, "parenttype": _NODE},
        fields=["name", "area_name", *_AREA_FIELDS])}


def _mark_sheet(boq, sheet, path, summary) -> int | None:
    """Mark one sheet's merged rows and zero their copies; the count marked, or None with no stored layout."""
    fresh = _fresh_parse(boq, sheet.sheet_name, path)
    if fresh is None:
        return None
    if not fresh:
        return 0
    tops = {d["merged_into_row"] for d in fresh.values()}
    nodes = {
        n.source_row_number: n for n in frappe.get_all(
            _NODE, filters={"sheet": sheet.name, "is_current": 1,
                            "source_row_number": ["in", list(set(fresh) | tops)]},
            fields=["name", "source_row_number", *_NODE_FROM_PARSE],
        )
    }
    marked = 0
    for excel_row, d in fresh.items():
        node, top = nodes.get(excel_row), nodes.get(d["merged_into_row"])
        if node is None:
            continue  # the row was excluded at commit: no node to mark
        fresh_node = {f: d.get(src) for f, src in _NODE_FROM_PARSE.items()}
        copies, typed = copies_to_blank(node, top or {}, fresh_node, _NODE_FROM_PARSE)
        # Raw writes: the module docstring says why skipping the BOQ Nodes hooks is correct.
        frappe.db.set_value(_NODE, node.name, {"merged_into_row": d["merged_into_row"],
                                               **{f: 0 for f in copies}})
        fresh_areas = {c["area_name"]: c for c in _explode_area_children(
            d.get("qty_by_area"), d.get("rate_by_area"), d.get("amount_by_area"))}
        top_areas = _areas(top.name) if top else {}
        for area, child in _areas(node.name).items():
            child_copies, child_typed = copies_to_blank(
                child, top_areas.get(area, {}), fresh_areas.get(area, {}), _AREA_FIELDS)
            if child_copies:
                frappe.db.set_value(_NODE_AREA, child.name, {f: 0 for f in child_copies})
            typed += [f"{f} ({area})" for f in child_typed]
        for f in typed:
            _log(summary["kept"], (boq, sheet.sheet_name, excel_row,
                                   f"kept {f}: it differs from its top row, so a person typed it"))
        marked += 1
    return marked
