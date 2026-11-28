"""Mark the merged rows of every BoQ committed before #1774, once, in the background (spec #1773, #1778, #1790).

Since #1774 the parser finds a merged row (a row below the top of a vertical merge over Unit, Qty, Rate or Amount;
under a merge over no Rate or Amount column, only a row that holds no Qty or Rate of its own; owner decision Q1,
2026-11-28) and the commit stores its top row on the node (`BOQ Nodes.merged_into_row`). A BoQ committed earlier has none of
this: its merged rows are unmarked and carry the Qty, Rate and Amount the parser copied down from the top row.
Owner decision (2026-11-27): they are marked automatically, once, by the upgrade; nothing a person entered changes.

QUEUED BY THE UPGRADE, NEVER RUN INSIDE IT
    `patches/v3_0/mark_merged_rows_on_committed_sheets` only calls `queue()`, which starts a background operation
    (services/background_ops) on the long queue: a full parse of every stored workbook inside migrate was killed
    (exit 137) on a DB of 451 BoQs (#1790). frappe.enqueue runs a job in place when Redis is down during migrate;
    `run` refuses that and says how to queue it later. The operation's record says how far it got and, when it
    ends, its duration and the worker's peak memory.

NO PARSE: ONE WORKBOOK AT A TIME, ITS MERGE RANGES ONLY
    Per BoQ, the stored workbook is fetched as the parse fetches it and loaded once (not read-only: merge ranges
    need a full load), closed and let go before the next BoQ. Per committed sheet it reads the stored
    `column_role_map`, `header_row` and excluded rows, and the sheet's merge ranges and cells; `reader.covered_rows`
    applies #1774's own merged-row test to them, so the marks are exactly the ones a parse since #1774 gives.

FREED ROWS, AND UNMARKED ONES (owner decision Q1, 2026-11-28)
    A row under a merge over no Rate or Amount column that holds a Qty or Rate of its own in a cell no merge covers
    is no merged row: it is priced on its own. Until Q1 it was one, and a parse or an earlier run of this job marked
    it. On every sheet it reads, the job first clears `merged_into_row` (to 0) on each current node and each review
    row that is marked but is no merged row under the test above, and logs it ("unmarked"). The figures such a mark
    zeroed cannot be told apart from a 0 a person entered, so they stay 0. Then, when the sheet has no mark left, it
    marks as below, and zeroes a freed row's copies by the same rules without marking it (logged as "freed"): its
    covered cells are empty in the workbook, so a figure fed only by one is the top row's, counted twice. A sheet
    that still has marks was marked by its parse or an earlier run and gets nothing more.

WHAT IS WRITTEN, ON EACH MERGED ROW'S NODE OF THE CURRENT COMMITTED VERSION
    `merged_into_row` = its top row. And each figure (qty, rate, amount; per area too) that
    `services/boq_parser/merged_row_copies` calls a copy is set to 0 -- how Frappe stores an empty Float or
    Currency; the columns are NOT NULL: a covered cell fed it, no cell of the row's own did, and it still equals
    its top row's. A client's own value in an unmerged cell stays, and so does one a person typed over the copy
    (it differs from the top's): that one is kept and logged. The sheet's review row of the same Excel row gets
    the same mark and its copies zeroed by the same rules (per-area figures in its JSON columns), because a
    re-commit and "Set as master template" read the review rows, not the nodes. Row types are not touched. Every record a person
    entered -- BoQ Cell Pricing, BoQ Row BCS Rate, BoQ Row Category, BoQ Cell Remark, BoQ Cell Color, BoQ Cell
    Dismissal, BoQ Cell Reconciliation Choice -- is not read or written: a value already on a merged row goes
    dormant, because the editor hides it, the counts skip it and the downloads never write it (#1775, #1776).

SKIPPED, AND LOGGED WITH ITS BOQ AND SHEET
    A template-origin BoQ or one with no stored workbook; a sheet with no stored column layout, or not in the
    workbook; a workbook that cannot be fetched or opened; any other error on one sheet. Each is printed and
    written to the `merged_rows_job` log, and the job goes on.

IDEMPOTENT AND RESUMABLE
    Each sheet commits on its own, and a BoQ is recorded as finished (`DefaultValue` under parent
    `_FINISHED_PARENT`, one row per BoQ, committed right after its sheets); a run skips the finished BoQs, so after
    a crash or a timeout a rerun (`queue()` again, or `bench execute` on `run`) goes on from the BoQ it stopped in.
    A BoQ whose workbook could not be fetched or opened, or one of whose sheets failed (a lock timeout, a lost
    connection), is not recorded, so a rerun tries it again. A sheet that
    still has a marked row after the unmarking (by its parse since #1774, or by an earlier run) gets no new mark.
    The finished records of runs before Q1 sit under another parent, so a queue on an env that ran the job before
    reads every BoQ again and unmarks what Q1 unmarks.

RAW `set_value`, NOT `doc.save` -- AND WHY SKIPPING THE LIFECYCLE IS CORRECT HERE (CODING_STANDARDS rule 1)
    BOQ Nodes carries doc_events. `validate` re-checks the tree (type, parent, level) and a Line Item's qty, none of
    which this changes (0 is a set qty, as the commit writes for an item with none). `before_save` re-derives
    `path` from the parent, which is unchanged. `on_update` writes the edit audit of a reviewer's change; the
    values zeroed here were never entered by anyone -- they are the parser's copies of the top row's cells, which
    the top row keeps and the workbook still holds. No recompute is needed: the committed controllers are
    capture-only (no amount or parent rate is derived from these fields), and a merged row carries no amount of
    its own. A freed row (no merged row, FREED ROWS above) loses only figures a covered cell fed and that equal its
    top row's -- copies its own Qty and Rate never produced -- so nothing of its own is recomputed from them. The child table `BOQ Node Qty By Area` has no doc_events.
"""

