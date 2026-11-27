"""
BoQ row classifier — pure-function, no Frappe imports.

Examines ONE RawRow in isolation and returns a ClassifiedRow with a
RowClassification label and normalized extracted fields.

Out of scope (deferred to later phases):
  - Hierarchy resolution / parent_index / path computation  → Phase 2b.1b
  - Note attachment to parent preambles                     → Phase 2b.1b
  - Mid-sheet numbering reset detection                     → Phase 2b.1b
  - Multi-area qty → qty_by_area child rows                 → Phase 2b.2
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from nirmaan_stack.services.boq_parser.config import GlobalSettings, SheetConfig
from nirmaan_stack.services.boq_parser.reader import CellInfo, RawRow


# ------------------------------------------------------------------
# Public types
# ------------------------------------------------------------------

class RowClassification(str, Enum):
    PREAMBLE = "preamble"
    LINE_ITEM = "line_item"
    NOTE = "note"
    SUBTOTAL_MARKER = "subtotal_marker"
    SPACER = "spacer"
    HEADER_REPEAT = "header_repeat"


@dataclass
class ClassifiedRow:
    raw_row: RawRow
    classification: RowClassification

    sl_no_value: str | None = None
    description: str | None = None
    unit: str | None = None
    qty: float | None = None
    # Raw value from the qty_total column cell specifically (None if blank/absent).
    # Separate from `qty` because classify_row() may override `qty` from per-area sum.
    # ResolvedRow.qty_total is initialized from this so post-pass fallback logic works.
    qty_total_raw: float | None = None
    is_rate_only: bool = False
    rate_supply: float | None = None
    rate_install: float | None = None
    rate_combined: float | None = None
    amount_supply: float | None = None
    amount_install: float | None = None
    amount_total: float | None = None
    # Raw value from the amount_total column cell specifically (None if blank/absent).
    # Separate from `amount_total` because classify_row() derives amount_total via
    # priority cascade: column > supply+install > per-area sum (Bug 6 fix, sec 9 #84).
    # ResolvedRow.amount_total is initialized from cr.amount_total after the cascade.
    amount_total_raw: float | None = None
    make_model: str | None = None
    row_notes: str | None = None

    warnings: list[str] = field(default_factory=list)

    # Per-area raw qty captured but NOT yet split into qty_by_area child rows
    # (splitting is deferred to Phase 2b.2).  Keys = area_name, values = float.
    qty_by_area_raw: dict[str, float] = field(default_factory=dict)

    # Per-area raw amount captured from amount_*_by_area ColumnRoles (field-set
    # Slice 2a). NESTED, parallel to rate_by_area_raw. Outer keys: area names. Inner
    # keys: amount kind ("supply", "install", "total"). Policy X: explicit 0.0
    # preserved; blank produces no inner key.
    amount_by_area_raw: dict[str, dict[str, float | None]] = field(default_factory=dict)

    # Per-area raw rate captured from rate_*_by_area ColumnRoles (Phase 1.9a).
    # Outer keys: area names. Inner keys: rate kind ("supply_rate", "install_rate",
    # "combined_rate"). Policy X: explicit 0.0 preserved; blank produces no inner key.
    rate_by_area_raw: dict[str, dict[str, float | None]] = field(default_factory=dict)

    # Per-column notes to be appended (Phase 1.9b). Keys are source column header
    # strings (from SheetConfig.column_headers, else column letter). Values are
    # cell text coerced to str. Empty cells produce no key.
    append_notes_raw: dict[str, str] = field(default_factory=dict)

    # Per-column description parts (MC-1, shape MC-1b). An ORDERED LIST of
    # (col_letter, header_label, cell_text) triples in Excel column order, blank
    # cells skipped. Keyed by NOTHING -- col_letter is unique, so two description
    # columns with IDENTICAL header labels never collide (the old dict shape lost
    # one); the ORIGINAL header text is preserved on every triple (no
    # de-duplication in storage). The canonical `description` field above is the
    # cell_text parts joined with " | ". Display de-duplication (identical headers
    # get " 2"/" 3" suffixes in column order) is a RENDER-TIME concern for
    # MC-4/MC-5, not stored here. Populated uniformly on every row (empty list
    # when there is no description column or every description cell is blank).
    description_parts_raw: list[tuple[str, str, str]] = field(default_factory=list)

    # Preamble candidate metadata — populated by populate_preamble_candidate_scores()
    # (a separate post-classification pass, not by classify_row). Always 0 / []
    # when rows are classified individually. Phase 3 wizard reads these to surface
    # NOTE rows that look like unnumbered section headers.
    preamble_candidate_score: int = 0
    preamble_candidate_signals: list[str] = field(default_factory=list)

    # Bug 20 (sec 9 #108): when set by _apply_section_header_note_promotion_post_pass,
    # resolve_hierarchy uses this value directly as the PREAMBLE level, bypassing
    # _determine_preamble_level. Set to 0 for anchor-promoted section-header rows.
    # Session 6 anchor 3 uses level=0 on ResolvedRow (derived from this) to detect
    # prior-promoted section headers. Leave None for all other rows.
    preamble_level_override: int | None = None

    # Bug 19 (sec 9 #106): set True when _apply_priced_preamble_promotion promotes
    # this row from LINE_ITEM to PREAMBLE. Used by
    # _apply_zero_children_preamble_demotion_post_pass to skip these rows — priced
    # section headers legitimately have a unit/qty even as leaf PREAMBLEs.
    promoted_from_line_item: bool = False


# ------------------------------------------------------------------
# Constants
# ------------------------------------------------------------------

# Header-keyword sets keyed by column role, used for HEADER_REPEAT detection.
_HEADER_KW: dict[str, frozenset[str]] = {
    # ===== EXISTING 5 KEYS — extended with audit-derived synonyms =====
    "sl_no": frozenset({
        "sl.no", "s.no", "sno", "sr.no",
        "sl. no", "s. no", "sr. no", "si no", "si.no",
        "serial no", "item no", "s.l",
        "sl no",  # Phase 1.9k Mode B — unperioded variant; enables Mode F "Sl No." fix
    }),
    "description": frozenset({
        "description",
        "particulars", "item description", "discription", "desciption",
        "description of item", "description of work",
        "specs", "specifications",
    }),
    "unit": frozenset({
        "unit",
        "uom", "u.o.m",
        # Phase 1.9k Mode B — unit abbreviations from classifier_audit_output top-200
        "um",     # Kohler HVAC target 11
        "sq.ft", "sqm",                  # square feet / square meters
        "rmt", "rft", "mtr",             # running meter / running feet / meter
        "set", "each",                   # count-as-unit variants
    }),
    "qty": frozenset({
        "qty", "quantity", "nos",
        "qnty", "boq qty", "boq quantity",
        # Phase 1.9k Mode B — qty abbreviations from classifier_audit_output top-200
        "qnt", "qnt.",  # Paytm HVAC target 5 (170 line items)
        "no's",         # "No's" = numbers, variant of nos
    }),
    "qty_total": frozenset({
        "qty", "quantity", "nos",
        "total qty", "total quantity",
        "qty total", "quantity total",  # Bug 7 (sec 9 #85) — reverse word order
    }),
    # ===== NEW 9 KEYS =====
    "rate_combined": frozenset({
        "rate", "rates", "rate in", "rate (",
        "sitc rate", "sitc",
        "s&i rate", "s+i rate",
        "supply & installation rate", "supply and installation rate",
        "supply, install & commissioning rate",
        "combined rate", "total rate",
        "rate total",  # Bug 7 (sec 9 #85) — reverse word order
    }),
    "rate_supply": frozenset({
        "supply rate", "material rate", "dsr rate",
        "rate (supply)",
        "rate supply",  # Bug 7 (sec 9 #85) — reverse word order
    }),
    "rate_install": frozenset({
        "installation rate", "install rate", "erection rate",
        "labour rate", "labor rate",
        "ndsr rate", "non-dsr rate", "non dsr rate",
        "rate (install)", "rate (installation)",
        "rate install", "rate installation",  # Bug 7 (sec 9 #85) — reverse word order
    }),
    "amount_total": frozenset({
        "amount", "total amount", "amount in", "amount (", "amt",
        "as per boq total amount",
        "amount total",  # Bug 7 (sec 9 #85) — reverse word order
        # Re-homed from the dropped combined-amount scalar role (field-set Slice 2a):
        # SITC / S&I / combined-amount headers now auto-detect as amount_total.
        "sitc amount",
        "s&i amount", "s+i amount",
        "supply & installation amount", "supply and installation amount",
        "combined amount",
    }),
    "amount_supply": frozenset({
        "supply amount", "material amount", "dsr amount",
        "amount (supply)", "as per boq total supply",
        "amount supply",  # Bug 7 (sec 9 #85) — reverse word order
    }),
    "amount_install": frozenset({
        "installation amount", "install amount", "erection amount",
        "labour amount", "labor amount",
        "non-dsr amount", "non dsr amount",
        "amount (install)", "amount (installation)",
        "as per boq total erection", "as per boq total installation",
        "amount install", "amount installation",  # Bug 7 (sec 9 #85) — reverse word order
    }),
    "make_model": frozenset({
        "make", "model", "brand", "manufacturer", "manufacturers",
        "approved make", "approved makes",
        "make/model", "make/manufacturer",
        "details of materials", "material code", "part code",
        "model no",
    }),
    "row_notes": frozenset({
        "remark", "remarks", "note", "notes",
        "comment", "comments",
    }),
    # ===== Phase 1.9p append_to_notes keyword family =====
    "append_to_notes": frozenset({
        "ref no", "refno", "ref no.", "ref. no", "ref. no.",
        "ref code", "ref number",
        "reference",
        "dsr", "ndsr",
        "code", "item code",
    }),
}

# Subtotal row text patterns (applied to the description cell, case-insensitive).
_SUBTOTAL_RE: list[re.Pattern] = [
    re.compile(r"^total\s+carried\s+over", re.IGNORECASE),
    re.compile(r"^total\s+item\s+no\.?\s+\d+", re.IGNORECASE),
    re.compile(r"^total\s*$", re.IGNORECASE),
    re.compile(r"^subtotal", re.IGNORECASE),
    re.compile(r"^grand\s+total", re.IGNORECASE),
]

_AMOUNT_ROLES = frozenset({"amount_supply", "amount_install", "amount_total"})

# Matches a bare cell reference like "A1" or "BC123" (uppercase only, no $ or sheet qualifier).
_CELL_REF_RE = re.compile(r"^([A-Z]+)(\d+)$")

# Maps rate_*_by_area ColumnRole → inner dict key used in rate_by_area_raw
_RATE_ROLE_TO_KIND: dict[str, str] = {
    "rate_supply_by_area": "supply_rate",
    "rate_install_by_area": "install_rate",
    "rate_combined_by_area": "combined_rate",
}

# Maps amount_*_by_area ColumnRole → inner dict key used in amount_by_area_raw
# (field-set Slice 2a). Parallel to _RATE_ROLE_TO_KIND; the nested per-area amount
# shape mirrors rate_by_area_raw. "total" is the per-area combined amount (the
# amount_total_by_area role); supply/install are the split kinds.
_AMOUNT_ROLE_TO_KIND: dict[str, str] = {
    "amount_supply_by_area": "supply",
    "amount_install_by_area": "install",
    "amount_total_by_area": "total",
}


def _collapse_area_amount(kinds: dict[str, float | None]) -> float:
    """
    Collapse one area's nested per-area amount dict to a single scalar.

    Rule (field-set Slice 2a, owner-confirmed): the area's per-area total if it has a
    "total" kind, else its supply + install. Missing/None inner values count as 0.0.
    Used by the scalar amount_total derivation (classifier Priority 3 + orchestrator
    empty-total fallback + sum-validation) so the nested shape collapses identically
    everywhere.
    """
    total = kinds.get("total")
    if total is not None:
        return total
    supply = kinds.get("supply") or 0.0
    install = kinds.get("install") or 0.0
    return supply + install


def _sum_area_amounts(nested: dict[str, dict[str, float | None]]) -> float:
    """Sum _collapse_area_amount over every area in a nested per-area amount dict."""
    return sum(_collapse_area_amount(kinds) for kinds in nested.values())


# ------------------------------------------------------------------
# Private helpers
# ------------------------------------------------------------------

def _to_float(value: Any) -> float | None:
    """Return float for numeric/string-numeric input; None otherwise."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            return None
        try:
            return float(stripped)
        except ValueError:
            return None
    return None


