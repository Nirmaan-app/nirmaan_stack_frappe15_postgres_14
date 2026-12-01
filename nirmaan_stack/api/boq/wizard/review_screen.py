"""
BoQ review screen -- helpers + whitelisted endpoints (Slice A / B2a).

Public API (unit-testable helpers):
  resolve_effective(row) -> dict
  check_structural_integrity(rows) -> list[dict]
  append_edit_log_entry(existing_log, field, from_val, to_val, user) -> list
  _compute_advisory_flags(rows) -> list [Slice B2a]

Public API (endpoints):
  get_review_rows(boq_name, sheet_name) -> dict          [GET-capable]
  save_review_edit(boq_name, sheet_name, row_index, field, value) -> dict  [POST]
  mark_sheet_parsed_check_done(boq_name, sheet_name, confirm=False) -> dict [POST]
  get_structural_breaks(boq_name, sheet_name) -> dict    [GET-capable; extended B2a]

Layer-separation principle:
  human_classification / human_parent are the HUMAN layer.
  They NEVER overwrite the parser's classification / parent_index.
  Effective value = human override (if set) else parser value (human > parser).
  ai_* fields are deferred to a later slice (C7); model leaves room but builds nothing yet.
"""
from __future__ import annotations

import json
from typing import Any

import frappe
from frappe.utils import create_batch, now_datetime

from nirmaan_stack.api.boq.wizard import draft_lock

from nirmaan_stack.services.boq_parser.classifier import (
    RowClassification,
    _AMOUNT_ROLE_TO_KIND,
    _RATE_ROLE_TO_KIND,
)
from nirmaan_stack.api.boq.wizard.update_sheet_draft import (
    _guard_sheet_not_parsing,
    get_boq_work_packages,
)
# DUAL-AI (ADR-0003): Gemini enable flag lives in Document AI Settings (NOT the
# Claude BOQ Upload Review AI Settings). Read it perm-bypassing via the shared
# extraction settings reader -- get_review_rows surfaces gemini_enabled from it.
from nirmaan_stack.services.extraction.files import get_boq_classifier_settings
# S3 (revision needs-review): the status value the affirm endpoint and the finalize gate both key
# on. `reasons` is a zero-import leaf, so a module-level import is cycle-safe -- unlike
# `review_carry`, which this module still imports lazily inside functions.
from nirmaan_stack.services.boq_revision.reasons import NEEDS_REVIEW


# ---------------------------------------------------------------------------
# Allowed edit fields (save_review_edit)
# ---------------------------------------------------------------------------

_VALID_CLASSIFICATIONS: frozenset[str] = frozenset(rc.value for rc in RowClassification)

# Classes a human may ASSIGN as an edit/restructure TARGET (the "TO" of a
# human_classification change). STRICT SUBSET of _VALID_CLASSIFICATIONS (Slice
# 1b-alpha): subtotal_marker and header_repeat are parser-only DETECTIONS -- they
# remain valid FROM states and reads (the full vocab above) but can never be set
# manually. Used by BOTH save_review_edit's human_classification path and
# save_review_restructure. Do NOT remove _VALID_CLASSIFICATIONS -- FROM/reads use it.
_ASSIGNABLE_CLASSIFICATIONS: frozenset[str] = frozenset({
    "line_item", "preamble", "note", "spacer",
})

# S6 F6 (S5 DEF-06, owner V3-2 / Q-d): the REVIEW screen may also set "Subtotal" -- a missed subtotal
# could not be fixed. Used ONLY by save_review_edit's and save_review_restructure's target checks.
# The shared set above stays as it is (the template paths import it and still refuse subtotal), and
# header_repeat stays parser-only everywhere.
_REVIEW_ASSIGNABLE_CLASSIFICATIONS: frozenset[str] = _ASSIGNABLE_CLASSIFICATIONS | {"subtotal_marker"}

# EA-6a slice 2. The note class is deliberately declared HERE and not added to
# commit_validation's taxonomy block: that module owns the classes the COMMIT branches on
# (priceable vs grid-only), and "note" is neither -- it is the class whose ATTACHMENT this
# slice governs. commit_pipeline imports it from here alongside resolve_effective.
_NOTE_CLS: str = "note"

_HUMAN_FIELDS: frozenset[str] = frozenset({"human_classification", "human_parent"})
_VALUE_FIELDS: frozenset[str] = frozenset({
    "qty_total",
    "rate_supply",
    "rate_install",
    "rate_combined",
    "amount_total",
    "amount_supply",
    "amount_install",
})
# Plain Data (text) scalar fields editable inline (Slice C-v2b). These are stored
# verbatim as strings -- NOT coerced through float() like _VALUE_FIELDS. Blank
# string clears to None (mirrors the numeric blank-clear). description and
# row_notes are deliberately NOT here -- they stay read-only.
_TEXT_FIELDS: frozenset[str] = frozenset({"unit", "make_model"})
_ALLOWED_EDIT_FIELDS: frozenset[str] = _HUMAN_FIELDS | _VALUE_FIELDS | _TEXT_FIELDS

# Per-area JSON fields editable inline (Slice C-v2d; amount made nested in Slice 2b).
# These are NOT scalar fields -- each is a dict keyed by area name. A per-area edit is
# addressed by the `area` (+ `rate_subkey` for nested fields) params on save_review_edit,
# NOT through _ALLOWED_EDIT_FIELDS (which gates the flat-field path). Shapes:
#   qty_by_area    -- FLAT one-hop  {area: float}
#   rate_by_area   -- NESTED two-hop {area: {supply_rate, install_rate, combined_rate}}
#   amount_by_area -- NESTED two-hop {area: {supply, install, total}}  (Slice 2b)
# The wire param + edit-log key for the inner hop is `rate_subkey` for BOTH nested fields
# (reused generically; for amount it carries the amount kind -- an accepted, pre-existing
# naming misnomer logged as Phase-4 naming debt, NOT renamed in this slice).
# Both shapes round-trip through doc.save() with a BARE dict assign (no json.dumps).
# C-v2d-fix: the sent `area` is validated against the SHEET'S defined areas
# (sheet_config.area_dimensions), NOT this row's existing dict keys. A defined-but-empty
# area is a valid value-edit target -- the key is CREATED if absent. Only an UNDEFINED
# area (or a sheet with no area_dimensions) is rejected. Blank value -> 0.0 with the key
# kept (never deleted -- deleting a key is a structure change, not a value edit).
_FLAT_AREA_FIELDS: frozenset[str] = frozenset({"qty_by_area"})
_RATE_AREA_FIELD = "rate_by_area"
_AMOUNT_AREA_FIELD = "amount_by_area"
# NESTED two-hop per-area fields {area: {kind: float}} -- the write + validation branches
# key on membership HERE, not on a literal field name (Slice 2b).
_NESTED_AREA_FIELDS: frozenset[str] = frozenset({_RATE_AREA_FIELD, _AMOUNT_AREA_FIELD})
_AREA_JSON_FIELDS: frozenset[str] = _FLAT_AREA_FIELDS | _NESTED_AREA_FIELDS
# Legal inner subkeys per nested field -- reuse the parser's authoritative maps, do NOT
# re-copy. rate kinds = {supply_rate, install_rate, combined_rate}; amount kinds =
# {supply, install, total}.
_LEGAL_RATE_SUBKEYS: frozenset[str] = frozenset(_RATE_ROLE_TO_KIND.values())
_LEGAL_AMOUNT_SUBKEYS: frozenset[str] = frozenset(_AMOUNT_ROLE_TO_KIND.values())
# Per-field legal-subkey selection for the nested per-area write/validation path.
_NESTED_FIELD_LEGAL_SUBKEYS: dict[str, frozenset[str]] = {
    _RATE_AREA_FIELD: _LEGAL_RATE_SUBKEYS,
    _AMOUNT_AREA_FIELD: _LEGAL_AMOUNT_SUBKEYS,
}

# Per-row human-only remark cap (Slice C-v2c). Enforced in save_review_remark on
# both sides (frontend live-counter + this hard guard). The remarks field is a
# Small Text column; the cap is code-enforced (Small Text has no DB length).
_REMARK_MAX_LEN = 250

# edit_log is a list-JSON field on BoQ Review Row (Slice A addition).
# Like the 4 list-JSON fields in parse_run._LIST_JSON_FIELDS, it must be
# pre-serialized via json.dumps() before doc.insert() / doc.save().
# This constant is the authoritative record of that requirement for this module.
_EDIT_LOG_FIELD = "edit_log"

# The 4 parser-output list-JSON fields that must be re-serialized before doc.save()
# in _apply_and_save_row_edit (save_review_edit / save_review_restructure). The parser
# stores these as JSON *strings* (parse_run._LIST_JSON_FIELDS json.dumps() before insert),
# but frappe.get_doc() HYDRATES a JSON field back into a Python list on load -- and
# get_valid_dict rejects a Python list for a JSON field on save. So every edit must
# re-serialize them before doc.save(). edit_log is handled separately (rebuilt in full
# above the save call).
# MUST stay in sync with parse_run._LIST_JSON_FIELDS: description_parts_raw (MC-2,
# c99ffff0) was registered at the write + read boundaries but was MISSING here, so any
# edit re-save of a row carrying it threw "Value for Description Parts Raw cannot be a
# list" -- added below.
_RESAVE_LIST_JSON_FIELDS: frozenset[str] = frozenset({
    "attached_notes", "classifier_warnings",
    "preamble_candidate_signals",
    "description_parts_raw",
})

# JSON fields returned as parsed Python objects in get_review_rows responses
_JSON_LIST_FIELDS: frozenset[str] = frozenset({
    "attached_notes", "classifier_warnings",
    "preamble_candidate_signals", "edit_log",
    # MC-2: list of (col_letter, header_label, cell_text) triples -> list set,
    # NOT the dict set (append_notes_raw). Round-trips as list-of-lists on read.
    "description_parts_raw",
})
_JSON_DICT_FIELDS: frozenset[str] = frozenset({
    "qty_by_area", "amount_by_area", "rate_by_area", "append_notes_raw",
})

# ---------------------------------------------------------------------------
# Column-descriptor constants (_build_column_descriptors)
# ---------------------------------------------------------------------------

# Roles that produce no direct display column in the review screen.
# NOTE (append-to-notes-as-columns slice): `append_to_notes` was REMOVED from this
# set -- it now emits one display column per mapped append-column (in original Excel
# position) via the explicit branch in _build_column_descriptors. `ignore` and
# `reference_images` stay non-display.
_NON_DISPLAY_ROLES: frozenset[str] = frozenset({"ignore", "reference_images"})

# Maps singleton (non-by-area) ColumnRoles to their BoQ Review Row field names.
_SINGLETON_ROLE_TO_FIELD: dict[str, str] = {
    "sl_no": "sl_no_value",
    "description": "description",
    "unit": "unit",
    "make_model": "make_model",
    "row_notes": "row_notes",
    "qty_total": "qty_total",
    "rate_supply": "rate_supply",
    "rate_install": "rate_install",
    "rate_combined": "rate_combined",
    "amount_supply": "amount_supply",
    "amount_install": "amount_install",
    "amount_total": "amount_total",
}


# ---------------------------------------------------------------------------
# Advisory flag constants (Slice B2a)
# ---------------------------------------------------------------------------

# Canonical reason text per flag type.  These are FIXED phrases -- do not
# paraphrase.  The parser flag (type="parser") carries review_reason verbatim
# instead of a canonical override, and the classifier_warning flag carries the
# row's classifier_warnings notes joined verbatim.
_FLAG_REASONS: dict[str, str] = {
    "orphan": "Line item with no parent group — check its parenting.",
}

# Fields required by get_structural_breaks beyond the minimal integrity set.
# These are fetched in the extended endpoint for advisory flag computation.
# Exactly the fields the surviving flags read: parser reads
# needs_classification_review + review_reason (+ parser_classification, to stay silent on a row
# Claude re-typed); classifier_warning reads
# classifier_warnings. Orphan now resolves effective values from the minimal
# integrity fields (already in the base field list), so it needs no extra fields.
_ADVISORY_EXTRA_FIELDS: tuple[str, ...] = (
    "needs_classification_review", "review_reason", "classifier_warnings", "parser_classification",
)

# ---------------------------------------------------------------------------
# Internal utilities
# ---------------------------------------------------------------------------

def _get(row: Any, key: str) -> Any:
    """Uniform field access for Frappe Document objects, frappe._dict, or plain dicts."""
    if isinstance(row, dict):
        return row.get(key)
    return getattr(row, key, None)


def _parse_json_fields(d: dict) -> dict:
    """Parse any JSON string fields to Python objects in-place. Returns the dict."""
    for field in _JSON_LIST_FIELDS | _JSON_DICT_FIELDS:
        val = d.get(field)
        if isinstance(val, str) and val:
            try:
                d[field] = json.loads(val)
            except (ValueError, TypeError):
                pass
    return d


def _chain_has_cycle(row_index: int, rows_by_idx: dict[int, dict]) -> bool:
    """
    True if following effective_parent_index from row_index eventually loops back.

    Uses the 'seen set' approach: if we encounter any already-visited row_index
    while walking up the parent chain, a cycle exists. Starting with row_index in
    the seen set means we detect the specific case where the chain loops back to
    the starting row.
    """
    seen: set[int] = {row_index}
    row = rows_by_idx.get(row_index)
    if row is None:
        return False
    cur = row.get("effective_parent_index")
    while cur is not None:
        if cur in seen:
            return True
        seen.add(cur)
        nxt = rows_by_idx.get(cur)
        if nxt is None:
            break
        cur = nxt.get("effective_parent_index")
    return False


# ---------------------------------------------------------------------------
# Public helpers
# ---------------------------------------------------------------------------

def resolve_effective(row: Any) -> dict:
    """
    Compute effective field values using the three-layer chain: human > AI-accepted > parser.

    Accepts a Frappe Document, frappe._dict, or a plain dict.

    Layer precedence (Phase 4 P4-1): the AI layer slots BETWEEN human and parser.
    It applies ONLY when ai_suggestion_status == "Accepted"; a None / "" / "Pending" /
    "Rejected" status ignores the ai_suggested_* fields entirely. The human layer always
    wins when present, so this never weakens any existing human-override behaviour.

      effective_classification:
        1. human_classification (non-empty)                 -> human
        2. ai_suggested_classification (status Accepted, set) -> AI
        3. classification                                    -> parser
      effective_parent_index (four-layer precedence, AI-2d):
        1. human_is_root truthy                               -> None (human root)
        2. human_parent >= 0                                  -> human row-override
        3. ai_suggested_is_root (status Accepted)             -> None (AI root)
        4. ai_suggested_parent >= 0 (status Accepted)         -> AI parent
        5. parent_index_norm                                 -> parser

    -1 sentinel convention (parent_index, human_parent, ai_suggested_parent):
      -1 means "no parent / no override / no suggestion". Frappe coerces Int None -> 0 on
      insert and 0 is a valid row index, so None cannot be used as a sentinel at the DB
      boundary. The worker (flatten_resolved_row) writes -1 for root rows; save_review_edit
      writes -1 when human_parent is cleared; the AI service writes -1 for "no suggestion".
      A value >= 0 (incl. 0) is a real value at every layer.
      has_human_parent (Check field) is RETIRED -- the -1-vs-(>=0) distinction carries the
      "is there an override?" meaning unambiguously.

    Returns both effective values and the raw stored values (parent_index, human_parent,
    and the three echoed ai_* fields may be -1/None at the DB layer) so the frontend can
    render the original / suggested / effective values alongside each other.
    has_human_parent is NOT included in the returned dict (field retired).
    """
    classification = _get(row, "classification")
    human_classification = _get(row, "human_classification") or None  # coerce "" -> None
    parent_index = _get(row, "parent_index")
    human_parent = _get(row, "human_parent")
    human_is_root = _get(row, "human_is_root")
    # AI layer (Phase 4 P4-1): only consulted when ai_suggestion_status == "Accepted".
    ai_suggestion_status = _get(row, "ai_suggestion_status")
    ai_suggested_classification = _get(row, "ai_suggested_classification")
    ai_suggested_parent = _get(row, "ai_suggested_parent")
    ai_suggested_is_root = _get(row, "ai_suggested_is_root")
    ai_accepted = ai_suggestion_status == "Accepted"

    # --- effective_classification: human > AI-accepted > parser ---
    if human_classification:
        effective_classification = human_classification
    elif ai_accepted and ai_suggested_classification:
        effective_classification = ai_suggested_classification
    else:
        effective_classification = classification

    # --- effective_parent_index: human-root > human-parent > AI-accepted > parser ---
    # Human-root override (Slice 1b-alpha, Option B): human_is_root is a SEPARATE Check
    # field, orthogonal to human_parent -- it does NOT touch the -1 sentinel value space
    # (agreement #54). When set, the row is effective-root regardless of any AI suggestion
    # or parser parent_index. The consistency invariant (human_is_root=1 => human_parent=-1)
    # is enforced at the write chokepoint (_apply_and_save_row_edit).
    if human_is_root:
        effective_parent_index = None
    else:
        # Translate -1 (and None) to Python None for tree/cycle/orphan logic.
        # UNCHANGED -- the -1 sentinel doctrine is untouched.
        parent_index_norm = None if parent_index in (None, -1) else parent_index
        human_parent_norm = None if human_parent in (None, -1) else human_parent
        ai_parent_norm = None if ai_suggested_parent in (None, -1) else ai_suggested_parent
        # human_parent_norm is not None covers the real-override case, including human_parent=0.
        # Precedence: human_parent > ai_suggested_is_root > ai_suggested_parent > parser.
        # ai_suggested_is_root (AI-2d) is a SEPARATE Check (like human_is_root), orthogonal to
        # the -1 sentinel: when an Accepted suggestion flags root, the row is effective-root
        # regardless of ai_suggested_parent. This is what makes a root suggestion representable
        # (ai_suggested_parent = -1 now means ONLY "no parent-index suggestion", never root).
        if human_parent_norm is not None:
            effective_parent_index = human_parent_norm
        elif ai_accepted and ai_suggested_is_root:
            effective_parent_index = None
        elif ai_accepted and ai_parent_norm is not None:
            effective_parent_index = ai_parent_norm
        else:
            effective_parent_index = parent_index_norm

    return {
        "classification": classification,
        "parent_index": parent_index,
        "human_classification": human_classification,
        "human_parent": human_parent,
        "human_is_root": 1 if human_is_root else 0,
        "effective_classification": effective_classification,
        "effective_parent_index": effective_parent_index,
        # AI layer raw values echoed for the frontend (None when not set).
        "ai_suggestion_status": ai_suggestion_status,
        "ai_suggested_classification": ai_suggested_classification,
        "ai_suggested_parent": ai_suggested_parent,
        "ai_suggested_is_root": 1 if ai_suggested_is_root else 0,
    }


def check_structural_integrity(rows: list[dict]) -> list[dict]:
    """
    Check the CYCLE structural break of a parsed sheet using EFFECTIVE values.

    Operates on a list of row dicts; each must contain at least:
      row_index, source_row_number, classification, human_classification,
      parent_index, human_parent.

    ONE check (operates on EFFECTIVE values from resolve_effective):
      CYCLE -- following effective_parent_index from any row eventually loops back to
               that same row.

    The structural ERRORS #7 (a sub-heading not under a higher-level section heading)
    and #8 (an item under a non-heading row) are NOT computed here -- they come from the
    SHARED commit validators (commit_validation.structural_errors_for_sheet) so the review
    screen and the real commit can never diverge (S2 commit-preflight). The old
    LINE_ITEM_AS_PARENT check was REMOVED -- and as of the 2026-08-19 narrowing the shared
    #8 no longer covers item-under-item at all: an item may now sit under another ITEM, and
    #8 catches only an item filed under a note / subtotal marker / repeated header.

    ORPHAN (a line_item with no effective parent group) is NOT a structural break --
    it is a soft, dismissable advisory flag only (see _compute_advisory_flags). Such a
    row simply falls through here producing no break.

    Returns a list of CYCLE break records (empty list = clean); does NOT modify input rows.
    """
    # Build effective-resolved lookup indexed by row_index
    rows_by_idx: dict[int, dict] = {}
    eff_entries: list[dict] = []

    for row in rows:
        row_index = _get(row, "row_index")
        if row_index is None:
            continue  # skip rows without a valid index
        source_row_number = _get(row, "source_row_number")
        eff = resolve_effective(row)
        entry = {
            "row_index": row_index,
            "source_row_number": source_row_number,
            **eff,
        }
        rows_by_idx[row_index] = entry
        eff_entries.append(entry)

    breaks: list[dict] = []

    for entry in eff_entries:
        row_index = entry["row_index"]
        source_row_number = entry["source_row_number"]

        # CYCLE: following parent chain from this row eventually loops back to it.
        # (_chain_has_cycle short-circuits to False for a parentless row, so no guard.)
        if _chain_has_cycle(row_index, rows_by_idx):
            breaks.append({
                "type": "cycle",
                "row_index": row_index,
                "source_row_number": source_row_number,
                "reason": "following parent chain from this row creates a cycle",
            })

    return breaks