from __future__ import annotations

import gc
import json
import os
import uuid

import openpyxl
from openpyxl.utils import column_index_from_string, get_column_letter

import frappe

from nirmaan_stack.api.boq.wizard.commit_pipeline import _as_json_dict
from nirmaan_stack.api.boq.wizard.parse_run import _fetch_boq_file_to_tempfile
from nirmaan_stack.api.boq.wizard.revision_carry import _committed_data_sheet
from nirmaan_stack.services import background_ops
from nirmaan_stack.services.boq_category.persist import merged_into_row_by_node
from nirmaan_stack.services.boq_parser.merged_row_copies import NODE_FIGURES, copy_candidates, split_copies
from nirmaan_stack.services.boq_parser.config import MERGE_ROLE_ROLES
from nirmaan_stack.services.boq_parser.reader import cell_has_figure, covered_rows, first_data_row

KIND = "mark_merged_rows"
_BUSY = "The job that marks the merged rows of old committed BoQs is already queued or running."
# Long enough for every BoQ of a large site; a run cut short by it resumes on the next queue.
JOB_TIMEOUT_SECONDS = 4 * 60 * 60

_NODE = "BOQ Nodes"
_NODE_AREA = "BOQ Node Qty By Area"
_REVIEW_ROW = "BoQ Review Row"
# A node figure's column on the review row the commit builds it from (commit_pipeline._build_node_pass1).
_REVIEW_FIELD = {
    "qty": "qty_total", "supply_rate": "rate_supply", "install_rate": "rate_install",
    "combined_rate": "rate_combined", "supply_amount": "amount_supply", "install_amount": "amount_install",
    "total_amount": "amount_total",
}
# A per-area amount's key in the review row's nested `amount_by_area` entry (commit_pipeline._explode_area_children).
_AREA_AMOUNT_KEY = {"supply_amount": "supply", "install_amount": "install", "total_amount": "total"}
# Never `__global` / `__default`, whose rows every boot loads. "_q1": runs before owner decision Q1 recorded their
# finished BoQs under "merged_rows_job"; those BoQs are read again, to unmark.
_FINISHED_PARENT = "merged_rows_job_q1"
NOT_QUEUED_TITLE = "Merged rows: the marking job was not queued"