def _to_str(value: Any) -> str:
    """Return a stripped string.  None → empty string."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    return str(value).strip()


def _norm_desc(text: str) -> str:
    """Strip and collapse internal whitespace runs to a single space."""
    return re.sub(r"\s+", " ", text.strip())


def _excel_col_sort_key(col_letter: str) -> tuple[int, str]:
    """Sort key for Excel column letters: A..Z, then AA..ZZ (position order)."""
    return (len(col_letter), col_letter)


def _description_columns(sheet_config: SheetConfig) -> list[str]:
    """Column letters mapped to the "description" role, in Excel column order."""
    return sorted(
        (col for col, cr in sheet_config.column_role_map.items()
         if cr.role == "description"),
        key=_excel_col_sort_key,
    )


def _description_parts(
    raw_row: RawRow, sheet_config: SheetConfig
) -> list[tuple[str, str, str]]:
    """
    Return (col_letter, header_label, cell_text) triples for every column mapped
    with the "description" role, in Excel column order (A, B, ... AA), skipping
    columns whose cell text is blank/whitespace for this row (MC-1, shape MC-1b).

    Single source of truth for BOTH the joined canonical description string
    (" | ".join of the cell_texts) AND the per-row description_parts_raw list.
    col_letter is the unique, collision-proof key; header_label is sourced
    identically to append_notes_raw (SheetConfig.column_headers, else the column
    letter) and kept ORIGINAL (identical labels are NOT de-duplicated here --
    that is a render-time concern, MC-4/MC-5). Coercion via _to_str matches
    today's single-column desc_raw exactly, so a one-column sheet's joined string
    is byte-identical to pre-MC-1 behaviour (single value, no separator, empty
    string when the cell is blank/absent).
    """
    parts: list[tuple[str, str, str]] = []
    for col_letter in _description_columns(sheet_config):
        cell = raw_row.get_cell(col_letter)
        text = _to_str(cell.value) if cell else ""
        if not text:
            continue
        header_label = sheet_config.column_headers.get(col_letter, col_letter)
        parts.append((col_letter, header_label, text))
    return parts


def _is_cross_row_sum(formula: str, current_row: int) -> bool:
    """Return True iff the SUM() range references at least one cell in a row != current_row.

    Used to distinguish cross-row subtotals (genuine SUBTOTAL_MARKER) from same-row
    inline aggregations (e.g. =SUM(K20:L20) combining supply + install amounts on row 20).

    Conservative default: if the formula cannot be parsed unambiguously, return True
    (treat as cross-row, preserving current behaviour and erring on the safe side).
    """
    stripped = formula.lstrip("+").upper()
    if not stripped.startswith("=SUM("):
        return True  # not a SUM formula; conservative
    paren_end = stripped.rfind(")")
    if paren_end < 5:
        return True  # no closing paren; malformed
    inside = stripped[5:paren_end].strip()
    if not inside:
        return True  # empty: =SUM()
    if "!" in inside:
        return True  # cross-sheet reference; conservative
    all_same_row = True
    found_any_ref = False
    for token in inside.split(","):
        token = token.strip().replace("$", "")
        if not token:
            continue
        if ":" in token:
            lo, _, hi = token.partition(":")
            for part in (lo, hi):
                m = _CELL_REF_RE.match(part)
                if m is None:
                    return True  # unparseable endpoint; conservative
                found_any_ref = True
                if int(m.group(2)) != current_row:
                    all_same_row = False
        else:
            m = _CELL_REF_RE.match(token)
            if m is None:
                return True  # named range or unparseable; conservative
            found_any_ref = True
            if int(m.group(2)) != current_row:
                all_same_row = False
    if not found_any_ref:
        return True  # no cell refs parsed; conservative
    return not all_same_row


# ------------------------------------------------------------------
# Preamble candidate scoring (separate post-classification pass)
# ------------------------------------------------------------------

def _compute_preamble_candidate_score(
    raw_row: RawRow,
    description: str | None,
    is_first_note_in_block: bool,
    block_ends_with_line_item: bool,
    sheet_config: SheetConfig,
) -> tuple[int, list[str]]:
    """
    Score a NOTE row on how "preamble-like" it looks. Used by Phase 3 wizard
    to surface promotion candidates. NOT used by parser classification logic.

    Score breakdown (0-5):
      - Bold formatting on description cell: +2
      - First note in a contiguous note-block (allowing spacers) that ends
        at a LINE_ITEM: +2
      - Description short (< 80 chars after strip): +1

    Returns (score, signals_list).
    """
    score = 0
    signals: list[str] = []

    # Find the description column letter from sheet config. MC-1: description
    # may map to multiple columns; the bold signal is a per-cell property, so
    # (Option A) it reads the leftmost (Excel-first) description column, routed
    # through the shared helper. Byte-identical when a single column is mapped.
    # The description STRING signal below uses the `description` argument, which
    # the caller passes as the already-joined ClassifiedRow.description.
    desc_cols = _description_columns(sheet_config)
    desc_col: str | None = desc_cols[0] if desc_cols else None

    # Signal 1: bold (+2)
    if desc_col:
        desc_cell = raw_row.cells.get(desc_col)
        if desc_cell and desc_cell.font_bold:
            score += 2
            signals.append("bold")

    # Signal 2: first note in a block ending at a LINE_ITEM (+2)
    if is_first_note_in_block and block_ends_with_line_item:
        score += 2
        signals.append("precedes_line_item_block")

    # Signal 3: short description (+1)
    if description and len(description.strip()) < 80:
        score += 1
        signals.append("short_description")

    return score, signals


def populate_preamble_candidate_scores(
    classified_rows: list[ClassifiedRow],
    sheet_config: SheetConfig,
) -> None:
    """
    Walk the classified rows and populate preamble_candidate_score +
    preamble_candidate_signals on every NOTE row. Mutates rows in place.

    Detects "note blocks" — contiguous sequences of NOTE (allowing SPACER
    between) — and identifies the first NOTE in each block plus whether
    the block terminates at a LINE_ITEM.

    Must be called ONCE PER SHEET after all rows have been individually
    classified via classify_row(). The parse_boq() orchestrator (Phase 2b.2)
    will call this automatically; callers that invoke classify_row() directly
    must call this manually if they need scoring.
    """
    n = len(classified_rows)
    i = 0
    while i < n:
        c = classified_rows[i]
        if c.classification != RowClassification.NOTE:
            i += 1
            continue

        # Found the start of a note block. Walk forward to find the end
        # of the contiguous note-or-spacer sequence and what terminates it.
        block_start = i
        j = i + 1
        while j < n and classified_rows[j].classification in (
            RowClassification.NOTE,
            RowClassification.SPACER,
        ):
            j += 1
        # j is now either out of bounds or pointing at the first non-note/spacer row
        block_ends_with_line_item = (
            j < n and classified_rows[j].classification == RowClassification.LINE_ITEM
        )

        # Score every NOTE in the block
        for k in range(block_start, j):
            row_k = classified_rows[k]
            if row_k.classification != RowClassification.NOTE:
                continue  # skip spacers within the block
            is_first = (k == block_start)
            score, signals = _compute_preamble_candidate_score(
                row_k.raw_row,
                row_k.description,
                is_first_note_in_block=is_first,
                block_ends_with_line_item=block_ends_with_line_item,
                sheet_config=sheet_config,
            )
            row_k.preamble_candidate_score = score
            row_k.preamble_candidate_signals = signals

        i = j  # skip past the processed block


# ------------------------------------------------------------------
# Unit-based PREAMBLE demotion (separate post-classification pass)
# ------------------------------------------------------------------

def _apply_unit_based_demotion_post_pass(classified_rows: list[ClassifiedRow]) -> None:
    """
    Demote PREAMBLE rows that carry a unit value matching any LINE_ITEM unit
    on the same sheet.

    Real preambles never have a unit; a unit on a blank-qty row means the row is
    a rate-only line item whose qty was left blank. Root cause in real BoQs:
    deeply-nested lowercase-letter sl_no sequences increment hierarchy stack depth
    on every letter transition, mislabelling the deepest rows as PREAMBLEs.

    Match is case-sensitive. Must be called BEFORE populate_preamble_candidate_scores().
    Demoted rows: classification → LINE_ITEM, qty → 0.0, is_rate_only → True.
    """
    line_item_units: set[str] = {
        row.unit
        for row in classified_rows
        if row.classification == RowClassification.LINE_ITEM
        and row.unit is not None
    }

    for row in classified_rows:
        if (
            row.classification == RowClassification.PREAMBLE
            and row.qty is None
            and row.unit is not None
            and row.unit in line_item_units
        ):
            row.classification = RowClassification.LINE_ITEM
            row.qty = 0.0
            row.is_rate_only = True


BUG_16_UNIT_INVARIANT_ENABLED: bool = True
# Bug 16 (cluster 1 session 2): classifier invariant -- LINE_ITEM
# requires a non-junk unit. Two clauses gated by this toggle:
# (a) SPACER broadening -- sl_no AND description AND unit all junk -> SPACER;
# (b) LINE_ITEM unit gate -- unit junk -> re-evaluate without LINE_ITEM.
# See plan-doc sec 17.44.

BUG_20_SECTION_HEADER_PROMOTION_ENABLED: bool = True
# Bug 20 anchors 1+2 (cluster 2 session 2, sec 9 #108): promote NOTE rows to
# PREAMBLE level=0 when they appear at positional anchor points (first non-SPACER
# after header row; first non-SPACER after each SUBTOTAL_MARKER). Captures section
# banner rows like "PART-1 AIR DISTRIBUTION SYSTEM" that the classifier puts in
# NOTE because they lack a qty. Anchor 3 (recursive) is deferred to session 6.
# Set False for regression isolation.

# Regex that matches sl_no values that look like genuine section-number codes.
# Used by _is_section_header_candidate to avoid promoting numbered items.
# Covers: numeric ("1", "1.0"), single-letter ("A", "A."), Roman numerals
# ("II", "XIV."), and PART-style codes ("PART-A", "PART-B").
_SECTION_NUMBER_RE = re.compile(
    r"^(\d+\.?\d*|[A-Z]\.?|[IVXLCDM]+\.?|PART-[A-Za-z]+)$",
    re.IGNORECASE,
)


def _first_non_spacer_idx(rows: list, start: int) -> int | None:
    """Return index of first non-SPACER row at or after `start`. None if not found."""
    for i in range(start, len(rows)):
        if rows[i].classification != RowClassification.SPACER:
            return i
    return None


def _is_section_header_candidate(row: "ClassifiedRow") -> bool:
    """
    True iff this row qualifies as a positional section-header banner.

    Accepts NOTE rows that have text content in their description column
    (standard case) or — when description is blank due to merge propagation —
    in their sl_no column, provided the sl_no text does not look like a
    genuine section-number code (numeric, letter, Roman, PART-X).
    """
    if row.classification != RowClassification.NOTE:
        return False
    if row.raw_row.merged_into_row:
        return False  # a merged row stays a Note under its top row (#1788)
    if row.description and row.description.strip():
        return True
    sl = (row.sl_no_value or "").strip()
    if sl and not _SECTION_NUMBER_RE.match(sl):
        return True
    return False


def _promote_section_header(row: "ClassifiedRow") -> None:
    """Promote a NOTE section-header candidate to PREAMBLE level=0 in place."""
    assert row.classification != RowClassification.PREAMBLE
    row.classification = RowClassification.PREAMBLE
    row.preamble_level_override = 0


def _promote_sub_section_header(row: "ClassifiedRow") -> None:
    """Promote a NOTE sub-section-header candidate to PREAMBLE level=1 in place."""
    assert row.classification != RowClassification.PREAMBLE
    row.classification = RowClassification.PREAMBLE
    row.preamble_level_override = 1


def _apply_section_header_note_promotion_post_pass(
    classified_rows: list["ClassifiedRow"],
) -> None:
    """
    Promote NOTE section-banner rows to PREAMBLE via positional anchors.

    Anchor 1: first non-SPACER row in classified_rows (header row is already
    excluded by the orchestrator before this pass is called). Promotes to level=0.
    Anchor 2: first non-SPACER row after each SUBTOTAL_MARKER. Promotes to level=0.
    Anchor 3: first non-SPACER row after each anchor-1/2-promoted PREAMBLE (detected
    via preamble_level_override==0). Promotes to level=1 (sub-section header). Single-
    step recursive only (Reading B, §17.44): level=1 rows are NOT themselves anchors.

    Promoted rows receive preamble_level_override so resolve_hierarchy bypasses
    _determine_preamble_level and assigns the correct level directly.

    Bug 20 anchors 1+2+3 (sec 9 #108 / cluster 2 sessions 2+3).
    """
    if not BUG_20_SECTION_HEADER_PROMOTION_ENABLED:
        return

    # Anchor 1: first non-spacer at sheet start
    idx = _first_non_spacer_idx(classified_rows, 0)
    if idx is not None and _is_section_header_candidate(classified_rows[idx]):
        _promote_section_header(classified_rows[idx])

    # Anchor 2: first non-spacer after each SUBTOTAL_MARKER
    for i, row in enumerate(classified_rows):
        if row.classification == RowClassification.SUBTOTAL_MARKER:
            idx = _first_non_spacer_idx(classified_rows, i + 1)
            if idx is not None and _is_section_header_candidate(classified_rows[idx]):
                _promote_section_header(classified_rows[idx])

    # Anchor 3: first non-spacer after each anchor-1/2-promoted PREAMBLE (level=0).
    # Trigger: preamble_level_override==0 (set by anchors 1+2 above). SUB HEAD rows
    # detected by _determine_preamble_level have preamble_level_override=None at
    # post-pass time and do NOT trigger anchor 3.
    for i, row in enumerate(classified_rows):
        if (row.classification == RowClassification.PREAMBLE
                and row.preamble_level_override == 0):
            idx = _first_non_spacer_idx(classified_rows, i + 1)
            if idx is not None and _is_section_header_candidate(classified_rows[idx]):
                _promote_sub_section_header(classified_rows[idx])


BUG_19_PRICED_PREAMBLE_PROMOTION_ENABLED: bool = True
# Bug 19 (sec 9 #106): promote LINE_ITEM rows whose sl_no belongs to the
# PREAMBLE signature family in their region. Fires when the target's
# first_numeric_token extends monotonically beyond the max fnt seen among
# nearby PREAMBLEs with the same pattern_signature (±20-row window).
# Catches safron "priced section headers" 8.0, 9, 10.0. Set False for
# regression isolation.


def _apply_priced_preamble_promotion(
    classified_rows: list["ClassifiedRow"],
    window_size: int = 20,
) -> None:
    """
    Promote LINE_ITEM rows whose sl_no extends a PREAMBLE section sequence.

    Fires only when ALL three conditions hold in the backward (preceding)
    window of size window_size:
      1. At least 2 PREAMBLE rows share the same pattern_signature as target.
      2. Their first_numeric_token values form a gap-free consecutive sequence
         (e.g. {3,4,5,6,7} — no skipped integers).
      3. The target's fnt is exactly max(preamble_fnts) + 1 (one-step extension).

    Backward-only scan: PREAMBLEs ahead of the target belong to future sections
    and must not contribute to the anchor set. Forward rows are excluded.
    Rows are processed in document order so earlier promotions inform later
    ones (e.g. safron 8.00 promoted before 9.00 is evaluated, then 9.00 is
    in the backward window when 10.00 is checked).

    Safety: isolated PREAMBLE anchors (len=1), non-contiguous sequences, or
    target fnt ≠ max+1 all block promotion — prevents false promotions in
    sheets where X.0 items are genuine LINE_ITEMs (e.g. snitch electrical).

    Bug 19 (sec 9 #106).
    """
    if not BUG_19_PRICED_PREAMBLE_PROMOTION_ENABLED:
        return

    # Local import avoids circular dependency (hierarchy imports classifier).
    from nirmaan_stack.services.boq_parser.hierarchy import (  # noqa: PLC0415
        first_numeric_token,
        pattern_signature,
    )

    n = len(classified_rows)
    for idx, row in enumerate(classified_rows):
        if row.classification != RowClassification.LINE_ITEM:
            continue

        sl_no = (row.sl_no_value or "").strip()
        if not sl_no:
            continue

        fnt = first_numeric_token(sl_no)
        if fnt is None:
            continue  # non-numeric sl_no — not a section-level code

        sig = pattern_signature(sl_no)
        if not sig:
            continue

        # Collect fnt values of PREAMBLEs with same sig in the BACKWARD window
        # only. We ask "does this row extend a previously-established sequence?"
        # — forward rows belong to future sections and must be excluded.
        # Promotions earlier in this pass are reflected (8.0 promoted before
        # 9.0 is evaluated), so the backward scan builds the sequence correctly.
        start = max(0, idx - window_size)

        preamble_fnts: set[int] = set()
        for i in range(start, idx):
            r = classified_rows[i]
            if r.classification != RowClassification.PREAMBLE:
                continue
            r_sl = (r.sl_no_value or "").strip()
            if not r_sl:
                continue
            r_sig = pattern_signature(r_sl)
            if r_sig != sig:
                continue
            r_fnt = first_numeric_token(r_sl)
            if r_fnt is not None:
                preamble_fnts.add(r_fnt)

        if not preamble_fnts:
            continue  # no PREAMBLE anchor with matching sig — cannot infer

        # Strict adjacent-extension rule: promote only when the PREAMBLE fnts
        # in the window form a gap-free consecutive sequence (e.g. {3,4,5,6,7}),
        # at least two anchors are present, and the target's fnt is exactly one
        # beyond the current max. This prevents false promotions in sheets where
        # X.0 items can be genuine LINE_ITEMs (e.g. snitch electrical 3.0–12.0
        # after PREAMBLE 2.0 — preamble_fnts={2}, len=1 → blocked).
        sorted_fnts = sorted(preamble_fnts)
        max_p_fnt = sorted_fnts[-1]
        is_contiguous = (max_p_fnt - sorted_fnts[0]) == (len(sorted_fnts) - 1)
        if not (len(sorted_fnts) >= 2 and is_contiguous and fnt == max_p_fnt + 1):
            continue

        row.classification = RowClassification.PREAMBLE
        row.promoted_from_line_item = True


def _is_unit_blank_or_junk(value) -> bool:
    """Trimmed empty OR no alphabetic characters."""
    if value is None:
        return True
    s = str(value).strip()
    if not s:
        return True
    return not any(c.isalpha() for c in s)


def _is_sl_no_blank_or_junk(value) -> bool:
    """Trimmed empty OR no alphanumeric characters."""
    if value is None:
        return True
    s = str(value).strip()
    if not s:
        return True
    return not any(c.isalnum() for c in s)


def _is_description_blank_or_junk(value) -> bool:
    return _is_sl_no_blank_or_junk(value)


# ------------------------------------------------------------------
# classify_row()
# ------------------------------------------------------------------

def classify_row(
    raw_row: RawRow,
    sheet_config: SheetConfig,
    global_settings: GlobalSettings,
) -> ClassifiedRow:
    """
    Classify a single RawRow in isolation and extract normalized fields.

    Evaluation order (first match wins):
      1. Spacer        — blank row
      2. Header repeat — 3+ mapped columns contain their role's header keywords
      3. Subtotal      — description matches known total patterns OR any amount
                         column carries a =SUM( formula
      4. Qty extraction — decides LINE_ITEM / PREAMBLE / NOTE
    """

    # ---------------------------------------------------------------- #
    # Step 1: Spacer                                                     #
    # ---------------------------------------------------------------- #
    if raw_row.is_blank():
        return ClassifiedRow(raw_row=raw_row, classification=RowClassification.SPACER)

    # ---------------------------------------------------------------- #
    # Precompute role → [col_letter] lookup                             #
    # ---------------------------------------------------------------- #
    col_map = sheet_config.column_role_map

    role_to_cols: dict[str, list[str]] = {}
    for col_letter, col_role in col_map.items():
        role_to_cols.setdefault(col_role.role, []).append(col_letter)

    def _first_col(role: str) -> str | None:
        cols = role_to_cols.get(role, [])
        return cols[0] if cols else None

    def _cell(col: str | None) -> CellInfo | None:
        return raw_row.get_cell(col) if col else None

    def _cell_float(role: str) -> float | None:
        c = _cell(_first_col(role))
        return _to_float(c.value) if c else None

    def _cell_str_val(role: str) -> str | None:
        c = _cell(_first_col(role))
        s = _to_str(c.value) if c else ""
        return s if s else None

    # ---------------------------------------------------------------- #
    # Step 2: Header repeat                                              #
    # ---------------------------------------------------------------- #
    kw_hits = 0
    for col_letter, col_role in col_map.items():
        kws = _HEADER_KW.get(col_role.role)
        if not kws:
            continue
        c = raw_row.get_cell(col_letter)
        if c is None or c.value is None:
            continue
        cell_text = _to_str(c.value).lower().rstrip(".:") # Phase 1.9k Mode F — strip trailing . and :
        if any(kw in cell_text for kw in kws):
            kw_hits += 1

    if kw_hits >= 3:
        return ClassifiedRow(
            raw_row=raw_row,
            classification=RowClassification.HEADER_REPEAT,
        )

    # ---------------------------------------------------------------- #
    # Step 3: Subtotal marker                                            #
    # ---------------------------------------------------------------- #
    # MC-1: join ALL mapped description columns (Excel order, " | " separator);
    # a single description column stays byte-identical to pre-MC-1. The same
    # parts feed description_parts_raw so the original columns survive for
    # faithful display. Computed ONCE here; every downstream consumer of
    # desc_raw (subtotal regex, subtotal-marker row, desc_text, the final
    # description, classification) inherits the joined value.
    _desc_parts = _description_parts(raw_row, sheet_config)
    desc_raw = " | ".join(text for _col, _hdr, text in _desc_parts)
    description_parts_raw = _desc_parts

    is_subtotal = False
    if desc_raw:
        for pat in _SUBTOTAL_RE:
            if pat.search(desc_raw):
                is_subtotal = True
                break

    if not is_subtotal:
        for col_letter, col_role in col_map.items():
            if col_role.role not in _AMOUNT_ROLES:
                continue
            c = raw_row.get_cell(col_letter)
            if c and c.is_formula and c.formula:
                if (c.formula.lstrip("+").upper().startswith("=SUM(")
                        and _is_cross_row_sum(c.formula, raw_row.row_number)):
                    is_subtotal = True
                    break

    # No early return for a subtotal (No-attribute-loss / Option B): the row flows
    # through the normal cell extraction below so unit / qty / rates / amounts /
    # per-area dicts are captured onto the ClassifiedRow, then its classification is
    # forced back to SUBTOTAL_MARKER just before the final return (the qty/unit
    # heuristics must not re-derive it). `is_subtotal` (set above) carries that intent.

    # ---------------------------------------------------------------- #
    # Step 4: Rates (needed before qty finalization)                    #
    # ---------------------------------------------------------------- #
    rate_supply = _cell_float("rate_supply")
    rate_install = _cell_float("rate_install")
    rate_combined = _cell_float("rate_combined")
    # Bug 6 (sec 9 #84): fall back to supply + install when rate_combined column blank.
    # Per-area rate summation is semantically invalid (rates are per-unit, not summable
    # across areas); only the supply+install component path is applied here.
    if rate_combined is None and rate_supply is not None and rate_install is not None:
        rate_combined = rate_supply + rate_install
    has_nonzero_rate = any(
        r is not None and r != 0
        for r in (rate_supply, rate_install, rate_combined)
    )

    # ---------------------------------------------------------------- #
    # Step 4 (cont): Qty extraction                                     #
    # ---------------------------------------------------------------- #
    warnings: list[str] = []
    qty_by_area_raw: dict[str, float] = {}
    amount_by_area_raw: dict[str, dict[str, float | None]] = {}
    qty_total_raw: float | None = None
    is_rate_only = False

    ro_markers = (
        sheet_config.rate_only_markers_override
        if sheet_config.rate_only_markers_override is not None
        else global_settings.rate_only_markers
    )
    ro_upper = {m.upper() for m in ro_markers}

    def _parse_qty_cell(col_letter: str) -> tuple[float | None, bool, list[str]]:
        """
        Parse a qty cell value.

        Returns (qty_value, is_rate_only_from_marker, warnings).
        Returns (None, False, []) for a missing column or a blank cell —
        the blank-qty rule (qty=0 when rates present) is applied afterwards.
        """
        c = raw_row.get_cell(col_letter)
        if c is None:
            return None, False, []  # column absent from this row

        val = c.value
        if val is None:
            return None, False, []  # cell present but blank

        if isinstance(val, str):
            stripped = val.strip()
            if not stripped:
                return None, False, []  # empty string = blank
            su = stripped.upper()
            if su in ro_upper:
                return 0.0, True, []
            try:
                return float(stripped), False, []
            except ValueError:
                return (
                    0.0,
                    True,
                    [
                        f"Row {raw_row.row_number}: qty cell value '{val}' is not numeric "
                        f"and not a known rate-only marker — treated as rate-only."
                    ],
                )

        fval = _to_float(val)
        if fval is not None:
            return fval, False, []
        return None, False, []

    # Partition qty-role columns into single vs multi-area
    qty_single_col: str | None = None
    qty_area_cols: list[tuple[str, str]] = []  # (col_letter, area_name)
    for col_letter, col_role in col_map.items():
        if col_role.role == "qty":
            if col_role.area:
                qty_area_cols.append((col_letter, col_role.area))
            else:
                qty_single_col = col_letter
    qty_total_col = _first_col("qty_total")

    qty: float | None = None

    if qty_area_cols:
        # Multi-area sheet — collect per-area qtys, then sum
        for col_letter, area_name in qty_area_cols:
            area_qty, area_ro, area_warns = _parse_qty_cell(col_letter)
            warnings.extend(area_warns)
            if area_ro:
                is_rate_only = True
            if area_qty is not None:  # Policy X: preserve explicit zeros
                qty_by_area_raw[area_name] = area_qty
        qty = sum(qty_by_area_raw.values()) if qty_by_area_raw else None

    elif qty_single_col is not None:
        raw_qty, ro_flag, col_warns = _parse_qty_cell(qty_single_col)
        warnings.extend(col_warns)
        if ro_flag:
            is_rate_only = True
        qty = raw_qty  # may still be None for a blank cell

    # Per-area amount extraction — NESTED dict[area][kind], mirrors rate_by_area_raw
    # (field-set Slice 2a). amount_*_by_area roles -> supply/install/total kinds.
    for col_letter, col_role in col_map.items():
        kind = _AMOUNT_ROLE_TO_KIND.get(col_role.role)
        if kind is None or not col_role.area:
            continue
        area_name = col_role.area
        cell = raw_row.get_cell(col_letter)
        if cell is None or cell.value is None:
            continue  # blank — Policy X: no entry
        amt_val = _to_float(cell.value)
        if amt_val is not None:  # Policy X: explicit 0.0 preserved
            amount_by_area_raw.setdefault(area_name, {})[kind] = amt_val

    # Per-area rate extraction — parallel to amount_by_area_raw (Phase 1.9a)
    rate_by_area_raw: dict[str, dict[str, float | None]] = {}
    for col_letter, col_role in col_map.items():
        kind = _RATE_ROLE_TO_KIND.get(col_role.role)
        if kind is None or not col_role.area:
            continue
        area_name = col_role.area
        cell = raw_row.get_cell(col_letter)
        if cell is None or cell.value is None:
            continue  # blank — Policy X: no entry
        rate_val = _to_float(cell.value)
        if rate_val is not None:  # Policy X: explicit 0.0 preserved
            rate_by_area_raw.setdefault(area_name, {})[kind] = rate_val

    # Per-column notes extraction (append_to_notes role, Phase 1.9b)
    append_notes_raw: dict[str, str] = {}
    for col_letter, col_role in col_map.items():
        if col_role.role != "append_to_notes":
            continue
        cell = raw_row.get_cell(col_letter)
        if cell is None or cell.value is None:
            continue
        value_str = str(cell.value).strip()
        if not value_str:
            continue
        header_label = sheet_config.column_headers.get(col_letter, col_letter)
        append_notes_raw[header_label] = value_str

    # qty_total column overrides if it has a valid value
    if qty_total_col:
        tc = _cell(qty_total_col)
        if tc and tc.value is not None:
            tv = _to_float(tc.value)
            if tv is not None:
                qty = tv
                qty_total_raw = tv  # Policy X: record separately for ResolvedRow

    # Blank-qty rule: blank qty + non-zero rate → rate-only line item
    if qty is None and has_nonzero_rate:
        qty = 0.0
        is_rate_only = True

    # qty=0 with any non-zero rate also means rate-only
    if qty is not None and qty == 0 and has_nonzero_rate:
        is_rate_only = True

    # ---------------------------------------------------------------- #
    # Step 5: Remaining fields                                          #
    # ---------------------------------------------------------------- #
    sl_c = _cell(_first_col("sl_no"))
    sl_no_value = _to_str(sl_c.value) if sl_c else ""

    # desc_raw is already the MC-1 join of all mapped description columns
    # (Excel order, " | " separator); here it is only whitespace-normalized.
    desc_text = _norm_desc(desc_raw) if desc_raw else ""

    unit_c = _cell(_first_col("unit"))
    unit = _to_str(unit_c.value) if unit_c else None
    if not unit:
        unit = None

    amount_supply = _cell_float("amount_supply")
    amount_install = _cell_float("amount_install")
    # The combined-amount scalar role was dropped (field-set Slice 2a): its keywords were
    # re-homed into _HEADER_KW["amount_total"], so a SITC/S&I/Combined header now maps there.
    amount_total_raw = _cell_float("amount_total")
    # Bug 6 (sec 9 #84): priority cascade for cr.amount_total.
    # Priority 1: column value wins when present.
    # Priority 2: supply + install sum (both components required).
    # Priority 3: collapsed sum of nested per-area amounts when both components absent.
    # Warning emitted when Priority 2 fires but per-area source disagrees by > 1.0.
    if amount_total_raw is not None:
        amount_total: float | None = amount_total_raw
    elif amount_supply is not None and amount_install is not None:
        amount_total = amount_supply + amount_install
        if amount_by_area_raw:
            _per_area_sum = _sum_area_amounts(amount_by_area_raw)
            if abs(amount_total - _per_area_sum) > 1.0:
                warnings.append(
                    f"amount_total mismatch: supply+install={amount_total}, "
                    f"per_area_sum={_per_area_sum}, "
                    f"diff={amount_total - _per_area_sum}; using supply+install"
                )
    elif amount_by_area_raw:
        amount_total = _sum_area_amounts(amount_by_area_raw)
    else:
        amount_total = None

    make_model = _cell_str_val("make_model")
    row_notes = _cell_str_val("row_notes")

    # ---------------------------------------------------------------- #
    # Step 5 (cont): Classification decision                            #
    # ---------------------------------------------------------------- #
    if qty is not None:
        # Any resolved qty value (including 0 from RO/blank) → line item
        classification = RowClassification.LINE_ITEM
    elif sl_no_value and desc_text:
        # sl_no + description but no qty → preamble / section header
        classification = RowClassification.PREAMBLE
    elif desc_text and not sl_no_value and not has_nonzero_rate:
        # Description only, no sl_no, no rates → continuation note
        classification = RowClassification.NOTE
    else:
        classification = RowClassification.NOTE
        warnings.append(
            f"Row {raw_row.row_number}: has unclear classification — defaulted to note."
        )

    # ---------------------------------------------------------------- #
    # Bug 16 -- classifier unit invariant                                #
    # ---------------------------------------------------------------- #
    if BUG_16_UNIT_INVARIANT_ENABLED:
        if (_is_sl_no_blank_or_junk(sl_no_value)
                and _is_description_blank_or_junk(desc_text)
                and _is_unit_blank_or_junk(unit)):
            classification = RowClassification.SPACER
            warnings = []
        elif classification == RowClassification.LINE_ITEM and _is_unit_blank_or_junk(unit):
            if sl_no_value and desc_text:
                classification = RowClassification.PREAMBLE
            elif desc_text and not sl_no_value and not has_nonzero_rate:
                classification = RowClassification.NOTE
            else:
                classification = RowClassification.NOTE
                warnings.append(
                    f"Row {raw_row.row_number}: LINE_ITEM blocked by unit invariant."
                )

    # ---------------------------------------------------------------- #
    # Merged rows (spec #1773, #1788)                                    #
    # ---------------------------------------------------------------- #
    # A row below the top of a merge over its Unit / Qty / Rate / Amount belongs to that top row:
    # it is a Note under it, whatever its own cells hold (even its own Sl No). A merged row with no
    # content stays a Spacer: the unit invariant above (junk Sl No, Description and Unit) and the
    # emptiness guard below decide that exactly as for any other row.
    if raw_row.merged_into_row and classification != RowClassification.SPACER:
        classification = RowClassification.NOTE
        warnings = []

    # ---------------------------------------------------------------- #
    # Post-extraction emptiness guard                                    #
    # ---------------------------------------------------------------- #
    # A row classified as NOTE that has no meaningful extracted content is
    # a "ghost note" — typically a template row whose only non-None cell is
    # a computed-zero formula (e.g. =N($D17)*N(E17) with blank qty/rate).
    # JSW Elect B1 has ~70 such rows.  Override to SPACER so they are
    # silently skipped by the hierarchy resolver.
    if classification == RowClassification.NOTE:
        has_any_content = (
            bool(sl_no_value and sl_no_value.strip())
            or bool(desc_text and desc_text.strip())
            or bool(unit and unit.strip())
            or qty is not None
            or rate_supply is not None
            or rate_install is not None
            or rate_combined is not None
            or bool(make_model and make_model.strip())
            or bool(row_notes and row_notes.strip())
        )
        if not has_any_content:
            classification = RowClassification.SPACER
            warnings = []

    # A row detected as a subtotal in Step 3 keeps SUBTOTAL_MARKER regardless of what
    # the qty/unit/ghost-note heuristics above derived — classification is a label, not
    # a data filter (Option B). Warnings from the generic path (e.g. the "unclear
    # classification — defaulted to note" default) are spurious for a subtotal and are
    # dropped to match the pre-Option-B subtotal contract (which emitted none).
    if is_subtotal and not raw_row.merged_into_row:
        classification = RowClassification.SUBTOTAL_MARKER
        warnings = []

    return ClassifiedRow(
        raw_row=raw_row,
        classification=classification,
        sl_no_value=sl_no_value or None,
        description=desc_text or None,
        unit=unit,
        qty=qty,
        qty_total_raw=qty_total_raw,
        is_rate_only=is_rate_only,
        rate_supply=rate_supply,
        rate_install=rate_install,
        rate_combined=rate_combined,
        amount_supply=amount_supply,
        amount_install=amount_install,
        amount_total=amount_total,
        amount_total_raw=amount_total_raw,
        make_model=make_model,
        row_notes=row_notes,
        warnings=warnings,
        qty_by_area_raw=qty_by_area_raw,
        amount_by_area_raw=amount_by_area_raw,
        rate_by_area_raw=rate_by_area_raw,
        append_notes_raw=append_notes_raw,
        description_parts_raw=description_parts_raw,
    )
