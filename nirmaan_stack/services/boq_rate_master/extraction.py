# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""Rate-attribute extraction runner (RM-3 -> EA-2, N-category).

The SERVER half of the rate helper: assemble the population (rate-editable rows whose resolved
category is an ELIGIBLE rate-master config), then extract product attributes with an independent AI
call that MIRRORS ai_voter wholesale (same ai_settings resolution, same anthropic.Anthropic().
messages.create, same 20-row batching, same 3x retry/backoff, same fail-closed ai_status envelope).
A regex CORROBORATOR tags an attribute corroborated=True where a cheap local pattern AGREES with the
AI value -- DISPLAY METADATA ONLY, it never overrides the AI.

EA-2 (N-category): the run is NO LONGER hardcoded to wiring_cabling. The population spans EVERY
category on the sheet whose active config has BOTH non-empty pipelines AND non-empty attribute
definitions (an empty-pipelines DATA-ONLY config such as lighting_mgmt_system is excluded
automatically -- no special case). Batches are SINGLE-CATEGORY: each batch carries ITS category's
attribute definitions + prompt, 20 rows within a category; progress counts rows across all
categories. Each result row carries its category_id.

MODE SWITCH per category (config.matching_mode):
  - "item_identity": inject the IDENTITY prompt asset; the identity attribute (config.
    identity_attribute_id) is flagged {"identity": true} and its allowed values ARE the category's
    live item catalog (the distinct identity-attr values across that category's active master items
    -- read live, NEVER hardcoded). _coerce_value then enforces catalog membership exactly like any
    other choice vocabulary (a value not in the catalog coerces to null).
  - else: the existing attribute prompt asset, unchanged.

SPLIT (owner ruling): this server side extracts ATTRIBUTES only. VALUES are always (re)computed
client-side by the RM-2 interpreter from the CURRENT master/config -- so a rate/param change flows in
live without re-running the AI. Nothing here imports the interpreter or computes a rate.

FAIL CLOSED: settings disabled / no key -> NO Anthropic client, NO call, every attribute null,
ai_status 'disabled' | 'no_key'. There is NO fallback extraction -- an off toggle is an honest
failure, exactly like the classifier.
"""

import json
import os
import re
import tempfile
import time
from collections import OrderedDict

import frappe

from nirmaan_stack.services.boq_category import persist
from nirmaan_stack.services.boq_rate_master import catalogue_labels
from nirmaan_stack.services.boq_category.ai_voter import _extract_json_array
from nirmaan_stack.services.boq_category.context_builder import build_sheet_context

# Backward-compat default for get_extraction_attribute_defs() (the RM-3 no-arg call): the wiring
# category. EA-2 no longer uses these as the run scope -- the scope is derived per run.
CATEGORY_ID = "wiring_cabling"
DISCIPLINE = "Electrical"

_BATCH = 20
# SR-2: the reply ceiling. 8000 was INHERITED from the classifier voter (CL-1a, 2026-07-06), where
# a reply is one small object per row; RM-3 copied it into a workload whose reply is ~7x heavier and
# nothing revisited it. It only started BINDING on 2026-07-31, when the EA-4 series made 14-attribute
# categories live and the measured reply grew 6.5x (169 -> 1,098 chars/row on the same sheet, same
# category), landing a 20-row batch astride the ceiling. 32000 -- NOT the configured 100000: this
# call is NON-STREAMING with a 300s timeout, and that region is untested. See the SR-2 recon.
_AI_MAX_TOKENS = 32000
_AI_TIMEOUT = 300
_RETRIES = 3
_DEFAULT_MODEL = "claude-opus-4-8"


class ExtractionHalted(Exception):
    """SR-1: a batch could not be completed and the RUN must stop cleanly, KEEPING everything
    extracted so far (the caller saves a partial and the user resumes). Distinguishable from a
    generic failure on purpose -- run_extraction catches exactly this to break out of the batch
    loop and fall through to the normal results assembly.

    `reason` is plain language shown to the pricer; `terminal` records whether the underlying
    error was non-retryable (a usage limit / auth / invalid request) or a transient one that
    exhausted its retries.
    """

    def __init__(self, reason, terminal=True, detail=""):
        super().__init__(reason)
        self.reason = reason
        self.terminal = terminal
        self.detail = detail


class ReplyCeilingExceeded(Exception):
    """SR-2: the provider CUT the reply short because it hit `max_tokens`. The reply is incomplete
    by construction, not malformed by accident.

    Before SR-2 this surfaced ONLY as the downstream
    `ValueError('truncated (unbalanced) JSON array in AI response')` from `_extract_json_array`,
    which is indistinguishable from a genuinely garbled reply. That ambiguity is what made the
    2026-08-02 failures a night of diagnosis instead of a glance at a log line -- and the two cases
    need OPPOSITE responses: a garbled reply is a per-call artifact worth retrying (the SR-1
    default-to-retry rule), while a ceiling cut is DETERMINISTIC for a given batch and will cut at
    the same place on every attempt. Retrying it is guaranteed waste; the only thing that helps is
    asking for less at a time (`_extract_with_ceiling_split`).

    Mirrors the existing precedent in `boq_ai_assist._safe_text`, which already raises on an
    unexpected `stop_reason` -- the pattern existed in this codebase and simply had not been
    applied here.
    """

    def __init__(self, size, max_tokens):
        super().__init__(
            f"The AI reply hit the {max_tokens}-token ceiling on a {size}-row batch and was cut "
            f"off mid-answer."
        )
        self.size = size
        self.max_tokens = max_tokens


# Errors that will NOT clear by trying again: the account/request itself is refused. Retrying these
# burns two guaranteed-failed calls and delays the partial save.
_TERMINAL_MARKERS = (
    "USAGE LIMIT", "USAGE_LIMIT", "QUOTA", "CREDIT BALANCE", "BILLING",
    "AUTHENTICATION", "UNAUTHORIZED", "INVALID_API_KEY", "INVALID API KEY", "PERMISSION_ERROR",
    "INVALID_REQUEST_ERROR",
)


def _job_timeout_in(exc):
    """The queue's JobTimeoutException behind `exc`, or None. The job's time limit fires wherever the worker is,
    in practice inside the AI call, and the Anthropic SDK re-raises it as APIConnectionError FROM the timeout, so
    the chain of causes is walked (as boq_ai_assist.classify_failure does). A catch-all that finds one re-raises
    it: never retried, never turned into a halt, so the suggest worker ends the operation in its time-limit words
    (#1795). Matched by name, as boq_ai_assist._is_job_timeout does, so this module needs no rq import."""
    seen = set()
    cur = exc
    while cur is not None and id(cur) not in seen:
        if type(cur).__name__ == "JobTimeoutException":
            return cur
        seen.add(id(cur))
        cur = cur.__cause__ or cur.__context__
    return None


def _ai_client(api_key, **kwargs):
    """The run's Anthropic client, with the SDK's own hidden retries off (max_retries=0), as boq_ai_assist and
    boq_rate_match.call_runner build theirs. The SDK catches ANY exception raised while it sends, the job's time
    limit included, and retries it as a connection error; with its retries on, a limit that fires mid-call sends a
    second paid request that succeeds, and _job_timeout_in never sees the limit (#1795). _extract_batch's own
    3-attempt loop is the one retry loop. `kwargs` reach the client unchanged (tests pass an http_client)."""
    import anthropic

    return anthropic.Anthropic(api_key=api_key, max_retries=0, **kwargs)


def _is_transient(exc):
    """True when the error is worth retrying -- i.e. everything EXCEPT a positively-identified
    terminal error.

    THE DEFAULT DIRECTION IS LOAD-BEARING. An unrecognised error must keep the pre-SR-1 retry
    behaviour, because that is what it had before; only errors we can positively name as
    non-retryable may fast-fail. Defaulting the other way silently converted retryable failures
    into instant halts -- a TRUNCATED AI reply (ValueError from _extract_json_array) is exactly
    that case, and it is common enough to have caused a production run failure. It is a per-call
    artifact that usually succeeds on the next attempt.

    The transient vocabulary still ADOPTS the existing precedent (boq_ai_assist._TRANSIENT_MARKERS)
    for the positive signals it recognises; the import is LAZY and defensive because boq_ai_assist
    calls frappe.logger("boq_ai") at module load (the documented reason the raw unittest runner
    fails on it), so a module-scope import would extend that constraint to every importer here.
    """
    blob = f"{type(exc).__name__} {exc}".upper()
    if any(marker in blob for marker in _TERMINAL_MARKERS):
        return False
    try:
        from nirmaan_stack.services.boq_ai_assist import _TRANSIENT_MARKERS
    except Exception:
        return True
    if any(marker in blob for marker in _TRANSIENT_MARKERS):
        return True
    return True  # unrecognised -> retry, exactly as before SR-1


def _reply_row_id(el):
    """SLICE 12e-5b2 (owner R3): the row id a reply element names, read exactly as `int(el["id"])` always read it --
    or None where the element carries no usable id (not an object, no "id", null, or not a whole number). The
    caller drops such an element BY NAME (`items_no_id`) instead of letting a KeyError fail the whole batch."""
    if not isinstance(el, dict) or el.get("id") is None:
        return None
    try:
        return int(el["id"])
    except (TypeError, ValueError):
        return None


def _halt_reason_for(exc):
    """Plain-language halt reason for a NON-retryable error, for the pricer -- never the opaque
    'suggest_failed'. Keeps the provider's own words in the detail for the log."""
    blob = f"{type(exc).__name__} {exc}"
    upper = blob.upper()
    if "USAGE LIMIT" in upper or "USAGE_LIMIT" in upper or "CREDIT" in upper or "BILLING" in upper:
        return "The AI account's usage limit was reached, so the run stopped early."
    if "AUTHENTICATION" in upper or "UNAUTHORIZED" in upper or "API KEY" in upper or "API_KEY" in upper:
        return "The AI API key was rejected, so the run stopped early."
    if "PERMISSION" in upper or "FORBIDDEN" in upper:
        return "The AI account is not permitted to run this request, so the run stopped early."
    return "The AI request was refused, so the run stopped early."


# ── Extraction capture: prompt + raw response + per-attribute mapping ───────────────
# PERMANENT instrumentation. It SUPERSEDES the temporary EA-7 payload dump, which is RETIRED --
# EA-7's record (the per-row payload item) is a strict SUBSET of the batch record below, so
# nothing was lost by removing it.
#
# WHY IT EXISTS: `_coerce_value` returns None for EVERY failure and discards the raw value, so a
# value the model RETURNED and we then dropped is byte-identical, in storage, to a value the model
# never returned. That made three defect classes indistinguishable: (i) a readable description was
# sent and nothing came back, (ii) the row text was genuinely ambiguous, (iii) a value came back
# and we dropped / coerced / defaulted it away. This records the assembled prompt, the raw reply
# and the per-attribute raw->coerced mapping, so a drop is visible AS a drop rather than as an
# absence.
#
# ALWAYS-ON, deliberately (standing owner rule 2026-08-11: no dev-only gates -- anything built
# works as-is in production). There is NO flag, and that is load-bearing rather than incidental:
# EA-7 was gated by a module-level constant, and a long-lived RQ worker imports this module ONCE
# at process start and never hot-reloads, so a constant flipped afterwards was silently ignored --
# the pass ran, completed, and produced no dump at all (standing finding #171). Nothing to flip
# means nothing can be stale. Measured cost is ~1.5-3 MB per full audit sweep.
#
# ⚠️ KNOWN LIMIT -- do NOT try to solve it here: this is a SERVER capture. The frontend
# `rateMasterStructure.coerceForMatch` turns a stored value into a catalog match key, and a
# mismatch silently matches NOTHING. So this proves a value reached STORAGE; it cannot see a
# client-side match failure. A row that captures cleanly and still does not price is a frontend
# question, not a contradiction.
CAPTURE_FILENAME = "boq_rate_extraction_capture.jsonl"
CAPTURE_MAX_BYTES = 8 * 1024 * 1024   # roll at 8 MB (~3 full audit sweeps)
CAPTURE_KEEP = 5                      # ... keeping 5 rolled generations, so ~48 MB ceiling
CAPTURE_VERSION = 1                   # record-shape version, so a later reader can branch on it

# The coercion outcome vocabulary. Returned by _coerce_value_ex alongside the value so the capture
# can say WHY a value was dropped without re-deriving the checks at the call site (duplicating
# coercion logic is the exact drift this codebase has been bitten by three times).
COERCE_OK = "ok"
COERCE_OK_SYNONYM = "ok_synonym"          # a variant was mapped to its canonical, then accepted
COERCE_OK_NONE = "ok_none_sentinel"       # the "None" positive-absence sentinel, preserved
COERCE_ABSENT = "absent"                  # the model returned null -- NOT a failure
COERCE_NOT_A_NUMBER = "not_a_number"
COERCE_OUTSIDE_DOMAIN = "outside_numeric_domain"
COERCE_NOT_ALLOWED = "not_an_allowed_choice"
COERCE_NOT_IN_FAMILY_LIST = "not_in_family_list"   # SLICE 4 re-pilot: a values_by_family pick off the family's list
COERCE_NOT_IN_ROW_TEXT = "value_not_found_in_row_text"   # SLICE 4 CHECK 1: an as-stated string absent from the row's own payload (a FLAG, never a drop)

# The POSITIVE-ABSENCE sentinel, as a named constant. The literal already appears in `_coerce_value_ex`
# and in the allow_none prompt block; the slot-paired default scrub is the third reader, and three
# copies of a bare "None" is how a sentinel quietly becomes two different sentinels. Value-identical
# to the frontend's `NONE_SENTINEL` (ratePipelineInterpreter.ts) -- a deliberate cross-language pair.
_NONE_SENTINEL = "None"


def _capture_path():
    """The bench logs directory -- resolved, never hardcoded -- alongside the existing boq_*.log
    family. Returns None if it cannot be resolved or is not writable, so capture can never break a
    run by failing to find somewhere to write.

    ⚠️ UNDER TESTS (`frappe.flags.in_test`, set by `bench run-tests`) it returns a per-process temp
    file instead, never the real log: a full suite once appended 89 mocked records to it, and the
    capture log is the evidence the audits read (CU-0 AC3a, CU-B AC2a). A test that needs the real
    path patches this function, as the existing ones do."""
    if frappe.flags.in_test:
        return os.path.join(tempfile.gettempdir(), "test_%s_%d" % (CAPTURE_FILENAME, os.getpid()))
    try:
        logs = os.path.join(frappe.utils.get_bench_path(), "logs")
        if os.path.isdir(logs) and os.access(logs, os.W_OK):
            return os.path.join(logs, CAPTURE_FILENAME)
    except Exception:
        pass
    return None


def _capture_roll(path):
    """Size-based rotation, hand-rolled on purpose. Frappe's own RotatingFileHandler belongs to the
    `logging` module and does not apply to a plain append like this one -- the EA-7 writer had no
    rotation at all, which was tolerable only because it was temporary and off. Capture is
    always-on, so it MUST bound itself."""
    try:
        if os.path.getsize(path) < CAPTURE_MAX_BYTES:
            return
    except OSError:
        return  # missing / unstatable -> nothing to roll
    try:
        oldest = "%s.%d" % (path, CAPTURE_KEEP)
        if os.path.exists(oldest):
            os.remove(oldest)
        for i in range(CAPTURE_KEEP - 1, 0, -1):
            src, dst = "%s.%d" % (path, i), "%s.%d" % (path, i + 1)
            if os.path.exists(src):
                os.replace(src, dst)
        os.replace(path, path + ".1")
    except OSError:
        pass  # a failed roll must not stop the write, and must not fail the run


def _capture_write(record):
    """Append one JSON line. Wrapped so a capture failure can NEVER fail a run -- instrumentation
    that can break the thing it observes is worse than none. `default=str` guards the raw model
    reply: it is arbitrary model output, and a value that will not serialise must degrade to its
    repr rather than raise."""
    path = _capture_path()
    if not path:
        return None
    try:
        _capture_roll(path)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
        return path
    except Exception as exc:
        timed_out = _job_timeout_in(exc)
        if timed_out is not None:
            raise timed_out     # the job's own limit is not a capture failure (#1795)
        return None


def _usage_of(resp):
    """Token usage off the response object, defensively. Currently DISCARDED by the pipeline --
    recording it here is what retires the inferred-call-count problem."""
    u = getattr(resp, "usage", None)
    if u is None:
        return None
    out = {}
    for k in ("input_tokens", "output_tokens",
              "cache_read_input_tokens", "cache_creation_input_tokens"):
        v = getattr(u, k, None)
        if v is not None:
            out[k] = v
    return out or None


def _capture_common(capture_ctx, rows_batch, kind):
    """The join key back to the suggestion output. `boq` is NOT on the row dict -- it lives only in
    run_extraction's scope and is threaded in through capture_ctx."""
    first = rows_batch[0] if rows_batch else {}
    ctx = capture_ctx or {}
    return {
        "kind": kind,
        "capture_version": CAPTURE_VERSION,
        "ts": frappe.utils.now(),
        "boq": ctx.get("boq"),
        "sheet_name": first.get("sheet_name"),   # VERBATIM, trailing space and all
        "committed_version": first.get("committed_version"),
        "category_id": first.get("category_id"),
        "discipline": first.get("discipline"),
        "excel_rows": [r.get("excel_row") for r in rows_batch],
        # VRF-8 (R-D13): a batch that re-asks rows whose first reply left a required answer out says so
        **({"reask": True} if ctx.get("reask") else {}),
    }


def _store_observe(capture_ctx, rows_batch, kind, **fields):
    """SRS-1 (the Suggest run store): OBSERVATION ONLY. When the runner was handed a `store_cb`, it puts a list under
    `capture_ctx["store_obs"]`; each capture point of `_extract_batch` then also appends what that call sent and got
    back (the same objects the capture line is written from), for the store to split per row. Absent the list (every
    caller but the Suggest worker) this does nothing. It never raises and never feeds back into the batch's result;
    the capture line itself is unchanged (`_capture_common` reads only `boq` / `reask` from the context)."""
    try:
        obs = (capture_ctx or {}).get("store_obs")
        if obs is None:
            return
        first = rows_batch[0] if rows_batch else {}
        obs.append(dict(fields, kind=kind, reask=bool(capture_ctx.get("reask")),
                        category_id=first.get("category_id"), discipline=first.get("discipline")))
    except Exception:  # noqa: BLE001 -- an observation can never break the thing it observes
        pass


def _capture_run_header(boq, sheet_name, committed_version, model, row_count, categories,
                        ai_enabled):
    """THE ANTI-SILENCE DEVICE. Written once per run, UNCONDITIONALLY -- including for a run that
    extracts nothing (AI disabled, no key, no eligible rows).

    The failure mode this exists to kill is the worst kind: with the old dump, absence of output
    was indistinguishable from absence of the phenomenon. A header makes "the code never ran" a
    different observation from "the code ran and nothing happened".

    NOTE: `run_id` is deliberately absent -- it is minted by the API layer (`_suggest_worker`), and
    threading it down would mean editing that module. Join on (boq, sheet_name, committed_version,
    ts) instead.
    """
    return _capture_write({
        "kind": "run_header",
        "capture_version": CAPTURE_VERSION,
        "ts": frappe.utils.now(),
        "boq": boq,
        "sheet_name": sheet_name,
        "committed_version": committed_version,
        "model": model,
        "row_count": row_count,
        "categories": sorted(categories),
        "ai_enabled": bool(ai_enabled),
        "capture": "always-on",   # there is no flag; this states it in the artefact itself
    })


_ROW_CATEGORY = "BoQ Row Category"
_BOQ_NODES = "BOQ Nodes"
_BOQ_SHEET = "BoQ Sheet"
_CONFIG_DOCTYPE = "BoQ Rate Category Config"
_MASTER_ITEM = "BoQ Rate Master Item"

_PROMPT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "boq_category", "prompts")
_ATTR_PROMPT_PATH = os.path.join(_PROMPT_DIR, "boq_rate_attr_extraction_prompt.md")
_IDENTITY_PROMPT_PATH = os.path.join(_PROMPT_DIR, "boq_rate_item_identity_prompt.md")
# EA-4d: the general composite-decomposition prompt -- decompose an assembled unit (a DB filled with
# breakers, a switch point, an industrial socket with a paired MCB, a future HVAC composite) into its
# component SLOTS. Selected by matching_mode == "composite_decomposition".
_DECOMPOSITION_PROMPT_PATH = os.path.join(_PROMPT_DIR, "boq_composite_decomposition_prompt.md")
# SLICE 4 (2026-09-23): the FOURTH prompt asset -- a category whose rows describe a LIST of priceable
# items (ADP: a diffuser with its plenum box, an actuator with its control panel). Selected by
# matching_mode == "item_list"; the three assets above are untouched (pinned byte-identical).
_LIST_PROMPT_PATH = os.path.join(_PROMPT_DIR, "boq_rate_item_list_prompt.md")
_LIST_REVIEW_PROMPT_PATH = os.path.join(_PROMPT_DIR, "boq_rate_item_list_review_prompt.md")   # SLICE 4 CHECK 2
LIST_MODE = "item_list"
# The reserved key an item-list batch uses to carry the parsed items inside a row's result dict until
# `_row_result` lifts it onto the result row as `items`. Never an attribute id.
ITEMS_KEY = "__items__"
# SLICE 4 (owner rulings, checks 1 + 2): the per-row review flags travel beside the items under this key and
# are lifted onto the result row as `item_flags` -- a flag NEVER rewrites a value and never drops an item.
ITEM_FLAGS_KEY = "__item_flags__"


def _read_prompt(path):
    with open(os.path.abspath(path), encoding="utf-8") as fh:
        return fh.read()


# ── config eligibility / kinds / catalog ────────────────────────────────────────────
def _config_kinds(cfg):
    """The master-item kinds this config prices: config.item_kinds if declared, else derived from
    each pipeline's match_master_row params.kind (in declaration order, de-duplicated)."""
    kinds = list(cfg.get("item_kinds") or [])
    if kinds:
        return kinds
    out = []
    for p in (cfg.get("pipelines") or {}).values():
        for s in p.get("steps") or []:
            if s.get("step") == "match_master_row":
                k = (s.get("params") or {}).get("kind")
                if k and k not in out:
                    out.append(k)
    return out


def has_runnable_pricing_rules(cfg):
    """SLICE 12d-2 (owner S1, 2026-10-07) -- does this config carry PRICING RULES THAT RUN? Either
    non-empty top-level `pipelines` (every row-level category; ADP's shared per-item default, which
    really runs for 29 of its 30 unit blocks), OR an item-list pricing block --
    `list_spec.pricing.families` -- whose unit blocks carry their own pipelines (Insulation: 7 of 7).

    ⚠️ WHY THE SECOND ARM EXISTS, measured rather than assumed (`test_fa7_09`): every Insulation
    unit block has its own pipelines, so a top-level `pipelines` entry added merely to satisfy the
    old `pipelines`-only test would be a key that VALIDATES AND NEVER EXECUTES -- the exact defect
    class the owner locked out on 2026-09-10. The generic predicate therefore recognises the place
    an item-list category keeps its rules, and Insulation's `pipelines` stays honestly empty.

    ⚠️ "RUN" IS THE WORD THAT CARRIES THE WEIGHT. Without a top-level default, an item-list block
    runs only if EVERY unit block and every convert option carries pipelines of its own -- a block
    without them would fall back to a default that does not exist and price nothing. So a pricing
    block with un-piped blocks and no default (ADP as it stood at v7, before its default shipped)
    reads NOT runnable, exactly as the slice-5 / slice-6 pins say. No discipline or category is
    named here. PURE; mirrored by `pricingSheetHelper.hasRunnablePricingRules`."""
    if cfg.get("pipelines"):
        return True
    fams = (((cfg.get("list_spec") or {}).get("pricing") or {}).get("families"))
    if not isinstance(fams, dict) or not fams:
        return False
    for fam in fams.values():
        units = (fam or {}).get("units") or {}
        if not isinstance(units, dict) or not units:
            return False
        for blk in units.values():
            if not ((blk or {}).get("pipelines") or {}):
                return False
        for options in ((fam or {}).get("convert") or {}).values():
            for opt in options or []:
                if not ((opt or {}).get("pipelines") or {}):
                    return False
    return True


def config_is_eligible(cfg, configs=None):
    """A config participates in extraction iff it has BOTH pricing rules that run
    (`has_runnable_pricing_rules`: non-empty pipelines, or an item-list pricing block) AND non-empty
    attribute_definitions. Empty-pipelines DATA-ONLY configs (e.g. lighting_mgmt_system, the
    message-only vendor-quote configs, a Pricing Inputs category) are excluded automatically -- NO
    special case.

    SLICE 3 (owner Q-a / Q-b): with `configs` ({(discipline, category_id): cfg}) given, an ALIAS
    config (`alias_of`) is eligible iff its TARGET is -- resolved ONE HOP by `resolve_alias`. A
    target that is missing, or itself an alias (a chain), has no pipelines of its own and is NOT
    eligible. Without `configs` the plain test runs, so an alias on its own is never eligible.

    VRF-4 (owner Q1 A "removed at VRF-4"; D-10): VRF-2a's temporary `calculator_only` clause is REMOVED -- the key is no
    longer allowed anywhere (the validator refuses it by name), so no served config carries it."""
    if configs is not None and alias_target(cfg):
        _d, _c, target = resolve_alias(configs, cfg.get("discipline"), cfg.get("category_id"), cfg)
        return has_runnable_pricing_rules(target) and bool(target.get("attribute_definitions"))
    return has_runnable_pricing_rules(cfg) and bool(cfg.get("attribute_definitions"))


def alias_target(cfg):
    """SLICE 3: the (discipline, category_id) an alias config points at, or None. PURE; reads only
    the config. A malformed key (the validator refuses it at import) reads as no alias."""
    a = (cfg or {}).get("alias_of")
    if not isinstance(a, dict):
        return None
    d, c = a.get("discipline"), a.get("category_id")
    if not isinstance(d, str) or not isinstance(c, str) or not d.strip() or not c.strip():
        return None
    return (d.strip(), c.strip())


def resolve_alias(configs, discipline, category_id, cfg=None):
    """SLICE 3 -- THE ONE alias resolution, called at the recon's two sites (`assemble_population`
    and `run_extraction`, via `_group_context`) and by `config_is_eligible`. Returns
    `(discipline, category_id, cfg)` -- the TARGET triple when `(discipline, category_id)` is an
    alias whose target is loaded, else the row's own triple with its own config (`{}` when none).
    ONE HOP ONLY, by design: a target that is itself an alias is returned as-is (its own pipelines
    are empty, so it is not eligible); nothing loops, nothing errors. `cfg` may be passed when the
    caller already holds it."""
    own = cfg if cfg is not None else (configs.get((discipline, category_id)) or {})
    target = alias_target(own)
    if not target:
        return discipline, category_id, own
    tcfg = configs.get(target)
    if tcfg is None:
        return discipline, category_id, own
    return target[0], target[1], tcfg