def queue() -> str | None:
    """Start `run_queued` as a background operation on the long queue (services/background_ops): it is queued once
    the caller's transaction commits, and its status record (state, a BoQ count as progress, start and end times,
    the worker's peak memory) is kept for 24 h under the op id printed here. A second start while one is queued or
    running is refused, and so is a start with Redis down: each is printed, never raised, so it never fails
    the migrate. Returns the op id, or None."""
    op_id = str(uuid.uuid4())
    try:
        background_ops.start(KIND, f"{__name__}.run_queued", op_id=op_id, timeout=JOB_TIMEOUT_SECONDS,
                             one_per_user=_BUSY)
    except frappe.ValidationError as exc:
        print(f"Merged rows: not queued again: {exc}")
        return None
    except Exception as exc:  # noqa: BLE001 -- Redis down during migrate: say how to queue it, never fail migrate
        message = (f"Merged rows: the marking job was not queued ({exc}); queue it once Redis and the workers are "
                   f"up: bench --site <site> execute {__name__}.queue")
        print(message)
        frappe.logger("merged_rows_job", allow_site=True).warning(f"not queued: {exc}")
        # A printed line scrolls away in a long migrate; the Error Log keeps it where an admin looks.
        try:
            frappe.log_error(title=NOT_QUEUED_TITLE, message=message)
        except Exception:  # noqa: BLE001 -- the log is a courtesy; it never fails the migrate
            pass
        return None
    print(f"Merged rows: the marking job is queued as background operation {op_id}")
    return op_id


def run_queued() -> dict:
    """The queued work: `run` over every BoQ, returning the counts of its summary (the record keeps them)."""
    return {key: len(entries) for key, entries in run().items()}


def forget_finished(boq: str) -> None:
    """Drop `boq`'s finished record, so the next run reads it again."""
    frappe.db.delete("DefaultValue", {"parent": _FINISHED_PARENT, "defkey": boq})


def run(boqs: list[str] | None = None) -> dict:
    """Mark the merged rows of every current committed data sheet (only those of `boqs` when given), one BoQ at
    a time. Returns {"marked": [(boq, sheet, rows marked)], "unmarked": [(boq, sheet, excel row, what)],
    "freed": [(boq, sheet, excel row, what)],
    "kept": [(boq, sheet, excel row, what)], "skipped": [(boq, sheet, reason)], "already_finished": [boq]}."""
    summary = {"marked": [], "unmarked": [], "freed": [], "kept": [], "skipped": [], "already_finished": []}
    if frappe.flags.in_migrate:
        print("Merged rows: not run inside migrate; queue it once the workers are up: "
              f"bench --site <site> execute {__name__}.queue")
        return summary

    filters = {"is_current": 1, "treat_as": "data"}
    if boqs:
        filters["boq"] = ["in", boqs]
    by_boq: dict[str, list] = {}
    for s in frappe.get_all("BoQ Sheet", filters=filters, fields=["name", "boq", "sheet_name"],
                            order_by="boq asc, sheet_order asc"):
        by_boq.setdefault(s.boq, []).append(s)
    finished = set(frappe.get_all("DefaultValue", filters={"parent": _FINISHED_PARENT}, pluck="defkey"))

    for done, (boq, sheets) in enumerate(by_boq.items()):
        # A no-op outside the queued operation.
        background_ops.set_progress(done * 100 // len(by_boq), f"{done} of {len(by_boq)} BoQs",
                                    detail={"done": done, "total": len(by_boq), "boq": boq})
        if boq in finished:
            summary["already_finished"].append(boq)
            continue
        if _mark_boq(boq, sheets, summary):
            frappe.db.set_default(boq, "1", parent=_FINISHED_PARENT)
        frappe.db.commit()
    print(f"Merged rows marked on {len(summary['marked'])} committed sheet(s); "
          f"{len(summary['unmarked'])} mark(s) cleared; {len(summary['freed'])} freed row(s) cleaned; "
          f"{len(summary['kept'])} typed value(s) kept; {len(summary['skipped'])} sheet(s) skipped; "
          f"{len(summary['already_finished'])} BoQ(s) finished earlier.")
    return summary


def _log(into: list, entry: tuple) -> None:
    into.append(entry)
    boq, sheet, *rest = entry
    message = f"Merged rows: BoQ {boq}, sheet {sheet!r}: " + " ".join(str(x) for x in rest)
    print(message)
    frappe.logger("merged_rows_job", allow_site=True).warning(message)