def append_edit_log_entry(
    existing_log: list | str | None,
    field: str,
    from_val: Any,
    to_val: Any,
    user: str,
    reason: str = None,
    area: str = None,
    rate_subkey: str = None,
) -> list:
    """
    Append one edit entry to the log and return the new log list.

    existing_log may be a Python list, a JSON-encoded string, or None (empty log).
    The caller is responsible for json.dumps() before save (list-JSON field rule).

    Entry shape: {field, from, to, by, at, reason[, area][, rate_subkey]}

    reason (Slice C-v1) is an OPTIONAL free-text note captured per edit. The key
    is always present in the entry for a uniform shape; its value is None when no
    reason was supplied.

    area / rate_subkey (Slice C-v2d) are OPTIONAL structured sub-keys for per-area
    edits (qty_by_area / amount_by_area / rate_by_area). They are added to the entry
    ONLY when supplied -- flat-field entries omit them entirely, so old entries stay
    valid. rate_subkey appears only for rate_by_area edits.
    """
    if existing_log is None:
        log: list = []
    elif isinstance(existing_log, str):
        try:
            log = list(json.loads(existing_log))
        except (ValueError, TypeError):
            log = []
    else:
        log = list(existing_log)  # shallow copy -- do not mutate caller's list

    entry = {
        "field": field,
        "from": from_val,
        "to": to_val,
        "by": user,
        "at": frappe.utils.now(),
        "reason": reason,
    }
    # Slice C-v2d: structured sub-keys -- added only when present (flat entries omit them).
    if area is not None:
        entry["area"] = area
    if rate_subkey is not None:
        entry["rate_subkey"] = rate_subkey
    log.append(entry)
    return log


# ---------------------------------------------------------------------------
# Advisory flag helpers (Slice B2a)
# ---------------------------------------------------------------------------

def _compute_advisory_flags(rows: list[dict]) -> list[dict]:
    """
    Compute advisory flags for all rows using EFFECTIVE values.

    Three sources:
      classifier_warning -- (i) the row's classifier_warnings notes joined into a
          single reason verbatim.  classifier_warnings may arrive as a JSON STRING
          (get_structural_breaks fetches rows via frappe.db.get_all, which does NOT
          JSON-parse) or as a Python list (unit tests).  Both shapes are handled;
          None/""/[] / bad JSON -> no flag.
      orphan -- (ii) a line_item with no effective parent group, computed
          INDEPENDENTLY here via resolve_effective (it is NOT a structural break --
          it is a soft, dismissable advisory only).
      parser -- (iii) needs_classification_review is truthy; reason = review_reason
          verbatim (no canonical override).

    Canonical reasons are pinned in _FLAG_REASONS; parser + classifier_warning
    reasons are verbatim.  Returns a flat list of flag dicts (multiple flags per
    row are separate entries).
    """
    flags: list[dict] = []

    for row in rows:
        row_index = _get(row, "row_index")
        if row_index is None:
            continue
        source_row_number = _get(row, "source_row_number")

        # Flag (i): classifier_warning -- surface the row's classifier_warnings notes.
        # Tolerate both wire shapes: a JSON STRING (frappe.db.get_all does not parse
        # JSON fields) or a Python list (unit tests).  Bad JSON / non-list -> skip.
        raw_notes = _get(row, "classifier_warnings")
        notes: list = []
        if isinstance(raw_notes, str):
            if raw_notes:
                try:
                    parsed = json.loads(raw_notes)
                    if isinstance(parsed, list):
                        notes = parsed
                except (ValueError, TypeError):
                    notes = []
        elif isinstance(raw_notes, list):
            notes = raw_notes
        # Suppress the parser-derived classifier_warning once a human has reclassified
        # the row: classifier_warnings is a STORED field a human edit does NOT rewrite
        # (only a re-parse does), so it becomes stale noise after an override. A blank
        # human_classification ("" / None) leaves the flag live -- 'not _get(...)' covers both.
        if notes and not _get(row, "human_classification"):
            flags.append({
                "type": "classifier_warning",
                "row_index": row_index,
                "source_row_number": source_row_number,
                "reason": " · ".join(str(n) for n in notes),
            })

        # Flag (ii): orphan -- a line_item with no effective parent group.
        # Computed INDEPENDENTLY here (not a structural break); preambles/other
        # non-line_item rows with no parent are valid top-level groups -- not flagged.
        eff = resolve_effective(row)
        if (
            eff["effective_classification"] == "line_item"
            and eff["effective_parent_index"] is None
        ):
            flags.append({
                "type": "orphan",
                "row_index": row_index,
                "source_row_number": source_row_number,
                "reason": _FLAG_REASONS["orphan"],
            })

        # Flag (iii): parser needs_classification_review -- verbatim reason.
        # Suppress once a human has reclassified the row: needs_classification_review +
        # review_reason are STORED parser fields a human edit does NOT rewrite (only a
        # re-parse does), so they become stale noise after a classification override. A
        # blank human_classification ("" / None) leaves the flag live -- 'not _get(...)'
        # covers both. NOTE: only a CLASSIFICATION override suppresses; a parenting-only
        # override (human_parent / human_is_root) does NOT set human_classification, so
        # it correctly leaves this flag live.
        # S4a (owner ruling R24): also silent on a row Claude surely re-typed. The reason is
        # about the type the PARSER gave (the only one is "priced_preamble_with_children"), and
        # that type is no longer the row's: review_flags.apply_sure_changes wrote Claude's into
        # `classification` and kept the parser's in `parser_classification`. No human type is
        # stored on such a row, so the test above cannot see it. A revert returns the row to
        # parser + Claude, so the warning stays hidden after one.
        needs_review = _get(row, "needs_classification_review")
        review_reason = _get(row, "review_reason")
        parser_type = _get(row, "parser_classification")
        re_typed = bool(parser_type) and parser_type != _get(row, "classification")
        if (needs_review and review_reason and not _get(row, "human_classification")
                and not re_typed):
            flags.append({
                "type": "parser",
                "row_index": row_index,
                "source_row_number": source_row_number,
                "reason": review_reason,
            })

    return flags


# ---------------------------------------------------------------------------
# Column descriptor builder
# ---------------------------------------------------------------------------

def _build_column_descriptors(sheet_config: dict | None) -> list:
    """
    Build a declarative column_descriptors list from a sheet's sheet_config blob.

    Each descriptor encodes how the frontend should resolve a mapped column's value
    from a BoQ Review Row:
      col         -- Excel column letter (the column_role_map key)
      role        -- raw ColumnRole string
      area        -- area name for by-area roles, else null
      value_field -- top-level BoQ Review Row field to read
      value_key   -- dict key within value_field for by-area fields, else null
      rate_subkey -- inner key within rate_by_area[area] for rate_*_by_area roles, else null

    Non-display roles (append_to_notes, ignore, reference_images) are excluded.
    Unknown roles are skipped silently.
    Returns [] when sheet_config is absent or has no column_role_map.

    Sorted by Excel column order: (len(col), col) -- shorter-then-lexical.
    """
    if not sheet_config:
        return []
    column_role_map = sheet_config.get("column_role_map") or {}
    if not column_role_map:
        return []

    # Letter -> human header label (may be absent/empty). The parser keys
    # append_notes_raw via column_headers.get(col_letter, col_letter) -- header text
    # when mapped, else the bare Excel letter (classifier.py). A per-area-append
    # descriptor must use the SAME resolution for its value_key so the frontend
    # resolveDescriptorValue walk (row["append_notes_raw"][value_key]) finds the value.
    column_headers = sheet_config.get("column_headers") or {}

    descriptors = []
    for col, entry in column_role_map.items():
        if not isinstance(entry, dict):
            continue
        role = entry.get("role")
        area = entry.get("area")

        if not role or role in _NON_DISPLAY_ROLES:
            continue

        if role in _SINGLETON_ROLE_TO_FIELD:
            descriptors.append({
                "col": col,
                "role": role,
                "area": None,
                "value_field": _SINGLETON_ROLE_TO_FIELD[role],
                "value_key": None,
                "rate_subkey": None,
            })
        elif role == "qty":
            descriptors.append({
                "col": col,
                "role": role,
                "area": area,
                "value_field": "qty_by_area",
                "value_key": area,
                "rate_subkey": None,
            })
        elif role in _AMOUNT_ROLE_TO_KIND:
            # Per-area amount roles (field-set Slice 2a): nested amount_by_area[area][kind].
            # Mirrors the rate branch; the generic third-hop key reuses `rate_subkey`
            # (resolveDescriptorValue walks it generically) -> here it carries the amount
            # kind ("supply"/"install"/"total"), not a rate kind.
            descriptors.append({
                "col": col,
                "role": role,
                "area": area,
                "value_field": "amount_by_area",
                "value_key": area,
                "rate_subkey": _AMOUNT_ROLE_TO_KIND[role],
            })
        elif role in _RATE_ROLE_TO_KIND:
            descriptors.append({
                "col": col,
                "role": role,
                "area": area,
                "value_field": "rate_by_area",
                "value_key": area,
                "rate_subkey": _RATE_ROLE_TO_KIND[role],
            })
        elif role == "append_to_notes":
            # Per-column captured note (append-to-notes-as-columns slice). One display
            # column per mapped append-column, in original Excel position (the :649 sort
            # interleaves it). value_field is the kept storage dict `append_notes_raw`;
            # value_key is column_headers.get(col, col) -- the SAME header-else-letter
            # key the parser used to store the note (classifier.py), so the one-hop
            # frontend walk resolves it whether or not headers are mapped. area is null
            # (append columns are never area-scoped). rate_subkey null (one-hop).
            descriptors.append({
                "col": col,
                "role": role,
                "area": None,
                "value_field": "append_notes_raw",
                "value_key": column_headers.get(col, col),
                "rate_subkey": None,
            })
        # else: unknown role -- skip silently

    descriptors.sort(key=lambda d: (len(d["col"]), d["col"]))
    return descriptors


def _get_sheet_area_dimensions(boq_name: str, sheet_name: str) -> list[str]:
    """
    Read a sheet's DEFINED area names from its saved sheet_config blob.

    Returns sheet_config["area_dimensions"] as a list[str], or [] when the sheet
    draft / sheet_config is absent, unparseable, or carries no area_dimensions.

    This is the authoritative source the per-area edit guard validates against
    (C-v2d-fix) -- NOT a row's existing dict keys. sheet_name is matched VERBATIM
    (the #152 trailing-space landmine -- never strip). Mirrors the get_value pattern
    in get_review_rows (parent / parenttype / sheet_name).
    """
    raw_config = frappe.db.get_value(
        "BoQ Sheet Draft",
        {"parent": boq_name, "parenttype": "BOQs", "sheet_name": sheet_name},
        "sheet_config",
    )
    if isinstance(raw_config, str) and raw_config:
        try:
            cfg = json.loads(raw_config)
        except (ValueError, TypeError):
            return []
    elif isinstance(raw_config, dict):
        cfg = raw_config
    else:
        return []
    dims = cfg.get("area_dimensions")
    return dims if isinstance(dims, list) else []


# ---------------------------------------------------------------------------
# Read-only freeze (Slice D1): a sheet at "Finalized" rejects all writes
# ---------------------------------------------------------------------------

# The frozen status + the single read-only message surfaced by every write endpoint.
# One constant so the four guards (and any future write path) throw an IDENTICAL
# message -- the frontend surfaces it verbatim via getFrappeError. The mark/unmark
# endpoints also compare against THIS const (no bare literals) so the status name
# has a single definition site (A1 rename).
_SHEET_FINALIZED = "Finalized"
_FROZEN_WRITE_MESSAGE = (
    "This sheet is marked 'Finalized' and is read-only. "
    "Un-mark it to make changes."
)


def _get_sheet_wizard_status(boq_name: str, sheet_name: str) -> str | None:
    """
    Return the wizard_status of the BoQ Sheet Draft child row for
    (boq_name, sheet_name), or None when no such row exists.

    Same filter pattern mark_sheet_parsed_check_done / _get_sheet_area_dimensions
    use (parent / parenttype / sheet_name). sheet_name is matched VERBATIM
    (the #152 trailing-space landmine -- never strip).
    """
    return frappe.db.get_value(
        "BoQ Sheet Draft",
        {"parent": boq_name, "parenttype": "BOQs", "sheet_name": sheet_name},
        "wizard_status",
    )


def _guard_sheet_not_frozen(boq_name: str, sheet_name: str) -> None:
    """
    Block any write to a sheet marked "Finalized" (Slice D1 read-only freeze).

    Called in every BoQ Review Row write endpoint (save_review_edit,
    save_review_restructure, save_review_remark, dismiss_row_flags) immediately
    after the BOQs-exists guard and BEFORE any doc-locate / validation / write,
    so a frozen sheet short-circuits before doing any work. The freeze is additive:
    a sheet NOT at "Finalized" passes through unchanged (backwards-compat).
    """
    if _get_sheet_wizard_status(boq_name, sheet_name) == _SHEET_FINALIZED:
        frappe.throw(_FROZEN_WRITE_MESSAGE, title="Sheet is read-only")


# ---------------------------------------------------------------------------
# Standing-override detection + block-then-revert guard (ADR-0006, R3a)
# ---------------------------------------------------------------------------
# A row carries a "standing override" when it is NOT at the parser baseline: an
# accepted AI suggestion (Claude OR Gemini) OR a manual human edit. An AI apply is
# allowed ONLY on a baseline row; on a row with any standing override the apply is
# BLOCKED (the user must explicitly Revert to parser first). This replaces the
# prior auto-revert-the-other-provider behaviour: an apply never silently overwrites
# any standing decision.

_BLOCK_THEN_REVERT_MESSAGE = (
    "Revert this row to parser before applying an AI suggestion."
)


def _row_has_override(row: Any) -> bool:
    """True iff `row` carries a STANDING override (it is NOT at the parser baseline).

    A standing override is ANY of:
      - an accepted Claude suggestion  (ai_suggestion_status == "Accepted")
      - an accepted Gemini suggestion  (gemini_suggestion_status == "Accepted")
      - a manual human edit:
          * human_classification set, OR
          * a real human_parent override (>= 0 -- the -1 sentinel means "no override"), OR
          * human_is_root set.

    `row` may be a Frappe Document, frappe._dict, or a plain dict (read via _get).
    This is the single signal: get_review_rows ships it as `has_override` (the frontend
    disables Apply + shows the unified Revert), and the accept endpoints throw on it.
    """
    if _get(row, "ai_suggestion_status") == "Accepted":
        return True
    if _get(row, "gemini_suggestion_status") == "Accepted":
        return True
    if _get(row, "human_classification"):
        return True
    hp = _get(row, "human_parent")
    if hp is not None and hp >= 0:
        return True
    if _get(row, "human_is_root"):
        return True
    return False


def _guard_row_at_parser_baseline(boq_name: str, sheet_name: str, row_index: int) -> None:
    """Throw a ValidationError if the target row carries a standing override (ADR-0006).

    An AI apply (accept_ai_suggestion / accept_gemini_suggestion / the with-children accept
    path of save_review_restructure) is allowed ONLY on a baseline row. The user must first
    Revert to parser (revert_to_parser) to clear any standing AI acceptance OR manual edit.
    Reads the minimal override-deciding fields directly so the guard is cheap. sheet_name
    VERBATIM (#152)."""
    row = frappe.db.get_value(
        "BoQ Review Row",
        {"boq": boq_name, "sheet_name": sheet_name, "row_index": row_index},
        ["ai_suggestion_status", "gemini_suggestion_status",
         "human_classification", "human_parent", "human_is_root"],
        as_dict=True,
    )
    if row and _row_has_override(row):
        frappe.throw(_BLOCK_THEN_REVERT_MESSAGE, title="Revert to parser first")


def _guard_not_merged_rows(boq_name: str, sheet_name: str, row_indexes: list[int],
                           refused: str = "Its type and parent cannot be changed.") -> None:
    """Refuse a change to a merged row (spec #1773, #1788), naming its top row; `refused` says what
    cannot be done (its type and parent, a review remark, or a cell value: owner, #1773).

    A merged row is a Note under its merge's top row, decided by the parse from the client's
    workbook (`merged_into_row`), so no review edit, restructure or AI accept may change it.
    Called before any row is written (a draft lock taken earlier in the request rolls back with
    the throw); sheet_name VERBATIM (#152)."""
    merged = frappe.get_all(
        "BoQ Review Row",
        filters={"boq": boq_name, "sheet_name": sheet_name,
                 "row_index": ["in", list(row_indexes)], "merged_into_row": [">", 0]},
        fields=["source_row_number", "merged_into_row"],
        order_by="row_index asc",
        limit=1,
    )
    if merged:
        row, top = merged[0].source_row_number, merged[0].merged_into_row
        frappe.throw(
            f"Row {row} is merged with row {top} in the client's file, so it stays a Note under "
            f"row {top}. {refused}",
            title="Merged row",
        )


# ---------------------------------------------------------------------------
# Shared row-write helper (save-inside / commit-outside)
# ---------------------------------------------------------------------------

def _boq_origin_is_template(boq_name: str) -> bool:
    """True iff the BoQ was created from a template (origin == 'template').

    The single home for the A2 quantity-rule scope: a per-area / total QUANTITY cannot be
    negative, and every selected line_item must carry a valid quantity before finalize.
    Both rules are TEMPLATE-ORIGIN ONLY so the upload flow -- where a parsed qty may
    legitimately be negative under the locked 'negative qty IS valid qty-bearing'
    convention (priceability.isNonZeroNum / pricing._is_nonzero_qty) -- stays byte-identical.
    """
    return frappe.db.get_value("BOQs", boq_name, "origin") == "template"


def _template_line_item_qty_gap(row: dict) -> bool:
    """A2 finalize backstop: True iff a template line_item row's quantity is INVALID.

    Invalid = missing/zero total (all areas empty), a negative total, or ANY negative
    per-area value. The save path (_apply_and_save_row_edit) blocks negative ENTRY; this
    catches values that slipped in via seeding / import / older data so a finalized
    (= committable) sheet never carries a bad quantity. `not qty_total` preserves the
    original all-empty gate (0 / None -> gap); a non-numeric total is treated as a gap.
    """
    qt = row.get("qty_total")
    if not qt:
        return True
    try:
        if float(qt) < 0:
            return True
    except (ValueError, TypeError):
        return True
    qba = row.get("qty_by_area")
    if isinstance(qba, str) and qba:
        try:
            qba = json.loads(qba)
        except (ValueError, TypeError):
            qba = None
    if isinstance(qba, dict):
        for v in qba.values():
            try:
                if float(v) < 0:
                    return True
            except (ValueError, TypeError):
                continue
    return False


# EA-6a slice 2: the columns rebuild_attached_notes_blobs reads, per doctype. BoQ Template Row
# has NO human override layer (no human_parent / human_is_root / human_classification columns),
# and frappe.db.get_all raises on an unknown field -- so the two lists cannot be merged.
# resolve_effective tolerates the absent keys and falls through to the parser layer.
_ATTACH_ROW_FIELDS: dict = {
    "BoQ Review Row": [
        "name", "row_index", "description", "classification", "human_classification",
        "parent_index", "human_parent", "human_is_root",
    ],
    "BoQ Template Row": [
        "name", "row_index", "description", "classification", "parent_index",
    ],
}


