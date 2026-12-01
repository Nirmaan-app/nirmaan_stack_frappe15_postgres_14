"""
BoQ wizard -- parse-run functions (Slice 1: pure helpers; Slice 2: worker + endpoint).

Public API:
  assemble_mapping_config(boq_name) -> (MappingConfig, not_eligible: list[str])
  flatten_resolved_row(resolved_row, sheet_name, row_index) -> dict
  flatten_parsed_boq(parsed_boq, boq_name) -> list[dict]
  run_parse(boq_name, sheet_names=None) -> {status, job_id}  [whitelisted endpoint]
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import tempfile
import urllib.parse
from typing import Any

from psycopg2.errors import SerializationFailure
from rq.timeouts import JobTimeoutException

import frappe

from nirmaan_stack.services import background_ops, operation_marker
from nirmaan_stack.services.boq_parser.config import (
    GlobalSettings,
    MappingConfig,
    MasterBoqMetadata,
    SheetConfig,
)
from nirmaan_stack.services.boq_parser.hierarchy import ResolvedRow
from nirmaan_stack.services.boq_parser.orchestrator import ParsedBoq, parse_boq
# Revision review-carry merge seam (ADR-0014 D6/D7, #1102). review_carry imports only frappe +
# the pure services.boq_revision modules -- no cycle back into parse_run.
from nirmaan_stack.api.boq.wizard import ai_run_log
from nirmaan_stack.api.boq.wizard.review_carry import (
    merge_revision_review_carry,
    revision_source_boq,
)

logger = logging.getLogger(__name__)

# JSON fields on BoQ Review Row whose values are Python lists.
# Frappe's get_valid_dict() rejects Python lists for JSON fieldtype with "cannot be a list".
# These MUST be pre-serialized via json.dumps() before doc.insert().
# The four dict-type JSON fields (qty_by_area, amount_by_area, rate_by_area, append_notes_raw)
# are passed as Python dicts and auto-serialized by Frappe -- do NOT dumps those.
# description_parts_raw is a LIST (of (col_letter, header_label, cell_text) triples), so it
# belongs HERE with the list-JSON fields, NOT with the dict append_notes_raw (MC-2).
_LIST_JSON_FIELDS: frozenset[str] = frozenset({
    "attached_notes",
    "classifier_warnings",
    "preamble_candidate_signals",
    "description_parts_raw",
})

# ---------------------------------------------------------------------------
# Per-sheet parse-lifecycle state (#164 A3-backend)
# ---------------------------------------------------------------------------

# An RQ job that STARTED longer ago than this is treated as a dead worker remnant and
# self-healed (20 min); an RQ job still waiting in the queue never is (#1660). Mirrors the
# frontend hub's recovery expectation.
_STALE_PARSE_SECONDS = 1200

# wizard_status values admissible as a parse target under Rule 3. Mirrors
# assemble_mapping_config (the {"Config Done","Parsed"} base; "Finalized"
# joins ONLY under force_reparse). Used for enqueue-time superset marking.
_RULE3_BASE_STATUSES: frozenset[str] = frozenset({"Config Done", "Parsed"})


def _rule3_admissible_statuses(force_reparse: bool) -> frozenset[str]:
    """The wizard_status set a sheet may carry to be a parse target this run."""
    if force_reparse:
        return _RULE3_BASE_STATUSES | {"Finalized"}
    return _RULE3_BASE_STATUSES


def _set_sheet_parse_markers(boq_name: str, sheet_names, value: int) -> None:
    """Set parse_in_progress=value on each named BoQ Sheet Draft row. No commit.

    sheet_name matched VERBATIM (#152). Missing rows are silently skipped.
    """
    for sn in sheet_names:
        child_name = frappe.db.get_value(
            "BoQ Sheet Draft",
            {"parent": boq_name, "parenttype": "BOQs", "sheet_name": sn},
            "name",
        )
        if child_name:
            frappe.db.set_value("BoQ Sheet Draft", child_name, "parse_in_progress", value)


def _clear_all_sheet_parse_markers(boq_name: str) -> None:
    """Blanket-clear parse_in_progress=0 on EVERY sheet draft of this BoQ. No commit.

    A blanket clear (filter on parent/parenttype, all rows) rather than a passed
    list, so it is correct on every worker exit path -- including the top-level
    exception path where the in-loop status writes were rolled back.
    """
    frappe.db.set_value(
        "BoQ Sheet Draft",
        {"parent": boq_name, "parenttype": "BOQs"},
        "parse_in_progress",
        0,
    )


# The savepoint each sheet's writes run in (see _run_parse_worker Step 5).
_SHEET_SAVEPOINT = "boq_parse_sheet"

# The parse is a background operation (ADR 0047; spec #1654, #1668): its kind in the log line, and its time limit,
# counted from when it starts running.
OPERATION_KIND = "boq_parse"
_PARSE_TIMEOUT_SEC = 600

# What the hub shows when a parse fails: the operation's `error`. A parse with no eligible sheet is not a failure;
# it finishes with status "nothing_to_parse".
MISSING_FILE_MESSAGE = (
    "The source file for this BoQ could not be found. It may have been moved or deleted."
)
FETCH_FAILED_MESSAGE = (
    "Could not retrieve the source file. Please try again; if it persists, the file storage may be unavailable."
)
PARSE_FAILED_MESSAGE = (
    "The parser could not process this workbook. The file may be malformed or in an unexpected format."
)
INTERNAL_MESSAGE = (
    "An unexpected error occurred during parsing. Please try again or contact support if it continues."
)


# ---------------------------------------------------------------------------
# Config staleness (#166) -- ONE validation + ONE reason vocabulary, shared by the
# REACTIVE parse-drop path (assemble_mapping_config Rule 3 / Slice 1a) and the
# PROACTIVE read path (get_stale_sheets / Slice 1b) so their verdict + message can
# never diverge.
# ---------------------------------------------------------------------------

def _stale_empty_reason(status: str) -> str:
    """Config-stale reason for a sheet marked configured but with an EMPTY saved blob."""
    return (
        f"Saved configuration is empty although the sheet is marked {status!r}. "
        f"Re-open and save the sheet configuration to re-parse."
    )


def _stale_invalid_reason(exc: Exception) -> str:
    """Config-stale reason for a sheet whose saved blob no longer validates."""
    return f"Saved configuration is no longer valid: {exc}"


def _validate_sheet_blob(blob, sheet_name: str) -> Exception | None:
    """Validate a stored sheet_config blob against the CURRENT SheetConfig model.

    Returns None if it validates, else the validation/parse Exception.

    SINGLE SOURCE OF TRUTH for "does this saved config still validate", shared by the
    REACTIVE parse-drop path (assemble_mapping_config Rule 3 / Slice 1a) and the
    PROACTIVE read path (get_stale_sheets / Slice 1b) -- so the two can never disagree.

    Injects sheet_name before validating: production wizard blobs OMIT sheet_name (the
    6-key shape saved by set_sheet_config), and SheetConfig.sheet_name has no default --
    WITHOUT this injection EVERY blob would false-positive as invalid. The blob is copied
    before injection so the caller's dict is never mutated. A malformed-JSON string (or a
    non-dict blob) is also caught here and returned as the exc, matching the parser's
    treat-as-stale behaviour."""
    try:
        raw = json.loads(blob) if isinstance(blob, str) else blob
        raw = dict(raw)
        raw["sheet_name"] = sheet_name
        SheetConfig.model_validate(raw)
        return None
    except Exception as exc:
        return exc


def assemble_mapping_config(
    boq_name: str, force_reparse: bool = False
) -> tuple[MappingConfig, list[str]]:
    """
    Build a MappingConfig from the saved BOQs + BoQ Sheet Draft records.

    Returns (MappingConfig, not_eligible) where not_eligible is a list of
    sheet_names that were excluded because they are Pending, have unsupported
    statuses, or are Config Done but missing a sheet_config blob.

    Inclusion rules applied in order:
      1. wizard_status in {Hidden, Skip}          -> SheetConfig(skip=True)
      2. sheet_name == BOQs.general_specs_sheet   -> treat_as="master_preamble"
      3. wizard_status in {Config Done, Parsed}   -> deserialize blob, include as data
         (+ "Finalized" ONLY when force_reparse=True -- see below)
      4. anything else (Pending, Parse failed, blank, ...) -> not_eligible

    "Parsed" is treated the same as "Config Done" because the sheet config is still
    valid and a re-run should re-parse configured sheets.

    Force Re-parse (force_reparse): when True, a "Finalized" sheet (one a
    human hand-edited on the review screen and marked checked) is ALSO admitted as
    a data parse target, on the SAME terms as Rule 3 (valid sheet_config blob still
    required; the empty-blob and invalid-blob sub-gates still apply). When False
    (the default, and the normal parse path), "Finalized" stays in
    not_eligible exactly as before -- the flag-gated branch is the ONLY way it
    becomes eligible. A successful re-parse drops it back to "Parsed" via the
    worker's unconditional status-set line (Option A); re-parsing DELETES the prior
    BoQ Review Rows, discarding the human edits/remarks by design.

    GlobalSettings always uses defaults -- no per-BoQ override exists or is wanted.
    """
    if not boq_name or not frappe.db.exists("BOQs", boq_name):
        raise frappe.ValidationError(f"BoQ '{boq_name}' not found")

    boq_doc = frappe.get_doc("BOQs", boq_name)

    master_boq = MasterBoqMetadata(
        boq_name=boq_doc.boq_name or "",
        version=int(boq_doc.version or 1),
        tax_treatment=boq_doc.tax_treatment or "Pre-tax",
        notes=boq_doc.notes or "",
    )
    project = boq_doc.project or ""

    # Build set of general-specs sheet names from child table (Slice 2c).
    # Checked FIRST in the routing loop -- outranks wizard_status so a Skip-designated
    # sheet that is also a general-specs sheet correctly routes to master_preamble.
    general_specs_sheet_names: set[str] = {
        row.source_sheet_name
        for row in (boq_doc.general_specs_sheets or [])
        if row.source_sheet_name
    }

    # GlobalSettings: always use defaults -- no per-BoQ override exists or is wanted.
    global_settings = GlobalSettings()

    sheet_configs: list[SheetConfig] = []
    not_eligible: list[str] = []

    for draft in boq_doc.sheet_drafts:
        sheet_name = draft.sheet_name
        status = draft.wizard_status or ""

        # Rule 1: general-specs set membership -- checked FIRST, outranks wizard_status.
        # The "General specs" effective status is DERIVED from the general_specs_sheets child
        # table per M2.16; wizard_status on the draft row is never set to "General specs".
        # A sheet can legally be designated while its stored wizard_status is still "Skip"
        # (common real-data case: Skip sheet later designated via hub), so the set-membership
        # check must precede the Skip/Hidden branch.
        if sheet_name in general_specs_sheet_names:
            sheet_configs.append(SheetConfig(
                sheet_name=sheet_name,
                treat_as="master_preamble",
            ))
            continue

        # Rule 2: skip / hidden sheets that are NOT the general-specs pointer.
        if status in {"Hidden", "Skip"}:
            sheet_configs.append(SheetConfig(sheet_name=sheet_name, skip=True))
            continue

        # Rule 3: Config Done or Parsed (next lifecycle state after Config Done).
        # Force Re-parse: when force_reparse is set, ALSO admit "Finalized"
        # into this SAME branch -- the blob sub-gates below then apply identically
        # (no parallel branch, no duplicated validation). Without the flag this is
        # byte-for-byte the prior behaviour and "Finalized" falls to Rule 4.
        if status in {"Config Done", "Parsed"} or (
            force_reparse and status == "Finalized"
        ):
            blob = draft.sheet_config
            if not blob:
                logger.warning(
                    "BoQ %s sheet %r: wizard_status=%r but sheet_config is empty; excluding",
                    boq_name, sheet_name, status,
                )
                # STALE (reactive #166): a sheet that LOOKS configured (status
                # Config Done/Parsed/Finalized) but has no saved config -- record a
                # durable reason. ADDITIVE: only the failure fields; wizard_status
                # is left exactly as it was (the sheet still shows its prior state).
                # Reason via the shared builder so the proactive read path (1b) matches.
                _record_parse_failure(
                    boq_name, sheet_name, "Config stale", _stale_empty_reason(status)
                )
                not_eligible.append(sheet_name)
                continue
            # Gate via the SHARED validate helper (1a + 1b single source of truth). It
            # injects sheet_name (production blobs omit it) and catches a malformed blob.
            exc = _validate_sheet_blob(blob, sheet_name)
            if exc is not None:
                logger.warning(
                    "BoQ %s sheet %r: invalid sheet_config (%s); excluding",
                    boq_name, sheet_name, exc,
                )
                # STALE (reactive #166, the core case): a config-field-set change
                # invalidated a pre-existing blob. The validation exc is the precise
                # "which field-set is now invalid" detail that was previously erased to
                # logger.warning only -- capture it as the durable reason. ADDITIVE:
                # wizard_status is untouched (the sheet keeps its prior rows + state).
                _record_parse_failure(
                    boq_name, sheet_name, "Config stale", _stale_invalid_reason(exc)
                )
                not_eligible.append(sheet_name)
                continue
            # Valid -> build the SheetConfig the parser consumes. _validate_sheet_blob is
            # the gating source of truth (shared with get_stale_sheets); we re-validate
            # here only to obtain the model object -- a cheap pure-Python re-parse,
            # behaviour-identical to the prior single-validate.
            raw = json.loads(blob) if isinstance(blob, str) else blob
            raw = dict(raw)
            raw["sheet_name"] = sheet_name
            sc = SheetConfig.model_validate(raw)
            sheet_configs.append(sc)
            continue

        # Rule 4: everything else (Pending, Parse failed, blank, ...) -> not_eligible.
        not_eligible.append(sheet_name)

    if not sheet_configs:
        raise frappe.ValidationError(
            f"BoQ '{boq_name}' has no eligible sheets for parsing. "
            "Mark at least one sheet as Config Done."
        )

    config = MappingConfig(
        project=project,
        master_boq=master_boq,
        global_settings=global_settings,
        sheets=sheet_configs,
    )
    return config, not_eligible


@frappe.whitelist()
def get_stale_sheets(boq_name: str = None) -> dict:
    """READ-ONLY: which of a BoQ's sheets have a STALE saved config (Slice 1b, proactive #166).

    A sheet is STALE iff it would be a DATA parse target (mirroring assemble_mapping_config's
    Rule-3 routing under force_reparse=False) AND its saved sheet_config blob fails validation
    against the CURRENT SheetConfig model -- i.e. a code change to the config field-set / role
    vocabulary / validators silently invalidated a blob the user never touched. This surfaces
    the SAME "reconfigure this sheet" condition Slice 1a persists REACTIVELY at parse-drop, but
    PROACTIVELY, before a parse is ever triggered.

    Detection is validate-on-read via the SHARED _validate_sheet_blob helper (the exact
    SheetConfig.model_validate the parser runs), so the proactive flag and the reactive
    parse-drop verdict can never diverge. Tracks the live model automatically -- NO stamp,
    NO schema field, NO migration.

    ROUTING PARITY (no new gating; mirrors assemble_mapping_config exactly):
      - general-specs pointer (BOQs.general_specs_sheets) -> master_preamble, never stale.
      - Hidden / Skip -> skip=True, never stale.
      - Pending / Parse failed / Finalized / blank -> not a data sheet here, never stale
        (UNCONFIGURED is not stale -- no cry-wolf; Finalized is data-eligible only under
        force_reparse, which this normal read does not assume).
      - Config Done / Parsed (the Rule-3 base set) with a NON-EMPTY blob -> validate; an
        invalid blob is STALE (reason = the validation detail).
      - Config Done / Parsed with an EMPTY blob -> STALE, mirroring 1a's empty-on-done case
        (reason = the same generic empty message via the shared builder).

    PURE READ: computes on read and returns; writes NOTHING (no set_value/insert/save/commit).

    Returns {"stale_sheets": [{"sheet_name": <verbatim #152>, "reason": str}, ...]}.
    Missing/unknown boq_name -> frappe.throw.
    URL: /api/method/nirmaan_stack.api.boq.wizard.parse_run.get_stale_sheets
    """
    if not boq_name:
        frappe.throw("boq_name is required.", title="Missing field: boq_name")
    if not frappe.db.exists("BOQs", boq_name):
        frappe.throw(f"BOQs '{boq_name}' not found.", title="Not found")

    boq_doc = frappe.get_doc("BOQs", boq_name)

    # Same general-specs pointer read assemble_mapping_config uses (Rule 1).
    general_specs_sheet_names: set[str] = {
        row.source_sheet_name
        for row in (boq_doc.general_specs_sheets or [])
        if row.source_sheet_name
    }

    stale_sheets: list[dict] = []
    for draft in boq_doc.sheet_drafts:
        sheet_name = draft.sheet_name
        status = draft.wizard_status or ""

        # Rule 1 parity: general-specs -> master_preamble (no column map), never stale.
        if sheet_name in general_specs_sheet_names:
            continue
        # Rule 2 parity: Hidden / Skip -> skip=True, never stale.
        if status in {"Hidden", "Skip"}:
            continue
        # Rule 3 parity (force_reparse=False read semantics): only the base data statuses
        # are candidates. Pending / Parse failed / Finalized / blank are not data sheets ->
        # not "stale", just not configured-as-data here (no cry-wolf on unconfigured sheets).
        if status not in _RULE3_BASE_STATUSES:
            continue

        blob = draft.sheet_config
        if not blob:
            # EMPTY-on-done: mirror 1a EXACTLY (1a flags an empty blob on a configured
            # status as Config stale). Same reason via the shared builder.
            stale_sheets.append({
                "sheet_name": sheet_name,  # verbatim (#152)
                "reason": _stale_empty_reason(status),
            })
            continue
        exc = _validate_sheet_blob(blob, sheet_name)
        if exc is not None:
            stale_sheets.append({
                "sheet_name": sheet_name,  # verbatim (#152)
                "reason": _stale_invalid_reason(exc),
            })

    return {"stale_sheets": stale_sheets}


def flatten_resolved_row(
    resolved_row: ResolvedRow,
    sheet_name: str,
    row_index: int,
) -> dict[str, Any]:
    """
    Map a parser ResolvedRow to a flat dict of BoQ Review Row field values.

    JSON fields (attached_notes, qty_by_area, amount_by_area, rate_by_area,
    classifier_warnings, preamble_candidate_signals,
    append_notes_raw, description_parts_raw) are returned as Python objects
    (lists and dicts).

    Frappe insert behaviour for JSON fieldtype:
      - dict values: auto-serialized by Frappe (pass as-is)
      - list values: REJECTED by Frappe with "cannot be a list" unless the caller
        pre-serializes them via json.dumps() before doc.insert(). The list fields
        are: attached_notes, classifier_warnings,
        preamble_candidate_signals, description_parts_raw.

    The 'boq' field is NOT included here; flatten_parsed_boq injects it.

    The 'boq' field is NOT included here; flatten_parsed_boq injects it.
    """
    cr = resolved_row.classified_row

    return {
        "sheet_name": sheet_name,
        "source_row_number": cr.raw_row.row_number,
        # Spec #1773: the Excel row of the vertical merge's top this row sits below; 0 = not merged.
        "merged_into_row": cr.raw_row.merged_into_row or 0,
        "row_index": row_index,
        "classification": cr.classification.value,
        # -1 = "no parent" sentinel; Frappe coerces Int None->0, and 0 is a valid row
        # index, so None must be stored as -1 to stay unambiguous.
        # resolve_effective (review_screen.py) translates -1 back to None on read.
        "parent_index": resolved_row.parent_index if resolved_row.parent_index is not None else -1,
        # -1 = "no human override" sentinel (agreement #54). A freshly-parsed row has no
        # human edit, so human_parent must be written explicitly as -1. Without this,
        # Frappe coerces the unset Int field to 0 on insert. 0 is a valid row index and
        # resolve_effective treats human_parent >= 0 as a real override, falsely parenting
        # every row to row 0 and collapsing the entire tree.
        "human_parent": -1,
        "level": resolved_row.level,
        "path": resolved_row.path or "",
        "attached_to_index": resolved_row.attached_to_index,
        # list[str] -- stored as JSON array
        "attached_notes": resolved_row.attached_notes,
        "promoted_from_line_item": cr.promoted_from_line_item,
        "preamble_level_override": cr.preamble_level_override,
        "sl_no_value": cr.sl_no_value,
        "description": cr.description,
        "unit": cr.unit,
        "make_model": cr.make_model,
        "is_rate_only": cr.is_rate_only,
        "qty_total": resolved_row.qty_total,
        "amount_total": resolved_row.amount_total,
        "rate_supply": cr.rate_supply,
        "rate_install": cr.rate_install,
        "rate_combined": cr.rate_combined,
        "amount_supply": cr.amount_supply,
        "amount_install": cr.amount_install,
        # dict[str, float] -- stored as JSON object (resolved post-pass, NOT _raw copy)
        "qty_by_area": resolved_row.qty_by_area,
        "amount_by_area": resolved_row.amount_by_area,
        # dict[str, dict[str, float|None]] -- stored as JSON object
        "rate_by_area": resolved_row.rate_by_area,
        "needs_classification_review": resolved_row.needs_classification_review,
        "review_reason": resolved_row.review_reason,
        # list[str] -- classifier-level warnings on ClassifiedRow
        "classifier_warnings": cr.warnings,
        "preamble_candidate_score": cr.preamble_candidate_score,
        # list[str] -- stored as JSON array
        "preamble_candidate_signals": cr.preamble_candidate_signals,
        "row_notes": cr.row_notes,
        # dict[str, str] -- stored as JSON object
        "append_notes_raw": cr.append_notes_raw,
        # list[(col_letter, header_label, cell_text)] -- LIST-JSON (json.dumps
        # via _LIST_JSON_FIELDS before insert), NOT a dict like append_notes_raw
        "description_parts_raw": cr.description_parts_raw,
        "is_synthetic": resolved_row.is_synthetic,
    }


def flatten_parsed_boq(parsed_boq: ParsedBoq, boq_name: str) -> list[dict[str, Any]]:
    """
    Flatten all sheets in a ParsedBoq to a list of BoQ Review Row field dicts.

    master_preamble sheets produce no rows (their text lives on ParsedBoq.master_preamble).
    row_index is the 0-based position within each sheet's resolved_rows list.
    Each dict includes 'boq': boq_name.
    """
    rows: list[dict[str, Any]] = []
    for parsed_sheet in parsed_boq.sheets:
        for row_index, resolved_row in enumerate(parsed_sheet.resolved_rows):
            d = flatten_resolved_row(resolved_row, parsed_sheet.sheet_name, row_index)
            d["boq"] = boq_name
            rows.append(d)
    return rows


# ---------------------------------------------------------------------------
# Slice 2 -- background worker + endpoint
# ---------------------------------------------------------------------------

@frappe.whitelist(methods=["POST"])
def run_parse(boq_name: str = None, sheet_names=None, force_reparse=False, op_id=None):
    """
    Start the parse of a BoQ as a background operation (ADR 0047; spec #1654, #1668). Returns at once.

    sheet_names=None  -> parse all eligible Config Done/Parsed sheets.
    sheet_names=[...] -> parse only the named subset (per-sheet re-parse).

    force_reparse=False (default) -> normal parse path; "Finalized"
        sheets stay ineligible exactly as before.
    force_reparse=True -> Force Re-parse; "Finalized" sheets become
        eligible data parse targets (see assemble_mapping_config).

    `op_id` is the browser-made operation id (a lowercase UUID). The reply is the operation's status record; the hub
    follows it with `api/background_ops.get_status`. The finished record's `result` is the parse's outcome (see
    _run_parse_worker); a parse that fails ends the operation failed, with the server's words in its `error`. The
    same user repeating an `op_id` gets the existing record back and nothing is queued again.

    URL: /api/method/nirmaan_stack.api.boq.wizard.parse_run.run_parse
    """
    earlier = background_ops.started_before(op_id)
    if earlier:
        return earlier
    if not boq_name:
        frappe.throw("boq_name is required.", title="Missing field: boq_name")
    if not frappe.db.exists("BOQs", boq_name):
        frappe.throw(f"BOQs '{boq_name}' not found.", title="Not found")

    # sheet_names may arrive as a JSON-string from the HTTP POST body
    if isinstance(sheet_names, str):
        try:
            sheet_names = json.loads(sheet_names)
        except json.JSONDecodeError:
            sheet_names = [sheet_names]

    # force_reparse may arrive as a string ("true"/"1") from the HTTP POST body;
    # coerce to a real bool so the default-False normal path can never be tripped
    # by a truthy non-empty string. Mirrors the sheet_names string-handling above.
    if isinstance(force_reparse, str):
        force_reparse = force_reparse.strip().lower() in ("1", "true", "yes")
    else:
        force_reparse = bool(force_reparse)

    # Double-fire guard + self-heal (#164). If a parse appears in flight, decide
    # whether it is genuinely live (reject) or a stuck remnant of a dead worker
    # (self-heal, then fall through and start fresh).
    if int(frappe.db.get_value("BOQs", boq_name, "parse_in_progress") or 0) == 1:
        state = _maybe_self_heal_parse_state(boq_name)
        if state == "running":
            _throw_parse_in_progress()
        # "cleared" / "cleared_stale" -> the stale state was wiped; proceed.

    # NOTE (ADR-0011 Amendment A1, Update 2026-07-06): the force-reparse directional
    # orphan guard was reverted here. Re-parse is draft-tier-only and inert to the
    # committed/pricing tier -- it orphans nothing on its own; the orphan is realized
    # only at re-commit (guarded in commit_pipeline.commit_boq) and the prior priced
    # version is preserved (is_current versioning). The user is now warned by a soft
    # inline notice in ParseRunDialog (Live pricer named from get_boq_downstream_state)
    # instead of a server confirm_orphan gate. directional_guard.py is unchanged.

    # Superset marking (#164): flag every sheet that COULD parse this run. If a
    # subset was named, those; otherwise every sheet whose wizard_status is
    # Rule-3-admissible (mirrors assemble_mapping_config). The worker reconciles
    # down to the truly-eligible set once assemble_mapping_config resolves.
    if sheet_names is not None:
        target_sheets = list(sheet_names)
    else:
        admissible = _rule3_admissible_statuses(force_reparse)
        target_sheets = [
            d.sheet_name
            for d in frappe.db.get_all(
                "BoQ Sheet Draft",
                filters={"parent": boq_name, "parenttype": "BOQs"},
                fields=["sheet_name", "wizard_status"],
            )
            if (d.wizard_status or "") in admissible
        ]

    # CLAIM the BoQ BEFORE the operation is queued (#1660): the flag is set only when it is clear, so of two
    # starts that both read it clear only one queues. The loser either finds the flag already set (no row
    # updated) or, its snapshot being older than the winner's commit (REPEATABLE READ), fails to serialize; both
    # are "a parse is already running". Raw SQL skips doc hooks, as the set_value below always did: these
    # lifecycle columns feed no derived field. The flag + the operation id (also its raw rq job id) + timestamp +
    # the per-sheet superset markers land in this request's commit, which is also what queues the operation
    # (background_ops.start), so the work finds them committed. A start whose queue call fails ends its operation
    # failed; the flag then names an RQ job that was never queued, which the next start heals after
    # operation_marker.ENQUEUE_GRACE_SEC.
    try:
        claimed = frappe.db.sql(
            """update "tabBOQs" set parse_in_progress = 1
            where name = %s and coalesce(parse_in_progress, 0) = 0 returning name""",
            (boq_name,),
        )
    except SerializationFailure:
        frappe.db.rollback()
        claimed = None
    if not claimed:
        _throw_parse_in_progress()
    frappe.db.set_value("BOQs", boq_name, {
        "parse_in_progress": 1,
        "parse_job_id": op_id,
        "parse_enqueued_at": frappe.utils.now(),
    })
    _set_sheet_parse_markers(boq_name, target_sheets, 1)
    return background_ops.start(
        OPERATION_KIND,
        "nirmaan_stack.api.boq.wizard.parse_run._run_parse_worker",
        op_id=op_id,
        timeout=_PARSE_TIMEOUT_SEC,
        boq_name=boq_name,
        sheet_names=sheet_names,
        force_reparse=force_reparse,
    )


def _throw_parse_in_progress():
    frappe.throw(
        "A parse is already running for this BoQ. "
        "Wait for it to finish before starting another.",
        title="Parse in progress",
    )


def _clear_parse_state(boq_name: str) -> None:
    """Clear the BoQ flag, RQ job id, enqueue timestamp and every per-sheet marker, and commit."""
    # set_value skips the BOQs doc_events on purpose: validate checks area dimensions and status moves, on_update
    # does nothing, and no hook or derived field reads these three parse-lifecycle columns.
    frappe.db.set_value("BOQs", boq_name, {
        "parse_in_progress": 0,
        "parse_job_id": None,
        "parse_enqueued_at": None,
    })
    _clear_all_sheet_parse_markers(boq_name)
    frappe.db.commit()


def _maybe_self_heal_parse_state(boq_name: str) -> str:
    """
    Decide whether a BoQ with parse_in_progress=1 is genuinely live or a stuck
    remnant of a dead worker, and self-heal the stuck case.

    Assumes the caller has already confirmed BOQs.parse_in_progress == 1.

    Returns:
      "running"       -- the RQ job waits in the queue, or started within the
                         staleness window, or is about to be queued
                         (operation_marker.job_state); ALL state is left untouched.
      "cleared"       -- the RQ job finished / failed / vanished from Redis; the
                         BoQ flag, RQ job id, enqueue timestamp, and every per-sheet
                         marker are cleared and committed.
      "cleared_stale" -- the RQ job STARTED more than _STALE_PARSE_SECONDS ago (#1660:
                         never counted from the enqueue, so a parse waiting in the
                         queue is never stale), so it is treated as a dead worker
                         and cleared as above. A legacy flag with no RQ job id is
                         cleared_stale when parse_enqueued_at is past the window.

    Self-heal ALWAYS blanks parse_job_id + parse_enqueued_at (so a subsequent
    check reads "idle", not a re-evaluated stale id).
    """
    info = frappe.db.get_value(
        "BOQs", boq_name, ["parse_job_id", "parse_enqueued_at"], as_dict=True
    )
    raw_job_id = (info.parse_job_id or "") if info else ""
    enqueued_at = info.parse_enqueued_at if info else None

    # Legacy stuck state: flag set but no job id was ever stored.
    if not raw_job_id:
        stale = bool(enqueued_at) and (
            frappe.utils.time_diff_in_seconds(frappe.utils.now(), enqueued_at) > _STALE_PARSE_SECONDS
        )
        _clear_parse_state(boq_name)
        return "cleared_stale" if stale else "cleared"

    state = operation_marker.job_state(raw_job_id, enqueued_at, _STALE_PARSE_SECONDS)
    if state != "running":
        _clear_parse_state(boq_name)
    return state


@frappe.whitelist()
def check_parse_status(boq_name: str = None) -> dict:
    """
    Report the parse-lifecycle state of a BoQ, self-healing a stuck flag (#164).

    @frappe.whitelist() bare -- GET-capable. Ships UNWIRED: no caller yet (the
    hub-mount call lands in a later frontend slice).

    Returns {"state": "idle" | "running" | "cleared" | "cleared_stale"}:
      idle          -- parse_in_progress is not set; nothing to do.
      running       -- a live parse is in flight (see _maybe_self_heal_parse_state).
      cleared / cleared_stale -- a stuck flag was self-healed.

    URL: /api/method/nirmaan_stack.api.boq.wizard.parse_run.check_parse_status
    """
    if not boq_name:
        frappe.throw("boq_name is required.", title="Missing field: boq_name")
    if not frappe.db.exists("BOQs", boq_name):
        frappe.throw(f"BOQs '{boq_name}' not found.", title="Not found")

    if int(frappe.db.get_value("BOQs", boq_name, "parse_in_progress") or 0) != 1:
        return {"state": "idle"}
    return {"state": _maybe_self_heal_parse_state(boq_name)}


def _run_parse_worker(boq_name: str, sheet_names=None, force_reparse: bool = False) -> dict:
    """
    The parse operation's work (runs as its owner, under `background_ops.run`; spec #1654, #1668): fetch
    workbook -> assemble config -> parse -> insert BoQ Review Rows. Returns the outcome as the operation's result,
    or raises, so the operation ends failed in the server's words (the hub shows them).

    The BoQ's "already running?" flag and its per-sheet markers are released on every exit, in their own commit,
    but only while the flag still names this operation: a duplicate ending late frees nothing.
    """
    op_id = getattr(frappe.local, "background_op_id", None)
    try:
        return _parse(boq_name, sheet_names, force_reparse)
    except (frappe.ValidationError, JobTimeoutException):
        _rollback_quietly()
        raise
    except Exception as exc:
        # Roll back FIRST: after a database error the transaction is aborted, and the Error Log write would fail
        # with it (#1657). A rollback that fails (dead connection) must not skip the log.
        _rollback_quietly()
        frappe.log_error(
            title=f"BoQ parse worker: unhandled error for {boq_name}",
            message=frappe.get_traceback(),
        )
        frappe.db.commit()
        raise frappe.ValidationError(INTERNAL_MESSAGE) from exc
    finally:
        _release_parse_state(boq_name, op_id)


def _rollback_quietly() -> None:
    try:
        frappe.db.rollback()
    except Exception:  # noqa: BLE001
        pass


def _release_parse_state(boq_name: str, op_id: str | None) -> None:
    """Clear the BoQ's parse flag, RQ job id, enqueue timestamp and every per-sheet marker, and commit -- only while
    the flag still names `op_id` (None: a worker called outside an operation, which only ever finds no id). Never
    raises: a failed release must not hide the parse's own outcome; the next start heals the flag."""
    try:
        # Raw SQL skips the BOQs doc_events (validate, on_update in hooks.py), as the claim in start's request does:
        # correct here, because those hooks read none of these lifecycle columns and no field is derived from them.
        # The guarded `where` is the point: release only while the flag still names this operation.
        released = frappe.db.sql(
            """update "tabBOQs" set parse_in_progress = 0, parse_job_id = null, parse_enqueued_at = null
            where name = %s and parse_job_id is not distinct from %s returning name""",
            (boq_name, op_id),
        )
        if released:
            _clear_all_sheet_parse_markers(boq_name)
        frappe.db.commit()
    except Exception:  # noqa: BLE001
        _rollback_quietly()
        frappe.log_error(title=f"BoQ parse: releasing the parse flag of {boq_name} failed")


def _parse(boq_name: str, sheet_names, force_reparse: bool) -> dict:
    """
    The parse itself (see _run_parse_worker).

    force_reparse is threaded straight into assemble_mapping_config (the ONLY place
    it changes eligibility); default False keeps the normal parse path unchanged.

    Status lifecycle (per BoQ Sheet Draft.wizard_status):
      Config Done --[success]--> Parsed
      Config Done --[parse_boq failure]--> Parse failed  (global; all eligible sheets)
      Config Done --[insert failure]--> Parse failed  (per-sheet; other sheets continue)
      Parsed      --[re-parse success]--> Parsed  (rows replaced, status stays Parsed)
      Finalized   --[force re-parse success]--> Parsed  (rows replaced; Option A)

    General-specs sheet (treat_as=master_preamble): never set to Parsed; produces no rows.
    Master-preamble text: extracted by parse_boq and written to BOQs.master_preamble when
    non-empty. Falsy result does NOT blank an existing value.

    Returns (the operation's result):
      {status: "success", boq_name, parsed_sheets, not_parsed_sheets, failed_sheets, checks,
       revision_carry (a revision parse that carried something only)}
        checks: {sheet_name: op_id} -- the automatic check started for each parsed sheet, each its own
        background operation (the S2 seam below); the hub follows each by that id.
      {status: "nothing_to_parse", boq_name} -- no sheet was eligible (advisory, not a failure).
    Raises frappe.ValidationError with MISSING_FILE_MESSAGE / FETCH_FAILED_MESSAGE / PARSE_FAILED_MESSAGE.
    """
    # S2 (parse start): heal this BoQ's stale Claude runs; note which sheets were parsed before.
    ai_prior_parsed = ai_run_log.on_parse_start(boq_name)

    tempfile_path = None
    parsed_sheets: list[str] = []
    failed_sheets: list[str] = []
    not_eligible: list[str] = []

    try:
        # Step 1: Fetch the workbook file (S3 or local)
        source_file_url = frappe.db.get_value("BOQs", boq_name, "source_file_url")
        if not source_file_url:
            raise frappe.ValidationError(MISSING_FILE_MESSAGE)

        try:
            tempfile_path = _fetch_boq_file_to_tempfile(source_file_url)
        except Exception:
            frappe.log_error(title="BoQ parse: file fetch failed", message=frappe.get_traceback())
            frappe.db.commit()
            raise frappe.ValidationError(FETCH_FAILED_MESSAGE)

        # Step 2: Assemble mapping config (applies FIX: sheet_name injection in Rule 3)
        # force_reparse admits "Finalized" sheets here and nowhere else.
        try:
            config, not_eligible = assemble_mapping_config(boq_name, force_reparse=force_reparse)
        except frappe.ValidationError as exc:
            logger.error("BoQ %s: assemble_mapping_config failed: %s", boq_name, exc)
            frappe.db.commit()  # Rule 3's config-stale reasons (_record_parse_failure) ride this commit
            return {"status": "nothing_to_parse", "boq_name": boq_name}

        # Step 3: If sheet_names subset given, narrow config (skip/master_preamble pass through)
        if sheet_names is not None:
            sheet_names_set = set(sheet_names)
            config = MappingConfig(
                project=config.project,
                master_boq=config.master_boq,
                global_settings=config.global_settings,
                sheets=[
                    sc for sc in config.sheets
                    if sc.skip or sc.treat_as == "master_preamble" or sc.sheet_name in sheet_names_set
                ],
            )

        # Collect the data-sheet names that will actually be parsed (for failure labeling)
        eligible_data_sheets = [
            sc.sheet_name for sc in config.sheets
            if not sc.skip and sc.treat_as != "master_preamble"
        ]

        # Reconcile per-sheet parse markers (#164): the enqueue-time superset
        # marking may have flagged sheets that turn out ineligible (general-specs,
        # skip, bad-blob, not-admissible, or outside a named subset). Clear all
        # then re-mark the truly-eligible set, and commit so the UI reflects the
        # resolved set DURING the parse.
        _clear_all_sheet_parse_markers(boq_name)
        _set_sheet_parse_markers(boq_name, eligible_data_sheets, 1)
        frappe.db.commit()

        # Step 4: Run parser (handles skip + master_preamble internally)
        try:
            parsed = parse_boq(tempfile_path, config)
        except Exception as exc:
            err = frappe.log_error(
                title=f"BoQ parse: parse_boq failed for {boq_name}",
                message=frappe.get_traceback(),
            )
            # PARSER-FAILED (reactive #166): the reason was previously only in the
            # coarse error_code + the Error Log. Fold a durable per-sheet reason into
            # the EXISTING "Parse failed" status write (same set_value, no new/changed
            # status). parse_boq has no per-sheet isolation (DA-1), so every eligible
            # sheet is attributed the same parser error -- matching today's behaviour.
            reason = _reason_with_ref(f"Parser failed: {exc}", err)
            failed_at = frappe.utils.now()
            for sn in eligible_data_sheets:
                _set_draft_status(boq_name, sn, "Parse failed", extra_fields={
                    "parse_failure_category": "Parser error",
                    "parse_failure_reason": reason,
                    "parse_failure_at": failed_at,
                })
            frappe.db.commit()
            raise frappe.ValidationError(PARSE_FAILED_MESSAGE) from exc

        # Step 5: Persist results per-sheet.
        # Read-site 2: query child table for general-specs sheet names to gate the
        # "mark Parsed" step -- general-specs sheets must never receive "Parsed" status.
        general_specs_sheet_names_worker: set[str] = {
            row.source_sheet_name
            for row in frappe.db.get_all(
                "BoQ General Specs Sheet",
                filters={"parent": boq_name, "parenttype": "BOQs"},
                fields=["source_sheet_name"],
            )
            if row.source_sheet_name
        }

        # Revision review-carry (ADR-0014 D6/D7, #1102): read the origin ONCE. None for every
        # non-revision parse -> the per-sheet merge seam below is skipped and the parse stays
        # byte-identical.
        revision_source_boq_name = revision_source_boq(boq_name)
        # {sheet_name: {"copied", "needs_review", "total"}} -- W5's per-sheet carry report.
        # Stays EMPTY for a non-revision parse, so the done payload is byte-identical there.
        revision_carry_by_sheet: dict = {}

        for parsed_sheet in parsed.sheets:
            sheet_name = parsed_sheet.sheet_name
            # Per-sheet, reset each iteration: the S2 sheet-level change events (shift blocks +
            # removed originals). Stays None for every non-revision sheet, and the status write
            # below then omits the field entirely so that path is byte-identical.
            sheet_change_summary = None
            # Each sheet's writes run inside their own savepoint (#1657): a DATABASE error aborts the whole
            # transaction, so without it one sheet's error would take every other sheet's rows down with it.
            # Rolling back to it undoes only this sheet's writes and makes the transaction usable again.
            frappe.db.savepoint(_SHEET_SAVEPOINT)
            try:
                # Re-parse safety: delete existing rows before inserting.
                # On failure the compensating delete in the except block cleans up partials.
                frappe.db.delete("BoQ Review Row", {"boq": boq_name, "sheet_name": sheet_name})

                for row_index, resolved_row in enumerate(parsed_sheet.resolved_rows):
                    row_dict = flatten_resolved_row(resolved_row, sheet_name, row_index)
                    row_dict["boq"] = boq_name
                    for field in _LIST_JSON_FIELDS:
                        if isinstance(row_dict.get(field), list):
                            row_dict[field] = json.dumps(row_dict[field])
                    doc = frappe.new_doc("BoQ Review Row")
                    doc.update(row_dict)
                    doc.insert(ignore_permissions=True)

                # Revision review-carry MERGE SEAM (ADR-0014 D6/D7, #1102): AFTER the insert
                # loop (final row_index es exist for the relational re-point) and BEFORE the
                # Parsed status write. Runs ONLY for a revision sheet; the merge no-ops for an
                # unmapped/general-specs sheet. A failure raises into the except block below,
                # which compensating-deletes the sheet's rows + marks "Insert error" (D7's
                # ready-made durable failure channel) -- the same transaction as the inserts.
                if revision_source_boq_name:
                    carry_counts = merge_revision_review_carry(
                        boq_name, sheet_name, revision_source_boq_name
                    )
                    # S2: the sheet-level events ride the draft, not the socket payload -- they are
                    # read by the review screen (which already loads the draft) and would only bloat
                    # a broadcast the hub modal never reads. Popped so the payload keeps the lean
                    # {copied, needs_review, total, reason_counts} shape.
                    sheet_change_summary = carry_counts.pop("change_summary", None)
                    # W5 (A8): the merge already computes {copied, needs_review, total} per sheet
                    # and used to DROP it on the floor, so the parse-completion modal could only
                    # say "Parsed: <names>" and the user had no idea how much carried. Keep it,
                    # keyed by sheet, for the done payload. VERBATIM sheet_name (#152).
                    #
                    # `total > 0` only: the merge returns all-zeros for a sheet it no-ops on (a
                    # declared-New sheet, a general-specs sheet, a source with no committed
                    # nodes). Reporting "0 of 0 copied" for those is noise, not information -- a
                    # New sheet has nothing to carry BY DEFINITION and the user knows it.
                    if carry_counts.get("total"):
                        revision_carry_by_sheet[sheet_name] = carry_counts

                # Mark Parsed -- but NOT general-specs sheets (they are not data sheets).
                # Stamp parse-history fields alongside status in the same DB write so the
                # frontend can distinguish "never parsed" from "Config Done after config change".
                if sheet_name not in general_specs_sheet_names_worker:
                    # CLEAR-ON-SUCCESS (reactive #166): a sheet that now parses cleanly
                    # must not carry a stale failure notice. Clear the three failure
                    # fields in the SAME set_value as the status/parse-history write.
                    parsed_fields = {
                        "has_prior_parse": 1,
                        "last_parsed_at": frappe.utils.now(),
                        "parse_failure_category": None,
                        "parse_failure_reason": None,
                        "parse_failure_at": None,
                    }
                    if revision_source_boq_name:
                        # S2: rides the SAME set_value -- no new write site. Written on every
                        # revision sheet including the None case, so a re-parse that resolves the
                        # last change clears a stale blob rather than leaving it to contradict the
                        # rows. The key is ABSENT off a revision, keeping that path byte-identical.
                        # json.dumps explicitly: a JSON field handed a Python object through
                        # set_value is the `description_parts_raw` resave-crash class of bug.
                        parsed_fields["revision_change_summary"] = (
                            json.dumps(sheet_change_summary) if sheet_change_summary else None
                        )
                    _set_draft_status(boq_name, sheet_name, "Parsed", extra_fields=parsed_fields)

                frappe.db.release_savepoint(_SHEET_SAVEPOINT)
                parsed_sheets.append(sheet_name)

            except Exception as exc:
                frappe.db.rollback(save_point=_SHEET_SAVEPOINT)
                err = frappe.log_error(
                    title=f"BoQ parse: sheet '{sheet_name}' insert failed",
                    message=frappe.get_traceback(),
                )
                try:
                    frappe.db.delete("BoQ Review Row", {"boq": boq_name, "sheet_name": sheet_name})
                except Exception:
                    frappe.log_error(
                        title=f"BoQ parse: cleanup after '{sheet_name}' failure failed",
                        message=frappe.get_traceback(),
                    )
                # INSERT-FAILED (reactive #166): fold the durable reason into the
                # EXISTING per-sheet "Parse failed" status write (same set_value).
                reason = _reason_with_ref(f"Row insert failed: {exc}", err)
                _set_draft_status(boq_name, sheet_name, "Parse failed", extra_fields={
                    "parse_failure_category": "Insert error",
                    "parse_failure_reason": reason,
                    "parse_failure_at": frappe.utils.now(),
                })
                failed_sheets.append(sheet_name)

        # Step 6: Persist preamble text per general-specs sheet.
        # Replace semantics: delete-then-insert per sheet so re-parse updates the child row
        # rather than duplicating it. Falsy text is skipped per row (mirrors old falsy-skip).
        for gs_sheet_name, preamble_text in parsed.master_preambles.items():
            if not preamble_text:
                continue
            frappe.db.delete(
                "BoQ General Specs Sheet",
                {"parent": boq_name, "parenttype": "BOQs", "source_sheet_name": gs_sheet_name},
            )
            child = frappe.new_doc("BoQ General Specs Sheet")
            child.parent = boq_name
            child.parenttype = "BOQs"
            child.parentfield = "general_specs_sheets"
            child.source_sheet_name = gs_sheet_name
            child.preamble_text = preamble_text
            child.insert(ignore_permissions=True)
            logger.info(
                "BoQ %s: sheet %r preamble extracted (%d chars); stored",
                boq_name, gs_sheet_name, len(preamble_text),
            )

        # Step 7: Stamp parsed_at on any successful (possibly partial) completion
        if parsed_sheets:
            frappe.db.set_value("BOQs", boq_name, "parsed_at", frappe.utils.now())

        # Commit the parse before its checks are queued (they read its rows).
        frappe.db.commit()

        # S2 (the ONE seam): the parse is committed -- queue the automatic Claude check, one background
        # operation per sheet that ended "Parsed". Never raises; never runs the check inside this background operation.
        checks = ai_run_log.enqueue_after_parse(boq_name, parsed_sheets, ai_prior_parsed)

        # Step 8: the outcome. `revision_carry` is OMITTED entirely on a non-revision parse, so the result shape
        # is identical there and the frontend's optional read simply stays undefined (W5/A8).
        return {
            "status": "success",
            "boq_name": boq_name,
            "parsed_sheets": parsed_sheets,
            "not_parsed_sheets": not_eligible,
            "failed_sheets": failed_sheets,
            "checks": checks,
            **({"revision_carry": revision_carry_by_sheet} if revision_carry_by_sheet else {}),
        }

    finally:
        if tempfile_path:
            try:
                os.unlink(tempfile_path)
            except OSError:
                pass


def _fetch_boq_file_to_tempfile(source_file_url: str) -> str:
    """
    Fetch the BoQ workbook to a NamedTemporaryFile preserving the real file extension.
    Caller must os.unlink the returned path in a finally block.

    Routing:
      - If 'frappe_gcp_attachment' is not in the URL: treat as local/dev path (tests, dev env).
        /private/... and /files/... are resolved via frappe.get_site_path(); bare absolute
        paths (e.g. test fixture paths) are used as-is.  File is copied to a tempfile so the
        caller can safely unlink it without destroying the source.
      - Otherwise: download from S3 via S3Operations.read_file_from_s3.
        Real extension is derived from the 'file_name' query param (set by frappe_gcp_attachment).
        Unlike sheet_preview._fetch_boq_file_to_tempfile (which hardcodes '.xlsx'), this
        version correctly handles '.xlsm' workbooks.
    """
    # Shared with sheet_preview's twin so the openpyxl-hostile-workbook repair has ONE
    # definition. Local import: sheet_preview does not import parse_run, so there is no
    # cycle, and this mirrors how upload_file/revision reach the same module.
    from nirmaan_stack.api.boq.wizard.sheet_preview import (  # noqa: PLC0415
        _repair_fetched_workbook,
    )

    if "frappe_gcp_attachment" not in source_file_url:
        # Local path (dev / test)
        if source_file_url.startswith("/private/") or source_file_url.startswith("/files/"):
            local_path = frappe.get_site_path(source_file_url.lstrip("/"))
        else:
            local_path = source_file_url
        _, ext = os.path.splitext(local_path)
        suffix = ext.lower() if ext.lower() in {".xlsx", ".xlsm"} else ".xlsx"
        tmp = tempfile.NamedTemporaryFile(suffix=suffix, delete=False)
        try:
            shutil.copy2(local_path, tmp.name)
        except Exception as exc:
            try:
                os.unlink(tmp.name)
            except OSError:
                pass
            frappe.throw(f"Failed to read local BoQ file: {exc}", title="File access failed")
        _repair_fetched_workbook(tmp.name, source_file_url)
        return tmp.name

    # S3 path
    from frappe_gcp_attachment.controller import S3Operations  # noqa: PLC0415

    parsed_url = urllib.parse.urlparse(source_file_url)
    params = urllib.parse.parse_qs(parsed_url.query)

    # Derive real extension from file_name query param (frappe_gcp_attachment sets this)
    ext = ".xlsx"
    file_name_list = params.get("file_name")
    if file_name_list:
        raw_name = urllib.parse.unquote(file_name_list[0])
        _, candidate_ext = os.path.splitext(raw_name)
        if candidate_ext.lower() in {".xlsx", ".xlsm"}:
            ext = candidate_ext.lower()

    # Derive S3 key: prefer 'key' query param; fall back to File.content_hash
    key_list = params.get("key")
    if key_list:
        key = key_list[0]
    else:
        key = frappe.db.get_value("File", {"file_url": source_file_url}, "content_hash")
        if not key:
            frappe.throw(
                f"Cannot derive S3 key from source_file_url: {source_file_url!r}",
                title="S3 key not found",
            )

    try:
        s3 = S3Operations()
        response = s3.read_file_from_s3(key)
        file_bytes = response["Body"].read()
    except Exception as exc:
        frappe.throw(
            f"Failed to fetch BoQ file from S3 (key={key!r}): {exc}",
            title="S3 fetch failed",
        )

    tmp = tempfile.NamedTemporaryFile(suffix=ext, delete=False)
    try:
        tmp.write(file_bytes)
    finally:
        tmp.close()
    _repair_fetched_workbook(tmp.name, source_file_url)
    return tmp.name


def _set_draft_status(
    boq_name: str,
    sheet_name: str,
    status: str,
    extra_fields: dict | None = None,
) -> None:
    """Set wizard_status (and optionally extra fields) on the matching BoQ Sheet Draft child row.
    Silently ignores missing rows.  extra_fields is merged in the same db write as wizard_status.
    """
    child_name = frappe.db.get_value(
        "BoQ Sheet Draft",
        {"parent": boq_name, "parenttype": "BOQs", "sheet_name": sheet_name},
        "name",
    )
    if not child_name:
        return
    if extra_fields:
        frappe.db.set_value("BoQ Sheet Draft", child_name, {"wizard_status": status, **extra_fields})
    else:
        frappe.db.set_value("BoQ Sheet Draft", child_name, "wizard_status", status)


def _record_parse_failure(
    boq_name: str,
    sheet_name: str,
    category: str,
    reason: str,
) -> None:
    """Persist a per-sheet parse-failure reason ADDITIVELY (reactive half of #166).

    Writes ONLY the three failure fields (parse_failure_category / _reason / _at) --
    NEVER wizard_status. This is the write vehicle for the STALE case, where
    assemble_mapping_config drops the sheet WITHOUT a status write today and must
    keep doing so (the sheet stays Config Done/Parsed/Finalized; the displayed prior
    rows stay truthful, the notice only clarifies they are from the prior parse). The
    crash paths fold the same three fields into their existing "Parse failed"
    set_value via _set_draft_status(extra_fields=...), so they do not need this.

    sheet_name matched VERBATIM (#152). Missing rows silently skipped. No commit --
    rides the caller's transaction (the worker commits; assemble's writes are flushed
    by the worker's next commit).
    """
    child_name = frappe.db.get_value(
        "BoQ Sheet Draft",
        {"parent": boq_name, "parenttype": "BOQs", "sheet_name": sheet_name},
        "name",
    )
    if not child_name:
        return
    frappe.db.set_value("BoQ Sheet Draft", child_name, {
        "parse_failure_category": category,
        "parse_failure_reason": reason,
        "parse_failure_at": frappe.utils.now(),
    })


def _reason_with_ref(reason: str, error_log_doc: Any) -> str:
    """Append a traceable Error Log handle to a reason when one is available (S2-5).

    frappe.log_error returns the inserted Error Log doc on the normal path (None
    under read_only / defer_insert). NEVER fabricate a handle -- if no name is
    available the reason is returned unchanged.
    """
    name = getattr(error_log_doc, "name", None)
    if name:
        return f"{reason} (ref: Error Log {name})"
    return reason