def _mark_boq(boq, sheets, summary) -> bool:
    """Mark one BoQ's sheets; True when it is finished (nothing left that a rerun could do)."""
    info = frappe.db.get_value("BOQs", boq, ["origin", "source_file_url"], as_dict=True) or {}
    if info.get("origin") == "template" or not info.get("source_file_url"):
        reason = ("skipped: a template-origin BoQ has no client workbook" if info.get("origin") == "template"
                  else "skipped: the BoQ has no stored workbook")
        for s in sheets:
            _log(summary["skipped"], (boq, s.sheet_name, reason))
        return True
    try:
        path = _fetch_boq_file_to_tempfile(info["source_file_url"])
    except Exception as exc:  # noqa: BLE001 -- one unreadable workbook never stops the job
        frappe.db.rollback()
        for s in sheets:
            _log(summary["skipped"], (boq, s.sheet_name, f"skipped: the workbook could not be fetched ({exc})"))
        return False
    wb = None
    try:
        # Not read_only: merged_cells needs the full load. data_only: the cached values, as the parse reads them, so
        # covered_rows frees exactly the rows a parse frees (a formula cell reads its result, not its text).
        wb = openpyxl.load_workbook(path, data_only=True)
        # Every sheet is tried, so a list and not a short-circuiting all().
        return all([_mark_one_sheet(boq, s, wb, summary) for s in sheets])
    except Exception as exc:  # noqa: BLE001 -- a workbook openpyxl cannot open never stops the job
        frappe.db.rollback()
        for s in sheets:
            _log(summary["skipped"], (boq, s.sheet_name, f"skipped: the workbook could not be read ({exc})"))
        return False
    finally:
        if wb is not None:
            wb.close()
        del wb
        os.unlink(path)
        gc.collect()  # let this workbook go before the next one is loaded


def _mark_one_sheet(boq, sheet, wb, summary) -> bool:
    """Mark one sheet and commit it; False when an error stopped it (rolled back, logged), so a rerun tries it."""
    try:
        count = _mark_sheet(boq, sheet, wb, summary)
        frappe.db.commit()
    except Exception as exc:  # noqa: BLE001 -- one unreadable sheet never stops the job
        frappe.db.rollback()
        _log(summary["skipped"], (boq, sheet.sheet_name, f"skipped, tried again on the next run ({exc})"))
        return False
    if count is None:
        _log(summary["skipped"], (boq, sheet.sheet_name, "skipped: the sheet has no stored column layout"))
    elif count:
        summary["marked"].append((boq, sheet.sheet_name, count))
        print(f"Merged rows: BoQ {boq}, sheet {sheet.sheet_name!r}: {count} row(s) marked")
    return True


def _already_marked(sheet_doc) -> bool:
    nodes = frappe.get_all(_NODE, filters={"sheet": sheet_doc, "is_current": 1}, pluck="name")
    return bool(merged_into_row_by_node(nodes))


def _figures(node, areas) -> dict:
    """{(area, field): stored value} of a node (area None) and its per-area children."""
    out = {(None, f): node.get(f) for f in NODE_FIGURES}
    for area, child in areas.items():
        out.update({(area, f): child.get(f) for f in NODE_FIGURES})
    return out


def _areas(node_name) -> dict:
    return {a.area_name: a for a in frappe.get_all(
        _NODE_AREA, filters={"parent": node_name, "parenttype": _NODE},
        fields=["name", "area_name", *NODE_FIGURES])}


def _area_json(rr, field) -> dict:
    return _as_json_dict(rr.get(field))


def _area_field(figure: str) -> str:
    """The review row's per-area JSON column that holds a per-area figure."""
    return "qty_by_area" if figure == "qty" else "rate_by_area" if figure.endswith("_rate") else "amount_by_area"