def rebuild_attached_notes_blobs(
    doctype: str,
    base_filters: dict,
    parent_indexes,
    overlay: dict = None,
) -> dict:
    """Recompute `attached_notes` on the named parent rows from the rows pointing at them.

    EA-6a slice 2 (C1 / C2b). THE REVIEW-TIER BLOB IS DISPLAY DATA; the authority is the
    DERIVED value computed at commit (commit_pipeline C3). This helper keeps the display tier
    honest so a reviewer sees their re-parent immediately, and so the C4 warning stays quiet
    on rows nobody has desynchronised.

    IT KEYS ON THE EFFECTIVE PARENT + EFFECTIVE CLASSIFICATION -- deliberately the SAME two
    things `commit_pipeline._derive_attached_notes` keys on, so the display tier and the
    authoritative commit tier agree BY CONSTRUCTION rather than by two implementations that
    happen to match.

    IT DOES **NOT** KEY ON `attached_to_index`, and that is load-bearing. That field's 0 means
    "not attached", so a note whose parent is `row_index` **0** is indistinguishable from an
    unattached one -- keying on it silently DROPPED the text of every note parented to row 0
    (caught by test_relabel_into_note_joins_the_parents_blob). `attached_to_index` is still
    written and returned as display metadata; it is simply not the source of truth here. The
    documented sentinel limit therefore affects the POINTER only, never the text.

    ORDER IS LOAD-BEARING: within one parent the notes are emitted in row_index order, because
    hierarchy._notes_text pipe-joins the list and the parser pins that order.

    Doctype-parametric via _ATTACH_ROW_FIELDS: `BoQ Review Row` carries the human override
    layer, `BoQ Template Row` does not. resolve_effective tolerates the missing human_* keys
    (absent -> None -> falls through to the parser layer), so ONE resolution serves both.

    Args:
      doctype:       "BoQ Review Row" or "BoQ Template Row".
      base_filters:  sheet scoping, e.g. {"boq": ..., "sheet_name": ...} (sheet_name VERBATIM, #152).
      parent_indexes: iterable of row_index values whose blob must be recomputed. None entries
                     are skipped (a master-bucket note has no parent row to write).
      overlay:       {row_index: {"parent": int|None, "is_note": bool, "description": str}} --
                     IN-MEMORY state not yet saved (the row currently being edited). Its
                     entries REPLACE whatever the DB says for those row_index values.

    Writes with frappe.db.set_value(json.dumps(...)): a targeted column write, which is the
    documented way past the list-valued-JSON `doc.save()` wall for these fields.

    Returns {parent_index: [note text, ...]} for the parents it wrote (test-friendly).
    """
    targets = {p for p in (parent_indexes or []) if p is not None}
    if not targets:
        return {}

    rows = frappe.db.get_all(
        doctype,
        filters=dict(base_filters),
        fields=_ATTACH_ROW_FIELDS[doctype],
        order_by="row_index asc",
    )

    overlay = overlay or {}
    by_parent: dict = {t: [] for t in targets}
    for r in rows:
        ri = r.get("row_index")
        ov = overlay.get(ri)
        if ov:
            is_note, parent = ov["is_note"], ov["parent"]
            desc = ov["description"] or ""
        else:
            eff = resolve_effective(r)
            is_note = eff["effective_classification"] == _NOTE_CLS
            parent = eff["effective_parent_index"]
            desc = r.get("description") or ""
        # Only a NOTE contributes text, and only to a parent we were asked to rebuild.
        # `parent` is in the -1/None space here, so 0 is a REAL parent -- no sentinel clash.
        if is_note and parent is not None and parent in by_parent:
            by_parent[parent].append(desc)

    # Resolve each target row_index to its docname, then write the recomputed blob.
    name_by_index = {r.get("row_index"): r.get("name") for r in rows}
    for parent_index, notes in by_parent.items():
        name = name_by_index.get(parent_index)
        if not name:
            continue  # parent row no longer exists (e.g. it was the deleted row)
        frappe.db.set_value(
            doctype, name, "attached_notes", json.dumps(notes), update_modified=False
        )
    return by_parent


def _apply_and_save_row_edit(
    doc,
    boq_name: str,
    sheet_name: str,
    field: str,
    value,
    area: str = None,
    rate_subkey: str = None,
    reason: str = None,
    user: str = None,
    set_root: bool = False,
):
    """
    Apply ONE field-change to an already-loaded BoQ Review Row doc, append the
    edit-log entry, stamp provenance, re-serialize the list-JSON siblings, and
    SAVE the doc. Does NOT commit -- the caller owns the single trailing commit.

    set_root (Slice 1b-alpha, Option B) applies ONLY to field="human_parent": when
    True it writes the human-root override (human_is_root=1 AND human_parent=-1, case
    c) instead of a row override. human_is_root is a SEPARATE Check field orthogonal
    to human_parent -- the -1 sentinel value space is UNCHANGED. This helper is the
    single chokepoint that enforces the consistency invariant (root and a real parent
    override can never coexist): every human_parent write here also sets human_is_root.

    This is the shared write path for save_review_edit (single row) and
    save_review_restructure (batch reclassify + reparent). The save-inside /
    commit-outside split is the atomicity boundary: under one request transaction,
    N per-row saves all roll back if a later row throws, and the caller's single
    frappe.db.commit() makes the batch all-or-nothing.

    What this helper does NOT do (callers own it, BEFORE calling): per-call argument
    validation; the human_classification assignable-vocab check; the human_parent
    self-parent / target-exists / cycle-guard (whole-sheet, and for the batch endpoint
    whole-batch -- it cannot be per-row); the doc LOAD; and the commit. The helper
    assumes its inputs are already validated.

    Field application mirrors the certified save_review_edit block exactly:
      - per-area path (area non-empty): read-modify-write the JSON dict, validate the
        area against sheet_config.area_dimensions (C-v2d-fix), set one cell (blank ->
        0.0, key kept); rate_by_area is the two-hop nested case (rate_subkey).
      - flat path (area None): human_classification / human_parent (-1 sentinel for a
        cleared parent) / text (unit, make_model, verbatim) / numeric (float()).

    Returns (from_val, to_val).
    """
    if user is None:
        user = frappe.session.user
    area_provided = area is not None and area != ""
    # EA-6a slice 2: pre-edit effective snapshot for the attachment hook. Stays None for the
    # per-area path and every non-structural field, which is what switches the hook off.
    _eff_before_attach = None

    # --- Capture from-value (EFFECTIVE value before edit) + apply the edit ---

    if area_provided:
        # Per-area JSON write (Slice C-v2d): read-modify-write the dict, set ONE cell.
        current = getattr(doc, field, None)
        if isinstance(current, str) and current:
            try:
                current = json.loads(current)
            except (ValueError, TypeError):
                current = {}
        if not isinstance(current, dict):
            current = {}
        # C-v2d-fix: validate the sent area against the SHEET'S defined areas
        # (sheet_config.area_dimensions), NOT this row's existing dict keys. Setting a
        # value on a defined-but-empty area is a legitimate value edit (the key is
        # created below if absent); only an UNDEFINED area is a structure error.
        # sheet_name passed verbatim (#152).
        area_dimensions = _get_sheet_area_dimensions(boq_name, sheet_name)
        if not area_dimensions:
            frappe.throw(
                "This sheet has no defined areas; per-area values cannot be edited.",
                title="No defined areas",
            )
        if area not in area_dimensions:
            frappe.throw(
                f"Area '{area}' is not a defined area for this sheet.",
                title="Unknown area",
            )
        # Blank value -> 0.0 (key kept); non-blank coerced to float.
        if value is None or value == "":
            new_val = 0.0
        else:
            try:
                new_val = float(value)
            except (ValueError, TypeError):
                frappe.throw(
                    f"Value for '{field}' must be a number.", title="Invalid value"
                )
        # A2 negative-qty guard: a per-area QUANTITY cannot be negative (template origin
        # only; rate_by_area / amount_by_area + the upload flow are untouched). See
        # _boq_origin_is_template for the scope rationale.
        if field == "qty_by_area" and new_val < 0 and _boq_origin_is_template(boq_name):
            frappe.throw("Quantity cannot be negative.", title="Invalid quantity")
        if field in _NESTED_AREA_FIELDS:
            # Two-hop nested: <field>[area][rate_subkey] -- rate_by_area or amount_by_area
            # (Slice 2b). Locate/create the inner dict, set ONE kind, leave the area's
            # other kinds + the other areas intact (the B2 anti-corruption guarantee).
            inner = current.get(area)
            if not isinstance(inner, dict):
                inner = {}
            from_val = inner.get(rate_subkey)
            inner[rate_subkey] = new_val
            current[area] = inner
        else:
            # One-hop flat: qty_by_area[area].
            from_val = current.get(area)
            current[area] = new_val
        # Bare dict assign -- Frappe auto-serializes the JSON column on save (proven).
        setattr(doc, field, current)
        # A2 multi-area (template origin ONLY): keep qty_total = sum(qty_by_area) so the read-only
        # Total column, the STRICT finalize gate (qty_total>0), and commit's node.qty stay correct.
        # Upload multi-area is untouched (origin != "template" -> its parsed qty_total is
        # authoritative; sum-of-areas is informational). Rides the single doc.save() below.
        if field == "qty_by_area" and _boq_origin_is_template(boq_name):
            doc.qty_total = sum(
                float(v) for v in current.values() if isinstance(v, (int, float))
            )
        to_val = new_val
    else:
        # --- Flat-field path (capture from-value, then apply) ---
        # EA-6a slice 2: the attachment hook below needs BOTH the pre-edit classification and
        # the pre-edit parent (a re-LABEL changes the class while the parent stays put, and a
        # re-PARENT the reverse), so snapshot the whole effective dict rather than just the
        # one value from_val needs. Only for the two human structural fields; every other
        # field leaves it None and the hook is skipped entirely.
        if field == "human_classification":
            _eff_before_attach = resolve_effective(doc)
            from_val = _eff_before_attach["effective_classification"]
        elif field == "human_parent":
            _eff_before_attach = resolve_effective(doc)
            from_val = _eff_before_attach["effective_parent_index"]
        else:
            from_val = getattr(doc, field, None)

        if field in _HUMAN_FIELDS:
            if field == "human_parent":
                # -1 = no override; >= 0 = real override (incl. 0 = parent is row 0).
                # value was already validated as int or None by the caller.
                # Slice 1b-alpha consistency invariant (THE chokepoint -- no caller can
                # produce a contradictory row):
                #   set_root=True -> human_is_root=1 AND human_parent=-1   (case c, root)
                #   value >= 0    -> human_parent=value AND human_is_root=0 (case a)
                #   value is None -> human_parent=-1 AND human_is_root=0    (case b, clear)
                # human_is_root and a real human_parent override can NEVER coexist.
                if set_root:
                    doc.human_is_root = 1
                    doc.human_parent = -1
                else:
                    doc.human_parent = -1 if value is None else value
                    doc.human_is_root = 0
            else:
                setattr(doc, field, value)
        elif field in _TEXT_FIELDS:
            # Text field (unit / make_model): store the string verbatim -- NO float()
            # coercion (the numeric path below would reject text). Blank string clears
            # to None, matching the numeric blank-clear behaviour.
            if value is None or value == "":
                setattr(doc, field, None)
            else:
                setattr(doc, field, value)
        else:
            # Value field: convert to float or clear to None
            if value is None or value == "":
                setattr(doc, field, None)
            else:
                try:
                    _fval = float(value)
                except (ValueError, TypeError):
                    frappe.throw(
                        f"Value for '{field}' must be a number.", title="Invalid value"
                    )
                # A2 negative-qty guard: single-area Total Quantity cannot be negative
                # (template origin only; other value fields + the upload flow untouched).
                if field == "qty_total" and _fval < 0 and _boq_origin_is_template(boq_name):
                    frappe.throw("Quantity cannot be negative.", title="Invalid quantity")
                setattr(doc, field, _fval)
        to_val = value

    # --- Append edit log entry ---

    existing_log = getattr(doc, _EDIT_LOG_FIELD, None)
    if isinstance(existing_log, str) and existing_log:
        try:
            existing_log = json.loads(existing_log)
        except (ValueError, TypeError):
            existing_log = []
    elif not existing_log:
        existing_log = []

    new_log = append_edit_log_entry(
        existing_log, field, from_val, to_val, user, reason,
        area=area if area_provided else None,
        rate_subkey=rate_subkey if area_provided else None,
    )
    # edit_log is a list-JSON field -- must be pre-serialized before save
    setattr(doc, _EDIT_LOG_FIELD, json.dumps(new_log))

    doc.edited_by = user
    doc.edited_at = frappe.utils.now()

    # C-flag-dismissal (decision 3a): any data edit RE-OPENS the row's advisory flags.
    # This is the single chokepoint for save_review_edit AND save_review_restructure, so
    # clearing here covers both. A REMARK does NOT funnel through here (save_review_remark
    # uses a direct set_value bypass) -- a remark must NOT re-open the dismissal.
    doc.flags_dismissed = 0
    doc.flags_dismissed_by = None
    doc.flags_dismissed_at = None

    # AI-3c-2a invalidation (rule c-ii): a later human_classification / human_parent edit
    # discards any AI-accept revert snapshot. Clear THIS row's own snapshot; and if this row
    # is a moved child (ai_snapshot_owner >= 0 -- -1 is the "not a child" sentinel; Frappe
    # coerces an unset Int to 0, hence the explicit >= 0 guard, NOT truthiness), clear the
    # OWNER row's snapshot and this child's back-pointer.
    # ORDERING NOTE (load-bearing): this chokepoint ALSO runs during an AI-accept's own
    # human writes -- but each accept path writes its snapshot LAST (after every helper call),
    # so the clear here is harmless during the accept; the snapshot is (re)written afterward.
    if field in ("human_classification", "human_parent"):
        doc.ai_accept_snapshot = None
        owner = getattr(doc, "ai_snapshot_owner", None)
        if owner is not None and owner >= 0:
            frappe.db.set_value(
                "BoQ Review Row",
                {"boq": boq_name, "sheet_name": sheet_name, "row_index": owner},
                "ai_accept_snapshot", None,
            )
            doc.ai_snapshot_owner = -1
        # AI-3c-2b (R6): a later classification/parent edit OVERRIDES the AI's structural
        # decision (the AI only ever suggests class/parent), so an ACCEPTED row is now a HUMAN
        # edit, not an AI acceptance -- clear ai_suggestion_status so the Status column stops
        # reading "AI Accepted" (it checks == "Accepted" before isEdited, so a falsy status
        # falls through to "Edited"). GATED on the CURRENT status being "Accepted": a Pending
        # (or Rejected) suggestion has NOT been applied, so a manual class/parent edit must
        # leave it untouched -- this preserves the restructure cancel-safety contract (a manual
        # restructure on a Pending-suggestion row must not change ai_suggestion_status; R4).
        # ORDERING (load-bearing, same self-clear territory as the snapshot clear above): both
        # accept paths flip ai_suggestion_status = "Accepted" LAST, in their flip block AFTER
        # every helper call, and revert flips to "Pending" LAST -- so this in-flight clear is
        # harmless during an accept/revert (their final flip wins). value/text/per-area edits
        # never enter this block, so they leave an AI-accepted row reading "AI Accepted".
        if doc.ai_suggestion_status == "Accepted":
            doc.ai_suggestion_status = None

        # ============================================================================
        # DUAL-AI (ADR-0003) -- GEMINI additions. ADDITIVE-ONLY: these three writes
        # MIRROR the Claude logic above for the gemini_* namespace, GATED on the same
        # human_classification / human_parent fields. They do NOT touch any ai_* state.
        #
        # R3a / ADR-0006 (block-then-revert): the prior asymmetry is RETIRED. An AI apply
        # can no longer stack on top of a standing acceptance or a manual edit -- the accept
        # endpoints throw _BLOCK_THEN_REVERT_MESSAGE on any overridden row, so every accept
        # is captured against a clean parser baseline and every revert lands on parser. There
        # is no "restore to a prior manual edit" branch and no cross-provider pre-revert; the
        # one escape hatch is the unified revert_to_parser. The clears below remain because a
        # manual human_classification / human_parent edit is itself a standing change that
        # supersedes any AI status (it clears here, then is reverted via the unified
        # affordance); each accept path re-flips its status LAST, so this in-flight clear is
        # harmless during an accept/revert.
        #
        # (1) Clear THIS row's gemini accept-revert snapshot; if this row is a moved
        #     gemini child (gemini_snapshot_owner >= 0 -- -1 is the "not a child"
        #     sentinel, Frappe coerces unset Int -> 0, hence the explicit >= 0 guard),
        #     clear the OWNER row's gemini snapshot + this child's gemini back-pointer.
        #     Mirrors the ai_accept_snapshot invalidation above.
        doc.gemini_accept_snapshot = None
        g_owner = getattr(doc, "gemini_snapshot_owner", None)
        if g_owner is not None and g_owner >= 0:
            frappe.db.set_value(
                "BoQ Review Row",
                {"boq": boq_name, "sheet_name": sheet_name, "row_index": g_owner},
                "gemini_accept_snapshot", None,
            )
            doc.gemini_snapshot_owner = -1
        # (2) A manual class/parent edit (or a Claude accept routed through here) OVERRIDES
        #     Gemini's structural decision -> a gemini-Accepted row is no longer a Gemini
        #     acceptance. Clear gemini_suggestion_status so the badge stops reading "Gemini
        #     Accepted". GATED on the CURRENT status being "Accepted" (a Pending/Rejected
        #     gemini suggestion is untouched), mirroring the ai_suggestion_status clear above.
        #     ORDERING (load-bearing): accept_gemini_suggestion flips the status to "Accepted"
        #     LAST and revert flips to "Pending" LAST (both AFTER every helper call), so this
        #     in-flight clear is harmless during a gemini accept/revert -- their final flip wins.
        if getattr(doc, "gemini_suggestion_status", None) == "Accepted":
            doc.gemini_suggestion_status = None
        # (3) chosen_source -- set ENTIRELY here from the `reason` string, so neither
        #     accept_ai_suggestion / revert_ai_acceptance (Nitesh's, untouched) nor the
        #     gemini endpoints need to set it. Only a human_classification / human_parent
        #     edit changes it (this block); value/text/per-area edits never enter here, so
        #     they leave chosen_source as-is (same gating as the override-clears-status rule).
        #       reason has "Gemini" + "accepted"  -> "gemini"
        #       reason has "AI"     + "accepted"  -> "claude"
        #       reason has "reverted"             -> baseline: "manual" if a human override
        #                                            REMAINS after the restore, else "parser"
        #       otherwise (a genuine manual save_review_edit / restructure) -> "manual"
        _reason = reason or ""
        if "Gemini" in _reason and "accepted" in _reason:
            doc.chosen_source = "gemini"
        elif "AI" in _reason and "accepted" in _reason:
            doc.chosen_source = "claude"
        elif "reverted" in _reason:
            # A revert restores baseline. The human layer was just rewritten on `doc`
            # (this very call): if a human override REMAINS (a human_classification or a
            # real human_parent / human_is_root), the baseline IS a prior manual edit
            # ("manual"); otherwise the row falls back to the parser ("parser").
            _has_human = bool(doc.human_classification) or (
                doc.human_parent is not None and doc.human_parent >= 0
            ) or bool(doc.human_is_root)
            doc.chosen_source = "manual" if _has_human else "parser"
        else:
            doc.chosen_source = "manual"

        # (4) S3 AUTO-AFFIRM. Setting a classification or a parent IS the confirmation a
        #     `Needs Review` row was waiting for -- demanding a separate "Looks OK" tick after
        #     the reviewer has actively answered would be busywork, and it would leave the
        #     finalize gate blocking on rows that are demonstrably handled.
        #
        #     Gated to THIS branch on purpose, which is the whole point: a VALUE edit (qty /
        #     unit / rate / per-area) never reaches here, so fixing a quantity does NOT affirm
        #     the row. That is a deliberate DIVERGENCE from `flags_dismissed`, which any data
        #     edit re-opens -- a quantity fix says nothing about classification either way.
        #
        #     A revert routes through here too (reason "reverted to parser") and would wrongly
        #     affirm; `revert_to_parser` therefore clears the affirmation in its final
        #     normalize write, which lands after every helper call.
        if getattr(doc, "revision_carry_status", None) == NEEDS_REVIEW:
            doc.revision_reviewed = 1
            doc.revision_reviewed_by = user
            doc.revision_reviewed_at = frappe.utils.now()

    # ------------------------------------------------------------------------------
    # EA-6a slice 2 (C1): NOTE ATTACHMENT FOLLOWS THE REVIEWER'S RE-PARENT.
    #
    # THE DEFECT THIS CLOSES: re-parenting a note moved only its parent. Its
    # attached_to_index and -- the part that reached the AI engines -- the note TEXT stayed
    # on the OLD parent's attached_notes blob, so a reviewer's correction was silently
    # discarded downstream.
    #
    # This is the ONE chokepoint for all seven human_parent endpoints (save_review_edit,
    # save_review_restructure, revert_to_parser, accept/revert x ai + gemini), so hooking it
    # here covers every one by construction -- including revert_to_parser, which clears the
    # override and therefore lands the note back on the PARSER parent's blob with no
    # special-casing.
    #
    # TWO TRIGGERS (C1 + C6). Owner ruling E2 -- a re-LABEL is "not a rare case":
    #   C1  human_parent   -- a row that IS a note moves to a different parent.
    #   C6a human_classification -- a row BECOMES a note: its text joins its parent's blob.
    #   C6b human_classification -- a row STOPS being a note: its text leaves the old blob.
    # A classification change that never touches "note" on either side rebuilds NOTHING.
    #
    # Both are the SAME operation viewed from different sides -- "which parent's blob should
    # contain this row's text, before and after?" -- which is why one trigger expression and
    # one rebuild call serve both rather than two parallel branches.
    # ------------------------------------------------------------------------------
    if _eff_before_attach is not None:
        _eff_after = resolve_effective(doc)
        _was_note = _eff_before_attach["effective_classification"] == _NOTE_CLS
        _is_note = _eff_after["effective_classification"] == _NOTE_CLS
        _old_parent = _eff_before_attach["effective_parent_index"]
        _new_parent = _eff_after["effective_parent_index"]

        # ONE trigger covers BOTH shapes (C1 re-parent, C6 re-label). The row must be a note
        # on at least one side of the edit AND something that decides attachment must have
        # actually moved -- so a no-op re-parent, and any classification change that never
        # touches "note" (line_item <-> preamble <-> spacer), rebuild NOTHING.
        _attachment_moved = (_was_note != _is_note) or (_old_parent != _new_parent)
        if (_was_note or _is_note) and _attachment_moved:
            # Keep attached_to_index in its OWN sentinel space (0 = unattached); do NOT unify
            # it with the -1 space. A root/cleared parent unattaches, and so does a row that
            # has just STOPPED being a note (C6b) -- it owns no attachment any more.
            doc.attached_to_index = (
                _new_parent if (_is_note and _new_parent is not None) else 0
            )
            # Rebuild only the blobs that can have changed: the parent the row was attached
            # to while it WAS a note, and the parent it is attached to now that it IS one.
            # A side the row was not a note on contributes nothing and is skipped.
            _touched = []
            if _was_note:
                _touched.append(_old_parent)
            if _is_note:
                _touched.append(_new_parent)
            rebuild_attached_notes_blobs(
                "BoQ Review Row",
                {"boq": boq_name, "sheet_name": sheet_name},  # sheet_name VERBATIM (#152)
                _touched,
                # This doc is not saved yet, so the DB still holds its OLD state.
                overlay={
                    doc.row_index: {
                        "is_note": _is_note,
                        "parent": _new_parent,
                        "description": doc.description,
                    }
                },
            )

    # Defect 1 fix: frappe.get_doc() loads JSON list fields as Python lists.
    # Frappe's get_valid_dict rejects Python lists for JSON fieldtype on save.
    # Pre-serialize them (guard prevents double-encoding already-string values).
    for _f in _RESAVE_LIST_JSON_FIELDS:
        _v = getattr(doc, _f, None)
        if isinstance(_v, list):
            setattr(doc, _f, json.dumps(_v))

    doc.save(ignore_permissions=True)
    return from_val, to_val


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@frappe.whitelist()
def get_review_rows(boq_name: str = None, sheet_name: str = None) -> dict:
    """
    Return BoQ Review Rows for (boq_name, sheet_name) with effective values + work packages
    + a declarative column_descriptors list compiled from the sheet's sheet_config.

    @frappe.whitelist() bare -- GET-capable (mirrors get_boq_work_packages style).

    Rows are ordered by row_index (stable 0-based parse order within the sheet).
    JSON fields are returned as parsed Python objects (lists/dicts, not strings).

    Returns:
      {
        "rows": [
          {<all BoQ Review Row fields>,
           "effective_classification": ...,
           "effective_parent_index": ...,
           "effective_level": ...},   # ADR-0009: derived preamble nesting depth;
                                      # None (JSON null) for every non-preamble.
          ...
        ],
        "work_packages": ["WH-001", ...],   # list for this sheet only
        "column_descriptors": [             # Slice B1.1a: one entry per mapped display column
          {
            "col": "A",                     # Excel column letter
            "role": "sl_no",                # raw ColumnRole
            "area": null,                   # area name for by-area roles, else null
            "value_field": "sl_no_value",   # BoQ Review Row field to read
            "value_key": null,              # dict key for by-area fields, else null
            "rate_subkey": null,            # inner key for rate_by_area, else null
          },
          ...
        ]
      }
    """
    if not boq_name:
        frappe.throw("boq_name is required.", title="Missing field: boq_name")
    if not sheet_name:
        frappe.throw("sheet_name is required.", title="Missing field: sheet_name")
    if not frappe.db.exists("BOQs", boq_name):
        frappe.throw(f"BOQs '{boq_name}' not found.", title="Not found")

    all_fields = [
        "name", "boq", "sheet_name",
        "source_row_number", "row_index", "classification", "level",
        # Spec #1773: the top Excel row a merged row sits below (0 = not merged).
        "merged_into_row",
        "parent_index", "path", "attached_to_index", "attached_notes",
        "promoted_from_line_item", "preamble_level_override", "preamble_candidate_score",
        "preamble_candidate_signals", "needs_classification_review", "review_reason",
        "sl_no_value", "description", "unit", "make_model", "is_rate_only",
        "qty_total", "qty_by_area",
        "rate_supply", "rate_install", "rate_combined", "rate_by_area",
        "amount_total", "amount_supply", "amount_install", "amount_by_area",
        "row_notes", "append_notes_raw", "description_parts_raw",
        "classifier_warnings", "is_synthetic",
        # ADR-0013 (Create-from-Template T10): per-row selection flag (1 = deselected). The
        # template-flow review screen renders a checkbox from it; inert on upload BoQs (all 0).
        "is_excluded",
        # human-edit layer (Slice A) + human-root override (Slice 1b-alpha)
        "human_classification", "human_parent", "human_is_root",
        "edit_log", "edited_by", "edited_at",
        # human-only annotation (Slice C-v2c) -- NOT an edit; never sets edited_at
        "remarks",
        # Revised-BoQ review carry (S5a/S5b, #1102/#1103). Stamped by the post-parse merge on a
        # revision sheet's matched-content rows (Matched/New/Ambiguous); blank on every
        # upload/template row -> the frontend Status column + delta panel stay inert off a revision.
        "revision_carry_status",
        # S3: the needs-review diagnosis + the reviewer's affirmation. All blank/0 off a revision,
        # so the frontend's red treatment and Looks OK column stay inert there.
        "revision_review_reason",
        "revision_shift_delta",
        "revision_shift_anchor",
        "revision_reviewed",
        # C-flag-dismissal: per-row "Looks OK" acknowledgment (NOT an edit; row stays
        # "Original"). Rides the row payload so the frontend can render the dismissed
        # marker + derive the "N total -- C cleared" summary; no new endpoint.
        "flags_dismissed", "flags_dismissed_by", "flags_dismissed_at",
        # AI suggestion layer (AI-3a read path). ALL 8 ai_* fields must be fetched here.
        # CORRECTION (AI-3a-fix): the four status/suggestion fields below are NOT echoed for
        # free -- resolve_effective READS them from the fetched row (d) and only re-emits what
        # it read, so omitting them from all_fields made d lack them -> the echo wrote None ->
        # the frontend AI Rec badges never rendered. They must be in all_fields.
        "ai_suggestion_status", "ai_suggested_classification",
        "ai_suggested_parent", "ai_suggested_is_root",
        # The remaining three (confidence x2, explanation) are display-only -- NOT read by
        # resolve_effective, so they only ever arrived via all_fields. (ai_suggested_level is
        # no longer surfaced -- the AI pass stopped emitting a level; commit derives it.)
        "ai_classification_confidence", "ai_parent_confidence",
        "ai_explanation",
        # AI-3c-2a: fetched ONLY to derive the revert_available boolean below. The raw blob
        # (pre-accept internal state) is DROPPED from the payload -- never shipped to the client.
        "ai_accept_snapshot",
        # ---- DUAL-AI (ADR-0003) -- GEMINI fields. ADDITIVE-ONLY. ----
        # resolve_effective does NOT read or echo any gemini_* field (it is Claude-only),
        # so ALL gemini display fields must be fetched here to reach the frontend.
        "gemini_suggestion_status", "gemini_suggested_classification",
        "gemini_suggested_parent", "gemini_suggested_is_root",
        "gemini_classification_confidence", "gemini_parent_confidence",
        "gemini_explanation",
        # chosen_source -- the audit-only "winning" Source (parser/claude/gemini/manual).
        "chosen_source",
        # Fetched ONLY to derive gemini_revert_available below; the raw blob is DROPPED
        # from the payload -- never shipped to the client (mirrors ai_accept_snapshot).
        "gemini_accept_snapshot",
        # S3 (ADR-0033) review flags: the "Looks OK" mark, and the parser's own type of a row
        # Claude surely re-typed. The latter is read for the flags and DROPPED from the payload:
        # to the user the parsed result IS parser + Claude (owner ruling R6).
        "ai_flags_ok", "ai_flags_ok_at", "parser_classification",
    ]

    raw_rows = frappe.db.get_all(
        "BoQ Review Row",
        filters={"boq": boq_name, "sheet_name": sheet_name},
        fields=all_fields,
        order_by="row_index asc",
    )

    rows = []
    for r in raw_rows:
        d = dict(r)
        _parse_json_fields(d)
        d.update(resolve_effective(d))
        # AI-3c-2a: ship a presence boolean; DROP the raw pre-accept snapshot blob.
        d["revert_available"] = bool(d.pop("ai_accept_snapshot", None))
        # DUAL-AI (ADR-0003): same treatment for the gemini snapshot blob -- ship a
        # presence boolean, DROP the raw blob from the payload.
        d["gemini_revert_available"] = bool(d.pop("gemini_accept_snapshot", None))
        # R3a / ADR-0006: the SINGLE block-then-revert signal. True iff the row is NOT at
        # the parser baseline -- an accepted AI suggestion (Claude OR Gemini) OR a manual
        # human override. The frontend disables both providers' Apply on a row with
        # has_override and shows the unified "Revert to parser"; revert_to_parser clears it.
        d["has_override"] = _row_has_override(d)
        rows.append(d)

    # ADR-0009: ship the DERIVED preamble level (effective_level) so the client ParentChain
    # can render level chips. This is the SAME whole-sheet derivation that feeds the #7
    # validator + the commit pipeline, so validation/commit/display can never disagree.
    # Lazy (function-level) import avoids the module-level cycle -- commit_validation imports
    # resolve_effective from THIS module at load (same pattern as get_structural_breaks'
    # structural_errors_for_sheet import).
    from nirmaan_stack.api.boq.wizard.commit_validation import derive_effective_levels
    # Each row dict already carries effective_classification + effective_parent_index (merged
    # from resolve_effective above) + row_index + source_row_number, so it serves as BOTH the
    # `d` and the `eff` of the (d, eff) pair derive_effective_levels expects. Built over ALL
    # rows (no spacer drop) so every row_index has a levels_by_idx entry. consistency_warnings
    # are ignored here -- validation owns them.
    node_rows = [(d, d) for d in rows]
    levels_by_idx, _consistency_warnings = derive_effective_levels(node_rows)
    for d in rows:
        # COMPUTED value: preamble -> derived nesting depth (>=1); any non-preamble -> None
        # (JSON null). Do NOT coerce to 0 -- the stored Int `level` column is 0 for a
        # non-preamble, but effective_level is the computed value, which is None.
        d["effective_level"] = levels_by_idx.get(d.get("row_index"))

    # Work-package join: reuse get_boq_work_packages and pick this sheet.
    # Calling the Python function directly (not via HTTP) -- the @whitelist decorator
    # does not prevent direct calls; it only adds HTTP-routing on top.
    all_wps = get_boq_work_packages(boq_name=boq_name)
    work_packages = all_wps.get(sheet_name, [])

    # Column descriptors: compiled from the sheet's saved sheet_config blob.
    # Absent sheet_config or empty column_role_map -> [].
    raw_config = frappe.db.get_value(
        "BoQ Sheet Draft",
        {"parent": boq_name, "parenttype": "BOQs", "sheet_name": sheet_name},
        "sheet_config",
    )
    if isinstance(raw_config, str) and raw_config:
        try:
            sheet_config = json.loads(raw_config)
        except (ValueError, TypeError):
            sheet_config = None
    elif isinstance(raw_config, dict):
        sheet_config = raw_config
    else:
        sheet_config = None

    column_descriptors = _build_column_descriptors(sheet_config)

    breaks = check_structural_integrity(rows)
    flags = _compute_advisory_flags(rows)

    # S3 (ADR-0033): the review flags ("Check type" / "Check parent") per row, and the sheet's
    # counts. Worked out here from the rows already in hand by THE function the finalize block
    # uses, so the screen and the refusal cannot disagree. Lazy import: review_flags imports this
    # module at load.
    from nirmaan_stack.api.boq.wizard import review_flags
    check_state = review_flags.sheet_flag_state(boq_name, sheet_name, rows=rows)
    for d in rows:
        d["check_flags"] = check_state["flags"].get(d.get("row_index"))
        d.pop("parser_classification", None)

    # DUAL-AI (ADR-0003): surface the Gemini enable flag (Document AI Settings.boq_ai_enabled,
    # read perm-bypassing). Independent of Claude's enable (a separate settings home). The
    # frontend gates the Gemini column/accept block on this. Fails closed to False on a DB error.
    gemini_enabled = bool(get_boq_classifier_settings().get("boq_ai_enabled"))

    # S5b (#1103, ADR-0014 D7 + Amendment B): the revised-BoQ meta block -- None for an
    # upload/template sheet (the whole review screen stays byte-identical off a revision).
    #
    # Amendment B collapsed this to COUNTS. There are no advisory sets any more: a row either copied
    # or it is an ordinary parsed row, so there is no "removed original" line and no "parent lost"
    # line to draw (condition 3 means a row whose parent did not match simply does not copy). The
    # counts come from the PERSISTED `revision_carry_status` via two aggregates -- the match is NOT
    # re-run on every review-screen open. Lazy import mirrors derive_effective_levels above
    # (review_carry imports only frappe + the pure services).
    revision_meta = None
    from nirmaan_stack.api.boq.wizard.review_carry import (
        revision_review_counts,
        revision_source_boq,
        unaffirmed_needs_review,
    )
    source_boq = revision_source_boq(boq_name)
    if source_boq:
        counts = revision_review_counts(boq_name, sheet_name)
        revision_meta = {
            "is_revision": True,
            # "412 of 500 rows copied from v1 -- 88 need review"
            "copied_count": counts["copied"],
            "needs_review_count": counts["needs_review"],
            "total_count": counts["total"],
            # S3: the FINALIZE-BLOCKING subset -- needs-review rows the reviewer has not yet
            # affirmed. Distinct from `needs_review_count`, which never moves as they work: this
            # one falls to 0 and is what gates the button. Same function the server's refusal
            # uses, so the two cannot disagree (ADR-0010 F1).
            "unaffirmed_count": unaffirmed_needs_review(boq_name, sheet_name)["count"],
            # S3: the sheet-level change events (shift blocks + removed originals) the warnings
            # panel groups by. A JSON field reads back as a dict OR a string depending on the read
            # path, so it is coerced here rather than at the call site.
            "change_summary": _coerce_json_obj(
                frappe.db.get_value(
                    "BoQ Sheet Draft",
                    {"parent": boq_name, "parenttype": "BOQs", "sheet_name": sheet_name},
                    "revision_change_summary",
                )
            ),
            # source_version -> the "copied from v{n}" chip label (the source docname itself is not
            # surfaced -> not shipped).
            "source_version": frappe.db.get_value("BOQs", source_boq, "version"),
        }

    return {
        "rows": rows,
        "work_packages": work_packages,
        "column_descriptors": column_descriptors,
        "flags": flags,
        "gemini_enabled": gemini_enabled,
        "revision": revision_meta,
        "check_summary": check_state["summary"],
    }