def _load_active_configs(disciplines=None):
    """{(discipline, category_id): config_dict} for active configs, optionally scoped to a set of
    disciplines (the disciplines actually present in the sheet's resolved rows)."""
    filters = {"active": 1}
    if disciplines:
        filters["discipline"] = ["in", sorted(disciplines)]
    rows = frappe.get_all(
        _CONFIG_DOCTYPE, filters=filters, fields=["discipline", "category_id", "config"]
    )
    out = {}
    for r in rows:
        cfg = r["config"] if isinstance(r["config"], dict) else json.loads(r["config"] or "{}")
        out[(r["discipline"], r["category_id"])] = cfg
    # CAT-1 (owner 2026-11-24 19:35 / 2026-11-26 00:06): THE REQUEST READ POINT -- every catalogue choice list rebuilt from the
    # live catalogue (stamp checked on every call, rebuilt first when stale) and the wording placeholders filled, through the ONE
    # merge `catalogue_lists.serve_configs`. Every Suggest request, `_group_context` and the mints' request proofs read here.
    from nirmaan_stack.services.boq_rate_master import catalogue_lists
    return catalogue_lists.serve_configs(out, fresh=True)


def load_configs_with_alias_targets(disciplines=None):
    """SLICE 3: `_load_active_configs` PLUS the configs of every discipline an alias in that set
    points at (one extra query, only when an alias names a discipline not already loaded), so an
    aliased row's target can be resolved. With no alias in the loaded set this IS
    `_load_active_configs(disciplines)` -- one query, byte-identical result."""
    out = _load_active_configs(disciplines)
    loaded = {d for (d, _c) in out}
    if disciplines:
        loaded |= set(disciplines)
    extra = {t[0] for cfg in out.values() for t in [alias_target(cfg)] if t and t[0] not in loaded}
    if extra:
        out.update(_load_active_configs(extra))
    return out


# ══════════════════════════════════════════════════════════════════════════════════════════
# READ-TIME COLUMN PROJECTION -- the mechanism that makes a `BoQ Rate Master Item` COLUMN
# behave like an ATTRIBUTE. Owner-chosen option (C), 2026-09-03.
# ══════════════════════════════════════════════════════════════════════════════════════════
#
# ⚠️ THE OTHER HALF OF THIS MECHANISM LIVES IN `api/boq/rate_master.py`, in
#    `get_rate_master_items`. There are exactly TWO projection sites and no others. Each names
#    the other. If you are changing one, read both.
#
# WHAT THIS DOES
#   A rate-master item stores `brand` (and `unit`, `kind`, ...) as a top-level COLUMN, while
#   `description`, `material`, `core` and every other specification live inside the `attributes`
#   JSON map. This copies each listed COLUMN into the `attributes` map AT READ TIME.
#   ⚠️ NOTHING IS STORED. No write, no migration, no backfill, no asset mint. The database is
#   byte-untouched; the projection is recomputed on every read and therefore self-heals.
#
# WHY
#   Everything downstream indexes `attributes` and CANNOT reach a column. Two disjoint bodies of
#   code, and naming both is the point -- the reach is wider than it looks:
#     * the DROPDOWN readers -- `catalog_values`, `values_from_catalog` and `attributes_by_item`
#       below (which also carries `build_slot_spec`'s three composite catalogues), plus the two
#       frontend readers `pricingSheetHelper.attributeOptions` and
#       `RateMasterDerivation.valuesFromOptions`;
#     * the MATCHERS -- 13 sites in `frontend/src/pages/pricing/rate-master/
#       ratePipelineInterpreter.ts` (`component_ref`, `catalog_fit`, `buildModuleLadder`, the
#       conditional-component `when`, `band_on`, the `lookup` step). Measured 2026-09-03: that
#       file contains ZERO references to `brand`.
#   Projecting at these two chokepoints reaches ALL of them, because every frontend reader AND
#   every frontend matcher consumes the one `items` array `get_rate_master_items` returns.
#
# TO ADD ANOTHER COLUMN
#   Add its name to `PROJECTED_ITEM_COLUMNS` below. That is the whole change.
#   NO config edit, NO migration, NO backfill, NO asset mint, NO second list to keep in step --
#   `api/boq/rate_master.py` reads THIS tuple, so there is exactly one definition. (That endpoint
#   already selects every item column, so its `fields` list needs nothing either; only a
#   brand-new database column would have to be added there as well.)
#   Then declare it on the category that wants it as an ordinary attribute definition with
#   `values_from: {"kind": "<its kind>", "attr": "<the column>"}` -- the same config line
#   `wire1_thickness_sqmm` and `conduit size_mm` already carry.
#
# TO UNDO
#   Delete `project_item_columns` and its two call sites (`_row_attributes` here, and the loop in
#   `get_rate_master_items`). Storage was NEVER touched, so nothing else needs reverting -- no
#   data to clean up, no rows to rewrite.
#
# ⚠️ THE INVARIANT THAT KEEPS THIS HONEST
#   NOTHING MAY READ A PROJECTED ITEM AND WRITE ITS `attributes` BACK. A write-back would PERSIST
#   the projection and recreate exactly the duplication option (A) was rejected for. Verified
#   2026-09-03 that no path does: `update_rate_master_item` re-reads `doc.attributes` from the
#   document, and `RateMasterDataViewer`'s add form builds `attributes` from `attrDefs`, which
#   excludes brand. Guarded by
#   `test_rate_master.TestBrandColumnProjection.test_bp_07_a_write_path_never_persists_the_projection`.
#
# ⚠️ WHAT WAS REJECTED, AND WHY -- recorded so neither is re-proposed by a reader who cannot see
#   the measurements (recon_brand_attribute_2026-09-03.md):
#     (A) WRITE brand into the stored `attributes` at upload time. REJECTED: it BREAKS THE CSV
#         ROUND TRIP. `csv_exporter._keys_for` derives attribute columns from the keys OBSERVED
#         in the items while `LEAD_COLUMNS` already contains `brand`, so one such item yields TWO
#         `brand` headers and `csv_importer.classify_columns` then refuses the whole file
#         ("Column 'brand' appears more than once") -- for the WHOLE discipline, because Mode B is
#         one file over all categories. It also reaches only NEWLY uploaded rows (0 of 1,367 live
#         rows carry `attributes.brand`), and it rests on a convention no code enforces
#         (`loader._validate_items` checks only that `attributes` is a dict).
#     (B) WIDEN the dropdown readers to a column whitelist. REJECTED as HALF-EXTENSIBLE: the
#         readers and the matchers are disjoint code (3 readers vs 13 matcher sites, not one
#         shared line), so it would ship a picker selecting a value no pipeline can match on --
#         worse than the status quo, which at least does not offer a control that lies.
#
# PRECEDENT -- why a DERIVED key is legitimate in a map whose other keys are stored:
#   `commit_pipeline._derive_attached_notes` ("DERIVED, not carried", owner-locked) does the same
#   thing for a node's `attached_notes`. A value recomputed from source on every read is exactly
#   what makes a historical row self-heal instead of needing a backfill.
# ══════════════════════════════════════════════════════════════════════════════════════════

# ⚠️ A WHITELIST, DELIBERATELY -- never widen this to "every column". `rate`, `item_uid`,
# `import_batch` and `source_row` are provenance and identity, NOT specifications; a config able
# to match on them could ask a question the catalogue has no business answering.
PROJECTED_ITEM_COLUMNS = ("brand",)


def project_item_columns(attributes, row):
    """PURE. Return a COPY of `attributes` with each `PROJECTED_ITEM_COLUMNS` value from `row`
    merged in. Two rules, both load-bearing:

      * A STORED attribute ALWAYS WINS -- a key already present is never overwritten. Nothing
        stores one today, but if anything ever does, the stored value is the authority and the
        projection must stay silent rather than mask it.
      * An ABSENT or BLANK column contributes NO KEY -- not `None`, not `""`. An item with no
        brand must be indistinguishable from one the projection never touched, or every reader's
        `v not in (None, "")` test would have to be duplicated at each call site.
    """
    out = dict(attributes)
    for col in PROJECTED_ITEM_COLUMNS:
        if col in out:
            continue  # STORED WINS
        value = row.get(col)
        if isinstance(value, str):
            value = value.strip()
        if value in (None, ""):
            continue  # no value -> no key
        out[col] = value
    return out


def _item_read_fields(*base):
    """The `fields` a master-item read needs: the caller's own, plus every projected column.
    Resolved at CALL time from `PROJECTED_ITEM_COLUMNS`, so adding a name to that tuple is
    genuinely the only edit -- no `fields` list anywhere needs touching."""
    return list(base) + [c for c in PROJECTED_ITEM_COLUMNS if c not in base]


def _row_attributes(row):
    """A master-item row's attributes, parsed, with the projected columns merged in. The ONE
    parse used by all three readers below -- see the projection block above."""
    a = row["attributes"] if isinstance(row["attributes"], dict) else json.loads(row["attributes"] or "{}")
    return project_item_columns(a, row)


# CAT-1 (CAT-D1 E10 caveat 1): the order of the two live catalogue reads below. It is frappe.get_all's default made explicit plus a
# tie-break -- NOT a sort: a content order would change 46 of 48 lists' request text (a deliberate, paid change for later).
CATALOGUE_READ_ORDER = "modified desc, name asc"


def catalog_values(discipline, cfg):
    """The identity attribute's CATALOG: the distinct identity-attr values across this category's
    active master items (kinds from the config). Empty when the config declares no identity
    attribute. Read LIVE from the master -- never hardcoded; a rate-item added/removed flows in."""
    attr = cfg.get("identity_attribute_id")
    if not attr:
        return []
    kinds = _config_kinds(cfg)
    if not kinds:
        return []
    rows = frappe.get_all(
        _MASTER_ITEM,
        filters={"discipline": discipline, "kind": ["in", kinds], "active": 1},
        fields=_item_read_fields("attributes"),
        # CAT-1 (CAT-D1 E10 caveat 1): today's order PINNED -- frappe's default `modified desc` (48 / 48 live lists, 0 ties),
        # with `name` as the tie-break, so the request text stays byte-identical and is deterministic
        order_by=CATALOGUE_READ_ORDER,
    )
    out = []
    seen = set()
    for r in rows:
        a = _row_attributes(r)
        v = a.get(attr)
        if isinstance(v, str):
            v = v.strip()
        if v not in (None, "") and v not in seen:
            seen.add(v)
            out.append(v)
    return out


# ── attribute-definition injection ──────────────────────────────────────────────────
def values_from_catalog(discipline, spec):
    """EA-4a: resolve an attribute's allowed values FROM the live master -- the distinct `attr` values
    across the `kind` rows matching every key in `where` (exact). The SAME live-read shape as the
    item-identity catalog (catalog_values), for a NON-identity choice whose options are another
    category's rows (point_wiring's switch/socket/plate selects, keyed by family). Empty when the spec
    is malformed or no discipline -- an HONEST empty select, never a hardcoded list."""
    if not discipline or not isinstance(spec, dict):
        return []
    kind = spec.get("kind")
    attr = spec.get("attr")
    if not kind or not attr:
        return []
    where = spec.get("where") or {}
    rows = frappe.get_all(
        _MASTER_ITEM,
        filters={"discipline": discipline, "kind": kind, "active": 1},
        fields=_item_read_fields("attributes"),
        order_by=CATALOGUE_READ_ORDER,   # CAT-1: pinned, as catalog_values
    )
    out, seen = [], set()
    for r in rows:
        a = _row_attributes(r)
        if not all(a.get(k) == v for k, v in where.items()):
            continue
        v = a.get(attr)
        if isinstance(v, str):
            v = v.strip()
        if v not in (None, "") and v not in seen:
            seen.add(v)
            out.append(v)
    return out


def attributes_by_item(discipline, spec):
    """{item_name: attributes} for the `kind` rows matching `where` -- the `values_from_catalog`
    read, keeping the WHOLE attribute bag instead of one attribute's distinct values.

    Added for the TPN post-match pole correction, which needs a pick's `device` / `pole` /
    `amp_a` / `curve` in order to find its four-pole sibling. Same live-read shape, same honest
    empty on a malformed spec. A duplicate item name keeps the FIRST row, which matches
    `component_ref`'s own requirement that a ref resolve UNIQUELY -- a name that is not unique is
    not a usable key, and the correction's own sibling test refuses a non-unique answer anyway."""
    if not discipline or not isinstance(spec, dict):
        return {}
    kind = spec.get("kind")
    if not kind:
        return {}
    where = spec.get("where") or {}
    rows = frappe.get_all(
        _MASTER_ITEM,
        filters={"discipline": discipline, "kind": kind, "active": 1},
        fields=_item_read_fields("attributes"),
    )
    out = {}
    for r in rows:
        a = _row_attributes(r)
        if not all(a.get(k) == v for k, v in where.items()):
            continue
        name = a.get("item")
        if isinstance(name, str):
            name = name.strip()
        if name and name not in out:
            out[name] = a
    return out


def breaker_catalog_for(cfg, discipline):
    """The composite's REPEATABLE slot catalogue, with full attributes -- the rows the TPN pole
    correction may re-select within.

    Read from `cfg.composite_slots.repeatable.values_from`, never hardcoded, so no category id or
    catalog kind appears in this module's correction path. A config with no repeatable slot group
    yields {}, and the correction is then inert by construction."""
    cs = (cfg or {}).get("composite_slots")
    if not isinstance(cs, dict):
        return {}
    rep = cs.get("repeatable")
    if not isinstance(rep, dict):
        return {}
    return attributes_by_item(discipline, rep.get("values_from") or {})


def build_attribute_defs(cfg, catalog=None, discipline=None):
    """The attribute definitions injected into the AI prompt for one config. Selectable defs only
    (exclude selector:false, e.g. brand). When the config is item-identity, the identity attribute
    carries {"identity": true} and its `values` = the live catalog (overriding any stored values); a
    def with `values_from` (EA-4a) gets its `values` resolved from the live master exactly like the
    identity catalog; all other choice defs keep their stored `values`. A def with an `extraction`
    `default` (EA-4a) carries it through so the prompt can offer it as the no-positive-identification
    fallback (the actual default set lives in cfg.extraction_defaults, injected in _extract_batch)."""
    identity = cfg.get("identity_attribute_id") if cfg.get("matching_mode") == "item_identity" else None
    out = []
    for d in cfg.get("attribute_definitions") or []:
        if d.get("selector") is False:
            continue
        # SLICE 5 (B1, owner-authorised option b) -- THREE FLAGS, THREE DISTINCT MEANINGS. Do not
        # collapse them; each hides the attribute from a DIFFERENT surface, and the reason one field
        # needed a third flag is that the other two each moved a surface it must not move:
        #   `extract: false`  -> not asked of the MODEL. Still on the pricing panel, still on the
        #                        Rate Master Derivation configurator.
        #   `selector: false` -> not asked of the model AND removed from the DERIVATION configurator
        #                        (RateMasterDerivation filters `d.selector !== false`). Brand carries it.
        #   `panel: false`    -> hidden from the PRICING PANEL only; still extracted, still derivable.
        # `blank_qty` is the first `extract: false`: the pipeline ARBITRATES it against the plate's
        # computed spare, so asking the model for it produced quantities for blankers no row ever
        # named -- but it must stay visible and editable on both screens, which rules `selector` out.
        if d.get("extract") is False:
            continue
        entry = {"id": d["id"], "label": d.get("label") or d["id"], "type": d.get("type") or "choice"}
        # TWO WAYS (owner 2026-09-10, "not ask the extraction engine to pick from the list"): a def's
        # `type` is BOTH what the pricer sees AND what the model is told, and a `number_choice` reaches
        # the model as a closed list -- shown the ten stocked widths, the model returned 50 for an
        # "80 x 50mm" tray and a live row priced wrong. `extract_as: "number"` splits the two: the panel
        # keeps its dropdown (the frontend keys on `type`), the MODEL is asked for a FREE number with no
        # `values`, and the ladder / the SWG map fit it code-side afterwards. THIS IS THE ONE CHOKEPOINT:
        # `_extract_batch` builds `defs_by_id` from THIS list, so `_coerce_value_ex` sees `type: number`
        # and applies no domain -- 80 and 2.5 survive by construction. The validator
        # (`rate_master._validate_config`) is what makes a misspelled key LOUD rather than silent.
        free_number = d.get("extract_as") == "number"
        if free_number:
            entry["type"] = "number"
        if identity and d["id"] == identity:
            entry["identity"] = True
            entry["values"] = list(catalog or [])
        elif free_number:
            pass  # a free number carries NO values -- the whole point
        elif d.get("values_from"):
            entry["values"] = values_from_catalog(discipline, d["values_from"])
        elif d.get("values"):
            entry["values"] = d["values"]
        if d.get("default") is not None:
            entry["default"] = d["default"]
        # EA-4a-r: an allow_none def may be POSITIVELY ABSENT -- "None" is a valid extracted value (added
        # to the allowed set so _coerce_value keeps it) and the flag rides through for the prompt guidance.
        if d.get("allow_none"):
            entry["allow_none"] = True
            entry["values"] = [*(entry.get("values") or []), "None"]
        out.append(entry)
    return out


def get_extraction_attribute_defs(config=None, catalog=None):
    """The attribute definitions the AI extracts. Backward-compatible: with NO config it returns the
    wiring_cabling config's selectable defs (the RM-3 shape). With a config it returns that config's
    injected defs (identity-flagged + catalog values when the config is item-identity)."""
    if config is None:
        rows = frappe.get_all(
            _CONFIG_DOCTYPE,
            filters={"discipline": DISCIPLINE, "category_id": CATEGORY_ID, "active": 1},
            fields=["config"],
            limit=1,
        )
        if not rows:
            return []
        config = rows[0]["config"]
        config = config if isinstance(config, dict) else json.loads(config or "{}")
    return build_attribute_defs(config, catalog)


def _read_review_prompt():
    """CHECK 2: the fifth prompt asset -- the per-row second-opinion request."""
    with open(_LIST_REVIEW_PROMPT_PATH, "r", encoding="utf-8") as fh:
        return fh.read()


def select_prompt_text(cfg):
    """The prompt asset for one config, selected by matching_mode:
      - "item_identity"          -> the identity prompt (match ONE catalog item, refuse composites);
      - "composite_decomposition" -> the general decomposition prompt (DECOMPOSE an assembled unit into
                                     its slots -- EA-4d; driven entirely by composite_slots + decomposition_rules);
      - else                     -> the attribute-extraction prompt (unchanged).
    The mode is read from config -- NOTHING category-specific is hardcoded, so a future composite category
    inherits the decomposition prompt by declaring matching_mode alone."""
    mode = cfg.get("matching_mode")
    if mode == "item_identity":
        path = _IDENTITY_PROMPT_PATH
    elif mode == "composite_decomposition":
        path = _DECOMPOSITION_PROMPT_PATH
    elif mode == LIST_MODE:
        path = _LIST_PROMPT_PATH  # SLICE 4: the item-list prompt
    else:
        path = _ATTR_PROMPT_PATH
    return _read_prompt(path)


# SLICE 12e-4b (owner D-2, 2026-10-13): the marker a SECTION item carries -- on the model's reply element and
# on the stored item alike ({"section": "<section id>", "attributes": {...}}). An item of the config's own
# kind carries no such key, so every stored item of every config without a delegated section is unchanged.
SECTION_MARK = "section"

# SLICE 12e-4b (owner D-2): the one paragraph that tells the model how a second kind of item is asked. It
# lives in this wrapper, like SYNONYMS / DEFAULTS / ROW_CONTEXT_SHAPE, so the shared item-list prompt asset
# (which ADP and Insulation rows are also sent) stays untouched; it is appended ONLY to a request whose
# ITEMS_SPEC carries `sections`.
SECTION_ITEMS_GUIDANCE = (
    "\n\nSECTION_ITEMS: a row of this category may ALSO pay for a second kind of item. ITEMS_SPEC.sections "
    "lists each such kind: its `id`, its `label` and its own `items_spec` (its own attribute definitions, "
    "their notes and its own family attribute). When THIS row's text, or an ancestor that describes this "
    "row's item, says the row pays for that kind too (a pipe \"duly insulated with 19 mm nitrile rubber\"), "
    "return it as a SEPARATE element of `items`, marked \"section\": \"<id>\", with its attributes answered "
    "from THAT section's definitions and notes only. An element with no \"section\" key is a main item and is "
    "answered from the main attribute_definitions only. Never put a section's attribute on a main item, nor a "
    "main attribute on a section item. Return the section items in the order of the main items they belong "
    "to: the first section item belongs to the first main item, the second to the second. Return no section "
    "item when the text says nothing about that kind for this row.\n"
)


def build_items_spec(cfg, configs=None, discipline=None):
    """SLICE 4: the ITEMS_SPEC block an item-list config's prompt consumes -- the PER-ITEM attribute
    definitions projected exactly like `build_attribute_defs` projects row attributes ({id, label, type
    [, values][, allow_none]}), plus which attribute names the family and which the per-row-unit
    quantity. Entirely CONFIG-DRIVEN from cfg.list_spec (no category named). Returns None unless the
    config is in item_list mode with a list_spec, so every other mode is byte-identical.

    SLICE 12e-4b (owner D-2 / D1a: "no second copy"): a config declaring a DELEGATED section
    (`list_spec.sections[].category_id`) also asks that category's OWN questions. With `configs` (the
    `{(discipline, category_id): config}` map the caller already holds) and `discipline`, each such section
    is attached under `"sections"` as `{id, label, items_spec}`, where `items_spec` is THIS function's result
    for the delegated config -- the very object a row of that category is asked with, built at asking time
    and written nowhere. A config with no delegated section, a call without `configs`, and a section whose
    category is not loaded (the load-time cross-category check refuses that state) all return the object
    exactly as before, with no `sections` key."""
    if cfg.get("matching_mode") != LIST_MODE:
        return None
    spec = cfg.get("list_spec")
    if not isinstance(spec, dict) or not isinstance(spec.get("attribute_definitions"), list):
        return None
    defs = []
    for d in spec["attribute_definitions"]:
        entry = {"id": d["id"], "label": d.get("label") or d["id"], "type": d.get("type")}
        if d.get("type") == "choice":
            entry["values"] = list(d.get("values") or [])
            if isinstance(d.get("values_by_family"), dict):
                entry["values_by_family"] = {k: list(v) for k, v in d["values_by_family"].items()}
        if d.get("allow_none"):
            entry["allow_none"] = True
        # VRF-8 (R-D13, owner 2026-11-10 14:52-14:54): a question the config marks `required` must be answered on every item --
        # projected so the model sees it; a reply that leaves it out is asked once more (`rows_missing_required`)
        if d.get("required"):
            entry["required"] = True
        # CHECK 3 (owner 2026-09-23): a def's `note` is a CATALOGUE FACT about how to read or map the
        # attribute (6a single skin = LP plenum, 6b no SKU = blank, 5 the panel ratio), so it is projected
        # into ITEMS_SPEC -- the row PAYLOAD is untouched.
        if isinstance(d.get("note"), str) and d["note"].strip():
            entry["note"] = d["note"].strip()
        defs.append(entry)
    out = {"attribute_definitions": defs, "family_attribute_id": spec.get("family_attribute_id")}
    if spec.get("qty_attribute_id"):   # OPTIONAL since the re-pilot (owner ruling D: unit rates, code uses 1)
        out["qty_attribute_id"] = spec["qty_attribute_id"]
    # CHECK 2 switch (owner 2026-09-23): declared in config per category; OFF for every category that does
    # not declare it. Carried on the spec so the batch site reads ONE object.
    out["second_opinion"] = bool(spec.get("second_opinion"))
    # SLICE 12e-4b (owner D-2): the delegated sections' own specs, whole. Nothing is read when the config
    # declares no section, so the object above is returned untouched for every other config.
    sections = []
    for s in spec.get("sections") or []:
        cid = s.get("category_id") if isinstance(s, dict) else None
        if not cid:
            continue   # the config's own section (its own items) asks nothing more
        target = (configs or {}).get((discipline, cid))
        sub = build_items_spec(target) if isinstance(target, dict) else None
        if sub is None:
            continue
        # DU-1 (QR-1 Q4 (a), 2026-11-15): where the BORROWED category declares `borrowers_ask_offered_only` (Misc, shared by the
        # Valve Package and Ducting), a section declaring the families it offers asks the model for THOSE only -- the family question
        # keeps its sentinel answers (e.g. "none of these": a value the target does not price) and the section's own families; another
        # borrower's items are not offered here. Every other borrowed category (Insulation under Piping / Ducting) asks its whole
        # question exactly as before, so those requests are byte-identical.
        offered = s.get("families") if ((target.get("list_spec") or {}).get("borrowers_ask_offered_only") is True) else None
        # VAV-2b1 v80 (chat-Claude's call (c2), 2026-11-21 01:23; owner 01:07 / 01:09 "by the user only"): a family the borrower offers
        # only for the USER to add (`list_spec.pricing.user_addable`) is never asked of the model -- the section asks what it asked before
        user_only = {u.get("family") for u in ((spec.get("pricing") or {}).get("user_addable") or []) if isinstance(u, dict)}
        if isinstance(offered, list) and user_only:
            offered = [f for f in offered if f not in user_only]
        fam_id = sub.get("family_attribute_id")
        tfams = ((target.get("list_spec") or {}).get("pricing") or {}).get("families") or {}
        if isinstance(offered, list) and offered and fam_id:
            for d in sub.get("attribute_definitions") or []:
                if d.get("id") == fam_id and isinstance(d.get("values"), list):
                    d["values"] = [v for v in d["values"] if v in offered or v not in tfams]
                    # DU-2 (P0 defect, R-PAINT, owner 2026-11-15 23:57): the borrower's own family note -- Misc's note is the Valve
                    # Package's ("a thermometer ...; a pressure gauge ...") and would send a paint row to "none of these". A section
                    # without `family_note` (the Valve Package's) asks exactly as before.
                    if isinstance(s.get("family_note"), str) and s["family_note"].strip():
                        d["note"] = s["family_note"].strip()
        sections.append({"id": s["id"], "label": s.get("label") or s["id"], "items_spec": sub})
    if sections:
        out["sections"] = sections
    return out


def required_item_attrs(items_spec):
    """VRF-8 (R-D13): the per-item question ids the items spec marks `required` (empty for every config that marks none)."""
    if not isinstance(items_spec, dict):
        return []
    return [d["id"] for d in items_spec.get("attribute_definitions") or [] if isinstance(d, dict) and d.get("required")]


def rows_missing_required(batch_out, rows_batch, required):
    """VRF-8 (R-D13). PURE. The rows of a returned batch whose parsed items leave a required answer out (`value: None` -- not
    answered, or an answer that failed coercion, "None" included). A row with no item list is not one of them (nothing was
    read to be incomplete); an item of a delegated section is asked its own questions and is not checked here."""
    if not required:
        return []
    out = []
    for r in rows_batch:
        entry = batch_out.get(r["excel_row"]) if isinstance(batch_out, dict) else None
        items = entry.get(ITEMS_KEY) if isinstance(entry, dict) else None
        if not items:
            continue
        if any((it.get("attributes") or {}).get(a, {}).get("value") is None
               for it in items if isinstance(it, dict) and not it.get(SECTION_MARK) for a in required):
            out.append(r)
    return out


