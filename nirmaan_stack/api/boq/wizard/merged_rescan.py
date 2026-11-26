"""Re-scan merges (spec #1773, ticket #1778): find the merged rows of a sheet committed before #1774.

A BoQ committed before #1774 never had its merged rows marked: each one carries the Qty, Rate and
Amount the parser copied down from its merge's top row, and any value a user stored on it since.
The re-scan reads the BoQ's stored workbook again, finds the merged rows with the rule parse uses
(`orchestrator.detect_merged_rows`), and works in two calls:

  get_merged_rescan_plan  lists every merged row that is not yet as a fresh commit would leave it,
                          with every current value stored on it. Writes nothing.
  apply_merged_rescan     takes that list back as the user confirmed it, builds it again, and
                          refuses when the two differ (a value changed, was added or removed). Only
                          then, under the single-editor pricing lock, it marks each row, blanks the
                          copied Qty / Rate / Amount on its committed node and supersedes each
                          listed value. One transaction, one commit.

SUPERSEDE, NEVER DELETE. Every value layer keeps history by freeze-and-supersede, and each layer's
CLEAR is its freeze half alone: the current record is frozen (`is_current = 0`) and no new current
is inserted (save_row_remark / save_cell_color / save_cell_dismissal /
save_cell_reconciliation_choice clear exactly so). Rates, BCS costs and categories have no clear
endpoint; their freeze half is the same `set_value(is_current=0)`, and every reader takes "no
current record" as empty (unpriced, uncosted, never classified). So a superseded value stays in
its table as history and is read nowhere.

The comparison is on what the plan returned -- each value's record name, field and value -- never a
timestamp: a value re-saved unchanged gets a new record, so it too refuses.
"""
from __future__ import annotations

import json
import os

import frappe
from frappe.utils import now_datetime

from nirmaan_stack.api.boq.wizard import pricing_lock
from nirmaan_stack.api.boq.wizard.parse_run import _fetch_boq_file_to_tempfile
from nirmaan_stack.api.boq.wizard.pricing import _guard_sheet_not_locked
from nirmaan_stack.api.boq.wizard.pricing_lock import acquire_or_refresh
from nirmaan_stack.api.boq.wizard.revision_carry import _committed_data_sheet
from nirmaan_stack.services.boq_category.persist import (
    is_nonzero_qty,
    is_sheet_classification_frozen,
    merged_into_row_by_node,
)
from nirmaan_stack.services.boq_parser.config import SheetConfig
from nirmaan_stack.services.boq_parser.orchestrator import detect_merged_rows

_NODE = "BOQ Nodes"
_NODE_AREA = "BOQ Node Qty By Area"

# The copied cells a fresh commit leaves blank on a merged row (#1774), with their labels.
_NODE_FIELDS = {
    "qty": "Qty",
    "supply_rate": "Supply rate",
    "install_rate": "Install rate",
    "combined_rate": "Rate",
    "supply_amount": "Supply amount",
    "install_amount": "Install amount",
    "total_amount": "Amount",
}
_MONEY_FIELDS = tuple(f for f in _NODE_FIELDS if f != "qty")

NO_WORKBOOK_TEMPLATE = (
    "This BoQ was built from a template, so it has no client workbook to re-scan for merges."
)
NO_WORKBOOK = "This BoQ has no stored client workbook, so its merges cannot be re-scanned."
NO_LAYOUT = "This sheet has no stored column layout, so its merges cannot be re-scanned."
NOT_COMMITTED = "Sheet '{sheet}' has no committed version to re-scan."
PLAN_CHANGED = (
    "The values on the merged rows changed after the list was made, so nothing was changed. "
    "Re-scan again to see the current list."
)
CLASSIFICATION_FROZEN = (
    "Categories on this sheet are frozen, and the re-scan would clear the categories on merged "
    "rows. Unfreeze classification first, then re-scan."
)


# ── reading ──────────────────────────────────────────────────────────────────────────────
def _current_sheet(boq_name, sheet_name) -> dict:
    sheet = frappe.db.get_value(
        "BoQ Sheet", {"boq": boq_name, "sheet_name": sheet_name, "is_current": 1},
        ["name", "commit_version"], as_dict=True,
    )
    if not sheet:
        frappe.throw(NOT_COMMITTED.format(sheet=sheet_name), title="Not committed")
    return sheet