# ---------------------------------------------------------------------------
# Phase 5 Slice 1a: committed-tier READ adapter (get_committed_rows)
# ---------------------------------------------------------------------------
# A pure-read endpoint that reads the CURRENT committed tier (BOQ Nodes + their
# BOQ Node Qty By Area children + the committed BoQ Sheet's column config) and
# emits the SAME descriptor + row shape get_review_rows produces from the DRAFT
# tier, so the descriptor-driven frontend render can draw committed rows unchanged.
#
# The COLUMN half is a pure reuse: _build_column_descriptors runs UNCHANGED on the
# committed BoQ Sheet.column_role_map (verified identical {letter:{role,area}} shape).
# The ROW half is a bounded INVERSION of commit_pipeline.py's draft->committed map
# (the authority): committed nodes use different field names than the draft-shaped
# keys the descriptors read, so each node + its per-area children is re-keyed back.

# Node fields the committed-read fetches (the structural + money + identity set the
# inversion below maps to the draft-shaped row).
_COMMITTED_NODE_FIELDS = [
    "name", "sort_order", "source_row_number", "parent_node", "row_class", "node_type",
    "level", "code", "description", "unit", "make_model", "qty",
    "supply_rate", "install_rate", "combined_rate",
    "supply_amount", "install_amount", "total_amount",
    "notes", "append_notes_raw", "description_parts_raw",
    # BCS-6a K2e: the parser's stored rate-only mark (read only), so the pricing editor's note can leave
    # rate-only items out of "a rate but no quantity" (owner ANSWER 16 / 18, 2026-11-27).
    "is_rate_only",
    # Spec #1773: the top Excel row a merged row sits below (0 = not merged).
    "merged_into_row",
]
# Per-area child fields (BOQ Node Qty By Area) re-collapsed into the nested *_by_area dicts.
_COMMITTED_CHILD_FIELDS = [
    "parent", "area_name", "qty",
    "supply_rate", "install_rate", "combined_rate",
    "supply_amount", "install_amount", "total_amount",
]
# Inverse of commit_pipeline._explode_area_children's amount-kind rename: the committed
# child columns total_amount/supply_amount/install_amount collapse back to the draft
# amount_by_area kind keys total/supply/install.
_AMOUNT_FIELD_TO_KIND = {
    "supply_amount": "supply",
    "install_amount": "install",
    "total_amount": "total",
}
# Rate child columns keep their names (the draft rate_by_area kind keys are identical).
_RATE_CHILD_FIELDS = ("supply_rate", "install_rate", "combined_rate")


def _collapse_area_children(children: list) -> tuple[dict, dict, dict]:
    """Re-collapse a node's BOQ Node Qty By Area child rows into the draft's nested
    *_by_area dicts (the inverse of commit_pipeline._explode_area_children):
      child.qty                                    -> qty_by_area[area]           (flat)
      child.{supply,install,combined}_rate         -> rate_by_area[area]{same keys}
      child.{supply,install,total}_amount          -> amount_by_area[area]{supply,install,total}
    A kind is emitted only when its stored value is not None (committed Currency columns
    coerce unset -> 0.0, so on a real committed sheet the 0.0 values ARE present -- which is
    the truthful un-priced committed state the pricing editor fills)."""
    qty_by_area: dict = {}
    rate_by_area: dict = {}
    amount_by_area: dict = {}
    for c in children:
        area = c.get("area_name")
        if area is None:
            continue
        qty_by_area[area] = c.get("qty")
        rate_kinds = {k: c.get(k) for k in _RATE_CHILD_FIELDS if c.get(k) is not None}
        if rate_kinds:
            rate_by_area[area] = rate_kinds
        amount_kinds = {
            kind: c.get(fld)
            for fld, kind in _AMOUNT_FIELD_TO_KIND.items()
            if c.get(fld) is not None
        }
        if amount_kinds:
            amount_by_area[area] = amount_kinds
    return qty_by_area, rate_by_area, amount_by_area