def _item_spec_for(items_spec, raw_item):
    """SLICE 12e-4b: `(spec, section id or None)` for one reply element or stored item -- the section's own
    `items_spec` when the item carries the marker of a section the spec declares, else the main spec."""
    mark = raw_item.get(SECTION_MARK) if isinstance(raw_item, dict) else None
    if isinstance(mark, str):
        for s in items_spec.get("sections") or []:
            if s["id"] == mark:
                return s["items_spec"], mark
    return items_spec, None


def _norm_text(s):
    """CHECK 1 normalisation: casefold + every whitespace run collapsed to one space."""
    return re.sub(r"\s+", " ", str(s or "")).strip().casefold()


def _payload_strings(node):
    """Every string in a payload item (row text, its notes, its ancestors' descriptions and notes), in order."""
    if isinstance(node, str):
        return [node]
    if isinstance(node, dict):
        return [s for v in node.values() for s in _payload_strings(v)]
    if isinstance(node, (list, tuple)):
        return [s for v in node for s in _payload_strings(v)]
    return []


def apply_row_text_check(row_items, payload_item, items_spec, drops, rid):
    """SLICE 4 CHECK 1 (owner 2026-09-23, code, no AI): every `text` def is "copied as stated" (sizes,
    torque, bands, ratios, thickness), so its returned string must appear in THAT ROW'S OWN PAYLOAD --
    its text, its notes, or its own ancestors (`_ai_item`'s projection of the row, which is exactly what
    the model was shown for that row). A string that is not there is FLAGGED for a person ("value not
    found in this row's text", reason `value_not_found_in_row_text`) and recorded in
    drops["items_not_in_row_text"]; THE VALUE IS KEPT (owner ruling 2, 2026-09-23: the check's only
    firing on a clean stage-2 row was a condensed copy of the row's own words -- a drop would have thrown
    away a true value, so the check flags and never drops). A legitimate ancestor value passes because
    the ancestor chain is part of the payload. Matching is casefold + whitespace-collapsed substring, so
    "750" inside "750X450" and "25mm" inside "25mm thick" pass. Returns the flags.

    SLICE 12e-4b (owner D-2): an item marked as a section's is checked on THAT section's `text` definitions
    (the delegated category's own), an unmarked one on the main definitions exactly as before.

    SLICE 12e-4d (owner, 2026-10-14: "fix"; AC4): a curly quote mark and a straight one are the SAME character to
    this check -- on both sides, the row's text and the value. The model often returns a heading's curly
    quotes as straight ones (Class ‘O’ copied as Class 'O'), and that alone flagged a value that is in
    the row. The set, named: ‘ ’ and the prime ′ read as ' ; “ ” and the double prime
    ″ read as ". Only this comparison folds them: the request, the stored value and the flag's raw text
    are untouched."""
    quote_fold = str.maketrans({"\u2018": "'", "\u2019": "'", "\u2032": "'", "\u201c": '"', "\u201d": '"', "\u2033": '"'})
    haystack = _norm_text(" | ".join(_payload_strings(payload_item))).translate(quote_fold)
    flags = []
    for idx, it in enumerate(row_items):
        spec, _sid = _item_spec_for(items_spec, it)
        text_ids = [d["id"] for d in (spec.get("attribute_definitions") or []) if d.get("type") == "text"]
        attrs = it.get("attributes") or {}
        for aid in text_ids:
            cell = attrs.get(aid)
            if not isinstance(cell, dict):
                continue
            val = cell.get("value")
            if val is None or val == "None":
                continue
            if _norm_text(val).translate(quote_fold) in haystack:
                continue
            drops["items_not_in_row_text"].setdefault(str(rid), []).append({"item": idx, "attr": aid, "raw": val})
            flags.append({"check": "text", "item": idx, "attr": aid, "reason": COERCE_NOT_IN_ROW_TEXT, "raw": val})
    return flags


def second_opinion_content(review_prompt, payload_item, row_items, items_spec=None):
    """CHECK 2: the review request for ONE row -- the SAME ITEMS_SPEC the extraction call carried (ids,
    labels, types, values, notes -- owner ruling 3b, 2026-09-23: judged by id alone the reviewer called a
    gauge in a `_mm` attribute wrong although its label allows one), then the row's own payload and the
    items returned for it, and NOTHING from any other row (the reason the check is one call per row,
    never a batch).

    SLICE 12e-4b (owner D-1 / D-2): where the spec carries delegated sections the reviewer is told how a
    second kind is asked (the SAME paragraph the first reader had) and sees which kind each item is (its
    marker, first). A spec without sections builds the request exactly as before."""
    shown = []
    for it in row_items:
        entry = {"attributes": {k: c.get("value") for k, c in (it.get("attributes") or {}).items() if c.get("value") is not None}}
        if it.get(SECTION_MARK):
            entry = {SECTION_MARK: it[SECTION_MARK], **entry}
        shown.append(entry)
    spec_block = ("\n\nITEMS_SPEC:\n" + json.dumps(items_spec, ensure_ascii=False)) if items_spec else ""
    if items_spec and items_spec.get("sections"):
        spec_block += SECTION_ITEMS_GUIDANCE
    return (review_prompt + spec_block + "\n\nROW:\n" + json.dumps(payload_item, ensure_ascii=False)
            + "\n\nITEMS:\n" + json.dumps(shown, ensure_ascii=False))


def _parse_review_object(text):
    """CHECK 2: the review reply is ONE JSON OBJECT. It is deliberately NOT read through the shared
    `_extract_json_array`: that parser returns the first balanced span that is a LIST OF DICTS, and a
    disagree's `issues` list is exactly that -- it would hand back the issues and lose the verdict.
    Fences are stripped; the first balanced object in the text is decoded; anything else raises."""
    t = re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", (text or "").strip())
    try:
        obj = json.loads(t)
    except ValueError:
        start = t.find("{")
        if start < 0:
            raise ValueError("second opinion: no JSON object in the reply")
        obj, _end = json.JSONDecoder().raw_decode(t[start:])
    if not isinstance(obj, dict):
        raise ValueError("second opinion: the reply is not a JSON object")
    return obj


def second_opinion_review(client, model, review_prompt, payload_item, row_items, drops, rid, items_spec=None):
    """SLICE 4 CHECK 2 (owner 2026-09-23): ONE extra model call PER ROW, after the item-list reply, asking
    whether every item and every attribute follows from that row alone. A "disagree" FLAGS the row with
    the model's reason; it NEVER rewrites a value and never drops an item -- the first answer stands.
    Advisory by construction: a call that fails or a reply that does not parse is RECORDED
    (drops["second_opinion_failed"]) and never halts or retries the main batch. Its token usage is
    accumulated SEPARATELY in drops["second_opinion_usage"]. Returns the flags."""
    content = second_opinion_content(review_prompt, payload_item, row_items, items_spec)
    try:
        resp = client.messages.create(model=model, max_tokens=4000,
                                      messages=[{"role": "user", "content": content}], timeout=_AI_TIMEOUT)
        u = _usage_of(resp) or {}
        acc = drops["second_opinion_usage"]
        acc["calls"] += 1
        acc["input"] += int(u.get("input_tokens") or 0)
        acc["output"] += int(u.get("output_tokens") or 0)
        text = "".join(getattr(b, "text", "") for b in resp.content)
        verdict = _parse_review_object(text)
    except Exception as exc:   # advisory: never fails the run
        timed_out = _job_timeout_in(exc)
        if timed_out is not None:
            raise timed_out     # the job's own limit ends the run, not just this advisory call (#1795)
        drops["second_opinion_failed"].append({"excel_row": rid, "error": repr(exc)[:300]})
        return []
    flags = []
    if str(verdict.get("verdict") or "").strip().casefold() == "disagree":
        issues = verdict.get("issues") if isinstance(verdict.get("issues"), list) else []
        if not issues:
            issues = [{"item": None, "attribute": None, "reason": "disagree (no reason given)"}]
        for iss in issues:
            iss = iss if isinstance(iss, dict) else {}
            flags.append({"check": "second_opinion", "item": iss.get("item"), "attr": iss.get("attribute"),
                          "reason": str(iss.get("reason") or "")[:300]})
    drops["second_opinion_verdicts"][str(rid)] = "disagree" if flags else "agree"
    return flags


def _coerce_item_value(defn, raw):
    """SLICE 4: coerce ONE per-item value against its list_spec definition. Mirrors `_coerce_value_ex`
    for choice / number and the allow_none "None" sentinel, and adds the `text` type -- kept AS STATED
    (W-d: "10-12 NM", "3.5, 7.9 & 15.9", "1 5/8"), never parsed into a number here; a blank text reads
    as absent. `_coerce_value_ex` itself is untouched (the row-level coercion every Electrical
    category runs)."""
    if raw is None:
        return None, COERCE_ABSENT
    if defn.get("allow_none") and str(raw) == "None":
        return "None", COERCE_OK_NONE
    t = defn.get("type")
    if t == "text":
        s = str(raw).strip()
        return (s, COERCE_OK) if s else (None, COERCE_ABSENT)
    if t == "number":
        try:
            v = float(raw)
        except (TypeError, ValueError):
            return None, COERCE_NOT_A_NUMBER
        return (int(v) if v == int(v) else v), COERCE_OK
    sval = str(raw)
    allowed = defn.get("values")
    if allowed and sval not in allowed:
        return None, COERCE_NOT_ALLOWED
    return sval, COERCE_OK


def parse_item_list(el, items_spec, drops, rid):
    """SLICE 4 (N5): the sibling parse for an item-list reply element `{id, items: [{attributes: {...}}]}`.
    Returns the list stored on the row: one dict per item, `{"attributes": {aid: {value, confidence}}}`
    with EVERY per-item definition present so the three states are legible -- a stated value, "None"
    (not mentioned; allow_none only) or `value: None` (could not tell / left out). Never raises:
      * `items` missing or not a list -> `[]`, recorded in drops["items_rows_without_list"];
      * an empty list -> `[]`, recorded in drops["items_empty_rows"];
      * an element that is not an object -> skipped, recorded in drops["items_not_objects"];
      * a family the spec does not list -> the item is KEPT with family `value: None`, recorded in
        drops["items_family_unrecognised"] (the pricer sees an unnamed item, never a wrong one);
      * any value that fails coercion -> `value: None`, recorded in drops["items_coerce_failed"];
      * a `values_by_family` choice answered OFF the item's family's list (or answered at all for a family
        that has no list) -> `value: None`, recorded in drops["items_coerce_failed"] with reason
        `not_in_family_list` -- the prompt sentence is guidance, this is the enforcement; a "None"
        (not mentioned) passes untouched, and an item with NO family answer at all leaves the value as coerced.
    A reply that is not JSON at all never reaches here: `_extract_json_array` raises and the batch's
    existing retry / halt path handles it exactly as for every other mode.

    SLICE 12e-4b (owner D-2): where the spec carries delegated sections, an element marked
    `"section": "<id>"` with a DECLARED id is coerced by THAT section's definitions and family attribute
    (the delegated category's own closed lists and types) and stored as `{"attributes": {...}, "section":
    "<id>"}`; its coercion records carry the marker too. An unmarked element is read and stored exactly as
    before (no new key). A marker the spec does not declare is recorded in drops["items_unknown_section"]
    and the element is read as a main item, so it shows as a block that needs a person -- never dropped
    silently. A spec without sections never looks at the marker."""
    has_sections = bool(items_spec.get("sections"))
    raw_items = el.get("items")
    if not isinstance(raw_items, list):
        drops["items_rows_without_list"].append(
            {"excel_row": rid, "keys_returned": sorted(str(k) for k in el.keys())})
        return []
    if not raw_items:
        drops["items_empty_rows"].append(rid)
        return []
    out = []
    for idx, it in enumerate(raw_items):
        if not isinstance(it, dict):
            drops["items_not_objects"].setdefault(str(rid), []).append(idx)
            continue
        spec, section_id = _item_spec_for(items_spec, it) if has_sections else (items_spec, None)
        if has_sections and section_id is None and it.get(SECTION_MARK) is not None:
            drops["items_unknown_section"].setdefault(str(rid), []).append({"item": idx, "raw": it.get(SECTION_MARK)})
        defs = spec.get("attribute_definitions") or []
        family_id = spec.get("family_attribute_id")
        marked = {SECTION_MARK: section_id} if section_id else {}
        attrs = it.get("attributes")
        if not isinstance(attrs, dict):
            attrs = {}
        item = {}
        fam_cell = attrs.get(family_id) if family_id else None
        fam_raw = fam_cell.get("value") if isinstance(fam_cell, dict) else None
        for d in defs:
            aid = d["id"]
            cell = attrs.get(aid)
            cell = cell if isinstance(cell, dict) else {}
            raw = cell.get("value")
            value, reason = _coerce_item_value(d, raw)
            vbf = d.get("values_by_family")
            if isinstance(vbf, dict) and value is not None and value != "None" and fam_raw is not None:
                # a per-family choice: the pick must sit on the item's OWN family's list; a family with no
                # list may pick nothing (an absent family leaves the value as coerced)
                if value not in vbf.get(fam_raw, []):
                    value, reason = None, COERCE_NOT_IN_FAMILY_LIST
            try:
                conf = float(cell.get("confidence"))
            except (TypeError, ValueError):
                conf = 0.0
            item[aid] = {"value": value, "confidence": max(0.0, min(1.0, conf))}
            if raw is not None and value is None:
                drops["items_coerce_failed"].setdefault(str(rid), []).append(
                    {"item": idx, "attr": aid, "raw": raw, "reason": reason, **marked})
                if aid == family_id:
                    drops["items_family_unrecognised"].setdefault(str(rid), []).append(
                        {"item": idx, "raw": raw, **marked})
        out.append({"attributes": item, **marked})
    return out


def build_slot_spec(cfg, discipline=None):
    """EA-4d: for a composite_decomposition config, emit the structured SLOT_SPEC the decomposition
    prompt consumes -- a SHELL, a REPEATABLE group (expanded to its enumerated slot attrs), and FIXED
    slots, each with its allowed CATALOG resolved via the EXISTING `values_from` path (one resolve per
    slot family: the shell catalog, the repeatable group's catalog, each fixed slot's catalog).

    Entirely CONFIG-DRIVEN from cfg.composite_slots -- the repeatable prefix/count/suffixes and every
    values_from spec come from the config, so NOTHING db-specific is hardcoded here. A future composite
    (switches_point, industrial sockets, HVAC) declares composite_slots and inherits this with zero code
    change. Returns None when the config declares no composite_slots (the mode is inert without it)."""
    cs = cfg.get("composite_slots")
    if not isinstance(cs, dict):
        return None
    spec = {}
    shell = cs.get("shell")
    if isinstance(shell, dict):
        spec["shell"] = {
            "item_attr": shell.get("attr"),
            "qty_attr": shell.get("qty_attr"),
            "optional": bool(shell.get("optional")),
            "role": shell.get("role"),
            "catalog": values_from_catalog(discipline, shell.get("values_from") or {}),
        }
    rep = cs.get("repeatable")
    if isinstance(rep, dict):
        prefix = rep.get("prefix") or ""
        count = int(rep.get("count") or 0)
        isuf = rep.get("item_suffix") or "_item"
        qsuf = rep.get("qty_suffix") or "_qty"
        spec["repeatable"] = {
            "item_attrs": [f"{prefix}{i}{isuf}" for i in range(1, count + 1)],
            "qty_attrs": [f"{prefix}{i}{qsuf}" for i in range(1, count + 1)],
            "role": rep.get("role"),
            "catalog": values_from_catalog(discipline, rep.get("values_from") or {}),
        }
    fixed = cs.get("fixed")
    if isinstance(fixed, list):
        spec["fixed"] = [
            {
                "item_attr": f.get("attr"),
                "qty_attr": f.get("qty_attr"),
                "optional": bool(f.get("optional")),
                "role": f.get("role"),
                "catalog": values_from_catalog(discipline, f.get("values_from") or {}),
            }
            for f in fixed if isinstance(f, dict)
        ]
    return spec or None


# ── population assembly ─────────────────────────────────────────────────────────────
def _resolved_categories(boq, sheet_name, committed_version):
    """{excel_row: (effective_category_id, resolved_discipline)} via persist.resolve_row_ladder (the
    SAME ladder get_sheet_categories_resolved / blank_category_eligible_rows use). A blank effective
    category is kept as ('', discipline) and filtered out downstream."""
    cat_rows = frappe.get_all(
        _ROW_CATEGORY,
        filters={
            "boq": boq, "sheet_name": sheet_name,
            "committed_version": committed_version, "is_current": 1,
        },
        fields=["excel_row", "discipline", "routing", "human_category_id",
                "human_verdict_at", "ai_confidence", "final_category_id"],
    )
    votes_by_row = {}
    for r in cat_rows:
        votes_by_row.setdefault(r["excel_row"], {})[r["discipline"]] = r
    out = {}
    for er, votes in votes_by_row.items():
        res = persist.resolve_row_ladder(votes)
        out[er] = ((res[0] or "").strip(), res[2])
    return out


def _rate_editable_excel_rows(boq, sheet_name, committed_version):
    """The FULL rate-editable excel_row set (Line Item always; qty-bearing Preamble) -- the same
    predicate blank_category_eligible_rows(population='rate_editable') uses, via the shared
    persist._qty_bearing_node_names -- minus every MERGED ROW (spec #1773, #1774's rule
    persist.merged_into_row_by_node): a merged row is priced on its top row, so no rate tool
    (Suggest, its cards, matching) offers or targets it. Returns a set of source_row_number."""
    sheet_doc = frappe.db.get_value(
        _BOQ_SHEET,
        {"boq": boq, "sheet_name": sheet_name, "commit_version": committed_version, "is_current": 1},
        "name",
    )
    if not sheet_doc:
        return set()
    nodes = frappe.get_all(
        _BOQ_NODES,
        filters={"boq": boq, "sheet": sheet_doc, "is_current": 1},
        fields=["name", "source_row_number", "node_type", "qty"],
    )
    qty_bearing = persist._qty_bearing_node_names(nodes)
    merged = persist.merged_into_row_by_node(n["name"] for n in nodes)
    out = set()
    for n in nodes:
        if n["name"] in merged:
            continue
        nt = (n.get("node_type") or "").strip()
        if nt == "Line Item" or (nt == "Preamble" and n["name"] in qty_bearing):
            out.add(n["source_row_number"])
    return out


def _log_attached_notes_drift(boq, sheet_name, committed_version, drift):
    """F1-a AC6: ONE file-log line per sheet naming every heading whose saved `attached_notes` differs from the notes
    derived from the current tree (counts only, never the text). The payload already uses the derived notes; this only
    makes a stale saved copy visible. No database write, no Error Log, nothing in the capture."""
    frappe.logger("boq_rate_extraction").warning(
        "F1-a attached_notes drift (pricing payload uses the derived notes): "
        f"boq={boq} sheet={sheet_name!r} committed_version={committed_version} headings={len(drift)} "
        + "; ".join(f"node={d['node']} src={d['source_row_number']} saved={d['saved']} derived={d['derived']}"
                    for d in drift)
    )


def _log_attached_notes_drift_for(boq, sheet_name, committed_version):
    """F1-a AC6, called by the Suggest run (run_extraction) right after its population read: reads the sheet's current
    nodes ONCE and writes _log_attached_notes_drift's one line when any saved copy differs from the derived notes
    (context_builder.derive_attached_notes / _attached_notes_drift -- the builder's own functions, not a copy).

    ⚠️ KEPT OUT OF assemble_population ON PURPOSE (F1-a STOP 2, option D, 2026-10-22): test doubles replace
    assemble_population with a TWO-argument stand-in (test_piping_v34 test_28), so its call stays exactly
    `assemble_population(boq, sheet_name)`. One indexed query per run, never per row or batch. ADVISORY: a failure here is
    swallowed and can never fail or change a run."""
    try:
        from nirmaan_stack.services.boq_category import context_builder

        sheet = frappe.db.get_value(_BOQ_SHEET, {"boq": boq, "sheet_name": sheet_name, "is_current": 1}, "name")
        if not sheet:
            return
        nodes = frappe.get_all(_BOQ_NODES, filters={"boq": boq, "sheet": sheet, "is_current": 1},
                               fields=context_builder._NODE_FIELDS, order_by="sort_order asc")
        drift = context_builder._attached_notes_drift(nodes, context_builder.derive_attached_notes(nodes))
        if drift:
            _log_attached_notes_drift(boq, sheet_name, committed_version, drift)
    except Exception:
        pass


# VAV-2b2 (R16): the keys a claimed row carries from the population to its result row
_CLAIM_KEYS = ("claimed_from", "claimed_item", "claimed_kind")


def assemble_population(boq, sheet_name):
    """(committed_version, rows) -- rate-editable rows whose RESOLVED category is an ELIGIBLE config
    (non-empty pipelines AND definitions), ACROSS ALL categories on the sheet (EA-2). Each row keeps
    its excel_row, description, anc_headers, notes AND gains `category_id` + `discipline`.

    Rows resolved to a blank category, or to a category with no eligible config (e.g. an empty-
    pipelines LMS config, or a category with no rate-master config at all), are excluded.
    """
    ctx = build_sheet_context(boq, sheet_name)
    cv = ctx["committed_version"]
    if cv is None:
        return None, []
    resolved = _resolved_categories(boq, sheet_name, cv)
    rate_editable = _rate_editable_excel_rows(boq, sheet_name, cv)
    disciplines = {disc for (_cat, disc) in resolved.values() if disc}
    # SLICE 3: aliases resolve ONE HOP to their target's config (and the target's discipline is
    # loaded alongside); a row whose category is an alias is admitted iff the TARGET is eligible.
    all_cfgs = load_configs_with_alias_targets(disciplines)
    eligible = {key: cfg for key, cfg in all_cfgs.items() if config_is_eligible(cfg, all_cfgs)}
    claims = _filed_claims(boq, sheet_name, ctx, resolved, eligible)
    rows = []
    for r in ctx["rows"]:
        er = r["excel_row"]
        if er not in rate_editable:
            continue
        cat, disc = resolved.get(er, ("", None))
        claim = claims.get(er)
        if claim is not None:
            # VAV-2b2 (R16): a row filed under Misc / Sensors that names a VAV item is read and priced by the VAV helper; it STAYS filed
            # where it is (the run carries where it came from, the panel's note says so) -- no re-filing, no category written
            rr = dict(r)
            rr["category_id"] = claim["category_id"]
            rr["discipline"] = claim["discipline"]
            rr["claimed_from"] = claim["from"]
            rr["claimed_item"] = claim["item"]
            rr["claimed_kind"] = claim["kind"]
            rows.append(rr)
            continue
        if not cat or (disc, cat) not in eligible:
            continue
        rr = dict(r)
        rr["category_id"] = cat
        rr["discipline"] = disc
        rows.append(rr)
    return cv, rows


def _filed_claims(boq, sheet_name, ctx, resolved, eligible):
    """VAV-2b2 (R16, owner 2026-11-21 12:33 / 12:34 "agree on all 3"): {excel_row: {category_id, discipline, from, item, kind}} -- the rows
    an ELIGIBLE config declaring `list_spec.pricing.claims_filed` (VAV Box only, by the validator) claims from the categories it names:
    only on a sheet with a Line Item filed in the claiming category, only rows naming one of its items (vav_claims.claims_for_sheet, the
    Python twin of the client's own-row tests). No config declares the key -> {} with no extra read, so every other sheet is untouched."""
    from nirmaan_stack.services.boq_rate_master import vav_claims

    claimers = [(key, cfg) for key, cfg in eligible.items()
                if isinstance(((cfg.get("list_spec") or {}).get("pricing") or {}).get("claims_filed"), dict)]
    if not claimers:
        return {}
    items = [r for r in ctx["rows"] if (r.get("node_type") or "").strip() == "Line Item"]
    cats_by_row = {r["excel_row"]: (resolved.get(r["excel_row"]) or ("", None))[0] for r in items}
    out = {}
    units = None
    for (disc, cat), cfg in claimers:
        pr = cfg["list_spec"]["pricing"]
        named = set((pr["claims_filed"].get("categories") or {}).keys())
        if not any(c == cat for c in cats_by_row.values()) or not any(c in named for c in cats_by_row.values()):
            continue
        if units is None:
            sheet = frappe.db.get_value(_BOQ_SHEET, {"boq": boq, "sheet_name": sheet_name, "is_current": 1}, "name")
            units = {n["source_row_number"]: n["unit"] for n in frappe.get_all(
                _BOQ_NODES, filters={"boq": boq, "sheet": sheet, "is_current": 1}, fields=["source_row_number", "unit"])} if sheet else {}
        lines = {}
        for r in items:
            if cats_by_row.get(r["excel_row"]) not in named:
                continue
            own = r.get("own_notes_raw")
            text = " | ".join(t for t in [r.get("description") or "", own if isinstance(own, str) else ""] if t.strip())
            lines[r["excel_row"]] = {"text": text, "unit": units.get(r["excel_row"]) or "", "headings": list((r.get("anc_headers") or [])[1:])}
        for er, c in vav_claims.claims_for_sheet(pr, cat, lines, cats_by_row).items():
            out.setdefault(er, dict(c, category_id=cat, discipline=disc))
    return out


# ── AI extraction (mirrors ai_voter) ────────────────────────────────────────────────
# ── EA-7: the tiered, labelled payload ──────────────────────────────────────────────
# The FULL tier reaches self (distance 0), the immediate parent (1) and the grandparent (2).
# The great-grandparent (3) and everything above it is LEAN. Owner-locked 2026-08-04; this
# SUPERSEDES the earlier banked note that put the boundary after the immediate parent.
_FULL_TIER_MAX_DISTANCE = 2

# distance -> the human-legible relation label. Beyond the named ones the numeric `distance`
# carries the provenance, so nothing is lost by falling back to a generic label.
_RELATION_BY_DISTANCE = {0: "self", 1: "parent", 2: "grandparent", 3: "great_grandparent"}


def _as_list(raw):
    """A raw JSON note field -> a flat list of non-empty strings. Mirrors the shapes
    context_builder._notes_text tolerates (list | dict | str | already-parsed), but keeps the
    values SEPARATE instead of joining them."""
    if not raw:
        return []
    v = raw
    if isinstance(v, str):
        try:
            v = json.loads(v)
        except Exception:
            s = v.strip()
            return [s] if s else []
    if isinstance(v, list):
        return [str(x).strip() for x in v if str(x).strip()]
    if isinstance(v, dict):
        out = []
        for val in v.values():
            if isinstance(val, list):
                out += [str(x).strip() for x in val if str(x).strip()]
            elif str(val).strip():
                out.append(str(val).strip())
        return out
    s = str(v).strip()
    return [s] if s else []