def _workbook_merged_rows(boq_name, sheet_name) -> dict[int, int]:
    """{Excel row: top row} read from the BoQ's stored workbook by the parse rule."""
    boq = frappe.db.get_value("BOQs", boq_name, ["origin", "source_file_url"], as_dict=True)
    if not boq:
        frappe.throw(f"BOQs '{boq_name}' not found.", title="Not found")
    if not boq.source_file_url:
        frappe.throw(NO_WORKBOOK_TEMPLATE if boq.origin == "template" else NO_WORKBOOK,
                     title="No workbook")
    committed = _committed_data_sheet(boq_name, sheet_name)
    if committed is None:
        frappe.throw(NO_LAYOUT, title="No column layout")
    sheet_config = SheetConfig.model_validate({**committed.config, "sheet_name": sheet_name})
    path = _fetch_boq_file_to_tempfile(boq.source_file_url)
    try:
        return detect_merged_rows(path, sheet_config)
    finally:
        os.unlink(path)


def _value(layer, record, field, label, value) -> dict:
    return {"layer": layer, "record": record, "field": field, "label": label, "value": value}


def _node_values(node, areas) -> list:
    """The cells the old parse copied down onto the row from its top row."""
    out = []
    if is_nonzero_qty(node.qty):
        out.append(_value("node", node.name, "qty", "Copied Qty", node.qty))
    for f in _MONEY_FIELDS:
        if node.get(f):
            out.append(_value("node", node.name, f, f"Copied {_NODE_FIELDS[f]}", node.get(f)))
    for a in areas:
        for f, label in _NODE_FIELDS.items():
            v = a.get(f)
            if (is_nonzero_qty(v) if f == "qty" else v):
                out.append(_value("node_area", a.name, f, f"Copied {label} ({a.area_name})", v))
    return out


def _bcs_costs(c) -> dict:
    return {k: c.get(k) for k in ("supply_rate", "install_rate", "combined_rate") if c.get(k)}


def _effective_category(c) -> str:
    """This one record's category as its own cell shows it: the reviewer's pick, else the machine's."""
    return (c.human_category_id or "").strip() or (c.final_category_id or "").strip()


# THE value layers a merged row can hold, each listed and superseded from this one table:
# layer key -> (doctype, fields read, record -> (field, label, value) when it holds a value, else None).
_LAYERS = {
    "rate": ("BoQ Cell Pricing", ["col_letter", "rate", "is_filled"],
             lambda p: (p.col_letter, f"Rate, column {p.col_letter}", p.rate) if p.is_filled else None),
    "bcs": ("BoQ Row BCS Rate", ["supply_rate", "install_rate", "combined_rate", "is_filled"],
            lambda c: ("rates", "BCS cost", _bcs_costs(c)) if c.is_filled else None),
    "category": ("BoQ Row Category", ["discipline", "human_category_id", "final_category_id"],
                 lambda c: (c.discipline, f"Category ({c.discipline})", _effective_category(c))
                 if _effective_category(c) else None),
    "remark": ("BoQ Cell Remark", ["remark"], lambda r: ("remark", "Remark", r.remark)),
    "color": ("BoQ Cell Color", ["col_letter", "color"],
              lambda c: (c.col_letter, f"Colour, column {c.col_letter}", c.color)),
    "dismissal": ("BoQ Cell Dismissal", ["flag_kind"],
                  lambda d: (d.flag_kind, f"Dismissed flag ({d.flag_kind.replace('_', ' ')})", "dismissed")),
    "choice": ("BoQ Cell Reconciliation Choice", ["col_letter", "choice"],
               lambda c: (c.col_letter, f"Amount choice, column {c.col_letter}", c.choice)),
}