def _committed_node_to_row(node: dict, children: list, sortorder_by_name: dict) -> dict:
    """Invert one committed BOQ Nodes row (+ its per-area children) into the draft-shaped
    row object the column descriptors read. See commit_pipeline.py for the forward map.

    HIERARCHY (A20): row_index = node.sort_order (the exact committed analog of draft
    row_index -- commit_pipeline maps draft row_index -> node.sort_order; 0-based contiguous,
    as computeDepths/byIdx expect). effective_parent_index = the parent node's sort_order
    (resolved via parent_node -> sortorder_by_name); a root (parent_node NULL) -> None (the
    null root computeDepths/resolve_effective use, NOT the raw -1 sentinel). source_row_number
    (sparse 1-based Excel row) is carried separately for the Parent column's display.

    CLASSIFICATION: node.row_class is the full taxonomy the ClassificationPill reads -> emitted
    as both classification and effective_classification (node_type is the priceability axis,
    not what the pill renders).

    DRAFT-ONLY fields (ai_*, draft edit_log, flags, revert_available, human_*, advisory) are
    deliberately OMITTED -- the committed render contract is AI-free and minimal.
    """
    qty_by_area, rate_by_area, amount_by_area = _collapse_area_children(children)

    parent_name = node.get("parent_node")
    eff_parent = sortorder_by_name.get(parent_name) if parent_name else None

    apn = node.get("append_notes_raw")
    if isinstance(apn, str) and apn:
        try:
            apn = json.loads(apn)
        except (ValueError, TypeError):
            apn = {}

    # MC-2: description_parts_raw is a LIST (of triples), round-trips as
    # list-of-lists; normalize absent/NULL (incl. pre-MC-2 nodes + empty-parts
    # nodes the commit skips writing) to [] so the render contract is uniform.
    dparts = node.get("description_parts_raw")
    if isinstance(dparts, str) and dparts:
        try:
            dparts = json.loads(dparts)
        except (ValueError, TypeError):
            dparts = []
    if not isinstance(dparts, list):
        dparts = []

    row_class = node.get("row_class")
    return {
        "name": node.get("name"),
        "row_index": node.get("sort_order"),
        "source_row_number": node.get("source_row_number"),
        "level": node.get("level"),
        # classification: row_class is the full taxonomy the pill reads (effective == raw here;
        # the committed tier has no human/AI override layer above it).
        "classification": row_class,
        "effective_classification": row_class,
        # node_type is the PRICEABILITY axis (Preamble / Line Item = priceable; Other =
        # non-priceable). Surfaced on the delivered row so the pricing editor's priceability
        # gate (Slice 3e) keys on the SAME field the server guard uses, and so a price on a
        # non-priceable row is DERIVABLE later (4b) -- node_type + the priced flag.
        "node_type": node.get("node_type"),
        # Spec #1773: the top Excel row this merged row sits below (0 = not merged). Read with the
        # node in the batch above rather than through persist.merged_into_row_by_node (one more
        # unchunked IN query); the rule is the same field, and the client's isMergedRow reads it as
        # persist does (a set top row = merged). The save gate calls persist.node_merged_into_row.
        "merged_into_row": node.get("merged_into_row") or 0,
        "effective_parent_index": eff_parent,
        # identity / text (commit_pipeline: sl_no_value->code, row_notes->notes)
        "sl_no_value": node.get("code"),
        "description": node.get("description"),
        "unit": node.get("unit"),
        "make_model": node.get("make_model"),
        "is_rate_only": node.get("is_rate_only") or 0,  # BCS-6a K2e: the parser's stored mark, read only
        "row_notes": node.get("notes"),
        "append_notes_raw": apn,
        "description_parts_raw": dparts,
        # money: word-order re-key back to the draft names (commit_pipeline reversed them)
        "qty_total": node.get("qty"),
        "rate_supply": node.get("supply_rate"),
        "rate_install": node.get("install_rate"),
        "rate_combined": node.get("combined_rate"),
        "amount_supply": node.get("supply_amount"),
        "amount_install": node.get("install_amount"),
        "amount_total": node.get("total_amount"),
        # per-area nested dicts re-collapsed from the children
        "qty_by_area": qty_by_area,
        "rate_by_area": rate_by_area,
        "amount_by_area": amount_by_area,
    }


@frappe.whitelist()
def get_committed_rows(boq_name: str = None, sheet_name: str = None) -> dict:
    """Read the CURRENT committed tier for (boq_name, sheet_name) and emit the same
    {rows, column_descriptors} descriptor contract get_review_rows emits from the draft
    tier -- so the descriptor-driven frontend render draws committed rows unchanged.

    @frappe.whitelist() bare -- GET-capable (mirrors get_review_rows).

    Rows are ordered by sort_order (the committed analog of the draft's 0-based row_index).
    Per-area values are rebuilt into the nested *_by_area dicts; money fields are re-keyed to
    the draft names; hierarchy (row_index / effective_parent_index) is synthesized from
    sort_order + parent_node. Draft-only fields (ai_*, edit_log, flags, human_*) are OMITTED.

    Returns:
      {
        "rows": [{<draft-shaped committed row>, ...}],   # ordered by sort_order
        "column_descriptors": [{col, role, area, value_field, value_key, rate_subkey}, ...],
        "commit_version": <int|None>,   # the current committed version of this sheet
        "work_packages": [<work_header docname>, ...],   # Work Headers on the committed BoQ Sheet ([] if none)
      }
    `commit_version` (additive -- pricing-overlay slice) is the current committed BoQ Sheet's
    commit_version, the single source of truth a pricing overlay passes to get_sheet_pricing
    (None when nothing is committed). It adds ONE key; no existing key or row changes.
    An uncommitted / grid-only sheet (no current BoQ Sheet, or no current nodes) returns
    empty lists (graceful -- mirrors get_review_rows' empty-config -> []).

    sheet_name is matched VERBATIM (the #152 trailing-space landmine -- never strip).
    URL: /api/method/nirmaan_stack.api.boq.wizard.review_screen.get_committed_rows
    """
    if not boq_name:
        frappe.throw("boq_name is required.", title="Missing field: boq_name")
    if not sheet_name:
        frappe.throw("sheet_name is required.", title="Missing field: sheet_name")
    if not frappe.db.exists("BOQs", boq_name):
        frappe.throw(f"BOQs '{boq_name}' not found.", title="Not found")

    # The current committed BoQ Sheet carries the column config (same shape the descriptor
    # builder consumes on the draft side) + is the Link target node.sheet points at.
    sheet_doc = frappe.db.get_value(
        "BoQ Sheet",
        {"boq": boq_name, "sheet_name": sheet_name, "is_current": 1},
        ["name", "column_role_map", "column_headers", "commit_version"],
        as_dict=True,
    )
    if not sheet_doc:
        # No current committed sheet for this (boq, sheet) -> nothing committed yet.
        return {"rows": [], "column_descriptors": [], "commit_version": None, "work_packages": []}

    # Column descriptors: a PURE reuse of the draft-side builder on the committed config.
    # JSON columns may come back parsed (dict) or raw (str) depending on the read path; normalize.
    sheet_config = {
        "column_role_map": _coerce_json_obj(sheet_doc.get("column_role_map")),
        "column_headers": _coerce_json_obj(sheet_doc.get("column_headers")),
    }
    column_descriptors = _build_column_descriptors(sheet_config)

    # Work-package assignments carried on the committed BoQ Sheet (child table; direct read
    # so the pricing layer has the WP context without a second endpoint). Additive: one key.
    wp_rows = frappe.db.get_all(
        "BoQ Sheet Work Package",
        filters={"parent": sheet_doc["name"], "parenttype": "BoQ Sheet"},
        fields=["work_header"],
        order_by="idx asc",
    )
    work_packages = [r["work_header"] for r in wp_rows if r.get("work_header")]

    # Current nodes + row assembly (factored into the shared tail). The CURRENT path pins
    # is_current=1 -- byte-for-byte the prior query (the version-aware twin omits it).
    result = _assemble_committed_rows(
        boq_name,
        {"boq": boq_name, "sheet": sheet_doc["name"], "is_current": 1},
        column_descriptors,
        sheet_doc.get("commit_version"),
    )
    result["work_packages"] = work_packages
    return result


def _assemble_committed_rows(boq_name, node_filters, column_descriptors, commit_version) -> dict:
    """Shared committed node-read + row-assembly tail (factored out of get_committed_rows so a
    version-aware read can reuse it). `node_filters` selects the version's nodes: the CURRENT path
    passes {boq, sheet, is_current:1} (byte-for-byte the prior query); the version-aware path
    passes {boq, sheet:<that version's BoQ Sheet name>} (a version-specific BoQ Sheet row uniquely
    scopes its own nodes, so no is_current filter is needed there). Returns the same
    {rows, column_descriptors, commit_version} contract; empty rows when the version has no nodes."""
    nodes = frappe.db.get_all(
        "BOQ Nodes",
        filters=node_filters,
        fields=_COMMITTED_NODE_FIELDS,
        order_by="sort_order asc",
    )
    if not nodes:
        return {
            "rows": [],
            "column_descriptors": column_descriptors,
            "commit_version": commit_version,
        }

    # name -> sort_order, so parent_node (a node NAME) resolves to the parent's row_index.
    sortorder_by_name = {n["name"]: n["sort_order"] for n in nodes}

    # Per-area children for these nodes, grouped by parent node name.
    # Chunk the IN list so the generated query never exceeds the sqlparse 10k-token cap (prod:
    # Frappe validate_generated_query + sqlparse 0.5.5). node_names scales with the number of
    # committed BOQ Nodes on one sheet version -- hundreds-to-thousands, unbounded as BoQs grow.
    # Chunking is a pure fan-out of the SAME (unordered) query, so results are byte-identical.
    node_names = [n["name"] for n in nodes]
    children_rows: list = []
    for _chunk in create_batch(node_names, 500):
        children_rows += frappe.db.get_all(
            "BOQ Node Qty By Area",
            filters={"parent": ["in", list(_chunk)], "parenttype": "BOQ Nodes"},
            fields=_COMMITTED_CHILD_FIELDS,
        )
    children_by_parent: dict = {}
    for c in children_rows:
        children_by_parent.setdefault(c["parent"], []).append(c)

    rows = [
        _committed_node_to_row(n, children_by_parent.get(n["name"], []), sortorder_by_name)
        for n in nodes
    ]
    return {
        "rows": rows,
        "column_descriptors": column_descriptors,
        "commit_version": commit_version,
    }


@frappe.whitelist()
def get_committed_rows_at_version(
    boq_name: str = None, sheet_name: str = None, committed_version=None
) -> dict:
    """Version-aware twin of get_committed_rows (read-only history browser, Phase 5 version-view).
    Resolves the BoQ Sheet row for (boq, sheet_name VERBATIM #152, commit_version) -- WHICHEVER
    is_current it carries (an OLD frozen version is is_current=0) -- and emits the SAME
    {rows, column_descriptors, commit_version} contract get_committed_rows emits for the current
    version, so the descriptor-driven grid renders an old version with NO new render code.

    DISTINCT from get_committed_rows (hardwired to is_current=1 -- the LIVE EDITOR hot path, left
    byte-for-byte unchanged): this is ADDITIVE. Nodes are scoped by the resolved version's BoQ
    Sheet name (a version-specific row), so no is_current node filter is needed.

    Graceful empty: a version that exists in the committed grid tier but has NO node-tier BoQ Sheet
    row (the node tier and grid tier can carry different version sets) returns empty rows -- the
    caller falls back to the faithful grid (get_committed_sheet_grid, version-parameterized).

    @frappe.whitelist() bare -- GET-capable (mirrors get_committed_rows). PURE READ.
    URL: /api/method/nirmaan_stack.api.boq.wizard.review_screen.get_committed_rows_at_version
    """
    if not boq_name:
        frappe.throw("boq_name is required.", title="Missing field: boq_name")
    if not sheet_name:
        frappe.throw("sheet_name is required.", title="Missing field: sheet_name")
    if committed_version is None or committed_version == "":
        frappe.throw("committed_version is required.", title="Missing field: committed_version")
    if not frappe.db.exists("BOQs", boq_name):
        frappe.throw(f"BOQs '{boq_name}' not found.", title="Not found")

    try:
        committed_version = int(committed_version)
    except (ValueError, TypeError):
        frappe.throw("committed_version must be an integer.", title="Invalid field")

    # Resolve the requested version's BoQ Sheet (commit_version is unique per (boq, sheet_name);
    # is_current is NOT constrained -- an old version is is_current=0). sheet_name VERBATIM (#152).
    sheet_doc = frappe.db.get_value(
        "BoQ Sheet",
        {"boq": boq_name, "sheet_name": sheet_name, "commit_version": committed_version},
        ["name", "column_role_map", "column_headers", "commit_version"],
        as_dict=True,
    )
    if not sheet_doc:
        # No node-tier BoQ Sheet at this version -> empty (grid-only fallback on the client).
        return {"rows": [], "column_descriptors": [], "commit_version": committed_version}

    sheet_config = {
        "column_role_map": _coerce_json_obj(sheet_doc.get("column_role_map")),
        "column_headers": _coerce_json_obj(sheet_doc.get("column_headers")),
    }
    column_descriptors = _build_column_descriptors(sheet_config)
    # Nodes scoped by the resolved version's BoQ Sheet name (no is_current -- that row IS the
    # version). A flat/degenerate parent_node shape (some versions carry one) assembles fine:
    # _committed_node_to_row synthesizes hierarchy from sort_order + parent_node, never crashes.
    return _assemble_committed_rows(
        boq_name,
        {"boq": boq_name, "sheet": sheet_doc["name"]},
        column_descriptors,
        sheet_doc.get("commit_version"),
    )


def _coerce_json_obj(v):
    """Return a JSON field's value as a Python object: parse a str, pass a dict/list through,
    None/empty -> {}. (BoQ Sheet JSON columns may arrive parsed or raw depending on read path.)"""
    if isinstance(v, str):
        if not v:
            return {}
        try:
            return json.loads(v)
        except (ValueError, TypeError):
            return {}
    return v if isinstance(v, (dict, list)) else {}


@frappe.whitelist(methods=["POST"])
def save_review_edit(
    boq_name: str = None,
    sheet_name: str = None,
    row_index=None,
    field: str = None,
    value=None,
    reason: str = None,
    area: str = None,
    rate_subkey: str = None,
) -> dict:
    """
    Apply a human edit to a single BoQ Review Row field.

    Allowed fields (flat path -- area is None):
      human_classification  -- validated against RowClassification vocabulary;
                               None/"" clears the override.
      human_parent          -- int row_index; hard-rejected if self-parent or cycle.
                               None/"" clears the override.
      qty_total / rate_* / amount_* -- direct update of numeric value fields (float).
      unit / make_model     -- direct update of text fields (string verbatim, no
                               float coercion); blank clears to None (Slice C-v2b).

    Per-area path (Slice C-v2d -- when `area` is supplied):
      field is one of qty_by_area / amount_by_area / rate_by_area; `area` names the
      cell. rate_by_area additionally requires `rate_subkey` in (supply_rate,
      install_rate, combined_rate). C-v2d-fix: `area` is validated against the SHEET'S
      defined areas (sheet_config.area_dimensions); the dict key is CREATED if absent
      (a defined-but-empty area is a valid edit target). An UNDEFINED area, or a sheet
      with no area_dimensions, is rejected. Blank value -> 0.0 with the key kept. The
      whole dict is bare-assigned back (no json.dumps); the edit stamps provenance exactly
      like a flat edit and appends a STRUCTURED edit_log entry carrying area
      (+ rate_subkey). When `area` is None, behaviour is exactly the flat path above.

    reason (Slice C-v1) is an OPTIONAL free-text note stored as a key on the edit_log
    entry. Blank/whitespace-only is normalized to None.

    The edit is logged to edit_log (appended). edited_by + edited_at are stamped.

    Returns: {ok, row_index, field, from, to, edited_at, effective, area, rate_subkey}
      (area / rate_subkey are None on the flat path.)

    URL: /api/method/nirmaan_stack.api.boq.wizard.review_screen.save_review_edit
    """
    if not boq_name:
        frappe.throw("boq_name is required.", title="Missing field: boq_name")
    if not sheet_name:
        frappe.throw("sheet_name is required.", title="Missing field: sheet_name")
    if row_index is None:
        frappe.throw("row_index is required.", title="Missing field: row_index")
    if not field:
        frappe.throw("field is required.", title="Missing field: field")

    # Normalize reason: blank/whitespace-only -> None (Slice C-v1).
    if isinstance(reason, str):
        reason = reason.strip() or None

    if not frappe.db.exists("BOQs", boq_name):
        frappe.throw(f"BOQs '{boq_name}' not found.", title="Not found")

    # Slice D1: a "Finalized" sheet is read-only. Guard BEFORE the per-area
    # routing, field validation, and the expensive human_parent cycle-guard below.
    _guard_sheet_not_frozen(boq_name, sheet_name)
    # #164: a sheet whose parse is in flight is also read-only (worker is rebuilding rows).
    _guard_sheet_not_parsing(boq_name, sheet_name)

    # Draft-tier single-editor lock (B1 / ADR-0011): reject if another user is editing this
    # sheet's draft (config or review) fresh; refresh/acquire for the holder. After the freeze
    # guards, before the write; shares this request's transaction.
    draft_lock.acquire_or_refresh(boq_name, sheet_name, frappe.session.user, now_datetime())

    # Slice C-v2d: a non-empty `area` routes to the per-area JSON write path; otherwise
    # this is exactly the flat-field path. An empty-string area is treated as no area.
    area_provided = area is not None and area != ""

    if area_provided:
        if field not in _AREA_JSON_FIELDS:
            allowed = ", ".join(sorted(_AREA_JSON_FIELDS))
            frappe.throw(
                f"Field '{field}' is not a per-area editable field. Allowed: {allowed}.",
                title="Invalid field",
            )
        if field in _NESTED_AREA_FIELDS:
            # Nested two-hop fields (rate_by_area / amount_by_area, Slice 2b) require a
            # subkey, validated against THIS field's legal-kind set. The wire param is
            # `rate_subkey` for both (reused generically; for amount it carries the amount
            # kind -- accepted naming debt, see the constants comment).
            legal = _NESTED_FIELD_LEGAL_SUBKEYS[field]
            if not rate_subkey:
                frappe.throw(
                    f"rate_subkey is required when editing {field}.",
                    title="Missing field: rate_subkey",
                )
            if rate_subkey not in legal:
                allowed = ", ".join(sorted(legal))
                frappe.throw(
                    f"'{rate_subkey}' is not a valid kind for {field}. Allowed: {allowed}.",
                    title="Invalid rate_subkey",
                )
        else:
            # qty_by_area is flat one-hop -- rate_subkey is meaningless.
            rate_subkey = None
    else:
        if field not in _ALLOWED_EDIT_FIELDS:
            allowed = ", ".join(sorted(_ALLOWED_EDIT_FIELDS))
            frappe.throw(
                f"Field '{field}' is not editable via this endpoint. Allowed: {allowed}.",
                title="Invalid field",
            )

    try:
        row_index = int(row_index)
    except (ValueError, TypeError):
        frappe.throw("row_index must be an integer.", title="Invalid row_index")

    # A merged row takes no review edit at all (spec #1773 amendment 2): its type and parent are the
    # parse's, and its unit / qty / rate / amount cells are blank because its top row holds them.
    if field in ("human_classification", "human_parent"):
        _guard_not_merged_rows(boq_name, sheet_name, [row_index])
    else:
        _guard_not_merged_rows(boq_name, sheet_name, [row_index],
                               refused="Its cells cannot be edited; edit its top row.")

    # --- Field-specific validation ---

    if field == "human_classification":
        # FROM-but-not-TO (Slice 1b-alpha): only the 4 ASSIGNABLE classes may be set as
        # a target. subtotal_marker / header_repeat remain valid FROM states + reads (the
        # full vocab) but can never be assigned manually. value=None/"" clears.
        if value and value not in _REVIEW_ASSIGNABLE_CLASSIFICATIONS:
            frappe.throw(
                f"'{value}' is a parser-only classification and cannot be assigned "
                f"manually; assignable classes are: "
                f"{', '.join(sorted(_REVIEW_ASSIGNABLE_CLASSIFICATIONS))}.",
                title="Invalid classification",
            )
        # value=None or "" clears the override -- leave as-is for the write step

    if field == "human_parent":
        if value is None or value == "":
            value = None  # clear the override
        else:
            try:
                value = int(value)
            except (ValueError, TypeError):
                frappe.throw(
                    "human_parent must be an integer row_index.", title="Invalid value"
                )

            if value == row_index:
                frappe.throw(
                    "A row cannot be its own parent.", title="Self-parent rejected"
                )

            # Target row must exist in this sheet
            target_exists = frappe.db.exists(
                "BoQ Review Row",
                {"boq": boq_name, "sheet_name": sheet_name, "row_index": value},
            )
            if not target_exists:
                frappe.throw(
                    f"Row index {value} does not exist in sheet '{sheet_name}'.",
                    title="Invalid parent",
                )

            # Cycle guard: simulate the proposed edit and check for a cycle.
            # Fetch minimal fields for all rows in this sheet.
            sheet_rows = frappe.db.get_all(
                "BoQ Review Row",
                filters={"boq": boq_name, "sheet_name": sheet_name},
                fields=["row_index", "classification", "human_classification",
                        "parent_index", "human_parent", "human_is_root"],
            )
            rows_by_idx: dict[int, dict] = {}
            for r in sheet_rows:
                eff = resolve_effective(r)
                rows_by_idx[int(r.row_index)] = eff

            # Simulate: apply the proposed parent to the target row
            if row_index in rows_by_idx:
                rows_by_idx[row_index] = {
                    **rows_by_idx[row_index],
                    "effective_parent_index": value,
                }
            else:
                rows_by_idx[row_index] = {
                    "effective_parent_index": value,
                    "effective_classification": None,
                }

            if _chain_has_cycle(row_index, rows_by_idx):
                frappe.throw(
                    "Setting this parent would create a cycle in the hierarchy.",
                    title="Cycle detected",
                )

    # --- Locate the document ---

    row_name = frappe.db.get_value(
        "BoQ Review Row",
        {"boq": boq_name, "sheet_name": sheet_name, "row_index": row_index},
        "name",
    )
    if not row_name:
        frappe.throw(
            f"Row with row_index={row_index} not found in sheet '{sheet_name}'.",
            title="Row not found",
        )

    doc = frappe.get_doc("BoQ Review Row", row_name)

    # Apply the edit + log + provenance + list-JSON re-serialize via the shared write
    # helper (save-inside / commit-outside). ALL per-call validation above (field
    # routing, human_classification assignable check, human_parent self-parent +
    # cycle-guard) stays in this endpoint; the helper assumes validated inputs. The
    # commit stays here -- the single-row endpoint commits exactly once, as before.
    from_val, to_val = _apply_and_save_row_edit(
        doc, boq_name, sheet_name, field, value,
        area=area if area_provided else None,
        rate_subkey=rate_subkey if area_provided else None,
        reason=reason,
    )
    frappe.db.commit()

    return {
        "ok": True,
        "row_index": row_index,
        "field": field,
        "from": from_val,
        "to": to_val,
        "edited_at": doc.edited_at,
        "effective": resolve_effective(doc),
        # Slice C-v2d: echo the per-area target (None on the flat path).
        "area": area if area_provided else None,
        "rate_subkey": rate_subkey if area_provided else None,
    }