def _attached_of(node):
    """F1-a (owner 2026-10-22, O1): the attached notes the PRICING payload reads for a row or an ancestor -- the list
    context_builder DERIVED from the current tree by the commit's own rule (`derived_attached_notes`), never the saved
    `attached_notes` copy, which is stale on sheets committed before 2026-08-11. The saved copy is read only for a dict
    that has no derived key at all (a hand-built row; every row from build_sheet_context carries it, None included).
    The classifier keeps reading the saved copy (O1)."""
    if "derived_attached_notes" in node:
        return node["derived_attached_notes"]
    return node.get("attached_notes")


def _as_labelled_map(raw):
    """append_notes_raw is {column-header: value}. Keeping it as a MAP preserves which COLUMN each
    appended note came from -- free extra provenance, and exactly the machine-legible labelling
    EA-7 is for. Non-dict shapes degrade to a list under a generic key."""
    if not raw:
        return {}
    v = raw
    if isinstance(v, str):
        try:
            v = json.loads(v)
        except Exception:
            s = v.strip()
            return {"note": s} if s else {}
    if isinstance(v, dict):
        return {str(k): str(x).strip() for k, x in v.items() if str(x).strip()}
    vals = _as_list(v)
    return {"note": " | ".join(vals)} if vals else {}


def _note_block(own_raw, attached_raw, appended_raw, tier):
    """The labelled note block for one node, honouring the tier.

    FULL -> own + appended + attached. LEAN -> appended ONLY.

    The flat `notes` field rides the FULL tier with `attached`: it is node-borne body text of the
    same class, not a per-column append, and the owner's lean-tier wording is "description +
    appended notes ONLY" -- which excludes everything it does not name. Measured inert on the whole
    cert corpus (0 of 1,714 nodes across the five sheets carry a flat note; 337 of 35,734 DB-wide),
    so the reading is cheap to revisit if the owner rules otherwise.

    An EMPTY kind is OMITTED rather than sent as an empty container: absence is then unambiguous
    and the payload does not pay for silence.
    """
    block = {}
    appended = _as_labelled_map(appended_raw)
    if appended:
        block["appended"] = appended
    if tier == "full":
        own = _as_list(own_raw)
        if own:
            block["own"] = own
        attached = _as_list(attached_raw)
        if attached:
            block["attached"] = attached
    return block


def _ai_item(row):
    """One extraction payload item: {id, description, notes, ancestor_chain} -- the SAME four keys
    as before, with LABELLED values.

    `notes` is no longer one pipe-joined string. It is a map keyed by NOTE KIND (own / attached /
    appended), so the model -- and a later weighting slice -- can tell which text is the row's own
    body, which was attached to it, and which column an appended note came from. `appended` stays a
    {column-header: value} map so the column itself is part of the provenance.

    `ancestor_chain` is no longer a flat list of description strings. Each entry is a labelled
    object carrying `relation` + `distance` + `tier` alongside its description and its own note
    block, so every text fragment in the payload says WHOSE it is and WHAT KIND it is. Root-first,
    unchanged. The sheet name stays the outermost entry (it is a label, not a node: no distance,
    no tier, no notes).

    PER-ROW, NEVER DEDUPED (owner-locked after measurement): a shared ancestor's text is repeated
    in full on every row beneath it. 86-94% of ancestor text on real sheets is repetition and that
    cost is accepted in exchange for each row being independently readable inline.
    """
    anc = row.get("ancestors") or []
    n = len(anc)
    chain = [{"relation": "sheet", "description": str(row.get("sheet_name") or "")}]
    for i, a in enumerate(anc):  # root-first
        distance = n - i  # 1 == the immediate parent
        tier = "full" if distance <= _FULL_TIER_MAX_DISTANCE else "lean"
        entry = {
            "relation": _RELATION_BY_DISTANCE.get(distance, "ancestor"),
            "distance": distance,
            "tier": tier,
            "node_type": a.get("node_type") or "",
            "description": a.get("description") or "",
        }
        block = _note_block(a.get("own_notes_raw"), _attached_of(a),
                            a.get("append_notes_raw"), tier)
        if block:
            entry["notes"] = block
        chain.append(entry)

    item = {
        "id": row["excel_row"],
        "description": row.get("description") or "",
        "ancestor_chain": chain,
    }
    self_block = _note_block(row.get("own_notes_raw"), _attached_of(row),
                             row.get("append_notes_raw"), "full")
    if self_block:
        item["notes"] = self_block
    return item


# The one paragraph that tells the model how to read the labels. It lives HERE, in the wrapper,
# following the established convention in _extract_batch (SYNONYMS / DEFAULTS / ESTIMATOR_RULES /
# SLOT_SPEC are all appended the same way) -- the .md prompt ASSETS stay untouched.
_ROW_CONTEXT_SHAPE_GUIDANCE = (
    "\n\nROW_CONTEXT_SHAPE: each row in ROWS carries labelled provenance. `description` is the "
    "row's own text. `notes` (when present) is keyed by note KIND: `own` = the row's own note "
    "body, `attached` = notes attached to that row, `appended` = a {column-header: value} map of "
    "per-column appended notes. `ancestor_chain` runs OUTERMOST FIRST and each entry carries "
    "`relation` (sheet / great_grandparent / grandparent / parent), `distance` (1 = the immediate "
    "parent), `tier`, `description` and its own `notes` block in the same kind-keyed shape. "
    "Entries with tier `full` (distance 1-2) carry every note kind; entries with tier `lean` "
    "(distance 3 and above) deliberately carry appended notes only, so absent `own`/`attached` "
    "there means NOT SUPPLIED, not absent in the source. A nearer ancestor's text describes this "
    "row more specifically than a farther one's.\n"
)


# ── PIECE 4: the POINT TYPE matcher (deterministic code, never the model) ───────────────────────
# Owner: "if the line item mentions only Primary/ first or any synonym then length will be 15 mts.
# if it mentions only secondary/looping/ second/ third etc points then length will be 5 mts" --
# "that formula is valid if the line item does not mention the type of points or includes both type
# of points", and "in case of confusion default to the formula".
#
# TWO MECHANISMS, AND NEITHER IS SUFFICIENT ALONE:
#
#  (a) THE PREPOSITION GUARD. The type a row IS sits bare at the head of the phrase ("Secondary
#      Light / Fan Point ..."); the type it merely REFERS TO follows a linking verb ("looped TO
#      Primary Point", "controlled FROM DB"). Without it, the owner's decisive row -- "Secondary ...
#      Looped to Primary Point", which he ruled IS a secondary point -- reads as naming both types
#      and falls to the formula. Measured on the live payload corpus: 78 referential rows, 78
#      resolved SECONDARY, 0 read as primary.
#      ⚠️ HONEST LIMIT: the verb list is drawn FROM this corpus. A BoQ using a verb outside it slips
#      through and is read as the wrong type. The owner allowed a close match; the residual error is
#      bounded by the verb list, not by the grammar.
#
#  (b) NEAREST WINS. Only the SHALLOWEST distance carrying any type token votes. The same decisive
#      row carries "Secondary" at distance 1 and, at distance 2, a note naming BOTH types ("Switch
#      board to Primary & Secondary Point wiring shall be ..."). A flat scan over the whole chain
#      reads BOTH and falls to the formula; nearest-wins gives 5 m, as ruled.
#
# ⚠️ IT READS THE SAME PAYLOAD `_ai_item` BUILDS -- never raw node text and never a chain assembled
# here. A match against a reconstruction measures the reconstruction; that error was made and caught
# on 2026-08-23.
#
# Returns "Primary" | "Secondary" | None. None means BOTH types, NEITHER type, or confusion -- and
# the config's map_attribute skips on it, leaving the existing formula standing untouched.
# The attributes CODE supplies rather than the model. A config declaring one of these gets it
# filled deterministically after the model returns; a config that does not is untouched.
_CODE_SUPPLIED_ATTRS = {"point_type"}
# ⚠️ `\bfirst\s+(?:\w+\s+){0,1}point` TOLERATES ONE INTERVENING WORD BY OWNER RULING (2026-09-04).
# The bare `\bfirst\s+point` missed `first switch point` over that single word, and that near-miss is
# HALF of the Olympia defect: the preamble sentence names BOTH `first switch point` (primary) and
# `looping` (secondary), so it should have fallen to the formula -- but only the secondary token
# matched, so the row read Secondary and took 5 m.
# ⚠️ THE BOUND IS {0,1} AND IT IS MEASURED, NOT GUESSED: across 30,184 line items / 711 committed
# sheets / 178 BoQs, `{0,1}` and `{0,2}` produce the IDENTICAL 208 new matches -- no row anywhere has
# two intervening words. `{0,2}` therefore widens the blast radius for nothing. Do not loosen it
# without re-measuring.
_PT_PRIMARY = [r"\bprimary\b", r"\bfirst\s+(?:\w+\s+){0,1}point", r"first\s+light\s+point",
               r"\b1st\s+point"]
# ⚠️ RATIONALE CORRECTED 2026-09-04 -- THE LIST IS UNCHANGED, THE REASONING WAS WRONG.
# This comment used to argue that the one-word form does not carry the meaning ("the two-word form
# carries the meaning; the one-word form does not"), and it argued it using two `looping` sentences
# -- while `\blooping\b` sat in the list below, matching both of its own counter-examples. The
# rationale contradicted the code it was explaining, and a reader trusting it would have concluded
# `looping` was excluded when it is not.
#
# THE OWNER'S RULING IS THE OPPOSITE AND IT GOVERNS: "looping point is secondary point" (2026-09-04,
# restating 2026-09-01's "loop point is secondary point"). `looping` / `looped` / `loop point` /
# `loop in` are all SECONDARY tokens and stay in the list.
#
# What the two prose examples ("the wiring shall be done in complete looping in system", "only
# looping is allowed in terminal blocks") actually show is a DIFFERENT problem: a METHOD sentence
# describing HOW the wiring is run can be read as WHAT KIND of point the row is. That is real -- it
# is precisely the Olympia defect, where an ancestor note's "...and then looping between the points"
# decided the type of five line items that named no type at all. But the answer is NOT to weaken this
# list. It is the ROW-SHAPE RULES in `point_type_of`: a row whose own description carries the
# point-set structure settles its own type and never consults the ancestor. See the two shape
# patterns below.
#
# ⚠️ `_PT_SECONDARY` IS NOT EDITABLE. Bare `loop` remains deliberately ABSENT (a genuinely weaker
# signal than `looping`), and nothing here may be added or removed without an owner ruling.
_PT_SECONDARY = [r"\bsecondary\b", r"\blooping\b", r"\blooped\b", r"\bsecond\s+point",
                 r"\bthird\b", r"\b3rd\b", r"loop\s+in", r"\bloop\s+point"]
_PT_REFERENTIAL = re.compile(
    r"(looped|loop(?:ing)?|controlled|extended|tapped|connected|drawn|fed)"
    r"\s+(?:to|from|with|off)\s+(?:the\s+)?(primary|first|1st)", re.I)

# ── THE ROW-SHAPE RULES (owner ruling 2026-09-04) ───────────────────────────────────────────────
# THE UNIFYING IDEA, and it is what makes these one rule rather than two special cases:
# COUNT THE POINTS THE ROW COVERS AND PRICE EACH BY ITS TYPE. A row covering n points names one
# primary (the first) and n-1 secondaries looped off it -- which is exactly `15 + (n-1) * 5`. The
# formula was never a special case; it IS the both-types answer. So a row whose own description
# carries a point-set structure has BOTH types by construction and must resolve to None, letting the
# config's `derive_attribute` compute the formula.
#
# Owner: "the structure ofthe actual line items x no of ligh/fan/anything else points controlled by
# Y type switch has both primary and secondary and should be treated as such" and "X no of y type
# points. Y canbe many things and not just lights."
#
# ⚠️ STRUCTURAL, NEVER A FIXTURE LIST. Neither pattern names light, fan, sensor, AC or any other
# fixture -- they key on a COUNT, the word `point(s)`, and (for the first) the verb `controlled`.
# A fixture list would go stale on the first BoQ using a word nobody thought of, and the owner ruled
# the structure explicitly. `test_shape_patterns_name_no_fixture` fails if a fixture word appears.
# ⚠️ THE CORPUS CANNOT PROVE THE CROSS-FIXTURE PROPERTY: measured over 30,184 line items, the word
# before `point(s)` in this shape is `light` (143) and `1light` (2) and NOTHING ELSE. The
# two-fixture-family limit is a fact about the data, not about the pattern; the requirement to
# demonstrate ten fixture types was WITHDRAWN by the owner as unsatisfiable.

# (1) THE SWITCH-CLAUSE SHAPE: a COUNT of points CONTROLLED BY a switch.
#     Reaches 23 of the 30 known-affected rows, including both `BOQ-26-00019` production ladders and
#     all five Olympia rows. Measured: moves 0 of the 244 self-determined rows and 0 of the 309
#     already-correct formula rows.
_PT_SHAPE_SWITCH = re.compile(r"\d[^.]{0,30}?\bpoints?\b[^.]{0,40}?\bcontrolled\b", re.I)

# (2) THE COUNT-ONLY SHAPE: a count of points with NO switch clause ("Upto 10 Light Points").
#     Owner: "this shape is also both primary and secondary and should be evaluated by the formula".
#     ⚠️ THE WHOLE-DESCRIPTION ANCHOR IS WHAT MAKES THIS SAFE, AND IT WAS MEASURED, NOT ARGUED.
#     This pattern is far broader than (1) and the corpus was asked three questions before it was
#     written: unanchored (`\d+\s+(?:\w+\s+){0,2}points?` anywhere in the line) changes 20 rows and
#     leaks into switch-clause rows that (1) already owns; restricting to the PLURAL alone still
#     changes 16; anchoring to the WHOLE description changes exactly 3 -- the three target rows,
#     with zero collateral. Requiring the literal lead-in `upto` was rejected for the same reason a
#     fixture list is: it enumerates a word, so the lead-in is OPTIONAL here.
_PT_SHAPE_COUNT_ONLY = re.compile(
    r"^\W*(?:up\s*to\s+|upto\s+|max(?:imum)?\s+)?"
    r"(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty|thirty)"
    r"\s+(?:\w+\s+){0,2}points?\W*$", re.I)


def _pt_row_shape_is_both_types(description):
    """True when the row's OWN description carries a point-set structure -- a count of points, with
    or without a switch clause -- and therefore covers a primary AND its secondaries."""
    text = description or ""
    return bool(_PT_SHAPE_SWITCH.search(text) or _PT_SHAPE_COUNT_ONLY.search(text))


# ── THE POINT COUNT (owner ruling 2026-09-05) ───────────────────────────────────────────────────
# ⚠️ THE UNIT GUARD IS THE WHOLE DESIGN OF THIS EXTRACTOR, AND IT WAS MEASURED INTO EXISTENCE.
# The obvious pattern -- a number within a couple of words of `point` -- reads "One 16 Amps point
# per circuit" as SIXTEEN POINTS. It is an AMPERAGE. That false parse is not hypothetical: it is
# what the first census reported, and it made a rule look like it had a population when it did not.
# So a unit word may never sit between the number and `point`; every word in the gap must be a
# non-unit word. Measured over 30,184 line items: the guard rejects both amperage rows and keeps
# every genuine one (`3 light point` -> 3, `Upto 10 Light Points` -> 10, `Three (3) ...` -> 3).
_PT_COUNT_UNITS = (r"amp|amps|a|w|watt|watts|sqmm|sq|mm|dia|core|cores|r|c|x|kw|va|kva|no|nos|"
                   r"pole|way")
_PT_COUNT_WORDS = {w: i + 1 for i, w in enumerate(
    "one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
    "sixteen seventeen eighteen nineteen twenty".split())}
_PT_COUNT_WORDS["thirty"] = 30
_PT_COUNT_DIGIT = re.compile(
    r"(\d+)\s+(?:(?!(?:" + _PT_COUNT_UNITS + r")\b)\w+\s+){0,2}?points?\b", re.I)
_PT_COUNT_WORD = re.compile(
    r"\b(" + "|".join(_PT_COUNT_WORDS) + r")\b\s*(?:\([^)]*\))?\s*"
    r"(?:(?!(?:" + _PT_COUNT_UNITS + r")\b)\w+\s+){0,2}?points?\b", re.I)


def _stated(row_out, attr):
    """True when `row_out` already carries a real value for `attr` -- i.e. the model answered it.
    A code-supplied derivation must never overwrite one."""
    cell = row_out.get(attr)
    return isinstance(cell, dict) and cell.get("value") not in (None, "")


def point_count_of(description):
    """How many points the row's OWN description says it covers, or None. Digits first, then number
    words -- a sheet writes either ("12 light point", "Three (3) light points")."""
    text = description or ""
    m = _PT_COUNT_DIGIT.search(text)
    if m:
        return int(m.group(1))
    m = _PT_COUNT_WORD.search(text)
    return _PT_COUNT_WORDS.get(m.group(1).lower()) if m else None


# ELR-3a (owner R-R1 Q3, 2026-10-28): the Pricing Input the n x 5 read-back multiplies by -- "Point wiring - circuit
# length per further point" (5 m in Electrical v69). The SAME input point_wiring's rules read for a looped point and for
# each further point, so the stored length and the rule can never be two different numbers.
SECONDARY_LENGTH_INPUT = "pw_circuit_length_further"


def secondary_length_per_point():
    """ELR-3a: the LIVE value of `SECONDARY_LENGTH_INPUT` (its `factor`), or None when no active Electrical Pricing Input
    carries it or its value is not a positive number. One read; the caller reads it once per batch."""
    for r in frappe.get_all(_MASTER_ITEM, filters={"active": 1, "kind": "electrical_pricing_input"},
                            fields=["attributes", "rates"]):
        attrs = r["attributes"] if isinstance(r["attributes"], dict) else json.loads(r["attributes"] or "{}")
        if attrs.get("item") != SECONDARY_LENGTH_INPUT:
            continue
        rates = r["rates"] if isinstance(r["rates"], dict) else json.loads(r["rates"] or "{}")
        v = rates.get("factor")
        if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and 0 < v < float("inf"):
            return float(v)
        return None
    return None


def secondary_length_m(item, per_point=None):
    """THE n x 5 MECHANISM (owner ruling 2026-09-05: "ok. still buid the mechanism").

    A row that names ONLY secondary points in its OWN text and states a count of n covers n
    secondaries, so its circuit length is n x `per_point` -- not the flat per-point length every secondary row
    takes today. Returns the length, or None when the rule does not apply and the flat length stands.

    ELR-3a (owner R-R1 Q3): `per_point` is the LIVE "circuit length per further point" Pricing Input
    (`secondary_length_per_point`), never a literal 5. None (the input absent or unreadable) -> None: no length is
    written and the rules' own per-point value prices the row -- a guessed 5 would be the literal this replaced.
    The stored length is fixed when it is read back; a later edit of the input does not reach it (owner Q3, accepted).

    ⚠️ ITS POPULATION IS CURRENTLY ZERO AND THAT IS REPORTED, NOT HIDDEN. Measured over 30,184 line
    items: no point_wiring row matches. The two rows an earlier census offered were the amperage
    false-parses the unit guard now rejects. It is built because the owner ruled it built -- so the
    next such row is right the first time -- and it is pinned by a SYNTHETIC test precisely because
    the corpus does not exercise it.
    """
    if per_point is None:
        return None
    n = point_count_of(item.get("description"))
    if n is None or n <= 1:
        return None
    if _pt_own_types(item) != {"S"}:
        return None
    # a whole length stays a whole number (20, never 20.0): the stored value is byte-identical to the literal era's
    length = n * per_point
    return int(length) if float(length).is_integer() else length


def _pt_own_types(item):
    """The type letters the row's OWN text (distance 0) names -- {"P"}, {"S"}, both, or empty."""
    for distance, text in _pt_layers(item):
        if distance != 0 or not text:
            continue
        got = set()
        for rx in _PT_PRIMARY:
            for m in re.finditer(rx, text, re.I):
                seg = text[max(0, m.start() - 90):m.end() + 90]
                if not _PT_REFERENTIAL.search(seg):
                    got.add("P")
        for rx in _PT_SECONDARY:
            if re.search(rx, text, re.I):
                got.add("S")
        return got
    return set()


def _pt_note_text(block):
    """Every note kind of one payload note block, flattened. Mirrors `_note_block`'s shapes."""
    if not isinstance(block, dict):
        return ""
    out = []
    for kind in ("own", "attached"):
        v = block.get(kind)
        if isinstance(v, list):
            out.extend(str(x) for x in v)
        elif v:
            out.append(str(v))
    ap = block.get("appended")
    if isinstance(ap, dict):
        out.extend(str(x) for x in ap.values())
    elif ap:
        out.append(str(ap))
    return " ".join(out)


def _pt_layers(item):
    """(distance, text) for one payload item. distance 0 = the row itself; the sheet label is NOT a
    node and never votes."""
    layers = [(0, (item.get("description") or "") + " " + _pt_note_text(item.get("notes")))]
    for e in item.get("ancestor_chain") or []:
        if e.get("relation") == "sheet":
            continue
        layers.append((e.get("distance"),
                       (e.get("description") or "") + " " + _pt_note_text(e.get("notes"))))
    return layers


def point_type_of(item):
    """The point type this row IS, read from the payload item. See the block comment above."""
    by_distance = {}
    for distance, text in _pt_layers(item):
        if not text or not text.strip() or distance is None:
            continue
        for rx in _PT_PRIMARY:
            for m in re.finditer(rx, text, re.I):
                seg = text[max(0, m.start() - 90):m.end() + 90]
                # THE GUARD: a primary token reached through a linking verb is a REFERENCE to another
                # point, not this row's own type. It does not vote.
                if _PT_REFERENTIAL.search(seg):
                    continue
                by_distance.setdefault(distance, set()).add("P")
        for rx in _PT_SECONDARY:
            if re.search(rx, text, re.I):
                by_distance.setdefault(distance, set()).add("S")
    # ⚠️ THE ROW-SHAPE RULES SIT EXACTLY HERE, AND THE POSITION IS THE WHOLE DESIGN.
    #
    # AFTER the scan, so `0 in by_distance` is available and means "the row's own text named a type".
    # BEFORE nearest-wins, so the row's own STRUCTURE outranks any ancestor -- which is the point:
    # Olympia's five line items name no type, and an ancestor note's "looping" was deciding for them.
    #
    # `0 not in by_distance` is the PRECEDENCE GUARD and it is a STRUCTURAL guarantee, not a measured
    # one: the 244 self-determined rows are BY DEFINITION the rows with a token at distance 0, so
    # this branch cannot reach them. A row saying "Secondary light points (loop points after
    # primary)" stays Secondary. Rows that already reach the formula with no token anywhere are
    # value-unchanged -- they returned None below and return None here.
    if 0 not in by_distance and _pt_row_shape_is_both_types(item.get("description")):
        return None                      # BOTH types by structure -> the formula stands
    # ⚠️ THE COUNT OUTRANKS THE TOKEN (owner ruling 2026-09-05). THIS IS NOT A WORKAROUND.
    # A row covering n > 1 points genuinely HAS one primary and n-1 secondaries -- that is exactly
    # what `15 + (n-1) * 5` computes. So a stated count of more than one is a FACT ABOUT THE ROW
    # that contradicts any single-type reading of it, and it wins. It is the same idea as the two
    # shape rules above: the row's own structure outranks a token.
    #
    # ⚠️ IT DELIBERATELY REACHES ROWS THAT NAME THEIR OWN TYPE -- unlike the shape rules, which are
    # fenced out by `0 not in by_distance`. That fence is what protected the self-determined rows,
    # and it is also what left 57 of them wrong: "12 light point controlled by MCB ... Point wiring
    # will start from First Light point" read as ONE primary at a flat 15 m, because a sentence
    # saying WHERE THE WIRING STARTS was taken for the row's type. The count is the evidence that
    # settles it.
    #
    # ⚠️ THE ORDERING WITH THE n x 5 MECHANISM IS LOAD-BEARING:
    #     count > 1 AND the row's own text names ONLY secondary -> stays Secondary, and
    #         `secondary_length_m` gives it n x 5. This branch must NOT swallow that population.
    #     count > 1 AND primary, or both, or neither -> None -> the formula.
    _count = point_count_of(item.get("description"))
    if _count is not None and _count > 1:
        if _pt_own_types(item) == {"S"}:
            return "Secondary"           # the n x 5 population -- left to `secondary_length_m`
        return None                      # one primary + (n-1) secondaries -> the formula
    if not by_distance:
        return None                      # NEITHER type named -> the formula stands
    votes = by_distance[min(by_distance)]  # NEAREST WINS
    if votes == {"P"}:
        return "Primary"
    if votes == {"S"}:
        return "Secondary"
    return None                          # BOTH types at the nearest level -> the formula stands


def _coerce_value(defn, raw, synonyms_for_attr=None):
    """The VALUE-ONLY contract, UNCHANGED. Every pre-capture caller keeps calling this and gets
    exactly what it got before.

    It is a thin delegation to `_coerce_value_ex`, which holds the one and only implementation --
    so "the value" and "the value plus why" can never drift apart. That structure is the point:
    the alternative (re-deriving the checks at the capture site to explain a None) is precisely the
    duplication this codebase has been bitten by three times, per the coercion-twin warnings.
    """
    return _coerce_value_ex(defn, raw, synonyms_for_attr)[0]