def _layer_values(boq_name, sheet_name, committed_version, rows) -> dict:
    """{excel_row: [value, ...]} for every current value stored on `rows`, layer by layer."""
    base = {"boq": boq_name, "sheet_name": sheet_name, "committed_version": committed_version,
            "excel_row": ["in", list(rows)], "is_current": 1}
    out: dict[int, list] = {r: [] for r in rows}
    for layer, (doctype, fields, holds) in _LAYERS.items():
        for rec in frappe.get_all(doctype, filters=base, fields=["name", "excel_row", *fields],
                                  order_by="name asc"):
            held = holds(rec)
            if held:
                out[rec.excel_row].append(_value(layer, rec.name, *held))
    return out


def _build_plan(boq_name, sheet_name) -> dict:
    sheet = _current_sheet(boq_name, sheet_name)
    committed_version = sheet.commit_version
    merged = _workbook_merged_rows(boq_name, sheet_name)
    nodes = {
        n.source_row_number: n for n in frappe.get_all(
            _NODE,
            filters={"boq": boq_name, "sheet": sheet.name, "is_current": 1,
                     "source_row_number": ["in", list(merged) or [0]]},
            fields=["name", "source_row_number", "description", "node_type", "qty", *_MONEY_FIELDS],
        )
    }
    marked = merged_into_row_by_node(n.name for n in nodes.values())
    areas: dict[str, list] = {}
    for a in frappe.get_all(_NODE_AREA, filters={"parent": ["in", [n.name for n in nodes.values()] or [""]],
                                                 "parenttype": _NODE},
                            fields=["name", "parent", "area_name", *_NODE_FIELDS], order_by="idx asc"):
        areas.setdefault(a.parent, []).append(a)
    layers = _layer_values(boq_name, sheet_name, committed_version, list(nodes))

    rows = []
    for excel_row in sorted(nodes):
        node, top = nodes[excel_row], merged[excel_row]
        values = _node_values(node, areas.get(node.name, [])) + layers[excel_row]
        needs_mark = marked.get(node.name) != top
        if needs_mark or values:
            rows.append({"excel_row": excel_row, "merged_into_row": top, "node": node.name,
                         "node_type": node.node_type, "description": node.description,
                         "needs_mark": needs_mark, "values": values})
    return {"boq_name": boq_name, "sheet_name": sheet_name, "committed_version": committed_version,
            "rows": rows, "row_count": len(rows),
            "value_count": sum(len(r["values"]) for r in rows)}


@frappe.whitelist()
def get_merged_rescan_plan(boq_name: str = None, sheet_name: str = None) -> dict:
    """The re-scan's list for the current committed version of one sheet. Writes nothing.

    Returns {boq_name, sheet_name, committed_version, row_count, value_count, rows: [{excel_row,
    merged_into_row (the top row), node, node_type, description, needs_mark, values: [{layer,
    record, field, label, value}]}]}. A row is listed when it is not yet marked or still holds a
    value; an empty list means the sheet is already as a fresh commit would leave it.
    URL: /api/method/nirmaan_stack.api.boq.wizard.merged_rescan.get_merged_rescan_plan"""
    _require(boq_name, "boq_name")
    _require(sheet_name, "sheet_name")
    return _build_plan(boq_name, sheet_name)


# ── writing ──────────────────────────────────────────────────────────────────────────────
def _require(value, field):
    if value is None or value == "":
        frappe.throw(f"{field} is required.", title=f"Missing field: {field}")


def _same_number_type(value):
    """Every number as a float: the browser has one number type, so the list it sends back writes
    a stored 1.0 as 1, and the comparison must still see the same value."""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, dict):
        return {k: _same_number_type(v) for k, v in value.items()}
    return value


def _fingerprint(rows) -> list:
    """What the user confirmed, in a form two plans can be compared by."""
    return sorted(
        (int(r["excel_row"]), int(r["merged_into_row"]), bool(r["needs_mark"]),
         tuple(sorted(json.dumps([v["layer"], v["record"], v["field"], _same_number_type(v["value"])],
                                 sort_keys=True)
                      for v in r["values"])))
        for r in rows
    )