@frappe.whitelist(methods=["POST"])
def save_review_restructure(
    boq_name: str = None,
    sheet_name: str = None,
    row_index=None,
    new_classification: str = None,
    child_moves=None,
    reason: str = None,
    row_new_parent=None,
    mark_ai_accepted=False,
    mark_gemini_accepted=False,
) -> dict:
    """
    Atomically reclassify ONE row AND reparent a set of its children in a single
    commit (Slice 1b-alpha). Path A: the caller sends a FULLY-RESOLVED plan
    (child_moves maps each affected child to its new parent); the backend VALIDATES
    and WRITES it -- it does NOT compute placement.

    Inputs:
      row_index           -- the row being reclassified.
      new_classification  -- the TO class; must be ASSIGNABLE (line_item, preamble,
                             note, spacer). subtotal_marker / header_repeat are
                             parser-only detections and are rejected as targets.
      child_moves         -- dict (or JSON string of a dict) {child_row_index:
                             new_parent_index}. -1 = move to top-level (root). May be
                             empty when the reclassified row has no children to move.
      reason              -- optional human note recorded on the reclassification's
                             human_classification edit_log entry.
      row_new_parent      -- OPTIONAL (Slice 1b-beta2). None/omitted = the reclassified
                             ROW's own parent is left untouched (today's behaviour for
                             every existing caller). -1 = move the row itself to
                             top-level/root. An int row_index = move the row under that
                             row. Frappe passes strings -- int-coerced like the others.
      mark_ai_accepted    -- OPTIONAL (Slice AI-3b-2). When truthy, flips this row's
                             ai_suggestion_status -> "Accepted" inside the SAME commit as
                             the human writes (set on target_doc before the first helper
                             save). Opt-in: omitted/false (every pre-AI-3b-2 caller) leaves
                             ai_suggestion_status untouched. CANCEL-SAFE: only the modal's
                             Save passes it, so a cancelled modal never flips the status.
      mark_gemini_accepted -- OPTIONAL (DUAL-AI, ADR-0003). The Gemini MIRROR of
                             mark_ai_accepted: when truthy, captures the gemini accept
                             snapshot (row + each moved child), flips this row's
                             gemini_suggestion_status -> "Accepted", and stamps each moved
                             child's gemini_snapshot_owner -- all inside the SAME commit.
                             Opt-in + cancel-safe exactly like mark_ai_accepted. The two
                             flags are independent; the gemini accept endpoint pre-reverts
                             any standing Claude acceptance BEFORE calling this, so they
                             never both fire on one call from the gemini path.

    Validation (all per-call, BEFORE any write -- frappe.throw on failure, house
    style; nothing is written until every check passes):
      - required args; BOQ exists; row_index int + row exists on this sheet.
      - new_classification in _ASSIGNABLE_CLASSIFICATIONS (FROM-but-not-TO).
      - each child: exists on this sheet; its CURRENT effective parent IS row_index
        (cannot move a non-child); proposed parent is -1 or an existing row on this
        sheet; not self-parented.
      - row_new_parent (when not None): int-coerce or throw; reject self-parent
        (== row_index); if != -1, the target row must exist on this sheet (mirrors
        the child / save_review_edit human_parent checks).
      - BATCH cycle-guard: build the whole-sheet effective-parent map, apply ALL
        proposed moves AT ONCE -- the child moves AND, when given, the row's own move
        into the SAME sim map -- then run _chain_has_cycle for EACH touched row against
        the COMBINED simulated tree. Touched = the child-move keys PLUS row_index when
        row_new_parent is given. (Two individually-safe moves can form a cycle together,
        so they must be checked applied-together, never one at a time; and a row move
        with EMPTY child_moves would run ZERO checks unless row_index is added as a
        check start-point -- the silent-corruption trap this start-point closes.)

    Write (only after all validation passes -- the atomic block; the shared helper
    saves each row, no per-row commit):
      - reclassify the target row via _apply_and_save_row_edit (human_classification),
        logging ONE human_classification edit_log entry (carrying reason).
      - when row_new_parent is not None: ONE more _apply_and_save_row_edit on the SAME
        target_doc setting human_parent (-1 -> set_root=True; int -> that parent). Two
        sequential helper calls on one doc are safe -- edit_log appends off the in-memory
        doc and the single commit covers both; a mid-block throw rolls back everything.
      - for each child, set human_parent via the helper (-1 sentinel for root),
        logging ONE human_parent edit_log entry whose reason ties it to this
        reclassification.
      - a single frappe.db.commit() at the end. If any row throws mid-loop, the
        uncommitted saves roll back (all-or-nothing).

    Returns: {ok, row_index, new_classification, children_moved: [...], edited_at,
              row_moved: bool}.  row_moved is True iff row_new_parent was applied.

    URL: /api/method/nirmaan_stack.api.boq.wizard.review_screen.save_review_restructure
    """
    # --- Per-call argument validation (nothing written until all pass) ---
    if not boq_name:
        frappe.throw("boq_name is required.", title="Missing field: boq_name")
    if not sheet_name:
        frappe.throw("sheet_name is required.", title="Missing field: sheet_name")
    if row_index is None:
        frappe.throw("row_index is required.", title="Missing field: row_index")
    if not new_classification:
        frappe.throw(
            "new_classification is required.", title="Missing field: new_classification"
        )

    # Normalize reason: blank/whitespace-only -> None (mirrors save_review_edit).
    if isinstance(reason, str):
        reason = reason.strip() or None

    # AI-3b-2: coerce the HTTP form value ("1"/"true"/"yes") to a real bool.
    if isinstance(mark_ai_accepted, str):
        mark_ai_accepted = mark_ai_accepted.strip().lower() in ("1", "true", "yes")
    else:
        mark_ai_accepted = bool(mark_ai_accepted)

    # DUAL-AI (ADR-0003): coerce mark_gemini_accepted identically.
    if isinstance(mark_gemini_accepted, str):
        mark_gemini_accepted = mark_gemini_accepted.strip().lower() in ("1", "true", "yes")
    else:
        mark_gemini_accepted = bool(mark_gemini_accepted)

    if not frappe.db.exists("BOQs", boq_name):
        frappe.throw(f"BOQs '{boq_name}' not found.", title="Not found")

    # Slice D1: a "Finalized" sheet is read-only. Guard BEFORE the batch
    # cycle-guard and any write.
    _guard_sheet_not_frozen(boq_name, sheet_name)
    # #164: a sheet whose parse is in flight is also read-only (worker is rebuilding rows).
    _guard_sheet_not_parsing(boq_name, sheet_name)

    # Draft-tier single-editor lock (B1 / ADR-0011): a restructure rewrites parent pointers
    # across MANY rows -- reject if another user is editing this sheet's draft fresh; refresh/
    # acquire for the holder. After the freeze guards, before the batch cycle-guard/write.
    draft_lock.acquire_or_refresh(boq_name, sheet_name, frappe.session.user, now_datetime())

    try:
        row_index = int(row_index)
    except (ValueError, TypeError):
        frappe.throw("row_index must be an integer.", title="Invalid row_index")

    # FROM-but-not-TO: only the 4 assignable classes are valid write targets.
    if new_classification not in _REVIEW_ASSIGNABLE_CLASSIFICATIONS:
        frappe.throw(
            f"'{new_classification}' is a parser-only classification and cannot be "
            f"assigned manually; assignable classes are: "
            f"{', '.join(sorted(_REVIEW_ASSIGNABLE_CLASSIFICATIONS))}.",
            title="Invalid classification",
        )

    # Normalize child_moves to a dict[int, int]. Accept a dict or a JSON string.
    if child_moves is None or child_moves == "":
        moves_raw = {}
    elif isinstance(child_moves, str):
        try:
            moves_raw = json.loads(child_moves)
        except (ValueError, TypeError):
            frappe.throw(
                "child_moves must be a JSON object mapping child row_index to new parent.",
                title="Invalid child_moves",
            )
    else:
        moves_raw = child_moves
    if not isinstance(moves_raw, dict):
        frappe.throw(
            "child_moves must be a mapping of child row_index to new parent index.",
            title="Invalid child_moves",
        )

    moves: dict = {}
    for k, v in moves_raw.items():
        try:
            ck = int(k)
            cv = int(v)
        except (ValueError, TypeError):
            frappe.throw(
                "child_moves keys and values must be integer row indexes.",
                title="Invalid child_moves",
            )
        moves[ck] = cv

    # A merged row keeps its type and its parent: neither the row nor a merged child may move.
    _guard_not_merged_rows(boq_name, sheet_name, [row_index, *moves])

    # --- Fetch the whole sheet once; build the effective-parent map (reused for both
    #     per-child validation and the batch cycle-guard). Mirrors the single-row
    #     cycle-guard fetch in save_review_edit. sheet_name VERBATIM (#152). ---
    sheet_rows = frappe.db.get_all(
        "BoQ Review Row",
        filters={"boq": boq_name, "sheet_name": sheet_name},
        fields=["row_index", "classification", "human_classification",
                "parent_index", "human_parent", "human_is_root"],
    )
    rows_by_idx: dict = {}
    for r in sheet_rows:
        rows_by_idx[int(r.row_index)] = resolve_effective(r)

    if row_index not in rows_by_idx:
        frappe.throw(
            f"Row with row_index={row_index} not found in sheet '{sheet_name}'.",
            title="Row not found",
        )

    # R3a / ADR-0006 block-then-revert: when this restructure is an AI-ACCEPT call
    # (mark_ai_accepted or mark_gemini_accepted -- the with-children accept path), the
    # target row must be at the parser baseline. If it carries a standing override
    # (another provider's accepted suggestion OR a manual edit), BLOCK -- the user must
    # Revert to parser first. A PLAIN manual restructure (neither flag) is NOT blocked:
    # it is itself a standing change, escapable via the unified Revert. Reads the full
    # override-deciding field set straight from the DB (rows_by_idx above carries only the
    # structural columns + ai/gemini status are NOT fetched there), so nothing is written
    # when it throws (the guard runs BEFORE the write block).
    if mark_ai_accepted or mark_gemini_accepted:
        _guard_row_at_parser_baseline(boq_name, sheet_name, row_index)

    # --- row_new_parent validation (Slice 1b-beta2; None = leave the row's parent
    #     untouched, today's behaviour). Mirrors save_review_edit's human_parent
    #     validation: int-coerce, reject self-parent, target must exist (unless -1). ---
    row_move_requested = row_new_parent is not None and row_new_parent != ""
    if row_move_requested:
        try:
            row_new_parent = int(row_new_parent)
        except (ValueError, TypeError):
            frappe.throw(
                "row_new_parent must be an integer row_index (or -1 for top-level).",
                title="Invalid row_new_parent",
            )
        if row_new_parent == row_index:
            frappe.throw(
                "A row cannot be its own parent.", title="Self-parent rejected"
            )
        if row_new_parent != -1 and row_new_parent not in rows_by_idx:
            frappe.throw(
                f"Proposed parent {row_new_parent} for row {row_index} does not exist "
                f"in sheet '{sheet_name}'.",
                title="Invalid parent",
            )
    else:
        row_new_parent = None

    # --- Per-child validation (no write yet) ---
    for child_idx, new_parent in moves.items():
        if child_idx not in rows_by_idx:
            frappe.throw(
                f"Child row {child_idx} does not exist in sheet '{sheet_name}'.",
                title="Invalid child",
            )
        # The child must CURRENTLY be a child of row_index (effective parent).
        cur_parent = rows_by_idx[child_idx].get("effective_parent_index")
        if cur_parent != row_index:
            frappe.throw(
                f"Row {child_idx} is not currently a child of row {row_index}; "
                f"it cannot be moved by this reclassification.",
                title="Not a child",
            )
        if child_idx == new_parent:
            frappe.throw(
                f"Row {child_idx} cannot be its own parent.",
                title="Self-parent rejected",
            )
        if new_parent != -1 and new_parent not in rows_by_idx:
            frappe.throw(
                f"Proposed parent {new_parent} for child {child_idx} does not exist "
                f"in sheet '{sheet_name}'.",
                title="Invalid parent",
            )

    # --- BATCH cycle-guard: apply ALL moves into a simulated effective-parent map,
    #     THEN check each touched row against the COMBINED tree. Two individually
    #     acyclic moves can form a cycle together, so we must simulate them all
    #     applied before checking -- never one at a time. Nothing has been written. ---
    sim: dict = {idx: dict(entry) for idx, entry in rows_by_idx.items()}
    for child_idx, new_parent in moves.items():
        sim[child_idx]["effective_parent_index"] = None if new_parent == -1 else new_parent
    # Slice 1b-beta2: the row's OWN move goes into the SAME sim map, so a cycle the
    # row-move forms with any child-move is visible in the combined tree.
    if row_new_parent is not None:
        sim[row_index]["effective_parent_index"] = (
            None if row_new_parent == -1 else row_new_parent
        )
    # Check start-points: every moved CHILD, plus row_index itself when the ROW moved.
    # The row_index start-point is load-bearing: a row move with EMPTY child_moves would
    # otherwise run ZERO checks (the loop iterates moves only) and silently corrupt the
    # tree (e.g. a row moved under its own child). The set union closes that trap.
    check_starts = set(moves)
    if row_new_parent is not None:
        check_starts.add(row_index)
    for start_idx in check_starts:
        if _chain_has_cycle(start_idx, sim):
            frappe.throw(
                f"The proposed moves would create a cycle in the hierarchy "
                f"(row {start_idx}). No changes were made.",
                title="Cycle detected",
            )

    # --- AI-3c-2a: capture the pre-accept state (row + each moved child) for a future
    #     revert. ONLY on an AI accept (mark_ai_accepted) -- a manual restructure writes NO
    #     snapshot. Built HERE from the pre-write rows_by_idx (resolve_effective echoes the
    #     raw human_* values), but PERSISTED LAST (in the flip block below) so the chokepoint
    #     invalidation that fires during the helper writes cannot wipe it (capture-last). ---
    accept_snapshot = None
    if mark_ai_accepted:
        row_pre = rows_by_idx[row_index]
        accept_snapshot = {
            "row": {
                "hc": row_pre.get("human_classification"),
                "hp": row_pre.get("human_parent"),
                "hr": 1 if row_pre.get("human_is_root") else 0,
            },
            "children": [
                {
                    "idx": ci,
                    "hp": rows_by_idx[ci].get("human_parent"),
                    "hr": 1 if rows_by_idx[ci].get("human_is_root") else 0,
                }
                for ci in sorted(moves)
            ],
        }

    # DUAL-AI (ADR-0003): the gemini MIRROR of the snapshot capture above. Built from the
    # SAME pre-write rows_by_idx, PERSISTED LAST (in the flip block below) so the chokepoint's
    # gemini-snapshot invalidation that fires during the helper writes cannot wipe it.
    gemini_accept_snapshot_data = None
    if mark_gemini_accepted:
        row_pre = rows_by_idx[row_index]
        gemini_accept_snapshot_data = {
            "row": {
                "hc": row_pre.get("human_classification"),
                "hp": row_pre.get("human_parent"),
                "hr": 1 if row_pre.get("human_is_root") else 0,
            },
            "children": [
                {
                    "idx": ci,
                    "hp": rows_by_idx[ci].get("human_parent"),
                    "hr": 1 if rows_by_idx[ci].get("human_is_root") else 0,
                }
                for ci in sorted(moves)
            ],
        }

    # --- Write block (atomic; the shared helper saves each row, single commit at the
    #     end). All validation above passed, so every helper call is on validated input. ---
    user = frappe.session.user

    # 1. Reclassify the target row (one human_classification edit_log entry).
    target_name = frappe.db.get_value(
        "BoQ Review Row",
        {"boq": boq_name, "sheet_name": sheet_name, "row_index": row_index},
        "name",
    )
    target_doc = frappe.get_doc("BoQ Review Row", target_name)
    # AI-3b-2 / AI-3c-1: the mark_ai_accepted status flip is DEFERRED to after the human
    # writes (capture-then-flip; see the flip block before the commit below). Flipping it
    # here -- before the classification + parent helpers -- made resolve_effective (which the
    # helper reads for the edit_log from-value) honor the AI layer and return the AI value the
    # helper was about to write, logging a no-op (from == to). The flag stays opt-in + cancel-
    # safe: this endpoint is reached ONLY via the modal's Save.
    _apply_and_save_row_edit(
        target_doc, boq_name, sheet_name,
        "human_classification", new_classification,
        reason=reason, user=user,
    )

    # 1b. Optionally move the reclassified ROW itself (Slice 1b-beta2). A SECOND helper
    # call on the SAME in-memory doc -- edit_log appends cumulatively and the single
    # commit below covers both writes. -1 -> human-root override (set_root=True, logs
    # to=None); a real row_index -> human_parent=that row (clears human_is_root via the
    # chokepoint invariant). reason ties the move to this reclassification.
    row_moved = row_new_parent is not None
    if row_moved:
        row_move_reason = f"row moved: row {row_index} reclassified to {new_classification}"
        if row_new_parent == -1:
            _apply_and_save_row_edit(
                target_doc, boq_name, sheet_name,
                "human_parent", None,
                reason=row_move_reason, user=user, set_root=True,
            )
        else:
            _apply_and_save_row_edit(
                target_doc, boq_name, sheet_name,
                "human_parent", row_new_parent,
                reason=row_move_reason, user=user,
            )

    edited_at = target_doc.edited_at

    # 2. Reparent each child (one human_parent entry per child, tied to the reclass).
    child_reason = f"parent moved: row {row_index} reclassified to {new_classification}"
    children_moved: list = []
    for child_idx in sorted(moves):
        new_parent = moves[child_idx]
        child_name = frappe.db.get_value(
            "BoQ Review Row",
            {"boq": boq_name, "sheet_name": sheet_name, "row_index": child_idx},
            "name",
        )
        child_doc = frappe.get_doc("BoQ Review Row", child_name)
        # -1 in child_moves = "move to top-level" -> the human-root override (case c):
        # set_root=True writes human_is_root=1 AND human_parent=-1, and the edit_log
        # records to=None (root reads as "no parent"). A value >= 0 is a real parent
        # (case a): human_parent=value AND human_is_root cleared to 0. The helper is
        # the single chokepoint enforcing the invariant.
        if new_parent == -1:
            _apply_and_save_row_edit(
                child_doc, boq_name, sheet_name,
                "human_parent", None,
                reason=child_reason, user=user, set_root=True,
            )
        else:
            _apply_and_save_row_edit(
                child_doc, boq_name, sheet_name,
                "human_parent", new_parent,
                reason=child_reason, user=user,
            )
        children_moved.append(child_idx)

    # AI-3b-2 / AI-3c-1 capture-then-flip: now that the classification + parent helpers above
    # captured their from-values with the AI layer dormant, flip the status. set_value runs IN
    # this request transaction, so the single commit below keeps human_* + the flip ATOMIC (no
    # second independent commit). Opt-in: omitted/false (every pre-AI-3b-2 caller) leaves
    # ai_suggestion_status untouched.
    if mark_ai_accepted:
        target_doc.ai_suggestion_status = "Accepted"
        frappe.db.set_value(
            "BoQ Review Row", target_doc.name, "ai_suggestion_status", "Accepted",
            update_modified=False,
        )
        # AI-3c-2a: persist the revert snapshot LAST (after every helper write above, whose
        # chokepoint cleared it on each human_classification/human_parent edit), and stamp
        # each moved child's back-pointer to this (owner) row -- so a later edit to a moved
        # child can find + invalidate this snapshot.
        frappe.db.set_value(
            "BoQ Review Row", target_doc.name,
            "ai_accept_snapshot", json.dumps(accept_snapshot),
            update_modified=False,
        )
        for child_idx in children_moved:
            child_name = frappe.db.get_value(
                "BoQ Review Row",
                {"boq": boq_name, "sheet_name": sheet_name, "row_index": child_idx},
                "name",
            )
            frappe.db.set_value(
                "BoQ Review Row", child_name, "ai_snapshot_owner", row_index,
                update_modified=False,
            )

    # DUAL-AI (ADR-0003): the gemini MIRROR of the capture-then-flip block above. Same
    # ordering rationale -- flip + persist LAST, after every helper write, so the chokepoint's
    # in-flight gemini clear (which fired on each human_classification/human_parent edit) is
    # overwritten here. Also stamps chosen_source="gemini": the restructure helpers were called
    # with non-"accepted" reasons, so the chokepoint set chosen_source="manual" on each write;
    # this final stamp records that the WINNING source for this with-children accept is Gemini.
    if mark_gemini_accepted:
        target_doc.gemini_suggestion_status = "Accepted"
        frappe.db.set_value(
            "BoQ Review Row", target_doc.name,
            {"gemini_suggestion_status": "Accepted", "chosen_source": "gemini"},
            update_modified=False,
        )
        frappe.db.set_value(
            "BoQ Review Row", target_doc.name,
            "gemini_accept_snapshot", json.dumps(gemini_accept_snapshot_data),
            update_modified=False,
        )
        for child_idx in children_moved:
            child_name = frappe.db.get_value(
                "BoQ Review Row",
                {"boq": boq_name, "sheet_name": sheet_name, "row_index": child_idx},
                "name",
            )
            frappe.db.set_value(
                "BoQ Review Row", child_name, "gemini_snapshot_owner", row_index,
                update_modified=False,
            )

    frappe.db.commit()

    return {
        "ok": True,
        "row_index": row_index,
        "new_classification": new_classification,
        "children_moved": children_moved,
        "edited_at": edited_at,
        "row_moved": row_moved,
    }