def _coerce_value_ex(defn, raw, synonyms_for_attr=None):
    """Coerce/validate one extracted value against its definition, returning `(value, reason)`.

    `reason` is one of the COERCE_* constants and is what makes a DROP visible as a drop: a raw
    non-null arriving with a coerced null is a value we discarded, and the reason says which of the
    checks discarded it. `COERCE_ABSENT` is NOT a failure -- it means the model returned null.

    The coercion rules themselves are byte-unchanged from the value-only version:
    choice -> must be an allowed
    value (else None; for an identity attribute the allowed values ARE the catalog); number -> a
    float/int (else None); number_choice -> a float/int that must also be a member of its NUMERIC
    domain (else None); null stays None.

    ⚠️ THIS IS ONE OF TWO PLACES AN ATTRIBUTE VALUE IS COERCED. The other is the frontend match
    coercion (`rateMasterStructure.coerceForMatch`), which turns a value into a catalog match key. A
    NEW ATTRIBUTE TYPE MUST BE TAUGHT TO BOTH: CP2 added `number_choice`, taught the frontend and the
    config validator, and missed this function -- so every core and thickness the model returned was
    nulled here and no point_wiring row could price. Both sites compare numerically for
    `number_choice`; neither may compare it by string.

    EA-DIFF: `synonyms_for_attr` ({variant: canonical}) maps a returned variant to its canonical BEFORE
    the choice check -- defence in depth, so a model that echoes the row's variant (e.g. GI) still
    lands on the canonical (MS) even though the .md prompt was told to map it. Price-interchangeable
    per business rule."""
    if raw is None:
        return None, COERCE_ABSENT
    # EA-4a-r: the "None" sentinel is POSITIVE ABSENCE -- preserve it verbatim for an allow_none def (a
    # number one included, where float("None") would raise and drop the signal). Distinct from null/blank.
    if defn.get("allow_none") and str(raw) == "None":
        return "None", COERCE_OK_NONE
    # NUMERIC types: `number` (a free numeric input) and `number_choice` (a DROPDOWN that produces a
    # NUMBER -- CP2). Both store a number; only number_choice carries a domain to check.
    if defn["type"] in ("number", "number_choice"):
        try:
            v = float(raw)
        except (TypeError, ValueError):
            return None, COERCE_NOT_A_NUMBER
        v = int(v) if v == int(v) else v
        if defn["type"] == "number_choice":
            # ⚠️ MEMBERSHIP MUST COMPARE LIKE WITH LIKE. The domain is resolved from the catalog, so
            # its members are FLOATS, while the model may answer 1, "1", 1.0 or "1.0" -- all the same
            # value. Comparing `str(raw)` against floats (the pre-fix choice-branch path) NEVER
            # matched, so every correct answer was discarded and no point_wiring row could price.
            # Compare numerically on BOTH sides; a value genuinely outside the domain is still
            # REJECTED -- this is like-for-like comparison, not abandoning the check.
            allowed = defn.get("values")
            if allowed:
                domain = []
                for a in allowed:
                    try:
                        domain.append(float(a))
                    except (TypeError, ValueError):
                        continue  # a non-numeric member (e.g. a "None" entry) never matches a number
                if domain and float(v) not in domain:
                    return None, COERCE_OUTSIDE_DOMAIN
        return v, COERCE_OK
    # choice (incl. the identity catalog)
    sval = str(raw)
    synonym_applied = False
    if synonyms_for_attr and sval in synonyms_for_attr:
        sval = str(synonyms_for_attr[sval])  # variant -> canonical, before the allowed-values check
        synonym_applied = True
    allowed = defn.get("values")
    if allowed and sval not in allowed:
        # NOTE: a "synonym miss" is NOT a separate branch in this function -- an unmapped variant
        # simply reaches the allowed-values check and fails it here. Whether a synonym WAS applied
        # is reported through COERCE_OK_SYNONYM on the success path.
        return None, COERCE_NOT_ALLOWED
    return sval, (COERCE_OK_SYNONYM if synonym_applied else COERCE_OK)


def scrub_unpaired_slot_defaults(row_out, defaults):
    """SLICE 5 (B2 / R-B) -- drop a quantity whose paired item slot came back positively absent.

    PURE apart from mutating the `row_out` it is handed (the same dict `_extract_batch` is
    assembling). Returns the list of attribute ids scrubbed, so the caller can record them.

    ⚠️ THE PROMPT SENTENCE IS GUIDANCE; THIS IS THE ENFORCEMENT. The phantom quantities it removes
    were produced by a model following default guidance, so a second instruction to the same model
    would be another thing to hope for rather than a guarantee. Measured: 84 across the live corpus,
    every one of them the value 1.

    ⚠️ IT KEYS ON THE "None" SENTINEL, NOT ON "not named", AND THE DIFFERENCE IS LOAD-BEARING.
    "None" is POSITIVE ABSENCE -- the row carries no such component. BLANK is "unknown, the pipeline
    will work it out". Scrubbing blanks too would clear `plate_qty` on every row whose plate the
    LADDER computes -- 94 of 122 live rows -- and a null qty makes `component_ref` refuse the WHOLE
    pipeline, so those rows would stop pricing altogether. Absent slot => no component => no
    quantity; unknown slot => leave the default alone.

    It drops the value whatever its provenance, not only a `defaulted: true` one: a quantity for a
    component the row says is not there is meaningless however it arose, and that is the same
    statement `disables_when_none` already makes on the panel.
    """
    scrubbed = []
    if not defaults:
        return scrubbed
    for aid, spec in defaults.items():
        if not isinstance(spec, dict):
            continue
        pair = spec.get("requires_named")
        if not pair or aid not in row_out:
            continue
        if (row_out.get(pair) or {}).get("value") != _NONE_SENTINEL:
            continue
        if row_out[aid].get("value") is None:
            continue
        row_out[aid]["value"] = None
        row_out[aid].pop("defaulted", None)
        scrubbed.append(aid)
    return scrubbed


# The confidence a CODE-filled paired default carries. The DEFAULTS prompt asks the model for a
# default "with moderate confidence"; observed model defaults on the live corpus sit at 0.5-0.6.
# The value is deliberately NOT 1.0: a filled default is a rule, not a reading.
_PAIRED_FILL_CONFIDENCE = 0.5


def paired_fill_plan(cfg):
    """PAIRED-QUANTITY FILL, case (b) -- which paired ITEM slots the pipeline COMPUTES rather than
    reads, and which quantity terms decide whether it will. Derived FROM THE CONFIG, never from a
    category or attribute name (the HV-10 lesson): a config declaring no `module_fit` ladder over a
    paired item returns None and case (b) is inert for it; case (a) never needs a plan.

    Returns {"computed_items": [item ids that are a module_fit ladder `bind` AND the `requires_named`
    target of a default], "occupancy_terms": [{"attr": qty_id, "none_when": item_id}, ...]} -- the
    SAME terms `module_fit` sums, read from the first module_fit step found (every pipeline of a
    config shares one module_fit shape; the mint pins assert it)."""
    cfg = cfg or {}
    defaults = cfg.get("extraction_defaults") or {}
    pair_items = {spec.get("requires_named") for spec in defaults.values()
                  if isinstance(spec, dict) and spec.get("requires_named")}
    if not pair_items:
        return None
    computed, terms = set(), []
    for pl in (cfg.get("pipelines") or {}).values():
        for step in (pl or {}).get("steps") or []:
            if step.get("step") != "module_fit":
                continue
            params = step.get("params") or {}
            for ladder in params.get("ladders") or []:
                if ladder.get("bind") in pair_items:
                    computed.add(ladder["bind"])
            if not terms:
                terms = [{"attr": t.get("attr"), "none_when": t.get("none_when")}
                         for t in params.get("terms") or [] if t.get("attr")]
    if not computed:
        return None
    return {"computed_items": sorted(computed), "occupancy_terms": terms}


def fill_paired_slot_defaults(row_out, defaults, plan=None):
    """PAIRED-QUANTITY FILL (owner rulings 2026-09-07) -- the MIRROR of the scrub above.

    The scrub REMOVES a quantity whose item is "None". This FILLS a quantity that came back BLANK
    when its item is present, with the DECLARED default, marked `defaulted: true` exactly as the
    model's own claimed defaults are marked (`_extract_batch` keeps that flag at the coercion site;
    the panel's amber badge reads it). Owner, verbatim: "if the item is filled but qty is blank then
    it should be populated default 1. when item is none or blank it, the default qty rule sshould
    not be applied" -- and, for the plate only, "this should be included": a plate the row never
    named but WILL BUY, because the ladder computes one from the occupants.

    THE RULE, exactly:
      (a) for EVERY `requires_named` pair: qty BLANK and item FILLED (a real value, not "None", not
          blank) -> fill the declared default.
      (b) ONLY for a pair whose item is a module_fit ladder BIND (`plan.computed_items` -- the plate):
          qty BLANK and item BLANK and the row is OCCUPIED -> fill. Occupied mirrors `module_fit`'s
          own sum: some occupancy term whose item is FILLED (not "None", not blank -- a blank item
          would bindMiss the row anyway) carries a quantity above zero, AFTER case (a) has run.
      NEVER when the item is "None". NEVER when the item is blank outside case (b). NEVER over a
      quantity the model READ -- a read 0 is a value, not a blank, and it is left alone.

    ⚠️ THE PROMPT SENTENCE (SLOT-PAIRED DEFAULTS) ALREADY SAYS ALL OF THIS AND THE MODEL IGNORES
    IT: measured 2026-09-07, `plate_qty` null on 72 of 281 blank-plate rows (54 with occupants, 30 of
    them priced only after a pricer typed the 1). This is the enforcement; the sentence stays as
    guidance. PURE apart from mutating `row_out`; returns the ids filled so the caller records them.
    Affects NEW extractions only -- stored rows keep their blanks until re-run (owner: "exisiting rows
    stay broken. it ok")."""
    filled = []
    if not defaults:
        return filled
    pairs = [(aid, spec) for aid, spec in defaults.items()
             if isinstance(spec, dict) and spec.get("requires_named") and "default" in spec]
    if not pairs:
        return filled

    def _state(item_id):
        v = (row_out.get(item_id) or {}).get("value")
        if v == _NONE_SENTINEL:
            return "none"
        return "blank" if v is None or v == "" else "filled"

    def _qty_blank(aid):
        cell = row_out.get(aid)
        return cell is None or cell.get("value") is None or cell.get("value") == ""

    def _fill(aid, spec):
        row_out[aid] = {"value": spec["default"], "confidence": _PAIRED_FILL_CONFIDENCE,
                        "defaulted": True}
        filled.append(aid)

    # (a) a named item with an unread quantity -- every pair.
    for aid, spec in pairs:
        if _qty_blank(aid) and _state(spec["requires_named"]) == "filled":
            _fill(aid, spec)

    # (b) a COMPUTED item (the plate) the row never named but will buy.
    if plan:
        computed = set(plan.get("computed_items") or [])

        def _positive(v):
            try:
                return float(v) > 0
            except (TypeError, ValueError):
                return False

        occupied = any(
            (not t.get("none_when") or _state(t["none_when"]) == "filled")
            and _positive((row_out.get(t["attr"]) or {}).get("value"))
            for t in plan.get("occupancy_terms") or []
        )
        if occupied:
            for aid, spec in pairs:
                item = spec["requires_named"]
                if item in computed and _qty_blank(aid) and _state(item) == "blank":
                    _fill(aid, spec)
    return filled


# ── F-25 SLICE 2: the back box's STATED module count -- read by the model AS WRITTEN, picked by CODE ──
#
# THE PROMPT SENTENCE IS GUIDANCE; THIS IS THE ENFORCEMENT -- the same doctrine as `apply_conductor_floor`
# and `fill_paired_slot_defaults`. The model is asked (rule S4, the shared block) to write the box's
# module count EXACTLY as the text writes it and to convert nothing; the owner's "higher of a range"
# pick ("9/8M" -> 9, "1 or 2 Module" -> 2, "2/3 module way" -> 3) is a CALCULATION, and a calculation
# does not go in the prompt at all. It lives here, at the extraction layer, for one structural reason:
# the attribute is `number`-typed (the api validator refuses a value-less `choice`, and a number is what
# the interpreter reads), so `_coerce_value_ex` would DROP a token like "9/8" as not-a-number. The raw
# token therefore exists in exactly one place -- the model's reply, before coercion -- and that is
# where the pick has to happen. The capture log keeps the raw token beside the parsed count.
#
# ⚠️ A DIMENSION IS NOT A COUNT. A row giving only millimetres ("72 mm x 90 mm x 50 mm") defaults to
# 3M by owner ruling ("this is ok"), so numbers carrying a millimetre unit and whole dimension chains
# (a x b x c) are struck out BEFORE the integers are read -- otherwise "50mm" would buy a box that does
# not exist and the whole row would refuse. The prompt says the same thing; this is what makes it true.
#
# ⚠️ CONFIG-DERIVED, NAMING NO CATEGORY OR ATTRIBUTE (the HV-10 lesson). The attribute set is read from
# the pipelines: an attribute a `module_fit` ladder names as `on_zero_from` is one whose stated count the
# interpreter reads on the zero-module path, so it is the one that must arrive as a count. A config with
# no such ladder key yields an empty list and the parse is inert for it -- every category but
# switches_sockets today (point_wiring carries `on_zero_modules` only, and is untouched).

_MM_UNIT_RE = re.compile(r"\d+(?:\.\d+)?\s*(?:mm|millimet(?:re|er)s?)\b", re.IGNORECASE)
_DIMENSION_CHAIN_RE = re.compile(r"\d+(?:\.\d+)?\s*[x×*]\s*\d+(?:\.\d+)?(?:\s*[x×*]\s*\d+(?:\.\d+)?)*", re.IGNORECASE)


def module_count_from_text(raw):
    """The module count a stated token carries, as an int, or None when it carries none.

    A number arrives as itself (9 -> 9; 9.0 -> 9; a non-integer or non-positive number is NOT a
    count -> None). A string is read for its integers AFTER every millimetre-unit number and every
    dimension chain has been struck out; the HIGHEST remaining integer is the count (the owner's
    range rule: extraction provides the higher count and the ladder fits it, exact or next higher).
    None / blank -> None. PURE."""
    if raw is None:
        return None
    if isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        v = float(raw)
        if v != v or v <= 0 or v != int(v):
            return None
        return int(v)
    text = str(raw).strip()
    if not text:
        return None
    text = _DIMENSION_CHAIN_RE.sub(" ", text)
    text = _MM_UNIT_RE.sub(" ", text)
    found = [int(n) for n in re.findall(r"\d+", text)]
    found = [n for n in found if n > 0]
    return max(found) if found else None


def zero_path_stated_attrs(cfg):
    """The attribute ids some `module_fit` ladder reads as its stated count on the ZERO-module path
    (`on_zero_from`), sorted, de-duplicated. Derived FROM THE CONFIG; [] for a config declaring none,
    which makes `_extract_batch`'s parse inert for it."""
    out = set()
    for pl in ((cfg or {}).get("pipelines") or {}).values():
        for step in (pl or {}).get("steps") or []:
            if step.get("step") != "module_fit":
                continue
            for ladder in (step.get("params") or {}).get("ladders") or []:
                src = ladder.get("on_zero_from")
                if isinstance(src, str) and src.strip():
                    out.add(src.strip())
    return sorted(out)


def force_absent_dependents(row_out, absent_rules):
    """PW-CIRCUIT-STRETCH -- a component the row declares ABSENT has an absent SPECIFICATION.

    PURE apart from mutating the `row_out` it is handed, and it returns the ids it filled so the
    caller can record them -- the same shape as `scrub_unpaired_slot_defaults` directly above.

    ⚠️ THE PROMPT SENTENCE IS GUIDANCE; THIS IS THE ENFORCEMENT. `extraction_none_guidance` already
    tells the model that a component the bill does not carry is "None", and the model obeys it on
    most rows and not on all: measured on the 251-row point_wiring corpus, 137 rows answered
    `circuit_wire_included = No` AND returned "None" for the six spec fields, while 22 answered
    "No" and left the spec BLANK. A blank panel-visible field refuses the whole row, so those 22
    stopped pricing for no substantive reason -- the row had already said there is no such wire.
    The owner's field shape is explicit (`No` / `None` x6 / `0`); this makes it true by construction.

    ⚠️ IT FILLS BLANKS ONLY, AND NEVER OVERWRITES A STATED VALUE. A row answering "No" while also
    naming a real gauge is CONTRADICTING itself, and discarding the gauge would destroy the evidence
    of that. Leaving it costs nothing: the pipeline zeroes the quantity from the same controller, so
    such a row is not charged either way -- but the contradiction stays visible on the panel.

    ⚠️ CONFIG-DRIVEN, NAMING NO CATEGORY (the HV-10 lesson). A definition opts in by declaring
    `absent_when_value` + `absent_dependents`; a config that declares neither yields no rules and
    this function is inert -- which is every category but point_wiring today.
    """
    forced = []
    if not absent_rules:
        return forced
    for controller, (absent_value, dependents) in absent_rules.items():
        cell = row_out.get(controller) or {}
        if cell.get("value") != absent_value:
            continue
        for dep in dependents:
            cur = (row_out.get(dep) or {}).get("value")
            if cur is not None and cur != "":
                continue                      # STATED -- never overwritten, see above
            row_out[dep] = {"value": _NONE_SENTINEL, "confidence": cell.get("confidence")}
            forced.append(dep)
    return forced


def absent_dependent_rules(cfg):
    """{controller_id: (absent_value, [dependent ids])} for a config, or {} when it declares none."""
    out = {}
    for d in (cfg or {}).get("attribute_definitions") or []:
        val, deps = d.get("absent_when_value"), d.get("absent_dependents")
        if val is None or not isinstance(deps, list) or not deps:
            continue
        out[d["id"]] = (val, [x for x in deps if isinstance(x, str) and x])
    return out


# -- THE CONDUCTOR FLOOR (slice: SLICE B v4) --------------------------------------------
#
# ⚠️ THE PROMPT SENTENCE IS GUIDANCE; THIS IS THE ENFORCEMENT -- and here that doctrine is a
# CORRECTION, not a new idea. The standing rule on this project is that the MODEL READS FACTS and
# every substitution, ladder and conversion lives in deterministic code or config. The conductor
# floor is a SUBSTITUTION. It was written as prose inside R9 and should never have been.
#
# THE COST OF HAVING IT IN THE PROMPT, MEASURED TWICE IN TWO DAYS. Every `rules` entry is injected
# into ONE `ESTIMATOR_RULES` block, so a phrase in one rule is visible to every other question the
# payload asks:
#   * rewriting R12's conduit example flipped R13's circuit verdict on two rows (2026-09-03);
#   * extending R9's floor to NAME the circuit wires -- the only way prose could reach them --
#     moved R13's `circuit_wire_included` on BOQ-26-00200 r11 (Yes -> Yes -> No across three runs).
# Arithmetic in a shared prompt block is the cause, not the symptom. Moving it here removes the
# pressure entirely: R9 goes back to teaching how to READ a wire spec, and says nothing about totals.
#
# THE RULE (owner, 2026-09-03), applied to each declared GROUP independently:
#   conductors = core x runs, summed across the wires that EXIST
#   >= 3            -> TAKE WHAT THE DOCUMENT STATES. Nothing is ever reduced. A FLOOR, not a cap.
#   single-core     -> raise THAT WIRE'S RUNS to three. NEVER add a second wire.
#   two single-core -> raise the BIGGER wire's runs.
#   multi-core      -> keep its cores and runs; ADD a second wire, 1 core, SAME thickness.
#
# ⚠️ `3 core, 1 run` IS ALREADY THREE CONDUCTORS AND MUST NOT MOVE. That was the defect in the first
# formulation of this rule, which counted RUNS: on the 31 corpus rows reading `3 core, 1 run` it
# would have bought NINE conductors, and on 5 rows the document states as three-phase it would have
# HALVED the copper.
#
# ⚠️ A WIRE WHOSE THICKNESS IS "None" DOES NOT EXIST AND CONTRIBUTES NOTHING. This is the trap in
# this data: an absent wire still carries the MIRRORED DEFAULT `runs = 1`, so a naive sum reports
# 3 + 1 = 4 for a row that is already three conductors on one wire. Existence is the THICKNESS.
#
# ⚠️ CONFIG-DRIVEN, NAMING NO CATEGORY (the HV-10 lesson). A wire opts in by declaring
# `conductor_floor` on its THICKNESS definition -- the thickness IS the existence marker, so the
# block lives where the fact it depends on lives. A config declaring none yields no groups and this
# function is inert, which is every category but point_wiring today.
#
# ⚠️ IT SITS ON THE ATTRIBUTE DEFINITION, NEVER AT THE CONFIG'S TOP LEVEL. Top-level keys are
# allowlisted by `_KNOWN_CONFIG_KEYS` in `api/boq/rate_master.py`; attribute definitions are
# documented in that same validator as having NO key allowlist. So this ships with no backend change.

# The floor. Named rather than inlined so the three places that read it cannot drift apart.
_CONDUCTOR_FLOOR = 3


def _cf_num(cell, default=None):
    """The numeric value of a row_out cell, or `default`. "None" is the ABSENCE sentinel, not a number."""
    if not isinstance(cell, dict):
        return default
    v = cell.get("value")
    if v is None or v == "" or v == _NONE_SENTINEL:
        return default
    try:
        f = float(v)
    except (TypeError, ValueError):
        return default
    return f


# -- CONDUIT TRADE SIZE (v63, owner 2026-09-10) -------------------------------------------------
#
# A conduit size written in INCHES converts to the TRADE size the catalogue speaks -- NOT to the
# arithmetic millimetre. Measured on the corpus: the same model read the same token `1"` as 25.4 on
# BOQ-26-00198 and as 25 on BOQ-26-00242 (same prompt), and the arithmetic reading is the one that
# buys the wrong rung -- 25.4 overshoots the 25 rung by 0.4 mm so a next-higher ladder buys 32, and
# 50.8 sits above the top rung (50) so a stocked 2" conduit refuses. `x 25.4` in code would make
# that answer deterministic, which is worse than today. So the table is the vocabulary, five entries:
# 3/4 -> 20, 1 -> 25, 1 1/4 -> 32, 1 1/2 -> 40, 2 -> 50 -- and 1 1/2 maps to 40, which the catalogue
# does NOT stock, by design: the ladder then takes it to 50.
#
# THE PROMPT SENTENCE IS GUIDANCE; THIS IS THE ENFORCEMENT -- the same doctrine and the same shape
# as `apply_conductor_floor` above and `correct_four_pole_mcb_picks` below.
#
# CONFINED BY KEY PRESENCE, never by a category name (the HV-10 lesson): the table lives on the
# attribute definition as `inch_trade_mm`, `inch_trade_tables(cfg)` reads it FROM THE CONFIG, and a
# config declaring none yields {} so the corrector is inert for it. That is what keeps the corpus's
# 88 non-conduit inch tokens out (HVAC copper-pipe fractions, brick thickness in earth-pit notes, GI
# strip lengths, glove sizes, `RG 6 in`, `4x4 Inch-PVC Junction Box`): they sit on rows of categories
# whose defs carry no table, so the corrector never reads them.
#
# THE SURFACE IS ONE FORM, measured across every row of the 42 active sheets: a number or a mixed
# fraction followed by a straight double-quote (`3/4"`, `1"`, `1 1/4"`, `1 1/2"`, `2"`). The token
# is read from the ROW'S OWN DESCRIPTION only. A token the table does not carry is recorded and the
# model's value is LEFT ALONE -- the corrector never invents a size, and a metric size (`40 mm`) is
# never touched because it carries no inch mark.
_INCH_TOKEN_RE = re.compile(r'(?<![\w/.])(\d+\s+\d+/\d+|\d+/\d+|\d+(?:\.\d+)?)\s*(?:"|\u201d|\u2033)')


def inch_trade_tables(cfg):
    """{attr_id: {inch_text: trade_mm}} for every attribute definition carrying `inch_trade_mm`, in
    DEFINITION ORDER, or {} -- which makes `_extract_batch`'s corrector inert for the config."""
    out = {}
    for d in (cfg or {}).get("attribute_definitions") or []:
        table = d.get("inch_trade_mm")
        aid = d.get("id")
        if not isinstance(table, dict) or not table or not isinstance(aid, str) or not aid:
            continue
        out[aid] = {re.sub(r"\s+", " ", str(k).strip()): v for k, v in table.items()}
    return out


def inch_trade_size_from_text(text, table):
    """(token, trade_mm) for the FIRST inch token in `text`: `trade_mm` is the table's entry, or None
    when the table does not carry that fraction; (None, None) when the text states no inch size."""
    m = _INCH_TOKEN_RE.search(text or "")
    if not m:
        return None, None
    key = re.sub(r"\s+", " ", m.group(1).strip())
    return m.group(0).strip(), table.get(key)


def apply_inch_trade_size(row_out, row_src, tables):
    """Write the TRADE size for an inch-stated conduit size. PURE apart from mutating the `row_out`
    it is handed; returns one record per attribute examined, the same shape as the correctors above.

    It fires only for a def that carries a table (`tables` is config-derived), only when the row's
    own description states an inch size, and only when the table carries that fraction; every other
    row -- metric, no inch mark, a fraction outside the table -- keeps the model's value untouched.
    """
    changed = []
    if not row_out or not tables or row_src is None:
        return changed
    text = str((row_src or {}).get("description") or "")
    for aid, table in tables.items():
        token, mm = inch_trade_size_from_text(text, table)
        if token is None:
            continue
        prev = (row_out.get(aid) or {}).get("value")
        if mm is None:
            changed.append({"attr": aid, "token": token, "from": prev, "to": prev, "action": "unmapped"})
            continue
        conf = (row_out.get(aid) or {}).get("confidence")
        row_out[aid] = {"value": mm, "confidence": conf if conf is not None else 1.0}
        changed.append({"attr": aid, "token": token, "from": prev, "to": mm, "action": "trade"})
    return changed


def conductor_floor_groups(cfg):
    """{group_name: [(thickness_attr, core_attr, runs_attr), ...]} in DEFINITION ORDER, or {}.

    Definition order is load-bearing twice over: it decides which wire is "wire 1" when a second one
    has to be added, and it keeps the walk deterministic.
    """
    out = {}
    for d in (cfg or {}).get("attribute_definitions") or []:
        spec = d.get("conductor_floor")
        if not isinstance(spec, dict):
            continue
        group = spec.get("group")
        core, runs = spec.get("core_attr"), spec.get("runs_attr")
        if not (isinstance(group, str) and group
                and isinstance(core, str) and core
                and isinstance(runs, str) and runs):
            continue
        out.setdefault(group, []).append((d["id"], core, runs))
    return out


def apply_conductor_floor(row_out, groups):
    """Raise each declared group to `_CONDUCTOR_FLOOR` conductors. PURE apart from mutating the
    `row_out` it is handed; returns one record per group changed, the same shape as the correctors
    above.

    ⚠️ IT ONLY EVER RAISES. There is no branch that lowers a count, which is what makes the
    "nothing is ever reduced" ruling structural rather than a thing to remember.
    """
    changed = []
    if not row_out or not groups:
        return changed

    for group, wires in groups.items():
        present = []          # [(idx, thickness_attr, core_attr, runs_attr, thickness, core, runs)]
        for idx, (t_attr, c_attr, r_attr) in enumerate(wires):
            thickness = _cf_num(row_out.get(t_attr))
            if thickness is None:
                continue      # the wire DOES NOT EXIST -- its runs default is not a conductor
            present.append((idx, t_attr, c_attr, r_attr, thickness,
                            _cf_num(row_out.get(c_attr), 1) or 1,
                            _cf_num(row_out.get(r_attr), 1) or 1))
        if not present:
            continue          # no wire on this axis at all -- never invent one

        total = sum(c * r for (_i, _t, _c, _r, _th, c, r) in present)
        if total >= _CONDUCTOR_FLOOR:
            continue          # THE FLOOR. At or above, the document wins untouched.
        need = _CONDUCTOR_FLOOR - total

        # Prefer raising the RUNS of a SINGLE-CORE wire: its conductors move in steps of one, so it
        # can land exactly on three. The BIGGER one when there is a choice (owner's ruling); ties
        # fall to definition order, which is deterministic.
        singles = [w for w in present if w[5] == 1]
        if singles:
            target = max(singles, key=lambda w: (w[4], -w[0]))
            _i, _t, _c, r_attr, _th, _core, runs = target
            new_runs = runs + need
            row_out[r_attr] = {"value": new_runs,
                               "confidence": (row_out.get(r_attr) or {}).get("confidence")}
            changed.append({"group": group, "action": "runs", "attr": r_attr,
                            "from": runs, "to": new_runs, "conductors_before": total})
            continue

        # Every existing wire is MULTI-CORE, so no run count can land on three (a 2-core wire steps
        # 2, 4, 6...). Add a wire of ONE core at the SAME thickness, carrying exactly the shortfall.
        free = [w for w in wires if w[0] not in {p[1] for p in present}]
        if not free:
            continue          # both slots taken by multi-core wires -- leave it; the row is honest
        t_attr, c_attr, r_attr = free[0]
        donor = present[0]
        conf = (row_out.get(donor[1]) or {}).get("confidence")
        row_out[t_attr] = {"value": donor[4], "confidence": conf}
        row_out[c_attr] = {"value": 1, "confidence": conf}
        row_out[r_attr] = {"value": need, "confidence": conf}
        changed.append({"group": group, "action": "added_wire", "attr": t_attr,
                        "thickness": donor[4], "core": 1, "runs": need,
                        "conductors_before": total})
    return changed