def _review_figures(rr) -> dict:
    """{(area, field): stored value} of a review row, keyed as `_figures` keys a node's: the per-area JSON is read
    the way the commit explodes it into the node's children (a flat rate is a combined rate, a flat amount a
    total)."""
    out = {(None, f): rr.get(col) for f, col in _REVIEW_FIELD.items()}
    for area, qty in _area_json(rr, "qty_by_area").items():
        out[(area, "qty")] = qty
    for area, rate in _area_json(rr, "rate_by_area").items():
        if isinstance(rate, dict):
            out.update({(area, f): v for f, v in rate.items() if f in NODE_FIGURES})
        else:
            out[(area, "combined_rate")] = rate
    for area, amount in _area_json(rr, "amount_by_area").items():
        if isinstance(amount, dict):
            out.update({(area, f): amount[k] for f, k in _AREA_AMOUNT_KEY.items() if k in amount})
        else:
            out[(area, "total_amount")] = amount
    return out


def _zeroed_review_copies(rr, copies) -> dict:
    """The review row's columns with each figure of `copies` set to 0, as `frappe.db.set_value` takes them."""
    updates = {_REVIEW_FIELD[f]: 0 for area, f in copies if area is None}
    per_area = {area_field: _area_json(rr, area_field)
                for area_field in {_area_field(f) for area, f in copies if area is not None}}
    for area, f in copies:
        if area is None:
            continue
        entries = per_area[_area_field(f)]
        if isinstance(entries.get(area), dict):
            entries[area][f if f.endswith("_rate") else _AREA_AMOUNT_KEY[f]] = 0
        else:
            entries[area] = 0
    updates.update({area_field: json.dumps(entries) for area_field, entries in per_area.items()})
    return updates


def _own_columns(ws, row, role_map, covered, merged_cells_of_row) -> set[str]:
    """The figure columns of `row` that hold a value of its own: a non-empty cell, or one a merge that makes no
    merged row covers (the reader gives it its merge's top-left value, from the same row)."""
    own = set()
    for col in role_map:
        if col in covered:
            continue
        if col in merged_cells_of_row or ws.cell(row, column_index_from_string(col)).value not in (None, ""):
            own.add(col)
    return own


def _other_merged_cells(ws, rows) -> dict[int, set[str]]:
    """{row: columns of `rows` inside any merged range but not its top-left}, for `_own_columns`."""
    out: dict[int, set[str]] = {}
    for rng in ws.merged_cells.ranges:
        for r in range(rng.min_row, rng.max_row + 1):
            if r not in rows:
                continue
            for c in range(rng.min_col, rng.max_col + 1):
                if (r, c) != (rng.min_row, rng.min_col):
                    out.setdefault(r, set()).add(get_column_letter(c))
    return out