# ---------------------------------------------------------------------------
# Unified "Revert to parser" (R3a / ADR-0006)
# ---------------------------------------------------------------------------

@frappe.whitelist(methods=["POST"])
def revert_to_parser(boq_name: str = None, sheet_name: str = None, row_index=None) -> dict:
    """Restore ONE overridden row (and any children a restructure moved) to the PARSER
    baseline -- the single, provider-agnostic affordance behind the block-then-revert model
    (ADR-0006). It handles ALL THREE standing-override kinds in one call:

      (i)  a Claude acceptance   (ai_suggestion_status == "Accepted")
      (ii) a Gemini acceptance   (gemini_suggestion_status == "Accepted")
      (iii) a manual human edit  (human_classification / human_parent(>=0) / human_is_root)

    Mechanics -- it REUSES the existing per-provider revert internals (revert_ai_acceptance /
    revert_gemini_acceptance) for the accepted kinds (so any children the accept moved are
    restored from the accept snapshot, and honest "reverted" edit_log entries are appended),
    then clears any REMAINING manual human_* layer through the shared chokepoint (which logs
    the restore + resolves chosen_source). Because an AI apply can never stack on a standing
    change (the accept endpoints block), at most one accept kind is present and its snapshot
    captured a clean parser baseline -- so after the revert the human layer is empty and the
    row resolves to the parser. Finally it normalizes: any live suggestion's status -> Pending
    (re-offered), both accept snapshots cleared, chosen_source -> "parser".

    Returns {"ok": True, "reverted_children": [int, ...], "children_not_returned": [int, ...]}
    (row indexes). `children_not_returned` (S4a, R27) are the children a restructure of this row
    moved that stay where they are, because a later move of the child still stands.

    Guards _not_frozen + _not_parsing (it writes the human layer). sheet_name VERBATIM (#152).
    URL: /api/method/nirmaan_stack.api.boq.wizard.review_screen.revert_to_parser
    """
    if not boq_name:
        frappe.throw("boq_name is required.", title="Missing field: boq_name")
    if not sheet_name:
        frappe.throw("sheet_name is required.", title="Missing field: sheet_name")
    if row_index is None:
        frappe.throw("row_index is required.", title="Missing field: row_index")
    if not frappe.db.exists("BOQs", boq_name):
        frappe.throw(f"BOQs '{boq_name}' not found.", title="Not found")

    # A revert WRITES the human layer -> respect the same read-only backstops as the accept.
    _guard_sheet_not_frozen(boq_name, sheet_name)
    _guard_sheet_not_parsing(boq_name, sheet_name)

    # Draft-tier single-editor lock (B1 / ADR-0011): reject if another user is editing this
    # sheet's draft fresh; refresh/acquire for the holder. Shares this request's transaction.
    draft_lock.acquire_or_refresh(boq_name, sheet_name, frappe.session.user, now_datetime())

    try:
        row_index = int(row_index)
    except (ValueError, TypeError):
        frappe.throw("row_index must be an integer.", title="Invalid row_index")

    row_name = frappe.db.get_value(
        "BoQ Review Row",
        {"boq": boq_name, "sheet_name": sheet_name, "row_index": row_index},
        "name",
    )
    if not row_name:
        frappe.throw(
            f"Row with row_index={row_index} not found in sheet '{sheet_name}'.",
            title="Row not found",
        )

    doc = frappe.get_doc("BoQ Review Row", row_name)
    if not _row_has_override(doc):
        # Idempotent: a baseline row has nothing to revert. (The frontend only shows the
        # affordance on an overridden row, but the endpoint must be safe to call regardless.)
        frappe.throw(
            "There is nothing to revert -- this row is already at the parser baseline.",
            title="Nothing to revert",
        )

    # R20 (S3, ADR-0033): the children a change of THIS row moved come back with it. Checked
    # BEFORE any write, so a revert that would put a child back into a loop changes nothing.
    # Off for a template BoQ: rows are inserted and deleted there, which renumbers them, so the
    # "row N" in a child's history cannot be trusted. Lazy import: review_flags imports this module.
    from nirmaan_stack.api.boq.wizard import review_flags
    cascade_children = frappe.db.get_value("BOQs", boq_name, "origin") != "template"
    children_not_returned: list = []
    if cascade_children:
        review_flags.guard_child_reverts(boq_name, sheet_name, row_index)
        children_not_returned = review_flags.children_not_returned(boq_name, sheet_name, row_index)

    # Lazy imports: ai_assist / gemini_assist import FROM review_screen at module load, so
    # importing them here (call-time) avoids a circular import.
    from nirmaan_stack.api.boq.wizard.ai_assist import revert_ai_acceptance
    from nirmaan_stack.api.boq.wizard.gemini_assist import revert_gemini_acceptance

    reverted_children: list = []

    # (i) Claude acceptance -> reuse revert_ai_acceptance (restores row + any moved children
    #     from ai_accept_snapshot, appends reverted entries, flips status -> Pending, clears
    #     the snapshot; each call owns its own commit).
    if doc.ai_suggestion_status == "Accepted":
        res = revert_ai_acceptance(
            boq_name=boq_name, sheet_name=sheet_name, row_index=row_index
        )
        reverted_children.extend(res.get("reverted_children", []))
        doc = frappe.get_doc("BoQ Review Row", row_name)

    # (ii) Gemini acceptance -> reuse revert_gemini_acceptance, symmetrically.
    if doc.gemini_suggestion_status == "Accepted":
        res = revert_gemini_acceptance(
            boq_name=boq_name, sheet_name=sheet_name, row_index=row_index
        )
        for ci in res.get("reverted_children", []):
            if ci not in reverted_children:
                reverted_children.append(ci)
        doc = frappe.get_doc("BoQ Review Row", row_name)

    # (iii) Any REMAINING manual human layer (the manual-only kind, or a stray human override
    #       the snapshot restore left behind) -> clear it through the chokepoint so the row
    #       resolves to the parser. The "reverted to parser" reason makes the chokepoint set
    #       chosen_source = "parser" (no human override remains after these clears).
    if doc.human_classification:
        _apply_and_save_row_edit(
            doc, boq_name, sheet_name, "human_classification", None,
            reason="reverted to parser",
        )
    cur_hp = doc.human_parent if doc.human_parent is not None else -1
    if cur_hp >= 0 or doc.human_is_root:
        _apply_and_save_row_edit(
            doc, boq_name, sheet_name, "human_parent", None,
            reason="reverted to parser",
        )

    # R20: put back every child whose latest parent change was made by a restructure of this
    # row (a child the user moved again afterwards is left where it is). Same transaction as the
    # row's own revert, so it is all or nothing. Children an old AI accept moved were restored
    # from its snapshot above and are no longer in this plan.
    if cascade_children:
        for child_index in review_flags.revert_moved_children(boq_name, sheet_name, row_index):
            if child_index not in reverted_children:
                reverted_children.append(child_index)

    # Normalize: re-offer any live suggestion (status -> Pending when a suggestion exists),
    # clear both accept snapshots, and pin chosen_source -> "parser". One commit covers these
    # plus the chokepoint writes above. set_value runs in this request transaction.
    normalize: dict = {
        "ai_accept_snapshot": None,
        "ai_snapshot_owner": -1,
        "gemini_accept_snapshot": None,
        "gemini_snapshot_owner": -1,
        "chosen_source": "parser",
    }
    # A live suggestion is re-offered as Pending; a row that never had a suggestion stays
    # untouched (don't fabricate a Pending on a no-suggestion row). ai_suggested_classification
    # / a non-(-1) ai_suggested_parent / ai_suggested_is_root => there IS a Claude suggestion.
    #
    # S4a (R23): the row must also already carry a STATUS. `*_suggested_parent` is 0 by column
    # default on a row the model never answered, and row 0 is a real row, so the parent test
    # alone marked such a row Pending -- which showed a suggestion block nobody made and, on the
    # Claude side, made review_flags read "Claude named row 0" and open a false "Check parent".
    if doc.ai_suggestion_status and (
            doc.ai_suggested_classification
            or (doc.ai_suggested_parent is not None and doc.ai_suggested_parent >= 0)
            or doc.ai_suggested_is_root):
        normalize["ai_suggestion_status"] = "Pending"
    if doc.gemini_suggestion_status and (
            doc.gemini_suggested_classification
            or (doc.gemini_suggested_parent is not None and doc.gemini_suggested_parent >= 0)
            or doc.gemini_suggested_is_root):
        normalize["gemini_suggestion_status"] = "Pending"
    # S3: a revert puts the row back at the parse baseline, so the reviewer's confirmation of what
    # it USED to say no longer stands -- the row returns to blocking. This also undoes the
    # chokepoint's auto-affirm, which fires on the helper's human_* clears above; landing here (the
    # final write, after every helper call) is what makes the clear win.
    if getattr(doc, "revision_carry_status", None) == NEEDS_REVIEW:
        normalize.update(_affirm_fields(False))
    frappe.db.set_value("BoQ Review Row", row_name, normalize, update_modified=False)

    frappe.db.commit()

    return {
        "ok": True,
        "reverted_children": sorted(set(reverted_children)),
        "children_not_returned": sorted(set(children_not_returned) - set(reverted_children)),
    }


@frappe.whitelist(methods=["POST"])
def save_review_remark(
    boq_name: str = None,
    sheet_name: str = None,
    row_index=None,
    remark: str = None,
) -> dict:
    """
    Save a per-row human-only remark on a single BoQ Review Row.

    A remark is annotation, NOT a data edit. This endpoint is a deliberately
    SEPARATE write path from save_review_edit (Slice C-v2c):
      - it writes ONLY the `remarks` field;
      - it does NOT append to edit_log;
      - it does NOT set edited_by or edited_at.
    A row that carries only a remark therefore stays "Original" (the frontend's
    edited provenance keys off edited_at / edit_log, neither of which this touches).
    The write uses frappe.db.set_value (not doc.save) precisely so no version /
    provenance side-effects fire.

    The remark is capped at 250 chars (_REMARK_MAX_LEN), enforced here as a hard
    guard (frappe.throw) so the cap holds even if the frontend is bypassed.
    Blank/whitespace-only normalizes to None (clears the remark).

    sheet_name is matched VERBATIM (no trimming) -- the #152 trailing-space landmine.

    Returns: {ok: True, row_index, remarks}

    URL: /api/method/nirmaan_stack.api.boq.wizard.review_screen.save_review_remark
    """
    if not boq_name:
        frappe.throw("boq_name is required.", title="Missing field: boq_name")
    if not sheet_name:
        frappe.throw("sheet_name is required.", title="Missing field: sheet_name")
    if row_index is None:
        frappe.throw("row_index is required.", title="Missing field: row_index")

    if not frappe.db.exists("BOQs", boq_name):
        frappe.throw(f"BOQs '{boq_name}' not found.", title="Not found")

    # Slice D1: a "Finalized" sheet is read-only. Guard BEFORE the row-locate
    # and write.
    _guard_sheet_not_frozen(boq_name, sheet_name)
    # #164: a sheet whose parse is in flight is also read-only (worker is rebuilding rows).
    _guard_sheet_not_parsing(boq_name, sheet_name)

    try:
        row_index = int(row_index)
    except (ValueError, TypeError):
        frappe.throw("row_index must be an integer.", title="Invalid row_index")

    # A merged row takes no review remark (owner, spec #1773): it belongs on its top row.
    _guard_not_merged_rows(boq_name, sheet_name, [row_index],
                           refused="It takes no remark; put the remark on its top row.")

    # Normalize: blank/whitespace-only -> None (clears the remark).
    if isinstance(remark, str):
        remark = remark.strip() or None

    # Hard 500-char guard (runs on the normalized value).
    if remark is not None and len(remark) > _REMARK_MAX_LEN:
        frappe.throw(
            f"Remark is too long ({len(remark)} chars). Maximum is {_REMARK_MAX_LEN}.",
            title="Remark too long",
        )

    # Locate the row (verbatim sheet_name match -- #152).
    row_name = frappe.db.get_value(
        "BoQ Review Row",
        {"boq": boq_name, "sheet_name": sheet_name, "row_index": row_index},
        "name",
    )
    if not row_name:
        frappe.throw(
            f"Row with row_index={row_index} not found in sheet '{sheet_name}'.",
            title="Row not found",
        )

    # Write ONLY the remarks field. set_value (not doc.save) so edited_at / edit_log
    # / version side-effects never fire -- the remark must not flip the row to "Edited".
    frappe.db.set_value("BoQ Review Row", row_name, "remarks", remark)
    frappe.db.commit()

    return {"ok": True, "row_index": row_index, "remarks": remark}


@frappe.whitelist(methods=["POST"])
def dismiss_row_flags(
    boq_name: str = None,
    sheet_name: str = None,
    row_index=None,
    dismissed=None,
) -> dict:
    """
    Per-row "Looks OK" dismissal of a row's advisory flags (C-flag-dismissal).

    A dismissal is an ACKNOWLEDGMENT, not a data edit. This endpoint mirrors
    save_review_remark's SEPARATE write path:
      - it writes ONLY the flags_dismissed / flags_dismissed_by / flags_dismissed_at
        fields via frappe.db.set_value (NOT doc.save, NOT the _apply_and_save_row_edit
        chokepoint);
      - it does NOT append to edit_log;
      - it does NOT set edited_by or edited_at;
      - it does NOT touch human_* fields.
    A row that is only dismissed therefore stays "Original" (the frontend's edited
    provenance keys off edited_at / edit_log, neither of which this touches).

    Symmetry: a subsequent data edit RE-OPENS the dismissal -- that clear lives at the
    _apply_and_save_row_edit chokepoint (covers save_review_edit + save_review_restructure),
    NOT here. A remark does NOT re-open it (save_review_remark bypasses the chokepoint).
    Re-parse wipes it for free (delete+recreate -> the Check defaults to 0).

    `dismissed` truthy  -> flags_dismissed=1 + by/at stamped.
    `dismissed` falsy   -> flags_dismissed=0 + by/at cleared (supports a future
                           un-dismiss and the edit-reopen symmetry, even though no UI
                           un-dismiss button ships).

    sheet_name is matched VERBATIM (no trimming) -- the #152 trailing-space landmine.

    Returns: {flags_dismissed: 0|1}

    URL: /api/method/nirmaan_stack.api.boq.wizard.review_screen.dismiss_row_flags
    """
    if not boq_name:
        frappe.throw("boq_name is required.", title="Missing field: boq_name")
    if not sheet_name:
        frappe.throw("sheet_name is required.", title="Missing field: sheet_name")
    if row_index is None:
        frappe.throw("row_index is required.", title="Missing field: row_index")

    if not frappe.db.exists("BOQs", boq_name):
        frappe.throw(f"BOQs '{boq_name}' not found.", title="Not found")

    # Slice D1: a "Finalized" sheet is read-only. Guard BEFORE the row-locate
    # and write.
    _guard_sheet_not_frozen(boq_name, sheet_name)
    # #164: a sheet whose parse is in flight is also read-only (worker is rebuilding rows).
    _guard_sheet_not_parsing(boq_name, sheet_name)

    try:
        row_index = int(row_index)
    except (ValueError, TypeError):
        frappe.throw("row_index must be an integer.", title="Invalid row_index")

    # HTTP sends bools as strings ("true"/"1"/"false"/"0"/""); normalize to a real bool.
    if isinstance(dismissed, str):
        is_dismissed = dismissed.strip().lower() in ("1", "true", "yes")
    else:
        is_dismissed = bool(dismissed)

    # Locate the row (verbatim sheet_name match -- #152).
    row_name = frappe.db.get_value(
        "BoQ Review Row",
        {"boq": boq_name, "sheet_name": sheet_name, "row_index": row_index},
        "name",
    )
    if not row_name:
        frappe.throw(
            f"Row with row_index={row_index} not found in sheet '{sheet_name}'.",
            title="Row not found",
        )

    # Write ONLY the dismissal fields. set_value (not doc.save) so edited_at / edit_log
    # / version side-effects never fire -- a dismissal must not flip the row to "Edited".
    if is_dismissed:
        frappe.db.set_value("BoQ Review Row", row_name, {
            "flags_dismissed": 1,
            "flags_dismissed_by": frappe.session.user,
            "flags_dismissed_at": frappe.utils.now(),
        })
    else:
        frappe.db.set_value("BoQ Review Row", row_name, {
            "flags_dismissed": 0,
            "flags_dismissed_by": None,
            "flags_dismissed_at": None,
        })
    frappe.db.commit()

    return {"flags_dismissed": 1 if is_dismissed else 0}