# -- TPN post-match pole correction (slice: TPN POST-MATCH) -----------------------------
#
# THE DEFECT. The decomposition prompt's POLE line tells the model that TPN (and TP+N / TP+NL /
# TP+2N / TP+2NL) means FOUR pole. It is obeyed for the four compound tokens and NOT for the bare
# token "TPN", which the model resolves as the WORDS "Triple Pole and Neutral" -> three pole.
# Measured stable across five observations, and rewording was judged futile.
#
# THE PROMPT SENTENCE IS GUIDANCE; THIS IS THE ENFORCEMENT -- the same doctrine, and the same
# shape, as `scrub_unpaired_slot_defaults` directly above. A second instruction to the same model
# would be another thing to hope for.
#
# THE GUARD IS THE PICK, NOT A PARSE OF THE TEXT'S INTENT. The correction fires only when the
# model's chosen catalog row is itself a THREE-POLE MCB. That is what bounds it: measured on the
# live catalog, `MCB` is the ONLY device carrying both a TP row and an FP row (MCCB is FP-only;
# RCCB and RCBO are DP/FP only; DB shells and Enclosure Boxes carry no `device` at all), so this
# function is STRUCTURALLY unable to alter anything but the 8 TP-MCB rows. It can never touch a
# shell, an enclosure, or a residual-current device, whatever the row text says.
#
# SCOPE (owner ruling, 2026-08-23): POLE ON MCBs ONLY. A larger unchecked class exists and is
# measured -- `component_ref` constrains a slot on kind + item name + family alone, so `device`,
# `amp_a` and `curve` are stored on every catalog row and checked by nothing. The owner ruled
# "later if the team starts noticing higher error rates we will make th elarger fix". Do NOT
# generalise this mechanism to those attributes.
#
# F-30 SLICE A (owner rulings, 2026-09-05) -- THE POLES-PLUS-NEUTRAL LADDER. The TPN-only
# correction above became a two-family LADDER: "for any pole + Neutral, should be matched with
# next higher pole: SPN with DP, TPN with 4p"; "we need to first match with SPN in catalog, if
# that is not there then we match with DP" (same ordering for TPN); "still build it so that if
# we later add SPN in catalog it gets matched first"; for a rating the catalogue does not carry,
# "next rating". The 2026-08-23 "let it be for now" on SPN is REVERSED by these. "POLE ON MCBs
# ONLY" still holds STRUCTURALLY: the ladder enters only from a pick whose `pole` is the
# family's stated / counted / named pole, and MCB is the only device carrying SP or TP rows.
# The prompt is NOT touched -- the model reads SP for an SPN row, correctly (a FACT TO READ);
# counting the neutral is a CALCULATION TO APPLY and lives here (the CLAUDE.md gate).

# The adjacency window, in INTERVENING WORDS, between a four-pole token and the device word.
# DERIVED FROM THE REAL CORPUS, not chosen a priori: the three genuinely mis-routed rows sit at
# gaps 0, 0 and 2; the nearest constructible false positive ("12 Way TPN DB ... with 32A TP MCB
# outgoings") sits at 6. Every value in 2..5 separates them; 3 is the midpoint, leaving one word
# of headroom above the widest real hit and three below the nearest miss.
_FOUR_POLE_ADJACENCY_WORDS = 3

# A word that turns an "MCB" mention into a BOARD NAME rather than a breaker: "TPN MCB DB" is a
# kind of distribution board, and its TPN is the BOARD's phase type, never a breaker's pole. Such
# an MCB is not a device anchor. Without this, a board named that way sits at gap 0 and NO window
# can separate it. Failing this test means NOT firing, which is the safe direction.
_BOARD_WORDS_AFTER_DEVICE = frozenset({"DB", "DBS", "DB'S", "MCBDB", "BOARD", "BOARDS", "DISTRIBUTION"})

_WORD_RE = re.compile(r"[A-Za-z0-9+']+")

# The SPN-family vocabulary -- a CODE-SIDE constant, the `_BOARD_WORDS_AFTER_DEVICE` precedent.
#
# WHY CODE, WHEN THE TPN FAMILY IS READ FROM THE PROMPT: the prompt's POLE line carries NO SPN
# breaker clause, and must not gain one -- the model already reports SP for "SPN MCB", which is
# the right READING (single pole is what is stated; the neutral is COUNTED here, deterministically).
# With nothing in the prompt to read from, a prompt-sourced list would be empty by construction.
# There is therefore ONE vocabulary, this one; the anti-drift pin is INVERTED -- the test asserts
# the prompt carries no `"SPN" ->` clause, so the day one is added the two lists collide loudly.
# Longest-first, like the prompt's TPN order, so "SP+N" can never truncate "SP+NL". Spellings are
# the ones MEASURED in the corpus (SPN 299, SP+N 5, SP&N 3, 1P+N 1 -- 2026-09-05 census) plus
# SP+NL, the mirror of the prompt's TP+NL.
_SPN_FAMILY_TOKENS = ("SP+NL", "SP+N", "SP&N", "SPN", "1P+N")


def spn_family_tokens():
    """The SPN-family spellings, longest first. See `_SPN_FAMILY_TOKENS` for why this is code."""
    return list(_SPN_FAMILY_TOKENS)


def pole_plus_neutral_families():
    """The two poles-plus-neutral families the ladder walks, TPN FIRST (today's behaviour, kept
    byte-identical) then SPN. Each names, as a `poles` LABEL VALUE (CAT-3, owner 2026-11-26 00:53: catalogue values in
    code rules move to generated labels), the pole the model STATES for the family (3 / 1), the pole the ladder COUNTS
    the neutral into (4 / 2), and the pole rung 1 looks for on a catalogue row (3+N / 1+N, dormant: no SKU carries it
    yet). A row's pole is read through `_pole_label` -- `catalogue_labels`' rule over the row's own `pole` value -- so a
    new pole spelling is recognised by the rule, never by a word typed here. `family` and `tokens` are BoQ wording and
    stay (QR-C-1)."""
    lv = catalogue_labels.lv
    return [
        {"family": "TPN", "tokens": four_pole_tokens(),
         "stated_pole": lv("poles", "3"), "counted_pole": lv("poles", "4"), "named_pole": lv("poles", "3+N")},
        {"family": "SPN", "tokens": spn_family_tokens(),
         "stated_pole": lv("poles", "1"), "counted_pole": lv("poles", "2"), "named_pole": lv("poles", "1+N")},
    ]


def _pole_label(attrs):
    """CAT-3: the `poles` label of one catalogue row's attributes (None when the row has no pole or the rule cannot read
    it -- such a row is never a ladder candidate, exactly as an unknown spelling never matched a typed pole)."""
    return catalogue_labels.label_of_value("poles", (attrs or {}).get("pole"))


def four_pole_tokens():
    """The four-pole vocabulary, READ from the shipped POLE line of the decomposition prompt --
    never duplicated here.

    READING IT IS THE POINT. The prompt tells the MODEL which spellings mean four pole; this
    function corrects the model when it disobeys. If the two lists could drift, a token added to
    the prompt would be silently uncorrected here -- precisely the failure this slice exists to
    fix, reintroduced one level down. The prompt line is the single source of truth and is NOT
    edited by this slice.

    Returns the tokens that map to FP, in the prompt's own longest-token-first order.
    """
    line = next(
        (ln for ln in _read_prompt(_DECOMPOSITION_PROMPT_PATH).splitlines()
         if ln.lstrip().startswith("- POLE")),
        None,
    )
    if not line or "In order:" not in line:
        return []
    out, seen = [], set()
    for clause in line.split("In order:", 1)[1].split(";"):
        if "-> FP" not in clause:
            continue
        for tok in re.findall(r'"([^"]+)"', clause.split("->")[0]):
            if tok not in seen:
                seen.add(tok)
                out.append(tok)
    return out


def _four_pole_re(tokens):
    """One alternation over the vocabulary. Whitespace in a token is elastic ("Four Pole" also
    matches "Four  Pole") and "+" tolerates spaces around it ("TP+N" also matches "TP + N"),
    because BoQ text spaces these inconsistently. The prompt's longest-token-first order is
    preserved, so "TP+2NL" can never be truncated to "TP+2N"."""
    if not tokens:
        return None
    parts = []
    for t in tokens:
        body = re.escape(t).replace(r"\+", r"\s*\+\s*").replace(r"\ ", r"\s+")
        parts.append("(?:%s)" % body)
    return re.compile("|".join(parts), re.I)


def _four_pole_near_device(fragment, four_pole_re, device, window):
    """True when `fragment` carries a four-pole token within `window` INTERVENING WORDS of a
    standalone `device` word that is not part of a board name.

    Tested PER FRAGMENT and never across a join: a row's description and each of its note lines
    are separate texts, and concatenating them would manufacture an adjacency the sheet never
    wrote (a description ending "...12 Way TPN DB" beside a note beginning "MCB 32A TP..." would
    read as "TPN DB MCB", gap 1)."""
    if four_pole_re is None or not fragment:
        return False
    words = [(m.group(0), m.start(), m.end()) for m in _WORD_RE.finditer(fragment)]
    anchors = []
    for i, (w, _s, _e) in enumerate(words):
        if w.upper() != device:
            continue
        nxt = words[i + 1][0].upper() if i + 1 < len(words) else ""
        if nxt in _BOARD_WORDS_AFTER_DEVICE:
            continue  # "MCB DB" names a board, not a breaker
        anchors.append(i)
    if not anchors:
        return False
    for m in four_pole_re.finditer(fragment):
        span = [i for i, (_w, ws, we) in enumerate(words) if ws < m.end() and we > m.start()]
        if not span:
            continue
        lo, hi = min(span), max(span)
        for d in anchors:
            if lo <= d <= hi:
                continue  # the device word lies inside the token itself
            gap = (d - hi - 1) if d > hi else (lo - d - 1)
            if gap <= window:
                return True
    return False


_AMP_WORD_RE = re.compile(r"^(\d+(?:\.\d+)?)(?:A|AMP|AMPS)?$", re.I)


def _family_token_amps(fragment, family_re, device, window):
    """The amps STATED BESIDE a family token in `fragment` -- the numbers within `window` words
    BEFORE a token that itself sits within `window` words of a standalone device word ("40 amp
    SPN MCB" -> {40}; "6No.s.10/16A SPN MCB" -> {10, 16}; "TPN MCB with weather proof" -> {}).

    FOUND ON THE LIVE CERT (2026-09-05): the adjacency test alone is ROW-WIDE, so on a row that
    reads '6 Nos of 16 amp SP MCB's ... controlled by 1 No. 40 amp SPN MCB' EVERY SP pick was
    laddered -- the single-pole outgoings became two-pole with an amp-moved-up note. The ruling
    is 'a breaker whose OWN row text names IT', so the token is anchored to the amp stated beside
    it; picks whose amp is not named stay where the model put them. Same per-fragment surface and
    the same anchor/window rules as `_four_pole_near_device`, which is left byte-identical."""
    if family_re is None or not fragment:
        return set()
    words = [(m.group(0), m.start(), m.end()) for m in _WORD_RE.finditer(fragment)]
    anchors = []
    for i, (w, _s, _e) in enumerate(words):
        if w.upper() != device:
            continue
        nxt = words[i + 1][0].upper() if i + 1 < len(words) else ""
        if nxt in _BOARD_WORDS_AFTER_DEVICE:
            continue
        anchors.append(i)
    amps = set()
    if not anchors:
        return amps
    for m in family_re.finditer(fragment):
        span = [i for i, (_w, ws, we) in enumerate(words) if ws < m.end() and we > m.start()]
        if not span:
            continue
        lo, hi = min(span), max(span)
        near = any(not (lo <= d <= hi) and ((d - hi - 1) if d > hi else (lo - d - 1)) <= window for d in anchors)
        if not near:
            continue
        for j in range(max(0, lo - window), lo):
            am = _AMP_WORD_RE.match(words[j][0])
            if am:
                amps.add(float(am.group(1)))
    return amps


def row_own_text_fragments(row):
    """The row's OWN text, as SEPARATE fragments: its description, then each note line (own,
    attached, appended).

    THE ANCESTOR CHAIN IS DELIBERATELY EXCLUDED. An ancestor of a DB row is its board header, and
    a board header is exactly where "TPN" means the BOARD's phase type rather than a breaker's
    pole. Reading it here would turn the one context that must not fire into the one most likely
    to. All three measured mis-routed rows carry their four-pole token in the row's OWN text."""
    frags = []
    desc = row.get("description")
    if desc:
        frags.append(str(desc))
    frags.extend(_as_list(row.get("own_notes_raw")))
    frags.extend(_as_list(_attached_of(row)))
    frags.extend(_as_labelled_map(row.get("append_notes_raw")).values())
    return [f for f in frags if f]


def _same_device_and_curve(attrs, pole_catalog):
    """The catalogue rows a pick may be re-selected among: same device, same curve, a readable
    amp. The curve is NEVER changed by any rung, so it is fixed here, once."""
    return [(name, a) for name, a in pole_catalog.items()
            if a.get("device") == attrs.get("device") and a.get("curve") == attrs.get("curve")
            and isinstance(a.get("amp_a"), (int, float)) and not isinstance(a.get("amp_a"), bool)]


def _rung1_rows(attrs, fam, pole_catalog):
    """RUNG 1 candidates: rows whose STRUCTURED `pole` is literally the family's named pole
    (SPN / TPN) at the same device, EXACT amp and same curve. Never the item NAME."""
    return [name for name, a in _same_device_and_curve(attrs, pole_catalog)
            if _pole_label(a) == fam["named_pole"] and a.get("amp_a") == attrs.get("amp_a")]


def _ladder_target(attrs, fam, pole_catalog):
    """Resolve ONE pick through the three rungs. Returns (target_name, record_extras) where
    target_name is None for a blank, or ("__ambiguous__", extras) when the catalogue offers more
    than one row at the chosen rung and picking one would be a guess.

    RUNG 1 -- a row whose STRUCTURED `pole` is literally the family's named pole (SPN / TPN), same
    device, EXACT amp, same curve. Never the item NAME: 54 live rows are named SPN/TPN/VTPN and
    every one is a DB shell with no `pole` key.
    RUNG 2 -- the counted pole (DP / FP), same device, same curve, the exact amp else the NEXT amp
    UP. Never down. The curve is never changed.
    RUNG 3 -- nothing at or above the amp on that curve: BLANK (None), so the row does not price
    and a human decides. This REPLACES the 2026-08-23 "swap, never blank" for the no-sibling case,
    per the owner's "next rating" ruling (2026-09-05).
    """
    device, amp, curve = attrs.get("device"), attrs.get("amp_a"), attrs.get("curve")
    if not isinstance(amp, (int, float)) or isinstance(amp, bool):
        return "__unreadable__", {}
    same = _same_device_and_curve(attrs, pole_catalog)
    rung1 = _rung1_rows(attrs, fam, pole_catalog)
    if len(rung1) == 1:
        return rung1[0], {"rung": 1}
    if len(rung1) > 1:
        return "__ambiguous__", {"reason": "ambiguous_named_pole", "candidates": len(rung1), "rung": 1}
    above = [(a.get("amp_a"), name) for name, a in same
             if _pole_label(a) == fam["counted_pole"] and a.get("amp_a") >= amp]
    if not above:
        return None, {"reason": "no_rating_at_or_above", "rung": 3}
    best = min(x for x, _n in above)
    at = [name for x, name in above if x == best]
    if len(at) != 1:
        return "__ambiguous__", {"reason": "ambiguous_counted_pole", "candidates": len(at), "rung": 2}
    extras = {} if best == amp else {"amp_moved_up": {"from": float(amp), "to": float(best)}}
    return at[0], extras


def apply_pole_plus_neutral_ladder(row_out, row, pole_catalog, tokens=None):
    """Re-select a breaker pick through the poles-plus-neutral LADDER when the row's OWN text
    names it as SPN-family or TPN-family (see `pole_plus_neutral_families`).

    PURE apart from mutating the `row_out` it is handed (the same dict `_extract_batch` is
    assembling) -- the `scrub_unpaired_slot_defaults` shape. Returns a list of records for the
    caller to log: a plain {attr, from, to} for a rung-2 exact swap (BYTE-IDENTICAL to the TPN
    correction this grew from), plus `rung: 1` for a named-pole hit, `amp_moved_up: {from, to}`
    when rung 2 went up a rating, and {to: None, reason, rung: 3} for a blank.

    `pole_catalog` is {item_name: attributes} for the composite's breaker kind, supplied by the
    caller (the `values_from_catalog` shape) so this stays free of DB access and of any category
    id. `tokens` overrides the TPN family's vocabulary (test seam), never the SPN family's.

    THE GUARD IS THE PICK, NOT A PARSE OF THE TEXT'S INTENT: the ladder enters only from a pick
    whose `pole` is the family's stated, counted or named pole, and only when a family token sits
    within `_FOUR_POLE_ADJACENCY_WORDS` of a device word that is not part of a board name, in the
    row's OWN text. MCB is the only device carrying SP or TP rows, so the ladder is structurally
    unable to alter a shell, an enclosure or a residual-current device.

    The pick is left EXACTLY ALONE (and the reason recorded) only when the catalogue is AMBIGUOUS
    at the chosen rung -- picking one of two rows would be a guess.
    """
    changed = []
    if not row_out or not pole_catalog:
        return changed
    families = []
    for fam in pole_plus_neutral_families():
        toks = tokens if (tokens is not None and fam["family"] == "TPN") else fam["tokens"]
        rx = _four_pole_re(toks)
        if rx is not None:
            families.append((fam, rx))
    if not families:
        return changed
    fragments = None
    for fam, rx in families:
        # PASS 1 -- the candidates: every pick this family may ladder, in attribute order.
        cands = []
        for aid in sorted(row_out):
            cell = row_out.get(aid) or {}
            picked = cell.get("value")
            if not isinstance(picked, str):
                continue
            attrs = pole_catalog.get(picked)
            if not attrs:
                continue
            device, pole = attrs.get("device"), attrs.get("pole")
            if not device or not pole:
                continue  # a shell or an enclosure is not a breaker
            # ENTRY -- from the family's STATED pole (TP / SP), the full ladder; from its COUNTED
            # pole (FP / DP) ONLY when a rung-1 row exists for the pick (the owner's "if we later
            # add SPN in catalog it gets matched first"), else silence -- MEASURED: 46 stored rows
            # read '40A FP 30mA, RCBO' / '25A, 4P RCCB' beside an already-FP residual-current
            # pick, and today's code emits nothing for them; entering rung 2 there would find the
            # three mA variants ambiguous and stamp a marker on rows that never had one. From the
            # NAMED pole (a rung-1 row already picked) never: that is the idempotent case.
            if _pole_label(attrs) == fam["stated_pole"]:
                pass
            elif _pole_label(attrs) == fam["counted_pole"]:
                if not _rung1_rows(attrs, fam, pole_catalog):
                    continue
            else:
                continue
            if fragments is None:
                fragments = row_own_text_fragments(row)
            dev = str(device).upper()
            if not any(_four_pole_near_device(f, rx, dev, _FOUR_POLE_ADJACENCY_WORDS) for f in fragments):
                continue
            cands.append((aid, cell, picked, attrs, dev))
        if not cands:
            continue
        # PASS 2 -- THE AMP ANCHOR (live-cert finding, 2026-09-05). The adjacency test is row-wide:
        # a row reading '16 amp SP MCB's ... 40 amp SPN MCB' passes it for BOTH SP picks. Anchor the
        # family token to the amps stated beside it: when at least one candidate's amp is named
        # there, ONLY the named candidates are laddered. When nothing is named ("TPN MCB with
        # weather proof enclosure") or nothing matches ("45A TPN MCB" fitted to 63 A), the row-wide
        # rule stands -- today's behaviour, byte-identical, and what keeps TPN a no-op.
        named = {}
        for _aid, _cell, _picked, _attrs, dev in cands:
            if dev not in named:
                named[dev] = set()
                for f in fragments:
                    named[dev] |= _family_token_amps(f, rx, dev, _FOUR_POLE_ADJACENCY_WORDS)
        # THE NAMED BREAKER MAY ALREADY BE ACCOUNTED FOR by a pick this pass did not admit -- the
        # model can pick a rung-1 row (pole SPN / TPN) or the counted pole itself for the incomer,
        # and neither is a candidate. Found on the live cert (C4): with an SPN row in the catalogue
        # the model chose it directly, the outgoings came back as 32A SP, and the fallback laddered
        # them. So the anchor is judged over EVERY breaker pick in the family's poles, not only the
        # candidates: when any such pick carries a named amp, ONLY named candidates move (possibly
        # none); the row-wide fallback is kept for the case where NO pick carries a named amp
        # ("45A TPN MCB" fitted to 63 A -- the one TP pick still ladders, as today).
        family_poles = (fam["stated_pole"], fam["counted_pole"], fam["named_pole"])
        named_hit = False
        for _aid in row_out:
            _v = (row_out.get(_aid) or {}).get("value")
            _a = pole_catalog.get(_v) if isinstance(_v, str) else None
            if _a and _pole_label(_a) in family_poles and _a.get("device")                     and _a.get("amp_a") in named.get(str(_a.get("device")).upper(), set()):
                named_hit = True
                break
        if named_hit:
            cands = [c for c in cands if c[3].get("amp_a") in named.get(c[4], set())]
        for aid, cell, picked, attrs, _dev in cands:
            target, extras = _ladder_target(attrs, fam, pole_catalog)
            if target == "__unreadable__":
                continue
            if target == "__ambiguous__":
                changed.append(dict({"attr": aid, "from": picked, "to": None}, **extras))
                continue
            if target == picked:
                continue  # already resolved (idempotent) -- no record
            cell["value"] = target
            changed.append(dict({"attr": aid, "from": picked, "to": target}, **extras))
    return changed


# The call-site and test name since the TPN slice (2026-08-23). It IS the ladder -- one
# implementation, not two; the name is kept so the 30 existing pins keep reading naturally.
correct_four_pole_mcb_picks = apply_pole_plus_neutral_ladder


def stamp_pole_ladder(row_out, records):
    """Write the ladder's `pole_ladder` marker onto the RESULT cell of each record's attribute --
    the dict the run STORES and the panel READS (the same dict `defaulted` rides on).

    FOUND ON THE LIVE CERT (C3, 2026-09-05): the marker was first written to `row_map`, which is
    the CAPTURE-log map (`cap_map[rid] = row_map`, observation only, never stored), so the panel
    never saw it and the rating-up sentence could not render. Stamped ONLY when the record carries
    more than a plain same-amp swap -- a rung-1 hit, an `amp_moved_up`, or a blank's reason -- so
    a plain TPN swap's stored cell stays byte-identical to before this slice."""
    for rec in records or []:
        aid = rec.get("attr")
        cell = row_out.get(aid) if aid else None
        if not isinstance(cell, dict):
            continue
        extras = {k: v for k, v in rec.items() if k not in ("attr", "from", "to")}
        if extras:
            cell["pole_ladder"] = dict(extras, to=rec.get("to"))