def _blank_node(row) -> None:
    """Mark the node and blank its copied cells as a fresh commit of the row leaves them: 0, which
    is how Frappe stores an empty Float or Currency (the columns are NOT NULL) and what every
    reader takes as no value (`is_nonzero_qty`, the priced and qty-bearing tests).

    RAW WRITE (CODING_STANDARDS § Writing raw SQL): `set_value` skips the BOQ Nodes doc_events,
    and skipping them is correct here. `validate` re-checks the tree (type, parent, level) and the
    Line Item's qty, none of which this changes (0 is a set qty, as commit writes for an item
    with none). `before_save` re-derives `path` from the parent, which is unchanged. `on_update` writes the edit audit of a reviewer's
    change; these values were never entered by anyone -- they are the parser's copies of the top
    row's cells, which the top row keeps and the workbook still holds. The committed tier is
    capture-only (no amount or parent-rate is derived from these fields), so nothing else needs a
    recompute. The child table has no doc_events."""
    blank = {f: 0 for f in _NODE_FIELDS}
    blank["merged_into_row"] = row["merged_into_row"]
    frappe.db.set_value(_NODE, row["node"], blank)
    for v in row["values"]:
        if v["layer"] == "node_area":
            frappe.db.set_value(_NODE_AREA, v["record"], v["field"], 0)


@frappe.whitelist(methods=["POST"])
def apply_merged_rescan(boq_name: str = None, sheet_name: str = None, committed_version=None,
                        rows=None) -> dict:
    """Mark the merged rows the user confirmed and supersede every value listed on them.

    `rows` is the plan's `rows` exactly as get_merged_rescan_plan returned them and the user
    confirmed them. Order: the deliberate sheet lock, then the single-editor pricing lock, and only
    then the plan is built again INSIDE the lock (CODING_STANDARDS § Status transitions: a check
    made before the lock lets a save that lands in between go unseen). When it differs from `rows`
    in any row, record, field or value -- or the sheet was committed again -- the write is refused;
    so is a write that would clear a category on a classification-frozen sheet. Every refusal
    rolls back first, the lock row included, so it mutates nothing. Then the writes, ONE commit,
    and the lock broadcast every pricing write makes.

    An empty `rows` (a second run with nothing listed) takes no lock: it only confirms the plan is
    still empty.

    Returns {ok, rows_marked, values_superseded}.
    URL: /api/method/nirmaan_stack.api.boq.wizard.merged_rescan.apply_merged_rescan"""
    _require(boq_name, "boq_name")
    _require(sheet_name, "sheet_name")
    _require(committed_version, "committed_version")
    confirmed = json.loads(rows) if isinstance(rows, str) else (rows or [])
    committed_version = int(committed_version)

    def refuse(message, title):
        frappe.db.rollback()
        frappe.throw(message, title=title)

    if not confirmed:
        plan = _build_plan(boq_name, sheet_name)
        if plan["rows"] or plan["committed_version"] != committed_version:
            refuse(PLAN_CHANGED, "Values changed")
        return {"ok": True, "rows_marked": 0, "values_superseded": 0}

    _guard_sheet_not_locked(boq_name, sheet_name, committed_version)
    user = frappe.session.user
    action = acquire_or_refresh(boq_name, sheet_name, committed_version, user, now_datetime())

    plan = _build_plan(boq_name, sheet_name)
    if plan["committed_version"] != committed_version or _fingerprint(plan["rows"]) != _fingerprint(confirmed):
        refuse(PLAN_CHANGED, "Values changed")
    if any(v["layer"] == "category" for r in plan["rows"] for v in r["values"]) and \
            is_sheet_classification_frozen(boq_name, sheet_name, committed_version):
        refuse(CLASSIFICATION_FROZEN, "Classification frozen")

    superseded = 0
    for row in plan["rows"]:
        _blank_node(row)
        for v in row["values"]:
            if v["layer"] in _LAYERS:
                # The layer's own freeze half (see the module docstring): history kept, read nowhere.
                # A raw write, and correct: none of the seven layer doctypes has doc_events, and
                # `is_current` is the field every one of their readers selects on, derived from nothing.
                frappe.db.set_value(_LAYERS[v["layer"]][0], v["record"], "is_current", 0)
            superseded += 1
    frappe.db.commit()
    if action in ("acquired", "took_over"):
        pricing_lock.broadcast_lock_changed(boq_name, sheet_name, committed_version, action, user)
    return {"ok": True, "rows_marked": sum(1 for r in plan["rows"] if r["needs_mark"]),
            "values_superseded": superseded}