# ---------------------------------------------------------------------------
# S3: the revision needs-review affirmation ("Looks OK")
# ---------------------------------------------------------------------------

def _affirm_fields(affirmed: bool, user: str | None = None) -> dict:
    """The affirmation write, both directions. One builder so set and clear stay symmetric."""
    if affirmed:
        return {
            "revision_reviewed": 1,
            "revision_reviewed_by": user or frappe.session.user,
            "revision_reviewed_at": frappe.utils.now(),
        }
    return {"revision_reviewed": 0, "revision_reviewed_by": None, "revision_reviewed_at": None}


@frappe.whitelist(methods=["POST"])
def affirm_revision_row(
    boq_name: str = None,
    sheet_name: str = None,
    row_index=None,
    affirmed=True,
) -> dict:
    """The reviewer's "Looks OK" on ONE `Needs Review` row (S3).

    Mirrors `dismiss_row_flags`' write path exactly: `frappe.db.set_value`, NOT the
    `_apply_and_save_row_edit` chokepoint -- so an affirmation appends no `edit_log`, stamps no
    `edited_at`, and never flips the row to "Edited". It is an acknowledgement, not a data edit.

    ⚠️ A SEPARATE FIELD FROM `flags_dismissed`, deliberately. That one means "I've seen this row's
    parser advisories (classifier warning / orphan / needs-review) and they're fine"; this one
    means "I've confirmed this row's classification against the revision". A row can carry both,
    and overloading one flag would make dismissing a classifier warning silently clear the
    revision affirmation, and vice versa.

    ELIGIBILITY IS THE GATE'S OWN TEST -- `revision_carry_status == "Needs Review"`, whatever the
    reason code, including the defensive ones. This is the anti-deadlock property: every row the
    gate can block on is a row this endpoint accepts. Do NOT narrow it by reason code.

    `affirmed` falsy un-affirms (the row returns to blocking), which is what makes the tick
    reversible and what `revert_to_parser` leans on.

    URL: /api/method/nirmaan_stack.api.boq.wizard.review_screen.affirm_revision_row
    """
    if not boq_name:
        frappe.throw("boq_name is required.", title="Missing field: boq_name")
    if not sheet_name:
        frappe.throw("sheet_name is required.", title="Missing field: sheet_name")
    if row_index is None:
        frappe.throw("row_index is required.", title="Missing field: row_index")
    if not frappe.db.exists("BOQs", boq_name):
        frappe.throw(f"BOQs '{boq_name}' not found.", title="Not found")

    _guard_sheet_not_frozen(boq_name, sheet_name)
    _guard_sheet_not_parsing(boq_name, sheet_name)
    draft_lock.acquire_or_refresh(boq_name, sheet_name, frappe.session.user, now_datetime())

    try:
        row_index = int(row_index)
    except (ValueError, TypeError):
        frappe.throw("row_index must be an integer.", title="Invalid row_index")

    if isinstance(affirmed, str):
        is_affirmed = affirmed.strip().lower() in ("1", "true", "yes")
    else:
        is_affirmed = bool(affirmed)

    row = frappe.db.get_value(
        "BoQ Review Row",
        {"boq": boq_name, "sheet_name": sheet_name, "row_index": row_index},  # VERBATIM (#152)
        ["name", "revision_carry_status"],
        as_dict=True,
    )
    if not row:
        frappe.throw(
            f"Row with row_index={row_index} not found in sheet '{sheet_name}'.",
            title="Row not found",
        )
    if row.revision_carry_status != NEEDS_REVIEW:
        # A copied row has nothing to affirm and an upload/template row is not a revision row at
        # all. Refusing keeps `revision_reviewed` meaningful: it is set ONLY where it can matter.
        frappe.throw(
            f"Row {row_index} is not awaiting revision review.",
            title="Nothing to confirm",
        )

    frappe.db.set_value("BoQ Review Row", row.name, _affirm_fields(is_affirmed))
    frappe.db.commit()
    return {"ok": True, "row_index": row_index, "revision_reviewed": 1 if is_affirmed else 0}


# ⚠️ THERE IS DELIBERATELY NO BULK AFFIRM (owner, 2026-07-22 -- reversing the S3 design).
#
# `affirm_revision_block` briefly existed and cleared one shift block's collateral rows in a single
# call. It was removed WITH its button, not just unwired: a reviewer who can clear a whole shift at
# once will not open the rows, which is precisely the reading this gate exists to force -- and a
# whitelisted endpoint that can bulk-clear the gate reopens that hole whether or not any UI calls
# it. Every row is confirmed individually through `affirm_revision_row`.
#
# The collateral/causal split in `services/boq_revision/reasons.py` SURVIVES this removal: the
# review panel still uses it to colour a moved row differently from an inserted one, and the
# diagnosis still falls back to the causal label when its shift probe is ambiguous.


@frappe.whitelist()
def get_structural_breaks(boq_name: str = None, sheet_name: str = None) -> dict:
    """
    Return structural integrity breaks and advisory flags for (boq_name, sheet_name).

    Read-only: does NOT write, does NOT change wizard_status, does NOT call
    mark_sheet_parsed_check_done. Intended for display in the review screen
    (Slice B2) and any caller that needs the raw break/flag lists.

    Extended in Slice B2a to also return advisory flags alongside breaks.
    The "breaks" key contract is unchanged (backward-compatible addition).

    @frappe.whitelist() bare -- GET-capable (mirrors get_review_rows style).

    Returns:
      {
        "breaks": [...],   (empty list = structurally clean; contract unchanged)
        "flags":  [...],   (advisory observations; Slice B2a addition)
      }

    breaks (S2 commit-preflight) = the SHARED structural ERRORS #7 (preamble_parent_level)
    and #8 (line_item_parent_not_preamble) from commit_validation.structural_errors_for_sheet
    (the SAME validators the commit runs) MERGED with the CYCLE breaks from
    check_structural_integrity. These three are the HARD-BLOCK set the finalize gate enforces.
    The soft advisory observations (orphan / parser / classifier) ride "flags", never "breaks".

    Each break dict: {type, row_index, source_row_number, reason[, parent_row_index]}.
    Break types: preamble_parent_level (#7), line_item_parent_not_preamble (#8), cycle.
    Each flag dict: {type, row_index, source_row_number, reason}.
    Flag types: classifier_warning, orphan, parser.
    """
    if not boq_name:
        frappe.throw("boq_name is required.", title="Missing field: boq_name")
    if not sheet_name:
        frappe.throw("sheet_name is required.", title="Missing field: sheet_name")
    if not frappe.db.exists("BOQs", boq_name):
        frappe.throw(f"BOQs '{boq_name}' not found.", title="Not found")

    # Fetch both the minimal integrity fields and the advisory-flag extra fields in
    # one query.  The integrity check only reads the first six; the advisory helpers
    # read the rest.
    # is_excluded=0 (ADR-0013 D5): the finalize gate operates on the INCLUDED subset only --
    # a deselected (excluded) template row must NOT contribute a break or advisory flag (it
    # will never be committed). The cascade invariant (deselect->subtree, select->ancestor
    # preamble chain) keeps the included subset a coherent forest, so no included row points
    # at an excluded parent. UNIVERSALLY INERT for upload (all upload rows are is_excluded=0).
    rows = frappe.db.get_all(
        "BoQ Review Row",
        filters={"boq": boq_name, "sheet_name": sheet_name, "is_excluded": 0},
        fields=[
            "row_index", "source_row_number", "classification",
            "human_classification", "parent_index", "human_parent", "human_is_root",
            *_ADVISORY_EXTRA_FIELDS,
        ],
        order_by="row_index asc",
    )
    rows_as_dicts = [dict(r) for r in rows]
    # SHARED #7/#8 (commit validators) + CYCLE -- the HARD-BLOCK set. Lazy import avoids the
    # module-level cycle (commit_validation imports resolve_effective from THIS module at load).
    from nirmaan_stack.api.boq.wizard.commit_validation import structural_errors_for_sheet
    breaks = (
        structural_errors_for_sheet(boq_name, sheet_name)
        + check_structural_integrity(rows_as_dicts)
    )
    flags = _compute_advisory_flags(rows_as_dicts)
    return {"breaks": breaks, "flags": flags}


@frappe.whitelist(methods=["POST"])
def mark_sheet_parsed_check_done(
    boq_name: str = None,
    sheet_name: str = None,
    confirm=False,
) -> dict:
    """
    Advance a sheet's wizard_status to "Finalized" -- ONLY when it is structurally committable.

    The gate is FULLY HARD (S2 commit-preflight): the sheet's structural breaks are the SHARED
    ERRORS #7 (preamble_parent_level) + #8 (line_item_parent_not_preamble) from
    commit_validation.structural_errors_for_sheet (the SAME validators the commit runs) MERGED
    with the CYCLE breaks from check_structural_integrity. If ANY break exists the sheet is NOT
    finalized -- it returns {ok: False, breaks: [...]} REGARDLESS of confirm. There is NO override
    path: a finalized sheet is guaranteed structurally committable. Finalize happens ONLY when
    breaks is empty -> set wizard_status = "Finalized", return {ok: True, status: "Finalized"}.

    confirm is RETAINED in the signature for HTTP back-compat only -- it NO LONGER bypasses breaks
    (the old soft "Mark anyway" override + the "overridden" response flag are RETIRED). The
    frontend must drop its confirm-true re-call. Soft advisories (orphan / parser / classifier)
    stay advisory flags and never reach this gate.

    Writing directly (NOT via set_sheet_status): set_sheet_status only allows the 5 direct-set
    statuses (Pending, Hidden, Config Done, Skip, Parse failed) -- see _DIRECT_SET_STATUSES in
    update_sheet_draft.py. "Finalized" is not in that set and would be rejected.
    This endpoint writes directly using the same locate-child-row + frappe.db.set_value pattern.

    URL: /api/method/nirmaan_stack.api.boq.wizard.review_screen.mark_sheet_parsed_check_done
    """
    if not boq_name:
        frappe.throw("boq_name is required.", title="Missing field: boq_name")
    if not sheet_name:
        frappe.throw("sheet_name is required.", title="Missing field: sheet_name")
    if not frappe.db.exists("BOQs", boq_name):
        frappe.throw(f"BOQs '{boq_name}' not found.", title="Not found")

    # confirm is intentionally NOT consulted (S2): the gate is FULLY HARD. The param is kept in
    # the signature only so existing HTTP callers that still post confirm don't 500 on an
    # unexpected kwarg; it can never bypass a break.

    # Locate the sheet draft child row (same pattern as set_sheet_status / _set_draft_status)
    child_name = frappe.db.get_value(
        "BoQ Sheet Draft",
        {"parent": boq_name, "parenttype": "BOQs", "sheet_name": sheet_name},
        "name",
    )
    if not child_name:
        frappe.throw(
            f"Sheet '{sheet_name}' not found in BOQs '{boq_name}'.",
            title="Sheet not found",
        )

    # Slice D1 precondition: ONLY a sheet currently at "Parsed" may be marked checked.
    # Before D1 this endpoint stamped unconditionally (recon-verified); the tightening is
    # additive -- its existing tests seed "Parsed" sheets so they stay green. Response shapes
    # are now {ok:false, breaks} (any break blocks) / {ok:true, status} (S2 hard gate).
    current_status = frappe.db.get_value("BoQ Sheet Draft", child_name, "wizard_status")
    if current_status == _SHEET_FINALIZED:
        frappe.throw(
            f"This sheet is already marked '{_SHEET_FINALIZED}'.",
            title="Already finalized",
        )
    if current_status != "Parsed":
        frappe.throw(
            f"Only a sheet with status 'Parsed' can be marked '{_SHEET_FINALIZED}'. "
            f"Current status: {current_status}.",
            title="Cannot finalize",
        )

    # Fetch rows for integrity check (minimal fields only).
    # is_excluded=0 (ADR-0013 D5): filter to the INCLUDED subset so a deselected (excluded)
    # template orphan cannot block finalize -- the gate must mirror what actually commits.
    # UNIVERSALLY INERT for upload (all upload rows are is_excluded=0).
    rows = frappe.db.get_all(
        "BoQ Review Row",
        filters={"boq": boq_name, "sheet_name": sheet_name, "is_excluded": 0},
        fields=["row_index", "source_row_number", "classification",
                "human_classification", "parent_index", "human_parent", "human_is_root",
                "qty_total", "qty_by_area"],
        order_by="row_index asc",
    )
    rows_as_dicts = [dict(r) for r in rows]

    # SHARED #7/#8 (commit validators) + CYCLE -- the HARD-BLOCK set. Lazy import avoids the
    # module-level cycle (commit_validation imports resolve_effective from THIS module at load).
    from nirmaan_stack.api.boq.wizard.commit_validation import structural_errors_for_sheet
    breaks = (
        structural_errors_for_sheet(boq_name, sheet_name)
        + check_structural_integrity(rows_as_dicts)
    )

    if breaks:
        # FULLY HARD gate (S2): ANY structural break (#7 / #8 / cycle) blocks finalize,
        # REGARDLESS of confirm. No override path -- a finalized sheet must be committable.
        return {"ok": False, "breaks": breaks}

    # S3 REVISION GATE: every `Needs Review` row must be affirmed before the sheet can finalize.
    #
    # This gate holds the whole downstream -- no finalize means no commit, no pricing, no
    # tendering -- so its correctness is about DEADLOCK, not about catching everything. The
    # anti-deadlock property is structural: `affirm_revision_row` accepts exactly the rows this
    # predicate counts (the same `Needs Review` status test, whatever the reason code), so a
    # blocking row is always clearable. It is deliberately the SAME function `get_review_rows`
    # reports to the client, so the button's disabled state and this refusal cannot drift apart
    # (ADR-0010 F1).
    #
    # Inert everywhere it should be: an upload/template sheet has no stamps; a declared-New
    # revision sheet has none either (nothing to carry from); a general-specs sheet has no review
    # rows; and a sheet parsed BEFORE S2 has no stamps, so no already-parsed BoQ is retroactively
    # locked out of finalize. Re-parsing deletes the rows, which drops the affirmations with them
    # -- intended: a fresh parse is a fresh review.
    #
    # Reported like `breaks`: the caller gets the exact count plus a capped sample of rows so the
    # message can name what to go and look at.
    from nirmaan_stack.api.boq.wizard.review_carry import unaffirmed_needs_review
    unaffirmed = unaffirmed_needs_review(boq_name, sheet_name)
    if unaffirmed["count"]:
        return {
            "ok": False,
            "breaks": [],
            "unaffirmed_count": unaffirmed["count"],
            "unaffirmed": unaffirmed["rows"],
        }

    # A2 (template origin ONLY): every SELECTED line_item must carry a VALID quantity before
    # finalize -- present (multi-area = at least one area, since qty_total = sum(areas)) AND not
    # negative (_template_line_item_qty_gap). STRICT -- rate-only rows are NOT exempt (owner
    # 2026-07-09); the inline Total-Quantity cell in the template review makes it satisfiable.
    # Effective classification = human-else-raw (a clone has no AI layer, so classification already
    # holds the lowercase 'line_item'). The is_excluded=0 fetch above already scopes to the
    # committed subset. Scoped to origin=="template" so the upload finalize path stays byte-identical
    # (upload / NULL origin skips this entirely).
    origin = frappe.db.get_value("BOQs", boq_name, "origin")
    if origin == "template":
        qty_gap = [
            r for r in rows_as_dicts
            if (r.get("human_classification") or r.get("classification")) == "line_item"
            and _template_line_item_qty_gap(r)
        ]
        if qty_gap:
            return {"ok": False, "breaks": [], "qty_gap": len(qty_gap)}

    # S3 (ADR-0033) REVIEW-FLAG GATE, the last check: refused while the automatic check is still
    # running on this sheet, and while any "Check type" / "Check parent" flag is open. It raises
    # (the screen shows a server error as it is); a sheet with nothing open falls through.
    from nirmaan_stack.api.boq.wizard import review_flags
    review_flags.guard_finalize(boq_name, sheet_name)

    # No breaks -> finalize. Write "Finalized" directly -- bypasses set_sheet_status which rejects it
    frappe.db.set_value("BoQ Sheet Draft", child_name, "wizard_status", _SHEET_FINALIZED)
    # AI-3c-2a invalidation (rule c-ii, finalize): a finalized sheet is read-only, so every
    # AI-accept revert snapshot + back-pointer on it is discarded (bulk, one filtered write).
    # sheet_name VERBATIM (#152). Rides the existing commit below.
    frappe.db.set_value(
        "BoQ Review Row",
        {"boq": boq_name, "sheet_name": sheet_name},
        {"ai_accept_snapshot": None, "ai_snapshot_owner": -1},
    )
    frappe.db.commit()

    return {
        "ok": True,
        "status": _SHEET_FINALIZED,
    }


@frappe.whitelist(methods=["POST"])
def unmark_sheet_parsed_check_done(
    boq_name: str = None,
    sheet_name: str = None,
    confirm_orphan=None,
) -> dict:
    """
    Revert a "Finalized" sheet back to "Parsed" (Slice D1 Un-mark).

    The inverse of mark_sheet_parsed_check_done: it lifts the read-only freeze so the
    review screen becomes editable again. There is NO integrity check -- moving a sheet
    BACKWARD is always allowed.

    Directional state-floor guard (Phase C0 / ADR-0011): un-finalizing re-opens this sheet
    for editable review (it is also the ONLY way to reach the "Parsed" reviewer window of a
    committed sheet). If the CURRENT committed version already carries priced cells, those
    edits will desync/orphan the committed pricing on the next re-commit. So when downstream
    pricing exists this endpoint throws with ORPHAN_MARKER + the count UNLESS `confirm_orphan`
    is truthy. The guard runs AFTER the precondition check but BEFORE the wizard_status write,
    so a rejected un-finalize mutates nothing.

    Precondition: the sheet must currently be at "Finalized" (else frappe.throw).

    Writing directly (NOT via set_sheet_status): set_sheet_status only allows the 5
    direct-set statuses (Pending, Hidden, Config Done, Skip, Parse failed) -- "Parsed" is
    NOT in that set (_DIRECT_SET_STATUSES) and would be rejected. This endpoint writes
    directly with the same locate-child-row + frappe.db.set_value pattern the mark
    endpoint documents.

    Returns: {ok: True, status: "Parsed"}

    URL: /api/method/nirmaan_stack.api.boq.wizard.review_screen.unmark_sheet_parsed_check_done
    """
    if not boq_name:
        frappe.throw("boq_name is required.", title="Missing field: boq_name")
    if not sheet_name:
        frappe.throw("sheet_name is required.", title="Missing field: sheet_name")
    if not frappe.db.exists("BOQs", boq_name):
        frappe.throw(f"BOQs '{boq_name}' not found.", title="Not found")

    # Locate the sheet draft child row (verbatim sheet_name match -- #152).
    child_name = frappe.db.get_value(
        "BoQ Sheet Draft",
        {"parent": boq_name, "parenttype": "BOQs", "sheet_name": sheet_name},
        "name",
    )
    if not child_name:
        frappe.throw(
            f"Sheet '{sheet_name}' not found in BOQs '{boq_name}'.",
            title="Sheet not found",
        )

    # Precondition: only a FINALIZED sheet may be un-marked.
    current_status = frappe.db.get_value("BoQ Sheet Draft", child_name, "wizard_status")
    if current_status != _SHEET_FINALIZED:
        frappe.throw(
            f"Only a sheet marked '{_SHEET_FINALIZED}' can be un-marked. "
            f"Current status: {current_status}.",
            title="Cannot un-mark",
        )

    # Phase C0 / ADR-0011 directional state-floor guard: throw (with the orphan count +
    # ORPHAN_MARKER) UNLESS confirmed, when un-finalizing would orphan priced cells on the
    # current committed version. Placed AFTER validation, BEFORE any write -- a rejected
    # un-finalize mutates nothing (count 0 -> no-op). Lazy import (module imports only frappe;
    # kept local to this endpoint for a minimal, isolated diff).
    from nirmaan_stack.api.boq.wizard import directional_guard
    directional_guard.guard_no_downstream_orphan(
        boq_name, sheet_name, confirm_orphan, "un-finalize"
    )

    # Write "Parsed" directly -- bypasses set_sheet_status which rejects "Parsed".
    frappe.db.set_value("BoQ Sheet Draft", child_name, "wizard_status", "Parsed")
    frappe.db.commit()

    return {"ok": True, "status": "Parsed"}