def batch_prompt_content(prompt_text, attr_defs, payload_items, synonyms=None, defaults=None, none_guidance=None,
                         slot_spec=None, resolution_rules=None, rules=None, items_spec=None):
    """SLICE 3: the model-facing CONTENT of one extraction batch, assembled from the group context and
    the rows' payload -- moved out of `_extract_batch` VERBATIM (the sections, their order and their
    wording are untouched) so the assembled prompt can be compared byte-for-byte without a client:
    the L4 proof asserts an aliased HVAC row's prompt equals the Electrical row's. `_extract_batch`
    calls this and sends the string unchanged."""
    content = (
        prompt_text
        + "\n\nATTRIBUTE_DEFINITIONS:\n"
        + json.dumps(attr_defs, ensure_ascii=False)
        # EA-7: how to read the labelled row context. Unconditional -- the shape always carries
        # labels now, so the explanation must always be present.
        + _ROW_CONTEXT_SHAPE_GUIDANCE
    )
    # EA-4d: the composite-decomposition mode passes a SLOT_SPEC (shell / repeatable / fixed, each with
    # its catalog) + RESOLUTION_RULES (curve/amp/partial). Absent (item_identity / attribute modes) ->
    # byte-identical to before. The model returns the filled slots under a "slots" key (parsed below).
    if slot_spec:
        content += "\n\nSLOT_SPEC:\n" + json.dumps(slot_spec, ensure_ascii=False)
    if resolution_rules:
        content += "\n\nRESOLUTION_RULES:\n" + json.dumps(resolution_rules, ensure_ascii=False)
    # SLICE 4: the item-list mode passes an ITEMS_SPEC (the per-item schema); every other mode passes
    # None and its content is byte-identical (pinned for four Electrical categories).
    if items_spec:
        content += "\n\nITEMS_SPEC:\n" + json.dumps(items_spec, ensure_ascii=False)
        # SLICE 12e-4b (owner D-2): only a spec that carries delegated sections gets the paragraph that
        # explains the second kind, directly after the block it describes.
        if items_spec.get("sections"):
            content += SECTION_ITEMS_GUIDANCE
    # EA-4 ext-a: owner-authored estimator rules, injected for EVERY category (never composite-gated).
    # The guidance text is authored by the estimator and passed through VERBATIM -- do not reword it
    # here. Absent => this block is skipped and the payload is byte-identical to pre-ext-a.
    if rules:
        content += (
            "\n\nESTIMATOR_RULES: apply these domain rules when choosing catalog items and attribute "
            "values for these rows. They override your default reading of the row text where they "
            "conflict.\n"
            + json.dumps(rules, ensure_ascii=False)
        )
    if synonyms:
        content += (
            "\n\nSYNONYMS: where a row states a variant key, extract the mapped canonical value "
            "(these are price-interchangeable per business rule).\n"
            + json.dumps(synonyms, ensure_ascii=False)
        )
    if defaults:
        content += (
            "\n\nDEFAULTS: where an attribute below has a default and the row text gives NO positive "
            "identification, return the default with moderate confidence AND set that attribute's "
            "\"defaulted\": true. For an attribute whose default is an object with text_overrides: when "
            "the row text contains the given word, that override value IS the positive identification "
            "(return it normally, defaulted false).\n"
            + json.dumps(defaults, ensure_ascii=False)
        )
        # SLICE 5 (B2 / R-B). A default carrying `requires_named` belongs to a COMPONENT SLOT: it is
        # the quantity of the item named in the attribute it points at. Returning a quantity for a
        # slot the row positively does NOT carry is not a default, it is a phantom component -- 84 of
        # them across the live corpus, every one the value 1. The scrub below enforces this
        # server-side; this sentence is what stops the model producing them in the first place.
        if any(isinstance(v, dict) and v.get("requires_named") for v in defaults.values()):
            content += (
                "\n\nSLOT-PAIRED DEFAULTS: where an attribute above carries \"requires_named\", it is "
                "the QUANTITY of the component named by that other attribute. Withhold its default in "
                "EXACTLY ONE CASE: when that named attribute is \"None\" -- the row carries no such "
                "component -- return null for the quantity, never the default and never 0, because "
                "there is nothing to count. In EVERY other case return the default as usual, "
                "INCLUDING when the named attribute is blank because you could not read it: blank "
                "means the component may well be there and something downstream will work it out, so "
                "the quantity is still wanted. Note that withholding a quantity is simply the "
                "arithmetic consequence of \"None\", not a penalty for choosing it: \"None\" remains "
                "the expected, correct answer for any component the row does not carry, and must "
                "never be downgraded to blank in order to keep a quantity alive. Blank means only "
                "one thing -- that you could not tell.\n"
            )
    # EA-4a-r: an allow_none attribute may be POSITIVELY ABSENT. "None" is a distinct answer from
    # null/blank: None = the row's enumerated bill names no such component; null = too vague to tell.
    none_defs = [d["id"] for d in attr_defs if d.get("allow_none")]
    if none_defs:
        # none_guidance may be a CUSTOM string (used verbatim) or a truthy FLAG (e.g. True -> use the
        # default wording); anything not a non-empty string falls back to the default line.
        guidance = none_guidance if isinstance(none_guidance, str) and none_guidance.strip() else (
            'return "None" when the row\'s enumerated bill names NO such component (positive absence -- a '
            "real light point may have a switch and plate but no socket, or a single wire and no second wire); "
            "return null/blank ONLY when the row is too vague to tell."
        )
        content += (
            '\n\nOPTIONAL COMPONENTS (may be "None"): ' + guidance + "\n"
            + json.dumps(none_defs, ensure_ascii=False)
        )
    content += "\n\nROWS:\n" + json.dumps(payload_items, ensure_ascii=False)
    return content


def _extract_batch(client, model, prompt_text, attr_defs, rows_batch, synonyms=None, defaults=None, none_guidance=None, slot_spec=None, resolution_rules=None, rules=None, pole_catalog=None, code_attrs=None, absent_rules=None, conductor_groups=None, paired_fill=None, module_count_attrs=None, inch_trade=None, items_spec=None, *, capture_ctx=None):
    """One extraction batch call with retry/backoff. Returns {excel_row: {attr_id: {value,
    confidence[, defaulted]}}} for the batch's OWN rows only. Ports ai_voter._ai_batch mechanics
    (<=20 rows, 3 attempts, sleep 2*attempt).

    EA-DIFF: when `synonyms` ({attr_id: {variant: canonical}}) is configured for the category, a
    SYNONYMS section + one guidance line are appended (the .md prompt ASSETS stay untouched -- the
    guidance lives in this wrapper). _coerce_value ALSO maps variant->canonical (defence in depth).

    EA-4a: when `defaults` (cfg.extraction_defaults: {attr_id: default | {default, text_overrides}})
    is configured, a DEFAULTS section + one guidance line are appended -- where the row text gives NO
    positive identification of a default-carrying attribute the model returns the default with moderate
    confidence and `defaulted: true`; a text_override word in the row text IS a positive identification
    of that override value. That per-attribute `defaulted` flag is carried into the result (coercion
    keeps the value; this wrapper keeps the flag). Absent synonyms AND defaults -> byte-identical."""
    payload_items = [_ai_item(r) for r in rows_batch]
    content = batch_prompt_content(prompt_text, attr_defs, payload_items, synonyms=synonyms, defaults=defaults,
                                   none_guidance=none_guidance, slot_spec=slot_spec,
                                   resolution_rules=resolution_rules, rules=rules, items_spec=items_spec)
    batch_ids = {r["excel_row"] for r in rows_batch}
    # TPN POST-MATCH: the SOURCE row behind each id, so a post-match correction can read the row's
    # own text. `payload_items` above is the model-facing projection; this is the row itself.
    rows_by_id = {r["excel_row"]: r for r in rows_batch}
    defs_by_id = {d["id"]: d for d in attr_defs}
    last = None
    for attempt in range(1, _RETRIES + 1):
        # `text` is per-attempt and is overwritten on a retry, so it is initialised here: the
        # failed-attempt capture below needs whatever this attempt managed to produce, and a
        # capture placed only after a SUCCESSFUL join would record nothing about the attempts that
        # failed -- which are usually the interesting ones.
        text = None
        try:
            resp = client.messages.create(
                model=model,
                max_tokens=_AI_MAX_TOKENS,
                messages=[{"role": "user", "content": content}],
                timeout=_AI_TIMEOUT,
            )
            # SR-2 (1): diagnose a ceiling cut HERE, BEFORE the text is parsed, so it can never
            # degrade into the generic truncated-JSON ValueError below. Deliberately NARROW: only
            # `max_tokens` is special-cased, so every other stop_reason -- a refusal, an empty
            # reply, anything unforeseen -- keeps its pre-SR-2 behaviour byte-identical and still
            # falls through to the parse and the existing retry classification.
            if getattr(resp, "stop_reason", None) == "max_tokens":
                # CAPTURE (ceiling cut). This path RAISES BEFORE any text exists, so without a
                # record here a cut batch is indistinguishable from a batch that never ran.
                _capture_write(dict(
                    _capture_common(capture_ctx, rows_batch, "ceiling_cut"),
                    model=model, attempt=attempt, prompt=content,
                    stop_reason="max_tokens", usage=_usage_of(resp),
                    max_tokens=_AI_MAX_TOKENS, batch_size=len(rows_batch),
                ))
                _store_observe(capture_ctx, rows_batch, "ceiling_cut", model=model, attempt=attempt, content=content,
                               payload_items=payload_items, stop_reason="max_tokens", usage=_usage_of(resp))
                raise ReplyCeilingExceeded(len(rows_batch), _AI_MAX_TOKENS)
            text = "".join(getattr(b, "text", "") for b in resp.content)
            out = {}
            # ── capture accumulators. OBSERVATION ONLY: `out` below is built exactly as before,
            # and nothing in this bookkeeping feeds back into it. ──
            cap_map = {}
            drops = {
                "ids_not_in_batch": [],
                "unknown_container_rows": [],
                "attributes_absent": {},
                "coercion_failures": {},
                "confidence_unparseable": {},
                "surplus_attributes": {},
                "defaulted_lost_to_coercion": {},
                # SLICE 5 (B2): {excel_row: [qty_attr, ...]} -- quantities removed because their
                # paired item slot came back "None". Observation only, like every sibling here.
                "slot_paired_defaults_scrubbed": {},
                # PAIRED-QUANTITY FILL (2026-09-07): {excel_row: [qty_attr, ...]} -- quantities the
                # code filled with their declared default because the item is present (or, plate
                # only, will be bought). Observation only, like every sibling here.
                "paired_slot_defaults_filled": {},
                # F-25 SLICE 2: {excel_row: [{attr, raw, parsed}, ...]} -- a stated box module count
                # the model wrote AS WRITTEN, and the count code read from it (the higher of a range;
                # None when the token carries no count). Observation only, like every sibling here.
                "module_count_parsed": {},
                # PW-CIRCUIT-STRETCH: {excel_row: [attr, ...]} -- spec fields filled with the "None"
                # sentinel because their controller declared the component absent. Observation
                # only, like every sibling here.
                "absent_dependents_filled": {},
                # TPN POST-MATCH: {excel_row: [{attr, from, to}, ...]} -- three-pole MCB picks
                # re-selected as their four-pole sibling, and the ones left alone for want of a
                # unique sibling. Observation only, like every sibling here.
                "four_pole_mcb_corrections": {},
                # CONDUIT TRADE SIZE (v63): {excel_row: [{attr, token, from, to, action}, ...]} -- an inch
                # size the row states, rewritten to its trade size (or left alone when the table has no
                # such fraction). Observation only, like every sibling here.
                "inch_trade_applied": {},
                # ⚠️ CONDUCTOR FLOOR: {excel_row: [{attr, action}, ...]}. THIS KEY WAS MISSING AND
                # THE OMISSION WAS A CRASH, not a lost observation -- its write site uses
                # `.setdefault(...)`, which READS the key first, so the moment
                # `apply_conductor_floor` recorded anything the whole batch died with
                # `KeyError('conductor_floor_applied')`. Shipped with the conductor-floor work
                # (2026-09-03); it took out every point_wiring batch where the floor actually
                # applied. `BOQ-26-00016` `Bill 18-_W&C` could not be priced at all because of it.
                # ⚠️ AND IT LIED ABOUT ITS CAUSE: the except-clause below treats any exception as a
                # failed AI attempt, so the user was told "An AI request kept failing after 3
                # attempts" -- see the halt message at the end of this function.
                # `test_drops_keys_are_all_initialised` now fails for ANY key written here but
                # missing from this literal, so the next one cannot repeat it.
                "conductor_floor_applied": {},
                # SLICE 4 (item_list mode): the list parse's observations -- see `parse_item_list`.
                # Every key is initialised here (the drops-keys pin), and every one stays empty for
                # every non-list batch.
                "items_rows_without_list": [],
                "items_empty_rows": [],
                "items_not_objects": {},
                "items_family_unrecognised": {},
                "items_coerce_failed": {},
                # SLICE 12e-4b (owner D-2, decision 6): {excel_row: [{item, raw}]} -- a reply element whose
                # "section" marker names no section the config declares; the element is kept as a main item.
                "items_unknown_section": {},
                # SLICE 4 CHECKS (owner 2026-09-23): {excel_row: [{item, attr, raw}]} dropped by the text check;
                # the second opinion's per-row verdicts, its failures, and its SEPARATE token usage.
                "items_not_in_row_text": {},
                "second_opinion_verdicts": {},
                "second_opinion_failed": [],
                "second_opinion_usage": {"calls": 0, "input": 0, "output": 0},
                # SLICE 12e-5b2 (owner R3, "ok"): [{raw}] -- a reply element with NO usable row id (absent, null,
                # not a whole number, or not an object). It is dropped BY NAME and the rest of the batch is kept;
                # before this, `int(el["id"])` raised KeyError('id') and the whole batch was retried as transient.
                # An id that IS a number but was not sent stays in `ids_not_in_batch`, as it always has.
                "items_no_id": [],
            }
            # ELR-3a (owner R-R1 Q3): the per-point length the n x 5 read-back multiplies by, read from the live
            # Pricing Input ONCE per batch and only when a row could use it (`_n5_unread` until then)
            _n5_per_point = _n5_unread = object()
            for el in _extract_json_array(text):
                rid = _reply_row_id(el)
                if rid is None:
                    drops["items_no_id"].append({"raw": json.dumps(el, default=str)[:300]})
                    continue
                if rid not in batch_ids:
                    drops["ids_not_in_batch"].append(rid)
                    continue  # ignore any id the model echoed that is not in THIS batch
                # SLICE 4: an item-list batch reads `items`, never `attributes` / `slots`. The row's
                # own attribute loop below then runs over an EMPTY defs map (the list mode asks no
                # row-level question), so row_out carries the parsed items under ITEMS_KEY and nothing
                # else; `_row_result` lifts them onto the result row.
                if items_spec:
                    row_items = parse_item_list(el, items_spec, drops, rid)
                    payload_item = next((p for p in payload_items if p.get("id") == rid), None) or _ai_item(rows_by_id[rid])
                    # CHECK 1 (code): an as-stated string must be in THIS row's own payload
                    flags = apply_row_text_check(row_items, payload_item, items_spec, drops, rid)
                    # CHECK 2 (one extra call per row, config-switched): a second opinion that only flags
                    if items_spec.get("second_opinion"):
                        flags += second_opinion_review(client, model, _read_review_prompt(), payload_item, row_items, drops, rid, items_spec)
                    out[rid] = {ITEMS_KEY: row_items, ITEM_FLAGS_KEY: flags}
                    continue
                # EA-4d: the composite-decomposition prompt returns the filled slots under "slots"; the
                # identity/attribute prompts use "attributes". Accept EITHER -- the per-attr shape
                # ({value, confidence}) and the downstream coercion are identical for both.
                attrs = el.get("attributes")
                if attrs is None:
                    attrs = el.get("slots")
                if attrs is None:
                    # Neither key: EVERY attribute of this row goes blank, silently. Record what the
                    # model actually sent so a renamed container is diagnosable.
                    drops["unknown_container_rows"].append(
                        {"excel_row": rid, "keys_returned": sorted(str(k) for k in el.keys())})
                attrs = attrs or {}
                row_out = {}
                row_map = {}
                absent, coerce_fail, conf_bad, defaulted_lost = [], {}, [], []
                for aid, defn in defs_by_id.items():
                    cell = attrs.get(aid) or {}
                    if aid not in attrs:
                        absent.append(aid)
                    raw = cell.get("value")
                    # F-25 SLICE 2 -- THE STATED BOX COUNT, picked by CODE before coercion. The model
                    # writes the token as written ("9/8M", "1 or 2 Module", "3 Module"); a `number`
                    # coercion would drop every one of those. `module_count_from_text` reads the
                    # higher count (dimensions struck out first) and THAT is what coercion sees.
                    # The raw token is kept in the capture beside the count. Inert for every config
                    # whose ladders declare no `on_zero_from` (the set is config-derived).
                    model_raw = raw
                    parsed_count = None
                    if module_count_attrs and aid in module_count_attrs and raw is not None:
                        parsed_count = module_count_from_text(raw)
                        drops["module_count_parsed"].setdefault(str(rid), []).append(
                            {"attr": aid, "raw": raw, "parsed": parsed_count})
                        raw = parsed_count
                    value, reason = _coerce_value_ex(defn, raw, (synonyms or {}).get(aid))
                    conf_raw = cell.get("confidence")
                    try:
                        conf = float(conf_raw)
                    except (TypeError, ValueError):
                        conf = 0.0
                        # An ABSENT confidence also lands here; only flag a value the model
                        # actually sent that could not be read (absence is covered by `absent`).
                        if conf_raw is not None:
                            conf_bad.append(aid)
                    row_out[aid] = {"value": value, "confidence": max(0.0, min(1.0, conf))}
                    # EA-4a: keep the model's per-attribute `defaulted` flag (only when the value
                    # survived coercion -- a defaulted value is one of the allowed values, so this
                    # simply marks WHY it is present). Absent/false -> flag omitted (byte-compat).
                    claimed_default = bool(cell.get("defaulted"))
                    if defaults and value is not None and claimed_default:
                        row_out[aid]["defaulted"] = True
                    if raw is not None and value is None:
                        coerce_fail[aid] = reason
                        # ⚠️ The flag rides on the value surviving, so a DEFAULTED value that fails
                        # coercion loses the value AND the evidence it was ever a default. That is
                        # the one case where the stored row cannot be told apart from a row the
                        # model never answered -- so it gets its own drop class.
                        if claimed_default:
                            defaulted_lost.append(aid)
                    row_map[aid] = {
                        "raw": model_raw,  # the model's token, never the parsed count (F-25 slice 2)
                        "coerced": value,
                        "reason": reason,
                        "confidence_raw": conf_raw,
                        "confidence": row_out[aid]["confidence"],
                        "defaulted_claimed": claimed_default,
                        "defaulted_kept": bool(row_out[aid].get("defaulted")),
                    }
                    if model_raw is not None and raw is not model_raw:
                        row_map[aid]["module_count_parsed"] = parsed_count
                # SLICE 5 (B2 / R-B) -- THE SLOT-PAIRED DEFAULT SCRUB, server-side.
                #
                # ⚠️ THE PROMPT SENTENCE ABOVE IS NOT THE ENFORCEMENT, THIS IS. The phantom quantities
                # this removes were themselves produced by a model following default guidance, so a
                # second instruction to the same model is guidance, not a guarantee.
                #
                # ⚠️ IT KEYS ON THE "None" SENTINEL, NOT ON "not named", AND THE DIFFERENCE IS
                # LOAD-BEARING. "None" is POSITIVE ABSENCE (the row carries no such component); BLANK
                # is "unknown, the pipeline will work it out". Scrubbing on blankness too would clear
                # `plate_qty` on every row whose plate the LADDER computes -- 94 of 122 live rows --
                # and a null qty makes `component_ref` refuse the WHOLE pipeline, so those rows would
                # stop pricing entirely. Absent slot => no component => no quantity; unknown slot =>
                # leave the default alone.
                #
                # It drops the value whatever its provenance, not only a `defaulted: true` one: a
                # quantity for a component the row says is not there is meaningless however it arose,
                # and this is the same statement `disables_when_none` already makes on the panel.
                for _aid in scrub_unpaired_slot_defaults(row_out, defaults):
                    drops["slot_paired_defaults_scrubbed"].setdefault(str(rid), []).append(_aid)
                    if _aid in row_map:
                        row_map[_aid]["scrubbed_unpaired"] = True

                # PAIRED-QUANTITY FILL (owner rulings 2026-09-07) -- the scrub's mirror: a quantity
                # that came back BLANK beside a PRESENT item (or, plate only, beside a plate the row
                # will buy) is filled with its declared default and marked `defaulted`, so the row
                # prices without a pricer typing the 1. Placed AFTER the scrub deliberately: the
                # scrub first settles every "None" slot to "no quantity", so the occupancy test
                # below never counts a quantity the scrub is about to remove; the two are
                # commutative on every single slot (None vs filled/blank are disjoint), which the
                # pins assert, and this order makes the dependency direction explicit. Inert for a
                # config declaring no `requires_named` default.
                for _aid in fill_paired_slot_defaults(row_out, defaults, paired_fill):
                    drops["paired_slot_defaults_filled"].setdefault(str(rid), []).append(_aid)
                    row_map[_aid] = {
                        "raw": (row_map.get(_aid) or {}).get("raw"),
                        "coerced": row_out[_aid]["value"],
                        "reason": "paired default filled (code)",
                        "confidence_raw": (row_map.get(_aid) or {}).get("confidence_raw"),
                        "confidence": row_out[_aid]["confidence"],
                        "defaulted_claimed": False, "defaulted_kept": True,
                    }

                # PW-CIRCUIT-STRETCH -- a component declared ABSENT has an absent SPECIFICATION.
                # Placed beside the scrub above because it is the same kind of thing: a pure,
                # deterministic correction of model output, applied to the row dict this loop is
                # assembling, BEFORE the result is stored. It is the MIRROR of that scrub -- the
                # scrub REMOVES a quantity for a component the row says is not there; this FILLS the
                # spec of one, so the row can price instead of refusing on a field it already
                # answered. Inert for every config declaring no `absent_dependents`.
                for _aid in force_absent_dependents(row_out, absent_rules):
                    drops["absent_dependents_filled"].setdefault(str(rid), []).append(_aid)
                    if _aid in row_map:
                        row_map[_aid]["forced_absent"] = True

                # THE CONDUCTOR FLOOR -- the arithmetic that used to live in R9's prose.
                #
                # Placed AFTER `force_absent_dependents` deliberately: that corrector writes the
                # "None" sentinel into the spec of a component the row declares absent, and this one
                # reads exactly that sentinel to decide a wire DOES NOT EXIST. Run in the other
                # order, an absent circuit wire would still look like a real one carrying the
                # mirrored default `runs = 1`, and the floor would top up a run that is not there.
                #
                # Inert for every config declaring no `conductor_floor` -- which is every category
                # but point_wiring today.
                for _rec in apply_conductor_floor(row_out, conductor_groups):
                    drops["conductor_floor_applied"].setdefault(str(rid), []).append(_rec)
                    _a = _rec.get("attr")
                    if _a in row_map:
                        row_map[_a]["conductor_floor"] = _rec.get("action")

                # TPN POST-MATCH -- THE FOUR-POLE MCB CORRECTION, server-side.
                #
                # THE PROMPT'S POLE LINE IS NOT THE ENFORCEMENT, THIS IS. It is obeyed for TP+N /
                # TP+NL / TP+2N / TP+2NL and measurably NOT for the bare token "TPN", which the
                # model reads as the words "Triple Pole and Neutral". Rewording was judged futile.
                #
                # Placed directly after the scrub because both are the same kind of thing: a pure,
                # deterministic correction of model output, applied to the row dict this loop is
                # assembling, BEFORE the result is stored. `pole_catalog` is absent for every
                # non-composite category, so this is inert -- and byte-identical -- for them.
                # F-30 SLICE A: the same call now walks the poles-plus-neutral LADDER for both
                # families (TPN first, byte-identical; then SPN). The drops key and the
                # `four_pole_corrected` mirror are kept as they were. `pole_ladder` is an ADDITIVE
                # per-attribute record written ONLY when the ladder has something to say beyond a
                # plain same-amp swap -- a rung-1 hit, an amp moved UP, or a blank with its reason
                # -- so a plain TPN swap's stored result stays byte-identical to today, and a
                # panel can read why a rating changed.
                _row_src = rows_by_id.get(rid)
                if pole_catalog and _row_src is not None:
                    _ladder_recs = apply_pole_plus_neutral_ladder(row_out, _row_src, pole_catalog)
                    # THE RESULT CELL, not the capture map: `row_out` is what the run stores and
                    # the panel reads; `row_map` below is the capture log's mirror (observation).
                    stamp_pole_ladder(row_out, _ladder_recs)
                    for _rec in _ladder_recs:
                        drops["four_pole_mcb_corrections"].setdefault(str(rid), []).append(_rec)
                        _a = _rec.get("attr")
                        if _a in row_map:
                            row_map[_a]["four_pole_corrected"] = _rec.get("to")
                            if row_out.get(_a, {}).get("pole_ladder"):
                                row_map[_a]["pole_ladder"] = row_out[_a]["pole_ladder"]
                # CONDUIT TRADE SIZE (v63) -- an inch-stated size becomes the catalogue's TRADE size,
                # server-side, in code. THE PROMPT IS GUIDANCE; THIS IS THE ENFORCEMENT. Placed beside the
                # corrections above because it is the same kind of thing: pure, deterministic, applied to
                # the row dict this loop is assembling, BEFORE the result is stored. `inch_trade` is
                # config-derived and {} for every category whose defs carry no table, so this is inert --
                # and byte-identical -- for them.
                if inch_trade and _row_src is not None:
                    for _rec in apply_inch_trade_size(row_out, _row_src, inch_trade):
                        drops["inch_trade_applied"].setdefault(str(rid), []).append(_rec)
                        _a = _rec.get("attr")
                        if _a in row_map:
                            row_map[_a]["inch_trade"] = _rec
                        else:
                            row_map[_a] = {"raw": None, "coerced": _rec.get("to"),
                                           "reason": "inch trade size (code)",
                                           "confidence_raw": None,
                                           "confidence": (row_out.get(_a) or {}).get("confidence"),
                                           "defaulted_claimed": False, "defaulted_kept": False,
                                           "inch_trade": _rec}
                # PIECE 4 -- THE POINT TYPE, a DETERMINISTIC CODE MATCH over the payload.
                #
                # Placed beside the two corrections above because it is the same kind of thing: pure,
                # deterministic, applied to the row dict this loop is assembling, BEFORE the result is
                # stored. It differs in one way worth naming -- the model is never asked for
                # `point_type` at all (`extract: false`), so this does not CORRECT a model answer, it
                # SUPPLIES the attribute. `point_type_of` reads `_ai_item(row)`: the SAME payload the
                # model was shown, never raw node text and never a chain assembled here.
                #
                # None means both types, neither, or confusion -- the config's map_attribute skips on
                # it and the 15 + (points-1)*5 formula stands, exactly as the owner ruled.
                #
                # INERT for every other category: nothing else declares `point_type`.
                if _row_src is not None and "point_type" in (code_attrs or ()):
                    _item_pt = _ai_item(_row_src)
                    _pt = point_type_of(_item_pt)
                    if _pt is not None:
                        row_out["point_type"] = {"value": _pt, "confidence": 1.0}
                        row_map["point_type"] = {"raw": None, "coerced": _pt,
                                                 "reason": "matched from payload (code)",
                                                 "confidence_raw": None, "confidence": 1.0,
                                                 "defaulted_claimed": False, "defaulted_kept": False}
                    # THE n x 5 MECHANISM. Supplied here rather than in the config because the
                    # config's table is a fixed {Primary: 15, Secondary: 5} map and cannot express
                    # "n times five" -- and this slice ships no asset. The interpreter's step 0
                    # carries `prefer_attr: circuit_length_m`, whose STATED-WINS branch adopts this
                    # value and stops the table substituting the flat 5; step 1's formula then
                    # yields to it for the same reason.
                    # ⚠️ ONLY when the model stated no length of its own -- a pricer's or the
                    # model's explicit number always outranks a derived one.
                    if "circuit_length_m" in defs_by_id and not _stated(row_out, "circuit_length_m"):
                        if _n5_per_point is _n5_unread:
                            _n5_per_point = secondary_length_per_point()
                        _n5 = secondary_length_m(_item_pt, _n5_per_point)
                        if _n5 is not None:
                            row_out["circuit_length_m"] = {"value": _n5, "confidence": 1.0}
                            row_map["circuit_length_m"] = {
                                "raw": None, "coerced": _n5,
                                "reason": "n x 5, secondary points counted (code)",
                                "confidence_raw": None, "confidence": 1.0,
                                "defaulted_claimed": False, "defaulted_kept": False}
                # Attributes the model returned that are NOT declared. Currently read by nothing and
                # dropped with no else-branch -- the compound-row surplus.
                surplus = sorted(str(k) for k in set(attrs) - set(defs_by_id))
                if surplus:
                    drops["surplus_attributes"][str(rid)] = surplus
                if absent:
                    drops["attributes_absent"][str(rid)] = absent
                if coerce_fail:
                    drops["coercion_failures"][str(rid)] = coerce_fail
                if conf_bad:
                    drops["confidence_unparseable"][str(rid)] = conf_bad
                if defaulted_lost:
                    drops["defaulted_lost_to_coercion"][str(rid)] = defaulted_lost
                cap_map[str(rid)] = row_map
                out[rid] = row_out
            # Rows we asked about and the model never mentioned. `_row_result` will fill these with
            # all-None attributes, which is indistinguishable from all-nulls returned.
            drops["rows_omitted"] = sorted(batch_ids - set(out))
            # CAPTURE (the primary point): prompt + raw reply + the whole mapping, one record per
            # batch, written immediately before the return.
            _capture_write(dict(
                _capture_common(capture_ctx, rows_batch, "batch"),
                model=model, attempt=attempt, prompt=content,
                response_text=text, stop_reason=getattr(resp, "stop_reason", None),
                usage=_usage_of(resp),
                payload_items=payload_items,
                defaults_configured=bool(defaults),
                declared_attributes=sorted(defs_by_id),
                mapping=cap_map, drops=drops,
            ))
            _store_observe(capture_ctx, rows_batch, "batch", model=model, attempt=attempt, content=content, text=text,
                           stop_reason=getattr(resp, "stop_reason", None), usage=_usage_of(resp),
                           payload_items=payload_items, mapping=cap_map, drops=drops)
            return out
        except ReplyCeilingExceeded:
            # SR-2: NOT retried on purpose. The cut is deterministic for this batch -- an identical
            # request produces an identical cut -- so the three attempts below would burn three
            # guaranteed-failed calls. Propagate immediately and let the caller SPLIT instead.
            raise
        except Exception as exc:
            timed_out = _job_timeout_in(exc)
            if timed_out is not None:
                raise timed_out     # the job's own limit: no retry, no halt (#1795)
            last = exc
            # CAPTURE (failed attempt). The reply that could not be parsed is the evidence, and it
            # is otherwise discarded when the next attempt overwrites `text`. Records whatever this
            # attempt produced -- `response_text` is None when the call itself failed.
            _capture_write(dict(
                _capture_common(capture_ctx, rows_batch, "attempt_failed"),
                model=model, attempt=attempt, prompt=content,
                response_text=text, error=repr(exc),
                transient=bool(_is_transient(exc)),
            ))
            _store_observe(capture_ctx, rows_batch, "attempt_failed", model=model, attempt=attempt, content=content,
                           text=text, payload_items=payload_items, error=repr(exc))
            # SR-1: classify BEFORE retrying. A TERMINAL error (usage limit / auth / invalid
            # request) will not clear in six seconds, so retrying it burns two guaranteed-failed
            # calls and delays the partial save. Fail fast and let the caller keep what it has.
            # A TRANSIENT error keeps today's retry/backoff behaviour byte-identical.
            if not _is_transient(exc):
                raise ExtractionHalted(
                    _halt_reason_for(exc), terminal=True, detail=repr(exc)
                ) from exc
            time.sleep(2 * attempt)
    # Retries exhausted on a transient error. Still a HALT, not a crash: the run keeps every batch
    # completed so far and becomes resumable, instead of discarding the whole run's work.
    #
    # ⚠️ THE MESSAGE NAMES THE ACTUAL ERROR, AND THAT IS THE POINT OF THIS WORDING.
    # It used to assert "An AI request kept failing after 3 attempts" unconditionally. That claim is
    # only sometimes true: the `try` above wraps the WHOLE batch -- the API call AND every bit of
    # local post-processing (coercion, the correctors, the `drops` bookkeeping) -- and the
    # `except Exception` below catches all of it. `_is_transient` then defaults an unrecognised
    # error to retryable (deliberately, and documented at its definition), so a plain local bug is
    # retried three times and reported as an AI failure.
    #
    # That is exactly what happened with `KeyError('conductor_floor_applied')`: a missing dict key
    # was reported to the user as an AI problem, and an investigation went looking for one that did
    # not exist. The real cause was already in `detail`, but nothing surfaced it. A crash that lies
    # about its cause is worse than a crash.
    #
    # ⚠️ NARROWING THE `try` TO THE API CALL ALONE IS THE REAL FIX AND IS DELIBERATELY NOT DONE HERE:
    # it would restructure the retry/capture/split control flow, which is far more than this slice
    # authorises. Naming the error is the contained half -- it makes the next such bug legible
    # immediately instead of costing an investigation.
    raise ExtractionHalted(
        f"The batch failed on all {_RETRIES} attempts, so the run stopped early. "
        f"Last error: {type(last).__name__}: {last}",
        terminal=False,
        detail=repr(last),
    )


