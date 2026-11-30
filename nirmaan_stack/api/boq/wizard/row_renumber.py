# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""
Pure renumber-on-insert / reverse-renumber pointer math (ADR-0013 D6, task A-T5).

Extracted VERBATIM from ``template_rows.py`` so BOTH the create-flow review-row path
(``template_rows.create_review_row`` / ``delete_review_row`` on ``BoQ Review Row``) and
the template-editor path (``template_edit.*`` on ``BoQ Template Row``) share ONE parametric
core (ADR-0010 F3-lite: one core, two thin callers). These functions are frappe-free and
byte-behaviourally identical to the originals -- do NOT change their behaviour without
updating BOTH callers + their tests (``test_template_rows.py`` + ``test_template_edit.py``).

The two sentinel conventions these helpers encode (violating them silently corrupts the
row tree):
  - parent_index / human_parent use **-1** = no-parent / root. 0 is a VALID row_index, so a
    pointer of 0 means "child of row 0", never "no parent".
  - attached_to_index uses **0** = not-attached; a POSITIVE value is a real target row_index.
    NEVER conflate the two sentinel spaces.
"""
from __future__ import annotations


def _insert_shift(pointer, insertion_index: int) -> int:
    """Remap ONE parent pointer through an INSERT at insertion_index.

    A pointer is a row_index reference using the -1 sentinel (-1 = no parent / root;
    >= 0 = a real parent row). On insert, every row at row_index >= insertion_index moves
    +1, so any pointer that referenced such a row must also move +1. A -1 (or a pointer
    below the insertion point) is untouched. None (never expected for these Int columns)
    normalizes to the -1 sentinel."""
    if pointer is None:
        return -1
    if pointer < 0:
        return pointer  # -1 sentinel: no parent
    return pointer + 1 if pointer >= insertion_index else pointer


def _delete_remap(pointer, deleted_index: int, grandparent: int) -> int:
    """Remap ONE parent pointer through a DELETE of the row at deleted_index.

    Two effects combined so a child of the deleted row is never left dangling:
      1. RE-POINT: a pointer that referenced the deleted row (== deleted_index) is
         re-pointed to the deleted row's own (effective) parent -- `grandparent` -- so
         the subtree stays connected to the tree (ADR-0013 D6 "tree continuity"). If the
         deleted row was itself a root, grandparent is -1 and the child becomes a root.
      2. SHIFT: every row at row_index > deleted_index moves -1, so any pointer that
         (after re-pointing) references such a row moves -1 too.
    A -1 (no parent) pointer is untouched. grandparent is a PRE-delete row_index; the
    shift step corrects it if it sat above the deleted row."""
    if pointer is None:
        return -1
    if pointer < 0:
        return pointer  # -1 sentinel: no parent
    if pointer == deleted_index:
        pointer = grandparent  # re-point orphaned child to the deleted row's parent
        if pointer is None or pointer < 0:
            return -1
    # Rows after the deleted one shifted down by one; correct any pointer into that range.
    return pointer - 1 if pointer > deleted_index else pointer


def _insert_shift_attached(pointer, insertion_index: int) -> int:
    """Remap attached_to_index (a NOTE row's back-pointer to its preamble) through an INSERT.

    UNLIKE parent_index/human_parent, attached_to_index uses **0** (not -1) as the
    'not attached' sentinel -- verified against live data (all non-note rows store 0; only
    note rows carry a positive target). So ONLY a POSITIVE value is a real row_index
    reference to shift; 0 / None stays 0 / None (not attached). Missing this remap would
    leave a note visually attached to the wrong preamble after a renumber."""
    if not pointer or pointer <= 0:
        return pointer  # 0 / None = not attached
    return pointer + 1 if pointer >= insertion_index else pointer


def _delete_remap_attached(pointer, deleted_index: int, grandparent: int) -> int:
    """Remap attached_to_index through a DELETE, MIRRORING _delete_remap's re-point.

    EA-6a slice 2 (C2a): this used to DETACH (-> 0) when the attached row was deleted, while
    _delete_remap RE-POINTED the same row's parent pointer to the grandparent. That asymmetry
    is exactly the pointer/text split slice 2 exists to remove -- the note's parent survived
    the delete while its attachment did not. Both pointers now re-point together.

    THE TWO SENTINEL SPACES STILL DIFFER and are NOT unified here (owner decision: keep
    attached_to_index in its own space):
      - `grandparent` arrives in the -1 space (-1 = the deleted row was itself a root).
      - this function returns the 0 space (0 = not attached).
    So a -1 grandparent maps to 0: a note whose parent chain ran out has nothing to attach to,
    which is the same outcome the old detach produced -- for that case only.

    KNOWN LIMIT (documented, deliberately NOT fixed): a grandparent of row_index 0 also
    returns 0, which reads as "not attached". The committed blob is DERIVED from the effective
    tree at commit (EA-6a slice 2 C3), so this legacy ambiguity is display-tier only and can
    never reach the AI engines."""
    if not pointer or pointer <= 0:
        return pointer  # not attached
    if pointer == deleted_index:
        if grandparent is None or grandparent < 0:
            return 0  # deleted row was a root -> nothing left to attach to
        pointer = grandparent  # re-point, mirroring _delete_remap
    # Rows after the deleted one shifted down by one; correct any pointer into that range.
    return pointer - 1 if pointer > deleted_index else pointer


_SRN_OFFSET_FALLBACK = 2  # default header_row=1 -> data starts at Excel row 2 (all-synthetic sheet)


def derive_source_row_offset(pairs):
    """Stable data-start offset for a sheet's source_row_number ("Excel Row"), template flow.

    A row freshly inserted in the template editor / Review phase gets source_row_number None
    -> coerced to 0 by the Int field, and the shift loop moves row_index but NOT
    source_row_number; a stray 0 corrupts the committed grid (row_number=0, collisions) and
    HARD-CRASHES the from-scratch priced export (openpyxl rejects row 0). The callers fix this
    by stamping source_row_number = row_index + offset across the whole sheet (fix-forward, no
    backfill; self-heals stray 0s on the next edit). This returns that offset.

    pairs: iterable of (row_index:int, source_row_number:int|None).
    offset = min(source_row_number - row_index) over rows with source_row_number > 0,
    else _SRN_OFFSET_FALLBACK when the sheet has no positively-numbered row (a brand-new /
    all-synthetic sheet; header_row=1 -> data starts at Excel row 2).

    MUST be derived from the CONSISTENT pre-operation rows -- i.e. the sheet state BEFORE an
    insert/delete shifts row_index. Each insert/delete leaves the sheet consistent (srn ==
    row_index + offset), so the pre-operation read is always consistent and the offset is
    STABLE across repeated edits. Deriving it from POST-shift rows (row_index moved, srn did
    not) erodes the offset by 1 per interior insert -- re-introducing the srn 0 this prevents.
    A stray srn <= 0 is excluded from the min, so it never drags the offset down and is healed
    by the stamp. A None source_row_number is treated as "no source row"."""
    positives = [(int(ri), int(srn)) for ri, srn in pairs if srn and int(srn) > 0]
    if not positives:
        return _SRN_OFFSET_FALLBACK
    return min(srn - ri for ri, srn in positives)


def remap_merge_marks(rows_before, srn_after: dict) -> dict:
    """The merged-row marks (spec #1773) after an insert / delete restamped source_row_number.

    A merged row's ``merged_into_row`` names its top row's Excel row (source_row_number), not a
    row_index, so it is remapped by the top row's IDENTITY: the mark follows its top row to the
    top's new Excel row, and becomes 0 (an ordinary row) when the top row is gone (owner,
    2026-11-27) -- deleted by this edit, or never on the sheet (a stale mark would come to name
    whichever row the renumber moved onto that Excel row).

    rows_before: iterable of (name, source_row_number, merged_into_row), read before the edit.
    srn_after:   {name: source_row_number} after the restamp; a deleted row is absent.
    Returns {name: new merged_into_row} for each surviving merged row whose mark changes.
    """
    rows = list(rows_before)
    top_by_excel_row = {srn: name for name, srn, _mark in rows if srn and srn > 0}
    changes = {}
    for name, _srn, mark in rows:
        if not mark or name not in srn_after:
            continue
        top = top_by_excel_row.get(mark)
        new_mark = srn_after.get(top, 0) if top is not None else 0
        if new_mark != mark:
            changes[name] = new_mark
    return changes