def _mark_sheet(boq, sheet, wb, summary) -> int | None:
    """Mark one sheet's merged rows and zero their copies; the count marked, or None with no stored layout."""
    committed = _committed_data_sheet(boq, sheet.sheet_name)
    if committed is None:
        return None
    if sheet.sheet_name not in wb.sheetnames:
        raise ValueError("the workbook has no sheet of that name")
    ws = wb[sheet.sheet_name]
    role_map = committed.role_map
    merge_roles = {c: e["role"] for c, e in role_map.items() if (e or {}).get("role") in MERGE_ROLE_ROLES}
    start = first_data_row(committed.header_row, committed.config.get("skip_top_rows_after_header") or [])
    cells = covered_rows(ws.merged_cells.ranges, merge_roles, start, cell_has_figure(ws))
    _unmark(boq, sheet, {r for r, c in cells.items() if c.merged_into}, summary)
    if not cells or _already_marked(sheet.name):
        return 0
    tops = {c.top for c in cells.values()}
    nodes = {
        n.source_row_number: n for n in frappe.get_all(
            _NODE, filters={"sheet": sheet.name, "is_current": 1,
                            "source_row_number": ["in", list(set(cells) | tops)]},
            fields=["name", "source_row_number", *NODE_FIGURES],
        )
    }
    # Review rows a parse since #1774 already marked are left alone: they are that parse's rows (maybe not the
    # committed ones), and their copies are already blank.
    review_marked = frappe.db.exists(_REVIEW_ROW, {"boq": boq, "sheet_name": sheet.sheet_name,
                                                   "merged_into_row": [">", 0]})
    review_rows = {} if review_marked else {
        r.source_row_number: r for r in frappe.get_all(
            _REVIEW_ROW, filters={"boq": boq, "sheet_name": sheet.sheet_name,
                                  "source_row_number": ["in", list(set(cells) | tops)]},
            fields=["name", "source_row_number", *_REVIEW_FIELD.values(),
                    "qty_by_area", "rate_by_area", "amount_by_area"],
        )
    }
    in_merges = _other_merged_cells(ws, set(cells))
    marked = 0
    for excel_row in sorted(cells):
        merged_into, top_row, covered = cells[excel_row]
        candidates = copy_candidates(
            role_map, set(covered), _own_columns(ws, excel_row, role_map, covered, in_merges.get(excel_row, set())))
        _mark_review_row(review_rows.get(excel_row), review_rows.get(top_row), merged_into, candidates)
        node, top = nodes.get(excel_row), nodes.get(top_row)
        if node is None:
            continue  # the row was excluded at commit: no node to mark
        node_areas = _areas(node.name)
        ordered = [k for k in _figures(node, node_areas) if k in candidates]
        top_figures = _figures(top, _areas(top.name)) if top else {}
        copies, kept = split_copies(_figures(node, node_areas), top_figures, ordered)
        # Raw writes: the module docstring says why skipping the BOQ Nodes hooks is correct.
        frappe.db.set_value(_NODE, node.name, {"merged_into_row": merged_into or 0,
                                               **{f: 0 for area, f in copies if area is None}})
        for area, child in node_areas.items():
            zeroed = {f: 0 for a, f in copies if a == area}
            if zeroed:
                frappe.db.set_value(_NODE_AREA, child.name, zeroed)
        for area, f in kept:
            what = f if area is None else f"{f} ({area})"
            _log(summary["kept"], (boq, sheet.sheet_name, excel_row,
                                   f"kept {what}: it differs from its top row's, so a person typed it"))
        if merged_into:
            marked += 1
        elif copies:
            _log(summary["freed"], (boq, sheet.sheet_name, excel_row,
                                    f"not a merged row (its own qty or rate); zeroed the copies of row {top_row}: "
                                    + ", ".join(f if a is None else f"{f} ({a})" for a, f in copies)))
    return marked


def _unmark(boq, sheet, merged_rows: set[int], summary) -> None:
    """Clear the mark of each current node and review row of the sheet that is marked but not in `merged_rows`, and
    log it (owner decision Q1). Raw writes of `merged_into_row` alone: no BOQ Nodes hook reads it (the module
    docstring), and a BoQ Review Row has no doc_events."""
    for doctype, filters, label in (
        (_NODE, {"sheet": sheet.name, "is_current": 1}, "node"),
        (_REVIEW_ROW, {"boq": boq, "sheet_name": sheet.sheet_name}, "review row"),
    ):
        for r in frappe.get_all(doctype, filters={**filters, "merged_into_row": [">", 0]},
                                fields=["name", "source_row_number", "merged_into_row"]):
            if r.source_row_number in merged_rows:
                continue
            frappe.db.set_value(doctype, r.name, "merged_into_row", 0, update_modified=False)
            _log(summary["unmarked"], (boq, sheet.sheet_name, r.source_row_number,
                                       f"{label} unmarked (was under row {r.merged_into_row}): the client's merges "
                                       "make it no merged row now; figures zeroed earlier stay 0"))


def _mark_review_row(rr, top, merged_into, candidates) -> None:
    """Mark a merged row's review row (a freed row's, merged_into None, stays unmarked) and zero its copies, under
    the node's rules: a re-commit and "Set as master template" read the mark and the figures from the review row,
    not the node. Raw write: a BoQ Review Row has no doc_events, and a typed value it keeps is logged once, by the
    node."""
    if rr is None:
        return
    figures = _review_figures(rr)
    copies, _kept = split_copies(figures, _review_figures(top) if top else {},
                                 [k for k in figures if k in candidates])
    frappe.db.set_value(_REVIEW_ROW, rr.name,
                        {"merged_into_row": merged_into or 0, **_zeroed_review_copies(rr, copies)},
                        update_modified=False)