# ── SR-2 (3): split-on-truncation ──────────────────────────────────────────────────
# 20 -> 10 -> 5. A 5-row batch that STILL cuts is not a size problem any more, so it halts with
# the run's work preserved rather than splitting to single rows and burning a call per row.
_MAX_SPLIT_DEPTH = 2


def _extract_with_ceiling_split(call_batch, batch, depth=0):
    """Yield `(sub_batch, batch_out)` for `batch`, halving it whenever the reply hits the ceiling.

    Yields exactly ONE pair when the batch fits -- the overwhelming majority, and byte-identical
    to the pre-SR-2 single call. After a cut it yields one pair per surviving half instead.

    The caller treats every yielded pair exactly as it treated a batch that returned, which is
    what makes this compose with SR-1 unchanged: `attempted` advances per HALF, each half is
    checkpointed as it lands, and a halt part-way through a split KEEPS the halves already done.

    This is the DURABLE half of the fix. Raising the ceiling moves the wall; splitting removes the
    CLASS of failure -- a future category with more attributes per row, or a sheet with unusually
    long values, adapts automatically instead of needing another constant bump.

    Triggers ONLY on ReplyCeilingExceeded. A transient error and a genuinely garbled reply never
    reach here: they are still handled by `_extract_batch`'s own retry/backoff, byte-identical.
    """
    try:
        out = call_batch(batch)
    except ReplyCeilingExceeded as cut:
        if depth >= _MAX_SPLIT_DEPTH or len(batch) < 2:
            raise ExtractionHalted(
                f"The AI reply kept hitting the {cut.max_tokens}-token ceiling even after "
                f"splitting the batch down to {len(batch)} row(s), so the run stopped early.",
                terminal=False,
                detail=repr(cut),
            ) from cut
        mid = len(batch) // 2
        for half in (batch[:mid], batch[mid:]):
            yield from _extract_with_ceiling_split(call_batch, half, depth + 1)
        return
    yield batch, out


# ── regex corroborator (display-only) ──────────────────────────────────────────────
# CAT-3 (owner 2026-11-26 00:53): the BoQ words stay here; what each recognises is a LABEL (`catalogue_labels`), and the
# AI's value is compared through the same rule (`_corroborate`), so no catalogue spelling is typed in this reader.
_MATERIAL_RE = [
    (re.compile(r"\b(COPPER|CU)\b", re.I), catalogue_labels.lv("conductor", "cu")),
    (re.compile(r"\b(ALUMINI?UM|AL)\b", re.I), catalogue_labels.lv("conductor", "al")),
]
_INSULATION_RE = [
    (re.compile(r"\bUN[\s-]?ARMOU?RED\b", re.I), catalogue_labels.lv("armour", "unarmoured")),
    (re.compile(r"\bARMOU?RED\b", re.I), catalogue_labels.lv("armour", "armoured")),
]
# the label each regex attribute is read as (the attribute ids are the wiring config's own, unchanged)
_CORROBORATED_LABEL = {"material": "conductor", "insulation": "armour"}
# "3C x 2.5", "3Cx2.5", "3 core 2.5 sqmm", "2 core 4 sq mm", "4c x 16 sqmm"
_CORE_SIZE_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*(?:c|core|cores)\b\s*(?:x|X|\*)?\s*(\d+(?:\.\d+)?)?\s*(?:sq\.?\s*mm|sqmm|mm)?",
    re.I,
)


def _regex_attributes(text):
    """Cheap local corroboration. Returns {attr_id: value} for whatever it can read from `text`
    (description + ancestor headers). Material/insulation stop at the first match; core/thickness
    from the first core-x-size pattern. Missing keys => no corroboration for that attribute. It only
    knows the wiring dimensions -- a non-wiring category simply gets no corroboration (all False)."""
    out = {}
    for rx, val in _INSULATION_RE:
        if rx.search(text):
            out["insulation"] = val
            break
    for rx, val in _MATERIAL_RE:
        if rx.search(text):
            out["material"] = val
            break
    m = _CORE_SIZE_RE.search(text)
    if m:
        try:
            core = float(m.group(1))
            out["core"] = int(core) if core == int(core) else core
        except (TypeError, ValueError):
            pass
        if m.group(2):
            try:
                th = float(m.group(2))
                out["thickness_sqmm"] = int(th) if th == int(th) else th
            except (TypeError, ValueError):
                pass
    return out


def _corroborate(row, row_attrs):
    """Tag each attribute corroborated=True where the regex reading AGREES with the AI value.
    DISPLAY-ONLY -- never changes the AI value. Mutates row_attrs in place (adds 'corroborated')."""
    text = " ".join(
        [row.get("description") or ""] + list(row.get("anc_headers") or []) + [row.get("notes") or ""]
    )
    regex = _regex_attributes(text)
    for aid, cell in row_attrs.items():
        rx_val = regex.get(aid)
        ai_val = cell.get("value")
        lab = _CORROBORATED_LABEL.get(aid)
        if lab is not None and ai_val is not None:
            # CAT-3: the text's word is a label; the AI's catalogue value agrees when the rule gives it that label
            ai_val = catalogue_labels.label_of_value(lab, str(ai_val))
        cell["corroborated"] = bool(
            rx_val is not None and ai_val is not None and str(rx_val) == str(ai_val)
        )
    return row_attrs


# ── the runner ──────────────────────────────────────────────────────────────────────

def _group_context(configs, disc, cat):
    """SLICE 3: ONE group's extraction context -- the config plus every per-discipline catalogue read
    (`catalog_values`, `values_from_catalog` inside `build_attribute_defs`, `build_slot_spec`,
    `breaker_catalog_for`) -- resolved through `resolve_alias` FIRST, so an aliased category
    (HVAC hvac_cables -> Electrical wiring_cabling) is built from the TARGET config and the TARGET
    discipline's catalogue. For a non-alias category `resolve_alias` returns its own triple and this
    body is the one `run_extraction` always held, moved out verbatim so the L4 proof can compare two
    groups' contexts directly: the aliased row's context must be byte-identical to the Electrical
    row's."""
    disc, cat, cfg = resolve_alias(configs, disc, cat)
    catalog = catalog_values(disc, cfg) if cfg.get("matching_mode") == "item_identity" else None
    is_composite = cfg.get("matching_mode") == "composite_decomposition"
    # SLICE 4: an item-list config asks NO row-level question -- its questions are the PER-ITEM
    # definitions in `items_spec` -- so `defs` is emptied after the dict is built (the body below stays
    # the verbatim move of slice 3); every other mode gets `items_spec: None` and is byte-identical.
    is_list = cfg.get("matching_mode") == LIST_MODE
    ctx = _group_context_body(cfg, catalog, disc, is_composite)
    # SLICE 12e-4b (owner D-2): `configs` and the resolved discipline let a config with a delegated section
    # carry that category's own spec; every config without one gets the object it always got.
    ctx["items_spec"] = build_items_spec(cfg, configs, disc) if is_list else None
    if is_list:
        ctx["defs"] = []
    return ctx


def _group_context_body(cfg, catalog, disc, is_composite):
    return {
        "defs": build_attribute_defs(cfg, catalog, disc),  # EA-4a: disc resolves values_from
        "prompt": select_prompt_text(cfg),
        "synonyms": cfg.get("synonyms"),  # EA-DIFF: {attr_id: {variant: canonical}} or None
        "defaults": cfg.get("extraction_defaults"),  # EA-4a: {attr_id: default | {default, ...}} or None
        "none_guidance": cfg.get("extraction_none_guidance"),  # EA-4a-r: optional per-config None wording
        # EA-4d: the composite-decomposition slot spec + resolution rules (None for the other modes,
        # so _extract_batch stays byte-identical for item_identity / attribute categories).
        "slot_spec": build_slot_spec(cfg, disc) if is_composite else None,
        "resolution_rules": cfg.get("decomposition_rules") if is_composite else None,
        # TPN POST-MATCH: the repeatable slot's catalogue WITH attributes, so the post-match
        # four-pole correction can read a pick's device/pole/amp/curve and find its sibling.
        # Composite-only and resolved ONCE per group, exactly like `slot_spec` beside it; None
        # for every other mode, which leaves those categories byte-identical.
        "pole_catalog": breaker_catalog_for(cfg, disc) if is_composite else None,
        "conductor_groups": conductor_floor_groups(cfg),
        # PAIRED-QUANTITY FILL (2026-09-07): which paired item the pipeline COMPUTES (the plate
        # ladder bind) and the occupancy terms that decide whether it will be bought. Derived
        # from the config; None for a config with no module_fit over a paired item.
        "paired_fill": paired_fill_plan(cfg),
        # F-25 SLICE 2: the attribute ids some module_fit ladder reads as its stated count on the
        # zero-module path (`on_zero_from`). The model writes them AS WRITTEN; `_extract_batch`
        # reads the higher count in CODE before coercion. Derived from the config; [] for a
        # config declaring none, which leaves every other category byte-identical.
        "module_count_attrs": zero_path_stated_attrs(cfg),
        # PIECE 4: the attribute ids this config declares that CODE supplies rather than the
        # model. Derived FROM THE CONFIG (never a hardcoded category name -- the HV-10 lesson):
        # a config that does not declare `point_type` yields an empty set and the matcher is
        # inert for it, which is every category but point_wiring today.
        "code_attrs": {d["id"] for d in (cfg.get("attribute_definitions") or [])
                       if d.get("id") in _CODE_SUPPLIED_ATTRS},
        # EA-4 ext-a: owner-authored estimator rules. DELIBERATELY UNGATED -- unlike slot_spec /
        # resolution_rules (composite-only), these must reach EVERY category, composite or not
        # (R7 lands on cabletray_raceway, an ordinary attribute category). Absent => None =>
        # the prompt is byte-identical to before.
        "rules": cfg.get("rules"),
        # PW-CIRCUIT-STRETCH: {controller: (absent_value, [dependents])} read FROM THE CONFIG --
        # a category declaring none yields {} and the corrector is inert for it.
        "absent_rules": absent_dependent_rules(cfg),
        # CONDUIT TRADE SIZE (v63): {attr_id: {inch_text: trade_mm}} read FROM THE CONFIG -- a
        # category declaring no `inch_trade_mm` yields {} and the corrector is inert for it.
        "inch_trade": inch_trade_tables(cfg),
    }

def run_extraction(boq, sheet_name, client=None, progress_cb=None, checkpoint_cb=None, skip_rows=None,
                   only_rows=None, store_cb=None):
    """Assemble the population and extract attributes ACROSS ALL eligible categories (EA-2). Returns
    {committed_version, ai_status, model, results} where results =
    [{excel_row, description, category_id, attributes:{id:{value, confidence, corroborated}}}].

    Batches are SINGLE-CATEGORY (each carries its category's defs + prompt; item-identity categories
    inject the identity prompt + the live catalog). Progress counts rows across all categories.

    Fails CLOSED (disabled / no key) -> results with all-null attributes + ai_status set; NO call.
    client is injectable for tests (a mock Anthropic client); when None and enabled, a real
    anthropic.Anthropic is built from the encrypted key.

    SR-1 additions (all ADDITIVE -- absent => the pre-SR-1 behaviour):
      * checkpoint_cb(row_results, attempted_rows) is called after EVERY completed batch, following
        the SAME injection pattern as progress_cb. The service layer still performs NO frappe.db
        writes -- the callback owns persistence, exactly as progress_cb owns the Redis marker.
      * skip_rows: excel_rows already attempted by a previous run of THIS run doc; a resume passes
        the persisted attempted_rows so only pending rows are processed.

    SELECTED-ROW addition (`only_rows`, also ADDITIVE -- absent => byte-identical):
      * only_rows: the POSITIVE processing scope. When given, ONLY these excel_rows are extracted;
        everything else is left for the caller to carry forward from the run it supersedes.
        ⚠️ THIS SCOPES THE PROCESSING, NEVER THE POPULATION. `population_rows` below is always
        computed from the FULL sheet, because it is the completeness yardstick the caller tests
        `population - attempted` against. Narrowing the population instead is the DESTRUCTIVE
        implementation: `complete` would then be reachable with only the selected rows present,
        the run would flip active=1, and every unselected row would silently lose its extraction.
        assemble_population's own definition is untouched by this parameter.
      * On a halt the loop BREAKS and falls through to the normal results assembly (which already
        tolerates a partial ai_out), returning the additive keys `complete` / `halted` /
        `halt_reason` / `attempted_rows`. ai_status is deliberately NOT widened -- it keeps its own
        3-value vocabulary, which the doctype and the frontend both treat as a contract.

    SRS-1 addition (`store_cb`, also ADDITIVE -- absent => byte-identical): the Suggest run store's callback
    (`services/boq_suggest_store/store.SuggestPass.on_batch`), called right after `checkpoint_cb` for every
    completed sub-batch with (what the call(s) sent and got back, observed by `_store_observe`; the sub-batch's
    result rows, built exactly as the checkpoint's; the sub-batch's own attempted rows). The callback owns its
    writes and its failures; this function still performs no frappe.db write.
    """
    from nirmaan_stack.api.boq.wizard.ai_settings import (
        get_boq_ai_api_key,
        get_boq_ai_settings,
    )

    cv, all_rows = assemble_population(boq, sheet_name)
    if cv is not None:
        _log_attached_notes_drift_for(boq, sheet_name, cv)   # F1-a AC6: one file-log line per stale sheet
    settings = get_boq_ai_settings()
    model = settings.get("model") or _DEFAULT_MODEL

    # SR-1 resume: process only rows a previous pass of this run has NOT already attempted. The
    # population itself is always recomputed in full so `population_rows` stays the completeness
    # yardstick regardless of how many passes it took.
    skip = {int(x) for x in (skip_rows or [])}
    # `only` is None (whole sheet) or the positive scope. An EMPTY only_rows is treated as ABSENT,
    # so an empty selection can never mean "process nothing" by accident.
    only = {int(x) for x in only_rows} if only_rows else None
    # ⚠️ ALWAYS the full sheet -- the completeness yardstick, unaffected by either filter.
    population_rows = [r["excel_row"] for r in all_rows]
    rows = [
        r for r in all_rows
        if r["excel_row"] not in skip and (only is None or r["excel_row"] in only)
    ]

    # THE ANTI-SILENCE HEADER, written before every early return below so that a run which
    # extracts nothing still leaves a trace. Placed here, after the population and settings are
    # known, so it can state what the run was ABOUT to do.
    _capture_run_header(
        boq, sheet_name, cv, model, len(rows),
        {r.get("category_id") for r in rows if r.get("category_id")},
        settings.get("enabled"),
    )

    def _envelope(ai_status, results, complete=True, halt_reason=None, attempted=None):
        attempted_now = sorted(attempted) if attempted is not None else [r["excel_row"] for r in results]
        return {
            "committed_version": cv,
            "ai_status": ai_status,
            "model": model,
            "results": results,
            # SR-1 additive keys (never widen ai_status -- see the docstring).
            "complete": complete,
            "halted": not complete,
            "halt_reason": halt_reason,
            "attempted_rows": attempted_now,      # attempted by THIS pass only
            "population_rows": population_rows,   # the full sheet population (completeness yardstick)
        }

    if cv is None or not rows:
        # Nothing to extract (uncommitted or no eligible rate-editable rows). Honest empty run;
        # ai_status reflects the toggle so the UI can still surface "AI was off".
        status = "ran" if settings.get("enabled") else "disabled"
        return _envelope(status, [])

    # Group rows by (discipline, category_id), preserving sheet order; build each group's context.
    groups = OrderedDict()
    for r in rows:
        groups.setdefault((r["discipline"], r["category_id"]), []).append(r)
    configs = load_configs_with_alias_targets({disc for (disc, _cat) in groups})
    group_ctx = {}
    for (disc, cat), _grp in groups.items():
        group_ctx[(disc, cat)] = _group_context(configs, disc, cat)

    def _defs_for(r):
        return group_ctx[(r["discipline"], r["category_id"])]["defs"]

    def _blank_row(r):
        out = {
            "excel_row": r["excel_row"],
            "description": r.get("description") or "",
            "category_id": r["category_id"],
            "attributes": {d["id"]: {"value": None, "confidence": 0.0, "corroborated": False} for d in _defs_for(r)},
        }
        for k in _CLAIM_KEYS:
            if r.get(k):
                out[k] = r[k]
        return out

    # Fail closed.
    if not settings.get("enabled"):
        return _envelope("disabled", [_blank_row(r) for r in rows])
    if client is None:
        api_key = get_boq_ai_api_key()
        if not api_key:
            return _envelope("no_key", [_blank_row(r) for r in rows])
        client = _ai_client(api_key)

    total = len(rows)
    done = 0
    ai_out = {}
    attempted = set()
    halt_reason = None
    halt_detail = None
    halt_terminal = None

    def _row_result(r, row_attrs):
        if row_attrs is None:
            row_attrs = {d["id"]: {"value": None, "confidence": 0.0} for d in _defs_for(r)}
        # SLICE 4: an item-list row carries its parsed items under ITEMS_KEY -- lifted onto the result
        # row as `items` (a row-level key beside `attributes`, so the attributes map keeps its
        # {attr_id: cell} shape); absent for every other mode, whose result row is byte-identical.
        # SLICE 6 (live defect, run BRSR-26-01129): this function runs TWICE on the same `ai_out` entry
        # -- at the SR-1 checkpoint and again for the final envelope -- so it must NEVER mutate its
        # input. Popping in place emptied the dict for the second call and every list-mode row reached
        # the run document with `attributes: {}` and no `items`. Copy first; pop the copy.
        if isinstance(row_attrs, dict):
            row_attrs = dict(row_attrs)
        items = row_attrs.pop(ITEMS_KEY, None) if isinstance(row_attrs, dict) else None
        item_flags = row_attrs.pop(ITEM_FLAGS_KEY, None) if isinstance(row_attrs, dict) else None
        _corroborate(r, row_attrs)
        res = {
            "excel_row": r["excel_row"],
            "description": r.get("description") or "",
            "category_id": r["category_id"],
            "attributes": row_attrs,
        }
        # VAV-2b2 (R16): a claimed row says where it is filed and which VAV item it names (absent on every other row)
        for k in _CLAIM_KEYS:
            if r.get(k):
                res[k] = r[k]
        if items is not None:
            res["items"] = items
            res["item_flags"] = list(item_flags or [])   # checks 1 + 2: flags for a person, never a rewrite
        return res

    try:
        for (disc, cat), grp_rows in groups.items():
            gc = group_ctx[(disc, cat)]
            for b in range(0, len(grp_rows), _BATCH):
                batch = grp_rows[b : b + _BATCH]
                _store_obs = []   # SRS-1: what this batch's calls sent / got back, for `store_cb` only

                def _call(rows_, _gc=gc, _reask=False):
                    # `boq` is NOT on the row dict -- it lives only in this enclosing scope, so the
                    # capture's join key is threaded in from here.
                    return _extract_batch(client, model, _gc["prompt"], _gc["defs"], rows_, _gc["synonyms"], _gc["defaults"], _gc["none_guidance"], _gc["slot_spec"], _gc["resolution_rules"], _gc["rules"], _gc["pole_catalog"], _gc["code_attrs"], _gc["absent_rules"], _gc["conductor_groups"],
                                          _gc["paired_fill"], _gc["module_count_attrs"], _gc["inch_trade"], _gc.get("items_spec"),
                                          capture_ctx={"boq": boq, **({"reask": True} if _reask else {}),
                                                       **({"store_obs": _store_obs} if store_cb else {})})

                required = required_item_attrs(gc.get("items_spec"))

                # SR-2 (3): ONE iteration when the batch fits (byte-identical to the pre-SR-2 single
                # call); one per surviving half after a ceiling cut. Everything below is unchanged
                # and simply operates on `sub_batch` -- so a split advances `attempted` and
                # checkpoints per HALF, and the halves already done survive a later halt.
                for sub_batch, batch_out in _extract_with_ceiling_split(_call, batch):
                    ai_out.update(batch_out)
                    # VRF-8 (R-D13, owner 14:52-14:54 "a missing answer = an error; the row is re-asked ONCE in the same run"): the
                    # rows of this batch whose reply left a required answer out are asked once more, together, with the same
                    # prompt; a re-read row with items replaces the first read (still incomplete -> the pricer's normal rules).
                    # A config marking nothing required never reaches this.
                    again = rows_missing_required(batch_out, sub_batch, required)
                    if again:
                        for _rb, re_out in _extract_with_ceiling_split(lambda rows_: _call(rows_, _reask=True), again):
                            for rid, v in (re_out or {}).items():
                                if isinstance(v, dict) and v.get(ITEMS_KEY):
                                    ai_out[rid] = v
                    # The batch RETURNED, so its rows are genuinely attempted. A row the model simply
                    # did not answer for is still attempted (we asked); only a HALTED batch's rows stay
                    # pending. This is the done-marker a resume keys off -- never "are the attributes
                    # blank", which cannot tell not-asked from asked-and-got-null.
                    attempted.update(r["excel_row"] for r in sub_batch)
                    done += len(sub_batch)
                    if progress_cb:
                        progress_cb(min(done, total), total)
                    # SR-1 CHECKPOINT: hand this batch's rows to the caller to persist, so the work
                    # survives a later halt. Same injection shape as progress_cb; the service layer
                    # performs no DB write of its own.
                    if checkpoint_cb:
                        checkpoint_cb(
                            [_row_result(r, ai_out.get(r["excel_row"])) for r in sub_batch],
                            sorted(attempted),
                        )
                    # SRS-1 STORE: after the checkpoint (already committed), the same rows + what was sent / got back.
                    if store_cb:
                        store_cb(list(_store_obs), [_row_result(r, ai_out.get(r["excel_row"])) for r in sub_batch],
                                 [r["excel_row"] for r in sub_batch])
                        _store_obs.clear()
    except ExtractionHalted as halt:
        # Stop cleanly and KEEP everything extracted so far. Falls through to the same assembly the
        # complete path uses -- which already tolerates a partial ai_out.
        halt_reason = halt.reason
        # Carry the provider's OWN words out with it. Handling a halt gracefully must not make the
        # underlying cause unknowable: the pricer gets `halt_reason`, the operator needs this.
        halt_detail = halt.detail
        halt_terminal = halt.terminal

    results = [_row_result(r, ai_out.get(r["excel_row"])) for r in rows]
    if halt_reason is not None:
        # Only the rows actually attempted are reported; the rest stay pending for the resume.
        attempted_results = [row for row in results if row["excel_row"] in attempted]
        env = _envelope("ran", attempted_results, complete=False,
                        halt_reason=halt_reason, attempted=attempted)
        env["halt_detail"] = halt_detail
        env["halt_terminal"] = halt_terminal
        return env
    return _envelope("ran", results, complete=True, attempted=attempted)
