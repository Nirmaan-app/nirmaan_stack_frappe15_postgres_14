# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""BoQ pricing layer -- per-cell rate persist + read (Phase 5 Slice 1b).

The pricing layer (doctype "BoQ Cell Pricing") sits ON TOP of the committed tier
and stores the RATE a user fills into a specific committed Excel cell WITHOUT
mutating the committed tier (BOQ Nodes / grid / BoQ Sheet stay capture-only).

A priced cell is identified by its DURABLE Excel address + the committed version it
prices: (boq, sheet_name [VERBATIM #152], excel_row, col_letter, committed_version).
Within a committed version, pricing has its OWN freeze-and-supersede lifecycle
(pricing_version / is_current / priced_at), mirroring the committed tier's pattern
(commit_pipeline._next_commit_version / _current_names): exactly ONE current pricing
record per (boq, sheet_name, excel_row, col_letter, committed_version).

This module is the minimal WRITE (save one rate to a cell) + READ (current pricing for
a (boq, sheet, committed_version)) path. The overlay-onto-get_committed_rows read, the
finalize-pricing endpoints, copy-forward, and the editor UI are LATER slices.

Public API:
  save_cell_price(...)          -> dict   [whitelisted POST]
  get_sheet_pricing(...)        -> dict   [whitelisted, GET-capable]
  get_priced_rows(...)          -> dict   [whitelisted, GET-capable]  -- the overlay read
  get_committed_sheet_grid(...) -> dict   [whitelisted, GET-capable]  -- the faithful grid
"""
from __future__ import annotations

import json
from typing import NamedTuple

import frappe
from frappe.utils import now_datetime

from nirmaan_stack.api.boq.wizard.review_screen import (
    get_committed_rows,
    get_committed_rows_at_version,
    _build_column_descriptors,
)
from nirmaan_stack.api.boq.wizard import pricing_lock
from nirmaan_stack.api.boq.wizard.pricing_lock import acquire_or_refresh, read_lock_info
# WBC S2 (ADR-0014 Amendment F): the within-BoQ copy-forward adopts the SHARED committed-tier row
# match + the SHARED layer-carry engine, so the two carry seams cannot drift. Safe at module level in
# THIS direction only -- committed_carry imports no api module that reaches back here, whereas
# cross_boq_carry imports `pricing`, so `pricing` must never import `cross_boq_carry`.
from nirmaan_stack.api.boq.wizard import committed_carry
# Slice G1: the committed-node qty-bearing test was relocated DOWN to the service layer
# (persist.node_is_qty_bearing) so it is defined ONCE and the coming category-count refinement
# can reach it without a service->api import. api -> service is the legal direction.
# Slice G2a: get_priced_rows ADDITIVELY surfaces the rate-editable blank-category count from the
# service-layer counter (population="rate_editable"). No gate ships here -- that is G2b.
from nirmaan_stack.services.boq_category.persist import (
    blank_category_eligible_rows,
    node_is_qty_bearing,
    node_merged_into_row,
)
from nirmaan_stack.services.boq_revision.normalize import normalize_n2
from nirmaan_stack.services.role_profiles import is_admin_profile, is_developer_profile

_PRICING = "BoQ Cell Pricing"
_BOQ_SHEET = "BoQ Sheet"
_NODE = "BOQ Nodes"
_GRID = "BoQ Committed Sheet Grid"
_GRID_ROW = "BoQ Committed Sheet Grid Row"

# ── Deliberate per-sheet read-only lock (the pricing twin of the review-screen freeze) ──
# A USER-CONTROLLED, PERSISTED, CROSS-USER lock living on the committed BoQ Sheet tier
# (is_locked / locked_by / locked_at). DISTINCT from the transient single-editor concurrency
# lock (BoQ Sheet Pricing Lock / BOQ_PRICING_LOCKED) and from the inert per-cell is_finalized.
# Enforced server-side by _guard_sheet_not_locked in EVERY save_* endpoint (so a direct API
# call can't write a locked sheet -- a frontend-only gate would be bypassable). Mirrors
# review_screen._guard_sheet_not_frozen exactly in shape. Re-commit INVALIDATES the lock:
# _write_committed_boq_sheet inserts a FRESH BoQ Sheet row (is_locked defaults 0), so a new
# commit_version starts unlocked -- the lock never carries forward (no pipeline change needed).
_LOCKED_WRITE_MESSAGE = (
    "This sheet is locked and is read-only. Unlock it to make changes."
)

# ── Amount-formula layer (Formula Builder F1) ────────────────────────────────────
# A per-COLUMN, per-committed-version USER-DECLARED amount FORMULA -- ADDITIVE, sits on
# top of the committed tier like BoQ Cell Pricing (never mutates it). F1 STORES + SERVES;
# it does NOT evaluate (the evaluator is F2, the grid display F4).
_FORMULA = "BoQ Cell Amount Formula"

# The AMOUNT value_fields a formula may TARGET (the amount-target gate -- a rate/qty target
# is rejected). amount_by_area = per-area; the three scalars = singleton amount columns.
# These mirror _SINGLETON_ROLE_TO_FIELD's amount entries + the per-area amount branch in
# review_screen._build_column_descriptors (the single source of the descriptor classes).
_AMOUNT_VALUE_FIELDS = frozenset(
    {"amount_by_area", "amount_total", "amount_supply", "amount_install"}
)

# ── BCS-S9: the BCS Total Amount column as a formula TARGET ──────────────────────
# BCS Total Amount is a SCREEN-ONLY column of the internal cost block -- it has no committed
# column and no col_letter, exactly like the BCS cost boxes. It is nonetheless a legitimate
# formula target: until S9 its rule (quantity x the summed cost boxes) was hardcoded in two
# separate frontend call sites, so nobody could see it and nobody could change it per sheet.
_BCS_TOTAL_TARGET = "bcs_total"

# The operand vocabulary a BCS formula may reference. These do NOT resolve through
# column_role_map -- `bcs_supply`/`bcs_install`/`bcs_combined` come from the row's stored
# `BoQ Row BCS Rate`, and `bcs_qty` is the sheet's CONFIRMED BCS quantity source. That is
# precisely why they can never be turned into a spreadsheet cell reference.
# The sheet's own QUANTITY columns. Admitted into the BCS targets at BCS-S12: with the BCS
# dialog's Quantity picker gone, "Total Quantity" is no longer a confirmed abstraction -- the
# formula names the sheet's real qty column, exactly as the amount side names real amount
# columns. `bcs_qty` is RETAINED for formulas stored before S12, which still resolve through the
# old confirmation.
_QTY_VALUE_FIELDS = frozenset({"qty_total", "qty_by_area"})

# ⚠️ TWO SETS, AND CONFLATING THEM IS A PRODUCTION-BREAKING BUG -- it shipped once, at S12, and
# only the backend suite caught it.
#
# `_BCS_ONLY_OPERAND_FIELDS` is what an AMOUNT target may never name: the internal cost figures.
# `_BCS_OPERAND_FIELDS` is what a BCS target MAY name, which is those PLUS the sheet's ordinary
# quantity columns.
#
# S12 folded the qty fields into the single set that both rules read. The leak rule then refused
# `qty_total` on an amount target as though it were internal cost -- so the CANONICAL amount
# formula, `Total Quantity x Rate`, became unsaveable on every sheet, with a message about BCS
# cost that had nothing to do with what the user had built. The two rules point in opposite
# directions and must therefore read different sets.
_BCS_ONLY_OPERAND_FIELDS = frozenset({"bcs_supply", "bcs_install", "bcs_combined", "bcs_qty"})
_BCS_OPERAND_FIELDS = frozenset(_BCS_ONLY_OPERAND_FIELDS | _QTY_VALUE_FIELDS)

# ⚠️ THE EXPORT-LEAK BOUNDARY, AND WHAT S9 CHANGED ABOUT IT (read before touching either set).
#
# The owner-locked rule is that BCS cost, every BCS-derived total, and the margin must NEVER
# reach a client-facing workbook. Before S9 that held BY CONSTRUCTION: BCS lived in its own
# doctype, so the formula layer had no way to name a cost. S9 gives the shared formula
# vocabulary BCS operands, so construction no longer does the work on its own and TWO
# DIRECTIONAL RULES do it instead (_validate_formula_operands):
#
#   a bcs_total target may use ONLY _BCS_OPERAND_FIELDS  -- it cannot reach into sheet data;
#   an amount  target may use NONE of them               -- cost cannot reach a client column.
#
# The SECOND is the one that matters for the leak, and it is not theoretical: an amount
# column's computed VALUE is what export_priced_workbook writes, so a cost operand inside a
# client amount formula would leak the cost as a NUMBER -- invisible to any audit of the
# export's field list, which is the audit the old by-construction argument relied on.
# Both directions are pinned by their own tests. Do not relax either "for symmetry".
#
# BCS-S10 adds a THIRD rule for the new `boq_total` target below.
#
# ── BCS-S10: the % Margin DENOMINATOR as a formula target ────────────────────────
# "BOQ Total" in the owner's vocabulary -- the amount charged to the client on a row, summed
# from the sheet's Amount columns. Screen-only like bcs_total (no committed column of its own).
#
# ⚠️ ONLY THE DENOMINATOR IS EDITABLE. THE MARGIN'S SHAPE IS NOT, AND MUST NOT BECOME SO.
# `% Margin = (1 - cost/amount) x 100` stays in code (frontend `bcsMarginPercent`), because that
# function carries three guards a hand-written formula would walk straight past: a ZERO
# denominator, a NON-FINITE result, and above all a NEGATIVE denominator -- which flips the
# inequality, so an amount of -100 against a cost of 50 computes as +150%. That is a loss
# displayed as a profit: confidently wrong, which the frontend docs call the one failure mode
# worse than a blank. Making the shape editable hands that failure back to the user with nothing
# guarding it. DO NOT add a `bcs_margin` target.
_BOQ_TOTAL_TARGET = "boq_total"

# BCS-S11: the % Margin NUMERATOR -- the cost side of the ratio. Defaults to the BCS Total
# Amount column, but a sheet may instead measure against the raw cost boxes.
_MARGIN_COST_TARGET = "bcs_margin_cost"

# The numerator may also name `bcs_total` -- the COMPUTED BCS Total column, which is itself a
# formula target. That is deliberate and is why it is an operand as well as a target: choosing
# "BCS Total" must mean "whatever that column currently computes", not a frozen copy of the rule
# it had when the margin was configured.
_MARGIN_COST_OPERAND_FIELDS = frozenset(_BCS_OPERAND_FIELDS | {_BCS_TOTAL_TARGET})

# What a boq_total formula may name: the sheet's AMOUNT columns, and NOTHING from BCS. It is a
# CLIENT-FACING figure (what we charge), so admitting a cost operand here would put cost inside
# the margin's denominator -- silently wrong, and on the wrong side of the internal/client line.
_BOQ_OPERAND_FIELDS = frozenset(_AMOUNT_VALUE_FIELDS)

# The SCREEN-ONLY targets: no committed column, no col_letter, never written to a workbook.
# ONE answer to that question, so the operand rules and the save-path branch cannot disagree.
_BCS_TARGET_FIELDS = frozenset({_BCS_TOTAL_TARGET, _BOQ_TOTAL_TARGET, _MARGIN_COST_TARGET})

# Per-target operand whitelist. A target listed here may use ONLY its own set; every other
# (amount) target may use none of the BCS ones. See _validate_formula_operands.
_TARGET_OPERAND_WHITELIST = {
    _BCS_TOTAL_TARGET: _BCS_OPERAND_FIELDS,
    _BOQ_TOTAL_TARGET: _BOQ_OPERAND_FIELDS,
    _MARGIN_COST_TARGET: _MARGIN_COST_OPERAND_FIELDS,
}

# The fields read back for a current formula record (the read + the merge share this).
_FORMULA_READ_FIELDS = [
    "name", "boq", "sheet_name", "committed_version",
    "target_value_field", "target_value_key", "target_rate_subkey",
    "target_col", "description", "formula",
    "formula_version", "is_current", "defined_at", "is_finalized",
]

# Structural-validation guard: the token tree must not nest pathologically deep (F1 does a
# STRUCTURAL check only -- F2 owns evaluation + the cycle guard).
_FORMULA_MAX_DEPTH = 50

# The operator vocabulary a stored token tree may use. "-" and "/" joined at F5; the frontend
# builder (formulaTokens.OpToken) and the evaluator (amountFormula) carry the same four. This
# is a STRUCTURAL whitelist only -- see _validate_formula_structure for why a zero divisor is
# not this module's business, and for what the two new operators cost in operand ordering.
_FORMULA_OPS = frozenset({"+", "-", "*", "/"})

# A rate cell is the ONLY cell a price overlays onto. A column_descriptor identifies a
# rate cell by its value_field: per-area rates nest under "rate_by_area"; scalar rates use
# one of these singleton fields. Amount / qty descriptors use other value_fields and are
# NEVER stamped (a saved price must never land on an amount or qty cell).
_PER_AREA_RATE_FIELD = "rate_by_area"
_SCALAR_RATE_FIELDS = frozenset({"rate_supply", "rate_install", "rate_combined"})

# PRICEABILITY axis (Slice 3e): a rate may be saved only on a committed row whose node_type
# is one of these (verbatim). Every other type ("Other" -- note/spacer/subtotal/header_repeat)
# is non-priceable and is rejected by save_cell_price UNLESS the per-sheet override is asserted.
_PRICEABLE_NODE_TYPES = frozenset({"Preamble", "Line Item"})

# Pricing identity = the durable Excel address + the committed version it prices.
_IDENTITY_FIELDS = ("boq", "sheet_name", "excel_row", "col_letter", "committed_version")

# ── Annotation layers (Slice 4a) -- per-ROW remark + per-CELL color ───────────────
# Two ADDITIVE doctypes that sit ON TOP of the committed tier exactly like BoQ Cell
# Pricing (anchored to the durable Excel address + committed version, own freeze-and-
# supersede triple) -- but they carry NO rate/priceability/lock-identity semantics, so
# they are separate doctypes (NOT folded onto BoQ Cell Pricing). The committed tier is
# NEVER mutated. DATA SHEETS ONLY -- general-specs (grid-only) sheets are read-only and
# get no annotation (get_committed_sheet_grid / SheetDataGrid are untouched).
_REMARK = "BoQ Cell Remark"
_COLOR = "BoQ Cell Color"

# Per-row remark cap -- mirrors review_screen._REMARK_MAX_LEN (the review-screen remark).
_REMARK_MAX_LEN = 250

# Category-gate override reason cap (Slice G2b) -- its own constant, mirroring _REMARK_MAX_LEN.
_CATEGORY_OVERRIDE_REASON_MAX_LEN = 250

# The 8 color tokens (stable strings, NOT hex -- the frontend maps token -> swatch).
# MUST stay in sync with the Select options in boq_cell_color.json.
_COLOR_TOKENS = frozenset({"red", "orange", "yellow", "green", "blue", "purple", "pink", "grey"})

# ── Acknowledge layer (Slice 4b-ACKNOWLEDGE) -- per-ROW review-flag/remark DISMISSAL ──
# A "reviewed / looks OK" acknowledgment that HIDES a review-strip entry (a computed flag or
# a remark) from the active view WITHOUT changing the underlying condition. ADDITIVE, sits on
# top of the committed tier like every other overlay (own freeze-and-supersede triple); the
# committed tier is NEVER mutated. DATA SHEETS ONLY (grid-only general-specs sheets are
# read-only and never reach the strip).
_DISMISSAL = "BoQ Cell Dismissal"

# The five dismissable entry kinds -- the four computed ReviewFlagKind tokens PLUS "remark"
# (one store, one discriminator). MUST stay in sync with the Select options in
# boq_cell_dismissal.json AND the frontend ReviewEntry["kind"] union.
_DISMISSAL_KINDS = frozenset({"needs_rate", "qty_anomaly", "broken", "not_yet", "remark"})

# The COMPUTED flag kinds a successful rate write RE-ARMS (freezes). "remark" is EXCLUDED --
# a remark dismissal is annotation on its own track and SURVIVES a rate edit (D3).
_DISMISSAL_REARM_KINDS = frozenset({"needs_rate", "qty_anomaly", "broken", "not_yet"})

# ── Reconciliation-choice layer (Cluster B) -- per-CELL formula-vs-document CHOICE ──
# When a committed (document) amount and the formula-computed amount DIVERGE for the same
# amount cell, the user CHOOSES per cell which value wins. Stored stickily per committed
# version. ADDITIVE, sits on top of the committed tier like every other overlay (own freeze-
# and-supersede triple); the committed tier is NEVER mutated. PER-CELL (carries col_letter,
# unlike the per-ROW dismissal). "Unset" = the ABSENCE of a current record -> the DOCUMENT
# value wins by default (the locked design D1). DATA SHEETS ONLY (grid-only general-specs
# sheets are read-only and never reach the grid).
_CHOICE = "BoQ Cell Reconciliation Choice"

# The two stored choice tokens. MUST stay in sync with the Select options in
# boq_cell_reconciliation_choice.json AND the frontend ReconChoice union. "Unset" is NOT a
# token (it is the absence of a current record); a falsy `choice` clears (freeze-only).
_CHOICE_TOKENS = frozenset({"keep_document", "take_formula"})

# The area-bound value_fields whose wildcard leaf ref (value_key None) binds to the amount
# column's area during the surgical re-arm dependency walk (mirrors the frontend
# amountFormula.bindRef / AREA_BOUND_VALUE_FIELDS -- kept in sync, not imported).
_AREA_BOUND_VALUE_FIELDS = frozenset({"qty_by_area", "rate_by_area", "amount_by_area"})


def _parse_json_field(value, default):
    """Return a stored JSON field's value as a Python object. The committed BoQ Sheet JSON
    columns are written via json.dumps (so a raw read returns a str) but some read paths
    (get_value as_dict) hand back an already-parsed dict/list -- handle both. None / "" /
    a parse failure fall back to `default`."""
    if value is None or value == "":
        return default
    if isinstance(value, str):
        try:
            return json.loads(value)
        except (ValueError, TypeError):
            return default
    return value


def _coerce_int(value, field: str) -> int:
    try:
        return int(value)
    except (ValueError, TypeError):
        frappe.throw(f"{field} must be an integer.", title="Invalid field")


def _coerce_bool(value) -> bool:
    """HTTP-safe truthiness: a whitelisted endpoint receives a STRING over HTTP, so the
    real bools True/1 AND the string forms "true"/"1"/"yes"/"on" all read truthy; everything
    else (None, "", "false", "0") is False. Mirrors the force_reparse coercion convention."""
    if isinstance(value, str):
        return value.strip().lower() in {"true", "1", "yes", "on"}
    return bool(value)


def _identity_filters(boq_name, sheet_name, excel_row, col_letter, committed_version) -> dict:
    """The per-cell identity filter (sheet_name + col_letter matched VERBATIM #152)."""
    return {
        "boq": boq_name,
        "sheet_name": sheet_name,
        "excel_row": excel_row,
        "col_letter": col_letter,
        "committed_version": committed_version,
    }


def _current_pricing_names(boq_name, sheet_name, excel_row, col_letter, committed_version) -> list:
    """Names of the is_current=1 pricing record(s) for one cell identity. Mirrors
    commit_pipeline._current_names -- normally returns 0 or 1 name (the invariant)."""
    filters = _identity_filters(boq_name, sheet_name, excel_row, col_letter, committed_version)
    filters["is_current"] = 1
    return frappe.get_all(_PRICING, filters=filters, pluck="name")


def _next_pricing_version(boq_name, sheet_name, excel_row, col_letter, committed_version) -> int:
    """The next pricing version for one cell identity = max prior + 1 (first save = 1).
    Mirrors commit_pipeline._next_commit_version."""
    agg = frappe.get_all(
        _PRICING,
        filters=_identity_filters(boq_name, sheet_name, excel_row, col_letter, committed_version),
        fields=["max(pricing_version) as mv"],
    )
    return ((agg[0].mv if agg else None) or 0) + 1


# _is_nonzero_qty / _node_is_qty_bearing were RELOCATED to the service layer
# (persist.is_nonzero_qty / persist.node_is_qty_bearing, Slice G1) -- imported above and called
# from _node_priceable_without_override below. Behaviour is byte-identical.


def _resolve_committed_cell(boq_name, sheet_name, excel_row, committed_version) -> dict:
    """Resolve + VALIDATE that a committed cell exists at (boq, sheet_name, excel_row) for
    the given committed_version. Returns {"name": <BOQ Nodes name>, "node_type": <str>,
    "qty": <float|None>} -- the node ref to store + its PRICEABILITY axis + its scalar qty
    (all resolved at the SAME get_value, no extra query, for the rate-edit guard's Preamble
    qty-bearing check). Throws if the committed sheet or node at that address/version does not
    exist -- never create a price for a non-existent cell. sheet_name matched VERBATIM (#152)."""
    bqsh = frappe.db.get_value(
        _BOQ_SHEET,
        {"boq": boq_name, "sheet_name": sheet_name, "commit_version": committed_version},
        "name",
    )
    if not bqsh:
        frappe.throw(
            f"No committed sheet '{sheet_name}' at committed_version {committed_version} "
            f"for BoQ '{boq_name}'.",
            title="No committed sheet",
        )
    node = frappe.db.get_value(
        _NODE,
        {
            "boq": boq_name,
            "sheet": bqsh,
            "source_row_number": excel_row,
            "commit_version": committed_version,
        },
        ["name", "node_type", "qty"],
        as_dict=True,
    )
    if not node:
        frappe.throw(
            f"No committed cell (node) at Excel row {excel_row} on sheet '{sheet_name}' "
            f"(committed_version {committed_version}).",
            title="No committed cell",
        )
    return node


# ── Deliberate per-sheet lock: read / guard / toggle ──────────────────────────────
def _current_sheet_name(boq_name, sheet_name, committed_version):
    """The name of the is_current=1 committed BoQ Sheet row for (boq, sheet_name VERBATIM
    #152, committed_version), or None. The lock lives here; the version scoping means a
    re-commit (new commit_version, fresh is_current row) naturally drops the prior lock."""
    return frappe.db.get_value(
        _BOQ_SHEET,
        {
            "boq": boq_name,
            "sheet_name": sheet_name,
            "commit_version": _coerce_int(committed_version, "committed_version"),
            "is_current": 1,
        },
        "name",
    )


def _get_sheet_is_locked(boq_name, sheet_name, committed_version) -> int:
    """1 iff the current committed BoQ Sheet for (boq, sheet_name, version) is deliberately
    locked; 0 when unlocked OR no current row (an uncommitted / re-committed-away version is
    not locked -- pass-through). A pure read."""
    name = _current_sheet_name(boq_name, sheet_name, committed_version)
    if not name:
        return 0
    return 1 if frappe.db.get_value(_BOQ_SHEET, name, "is_locked") else 0


def _guard_sheet_not_locked(boq_name, sheet_name, committed_version) -> None:
    """Block any pricing write to a deliberately-locked sheet. Mirrors
    review_screen._guard_sheet_not_frozen: called in EVERY save_* endpoint AFTER the cell/
    target resolve and BEFORE acquire_or_refresh / any freeze/insert, so a locked sheet
    short-circuits and mutates NOTHING (reject-mutates-nothing). PURELY ADDITIVE: an unlocked
    sheet passes through byte-for-byte. sheet_name VERBATIM (#152)."""
    if _get_sheet_is_locked(boq_name, sheet_name, committed_version):
        frappe.throw(_LOCKED_WRITE_MESSAGE, title="Sheet is locked")


def _get_category_gate_override(boq_name, sheet_name, committed_version) -> int:
    """1 iff the current committed BoQ Sheet for (boq, sheet_name, version) has the admin category
    override set; 0 when unset OR no current row. A pure read. Mirrors _get_sheet_is_locked."""
    name = _current_sheet_name(boq_name, sheet_name, committed_version)
    if not name:
        return 0
    return 1 if frappe.db.get_value(_BOQ_SHEET, name, "category_gate_override") else 0


def _categories_gate_ok(boq_name, sheet_name, committed_version) -> bool:
    """ONE source of truth for the CATEGORY-GATE condition (Slice G2b/G2c; widened G2e). True iff a
    rate write is permitted past the gate: the admin override is set for this sheet+version, OR no
    ELIGIBLE row (the MASTER SET -- node_type in {Line Item, Preamble}; PRICEABILITY is NO LONGER
    part of the gate, so a qty-less Preamble IS in the set) has a blank RESOLVED category. Blank =
    the category cell the user sees is EMPTY -- classified-and-blank OR never-classified, path to
    empty irrelevant (owner ruling 2026-07-25 "empty is empty"; ONE definition, no special cases).

    Short-circuits when the override is set (no blank query then). Otherwise reuses the counter with
    the DEFAULT population='eligible' -- the SAME function + population get_freeze_summary counts and
    get_priced_rows surfaces (eligible_blank_category_count), so the gate, the freeze count, the
    banner, and every caller can never disagree. sheet_name VERBATIM (#152).

    CALLERS, as of WBC-S10 -- exactly one, `api/boq/rate_master.py`. NEITHER carry path calls it any
    more: Amendment E removed the gate from `cross_boq_carry` (it never mapped False to a
    'categories_incomplete' reason -- that reason code does not exist), and S10 removed it from
    `apply_copy_forward`. The SAVE path does not call it either; it throws via the separate
    _guard_categories_complete, which threads the blank COUNT into its message."""
    if _get_category_gate_override(boq_name, sheet_name, committed_version):
        return True
    return not blank_category_eligible_rows(
        boq_name, sheet_name, committed_version, population="eligible"
    )


def _guard_categories_complete(boq_name, sheet_name, committed_version) -> None:
    """CATEGORY GATE (Slice G2b; widened G2e): reject a rate write while ANY ELIGIBLE row (the MASTER
    SET -- node_type in {Line Item, Preamble}) on the sheet has a blank RESOLVED category, UNLESS the
    admin override is set for this sheet+version. ABSOLUTE against the 'Price any row' priceability
    override (owner ruling) -- placed OUTSIDE that override block, exactly like the mandatory
    amount-formula gate. The throwing shape used by the SAVE path (_resolve_and_guard_cell).

    Slice G3a: threads the BLANK COUNT into the message. The override + eligible-blank checks are the
    SAME as _categories_gate_ok (identical `_get_category_gate_override` + `blank_category_eligible_rows(
    ..., "eligible")`); inlined here ONLY so the length of the blank list is in hand for the message.
    NO carry path delegates to _categories_gate_ok any more -- Amendment E removed the gate from
    `cross_boq_carry` and WBC-S10 removed it from `apply_copy_forward`, leaving this SAVE-path guard
    as the whole of the category gate on rate writes. sheet_name VERBATIM (#152)."""
    if _get_category_gate_override(boq_name, sheet_name, committed_version):
        return
    blanks = blank_category_eligible_rows(
        boq_name, sheet_name, committed_version, population="eligible"
    )
    if blanks:
        frappe.throw(
            "Rate editing is locked on this sheet. Every line item and preamble needs a category, "
            "and {n} still don't have one. Use the Check Category filter to find them. Only an "
            "admin can override this.".format(n=len(blanks)),
            title="Categories incomplete",
        )


@frappe.whitelist(methods=["POST"])
def lock_sheet(boq_name=None, sheet_name=None, committed_version=None):
    """Deliberately LOCK a committed sheet read-only (the pricing twin of
    mark_sheet_parsed_check_done). ANY user may lock -- NO role check (a coordination signal,
    not permission). Resolves the is_current=1 BoQ Sheet row for (boq, sheet_name VERBATIM
    #152, committed_version) and stamps is_locked=1 / locked_by / locked_at via set_value
    (NOT doc.save -- the list-valued area_dimensions JSON throws on a full save), then commits.
    Returns {ok, is_locked, locked_by, locked_at}.
    URL: /api/method/nirmaan_stack.api.boq.wizard.pricing.lock_sheet"""
    return _set_sheet_lock(boq_name, sheet_name, committed_version, True)


@frappe.whitelist(methods=["POST"])
def unlock_sheet(boq_name=None, sheet_name=None, committed_version=None):
    """Deliberately UNLOCK a committed sheet (the inverse of lock_sheet; mirrors
    unmark_sheet_parsed_check_done). ANY user may unlock. Clears is_locked / locked_by /
    locked_at on the is_current=1 BoQ Sheet row. Returns {ok, is_locked: 0, locked_by: None,
    locked_at: None}.
    URL: /api/method/nirmaan_stack.api.boq.wizard.pricing.unlock_sheet"""
    return _set_sheet_lock(boq_name, sheet_name, committed_version, False)


def _set_sheet_lock(boq_name, sheet_name, committed_version, locked: bool) -> dict:
    """Shared lock/unlock write. set_value (update_modified=False) + an explicit commit,
    mirroring the mark/unmark + last_exported_at idioms. sheet_name VERBATIM (#152)."""
    if not boq_name:
        frappe.throw("boq_name is required.", title="Missing field: boq_name")
    if not sheet_name:
        frappe.throw("sheet_name is required.", title="Missing field: sheet_name")
    if committed_version is None or committed_version == "":
        frappe.throw("committed_version is required.", title="Missing field: committed_version")
    if not frappe.db.exists("BOQs", boq_name):
        frappe.throw(f"BOQs '{boq_name}' not found.", title="Not found")
    name = _current_sheet_name(boq_name, sheet_name, committed_version)
    if not name:
        frappe.throw(
            f"No current committed sheet '{sheet_name}' at version {committed_version}.",
            title="Not found",
        )
    locked_by = frappe.session.user if locked else None
    locked_at = now_datetime() if locked else None
    frappe.db.set_value(
        _BOQ_SHEET,
        name,
        {"is_locked": 1 if locked else 0, "locked_by": locked_by, "locked_at": locked_at},
        update_modified=False,
    )
    frappe.db.commit()
    return {
        "ok": True,
        "is_locked": 1 if locked else 0,
        "locked_by": locked_by,
        "locked_at": locked_at,
    }


# ── Category-gate admin override (Slice G2b) ──────────────────────────────────────
# The ONLY escape from the rate-editable category gate (_guard_categories_complete): an
# ADMIN-ONLY, PERSISTED, per-sheet-per-committed-version flag on the BoQ Sheet. Set/cleared via
# frappe.db.set_value (NOT doc.save -- the list-valued area_dimensions JSON throws on a full save)
# + an explicit commit, mirroring _set_sheet_lock. Admin = the EXISTING _is_nirmaan_admin (reused,
# not re-minted -- it matches the frontend's role source by construction). TEMPORARY BY DESIGN:
# remove once classification engines cover all disciplines.
@frappe.whitelist(methods=["POST"])
def set_category_override(boq_name=None, sheet_name=None, committed_version=None, reason=None):
    """ADMIN-ONLY: set the per-sheet category-gate override (unlocks rate editing despite blank
    categories). Records who + when + an OPTIONAL short reason (capped, NULL when absent). A
    non-admin is rejected with PermissionError. sheet_name VERBATIM (#152).
    Returns {ok, category_gate_override, category_override_by, category_override_at,
    category_override_reason}.
    URL: /api/method/nirmaan_stack.api.boq.wizard.pricing.set_category_override"""
    if not boq_name:
        frappe.throw("boq_name is required.", title="Missing field: boq_name")
    if not sheet_name:
        frappe.throw("sheet_name is required.", title="Missing field: sheet_name")
    if committed_version is None or committed_version == "":
        frappe.throw("committed_version is required.", title="Missing field: committed_version")
    if not frappe.db.exists("BOQs", boq_name):
        frappe.throw(f"BOQs '{boq_name}' not found.", title="Not found")
    user = frappe.session.user
    if not _is_nirmaan_admin(user):
        frappe.throw(
            "Only an admin may override the category gate.",
            frappe.PermissionError,
            title="Not permitted",
        )
    if reason is not None and len(reason) > _CATEGORY_OVERRIDE_REASON_MAX_LEN:
        frappe.throw(
            f"Reason is too long ({len(reason)} chars). Maximum is "
            f"{_CATEGORY_OVERRIDE_REASON_MAX_LEN}.",
            title="Reason too long",
        )
    name = _current_sheet_name(boq_name, sheet_name, committed_version)
    if not name:
        frappe.throw(
            f"No current committed sheet '{sheet_name}' at version {committed_version}.",
            title="Not found",
        )
    reason_val = reason if (reason is not None and reason != "") else None  # NULL when absent/empty
    now = now_datetime()
    frappe.db.set_value(
        _BOQ_SHEET,
        name,
        {
            "category_gate_override": 1,
            "category_override_by": user,
            "category_override_at": now,
            "category_override_reason": reason_val,
        },
        update_modified=False,
    )
    frappe.db.commit()
    return {
        "ok": True,
        "category_gate_override": 1,
        "category_override_by": user,
        "category_override_at": now,
        "category_override_reason": reason_val,
    }


@frappe.whitelist(methods=["POST"])
def clear_category_override(boq_name=None, sheet_name=None, committed_version=None):
    """ADMIN-ONLY: clear the per-sheet category-gate override (re-locks rate editing while blanks
    remain). Clears the flag + by + at + reason. A non-admin is rejected with PermissionError.
    sheet_name VERBATIM (#152). Returns {ok, category_gate_override: 0}.
    URL: /api/method/nirmaan_stack.api.boq.wizard.pricing.clear_category_override"""
    if not boq_name:
        frappe.throw("boq_name is required.", title="Missing field: boq_name")
    if not sheet_name:
        frappe.throw("sheet_name is required.", title="Missing field: sheet_name")
    if committed_version is None or committed_version == "":
        frappe.throw("committed_version is required.", title="Missing field: committed_version")
    if not frappe.db.exists("BOQs", boq_name):
        frappe.throw(f"BOQs '{boq_name}' not found.", title="Not found")
    user = frappe.session.user
    if not _is_nirmaan_admin(user):
        frappe.throw(
            "Only an admin may clear the category gate override.",
            frappe.PermissionError,
            title="Not permitted",
        )
    name = _current_sheet_name(boq_name, sheet_name, committed_version)
    if not name:
        frappe.throw(
            f"No current committed sheet '{sheet_name}' at version {committed_version}.",
            title="Not found",
        )
    _write_category_gate_override_cleared(name)
    frappe.db.commit()
    return {"ok": True, "category_gate_override": 0}


def _write_category_gate_override_cleared(sheet_row_name):
    """The raw 4-field override-cleared write (set_value, update_modified=False, NO commit). The
    SINGLE source of the clear write -- reused by clear_category_override (the admin endpoint) AND
    the re-classify auto-clear (G2d), so the reset shape is defined once, not a third set_value.
    The caller commits."""
    frappe.db.set_value(
        _BOQ_SHEET,
        sheet_row_name,
        {
            "category_gate_override": 0,
            "category_override_by": None,
            "category_override_at": None,
            "category_override_reason": None,
        },
        update_modified=False,
    )


def reset_category_gate_override_on_reclassify(boq_name, sheet_name, committed_version) -> bool:
    """G2d internal helper (NOT whitelisted, NO admin gate -- the re-classify auto-clear is a SYSTEM
    action, and the user who triggered the classify need not be an admin). Clears the category-gate
    override on the sheet's current committed version, reusing the shared write. IDEMPOTENT: returns
    True only when an override was actually present and has now been cleared (set_value + commit);
    returns False (a clean no-op, no write, no commit) when the sheet has no current row or no
    override was set. sheet_name VERBATIM (#152)."""
    name = _current_sheet_name(boq_name, sheet_name, committed_version)
    if not name:
        return False
    if not frappe.db.get_value(_BOQ_SHEET, name, "category_gate_override"):
        return False
    _write_category_gate_override_cleared(name)
    frappe.db.commit()
    return True


# ── Single-editor concurrency lock -- realtime acquire / release (A2 / ADR-0011) ──
# The transient BoQ Sheet Pricing Lock (pricing_lock.py) gains a realtime layer: the
# frontend calls acquire_pricing_lock on FIRST edit-intent (and periodically, ~30s, as a
# heartbeat) and release_pricing_lock on leave (sendBeacon). Each broadcasts
# boq:lock_changed so every open pricing screen flips read-only / free within a socket
# round-trip. The server throw in acquire_or_refresh (BOQ_PRICING_LOCKED) remains the
# durable enforcement (still fired from every save_* endpoint); these endpoints only make
# the lock state propagate LIVE instead of on-load / on-failed-save.

def _is_nirmaan_admin(user: str) -> bool:
    """Administrator, or a user of the Admin or the developer profile (mirrors pr_editing_lock's force-release
    rule). Used ONLY for the admin force-RELEASE path here."""
    if user == "Administrator":
        return True
    profile = frappe.db.get_value("Nirmaan Users", user, "role_profile")
    return is_admin_profile(profile) or is_developer_profile(profile)


def _validate_lock_args(boq_name, sheet_name, committed_version) -> None:
    if not boq_name:
        frappe.throw("boq_name is required.", title="Missing field: boq_name")
    if not sheet_name:
        frappe.throw("sheet_name is required.", title="Missing field: sheet_name")
    if committed_version is None or committed_version == "":
        frappe.throw("committed_version is required.", title="Missing field: committed_version")


@frappe.whitelist(methods=["POST"])
def acquire_pricing_lock(boq_name=None, sheet_name=None, committed_version=None):
    """Acquire (or heartbeat-refresh, or stale-takeover) the single-editor pricing lock for a
    committed (boq, sheet_name VERBATIM #152, committed_version), broadcasting boq:lock_changed
    on a real acquisition/takeover. Called on FIRST edit-intent AND periodically (~30s) as a
    heartbeat. OTHER+FRESH throws BOQ_PRICING_LOCKED (the frontend flips to taken-over).
    Returns {ok, action, lock_info}.
    URL: /api/method/nirmaan_stack.api.boq.wizard.pricing.acquire_pricing_lock"""
    _validate_lock_args(boq_name, sheet_name, committed_version)
    user = frappe.session.user
    now = now_datetime()
    action = acquire_or_refresh(boq_name, sheet_name, committed_version, user, now)
    frappe.db.commit()  # commit BEFORE publish so a re-reading client sees the new state
    if action in ("acquired", "took_over"):
        pricing_lock.broadcast_lock_changed(boq_name, sheet_name, committed_version, action, user)
    return {
        "ok": True,
        "action": action,
        "lock_info": read_lock_info(boq_name, sheet_name, committed_version, user, now),
    }


@frappe.whitelist(methods=["POST"])
def release_pricing_lock(boq_name=None, sheet_name=None, committed_version=None):
    """Release the single-editor pricing lock on leave (the frontend fires this via
    navigator.sendBeacon on unload + on unmount). Idempotent + tolerant. The holder releases
    their own; an admin may force-release another's (D5). Broadcasts boq:lock_changed
    {released} so waiting users learn the sheet is free live. Returns {ok, action}.
    URL: /api/method/nirmaan_stack.api.boq.wizard.pricing.release_pricing_lock"""
    _validate_lock_args(boq_name, sheet_name, committed_version)
    user = frappe.session.user
    action = pricing_lock.release(
        boq_name, sheet_name, committed_version, user, is_admin=_is_nirmaan_admin(user)
    )
    frappe.db.commit()
    if action:  # "released" | "released_by_admin"
        pricing_lock.broadcast_lock_changed(
            boq_name, sheet_name, committed_version, "released", None
        )
    return {"ok": True, "action": action}


def _node_priceable_without_override(node_type, node_name, qty) -> bool:
    """The ASYMMETRIC priceability rule WITHOUT the override (the predicate behind the
    save_cell_price guard, factored out so copy-forward's plan classifier and the guard share ONE
    rule -- no drift): a Line Item is ALWAYS priceable; a Preamble is priceable ONLY when qty-bearing
    ("qty anywhere"); any other type is non-priceable. Mirrors the frontend isRateEditableRow."""
    if node_type == "Line Item":
        return True
    if node_type == "Preamble":
        return node_is_qty_bearing(node_name, qty)
    return False


def _guard_not_merged_row(node_name, do_it="Price it") -> None:
    """Refuse a per-row input on a merged row (spec #1773), naming the top row that carries its
    figures. `do_it` says what to do on the top row instead (a rate by default; #1781 passes the
    BCS cost, remark, colour, Looks OK and document-vs-formula wording). Every per-row save calls
    it AFTER the deliberate-lock guard and BEFORE the single-editor lock (reject-mutates-nothing);
    a clear is refused too, so nothing a merged row shows can be changed from it."""
    top = node_merged_into_row(node_name)
    if top:
        frappe.throw(
            f"This row is merged with row {top} in the client's file. {do_it} on row {top}.",
            title="Merged row",
        )


def _resolve_and_guard_cell(boq_name, sheet_name, excel_row, committed_version, allow_non_priceable):
    """Resolve the committed cell + run the FIVE write-gates in order (deliberate lock, mandatory
    amount-formula, category, merged row, priceability) -- everything save_cell_price does BEFORE the single-
    editor lock acquire. Returns the resolved node dict ({name, node_type, qty}); throws on any gate
    failure (reject-mutates-nothing). Factored out of save_cell_price (UNCHANGED order/behaviour).
    NO lock acquire, NO write, NO commit.

    This is the PER-CELL save path, and the ONLY path that runs the CATEGORY gate. The two rate
    carry-forward paths do NOT call it: they gate ONCE up front at the SHEET level, then loop calling
    _resolve_committed_cell (resolve only) + the shared writer -- apply_copy_forward (this file) and
    cross_boq_carry._apply_sheet_carry both run the deliberate-lock + formula gates as a single
    sheet-level block, because those gates are inherently sheet-level and a per-cell call would re-run
    them K times. Neither carry path runs the category gate: Amendment E removed it from the cross-BoQ
    carry and WBC-S10 from the within-BoQ copy, on the owner's rule that the gate stops a HAND-TYPED
    rate landing on an uncategorised row while a copy moves known values from a known-good source."""
    # The cell must exist in the committed tier (also yields the node pointer + node_type).
    node = _resolve_committed_cell(boq_name, sheet_name, excel_row, committed_version)
    node_name = node["name"]

    # DELIBERATE LOCK GUARD -- a locked sheet rejects EVERY save path; placed first so the "locked"
    # error wins precedence over the formula/priceability errors.
    _guard_sheet_not_locked(boq_name, sheet_name, committed_version)

    # MANDATORY AMOUNT-FORMULA GATE -- ABSOLUTE, override does NOT bypass it.
    if not _sheet_formulas_complete(boq_name, sheet_name, committed_version):
        frappe.throw(
            "Every amount column on this sheet needs a declared formula before any rate can "
            "be entered. Define the missing amount formulas first.",
            title="Formulas incomplete",
        )

    # CATEGORY GATE (Slice G2b) -- ABSOLUTE against the 'Price any row' override, like the formula
    # gate. Placed AFTER the formula gate and OUTSIDE the priceability override block below, so the
    # override can never reach past it (owner ruling). The ONLY escape is the admin category
    # override (set_category_override). Reject-mutates-nothing.
    _guard_categories_complete(boq_name, sheet_name, committed_version)

    # MERGED-ROW GATE (spec #1773) -- a merged row's rate belongs to its merge's top row. Placed
    # OUTSIDE the priceability override block below, like the formula and category gates, so
    # "Price any row" can never reach past it. Reject-mutates-nothing.
    _guard_not_merged_row(node_name)

    # PRICEABILITY GUARD (ASYMMETRIC, owner-locked) -- shares _node_priceable_without_override with
    # the copy-forward plan classifier so the client UX, this boundary, and the plan never drift.
    # The override unlocks BOTH a zero-qty Preamble AND a non-priceable type.
    if not _coerce_bool(allow_non_priceable):
        nt = node.get("node_type")
        if not _node_priceable_without_override(nt, node_name, node.get("qty")):
            if nt == "Preamble":
                frappe.throw(
                    "This Preamble row has no quantity, so it is not priceable. "
                    "Enable the override to price it.",
                    title="Not priceable",
                )
            frappe.throw(
                f"This row is not priceable (node type: {nt or 'unknown'}). "
                f"Enable the override to price it.",
                title="Not priceable",
            )
    return node


def _write_cell_price_record(node_name, boq_name, sheet_name, excel_row, col_letter,
                             committed_version, rate_val, area, rate_kind, description) -> dict:
    """Freeze-and-supersede + insert the new current pricing record + the two re-arms -- everything
    save_cell_price does AFTER the single-editor lock acquire, EXCEPT the trailing commit. Factored
    out so the atomic copy-forward apply writes N cells under ONE transaction + ONE commit (this
    NEVER commits; the caller owns the commit/rollback). is_filled is set to 1 unconditionally
    (a rate of 0.0 is a valid filled price). Returns {name, pricing_version, froze_prior,
    rearmed_dismissals, rearmed_choices}."""
    # Freeze any prior current via set_value (NEVER doc.save), then insert the new current.
    prior = _current_pricing_names(boq_name, sheet_name, excel_row, col_letter, committed_version)
    for name in prior:
        frappe.db.set_value(_PRICING, name, "is_current", 0)

    pricing_version = _next_pricing_version(
        boq_name, sheet_name, excel_row, col_letter, committed_version
    )

    doc = frappe.new_doc(_PRICING)
    doc.boq = boq_name
    doc.sheet_name = sheet_name  # VERBATIM (#152)
    doc.excel_row = excel_row
    doc.col_letter = col_letter
    doc.committed_version = committed_version
    doc.node = node_name
    doc.area = area
    doc.rate_kind = rate_kind
    doc.description = description
    doc.rate = rate_val
    doc.is_filled = 1
    doc.pricing_version = pricing_version
    doc.is_current = 1
    doc.priced_at = frappe.utils.now()
    doc.is_finalized = 0
    doc.insert(ignore_permissions=True)

    # RE-ARM dismissals (4 computed kinds, excl. remark) + recon choices (surgical, column-aware) --
    # a successful rate write is a MATERIAL change; both fire ONLY on the write path (here).
    rearmed = _rearm_row_dismissals(boq_name, sheet_name, excel_row, committed_version)
    rearmed_choices = _rearm_cell_recon_choices(
        boq_name, sheet_name, excel_row, col_letter, committed_version
    )
    return {
        "name": doc.name,
        "pricing_version": pricing_version,
        "froze_prior": len(prior),
        "rearmed_dismissals": rearmed,
        "rearmed_choices": rearmed_choices,
    }


@frappe.whitelist(methods=["POST"])
def save_cell_price(
    boq_name: str = None,
    sheet_name: str = None,
    excel_row=None,
    col_letter: str = None,
    committed_version=None,
    rate=None,
    area: str = None,
    rate_kind: str = None,
    description: str = None,
    allow_non_priceable=None,
) -> dict:
    """Save a rate into one committed Excel cell -- upsert the CURRENT pricing record for
    that cell (freeze-and-supersede): freeze any prior current (set_value is_current=0),
    insert the new current (is_current=1, pricing_version=max(prior)+1, is_filled=1,
    priced_at=now). The committed sheet + node at that address/version MUST exist (resolved
    + validated server-side; the resolved node is stored as the re-resolvable pointer).

    Identity = (boq, sheet_name [VERBATIM #152], excel_row, col_letter, committed_version);
    col_letter is stored (it is not on the node). area / rate_kind / description are stored
    as semantic/guard fields, NOT part of the key. The committed tier is NOT mutated.

    PRICEABILITY GUARD (Slice 3e -- a DELIBERATE, RECORDED §6 loosening of the §0 "server
    always rejects" rule): a rate may be saved only on a committed row whose node_type is
    priceable (Preamble / Line Item). A non-priceable row ("Other") is REJECTED by default;
    it is ACCEPTED only when `allow_non_priceable` is asserted (HTTP-coerced) -- the per-sheet
    override the human deliberately turns on. An override-priced cell (a rate on a
    non-priceable row) is a DERIVABLE "needs review" anomaly (node_type rides the read row +
    the priced flag) -- NO marker field is stamped.

    Returns {ok, name, pricing_version, is_current, is_filled, froze_prior}.
    URL: /api/method/nirmaan_stack.api.boq.wizard.pricing.save_cell_price
    """
    if not boq_name:
        frappe.throw("boq_name is required.", title="Missing field: boq_name")
    if not sheet_name:
        frappe.throw("sheet_name is required.", title="Missing field: sheet_name")
    if excel_row is None or excel_row == "":
        frappe.throw("excel_row is required.", title="Missing field: excel_row")
    if not col_letter:
        frappe.throw("col_letter is required.", title="Missing field: col_letter")
    if committed_version is None or committed_version == "":
        frappe.throw("committed_version is required.", title="Missing field: committed_version")
    if not frappe.db.exists("BOQs", boq_name):
        frappe.throw(f"BOQs '{boq_name}' not found.", title="Not found")

    excel_row = _coerce_int(excel_row, "excel_row")
    committed_version = _coerce_int(committed_version, "committed_version")
    try:
        rate_val = float(rate) if rate is not None and rate != "" else 0.0
    except (ValueError, TypeError):
        frappe.throw("rate must be a number.", title="Invalid rate")

    # Resolve the cell + run the three gates (deliberate lock, mandatory formula, priceability) --
    # the shared resolve+guard path. Throws on any gate failure (reject-mutates-nothing) BEFORE the
    # lock acquire, preserving the original error precedence (lock > formula > priceability).
    node = _resolve_and_guard_cell(
        boq_name, sheet_name, excel_row, committed_version, allow_non_priceable
    )

    # Single-editor lock (acquire-on-first-edit) -- AFTER resolve+guards, BEFORE the write, so a
    # REJECTED save (the sheet is held fresh by ANOTHER user) mutates NOTHING. The lock-touch shares
    # THIS request's transaction + the single trailing commit below. Holder = session user.
    acquire_or_refresh(
        boq_name, sheet_name, committed_version, frappe.session.user, now_datetime()
    )

    # Freeze-and-supersede + insert + the two re-arms (no commit inside the helper).
    written = _write_cell_price_record(
        node["name"], boq_name, sheet_name, excel_row, col_letter, committed_version,
        rate_val, area, rate_kind, description,
    )

    frappe.db.commit()

    return {
        "ok": True,
        "name": written["name"],
        "pricing_version": written["pricing_version"],
        "is_current": 1,
        "is_filled": 1,
        "froze_prior": written["froze_prior"],
        "rearmed_dismissals": written["rearmed_dismissals"],
        "rearmed_choices": written["rearmed_choices"],
    }


@frappe.whitelist()
def get_sheet_pricing(
    boq_name: str = None, sheet_name: str = None, committed_version=None
) -> dict:
    """Return the CURRENT pricing records (is_current=1) for one committed (boq, sheet,
    committed_version) -- the raw pricing layer a later slice overlays onto the
    get_committed_rows contract, and the version-view feature reads.

    @frappe.whitelist() bare -- GET-capable (mirrors get_review_rows / get_committed_rows).
    Pure read. sheet_name matched VERBATIM (#152).

    Returns {"pricing": [{<current BoQ Cell Pricing fields>}, ...]} (empty when unpriced).
    URL: /api/method/nirmaan_stack.api.boq.wizard.pricing.get_sheet_pricing
    """
    if not boq_name:
        frappe.throw("boq_name is required.", title="Missing field: boq_name")
    if not sheet_name:
        frappe.throw("sheet_name is required.", title="Missing field: sheet_name")
    if committed_version is None or committed_version == "":
        frappe.throw("committed_version is required.", title="Missing field: committed_version")
    if not frappe.db.exists("BOQs", boq_name):
        frappe.throw(f"BOQs '{boq_name}' not found.", title="Not found")

    committed_version = _coerce_int(committed_version, "committed_version")

    pricing = frappe.get_all(
        _PRICING,
        filters={
            "boq": boq_name,
            "sheet_name": sheet_name,
            "committed_version": committed_version,
            "is_current": 1,
        },
        fields=[
            "name", "boq", "sheet_name", "excel_row", "col_letter", "committed_version",
            "node", "area", "rate_kind", "description",
            "rate", "is_filled", "pricing_version", "is_current", "priced_at", "is_finalized",
        ],
        order_by="excel_row asc, col_letter asc",
    )
    return {"pricing": pricing}


def _annot_identity_filters(boq_name, sheet_name, excel_row, committed_version, col_letter=None):
    """Identity filter for an annotation record. col_letter is included ONLY for the
    per-cell color layer (the per-row remark omits it). sheet_name VERBATIM (#152)."""
    filters = {
        "boq": boq_name,
        "sheet_name": sheet_name,
        "excel_row": excel_row,
        "committed_version": committed_version,
    }
    if col_letter is not None:
        filters["col_letter"] = col_letter
    return filters


def _current_annot_names(doctype, boq_name, sheet_name, excel_row, committed_version, col_letter=None):
    """Names of the is_current=1 annotation record(s) for one identity (0 or 1 -- the
    invariant). Mirrors _current_pricing_names."""
    filters = _annot_identity_filters(boq_name, sheet_name, excel_row, committed_version, col_letter)
    filters["is_current"] = 1
    return frappe.get_all(doctype, filters=filters, pluck="name")


def _next_annot_version(doctype, version_field, boq_name, sheet_name, excel_row, committed_version, col_letter=None):
    """The next version for one annotation identity = max prior + 1 (first save = 1).
    Mirrors _next_pricing_version."""
    agg = frappe.get_all(
        doctype,
        filters=_annot_identity_filters(boq_name, sheet_name, excel_row, committed_version, col_letter),
        fields=[f"max({version_field}) as mv"],
    )
    return ((agg[0].mv if agg else None) or 0) + 1


@frappe.whitelist(methods=["POST"])
def save_row_remark(
    boq_name: str = None,
    sheet_name: str = None,
    excel_row=None,
    committed_version=None,
    remark: str = None,
    description: str = None,
) -> dict:
    """Save a per-ROW remark onto one committed Excel row -- upsert the CURRENT remark
    record for that row (freeze-and-supersede), mirroring save_cell_price.

    Identity = (boq, sheet_name [VERBATIM #152], excel_row, committed_version). The
    committed row at that address/version MUST exist (resolved + validated server-side via
    the SAME row-level _resolve_committed_cell save_cell_price uses -- it keys on the node's
    source_row_number, NOT col_letter, and a remark is allowed on ANY row, so its node_type
    is IGNORED here, no priceability gate). The committed tier is NOT mutated.

    LOCK: acquires/refreshes the single-editor lock (acquire_or_refresh) exactly like
    save_cell_price -- placed AFTER the row-resolve, BEFORE any freeze/insert, so a lock
    rejection (held fresh by another user) mutates NOTHING.

    CLEAR semantics: a blank / whitespace-only remark CLEARS -- it freezes the prior
    current (is_current=0) and inserts NO new current, so the row then has no is_current
    record and reads as "no remark" (it will not appear in the review-list).

    `description` is stored as the copy-forward MATCH GUARD (a future-slice carry, like
    BoQ Cell Pricing.description) -- not part of the key, never branched on.

    Returns {ok, name, remark_version, is_current, froze_prior, cleared}.
    URL: /api/method/nirmaan_stack.api.boq.wizard.pricing.save_row_remark
    """
    if not boq_name:
        frappe.throw("boq_name is required.", title="Missing field: boq_name")
    if not sheet_name:
        frappe.throw("sheet_name is required.", title="Missing field: sheet_name")
    if excel_row is None or excel_row == "":
        frappe.throw("excel_row is required.", title="Missing field: excel_row")
    if committed_version is None or committed_version == "":
        frappe.throw("committed_version is required.", title="Missing field: committed_version")
    if not frappe.db.exists("BOQs", boq_name):
        frappe.throw(f"BOQs '{boq_name}' not found.", title="Not found")

    excel_row = _coerce_int(excel_row, "excel_row")
    committed_version = _coerce_int(committed_version, "committed_version")

    # Normalize: blank/whitespace-only -> None (clears the remark).
    if isinstance(remark, str):
        remark = remark.strip() or None
    if remark is not None and len(remark) > _REMARK_MAX_LEN:
        frappe.throw(
            f"Remark is too long ({len(remark)} chars). Maximum is {_REMARK_MAX_LEN}.",
            title="Remark too long",
        )

    # The committed ROW must exist (row-level check; node_type ignored -- a remark is
    # allowed on any row, no priceability gate).
    node = _resolve_committed_cell(boq_name, sheet_name, excel_row, committed_version)

    # DELIBERATE LOCK GUARD -- after the row resolve, before the lock acquire / freeze+insert
    # (reject-mutates-nothing). A locked sheet rejects remarks too.
    _guard_sheet_not_locked(boq_name, sheet_name, committed_version)
    # MERGED-ROW GATE (#1781) -- a merged row's inputs belong to its merge's top row.
    _guard_not_merged_row(node["name"], "Write its remark")

    # Single-editor lock -- AFTER the row-resolve, BEFORE the freeze/insert (a rejected
    # write mutates nothing). Holder = session user; shares this request's transaction.
    acquire_or_refresh(
        boq_name, sheet_name, committed_version, frappe.session.user, now_datetime()
    )

    # Freeze any prior current via set_value (NEVER doc.save). Mirrors the pricing tier.
    prior = _current_annot_names(_REMARK, boq_name, sheet_name, excel_row, committed_version)
    for name in prior:
        frappe.db.set_value(_REMARK, name, "is_current", 0)

    # CLEAR: freeze only, insert no new current -> reads as "no remark".
    if remark is None:
        frappe.db.commit()
        return {
            "ok": True,
            "name": None,
            "remark_version": None,
            "is_current": 0,
            "froze_prior": len(prior),
            "cleared": True,
        }

    remark_version = _next_annot_version(
        _REMARK, "remark_version", boq_name, sheet_name, excel_row, committed_version
    )
    doc = frappe.new_doc(_REMARK)
    doc.boq = boq_name
    doc.sheet_name = sheet_name  # VERBATIM (#152)
    doc.excel_row = excel_row
    doc.committed_version = committed_version
    doc.description = description
    doc.remark = remark
    doc.remark_version = remark_version
    doc.is_current = 1
    doc.remarked_at = frappe.utils.now()
    doc.insert(ignore_permissions=True)
    frappe.db.commit()

    return {
        "ok": True,
        "name": doc.name,
        "remark_version": remark_version,
        "is_current": 1,
        "froze_prior": len(prior),
        "cleared": False,
    }


@frappe.whitelist(methods=["POST"])
def save_cell_color(
    boq_name: str = None,
    sheet_name: str = None,
    excel_row=None,
    col_letter: str = None,
    committed_version=None,
    color: str = None,
    description: str = None,
) -> dict:
    """Save a per-CELL color tag onto one committed Excel cell -- upsert the CURRENT color
    record for that cell (freeze-and-supersede), mirroring save_cell_price.

    Identity = (boq, sheet_name [VERBATIM #152], excel_row, col_letter, committed_version).
    The committed row at that address/version MUST exist (resolved via the SAME row-level
    _resolve_committed_cell -- it keys on source_row_number, NOT col_letter, exactly as
    save_cell_price does when it stores col_letter without a per-column node check).

    NO PRICEABILITY GATE: a color is pure visual annotation, allowed on ANY cell
    (non-priceable / zero-rate / anything) -- _resolve_committed_cell does NOT gate on
    node_type (that guard is inline in save_cell_price only), so reusing it imposes no gate.

    LOCK: acquires/refreshes the single-editor lock exactly like save_cell_price (AFTER
    the resolve, BEFORE any freeze/insert -- a rejection mutates nothing).

    `color` must be one of the 8 enum tokens (else throw). A blank color CLEARS (freeze
    prior current, insert no new current -> no current color). A whole-row apply is N
    calls (the frontend fans out; this endpoint takes one cell).

    `description` is the copy-forward MATCH GUARD -- not part of the key, never branched on.

    Returns {ok, name, color_version, is_current, froze_prior, cleared}.
    URL: /api/method/nirmaan_stack.api.boq.wizard.pricing.save_cell_color
    """
    if not boq_name:
        frappe.throw("boq_name is required.", title="Missing field: boq_name")
    if not sheet_name:
        frappe.throw("sheet_name is required.", title="Missing field: sheet_name")
    if excel_row is None or excel_row == "":
        frappe.throw("excel_row is required.", title="Missing field: excel_row")
    if not col_letter:
        frappe.throw("col_letter is required.", title="Missing field: col_letter")
    if committed_version is None or committed_version == "":
        frappe.throw("committed_version is required.", title="Missing field: committed_version")
    if not frappe.db.exists("BOQs", boq_name):
        frappe.throw(f"BOQs '{boq_name}' not found.", title="Not found")

    excel_row = _coerce_int(excel_row, "excel_row")
    committed_version = _coerce_int(committed_version, "committed_version")

    # Normalize: blank/whitespace-only -> None (clears the color).
    if isinstance(color, str):
        color = color.strip() or None
    if color is not None and color not in _COLOR_TOKENS:
        frappe.throw(
            f"Invalid color '{color}'. Must be one of: {', '.join(sorted(_COLOR_TOKENS))}.",
            title="Invalid color",
        )

    # The committed cell's ROW must exist (NO priceability gate -- color is allowed
    # anywhere). _resolve_committed_cell is row-level (keys on source_row_number).
    node = _resolve_committed_cell(boq_name, sheet_name, excel_row, committed_version)

    # DELIBERATE LOCK GUARD -- after the row resolve, before the lock acquire / freeze+insert
    # (reject-mutates-nothing). A locked sheet rejects color writes too.
    _guard_sheet_not_locked(boq_name, sheet_name, committed_version)
    # MERGED-ROW GATE (#1781) -- a merged row's inputs belong to its merge's top row.
    _guard_not_merged_row(node["name"], "Colour it")

    # Single-editor lock -- AFTER the resolve, BEFORE the freeze/insert.
    acquire_or_refresh(
        boq_name, sheet_name, committed_version, frappe.session.user, now_datetime()
    )

    prior = _current_annot_names(
        _COLOR, boq_name, sheet_name, excel_row, committed_version, col_letter=col_letter
    )
    for name in prior:
        frappe.db.set_value(_COLOR, name, "is_current", 0)

    # CLEAR: freeze only, insert no new current -> no current color.
    if color is None:
        frappe.db.commit()
        return {
            "ok": True,
            "name": None,
            "color_version": None,
            "is_current": 0,
            "froze_prior": len(prior),
            "cleared": True,
        }

    color_version = _next_annot_version(
        _COLOR, "color_version", boq_name, sheet_name, excel_row, committed_version,
        col_letter=col_letter,
    )
    doc = frappe.new_doc(_COLOR)
    doc.boq = boq_name
    doc.sheet_name = sheet_name  # VERBATIM (#152)
    doc.excel_row = excel_row
    doc.col_letter = col_letter
    doc.committed_version = committed_version
    doc.description = description
    doc.color = color
    doc.color_version = color_version
    doc.is_current = 1
    doc.colored_at = frappe.utils.now()
    doc.insert(ignore_permissions=True)
    frappe.db.commit()

    return {
        "ok": True,
        "name": doc.name,
        "color_version": color_version,
        "is_current": 1,
        "froze_prior": len(prior),
        "cleared": False,
    }


@frappe.whitelist()
def get_sheet_remarks(
    boq_name: str = None, sheet_name: str = None, committed_version=None
) -> dict:
    """Current per-row remarks (is_current=1) for one committed (boq, sheet, committed_version).
    @frappe.whitelist() bare -- GET-capable (mirrors get_sheet_pricing). Pure read.
    sheet_name VERBATIM (#152). Returns {"remarks": [{...}]} (empty when none).
    URL: /api/method/nirmaan_stack.api.boq.wizard.pricing.get_sheet_remarks
    """
    if not boq_name:
        frappe.throw("boq_name is required.", title="Missing field: boq_name")
    if not sheet_name:
        frappe.throw("sheet_name is required.", title="Missing field: sheet_name")
    if committed_version is None or committed_version == "":
        frappe.throw("committed_version is required.", title="Missing field: committed_version")
    if not frappe.db.exists("BOQs", boq_name):
        frappe.throw(f"BOQs '{boq_name}' not found.", title="Not found")

    committed_version = _coerce_int(committed_version, "committed_version")

    remarks = frappe.get_all(
        _REMARK,
        filters={
            "boq": boq_name,
            "sheet_name": sheet_name,
            "committed_version": committed_version,
            "is_current": 1,
        },
        fields=["name", "excel_row", "remark", "description", "remark_version", "remarked_at"],
        order_by="excel_row asc",
    )
    return {"remarks": remarks}


@frappe.whitelist()
def get_sheet_colors(
    boq_name: str = None, sheet_name: str = None, committed_version=None
) -> dict:
    """Current per-cell colors (is_current=1) for one committed (boq, sheet, committed_version).
    @frappe.whitelist() bare -- GET-capable (mirrors get_sheet_pricing). Pure read.
    sheet_name VERBATIM (#152). Returns {"colors": [{...}]} (empty when none).
    URL: /api/method/nirmaan_stack.api.boq.wizard.pricing.get_sheet_colors
    """
    if not boq_name:
        frappe.throw("boq_name is required.", title="Missing field: boq_name")
    if not sheet_name:
        frappe.throw("sheet_name is required.", title="Missing field: sheet_name")
    if committed_version is None or committed_version == "":
        frappe.throw("committed_version is required.", title="Missing field: committed_version")
    if not frappe.db.exists("BOQs", boq_name):
        frappe.throw(f"BOQs '{boq_name}' not found.", title="Not found")

    committed_version = _coerce_int(committed_version, "committed_version")

    colors = frappe.get_all(
        _COLOR,
        filters={
            "boq": boq_name,
            "sheet_name": sheet_name,
            "committed_version": committed_version,
            "is_current": 1,
        },
        fields=["name", "excel_row", "col_letter", "color", "description", "color_version", "colored_at"],
        order_by="excel_row asc, col_letter asc",
    )
    return {"colors": colors}


# ── Acknowledge write/read helpers + endpoints (Slice 4b-ACKNOWLEDGE) ─────────────
# Freeze-and-supersede plumbing for the per-(row, flag_kind) dismissal layer, mirroring
# _current_pricing_names / _next_pricing_version but keyed on flag_kind (no col_letter).

def _dismissal_identity_filters(boq_name, sheet_name, excel_row, flag_kind, committed_version) -> dict:
    """The per-(row, flag_kind) dismissal identity filter (sheet_name matched VERBATIM #152)."""
    return {
        "boq": boq_name,
        "sheet_name": sheet_name,
        "excel_row": excel_row,
        "flag_kind": flag_kind,
        "committed_version": committed_version,
    }


def _current_dismissal_names(boq_name, sheet_name, excel_row, flag_kind, committed_version) -> list:
    """Names of the is_current=1 dismissal record(s) for one (row, flag_kind) identity (0 or 1
    -- the invariant). Mirrors _current_pricing_names."""
    filters = _dismissal_identity_filters(boq_name, sheet_name, excel_row, flag_kind, committed_version)
    filters["is_current"] = 1
    return frappe.get_all(_DISMISSAL, filters=filters, pluck="name")


def _next_dismissal_version(boq_name, sheet_name, excel_row, flag_kind, committed_version) -> int:
    """The next dismissal version for one (row, flag_kind) identity = max prior + 1 (first save
    = 1). Mirrors _next_pricing_version."""
    agg = frappe.get_all(
        _DISMISSAL,
        filters=_dismissal_identity_filters(boq_name, sheet_name, excel_row, flag_kind, committed_version),
        fields=["max(dismissal_version) as mv"],
    )
    return ((agg[0].mv if agg else None) or 0) + 1


def _rearm_row_dismissals(boq_name, sheet_name, excel_row, committed_version) -> int:
    """RE-ARM: freeze (is_current=0) this row's current dismissals for the four COMPUTED kinds
    (EXCLUDING "remark"). Freeze, NEVER delete (D4 -- a re-armed dismissal becomes a frozen
    historical record; the read path returns only is_current=1, so it vanishes from BOTH the
    active AND the show-all view). Returns the count re-armed. sheet_name VERBATIM (#152).
    Called from save_cell_price's success path only (see the placement note there)."""
    names = frappe.get_all(
        _DISMISSAL,
        filters={
            "boq": boq_name,
            "sheet_name": sheet_name,
            "excel_row": excel_row,
            "committed_version": committed_version,
            "flag_kind": ["in", sorted(_DISMISSAL_REARM_KINDS)],
            "is_current": 1,
        },
        pluck="name",
    )
    for name in names:
        frappe.db.set_value(_DISMISSAL, name, "is_current", 0)
    return len(names)


@frappe.whitelist(methods=["POST"])
def save_cell_dismissal(
    boq_name: str = None,
    sheet_name: str = None,
    excel_row=None,
    committed_version=None,
    flag_kind: str = None,
    dismissed=None,
    description: str = None,
) -> dict:
    """Dismiss ("reviewed / looks OK") or un-dismiss one review-strip entry on a committed row
    -- upsert the CURRENT dismissal record for that (row, flag_kind) (freeze-and-supersede),
    mirroring save_row_remark. A dismissal HIDES the entry from the active view WITHOUT
    changing the underlying condition (an ACKNOWLEDGMENT, not a fix).

    Identity = (boq, sheet_name [VERBATIM #152], excel_row, flag_kind, committed_version).
    `flag_kind` is one of the five tokens (needs_rate / qty_anomaly / broken / not_yet /
    remark) -- the discriminator that lets one row carry several independent dismissals. NO
    per-area dimension (a ReviewEntry's identity is (excel_row, kind)). The committed tier is
    NOT mutated.

    The committed ROW at that address/version MUST exist (resolved + validated via the SAME
    row-level _resolve_committed_cell save_row_remark uses -- node_type is IGNORED here, a
    dismissal is allowed on ANY row, no priceability gate).

    LOCK: acquires/refreshes the single-editor lock (acquire_or_refresh) exactly like
    save_row_remark -- AFTER the row-resolve, BEFORE any freeze/insert, so a lock rejection
    (held fresh by another user) mutates NOTHING.

    `dismissed` truthy (HTTP "1"/"true"/"yes"/"on" coerced) -> freeze any prior current for
    this exact (row, flag_kind) + insert a fresh current (is_current=1). `dismissed` falsy ->
    freeze the current for that (row, flag_kind), insert NOTHING (the explicit un-dismiss / the
    toggle's "show this again"); the row then has no current dismissal for that kind and the
    entry reappears active.

    `description` is stored as the copy-forward MATCH GUARD (a future-slice carry, like
    BoQ Cell Pricing.description) -- NOT part of the key, never branched on.

    Returns {ok, name, dismissal_version, is_current, froze_prior, dismissed}.
    URL: /api/method/nirmaan_stack.api.boq.wizard.pricing.save_cell_dismissal
    """
    if not boq_name:
        frappe.throw("boq_name is required.", title="Missing field: boq_name")
    if not sheet_name:
        frappe.throw("sheet_name is required.", title="Missing field: sheet_name")
    if excel_row is None or excel_row == "":
        frappe.throw("excel_row is required.", title="Missing field: excel_row")
    if committed_version is None or committed_version == "":
        frappe.throw("committed_version is required.", title="Missing field: committed_version")
    if not flag_kind:
        frappe.throw("flag_kind is required.", title="Missing field: flag_kind")
    if not frappe.db.exists("BOQs", boq_name):
        frappe.throw(f"BOQs '{boq_name}' not found.", title="Not found")

    excel_row = _coerce_int(excel_row, "excel_row")
    committed_version = _coerce_int(committed_version, "committed_version")

    if flag_kind not in _DISMISSAL_KINDS:
        frappe.throw(
            f"Invalid flag_kind '{flag_kind}'. Must be one of: {', '.join(sorted(_DISMISSAL_KINDS))}.",
            title="Invalid flag_kind",
        )

    is_dismissed = _coerce_bool(dismissed)

    # The committed ROW must exist (row-level check; node_type ignored -- a dismissal is
    # allowed on any row, no priceability gate).
    node = _resolve_committed_cell(boq_name, sheet_name, excel_row, committed_version)

    # DELIBERATE LOCK GUARD -- after the row resolve, before the lock acquire / freeze+insert
    # (reject-mutates-nothing). A locked sheet rejects dismissals too.
    _guard_sheet_not_locked(boq_name, sheet_name, committed_version)
    # MERGED-ROW GATE (#1781) -- a merged row's inputs belong to its merge's top row.
    _guard_not_merged_row(node["name"], "Mark it Looks OK")

    # Single-editor lock -- AFTER the row-resolve, BEFORE the freeze/insert (a rejected write
    # mutates nothing). Holder = session user; shares this request's transaction.
    acquire_or_refresh(
        boq_name, sheet_name, committed_version, frappe.session.user, now_datetime()
    )

    # Freeze any prior current for this exact (row, flag_kind) via set_value (NEVER doc.save).
    prior = _current_dismissal_names(
        boq_name, sheet_name, excel_row, flag_kind, committed_version
    )
    for name in prior:
        frappe.db.set_value(_DISMISSAL, name, "is_current", 0)

    # UN-DISMISS: freeze only, insert no new current -> the entry reappears active.
    if not is_dismissed:
        frappe.db.commit()
        return {
            "ok": True,
            "name": None,
            "dismissal_version": None,
            "is_current": 0,
            "froze_prior": len(prior),
            "dismissed": False,
        }

    dismissal_version = _next_dismissal_version(
        boq_name, sheet_name, excel_row, flag_kind, committed_version
    )
    doc = frappe.new_doc(_DISMISSAL)
    doc.boq = boq_name
    doc.sheet_name = sheet_name  # VERBATIM (#152)
    doc.excel_row = excel_row
    doc.flag_kind = flag_kind
    doc.committed_version = committed_version
    doc.description = description
    doc.dismissal_version = dismissal_version
    doc.is_current = 1
    doc.dismissed_at = frappe.utils.now()
    doc.dismissed_by = frappe.session.user
    doc.is_finalized = 0
    doc.insert(ignore_permissions=True)
    frappe.db.commit()

    return {
        "ok": True,
        "name": doc.name,
        "dismissal_version": dismissal_version,
        "is_current": 1,
        "froze_prior": len(prior),
        "dismissed": True,
    }


@frappe.whitelist()
def get_sheet_dismissals(
    boq_name: str = None, sheet_name: str = None, committed_version=None
) -> dict:
    """Current per-(row, flag_kind) dismissals (is_current=1) for one committed (boq, sheet,
    committed_version). @frappe.whitelist() bare -- GET-capable (mirrors get_sheet_pricing).
    Pure read. sheet_name VERBATIM (#152). Returns {"dismissals": [{...}]} (empty when none).
    URL: /api/method/nirmaan_stack.api.boq.wizard.pricing.get_sheet_dismissals
    """
    if not boq_name:
        frappe.throw("boq_name is required.", title="Missing field: boq_name")
    if not sheet_name:
        frappe.throw("sheet_name is required.", title="Missing field: sheet_name")
    if committed_version is None or committed_version == "":
        frappe.throw("committed_version is required.", title="Missing field: committed_version")
    if not frappe.db.exists("BOQs", boq_name):
        frappe.throw(f"BOQs '{boq_name}' not found.", title="Not found")

    committed_version = _coerce_int(committed_version, "committed_version")

    dismissals = frappe.get_all(
        _DISMISSAL,
        filters={
            "boq": boq_name,
            "sheet_name": sheet_name,
            "committed_version": committed_version,
            "is_current": 1,
        },
        fields=[
            "name", "excel_row", "flag_kind", "description",
            "dismissal_version", "dismissed_at", "dismissed_by",
        ],
        order_by="excel_row asc, flag_kind asc",
    )
    return {"dismissals": dismissals}


# ── Reconciliation-choice CRUD + the surgical re-arm machinery (Cluster B) ────────


def _choice_identity_filters(boq_name, sheet_name, excel_row, col_letter, committed_version) -> dict:
    """Per-CELL choice identity filter (sheet_name + col_letter matched VERBATIM #152)."""
    return {
        "boq": boq_name,
        "sheet_name": sheet_name,
        "excel_row": excel_row,
        "col_letter": col_letter,
        "committed_version": committed_version,
    }


def _current_choice_names(boq_name, sheet_name, excel_row, col_letter, committed_version) -> list:
    """Names of the current (is_current=1) choice records for one cell identity."""
    filters = _choice_identity_filters(boq_name, sheet_name, excel_row, col_letter, committed_version)
    filters["is_current"] = 1
    return frappe.get_all(_CHOICE, filters=filters, pluck="name")


def _next_choice_version(boq_name, sheet_name, excel_row, col_letter, committed_version) -> int:
    agg = frappe.get_all(
        _CHOICE,
        filters=_choice_identity_filters(boq_name, sheet_name, excel_row, col_letter, committed_version),
        fields=["max(choice_version) as mv"],
    )
    return ((agg[0].mv if agg else None) or 0) + 1


def _clear_current_choice_cell(boq_name, sheet_name, excel_row, col_letter, committed_version) -> int:
    """Freeze (is_current=0, NEVER delete) the current choice for ONE cell. Returns the count
    frozen. The re-arm building block: clearing a choice resets the cell to 'unset' -> the
    document value wins by default (D1)."""
    names = _current_choice_names(boq_name, sheet_name, excel_row, col_letter, committed_version)
    for name in names:
        frappe.db.set_value(_CHOICE, name, "is_current", 0)
    return len(names)


def _clear_current_choices_column(boq_name, sheet_name, col_letter, committed_version) -> int:
    """Freeze the current choices for ALL rows of one amount column (the formula-save re-arm:
    a formula change moves the computed number on every cell in its column)."""
    names = frappe.get_all(
        _CHOICE,
        filters={
            "boq": boq_name,
            "sheet_name": sheet_name,
            "col_letter": col_letter,
            "committed_version": committed_version,
            "is_current": 1,
        },
        pluck="name",
    )
    for name in names:
        frappe.db.set_value(_CHOICE, name, "is_current", 0)
    return len(names)


def _bind_ref(ref: dict, bind_area):
    """Bind a WILDCARD leaf ref (value_key None on an area-bound value_field) to bind_area;
    every other ref passes through unchanged. Mirrors amountFormula.bindRef (frontend) -- kept
    in sync, not imported."""
    if (
        ref.get("value_key") is None
        and bind_area is not None
        and ref.get("value_field") in _AREA_BOUND_VALUE_FIELDS
    ):
        return {
            "value_field": ref.get("value_field"),
            "value_key": bind_area,
            "rate_subkey": ref.get("rate_subkey"),
        }
    return ref


def _pick_formula_record(col: dict, records: list):
    """The override > area-wildcard-default formula record for a concrete column, mirroring the
    frontend amountFormula.pickFormula precedence. Returns the record or None."""
    def same_axis(r):
        return (
            r.get("formula") is not None
            and r.get("target_value_field") == col.get("value_field")
            and r.get("target_rate_subkey") == col.get("rate_subkey")
        )

    if col.get("value_key") is not None:
        override = next(
            (r for r in records if same_axis(r) and r.get("target_value_key") == col.get("value_key")),
            None,
        )
        if override:
            return override
    return next((r for r in records if same_axis(r) and r.get("target_value_key") is None), None)


def _node_refs_rate(node, bind_area, rate_ref, records, visiting) -> bool:
    """Does this token-tree node (transitively) reference the rate operand `rate_ref`? Walks
    operators; binds + matches leaf refs; recurses into an amount-column leaf that has its own
    formula (amount-refs-amount), cycle-guarded. Mirrors the F2 evaluator's resolution so the
    surgical re-arm matches EXACTLY which amount cells a rate actually feeds."""
    if not isinstance(node, dict):
        return False
    if "ref" in node:
        bound = _bind_ref(node.get("ref") or {}, bind_area)
        bkey = (bound.get("value_field"), bound.get("value_key"), bound.get("rate_subkey"))
        if bkey == rate_ref:
            return True
        if bound.get("value_field") in _AMOUNT_VALUE_FIELDS:
            return _amount_col_depends_on_rate(bound, rate_ref, records, visiting)
        return False
    if "op" in node:
        return any(
            _node_refs_rate(child, bind_area, rate_ref, records, visiting)
            for child in (node.get("operands") or [])
        )
    return False


def _amount_col_depends_on_rate(col: dict, rate_ref, records, visiting) -> bool:
    """Does the amount column `col` (concrete value_field/value_key/rate_subkey) compute from the
    rate operand `rate_ref`? Picks its formula (override>wildcard), walks the tree bound to the
    column's area. Cycle-guarded. No formula -> a plain value, depends on no rate."""
    key = (col.get("value_field"), col.get("value_key"), col.get("rate_subkey"))
    if key in visiting:
        return False
    rec = _pick_formula_record(col, records)
    if not rec or rec.get("formula") is None:
        return False
    return _node_refs_rate(rec["formula"], col.get("value_key"), rate_ref, records, visiting | {key})


def _rearm_cell_recon_choices(boq_name, sheet_name, excel_row, col_letter, committed_version) -> int:
    """SURGICAL, PER-CELL, COLUMN-AWARE re-arm (D3) on a successful rate save: clear the current
    reconciliation choice for amount cells ON THIS ROW whose formula references the edited rate
    operand -- NOT the whole row (more surgical than the per-row dismissal re-arm). The edited
    rate's operand identity is resolved from its descriptor (by col_letter). A non-rate
    col_letter -> 0 (no-op). Returns the count cleared."""
    descs = _committed_descriptors(boq_name, sheet_name, committed_version)
    rate_d = next((d for d in descs if d.get("col") == col_letter), None)
    if rate_d is None:
        return 0
    if not (
        rate_d.get("value_field") == _PER_AREA_RATE_FIELD
        or rate_d.get("value_field") in _SCALAR_RATE_FIELDS
    ):
        return 0  # the saved cell is not a rate cell -> nothing depends on it as a rate
    rate_ref = (rate_d.get("value_field"), rate_d.get("value_key"), rate_d.get("rate_subkey"))
    records = _current_formula_records(boq_name, sheet_name, committed_version)
    cleared = 0
    for ad in descs:
        if ad.get("value_field") not in _AMOUNT_VALUE_FIELDS:
            continue
        if _amount_col_depends_on_rate(ad, rate_ref, records, frozenset()):
            cleared += _clear_current_choice_cell(
                boq_name, sheet_name, excel_row, ad.get("col"), committed_version
            )
    return cleared


def _rearm_column_recon_choices(
    boq_name, sheet_name, committed_version, target_value_field, target_value_key, target_rate_subkey
) -> int:
    """Re-arm (D3) on a formula SAVE or REMOVE: clear current reconciliation choices for every
    amount column the formula target covers (the override-or-wildcard match -- a wildcard default
    covers all per-area columns of its value_field+rate_subkey). Returns the count cleared."""
    amount_descs = _committed_amount_descriptors(boq_name, sheet_name, committed_version)
    matched_cols = [
        d.get("col")
        for d in amount_descs
        if _formula_target_matches_column(target_value_field, target_value_key, target_rate_subkey, d)
    ]
    cleared = 0
    for col in matched_cols:
        if col:
            cleared += _clear_current_choices_column(boq_name, sheet_name, col, committed_version)
    return cleared


@frappe.whitelist(methods=["POST"])
def save_cell_reconciliation_choice(
    boq_name: str = None,
    sheet_name: str = None,
    excel_row=None,
    col_letter: str = None,
    committed_version=None,
    choice: str = None,
    description: str = None,
) -> dict:
    """Choose (keep_document / take_formula) or CLEAR the reconciliation choice for one divergent
    committed amount cell -- upsert the CURRENT choice record for that cell (freeze-and-supersede),
    mirroring save_cell_dismissal. The committed tier is NOT mutated (the document is client-owned;
    we record the user's pick, we never auto-fix the tender).

    Identity = (boq, sheet_name [VERBATIM #152], excel_row, col_letter, committed_version) -- PER-CELL
    (carries col_letter, unlike the per-ROW dismissal). `choice` is one of the two tokens
    (keep_document / take_formula); a blank/None/"unset" `choice` CLEARS (freeze prior current, insert
    none -> the cell reverts to 'unset' -> the DOCUMENT value wins by default, D1).

    The committed ROW at that address/version MUST exist (resolved + validated via the SAME
    row-level _resolve_committed_cell save_cell_color uses -- node_type is IGNORED here; a choice
    is about an amount cell, no priceability gate). col_letter is NOT re-checked against a node
    (exactly like save_cell_color, which stores col_letter without a per-column node check).

    LOCK: acquires/refreshes the single-editor lock (acquire_or_refresh) AFTER the row-resolve,
    BEFORE any freeze/insert -- a lock rejection (held fresh by another user) mutates NOTHING.

    `description` is stored as the copy-forward MATCH GUARD (NOT part of the key, never branched on).

    Returns {ok, name, choice_version, is_current, froze_prior, choice}.
    URL: /api/method/nirmaan_stack.api.boq.wizard.pricing.save_cell_reconciliation_choice
    """
    if not boq_name:
        frappe.throw("boq_name is required.", title="Missing field: boq_name")
    if not sheet_name:
        frappe.throw("sheet_name is required.", title="Missing field: sheet_name")
    if excel_row is None or excel_row == "":
        frappe.throw("excel_row is required.", title="Missing field: excel_row")
    if not col_letter:
        frappe.throw("col_letter is required.", title="Missing field: col_letter")
    if committed_version is None or committed_version == "":
        frappe.throw("committed_version is required.", title="Missing field: committed_version")
    if not frappe.db.exists("BOQs", boq_name):
        frappe.throw(f"BOQs '{boq_name}' not found.", title="Not found")

    excel_row = _coerce_int(excel_row, "excel_row")
    committed_version = _coerce_int(committed_version, "committed_version")

    # A blank/None/"unset" choice is the CLEAR signal (revert to document-default). Any other
    # value MUST be a valid token.
    choice = _normalize_optional(choice)
    is_clear = choice is None or choice == "unset"
    if not is_clear and choice not in _CHOICE_TOKENS:
        frappe.throw(
            f"Invalid choice '{choice}'. Must be one of: {', '.join(sorted(_CHOICE_TOKENS))} "
            f"(or blank to clear).",
            title="Invalid choice",
        )

    # The committed ROW must exist (row-level check; node_type ignored -- a choice is about an
    # amount cell, no priceability gate). Mirrors save_cell_color.
    node = _resolve_committed_cell(boq_name, sheet_name, excel_row, committed_version)

    # DELIBERATE LOCK GUARD -- after the row resolve, before the lock acquire / freeze+insert
    # (reject-mutates-nothing). A locked sheet rejects reconciliation choices too.
    _guard_sheet_not_locked(boq_name, sheet_name, committed_version)
    # MERGED-ROW GATE (#1781) -- a merged row's inputs belong to its merge's top row.
    _guard_not_merged_row(node["name"], "Choose document or formula")

    # Single-editor lock -- AFTER the row-resolve, BEFORE the freeze/insert (a rejected write
    # mutates nothing). Holder = session user; shares this request's transaction.
    acquire_or_refresh(
        boq_name, sheet_name, committed_version, frappe.session.user, now_datetime()
    )

    # Freeze any prior current for this exact cell via set_value (NEVER doc.save).
    prior = _current_choice_names(boq_name, sheet_name, excel_row, col_letter, committed_version)
    for name in prior:
        frappe.db.set_value(_CHOICE, name, "is_current", 0)

    # CLEAR: freeze only, insert no new current -> the cell reverts to 'unset' (document wins).
    if is_clear:
        frappe.db.commit()
        return {
            "ok": True,
            "name": None,
            "choice_version": None,
            "is_current": 0,
            "froze_prior": len(prior),
            "choice": None,
        }

    choice_version = _next_choice_version(
        boq_name, sheet_name, excel_row, col_letter, committed_version
    )
    doc = frappe.new_doc(_CHOICE)
    doc.boq = boq_name
    doc.sheet_name = sheet_name  # VERBATIM (#152)
    doc.excel_row = excel_row
    doc.col_letter = col_letter
    doc.committed_version = committed_version
    doc.choice = choice
    doc.description = description
    doc.choice_version = choice_version
    doc.is_current = 1
    doc.chosen_at = frappe.utils.now()
    doc.chosen_by = frappe.session.user
    doc.is_finalized = 0
    doc.insert(ignore_permissions=True)
    frappe.db.commit()

    return {
        "ok": True,
        "name": doc.name,
        "choice_version": choice_version,
        "is_current": 1,
        "froze_prior": len(prior),
        "choice": choice,
    }


@frappe.whitelist()
def get_sheet_reconciliation_choices(
    boq_name: str = None, sheet_name: str = None, committed_version=None
) -> dict:
    """Current per-CELL reconciliation choices (is_current=1) for one committed (boq, sheet,
    committed_version). @frappe.whitelist() bare -- GET-capable (mirrors get_sheet_dismissals).
    Pure read. sheet_name VERBATIM (#152). Returns {"choices": [{...}]} (empty when none).
    URL: /api/method/nirmaan_stack.api.boq.wizard.pricing.get_sheet_reconciliation_choices
    """
    if not boq_name:
        frappe.throw("boq_name is required.", title="Missing field: boq_name")
    if not sheet_name:
        frappe.throw("sheet_name is required.", title="Missing field: sheet_name")
    if committed_version is None or committed_version == "":
        frappe.throw("committed_version is required.", title="Missing field: committed_version")
    if not frappe.db.exists("BOQs", boq_name):
        frappe.throw(f"BOQs '{boq_name}' not found.", title="Not found")

    committed_version = _coerce_int(committed_version, "committed_version")

    choices = frappe.get_all(
        _CHOICE,
        filters={
            "boq": boq_name,
            "sheet_name": sheet_name,
            "committed_version": committed_version,
            "is_current": 1,
        },
        fields=[
            "name", "excel_row", "col_letter", "choice",
            "choice_version", "chosen_at", "chosen_by",
        ],
        order_by="excel_row asc, col_letter asc",
    )
    return {"choices": choices}


# ── Amount-formula helpers + endpoints (Formula Builder F1) ──────────────────────


def _normalize_optional(value):
    """An optional Data arg -> None when blank/whitespace-only (the wire sends "" for an
    omitted field over HTTP); a non-empty value is kept VERBATIM (areas are matched against
    descriptor value_keys exactly -- never stripped of meaningful content)."""
    if value is None:
        return None
    if isinstance(value, str) and value.strip() == "":
        return None
    return value


def _validate_formula_structure(node, depth: int = 0) -> None:
    """STRUCTURAL validation of the token-tree JSON (Formula Builder F1 -- store-time only;
    F1 does NOT evaluate and does NOT cycle-check, those are F2). Throws on malformed.

    A node is EXACTLY ONE of:
      operator -> {"op": "+"|"-"|"*"|"/", "operands": [<node>, <node>, ...]}  (non-empty)
      leaf ref -> {"ref": {"value_field": <non-empty str>,
                           "value_key": <str|null>, "rate_subkey": <str|null>}}
    NO literal node (numeric literals are barred). A node carrying both "op" and "ref",
    neither, a "literal" key, a bad op, empty operands, or a wrong-typed ref -> throw.

    "-" and "/" joined the vocabulary at F5. This validator is STRUCTURAL only, and stays so:
    it does not fold the operands, so it has no opinion on a zero divisor -- that is the
    EVALUATOR's call (frontend amountFormula.evalNode refuses the division and reports the
    cell "broken"), exactly as cycle detection has always been F2's rather than F1's.

    ⚠️ OPERAND ORDER BECAME LOAD-BEARING WITH THOSE TWO. `+` / `*` are commutative, so nothing
    downstream ever had a reason not to reorder an "operands" list; for `-` / `/` the list
    order IS the arithmetic (`{"op": "-", "operands": [a, b, c]}` means `((a - b) - c)`). Any
    future pass over a stored tree must preserve operand order.
    """
    if depth > _FORMULA_MAX_DEPTH:
        frappe.throw("Formula is nested too deeply.", title="Invalid formula")
    if not isinstance(node, dict):
        frappe.throw("Each formula node must be an object.", title="Invalid formula")
    if "literal" in node:
        frappe.throw("Numeric literals are not allowed in a formula.", title="Invalid formula")
    has_op = "op" in node
    has_ref = "ref" in node
    if has_op and has_ref:
        frappe.throw(
            "A formula node must be EITHER an operator or a ref, not both.",
            title="Invalid formula",
        )
    if not has_op and not has_ref:
        frappe.throw(
            "Each formula node must be an operator {op, operands} or a leaf {ref}.",
            title="Invalid formula",
        )
    if has_op:
        if node["op"] not in _FORMULA_OPS:
            frappe.throw(
                f"Unsupported operator {node['op']!r} "
                f"(only {', '.join(sorted(_FORMULA_OPS))} are allowed).",
                title="Invalid formula",
            )
        operands = node.get("operands")
        if not isinstance(operands, list) or len(operands) == 0:
            frappe.throw(
                "An operator node needs a non-empty 'operands' list.",
                title="Invalid formula",
            )
        for child in operands:
            _validate_formula_structure(child, depth + 1)
        return
    # leaf ref
    ref = node["ref"]
    if not isinstance(ref, dict):
        frappe.throw("A formula ref must be an object.", title="Invalid formula")
    vf = ref.get("value_field")
    if not vf or not isinstance(vf, str):
        frappe.throw("A formula ref needs a non-empty value_field.", title="Invalid formula")
    for k in ("value_key", "rate_subkey"):
        if k in ref and ref[k] is not None and not isinstance(ref[k], str):
            frappe.throw(f"A formula ref's {k} must be a string or null.", title="Invalid formula")


def _formula_leaf_fields(node, out: set) -> None:
    """Collect every leaf ref's value_field in a token tree. Shape-tolerant on purpose --
    _validate_formula_structure has already rejected a malformed tree, and this must never be
    the thing that throws."""
    if not isinstance(node, dict):
        return
    if "ref" in node:
        vf = (node.get("ref") or {}).get("value_field")
        if vf:
            out.add(vf)
        return
    for child in node.get("operands") or []:
        _formula_leaf_fields(child, out)


def _validate_formula_operands(node, target_value_field: str) -> None:
    """★ THE TWO DIRECTIONAL RULES that replaced the by-construction export boundary at S9.
    See the _BCS_OPERAND_FIELDS block for why this exists and what it is standing in for.

    A BCS target may name ONLY BCS operands; an AMOUNT target may name NONE of them. Both are
    checked before any write, so a refusal mutates nothing."""
    fields: set = set()
    _formula_leaf_fields(node, fields)

    allowed = _TARGET_OPERAND_WHITELIST.get(target_value_field)
    if allowed is not None:
        stray = sorted(f for f in fields if f not in allowed)
        if stray:
            what = {
                _BCS_TOTAL_TARGET: "BCS cost and BCS quantity operands",
                _MARGIN_COST_TARGET: "BCS Total or the BCS cost boxes",
                _BOQ_TOTAL_TARGET: "the sheet's Amount columns",
            }.get(target_value_field, "operands valid for this target")
            frappe.throw(
                f"This formula may only use {what}. Remove: {', '.join(stray)}.",
                title="Operand not allowed here",
            )
        return

    # The BCS-ONLY set, never `_BCS_OPERAND_FIELDS` -- see the note on those two constants.
    leaked = sorted(f for f in fields if f in _BCS_ONLY_OPERAND_FIELDS)
    if leaked:
        frappe.throw(
            f"A client-facing amount column may not be computed from internal BCS cost "
            f"({', '.join(leaked)}). BCS cost is what the work costs us and must never reach "
            f"a workbook handed to the client.",
            title="BCS cost in a client column",
        )


def _coerce_formula_obj(formula):
    """Accept the formula as a dict or a JSON string. Returns (obj, is_blank). A None /
    blank / whitespace-only value -> (None, True) (the CLEAR signal). A malformed JSON
    string -> throw (never silently swallow). A non-dict/non-str -> throw."""
    if formula is None:
        return None, True
    if isinstance(formula, str):
        if formula.strip() == "":
            return None, True
        try:
            return json.loads(formula), False
        except (ValueError, TypeError):
            frappe.throw("Formula is not valid JSON.", title="Invalid formula")
    if isinstance(formula, dict):
        return formula, False
    frappe.throw("Formula must be a JSON object.", title="Invalid formula")


def _formula_identity_filters(boq_name, sheet_name, committed_version,
                              target_value_field, target_value_key, target_rate_subkey) -> dict:
    """The per-COLUMN formula identity filter. sheet_name VERBATIM (#152). The three
    nullable identity slots (target_value_key / target_rate_subkey) use ['is','not set']
    when None so Postgres NULL semantics match (the default/scalar discriminator is NULL)."""
    filters = {
        "boq": boq_name,
        "sheet_name": sheet_name,
        "committed_version": committed_version,
        "target_value_field": target_value_field,
    }
    filters["target_value_key"] = (
        target_value_key if target_value_key is not None else ["is", "not set"]
    )
    filters["target_rate_subkey"] = (
        target_rate_subkey if target_rate_subkey is not None else ["is", "not set"]
    )
    return filters


def _current_formula_names(boq_name, sheet_name, committed_version,
                           target_value_field, target_value_key, target_rate_subkey) -> list:
    """Names of the is_current=1 formula record(s) for one column identity (0 or 1 -- the
    invariant). Mirrors _current_pricing_names."""
    filters = _formula_identity_filters(
        boq_name, sheet_name, committed_version,
        target_value_field, target_value_key, target_rate_subkey,
    )
    filters["is_current"] = 1
    return frappe.get_all(_FORMULA, filters=filters, pluck="name")


def _next_formula_version(boq_name, sheet_name, committed_version,
                          target_value_field, target_value_key, target_rate_subkey) -> int:
    """The next formula version for one column identity = max prior + 1 (first save = 1).
    Mirrors _next_pricing_version."""
    agg = frappe.get_all(
        _FORMULA,
        filters=_formula_identity_filters(
            boq_name, sheet_name, committed_version,
            target_value_field, target_value_key, target_rate_subkey,
        ),
        fields=["max(formula_version) as mv"],
    )
    return ((agg[0].mv if agg else None) or 0) + 1


def _committed_descriptors(boq_name, sheet_name, committed_version) -> list:
    """ALL column descriptors of the committed sheet at (boq, sheet_name VERBATIM,
    committed_version) -- the source of truth for both the amount-target gate AND the surgical
    rate/amount operand machinery (the Cluster-B re-arm). Reuses the certified
    review_screen._build_column_descriptors on the committed config snapshot. Throws if no
    committed sheet exists at that address/version."""
    sheet_cfg = frappe.db.get_value(
        _BOQ_SHEET,
        {"boq": boq_name, "sheet_name": sheet_name, "commit_version": committed_version},
        ["column_role_map", "column_headers"],
        as_dict=True,
    )
    if not sheet_cfg:
        frappe.throw(
            f"No committed sheet '{sheet_name}' at committed_version {committed_version} "
            f"for BoQ '{boq_name}'.",
            title="No committed sheet",
        )
    return _build_column_descriptors({
        "column_role_map": _parse_json_field(sheet_cfg.get("column_role_map"), {}),
        "column_headers": _parse_json_field(sheet_cfg.get("column_headers"), {}),
    })


def _committed_amount_descriptors(boq_name, sheet_name, committed_version) -> list:
    """The AMOUNT column descriptors of the committed sheet -- the source of truth for the
    amount-target gate. Filters _committed_descriptors to the amount value_fields."""
    return [
        d
        for d in _committed_descriptors(boq_name, sheet_name, committed_version)
        if d.get("value_field") in _AMOUNT_VALUE_FIELDS
    ]


def _current_formula_records(boq_name, sheet_name, committed_version) -> list:
    """Current (is_current=1) formula records for one committed (boq, sheet, version), with
    the stored `formula` JSON parsed back to an object. Shared by the read endpoint + the
    get_priced_rows merge. sheet_name VERBATIM (#152)."""
    records = frappe.get_all(
        _FORMULA,
        filters={
            "boq": boq_name,
            "sheet_name": sheet_name,
            "committed_version": committed_version,
            "is_current": 1,
        },
        fields=_FORMULA_READ_FIELDS,
        order_by="target_value_field asc, target_col asc",
    )
    for r in records:
        r["formula"] = _parse_json_field(r.get("formula"), None)
    return records


def _formula_target_matches_column(
    target_value_field, target_value_key, target_rate_subkey, column: dict
) -> bool:
    """The override-or-wildcard match -- the SINGLE source of truth shared by
    save_amount_formula's target-gate (does an amount COLUMN exist for this formula TARGET?)
    and _formula_covers / _sheet_formulas_complete (does a formula RECORD cover this column?).

    A formula target matches a concrete amount column descriptor iff: same value_field, same
    rate_subkey, AND the target's value_key is NULL (the area-WILDCARD default, or 'scalar')
    OR equals the column's value_key (a per-area OVERRIDE). Mirrors the frontend
    amountFormula.pickFormula resolution (override > area-wildcard default), so completeness can
    never drift from how amounts actually compute."""
    if target_value_field != column.get("value_field"):
        return False
    if target_rate_subkey != column.get("rate_subkey"):
        return False
    return target_value_key is None or target_value_key == column.get("value_key")


def _formula_covers(column: dict, current_records: list) -> bool:
    """Is this amount COLUMN descriptor covered by at least one CURRENT formula record? A record
    covers the column when it matches via the override-or-wildcard rule above AND carries a
    non-null formula (a cleared formula leaves no current record, but the non-null guard is
    defensive)."""
    return any(
        r.get("formula") is not None
        and _formula_target_matches_column(
            r.get("target_value_field"),
            r.get("target_value_key"),
            r.get("target_rate_subkey"),
            column,
        )
        for r in current_records
    )


def _sheet_formulas_complete(boq_name, sheet_name, committed_version) -> bool:
    """The MANDATORY amount-formula gate (the per-COVERAGE completeness predicate): EVERY amount
    column on the committed sheet must be covered by a current declared formula -- a per-area
    OVERRIDE or an area-WILDCARD / scalar DEFAULT (see _formula_target_matches_column). A sheet
    with ZERO amount columns is trivially complete (nothing to declare -> rate editing is not
    blocked). This REVERSES the F1-F4 'formula optional' property. sheet_name VERBATIM (#152).

    Mirrors the frontend priceability.areFormulasComplete -- client = UX, server = the real
    boundary, no axis drift. Called by save_cell_price (the gate), never by save_amount_formula
    (declaration must stay possible while rates are locked)."""
    amount_descs = _committed_amount_descriptors(boq_name, sheet_name, committed_version)
    if not amount_descs:
        return True
    records = _current_formula_records(boq_name, sheet_name, committed_version)
    return all(_formula_covers(d, records) for d in amount_descs)


@frappe.whitelist(methods=["POST"])
def save_amount_formula(
    boq_name: str = None,
    sheet_name: str = None,
    committed_version=None,
    target_value_field: str = None,
    target_value_key: str = None,
    target_rate_subkey: str = None,
    formula=None,
    target_col: str = None,
    description: str = None,
) -> dict:
    """Save a per-COLUMN amount FORMULA -- upsert the CURRENT formula record for that column
    identity (freeze-and-supersede), mirroring save_cell_price. F1 STORES + SERVES; it does
    NOT evaluate (F2) and does NOT cycle-check (F2).

    Identity = (boq, sheet_name [VERBATIM #152], committed_version, target_value_field,
    target_value_key, target_rate_subkey). DEFAULT-vs-OVERRIDE discriminator = whether
    `target_value_key` is NULL (the logical-column area-WILDCARD default, OR 'scalar' for a
    scalar amount column) or a CONCRETE area string (a PER-AREA OVERRIDE). target_col /
    description are stored GUARDS, NOT part of the key. The committed tier is NOT mutated.

    AMOUNT-TARGET GATE (the analog of the priceability gate): the target MUST be an AMOUNT
    column on the committed config -- target_value_field in the amount set AND a matching
    descriptor exists (for a per-area default, >=1 area's amount column of that
    value_field/rate_subkey). A rate/qty target -> throw, nothing written.

    STRUCTURAL VALIDATION: the formula JSON must be a well-formed token tree (operator
    {op,operands} or leaf {ref}; ops in {+,*}; no literal node; non-empty operands) -> throw
    if malformed. A blank/None formula CLEARS (freeze prior current, insert none) -- mirrors
    the remark/color clear semantics.

    LOCK: acquires/refreshes the single-editor lock (acquire_or_refresh) -- AFTER the
    target-resolve + structural validation, BEFORE any freeze/insert, so a lock rejection
    (held fresh by another user) or a validation throw mutates NOTHING.

    Returns {ok, name, formula_version, is_current, froze_prior, cleared}.
    URL: /api/method/nirmaan_stack.api.boq.wizard.pricing.save_amount_formula
    """
    if not boq_name:
        frappe.throw("boq_name is required.", title="Missing field: boq_name")
    if not sheet_name:
        frappe.throw("sheet_name is required.", title="Missing field: sheet_name")
    if committed_version is None or committed_version == "":
        frappe.throw("committed_version is required.", title="Missing field: committed_version")
    if not target_value_field:
        frappe.throw("target_value_field is required.", title="Missing field: target_value_field")
    if not frappe.db.exists("BOQs", boq_name):
        frappe.throw(f"BOQs '{boq_name}' not found.", title="Not found")

    committed_version = _coerce_int(committed_version, "committed_version")
    # Normalize the nullable identity + guard fields (HTTP "" -> None). The NULL on
    # target_value_key IS the default/scalar-vs-override discriminator.
    target_value_key = _normalize_optional(target_value_key)
    target_rate_subkey = _normalize_optional(target_rate_subkey)
    target_col = _normalize_optional(target_col)
    description = _normalize_optional(description)

    # BCS-S9: a BCS target takes its OWN gate and skips the committed-column match entirely --
    # BCS Total Amount is screen-only, so there is no column to match and no area/kind axis.
    #
    # ⚠️ `target_col` IS FORCED TO NULL, and that is not tidiness. export_template_workbook's
    # `resolve_target_col` falls back to this stored guard when it cannot resolve a role, so a
    # non-null value here is the one thing that could give a BCS formula an Excel column to be
    # written into. (That module also refuses BCS targets outright -- two independent stops,
    # deliberately, because this is the boundary S9 downgraded from construction to enforcement.)
    is_bcs_target = target_value_field in _BCS_TARGET_FIELDS
    if is_bcs_target:
        if target_value_key is not None or target_rate_subkey is not None:
            frappe.throw(
                "The BCS Total Amount column has no area or kind dimension; "
                "target_value_key and target_rate_subkey must both be empty.",
                title="Invalid BCS target",
            )
        target_col = None
    # AMOUNT-TARGET GATE -- reject a non-amount target BEFORE any lock/write.
    elif target_value_field not in _AMOUNT_VALUE_FIELDS:
        frappe.throw(
            f"Target value_field '{target_value_field}' is not an amount column. "
            f"A formula may only target an amount column, or the BCS Total Amount column.",
            title="Not an amount target",
        )

    # The committed-column match applies to AMOUNT targets only -- a BCS target has no committed
    # column by design, so requiring one would reject every BCS formula ever saved.
    if not is_bcs_target:
        amount_descs = _committed_amount_descriptors(boq_name, sheet_name, committed_version)
        # The override-or-wildcard match is the SHARED _formula_target_matches_column primitive
        # (the same rule the completeness gate uses) -- a wildcard DEFAULT (target_value_key
        # None) matches >=1 area's column of this value_field+rate_subkey; a per-area OVERRIDE
        # matches the concrete (area, kind); a scalar target matches the scalar col.
        matched = any(
            _formula_target_matches_column(
                target_value_field, target_value_key, target_rate_subkey, d
            )
            for d in amount_descs
        )
        if not matched:
            frappe.throw(
                "No matching committed amount column for the requested formula target "
                f"(value_field={target_value_field!r}, area={target_value_key!r}, "
                f"kind={target_rate_subkey!r}).",
                title="No matching amount column",
            )

    # STRUCTURAL validation of the formula (or detect the CLEAR signal). Done BEFORE the
    # lock so a malformed formula mutates nothing.
    formula_obj, is_clear = _coerce_formula_obj(formula)
    if not is_clear:
        _validate_formula_structure(formula_obj)
        # BCS-S9: the two DIRECTIONAL operand rules. Runs on EVERY save, both directions, so
        # the amount side is guarded even though nothing on that side changed -- that is the
        # half standing in for the export boundary. See _BCS_OPERAND_FIELDS.
        _validate_formula_operands(formula_obj, target_value_field)

    # DELIBERATE LOCK GUARD -- after the target-resolve + validation, before the lock acquire /
    # freeze+insert (reject-mutates-nothing). A locked sheet rejects amount-formula writes too.
    _guard_sheet_not_locked(boq_name, sheet_name, committed_version)

    # Single-editor lock -- AFTER target-resolve + validation, BEFORE the freeze/insert
    # (a rejection mutates nothing). Holder = session user; shares this request's transaction.
    acquire_or_refresh(
        boq_name, sheet_name, committed_version, frappe.session.user, now_datetime()
    )

    # Freeze any prior current via set_value (NEVER doc.save). Mirrors the pricing tier.
    prior = _current_formula_names(
        boq_name, sheet_name, committed_version,
        target_value_field, target_value_key, target_rate_subkey,
    )
    for name in prior:
        frappe.db.set_value(_FORMULA, name, "is_current", 0)

    # CLEAR: freeze only, insert no new current -> the column has no formula.
    if is_clear:
        # RE-ARM (Cluster B, D3): a formula REMOVE silently clears every choice on the affected
        # amount column's cells -- there is no computed number left to choose between.
        rearmed_choices = _rearm_column_recon_choices(
            boq_name, sheet_name, committed_version,
            target_value_field, target_value_key, target_rate_subkey,
        )
        frappe.db.commit()
        return {
            "ok": True,
            "name": None,
            "formula_version": None,
            "is_current": 0,
            "froze_prior": len(prior),
            "cleared": True,
            "rearmed_choices": rearmed_choices,
        }

    formula_version = _next_formula_version(
        boq_name, sheet_name, committed_version,
        target_value_field, target_value_key, target_rate_subkey,
    )
    doc = frappe.new_doc(_FORMULA)
    doc.boq = boq_name
    doc.sheet_name = sheet_name  # VERBATIM (#152)
    doc.committed_version = committed_version
    doc.target_value_field = target_value_field
    doc.target_value_key = target_value_key
    doc.target_rate_subkey = target_rate_subkey
    doc.target_col = target_col
    doc.description = description
    doc.formula = json.dumps(formula_obj)
    doc.formula_version = formula_version
    doc.is_current = 1
    doc.defined_at = frappe.utils.now()
    doc.is_finalized = 0
    doc.insert(ignore_permissions=True)

    # RE-ARM (Cluster B, D3): a formula SAVE moves the computed number on every cell in the
    # affected amount column, so clear the stored reconciliation choices for those cells (they
    # revert to 'unset' -> document wins by default until re-decided).
    rearmed_choices = _rearm_column_recon_choices(
        boq_name, sheet_name, committed_version,
        target_value_field, target_value_key, target_rate_subkey,
    )
    frappe.db.commit()

    return {
        "ok": True,
        "name": doc.name,
        "formula_version": formula_version,
        "is_current": 1,
        "froze_prior": len(prior),
        "cleared": False,
        "rearmed_choices": rearmed_choices,
    }


@frappe.whitelist()
def get_sheet_amount_formulas(
    boq_name: str = None, sheet_name: str = None, committed_version=None
) -> dict:
    """Current per-column amount formulas (is_current=1) for one committed (boq, sheet,
    committed_version). @frappe.whitelist() bare -- GET-capable (mirrors get_sheet_pricing).
    Pure read. sheet_name VERBATIM (#152). The stored token-tree `formula` is returned
    PARSED (an object, not a JSON string). Returns {"formulas": [{...}]} (empty when none).
    URL: /api/method/nirmaan_stack.api.boq.wizard.pricing.get_sheet_amount_formulas
    """
    if not boq_name:
        frappe.throw("boq_name is required.", title="Missing field: boq_name")
    if not sheet_name:
        frappe.throw("sheet_name is required.", title="Missing field: sheet_name")
    if committed_version is None or committed_version == "":
        frappe.throw("committed_version is required.", title="Missing field: committed_version")
    if not frappe.db.exists("BOQs", boq_name):
        frappe.throw(f"BOQs '{boq_name}' not found.", title="Not found")

    committed_version = _coerce_int(committed_version, "committed_version")
    return {"formulas": _current_formula_records(boq_name, sheet_name, committed_version)}


@frappe.whitelist()
def get_priced_rows(boq_name: str = None, sheet_name: str = None) -> dict:
    """Return the committed rows for (boq_name, sheet_name) WITH the current saved prices
    merged in -- so the pricing grid consumes ONE already-merged structure instead of
    joining two reads on the client.

    Composes the two certified reads (it reimplements NEITHER):
      - get_committed_rows(boq, sheet)            [review_screen.py]
      - get_sheet_pricing(boq, sheet, version)    [this module]
    PURE READ -- never writes, never mutates the committed tier, never creates/changes a
    BoQ Cell Pricing record. @frappe.whitelist() bare (GET-capable; mirrors both sources).
    sheet_name is passed VERBATIM (#152) to both source calls -- never stripped. Arg /
    not-found guards are inherited from get_committed_rows (called first, throws on missing
    boq_name / sheet_name / unknown BOQs).

    THE MERGE (descriptor-driven -- col_letter is NOT on the committed row):
      - committed_version comes from get_committed_rows' (additive) commit_version key --
        the single source of truth for "which version is current"; it is passed to
        get_sheet_pricing so the prices read match the rows read.
      - Only RATE descriptors carry a price (value_field == "rate_by_area" or a scalar rate
        field); amount / qty descriptors are NEVER stamped.
      - The join is (price.excel_row == row.source_row_number) AND
        (price.col_letter == descriptor.col). source_row_number is the Excel row; row_index
        (= sort_order) is a DIFFERENT integer space and is NOT used for the join.
      - PRICED MARKER comes from the PRESENCE of a current price record + its is_filled,
        NEVER from a zero-check: a committed rate of 0.0 is a valid value, not "un-priced".
        For a priced cell the saved rate is stamped IN PLACE (the per-area nested cell
        rate_by_area[area][kind], or the scalar rate field) AND a parallel marker is set:
        priced_by_area[area][kind] = True for per-area cells, priced_<scalar field> = True
        for scalar cells. Un-priced cells keep their committed value and carry no marker.

    ANNOTATIONS (Slice 4a -- data sheets only): the current per-row remark + per-cell
    colors are merged in the SAME per-row loop (built once into indexes, no per-row query):
      - row["remark"]       = the current remark text for that excel_row (None when absent)
      - row["color_by_cell"]= {col_letter: color_token, ...} for that row (only when the
                              row has at least one current color; absent otherwise)
    Both sit on top of the committed tier (BoQ Cell Remark / BoQ Cell Color); the committed
    tier is never mutated.

    Returns:
      {
        "rows": [...],                # committed rows, rate cells stamped + markers + 4a annotations
        "column_descriptors": [...],  # passed through from get_committed_rows UNCHANGED
        "commit_version": <int|None>, # the version that was priced (None if uncommitted)
        "work_packages": [...],       # Work Headers docnames on the committed BoQ Sheet ([] if none)
        "editable": True,             # RESERVED placeholder for the future lock slice
        "lock_info": None,            # RESERVED placeholder for the future lock slice
        "column_formulas": [...],     # F1: per-COLUMN amount formulas (NOT per-row); each
                                      # {target_value_field, target_value_key,
                                      #  target_rate_subkey, target_col, formula(object)}
      }
    `editable` / `lock_info` are INERT placeholders ONLY -- reserved so a future
    single-editor-lock slice does not have to reshape this contract. No locking logic,
    lock doctype, or acquire/release exists or is built here.

    Graceful empties: an uncommitted / grid-only sheet (no committed rows, or no current
    version) returns the same shape with pricing merged as a no-op (no throw).
    URL: /api/method/nirmaan_stack.api.boq.wizard.pricing.get_priced_rows
    """
    # get_committed_rows owns the arg / not-found guards (throws) + sheet_name VERBATIM.
    committed = get_committed_rows(boq_name=boq_name, sheet_name=sheet_name)
    rows = committed.get("rows") or []
    column_descriptors = committed.get("column_descriptors") or []
    commit_version = committed.get("commit_version")
    # Work-package assignments (Work Headers docnames) carried on the committed BoQ Sheet --
    # passed through UNCHANGED from get_committed_rows (which reads the child table directly).
    # [] for an uncommitted / grid-only sheet. Additive: one key, no merge, no per-row stamp.
    work_packages = committed.get("work_packages") or []

    base = {
        "rows": rows,
        "column_descriptors": column_descriptors,
        "commit_version": commit_version,
        # Committed work-package assignments (see above) -- passthrough from get_committed_rows.
        "work_packages": work_packages,
        # Single-editor lock (slice A) -- PURE READ (this endpoint NEVER acquires/mutates
        # the lock; only save_cell_price does). Defaults below cover the uncommitted /
        # no-version case (free -> editable, lock_info None).
        "editable": True,
        "lock_info": None,
        # Amount formulas (Formula Builder F1) -- PER-COLUMN (NOT per-row), built ONCE below
        # when a version is committed. Empty for an uncommitted/grid-only sheet. The grid/F4
        # consumes this; F1 just delivers it.
        "column_formulas": [],
        # Dismissals (Slice 4b-ACKNOWLEDGE) -- the current "reviewed / looks OK" acknowledgments
        # for this committed version, delivered as a SHEET-LEVEL list (like column_formulas, NOT
        # merged per-row): a flat [{excel_row, flag_kind}, ...] the strip filter turns into an
        # O(1) membership set keyed "<flag_kind>:<excel_row>" (the strip's own list key). Empty
        # for an uncommitted/grid-only sheet. Built ONCE below when a version is committed.
        "dismissals": [],
        # Reconciliation choices (Cluster B) -- the current per-CELL formula-vs-document choices
        # for this committed version, a flat PER-CELL list [{excel_row, col_letter, choice}, ...]
        # (carries col_letter, unlike dismissals). The grid + rollup build an O(1) map keyed
        # "<excel_row>:<col_letter>". Empty for an uncommitted/grid-only sheet. Built ONCE below.
        "reconciliation_choices": [],
        # Deliberate per-sheet read-only lock (this slice) -- a SEPARATE key from `editable`
        # (the concurrency verdict): the frontend ORs the two into `locked` but keeps the
        # REASON distinct (a deliberate-lock teal banner vs the amber concurrency banner).
        # False for an uncommitted / grid-only sheet (no committed BoQ Sheet -> not locked).
        "is_locked": False,
        # Deliberate per-sheet CLASSIFICATION freeze (separate feature from the pricing lock). A
        # SEPARATE key -- the frontend reads it beside is_locked but does NOT OR it into the pricing
        # `locked` gate (pricing stays live under a classification freeze). Toggled by
        # freeze_classification / unfreeze_classification; persisted on BoQ Sheet, cross-user;
        # re-commit starts a fresh version UNFROZEN. False for an uncommitted / grid-only sheet.
        "classification_frozen": False,
        "frozen_by": None,
        "frozen_at": None,
        # Slice G2b (ADDITIVE): the admin category-gate override state for this committed version --
        # the ONLY escape from _guard_categories_complete. Beside classification_frozen (a separate
        # per-sheet flag); G3 renders it. False / None for an uncommitted / grid-only sheet.
        "category_gate_override": False,
        "category_override_by": None,
        "category_override_at": None,
        "category_override_reason": None,
        # Slice G2e ("empty is empty"): the count of ELIGIBLE rows (the MASTER SET -- node_type in
        # {Line Item, Preamble}, priceability NO LONGER part of it) whose RESOLVED effective category
        # is blank, plus a convenience boolean (count == 0). PAYLOAD keys, NOT schema. This is the
        # SAME population + number get_freeze_summary counts. (Renamed from the G2a
        # `rate_editable_blank_category_count`, which became inaccurate once the gate widened to the
        # eligible set -- Recon 5 confirmed no consumer existed, so the rename was free.) For an
        # uncommitted / grid-only sheet there are no eligible rows -> 0 / complete=True.
        "eligible_blank_category_count": 0,
        "categories_complete": True,
    }

    # A committed sheet+version has a lock identity -> surface its current lock state.
    # editable precomputes the slice-B gate: True if FREE / MINE / STALE, False only when
    # held FRESH by another user. lock_info still ships so the grid can show the holder.
    if commit_version is not None:
        lock_info = read_lock_info(
            boq_name, sheet_name, commit_version, frappe.session.user, now_datetime()
        )
        base["lock_info"] = lock_info
        base["editable"] = (
            lock_info is None
            or lock_info["is_locked_by_me"]
            or lock_info["is_stale"]
        )
        # Deliberate lock (persisted on BoQ Sheet) -- a pure read of the current committed
        # version's is_locked; rides the same committed-version branch.
        base["is_locked"] = bool(_get_sheet_is_locked(boq_name, sheet_name, commit_version))
        # Classification freeze (persisted on BoQ Sheet, separate from is_locked) -- one pure read
        # of the current committed version's freeze fields; rides the same committed-version branch.
        # Slice G2b: the category-gate override fields are read in the SAME get_value as the freeze
        # fields (one query for all seven), riding the same committed-version branch.
        _frozen_name = _current_sheet_name(boq_name, sheet_name, commit_version)
        if _frozen_name:
            _fz = frappe.db.get_value(
                _BOQ_SHEET, _frozen_name,
                ["classification_frozen", "frozen_by", "frozen_at",
                 "category_gate_override", "category_override_by",
                 "category_override_at", "category_override_reason"], as_dict=True,
            ) or {}
            base["classification_frozen"] = bool(_fz.get("classification_frozen"))
            base["frozen_by"] = _fz.get("frozen_by")
            base["frozen_at"] = _fz.get("frozen_at")
            base["category_gate_override"] = bool(_fz.get("category_gate_override"))
            base["category_override_by"] = _fz.get("category_override_by")
            base["category_override_at"] = _fz.get("category_override_at")
            base["category_override_reason"] = _fz.get("category_override_reason")
        # Slice G2e: ELIGIBLE blank-category count for THIS committed version (the MASTER SET --
        # {Line Item, Preamble}, "empty is empty"). SAME population + number the gate condition
        # (_categories_gate_ok) uses AND get_freeze_summary counts, so the surfaced count, the gate,
        # and the freeze summary can never disagree. G3a renders these.
        _eligible_blanks = blank_category_eligible_rows(
            boq_name, sheet_name, commit_version, population="eligible"
        )
        base["eligible_blank_category_count"] = len(_eligible_blanks)
        base["categories_complete"] = base["eligible_blank_category_count"] == 0
        # Amount formulas (F1): the current per-column formulas for this committed version,
        # shaped PER-COLUMN for the grid lookup (built once; NOT stamped onto any row).
        base["column_formulas"] = [
            {
                "target_value_field": f["target_value_field"],
                "target_value_key": f["target_value_key"],
                "target_rate_subkey": f["target_rate_subkey"],
                "target_col": f["target_col"],
                "formula": f["formula"],  # already parsed to an object by the reader
            }
            for f in _current_formula_records(boq_name, sheet_name, commit_version)
        ]
        # Dismissals (Slice 4b-ACKNOWLEDGE): the current (excel_row, flag_kind) acknowledgments
        # for this committed version -- a flat sheet-level list (NOT stamped onto any row). The
        # strip filter consumes it; one query, no per-row query.
        base["dismissals"] = [
            {"excel_row": d["excel_row"], "flag_kind": d["flag_kind"]}
            for d in get_sheet_dismissals(
                boq_name=boq_name, sheet_name=sheet_name, committed_version=commit_version
            )["dismissals"]
        ]
        # Reconciliation choices (Cluster B): the current per-CELL (excel_row, col_letter) choices
        # for this committed version -- a flat sheet-level list (NOT stamped onto any row). The
        # grid cue + the rollup consume it; one query, no per-row query.
        base["reconciliation_choices"] = [
            {"excel_row": c["excel_row"], "col_letter": c["col_letter"], "choice": c["choice"]}
            for c in get_sheet_reconciliation_choices(
                boq_name=boq_name, sheet_name=sheet_name, committed_version=commit_version
            )["choices"]
        ]

    # Nothing committed (no rows or no current version) -> no-op merge, graceful passthrough.
    if not rows or commit_version is None:
        return base

    _stamp_qty_cell_text(boq_name, sheet_name, commit_version, rows, column_descriptors)
    _merge_overlays(boq_name, sheet_name, commit_version, rows, column_descriptors)
    return base


_QTY_VALUE_FIELDS = ("qty_total", "qty_by_area")


def _qty_text(value):
    """A quantity cell's TEXT, or None: a non-empty string that is not a number (commas allowed)."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    try:
        float(text.replace(",", ""))
        return None
    except ValueError:
        return text


def _stamp_qty_cell_text(boq_name, sheet_name, committed_version, rows, column_descriptors) -> None:
    """BCS-6a K2e (owner ANSWER 16 / 18, 2026-11-27): stamp row["qty_cell_text"] = the uploaded file's own TEXT in the
    row's quantity column(s) (e.g. "RO", "Qro"), read from the committed faithful grid, so the pricing editor's note can
    leave rate-only items out of "a rate but no quantity". None when the cell is a number, blank or absent. PURE READ:
    ONE query for the sheet's grid rows (never per row); the committed tier is never mutated. sheet_name VERBATIM (#152)."""
    qty_cols = [d.get("col") for d in column_descriptors if d.get("value_field") in _QTY_VALUE_FIELDS and d.get("col")]
    for row in rows:
        row["qty_cell_text"] = None
    if not qty_cols:
        return
    grid_name = frappe.db.get_value(
        _GRID,
        {"boq": boq_name, "source_sheet_name": sheet_name, "commit_version": committed_version},
        "name",
    )
    if not grid_name:
        return
    cells_by_row = {
        g["row_number"]: _parse_json_field(g.get("cells"), {})
        for g in frappe.get_all(
            _GRID_ROW,
            filters={"parent": grid_name, "parenttype": _GRID},
            fields=["row_number", "cells"],
        )
    }
    for row in rows:
        cells = cells_by_row.get(row.get("source_row_number")) or {}
        row["qty_cell_text"] = next((t for t in (_qty_text(cells.get(c)) for c in qty_cols) if t), None)


def _merge_overlays(boq_name, sheet_name, committed_version, rows, column_descriptors) -> None:
    """Overlay current prices + per-row remarks + per-cell colors onto committed `rows` IN PLACE
    (factored out of get_priced_rows so the version-view read reuses the IDENTICAL merge). The
    three reads (get_sheet_pricing / _remarks / _colors) all take committed_version, so this works
    for ANY committed version -- current OR historical. Mutates `rows`; returns None.

    Behavior preserved from the inline original: in the no-content fast path it returns WITHOUT
    stamping row["remark"], so a sheet with no overlays leaves rows untouched (no remark key)."""
    pricing = get_sheet_pricing(
        boq_name=boq_name, sheet_name=sheet_name, committed_version=committed_version
    )["pricing"]

    # Index current, FILLED prices by the durable cell key (excel_row, col_letter). The
    # is_filled gate (not a zero-check) is what makes a cell "priced"; a current record
    # that is not filled is treated as un-priced (its value is left untouched).
    price_by_cell = {
        (p["excel_row"], p["col_letter"]): p for p in pricing if p.get("is_filled")
    }

    # Slice 4a annotations: build the remark index (per excel_row) + the color index
    # (per excel_row -> {col_letter: token}) ONCE, before the loop -- no per-row query.
    remark_by_row = {
        r["excel_row"]: r["remark"]
        for r in get_sheet_remarks(
            boq_name=boq_name, sheet_name=sheet_name, committed_version=committed_version
        )["remarks"]
    }
    colors_by_row: dict = {}
    for c in get_sheet_colors(
        boq_name=boq_name, sheet_name=sheet_name, committed_version=committed_version
    )["colors"]:
        colors_by_row.setdefault(c["excel_row"], {})[c["col_letter"]] = c["color"]

    # Nothing to merge at all (no prices, no remarks, no colors) -> graceful passthrough.
    if not price_by_cell and not remark_by_row and not colors_by_row:
        return

    # Only RATE descriptors are eligible to receive a price (see _SCALAR_RATE_FIELDS doc).
    rate_descs = [
        d for d in column_descriptors
        if d.get("value_field") == _PER_AREA_RATE_FIELD
        or d.get("value_field") in _SCALAR_RATE_FIELDS
    ]

    for row in rows:
        excel_row = row.get("source_row_number")
        if excel_row is None:
            continue
        # 4a: per-ROW remark (None when absent) + per-CELL colors for this row.
        row["remark"] = remark_by_row.get(excel_row)
        row_colors = colors_by_row.get(excel_row)
        if row_colors:
            row["color_by_cell"] = row_colors
        # prices (existing behavior, unchanged).
        for d in rate_descs:
            price = price_by_cell.get((excel_row, d.get("col")))
            if price is None:
                continue  # un-priced: leave the committed value untouched, no marker
            rate_val = price.get("rate")
            if d.get("value_field") == _PER_AREA_RATE_FIELD:
                area = d.get("value_key")
                kind = d.get("rate_subkey")
                row.setdefault("rate_by_area", {}).setdefault(area, {})[kind] = rate_val
                row.setdefault("priced_by_area", {}).setdefault(area, {})[kind] = True
            else:
                field = d.get("value_field")  # a scalar rate field
                row[field] = rate_val
                row["priced_" + field] = True


@frappe.whitelist()
def get_version_priced_rows(
    boq_name: str = None, sheet_name: str = None, committed_version=None
) -> dict:
    """Read-only HISTORY twin of get_priced_rows (Phase 5 version-view). Returns an OLD committed
    version's rows WITH that version's OWN saved pricing/annotations merged -- the data source for
    the read-only version-history browser. DISTINCT from get_priced_rows (welded to the CURRENT
    version -- the live editor hot path, left byte-for-byte unchanged): this is ADDITIVE and takes
    an explicit committed_version.

    Mirrors get_priced_rows' shape so the grid renders an old version with NO new render code, but
    forces the read-only posture: editable=False, lock_info=None (a historical read NEVER touches
    the single-editor lock -- read_lock_info / acquire are not called). column_formulas /
    dismissals / reconciliation_choices are read for the REQUESTED version (all version-parameterized).

    Graceful empty: a version with no node-tier rows (the node tier and grid tier can carry
    different version sets) returns empty rows -- the client falls back to the faithful grid
    (get_committed_sheet_grid, version-parameterized). sheet_name VERBATIM (#152). PURE READ.
    URL: /api/method/nirmaan_stack.api.boq.wizard.pricing.get_version_priced_rows
    """
    if not boq_name:
        frappe.throw("boq_name is required.", title="Missing field: boq_name")
    if not sheet_name:
        frappe.throw("sheet_name is required.", title="Missing field: sheet_name")
    if committed_version is None or committed_version == "":
        frappe.throw("committed_version is required.", title="Missing field: committed_version")
    if not frappe.db.exists("BOQs", boq_name):
        frappe.throw(f"BOQs '{boq_name}' not found.", title="Not found")

    committed_version = _coerce_int(committed_version, "committed_version")

    # Version-aware node read (additive twin; resolves the OLD BoQ Sheet by commit_version).
    committed = get_committed_rows_at_version(
        boq_name=boq_name, sheet_name=sheet_name, committed_version=committed_version
    )
    rows = committed.get("rows") or []
    column_descriptors = committed.get("column_descriptors") or []

    base = {
        "rows": rows,
        "column_descriptors": column_descriptors,
        "commit_version": committed_version,
        # READ-ONLY HISTORY: never editable, never touch the lock. The client also forces
        # read-only via isViewingHistory; editable=False is the server-side belt to that suspenders.
        "editable": False,
        "lock_info": None,
        # Amount formulas / dismissals / reconciliation choices for the REQUESTED version (the
        # three reads are version-parameterized -- identical shaping to get_priced_rows).
        "column_formulas": [
            {
                "target_value_field": f["target_value_field"],
                "target_value_key": f["target_value_key"],
                "target_rate_subkey": f["target_rate_subkey"],
                "target_col": f["target_col"],
                "formula": f["formula"],
            }
            for f in _current_formula_records(boq_name, sheet_name, committed_version)
        ],
        "dismissals": [
            {"excel_row": d["excel_row"], "flag_kind": d["flag_kind"]}
            for d in get_sheet_dismissals(
                boq_name=boq_name, sheet_name=sheet_name, committed_version=committed_version
            )["dismissals"]
        ],
        "reconciliation_choices": [
            {"excel_row": c["excel_row"], "col_letter": c["col_letter"], "choice": c["choice"]}
            for c in get_sheet_reconciliation_choices(
                boq_name=boq_name, sheet_name=sheet_name, committed_version=committed_version
            )["choices"]
        ],
        # A historical version is intrinsically read-only; is_locked reports its own stored flag
        # (informational -- the client renders read-only via isViewingHistory regardless).
        "is_locked": bool(_get_sheet_is_locked(boq_name, sheet_name, committed_version)),
    }

    # Overlay this version's prices/remarks/colors onto its rows (the shared merge).
    if rows:
        _merge_overlays(boq_name, sheet_name, committed_version, rows, column_descriptors)
    return base


@frappe.whitelist()
def get_committed_sheet_grid(
    boq_name: str = None, sheet_name: str = None, committed_version=None
) -> dict:
    """Return the FAITHFUL committed cell grid for one (boq, sheet_name [VERBATIM #152],
    committed_version) -- every committed Excel row in position + the per-sheet column-config
    snapshot -- so the pricing editor can render a GRID-ONLY (general-specs) sheet as a
    READ-ONLY reference. A general-specs sheet commits grid-only (a faithful grid, ZERO nodes),
    so the node-based get_priced_rows renders it empty; this read fills that gap.

    @frappe.whitelist() bare -- GET-capable (mirrors get_sheet_pricing / get_priced_rows).
    PURE READ -- never writes (no set_value / insert / save / commit). sheet_name matched
    VERBATIM (#152). Guards mirror the other committed reads (throw on missing/unknown).

    CRITICAL (the empty-config case): the grid rows are returned EVEN WHEN column_role_map /
    column_headers are empty ({}) -- a general-specs sheet like SOW carries no parser config;
    the row return is NEVER gated on a non-empty config (the frontend falls back to raw Excel
    column letters).

    Returns:
      {
        "rows": [{"row_number": int, "cells": {col_letter: value}}, ...],  # row_order asc
        "column_role_map": {...},   # from the committed BoQ Sheet snapshot (may be {})
        "column_headers": {...},    # (may be {})
        "area_dimensions": [...],   # (may be [])
        "header_row": int | None,
        "header_row_count": int,
      }
    URL: /api/method/nirmaan_stack.api.boq.wizard.pricing.get_committed_sheet_grid
    """
    if not boq_name:
        frappe.throw("boq_name is required.", title="Missing field: boq_name")
    if not sheet_name:
        frappe.throw("sheet_name is required.", title="Missing field: sheet_name")
    if committed_version is None or committed_version == "":
        frappe.throw("committed_version is required.", title="Missing field: committed_version")
    if not frappe.db.exists("BOQs", boq_name):
        frappe.throw(f"BOQs '{boq_name}' not found.", title="Not found")

    committed_version = _coerce_int(committed_version, "committed_version")

    # The committed faithful grid for this (boq, sheet_name VERBATIM, version).
    grid_name = frappe.db.get_value(
        _GRID,
        {"boq": boq_name, "source_sheet_name": sheet_name, "commit_version": committed_version},
        "name",
    )
    if not grid_name:
        frappe.throw(
            f"No committed grid for sheet '{sheet_name}' at committed_version "
            f"{committed_version} on BoQ '{boq_name}'.",
            title="No committed grid",
        )

    grid_rows = frappe.get_all(
        _GRID_ROW,
        filters={"parent": grid_name, "parenttype": _GRID},
        fields=["row_number", "row_order", "cells"],
        order_by="row_order asc",
    )
    rows = [
        {"row_number": r["row_number"], "cells": _parse_json_field(r.get("cells"), {})}
        for r in grid_rows
    ]

    # The per-sheet column-config snapshot lives on the committed BoQ Sheet (pinned at commit
    # for BOTH dispositions; a general-specs sheet has empty role/header maps -- still returned).
    sheet_doc = frappe.db.get_value(
        _BOQ_SHEET,
        {"boq": boq_name, "sheet_name": sheet_name, "commit_version": committed_version},
        ["column_role_map", "column_headers", "area_dimensions", "header_row", "header_row_count"],
        as_dict=True,
    )

    return {
        "rows": rows,
        "column_role_map": _parse_json_field(
            sheet_doc.get("column_role_map") if sheet_doc else None, {}
        ),
        "column_headers": _parse_json_field(
            sheet_doc.get("column_headers") if sheet_doc else None, {}
        ),
        "area_dimensions": _parse_json_field(
            sheet_doc.get("area_dimensions") if sheet_doc else None, []
        ),
        "header_row": sheet_doc.get("header_row") if sheet_doc else None,
        "header_row_count": (sheet_doc.get("header_row_count") if sheet_doc else None) or 1,
    }


# ══ Copy-forward (version-view slice 2): carry RATES from an OLD version into CURRENT ══
# RATES ONLY -- never structure / amount / qty. The user reviews a classified plan BEFORE any
# write; apply is ATOMIC (one lock acquire + one commit, full rollback on any error). The exact-
# match gate (source_row_number + description) + the rate-role column re-resolution live SERVER-
# SIDE (the single source of truth). build-seq item 4, slice 2.

# Stored rate_kind (node-field spelling) <-> scalar rate descriptor value_field. Per-area rate
# descriptors already carry the SAME spelling as rate_kind (supply_rate/install_rate/combined_rate),
# so only the SCALAR descriptors need this bridge (value_field rate_supply <-> rate_kind supply_rate).
_SCALAR_RATEKIND_TO_FIELD = {
    "supply_rate": "rate_supply",
    "install_rate": "rate_install",
    "combined_rate": "rate_combined",
}
_SCALAR_FIELD_TO_RATEKIND = {v: k for k, v in _SCALAR_RATEKIND_TO_FIELD.items()}

# Copy-forward outcomes (the plan discriminator). 1 = HARD SKIP (never written, shown with a
# reason); 2 = clean copy (dest empty); 3 = conflict (dest already filled -> user picks per row).
_CF_SKIP, _CF_CLEAN, _CF_CONFLICT = 1, 2, 3

#: Copy-forward's wording for each skip `_resolve_rate_carry_target` returns (the revision carry
#: keeps its own, `cross_boq_carry._RESOLVER_SKIP_TEXT`). A reason missing here raises KeyError
#: rather than letting the row fall through to a write with no target column. `{top}` is the merged
#: row's top row, named like the "Merged into row N" pill.
_CF_RESOLVER_SKIP_TEXT = {
    "no_rate_column": "This rate column no longer exists in the current version -- not copied.",
    "merged_row": "Merged into row {top} in the current version -- not copied.",
    "non_priceable": "This row is no longer priceable in the current version -- not copied.",
}


class _CarryTarget(NamedTuple):
    """Where one source rate lands on the target version (see `_resolve_rate_carry_target`)."""

    col: str | None            # the re-resolved target rate column; None on a skip
    skip_reason: str | None    # None = clean or conflict
    dest_cell: dict | None     # the already-filled record there (a CONFLICT), else None
    merged_into_row: int | None = None  # the top row, on a "merged_row" skip only


def _resolve_rate_carry_target(rate_index, filled, boq_name, sheet_name, excel_row,
                               committed_version, area, rate_kind) -> _CarryTarget:
    """SHARED rate-carry cell resolver -- the single home for "given a source (area, rate_kind),
    where does it land on the TARGET version and is it clean?". Called by BOTH the same-BOQ
    copy-forward (_build_copy_forward_plan) and the cross-BOQ rate carry
    (cross_boq_carry._classify_carry), so the two paths CANNOT drift on the load-bearing steps --
    CF3 rate-column re-resolution, the priceability re-gate, and clean-vs-conflict detection
    (ADR-0014 D9 / the plan's "plan and apply must not drift"). PURE READ.

    Returns a `_CarryTarget`:
      * skip_reason == "no_rate_column": (area, rate_kind) is unresolvable on the target version's
        columns.
      * skip_reason == "merged_row": the target node is a merged row (spec #1773), and
        `merged_into_row` is its top row. Its rate belongs to its top row, so no carry writes one
        there. Tested BEFORE priceability, so a merged row is reported as one whatever its type.
      * skip_reason == "non_priceable": the target node fails the priceability re-gate WITHOUT the
        override (`allow_non_priceable` is deliberately not honoured on a carry).
      * skip_reason is None: `col` is the target column and `dest_cell` the already-filled pricing
        record at (excel_row, col) for a CONFLICT, else None for a CLEAN copy.
      Every skip has `col` and `dest_cell` None.

    The (area, rate_kind) inverse is re-resolved against the TARGET version's columns (rate_index) --
    the SOURCE cell's bare col_letter is NEVER a write target (the CF3 safety rule)."""
    target_col = rate_index.get((area, rate_kind))
    if not target_col:
        return _CarryTarget(None, "no_rate_column", None)
    node = _resolve_committed_cell(boq_name, sheet_name, excel_row, committed_version)
    top = node_merged_into_row(node["name"])
    if top:
        return _CarryTarget(None, "merged_row", None, top)
    if not _node_priceable_without_override(node.get("node_type"), node["name"], node.get("qty")):
        return _CarryTarget(None, "non_priceable", None)
    return _CarryTarget(target_col, None, filled.get((excel_row, target_col)))


def _assert_carry_versions_distinct(source_boq, source_version, dest_boq, dest_version) -> None:
    """Reject a copy/carry that would read AND write the SAME committed sheet-version -- the
    single, PAIR-AWARE home for this guard (ADR-0014 D9 must-fix).

    A copy is a no-op ONLY when the source and destination are literally the same sheet-version,
    i.e. the SAME BOQ at the SAME version. The old inline check compared version alone, which was
    a safe proxy for the same-BOQ copy_forward but WRONGLY rejects the commonest cross-BOQ carry
    (two DIFFERENT BOQs both sitting at v1). Comparing the full (boq, version) pair fixes that
    while leaving same-BOQ behaviour byte-identical: copy_forward passes (boq, from_version, boq,
    current_version), so it still rejects from_version == current_version with the same message."""
    if source_boq == dest_boq and source_version == dest_version:
        frappe.throw("The selected version is already the current version.",
                     title="Nothing to copy")


def _current_rate_column_index(column_descriptors) -> dict:
    """Build the RESTRICTED (rate-role-only) inverse {(area, rate_kind): col_letter} from a version's
    column_descriptors -- the load-bearing CF3 safety rule. Per-area rate descriptors key on
    (value_key=area, rate_subkey) where rate_subkey is the SAME long-form spelling as the stored
    rate_kind (supply_rate/install_rate/combined_rate); scalar rate descriptors key on
    (None, <rate_kind>) via _SCALAR_FIELD_TO_RATEKIND. NON-rate roles (amount/qty/append_to_notes)
    are EXCLUDED by construction -- a GENERIC role inverse is ambiguous (append_to_notes maps one
    role+area to several letters) but the RATE-role inverse is unambiguous. A duplicate key would
    mean an ambiguous rate inverse (NOT seen in real data) -> throw rather than silently pick."""
    index: dict = {}
    for d in column_descriptors:
        vf = d.get("value_field")
        if vf == _PER_AREA_RATE_FIELD:
            key = (d.get("value_key"), d.get("rate_subkey"))
        elif vf in _SCALAR_RATE_FIELDS:
            key = (None, _SCALAR_FIELD_TO_RATEKIND.get(vf))
        else:
            continue  # not a rate column -- excluded
        if key in index:
            frappe.throw(
                f"Ambiguous rate column mapping for {key} in the current version "
                f"(columns {index[key]} and {d.get('col')}). Cannot copy forward safely.",
                title="Ambiguous rate column",
            )
        index[key] = d.get("col")
    return index


@frappe.whitelist()
def get_copy_forward_plan(boq_name=None, sheet_name=None, from_version=None) -> dict:
    """READ-ONLY. Classify EVERY priced cell on `from_version` for copy-forward into the CURRENT
    committed version of (boq, sheet_name VERBATIM #152). Per cell -> a plan row:
      {excel_row, description, source_rate, area, rate_kind,
       outcome: 1|2|3,            # 1 HARD SKIP / 2 clean copy / 3 conflict
       skip_reason,               # outcome 1 only: non_match | no_rate_column | merged_row |
                                  #                 non_priceable
       merged_into_row,           # the top row on a merged_row skip; else null
       target_col_letter,         # the RE-RESOLVED current column (null on a skip)
       current_rate,              # the existing current rate (outcome 3 only; else null)
       reason}                    # human string (outcome 1 only)
    The exact-match (source_row_number + description vs current), the rate-role column re-resolution
    (CF3 -- by (area, rate_kind), NEVER the bare col_letter), the priceability re-gate (the current
    target must be priceable WITHOUT the override), and the dest empty/filled check are ALL computed
    here (the single source of truth; apply re-derives the same). PURE READ.

    Returns {plan, from_version, current_version, current_formulas_complete, counts, layers}.
    `layers` (ADR-0014 Amendment F R1) previews what each non-rate layer would do -- see
    `_copy_forward_layer_preview`.
    URL: /api/method/nirmaan_stack.api.boq.wizard.pricing.get_copy_forward_plan"""
    if not boq_name:
        frappe.throw("boq_name is required.", title="Missing field: boq_name")
    if not sheet_name:
        frappe.throw("sheet_name is required.", title="Missing field: sheet_name")
    if from_version is None or from_version == "":
        frappe.throw("from_version is required.", title="Missing field: from_version")
    if not frappe.db.exists("BOQs", boq_name):
        frappe.throw(f"BOQs '{boq_name}' not found.", title="Not found")
    from_version = _coerce_int(from_version, "from_version")

    current_version = frappe.db.get_value(
        _BOQ_SHEET, {"boq": boq_name, "sheet_name": sheet_name, "is_current": 1}, "commit_version"
    )
    if current_version is None:
        frappe.throw("This sheet has no current committed version to copy into.",
                     title="Nothing to copy into")
    # Same-BOQ copy_forward: source_boq == dest_boq == boq_name, so this still rejects
    # from_version == current_version (byte-identical). Pair-aware home (ADR-0014 D9).
    _assert_carry_versions_distinct(boq_name, from_version, boq_name, current_version)

    plan = _build_copy_forward_plan(boq_name, sheet_name, from_version, current_version)
    counts = {"clean": 0, "conflict": 0, "non_match": 0, "no_rate_column": 0, "merged_row": 0,
              "non_priceable": 0}
    for r in plan:
        if r["outcome"] == _CF_CLEAN:
            counts["clean"] += 1
        elif r["outcome"] == _CF_CONFLICT:
            counts["conflict"] += 1
        else:
            counts[r["skip_reason"]] += 1
    return {
        "plan": plan,
        "from_version": from_version,
        "current_version": current_version,
        "current_formulas_complete": bool(
            _sheet_formulas_complete(boq_name, sheet_name, current_version)
        ),
        "counts": counts,
        "layers": _copy_forward_layer_preview(
            boq_name, sheet_name, from_version, current_version
        ),
    }


def coerce_layers(layers):
    """The per-layer choice map for EITHER carry seam; may arrive as a JSON string over HTTP. Returns
    {layer_key: {"carry": bool, "overwrite": bool}} restricted to `committed_carry.LAYER_KEYS` -- an
    unknown key is dropped SILENTLY rather than throwing, so a layer that exists on one side of the
    wire but not the other cannot break the call (the alternative would make every layer addition a
    lock-step deploy). None / "" / {} -> {}, which means RATES ONLY: the exact behaviour a client that
    never learned about layers keeps getting.

    ONE coercion for BOTH carry endpoints (`cross_boq_carry.apply_sheet_carry` and
    `apply_copy_forward`), because two readers of one wire shape drift, and a drift here means the
    same payload is honoured on one carry and ignored on the other.

    WHY IT LIVES IN `pricing`: `committed_carry` (which owns LAYER_KEYS) must not import `pricing` or
    the pricing -> committed_carry -> pricing cycle closes, and `pricing` cannot import
    `cross_boq_carry` for the same reason -- while `pricing` is already the shared carry-primitives
    home `cross_boq_carry` imports from and already owns `_coerce_bool`. PURE (no DB)."""
    if isinstance(layers, str):
        try:
            layers = json.loads(layers or "{}")
        except (ValueError, TypeError):
            frappe.throw("layers must be a JSON object.", title="Invalid layers")
    layers = layers or {}
    if not isinstance(layers, dict):
        frappe.throw("layers must be an object keyed by layer.", title="Invalid layers")
    out = {}
    for key in committed_carry.LAYER_KEYS:
        choice = layers.get(key)
        if not isinstance(choice, dict):
            continue
        out[key] = {
            "carry": _coerce_bool(choice.get("carry")),
            "overwrite": _coerce_bool(choice.get("overwrite")),
        }
    return out


def _committed_sheet_docname(boq_name, sheet_name, committed_version):
    """The `BoQ Sheet` docname for one committed version of a sheet -- CURRENT OR SUPERSEDED. The
    address the version-addressed row match takes on each side. sheet_name VERBATIM (#152)."""
    return frappe.db.get_value(
        _BOQ_SHEET,
        {"boq": boq_name, "sheet_name": sheet_name, "commit_version": committed_version},
        "name",
    )


def _copy_forward_match(boq_name, sheet_name, from_version, current_version):
    """The D6 row match between two committed VERSIONS of one sheet -- the within-BoQ twin map.

    WBC S2 / ADR-0014 Amendment F R5: this REPLACED an inline raw-string exact-match with the shared
    committed-tier matcher, so the within-BoQ carry and the cross-BoQ revision carry now decide "is
    this the same row?" with ONE rule (same Excel position + same N2 description, each position unique
    per side) instead of two that differed on whitespace, case and duplicate handling.

    It calls the VERSION-ADDRESSED sibling, not `committed_excel_row_match`: within one BoQ the source
    is an older version whose nodes were frozen to is_current=0 at re-commit, which the cross-BoQ
    entry point cannot see (see `committed_carry.version_addressed_excel_row_match`).

    Within one BoQ every matched pair is (row N -> row N), because the match joins on the SAME Excel
    position -- which is why the plan and the decision wire stay keyed on the single `excel_row`."""
    return committed_carry.version_addressed_excel_row_match(
        boq_name,
        _committed_sheet_docname(boq_name, sheet_name, from_version),
        boq_name,
        _committed_sheet_docname(boq_name, sheet_name, current_version),
    )


def _copy_forward_carry_ctx(boq_name, sheet_name, from_version, current_version):
    """The layer engine's context for the WITHIN-BoQ version pair. One place builds it, so the plan
    and the write cannot describe different sheet-versions.

    Same BoQ, same sheet name, DIFFERENT versions -- the mirror image of the cross-BoQ carry's
    context (different BoQs, possibly different sheet names). The layer engine itself is blind to the
    distinction: it addresses records by (boq, sheet_name, committed_version, excel_row), and all
    three of those differ between the two sides here exactly as they do there."""
    return committed_carry.build_carry_ctx(
        source_boq=boq_name,
        source_sheet_name=sheet_name,
        source_version=from_version,
        dest_boq=boq_name,
        dest_sheet_name=sheet_name,
        dest_version=current_version,
        twin=_copy_forward_match(
            boq_name, sheet_name, from_version, current_version
        ).original_to_revised,
    )


def _copy_forward_layer_preview(boq_name, sheet_name, from_version, current_version) -> dict:
    """What each non-rate layer WOULD do, in the API's vocabulary. PURE READ -- every walk runs with
    apply=False.

    EVERY layer is planned regardless of what the user has ticked: the dialog cannot offer a choice it
    has no counts for, and a layer the user has not yet considered is exactly the one whose numbers
    they need to see. `overwrite=False` is the planning assumption (Keep is the default), so `kept`
    reports how many destination rows already hold a record; arming Overwrite moves those into
    `replaced` at apply time WITHOUT changing the total."""
    return committed_carry.walk_layers(
        _copy_forward_carry_ctx(boq_name, sheet_name, from_version, current_version),
        {key: {"carry": True, "overwrite": False} for key in committed_carry.LAYER_KEYS},
        apply=False,
    )


def _non_match_reason(excel_row, src_desc, cur_desc_by_row) -> str:
    """The human string for a source row with no twin. Three distinguishable causes, because the user
    fixes them differently -- and because a blanket "description changed" would be a lie for the last
    two (their descriptions are identical)."""
    if excel_row not in cur_desc_by_row:
        return "This row is not in the current version (moved or removed) -- not copied."
    if normalize_n2(cur_desc_by_row.get(excel_row)) != normalize_n2(src_desc):
        return "This row's description changed in the current version -- not copied."
    return (
        "This row cannot be matched unambiguously -- its description is blank, or this Excel row "
        "appears more than once on the sheet -- not copied."
    )


def _build_copy_forward_plan(boq_name, sheet_name, from_version, current_version) -> list:
    """The shared classifier (get_copy_forward_plan + apply_copy_forward both call it so the plan
    the user reviewed and the plan apply enforces are IDENTICAL -- no client trust, no drift).
    Returns the plan rows (see get_copy_forward_plan). PURE READ (no writes)."""
    # Current version: node descriptions (for the reason strings) + the restricted rate-role inverse.
    current = get_committed_rows(boq_name=boq_name, sheet_name=sheet_name)
    cur_desc_by_row = {
        r.get("source_row_number"): r.get("description") for r in (current.get("rows") or [])
    }
    rate_index = _current_rate_column_index(current.get("column_descriptors") or [])

    # Current filled cells, by (excel_row, col_letter) -- is_filled is the authoritative signal.
    cur_filled = {
        (p["excel_row"], p["col_letter"]): p
        for p in get_sheet_pricing(
            boq_name=boq_name, sheet_name=sheet_name, committed_version=current_version
        )["pricing"]
        if p.get("is_filled")
    }

    # Source version: the priced cells (the copy SOURCE) + node descriptions (for exact-match).
    src_pricing = get_sheet_pricing(
        boq_name=boq_name, sheet_name=sheet_name, committed_version=from_version
    )["pricing"]
    src_desc_by_row = {
        r.get("source_row_number"): r.get("description")
        for r in (
            get_committed_rows_at_version(
                boq_name=boq_name, sheet_name=sheet_name, committed_version=from_version
            ).get("rows")
            or []
        )
    }

    twin = _copy_forward_match(
        boq_name, sheet_name, from_version, current_version
    ).original_to_revised

    plan = []
    for p in src_pricing:
        if not p.get("is_filled"):
            continue
        excel_row = p["excel_row"]
        area = p.get("area")
        rate_kind = p.get("rate_kind")
        src_desc = src_desc_by_row.get(excel_row)
        row = {
            "excel_row": excel_row,
            "description": src_desc,
            # The DESTINATION row's own text. Under R5 a matched pair's two descriptions can differ
            # (whitespace / case), and the pricing record being written belongs to the DESTINATION
            # row -- so this, not `description`, is what the write stamps. Null on a skip.
            "dest_description": None,
            "source_rate": p.get("rate"),
            "area": area,
            "rate_kind": rate_kind,
            "outcome": _CF_SKIP,
            "skip_reason": None,
            "target_col_letter": None,
            "current_rate": None,
            "reason": None,
            "merged_into_row": None,  # the top row, on a merged_row skip only
        }
        # (1a) TWIN -- the SHARED N2 row match (R5), in place of the old raw byte-equality on
        # description. Same Excel position + same N2 description, each position unique per side; a
        # blank description never enters, and a position seen twice on either side is dropped. Within
        # one BoQ a matched pair is always (row N -> row N), so the target address is `excel_row`.
        if twin.get(excel_row) is None:
            row["skip_reason"] = "non_match"
            row["reason"] = _non_match_reason(excel_row, src_desc, cur_desc_by_row)
            plan.append(row); continue
        row["dest_description"] = cur_desc_by_row.get(excel_row)
        # (1b/1c/2/3) SHARED resolver: re-resolve the rate column by (area, rate_kind) -- NEVER the
        # bare col_letter -- + priceability re-gate + clean-vs-conflict. (Same-BOQ: the dest excel_row
        # equals the source excel_row.) The reason STRINGS stay local (context-specific phrasing).
        target_col, skip_reason, dest, top = _resolve_rate_carry_target(
            rate_index, cur_filled, boq_name, sheet_name, excel_row, current_version, area, rate_kind
        )
        if skip_reason:
            row["skip_reason"] = skip_reason
            row["merged_into_row"] = top
            row["reason"] = _CF_RESOLVER_SKIP_TEXT[skip_reason].format(top=top)  # KeyError: no text
            plan.append(row); continue
        row["target_col_letter"] = target_col
        if dest is not None:
            row["outcome"] = _CF_CONFLICT
            row["current_rate"] = dest.get("rate")
        else:
            row["outcome"] = _CF_CLEAN
        plan.append(row)
    return plan


@frappe.whitelist(methods=["POST"])
def apply_copy_forward(boq_name=None, sheet_name=None, from_version=None, decisions=None,
                       layers=None) -> dict:
    """WRITE, ATOMIC. Copy the user-selected source rates -- and any ticked non-rate LAYERS -- into the
    CURRENT committed version.
    `decisions` (a JSON string or list over HTTP) = [{excel_row, area, rate_kind, overwrite}, ...]
    -- presence in the list = "copy this cell"; `overwrite` matters ONLY for a conflict (outcome 3).

    The server RE-DERIVES every row's outcome + target column + source rate via the SHARED classifier
    (_build_copy_forward_plan) -- a client-supplied outcome / target col / rate is NEVER trusted, so a
    crafted POST cannot write a wrong column or an outcome-1 row. ONE single-editor-lock acquire on
    the current version + ONE commit; on ANY error the whole apply ROLLS BACK (no half-written copy).
    Writes reuse _write_cell_price_record (freeze-and-supersede + re-arms).

    ⚠️ AMENDMENT F R1: `layers` = {layer_key: {"carry", "overwrite"}}, restricted to
    `committed_carry.LAYER_KEYS` -- an unknown key is dropped silently so the two sides of the wire can
    learn about a layer at different times. Omitted / {} -> rates only, byte-identical to the previous
    behaviour. Layers ride the SAME transaction as the rates: one commit, one rollback, never a
    half-state. Every carried record is provenance-stamped (`carried_from_boq` = this same BoQ,
    `carried_from_version` = the source version); FORMULAS never carry, in either seam.

    ⚠️ WBC-S10 (owner ruling) REMOVES THE CATEGORY GATE FROM THIS PATH. The sequence is now:

        lock -> formulas -> acquire -> CARRY LAYERS -> rates -> commit

    (G2c had put a PRE-FLIGHT category gate before the acquire; Amendment F R2 moved it after the
    layer carry; S10 deletes it.)

    The owner's reasoning, and it is the SAME reasoning already recorded in `cross_boq_carry` for the
    revision carry: the gate exists to stop a HAND-TYPED rate landing on an uncategorised row. A copy
    moves known values from a known-good source, which is a different risk. This is NOT a reversal of
    Amendment E -- it is that same logic extended to the same-sheet copy.

    Rates still cannot be EDITED until the categories are complete. That protection lives in
    `_guard_categories_complete` on the SAVE path (`save_cell_price`) and is untouched here. A copy
    into an uncategorised destination therefore arrives with rates VISIBLE but rate editing LOCKED,
    the amber banner naming the rows still missing a category -- exactly the shape the revision carry
    already produces.

    SCOPE, and it is narrow: `save_cell_price` KEEPS the gate, and `_categories_gate_ok` itself stays
    (it is still `rate_master`'s condition). Do not "restore consistency" by re-adding it here.

    The mandatory amount-formula gate is UNAFFECTED and KEEPS PRECEDENCE -- it still runs FIRST,
    before the lock and the layers, so a formula-incomplete sheet costs one cheap read and mutates
    nothing.

    Layers run BEFORE the rate loop here, where `cross_boq_carry` runs them after. Deliberate, and
    safe: nothing couples them -- a rate write re-arms only the four COMPUTED dismissal kinds (never
    `remark`, the one kind that carries) and reconciliation choices, which never carry.

    Returns {ok, copied, conflicts_overwritten, conflicts_kept,
             skipped: {non_match, no_rate_column, merged_row, non_priceable, invalid}, layers}.
    URL: /api/method/nirmaan_stack.api.boq.wizard.pricing.apply_copy_forward"""
    if not boq_name:
        frappe.throw("boq_name is required.", title="Missing field: boq_name")
    if not sheet_name:
        frappe.throw("sheet_name is required.", title="Missing field: sheet_name")
    if from_version is None or from_version == "":
        frappe.throw("from_version is required.", title="Missing field: from_version")
    if not frappe.db.exists("BOQs", boq_name):
        frappe.throw(f"BOQs '{boq_name}' not found.", title="Not found")
    from_version = _coerce_int(from_version, "from_version")

    if isinstance(decisions, str):
        try:
            decisions = json.loads(decisions or "[]")
        except (ValueError, TypeError):
            frappe.throw("decisions must be a JSON list.", title="Invalid decisions")
    decisions = decisions or []
    if not isinstance(decisions, list):
        frappe.throw("decisions must be a list.", title="Invalid decisions")
    layers = coerce_layers(layers)  # ONE coercion, shared with the cross-BOQ carry

    current_version = frappe.db.get_value(
        _BOQ_SHEET, {"boq": boq_name, "sheet_name": sheet_name, "is_current": 1}, "commit_version"
    )
    if current_version is None:
        frappe.throw("This sheet has no current committed version to copy into.",
                     title="Nothing to copy into")
    _assert_carry_versions_distinct(boq_name, from_version, boq_name, current_version)

    # The server-side plan, keyed by (excel_row, area, rate_kind) -- the cell identity each decision
    # references. Re-derived here (NOT from the client) so apply enforces exactly what was classified.
    plan_by_cell = {
        (r["excel_row"], r["area"], r["rate_kind"]): r
        for r in _build_copy_forward_plan(boq_name, sheet_name, from_version, current_version)
    }

    summary = {
        "copied": 0,
        "conflicts_overwritten": 0,
        "conflicts_kept": 0,
        "skipped": {"non_match": 0, "no_rate_column": 0, "merged_row": 0, "non_priceable": 0,
                    "invalid": 0},
        "layers": {},
    }

    try:
        # SHEET-LEVEL gates -- checked ONCE (a locked sheet / incomplete formulas aborts the WHOLE
        # apply, nothing written). Inside the try so any throw rolls back uniformly.
        _guard_sheet_not_locked(boq_name, sheet_name, current_version)
        # The MANDATORY amount-formula gate is ABSOLUTE and owner-locked. It runs FIRST -- before the
        # lock and before any layer write -- so a formula-incomplete sheet costs one cheap read and
        # mutates nothing. It is the ONLY content gate left on this path (WBC-S10 removed the
        # category one); a locked sheet and a lock held by another user are the other two refusals.
        if not _sheet_formulas_complete(boq_name, sheet_name, current_version):
            frappe.throw(
                "Every amount column on the current version needs a declared formula before any "
                "rate can be copied. Define the missing amount formulas first.",
                title="Formulas incomplete",
            )
        # ONE single-editor-lock acquire on the CURRENT version for the whole batch -- taken BEFORE
        # the layer writes (R2), so every write in this transaction is made under the lock.
        acquire_or_refresh(
            boq_name, sheet_name, current_version, frappe.session.user, now_datetime()
        )

        # THE NON-RATE LAYERS (Amendment F R1), on the SAME transaction as the rates. `walk_layers` is
        # the SHARED dispatch the cross-BOQ carry uses, so a layer cannot be planned one way here and
        # applied another way there -- and the classification-freeze guard inside
        # `carry_category_layer` (the ONLY one on that path) is inherited rather than duplicated.
        if layers:
            summary["layers"] = committed_carry.walk_layers(
                _copy_forward_carry_ctx(boq_name, sheet_name, from_version, current_version),
                layers,
                apply=True,
            )
        for d in decisions:
            if not isinstance(d, dict):
                summary["skipped"]["invalid"] += 1
                continue
            try:
                excel_row = _coerce_int(d.get("excel_row"), "excel_row")
            except Exception:
                summary["skipped"]["invalid"] += 1
                continue
            key = (excel_row, d.get("area"), d.get("rate_kind"))
            r = plan_by_cell.get(key)
            if r is None:
                summary["skipped"]["invalid"] += 1  # decision references no real source cell
                continue
            if r["outcome"] == _CF_SKIP:
                summary["skipped"][r["skip_reason"]] += 1  # NEVER written (server-enforced)
                continue
            # outcome 2 (clean) or 3 (conflict). A conflict writes ONLY when overwrite is asserted.
            if r["outcome"] == _CF_CONFLICT and not _coerce_bool(d.get("overwrite")):
                summary["conflicts_kept"] += 1
                continue
            # Resolve the CURRENT node (exists -- the row matched) + write via the shared core (no
            # per-cell commit). The re-resolved target col, the SOURCE rate, the source area/
            # rate_kind, and the DESTINATION row's description -- under R5's N2 match the two
            # spellings can differ, and this record is the destination row's cell (the cross-BoQ
            # carry writes `dest_description` for the same reason).
            node = _resolve_committed_cell(boq_name, sheet_name, excel_row, current_version)
            _write_cell_price_record(
                node["name"], boq_name, sheet_name, excel_row, r["target_col_letter"],
                current_version, float(r["source_rate"] or 0.0),
                r["area"], r["rate_kind"], r["dest_description"],
            )
            if r["outcome"] == _CF_CONFLICT:
                summary["conflicts_overwritten"] += 1
            else:
                summary["copied"] += 1

        frappe.db.commit()  # ONE commit for the whole batch
    except Exception:
        frappe.db.rollback()  # ATOMIC -- a mid-batch failure leaves NOTHING written
        raise

    summary["ok"] = True
    return summary
