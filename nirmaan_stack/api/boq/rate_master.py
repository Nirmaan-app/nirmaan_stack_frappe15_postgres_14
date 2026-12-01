# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""Rate-master READ endpoints (RM-1).

Two login-required, active-only read endpoints over the RM-1 doctypes:
  - get_rate_master_items(discipline, kind=None) -> active items for the discipline (+kind).
  - get_rate_category_config(discipline, category_id) -> the active per-category config.

RM-1 ships NO write endpoint -- the import runs service-side (services/boq_rate_master/loader.py)
and the editors are RM-4. (Deliberately avoids `from frappe import _` to sidestep translator
shadowing; user-facing strings are passed plain.)
"""

import json
import re

from rq.timeouts import JobTimeoutException

import frappe

ITEM_DOCTYPE = "BoQ Rate Master Item"
CONFIG_DOCTYPE = "BoQ Rate Category Config"


def _require_login():
    """Reject unauthenticated (Guest) callers. The HTTP layer already blocks Guest for a
    non-allow_guest whitelist method; this makes the guard explicit + unit-testable."""
    if frappe.session.user in (None, "", "Guest"):
        frappe.throw("Login required.", frappe.PermissionError)


# ── BCS-3 (owner R2 "1a", P5b): the COST content of the two data services, for Admin and Estimates only ────────────────
# Cost content, decided from the rate file's own data (no typed list of items):
#   * every pipeline whose id names BCS (the same test the helper filters on, `pricingSheetHelper.isBcsPipelineId`);
#   * the config keys that only cost reads -- the two BCS-2 keys of config_validation's allowlist (`bcs_default_margin`,
#     `summary_inputs`) -- and a worked example's expectation for a cost pipeline;
#   * a Pricing Input VALUE that only cost pipelines read (a `rate_ref` field no price pipeline of the discipline reads), and
#     an input named only by `summary_inputs` (the BoQ summary's per-sqft installation cost). The miscellaneous `ratio` stays
#     visible: the miscellaneous PRICE reads it.
# WHO: `bcs.may_see_bcs_cost` -- Administrator + the pricing-access set (`api/pricing/workbook.py` PRICING_ACCESS_SET).
# WHEN: only when THIS function is the HTTP endpoint being called. A Python caller inside the server (the match path's
# `services/boq_rate_match/pricing_step.load_asset`, which hashes the catalogue into its asset version) always gets the full
# content, so no stored match goes stale whoever runs the job.
_BCS_CONFIG_KEYS = ("bcs_default_margin", "summary_inputs")


def _is_cost_pipeline(pipeline_id) -> bool:
    return "bcs" in str(pipeline_id).lower()


def _withhold_cost(endpoint: str) -> bool:
    """True when this request called `endpoint` over HTTP and the user may not see cost."""
    req = getattr(frappe.local, "request", None)
    path = getattr(req, "path", None) or ""
    if "/method/" not in path or not path.rstrip("/").endswith("rate_master." + endpoint):
        return False
    from nirmaan_stack.api.boq.wizard.bcs import may_see_bcs_cost

    return not may_see_bcs_cost()


def _config_without_cost(config):
    """A category config without its cost content (a copy; the stored config is untouched)."""
    if not isinstance(config, dict):
        return config
    out = {k: v for k, v in config.items() if k not in _BCS_CONFIG_KEYS}
    if isinstance(config.get("pipelines"), dict):
        out["pipelines"] = {pid: pl for pid, pl in config["pipelines"].items() if not _is_cost_pipeline(pid)}
    if isinstance(config.get("goldens"), list):
        goldens = []
        for g in config["goldens"]:
            if isinstance(g, dict) and isinstance(g.get("expect"), dict):
                g = {**g, "expect": {pid: v for pid, v in g["expect"].items() if not _is_cost_pipeline(pid)}}
            goldens.append(g)
        out["goldens"] = goldens
    return out


def _cost_only_inputs(discipline):
    """((kind, item) -> {fields only cost pipelines read}, {summary-only input items}) for the discipline's live configs."""
    price, cost, summary = set(), set(), set()
    for row in frappe.get_all(CONFIG_DOCTYPE, filters={"discipline": discipline, "active": 1}, fields=["config"]):
        cfg = _parse_json(row.get("config"), None) or {}
        summary.update(str(x) for x in (cfg.get("summary_inputs") or []))
        for pid, pl in (cfg.get("pipelines") or {}).items():
            for step in (pl or {}).get("steps") or []:
                ref = step.get("ref") if isinstance(step, dict) and step.get("step") == "rate_ref" else None
                if isinstance(ref, dict):
                    (cost if _is_cost_pipeline(pid) else price).add((ref.get("kind"), ref.get("item"), step.get("target")))
    only = {}
    for kind, item, field in cost - price:
        only.setdefault((kind, item), set()).add(field)
    return only, summary


def _items_without_cost(discipline, rows):
    only, summary = _cost_only_inputs(discipline)
    out = []
    for r in rows:
        attrs = r.get("attributes") if isinstance(r.get("attributes"), dict) else {}
        item = attrs.get("item")
        if item is not None and str(item) in summary:
            continue
        drop = only.get((r.get("kind"), item))
        if drop and isinstance(r.get("rates"), dict):
            r = {**r, "rates": {k: v for k, v in r["rates"].items() if k not in drop}}
        out.append(r)
    return out


def _parse_json(value, default):
    if value in (None, ""):
        return default
    if isinstance(value, (dict, list)):
        return value
    return json.loads(value)


@frappe.whitelist()
def get_rate_master_items(discipline=None, kind=None):
    """Active rate-master items for a discipline, optionally narrowed to a kind. Attributes +
    rates are returned as parsed objects."""
    _require_login()
    if not discipline:
        frappe.throw("discipline is required.")

    filters = {"discipline": discipline, "active": 1}
    if kind:
        filters["kind"] = kind

    rows = frappe.get_all(
        ITEM_DOCTYPE,
        filters=filters,
        fields=[
            "name",
            # The STABLE, DURABLE row identity across mints -- what a later CSV round trip matches
            # on. `name` is regenerated on every import (freeze-and-supersede INSERTS a new row and
            # retains the old one, so the old name stays occupied), which is why it cannot serve.
            "item_uid",
            "discipline",
            "kind",
            "brand",
            "unit",
            "attributes",
            "rates",
            "source_sheet",
            "source_row",
            "import_batch",
            "item_notes",   # CAT-3 (owner 2026-11-26 00:18): read by everyone with Rate Master access; edited by Admin only
        ],
        order_by="kind asc, source_row asc",
    )
    for r in rows:
        # ══════════════════════════════════════════════════════════════════════════════════
        # READ-TIME COLUMN PROJECTION -- site 2 of 2. Owner-chosen option (C), 2026-09-03.
        # ══════════════════════════════════════════════════════════════════════════════════
        #
        # ⚠️ THE OTHER SITE IS `services/boq_rate_master/extraction.py`, just above
        #    `catalog_values`. THE FULL RATIONALE LIVES THERE -- read it before changing either.
        #    There are exactly TWO projection sites and no others.
        #
        # WHAT: each column named in `extraction.PROJECTED_ITEM_COLUMNS` (today: `brand`) is
        #   copied into this row's `attributes` map. ⚠️ NOTHING IS STORED -- no write, no
        #   migration, no backfill, no asset mint. The response is built and thrown away.
        #
        # WHY HERE: this endpoint returns the ONE `items` array that BOTH the frontend dropdown
        #   readers (`pricingSheetHelper.attributeOptions`,
        #   `RateMasterDerivation.valuesFromOptions`) AND all 13 matcher sites in
        #   `ratePipelineInterpreter.ts` (`component_ref`, `catalog_fit`, `buildModuleLadder`,
        #   the conditional `when`, `band_on`, the `lookup` step) consume. They all index
        #   `attributes` and cannot reach a column -- that file contains ZERO references to
        #   `brand`. One projection here reaches every one of them, INCLUDING the dot-indexed
        #   `it.attributes?.item` site a per-site patch would have missed.
        #
        # TO ADD ANOTHER COLUMN: add its name to `extraction.PROJECTED_ITEM_COLUMNS`. Nothing
        #   here changes -- the `fields` list above already selects every item column, and the
        #   tuple is read from that ONE place, so the two sites can never disagree.
        #
        # TO UNDO: replace this call with `_parse_json(r.get("attributes"), {})`, and do the same
        #   at the other site. Storage was never touched, so nothing else needs reverting.
        #
        # ⚠️ INVARIANT: nothing may read a projected item and write its `attributes` back -- that
        #   would PERSIST the projection and recreate the duplication option (A) was rejected
        #   for. `update_rate_master_item` re-reads `doc.attributes` from the document and must
        #   keep doing so. Guarded by `test_rate_master.TestBrandColumnProjection.
        #   test_bp_07_a_write_path_never_persists_the_projection`.
        r["attributes"] = extraction.project_item_columns(
            _parse_json(r.get("attributes"), {}), r
        )
        r["rates"] = _parse_json(r.get("rates"), {})

    # ══════════════════════════════════════════════════════════════════════════════════════
    # SLICE 12c FINISH (owner F4) -- THE LIVE CLADDING COST, PROJECTED AT READ TIME.
    #
    # The owner asked to SEE the calculated figure in the grid, greyed and not editable. It is
    # computed from the Pricing Inputs and the row's own size, so it is a READ-TIME projection
    # exactly like `brand` above: ⚠️ NOTHING IS STORED -- no write, no migration, no backfill.
    #
    # ⚠️ THE SAME helper the FILE uses (`csv_exporter.computed_cladding_cells`), so the screen and
    # the download cannot disagree about a number neither of them owns. `computed_rate_keys` rides
    # beside the items so the grid knows which cells to grey WITHOUT re-deriving the rule.
    #
    # ⚠️ The INVARIANT above applies unchanged: nothing may read a projected item and write its
    # rates back. `update_rate_master_item` re-reads `doc.rates` from the document.
    #
    # ⚠️ SLICE 12d-2F (owner F1, 2026-10-07): THE FIGURE IS SERVED IN ITS OWN MAP, `computed_rates`,
    # AND NEVER WRITTEN INTO `items[].rates`. A price must never be computed from a value that is
    # itself computed for DISPLAY: the ONE `items` array this endpoint returns feeds every pricing
    # path (the rate-helper panel, the calculator, the impact panel), and the Fiberglass / Acoustic /
    # Thermal `cladding` component reads the SKU's own `cost_cladding` as `base` and ADDS the GI
    # framework it computes live -- so a projected 555 in `rates` priced the framework TWICE (2574
    # where the stored catalogue prices 1757). `items[].rates` is therefore the STORED catalogue,
    # byte-for-byte; the grid reads the greyed cell's figure from `computed_rates` instead.
    # Pinned by `test_rate_master.TestServedRatesAreStored` + `servedVsStoredPricing.test.ts`.
    # ══════════════════════════════════════════════════════════════════════════════════════
    computed = {}
    try:
        cfgs = csv_exporter._load_configs(discipline) or {}
        for cid, cfg in cfgs.items():
            kinds = sorted(csv_exporter._config_kinds(cfg))
            if not kinds:
                continue
            computed.update(csv_exporter.computed_cladding_cells(cfg, rows, cid, {cid: kinds}))
    except Exception:
        # a projection must never take the page down; an absent figure shows the stored cell
        frappe.log_error(frappe.get_traceback(), "rate_master computed cladding projection")
        computed = {}
    computed_rates = {}
    for (uid, rate_key), val in computed.items():
        computed_rates.setdefault(uid, {})[rate_key] = val

    if _withhold_cost("get_rate_master_items"):
        rows = _items_without_cost(discipline, rows)   # BCS-3: a user outside Admin and Estimates gets no cost-only value
    rows = _serve_items(rows)   # CAT-3: the LAST step on the served items (a role filter, e.g. BCS's, runs before it)
    return {
        "discipline": discipline,
        "kind": kind,
        "count": len(rows),
        # the STORED catalogue -- what every pricing path reads; no projected figure lives in it
        "items": rows,
        # which (item, rate) cells the RULES compute -- the grid greys exactly these
        "computed_rate_keys": {u: sorted(v) for u, v in computed_rates.items()},
        # the live figure for each of those cells -- DISPLAY ONLY (the greyed cell), never a price input
        "computed_rates": computed_rates,
    }


@frappe.whitelist()
def get_rate_category_config(discipline=None, category_id=None):
    """The active per-category config for (discipline, category_id). config is parsed. Returns
    config=None when no active config exists."""
    _require_login()
    if not discipline or not category_id:
        frappe.throw("discipline and category_id are required.")

    rows = frappe.get_all(
        CONFIG_DOCTYPE,
        filters={"discipline": discipline, "category_id": category_id, "active": 1},
        fields=["name", "discipline", "category_id", "config", "source_workbook", "import_batch"],
        order_by="modified desc",
        limit=1,
    )
    if not rows:
        return {"discipline": discipline, "category_id": category_id, "config": None}

    row = rows[0]
    row["config"] = _parse_json(row.get("config"), None)
    stored_config = row["config"]
    withhold = _withhold_cost("get_rate_category_config")
    if withhold:
        row["config"] = _config_without_cost(row["config"])   # BCS-3: no cost pipeline, no cost key, outside Admin + Estimates
    row = _serve_category_config(row)
    if withhold:   # BCS-M1 K-F1: CAT-3's item_values (served beside the config) carries no value of a withheld row
        row["item_values"] = _item_values_without_cost(row.get("discipline"), stored_config, row.get("item_values"))
    return row


def _item_values_without_cost(discipline, stored_config, item_values):
    """BCS-M1 K-F1 (BCSM1-8 Q4 (a), enforcing R-BCS-107): CAT-3's `item_values` rebuilt WITHOUT the rows `_items_without_cost`
    drops -- the same rule, read from `_cost_only_inputs`, no new list -- so a user outside Admin + Estimates meets no value
    (item id, name, remark) of a withheld summary-only Pricing Input in it. The same build the store uses
    (`catalogue_values.category_item_values` over `catalogue_lists.index_items`), on the kept rows only; `stored_config` is the
    config BEFORE the withholding, so the grid's kinds are read exactly as the store reads them. When nothing is dropped the
    served value is returned unchanged."""
    from nirmaan_stack.services.boq_rate_master import catalogue_lists, catalogue_values

    items, _configs = catalogue_lists._read(discipline)
    kept = _items_without_cost(discipline, items)
    if len(kept) == len(items) or not isinstance(stored_config, dict):
        return item_values
    return catalogue_values.category_item_values(stored_config, catalogue_lists.index_items(kept))


def _serve_category_config(row):
    """CAT-1 (owner 2026-11-24 19:35 / 2026-11-26 00:06): THE SERVED READ POINT -- the catalogue lists rebuilt from the live
    catalogue and the wording placeholders filled, through the ONE merge (`catalogue_lists.serve_config`; stamp checked at most
    once a minute per worker). It is the LAST step on the served object: a role-based filter (the BCS lane's cost withholding)
    runs BEFORE this call. The panel, the Calculator, Rate Master, the rules page and the server pricing step all read here."""
    from nirmaan_stack.services.boq_rate_master import catalogue_lists

    row["config"] = catalogue_lists.serve_config(row.get("discipline"), row.get("config"), fresh=False)
    # CAT-3 (owner 2026-11-26 00:06, R7; QR-C-P2 (a)): BESIDE the config, never inside it -- every value the category's active
    # items carry, per attribute (brand read from the row), for the Rate Master Add-row lists. Adds no other key.
    row["item_values"] = catalogue_lists.served_item_values(row.get("discipline"), row.get("category_id"), fresh=False)
    return row


def _serve_items(rows):
    """CAT-3 (owner 2026-11-26 00:11 / 01:16, R1 / R3): THE SERVED ITEMS' LAST STEP -- each item gains `labels` and
    `label_flags`, computed from its own kind and attributes by the ONE label rule (`catalogue_labels.attach`); nothing is
    stored. It works on the rows it is handed and adds no other key, so a role-based filter that runs BEFORE it (the BCS
    lane's cost withholding) needs no change and nothing it removed comes back."""
    from nirmaan_stack.services.boq_rate_master import catalogue_labels

    return catalogue_labels.attach(rows)


# ══════════════════════════════════════════════════════════════════════════════════════
# RM-3: the suggest-run skeleton (CLONED from api/boq/wizard/classify.py) + run read +
# telemetry write. The extraction itself lives in services/boq_rate_master/extraction.py;
# this file is the thin orchestration (start the background operation -> its work returns the
# run's outcome as the operation's result; ADR 0047, #1667), the active-run read, and the
# fire-and-forget Use-telemetry insert.
# ══════════════════════════════════════════════════════════════════════════════════════

from nirmaan_stack.services import background_ops, operation_marker  # noqa: E402

from nirmaan_stack.services.boq_rate_master import extraction  # noqa: E402
from nirmaan_stack.services.boq_rate_master import loader  # noqa: E402  (RM-4a: reuse _canonicalize_attributes)
from nirmaan_stack.services.boq_rate_master import freeze  # noqa: E402  (deployment freeze guard)
from nirmaan_stack.services.boq_rate_master import spec_reader  # noqa: E402  (slice 1c: item text -> attributes)
from nirmaan_stack.services.boq_rate_master import csv_exporter  # noqa: E402  (12c FINISH: the computed cladding projection)
from nirmaan_stack.services.boq_suggest_store import store as suggest_store  # noqa: E402  (SRS-1: the Suggest run store)
from nirmaan_stack.services.boq_suggest_store import rates as suggest_rates  # noqa: E402  (SRS-2: the stored rows' rates)
from nirmaan_stack.api.boq.wizard import pricing  # noqa: E402  (D8 gate reuse; import UP api->api)
from nirmaan_stack.services.boq_category import persist  # noqa: E402  (the merged-row rule, spec #1773)

RUN_DOCTYPE = "BoQ Rate Suggestion Run"
EVENT_DOCTYPE = "BoQ Rate Suggestion Event"
_BOQ_SHEET = "BoQ Sheet"

_S_MARKER_PREFIX = "boq_suggest_marker"
OPERATION_KIND = "boq_rate_suggest"

# ── The suggest run's THREE clocks, and why they are DERIVED from one another ────────
#
# A real sheet needs ~75s per 20-row AI batch, so a 193-row sheet is ~16 batches ~= 1200s.
# The RQ job timeout was 600s, and rq's monitor SIGKILLs the work horse at timeout + 60s --
# a HARD kill, so `_suggest_worker`'s `except Exception` never runs: the run doc stays at
# status="running" forever, no terminal payload is published, and the editor's progress modal
# spins with no way out. Measured on prod 2026-09-08: sixteen consecutive runs on one sheet,
# every one killed at exactly 660s having checkpointed 123 of 193 rows.
#
# ⚠️ THE THREE MUST MOVE TOGETHER, and the ORDER is the invariant (pinned by test):
#     job timeout  <  stale threshold  <  marker TTL
#   * _STALE_SUGGEST_SECONDS is the "a run is already in progress" guard. Below the job
#     timeout it declares a LIVE run dead and lets a SECOND worker start on the same sheet --
#     two runs, double the AI spend. It must clear the RQ job timeout AND rq's 60s kill grace. It
#     counts from the RQ job's start of running, never from its queueing (#1660).
#   * The marker's TTL is operation_marker.CLAIM_TTL_SEC (a day): it must outlast the queue wait
#     and the run, or a second start slips in while the first still runs. The progress bar no
#     longer lives in the marker: it is the operation's own record (#1667).
# Raising the timeout alone is what WAKES the stale-guard bug, which is why it is derived here
# rather than left as an independent literal.
_SUGGEST_JOB_TIMEOUT_SEC = 3600
_RQ_KILL_GRACE_SEC = 60  # rq's monitor_work_horse kills at job.timeout + 60
_STALE_SUGGEST_SECONDS = _SUGGEST_JOB_TIMEOUT_SEC + _RQ_KILL_GRACE_SEC + 240


# ── The "already running?" marker (per (boq, sheet_name)) ───────────────────────────
def _s_marker_key(boq, sheet_name):
    return f"{_S_MARKER_PREFIX}::{boq}::{sheet_name}"


def _s_set_marker(boq, sheet_name, job_id, user):
    """Claim the marker for `job_id`: set only when no marker is there (operation_marker.claim). True when set."""
    return operation_marker.claim(
        _s_marker_key(boq, sheet_name),
        {"job_id": job_id, "enqueued_at": frappe.utils.now(), "user": user},
    )


def _s_get_marker(boq, sheet_name):
    return frappe.cache().get_value(_s_marker_key(boq, sheet_name))


def _s_maybe_self_heal(boq, sheet_name, marker):
    """'running' | 'cleared' | 'cleared_stale' -- classify._maybe_self_heal's rule (operation_marker.heal)."""
    return operation_marker.heal(_s_marker_key(boq, sheet_name), marker, _STALE_SUGGEST_SECONDS)


def _resolve_committed_version(boq, sheet_name):
    """Current committed sheet's commit_version, or None when not committed. sheet_name VERBATIM #152."""
    rows = frappe.get_all(
        _BOQ_SHEET,
        filters={"boq": boq, "sheet_name": sheet_name, "is_current": 1},
        fields=["commit_version"],
    )
    return rows[0]["commit_version"] if rows else None


def _guard_suggest_gate(boq, sheet_name, committed_version):
    """The D8 chain, re-checked SERVER-SIDE at the endpoint (the client mirror is UX only):
    committed + not locked + formulas complete + category gate open. Throws on any failure so a
    direct API call cannot bypass the same gate rate writes obey."""
    if pricing._get_sheet_is_locked(boq, sheet_name, committed_version):
        frappe.throw("Sheet is locked / read-only.", title="Locked")
    if not pricing._sheet_formulas_complete(boq, sheet_name, committed_version):
        frappe.throw("Declare amount formulas first.", title="Formulas incomplete")
    if not pricing._categories_gate_ok(boq, sheet_name, committed_version):
        frappe.throw("Every eligible row needs a category first.", title="Category gate")


# ══════════════════════════════════════════════════════════════════════════════════════
# SELECTED-ROW RUNS (only_rows) -- scope the PROCESSING, never the population.
#
# ⚠️ THE INVERSION, recorded so it is never re-derived the short way. The natural
# implementation -- narrowing assemble_population to the ticked rows -- is the DESTRUCTIVE
# one: population_rows then equals the ticked set, `complete` evaluates True, `active` flips
# to 1, the prior run is deactivated, and the new active run contains ONLY those rows. Every
# unselected row silently loses its extraction, its badge and its "Use this value". The other
# naive shape (filter the processed rows but leave the population whole) ends status=partial /
# active=0, is never adopted by the editor, and offers a "Resume" that would re-extract the
# whole sheet -- exactly what this feature exists to prevent.
#
# The correct shape, and the only one implemented here:
#   * assemble_population is UNTOUCHED -- population_rows is ALWAYS the whole sheet, so it
#     stays the completeness yardstick (extraction.run_extraction:1041 relies on this).
#   * run_extraction gains an `only_rows` PROCESSING filter (positive polarity).
#   * the run doc is a NEW document SEEDED with the prior active run's untouched rows, carried
#     across byte-identically, so `complete` is reached honestly and the supersede is safe.
# ══════════════════════════════════════════════════════════════════════════════════════


def normalize_only_rows(raw):
    """`only_rows` -> a sorted list of unique ints, or None when ABSENT/EMPTY.

    POSITIVE POLARITY, deliberately: a tick box says "DO THESE". `skip_rows` (the SR-1 resume
    lever) says "don't do these" and is derived server-side from a done-marker; inverting a tick
    set on the client would force the client to reproduce the server's population definition,
    which is precisely the fifth-definition drift this slice avoids.

    An ABSENT or EMPTY value returns None, which every downstream branch reads as "whole sheet",
    so the unscoped path stays byte-identical to pre-slice behaviour. Accepts a JSON string (the
    shape frappe-react-sdk posts), a list, or a single scalar. A non-integer member is a hard
    error -- silently dropping one would run fewer rows than the confirmation named. Pure.
    """
    if raw is None or raw == "":
        return None
    # Only a STRING is JSON. _parse_json would hand a bare int straight to json.loads and raise a
    # TypeError instead of the named "not a row number" error this function promises.
    value = _parse_json(raw, None) if isinstance(raw, str) else raw
    if value is None or value == "" or (isinstance(value, (list, tuple, set)) and not value):
        return None
    if not isinstance(value, (list, tuple, set)):
        value = [value]
    out = set()
    for item in value:
        try:
            out.add(int(item))
        except (TypeError, ValueError):
            frappe.throw(
                f"Selected row '{item}' is not a row number.", title="Bad selection"
            )
    return sorted(out) or None


def _population_rows(boq, sheet_name):
    """The excel_row set the suggest run ACCEPTS -- assemble_population's own output, read (never
    re-derived). This is the ONE server definition the tick boxes follow; the editor's badge set
    (rate-editable) is deliberately WIDER and must never be used for selection."""
    return set(_population_categories(boq, sheet_name))


def _population_categories(boq, sheet_name):
    """SLICE SR-1: the same population as `_population_rows`, with each row's category -- {excel_row: category_id} --
    so `get_active_suggestion_run` reads the population ONCE for both `eligible_rows` and `never_read_rows`."""
    _cv, rows = extraction.assemble_population(boq, sheet_name)
    return {int(r["excel_row"]): (r.get("category_id") or "") for r in rows}


def _carry_source_run(boq, sheet_name, committed_version):
    """The run a SCOPED pass carries its untouched rows forward from: the sheet's single active
    run, pinned to the CURRENT committed version and genuinely COMPLETE. Returns the row dict or
    None.

    Version-pinned for the same reason the resume is: a run made against an earlier committed
    version describes rows that may since have changed, so carrying it forward would launder stale
    values into a document that claims to describe the current sheet."""
    rows = frappe.get_all(
        RUN_DOCTYPE,
        filters={"boq": boq, "sheet_name": sheet_name, "active": 1},
        fields=["name", "run_id", "status", "committed_version", "results", "attempted_rows"],
        order_by="creation desc",
        limit=1,
    )
    if not rows:
        return None
    run = rows[0]
    if run.get("committed_version") != committed_version:
        return None
    if (run.get("status") or "complete") != "complete":
        return None
    return run


def _selected_carry_source(boq, sheet_name, committed_version):
    """SLICE SR-1 (owner 2026-11-17 13:09 / QR-1 "option a" / QR-2 Q3 (a)) -- what a SELECTED-ROW pass carries its
    untouched rows forward from, and which kind of source it is:

        ("live", run)    the sheet's COMPLETE active run at the current committed version (`_carry_source_run`);
        ("partial", run) else the newest PARTIAL run at the current version -- a selected run on a sheet whose only
                         run is a halted one keeps the rows that run already read (QR-2 Q3 (a): nothing already
                         paid for is lost);
        (None, None)     else a FIRST run: it starts empty and reads ONLY the selected rows (13:09 / QR-1 (a)).

    Version-pinned like `_carry_source_run`: a run made against an earlier committed version is never carried.
    The row dicts hold `results` and `attempted_rows` (the carry and the unread count both read them)."""
    live = _carry_source_run(boq, sheet_name, committed_version)
    if live:
        return "live", live
    rows = frappe.get_all(
        RUN_DOCTYPE,
        filters={"boq": boq, "sheet_name": sheet_name, "status": "partial",
                 "committed_version": committed_version},
        fields=["name", "run_id", "status", "committed_version", "results", "attempted_rows"],
        order_by="creation desc",
        limit=1,
    )
    if rows:
        return "partial", rows[0]
    return None, None


def _guard_only_rows(boq, sheet_name, cv, only, resume_run_id):
    """Everything a SELECTED-ROW run must satisfy before a single token is spent. Throws with a
    named, actionable message on each failure; returns nothing.

    REJECT, not ignore (owner choice, recorded): a row the client sends that is not in the real
    population means the client's eligible set is STALE -- someone re-classified, or the category
    gate moved -- and the confirmation the user just accepted named a count that is no longer
    true. Running the survivors would honour a number nobody agreed to. Refusing is loud,
    cheap and recoverable (reload, re-tick); silently dropping is the failure mode this whole
    slice exists to remove."""
    if resume_run_id:
        frappe.throw(
            "A resume continues a halted run's own pending rows, so it cannot also take a row "
            "selection. Resume the partial run, or start a fresh selected-row run.",
            title="Resume and selection are exclusive",
        )

    # AI must be ON. A scoped pass with AI off returns BLANK attributes for every selected row
    # (extraction fails closed) AND would stamp ai_status="disabled" onto a document whose carried
    # rows were extracted with AI on -- mislabelling the whole document. Refuse before that.
    from nirmaan_stack.api.boq.wizard.ai_settings import (
        get_boq_ai_api_key,
        get_boq_ai_settings,
    )

    if not get_boq_ai_settings().get("enabled") or not get_boq_ai_api_key():
        frappe.throw(
            "AI extraction is off, so a selected-row run would blank the rows you picked. "
            "Turn AI on in Settings first.",
            title="AI is off",
        )

    # SLICE SR-1 (owner 2026-11-16 10:34 / 2026-11-17 13:09): NO "nothing to carry forward" refusal any more. A FIRST
    # run may be a selected-row run -- it reads only the selected rows and carries nothing (_selected_carry_source).

    # A MERGED ROW (spec #1773) is refused in its own words, before the population check: its rate
    # lives on its top row, so "reload and re-tick" would not help -- the tick itself is wrong.
    merged = _merged_tops(boq, sheet_name, cv, only)
    if merged:
        frappe.throw(
            " ".join(f"Row {row} is merged with row {top} in the client's file. Price it on row {top}."
                     for row, top in sorted(merged.items()))
            + " Untick the merged rows and try again.",
            title="Merged rows",
        )

    population = _population_rows(boq, sheet_name)
    unknown = sorted(set(only) - population)
    if unknown:
        shown = ", ".join(str(x) for x in unknown[:10])
        more = f" (and {len(unknown) - 10} more)" if len(unknown) > 10 else ""
        frappe.throw(
            f"These rows are not part of this sheet's suggestion population: {shown}{more}. "
            "The sheet may have been re-classified since you picked them -- reload and try again.",
            title="Rows not eligible",
        )


def _merged_tops(boq, sheet_name, cv, rows):
    """{excel_row: its top row} for the merged rows among `rows` of the committed sheet at version `cv`, by the
    merged-row rule (persist.merged_into_row_by_node)."""
    sheet_doc = frappe.db.get_value(
        _BOQ_SHEET, {"boq": boq, "sheet_name": sheet_name, "commit_version": cv, "is_current": 1}, "name"
    )
    if not sheet_doc:
        return {}
    row_by_node = dict(frappe.get_all(
        "BOQ Nodes",
        filters={"boq": boq, "sheet": sheet_doc, "is_current": 1, "source_row_number": ["in", list(rows)]},
        fields=["name", "source_row_number"],
        as_list=True,
    ))
    return {row_by_node[name]: top for name, top in persist.merged_into_row_by_node(row_by_node).items()}


# ── Run skeleton ────────────────────────────────────────────────────────────────────
@frappe.whitelist(methods=["POST"])
def start_suggest(boq=None, sheet_name=None, resume_run_id=None, only_rows=None, op_id=None):
    """Start a rate-suggestion (attribute extraction) run for one committed sheet as a background
    operation (ADR 0047, #1667). Returns at once with the operation's status record; the screen
    follows it with `api/background_ops.get_status(op_id)`. `op_id` is the browser-made id (a
    lowercase UUID); the same user repeating it gets the existing record and nothing is queued
    again. The finished record's `result` is the run's outcome (`_suggest_worker`), carrying SR-1's
    reply keys `only_rows`, `scoped_row_count` and `resumed_run_id`; a run that stops unexpectedly
    ends the operation failed, in the run's own words. Refused while this sheet already has a
    suggest queued or running (the per-sheet marker, claimed before the operation is queued,
    #1660). Re-checks the D8 gate server-side. URL:
    /api/method/nirmaan_stack.api.boq.rate_master.start_suggest

    SR-1 resume: pass `resume_run_id` to CONTINUE an existing partial run instead of starting a new
    one. The resume fills only the rows that run has not attempted and completes the SAME run doc
    (same run_id) -- it never spawns a second run. The D8 gate and the committed-version keying are
    re-checked here exactly as for a fresh run, so a partial whose sheet has since been re-committed
    is refused rather than resumed against rows that may have changed.

    SELECTED-ROW runs: pass `only_rows` (a list of excel row numbers, or its JSON string) to
    re-extract JUST those rows. Every other row is carried forward BYTE-IDENTICALLY from the
    sheet's current active run into a NEW document -- see _open_run_doc. ABSENT or EMPTY
    `only_rows` behaves exactly as before this slice: a whole-sheet run, no carry-forward, no
    extra query. `only_rows` is validated against assemble_population here and REJECTED (never
    silently narrowed) if it names a row the run does not accept.
    """
    _require_login()
    earlier = background_ops.started_before(op_id)
    if earlier:
        return earlier
    if not boq:
        frappe.throw("boq is required.", title="Missing field: boq")
    if not frappe.db.exists("BOQs", boq):
        frappe.throw(f"BOQs '{boq}' not found.", title="Not found")
    if not sheet_name:
        frappe.throw("sheet_name is required.", title="Missing field: sheet_name")

    cv = _resolve_committed_version(boq, sheet_name)
    if cv is None:
        frappe.throw(f"No current committed sheet '{sheet_name}' for this BoQ.", title="Sheet not committed")
    _guard_suggest_gate(boq, sheet_name, cv)

    # Normalise FIRST: an empty selection is indistinguishable from none, and both mean
    # "whole sheet" -- so the guards below never run on the unscoped path (G6).
    only = normalize_only_rows(only_rows)
    if only is not None:
        _guard_only_rows(boq, sheet_name, cv, only, resume_run_id)
        # SLICE SR-1 (owner QR-1 "option a", 2026-11-17 14:33): a selected-row run reads ONLY the selected rows. The
        # 12e-5b auto-add of never-read rows (2026-10-15, 9311c83a9) is RETIRED; those rows stay unread and the
        # confirmation names them for information only (get_active_suggestion_run `never_read_rows`).

    if resume_run_id:
        _validate_resume_target(boq, sheet_name, cv, resume_run_id)

    # Claim the marker BEFORE the operation is queued (#1660): set only when absent, so of two starts that both read
    # "no marker" only one queues. The marker names the operation id, which is also its raw rq job id
    # (background_ops.start queues the wrapper with job_id=op_id) and a fresh run's run_id.
    marker = _s_get_marker(boq, sheet_name)
    if (marker and _s_maybe_self_heal(boq, sheet_name, marker) == "running") or not _s_set_marker(
        boq, sheet_name, op_id, frappe.session.user
    ):
        frappe.throw(
            "A suggestion run is already in progress for this sheet. Wait for it to finish.",
            title="Suggest in progress",
        )
    # Queued once this request commits (the work reads only committed rows). A start whose queue call fails ends its
    # operation failed; its marker then names an RQ job that was never queued, which the next start heals after
    # operation_marker.ENQUEUE_GRACE_SEC.
    return background_ops.start(
        OPERATION_KIND,
        "nirmaan_stack.api.boq.rate_master._suggest_worker",
        op_id=op_id,
        timeout=_SUGGEST_JOB_TIMEOUT_SEC,
        boq=boq,
        sheet_name=sheet_name,
        resume_run_id=resume_run_id,
        only_rows=only,
    )


def _validate_resume_target(boq, sheet_name, cv, resume_run_id):
    """A resume target must exist, belong to THIS sheet, still be partial, and be pinned to the
    sheet's CURRENT committed version. Anything else throws -- a resume must never write into a
    completed run, another sheet's run, or a version whose rows may have changed underneath it."""
    rows = frappe.get_all(
        RUN_DOCTYPE,
        filters={"boq": boq, "sheet_name": sheet_name, "run_id": resume_run_id},
        fields=["name", "status", "committed_version"],
        limit=1,
    )
    if not rows:
        frappe.throw(
            f"No suggestion run '{resume_run_id}' found for this sheet.", title="Run not found"
        )
    run = rows[0]
    if (run.get("status") or "") != "partial":
        frappe.throw(
            f"That suggestion run is '{run.get('status') or 'unknown'}', not a partial run, so there is nothing to resume.",
            title="Not resumable",
        )
    if run.get("committed_version") != cv:
        frappe.throw(
            "That partial run was made against an earlier committed version of this sheet. "
            "Start a fresh suggestion run instead.",
            title="Version moved on",
        )


# ── SR-1 run-doc lifecycle (the run doc IS the partial store) ───────────────────────
# Writes here use frappe.db.set_value(update_modified=False) rather than doc.save. That is safe
# and intentional for THIS doctype: BoQ Rate Suggestion Run is track_changes:0, so there is no
# Version audit to bypass (unlike the rate-master editing endpoints, where set_value is FORBIDDEN
# precisely because it would skip the audit). set_value also keeps a per-batch checkpoint cheap.
def _open_run_doc(boq, sheet_name, cv, job_id, user, resume_run_id, only_rows=None):
    """Resolve the run doc a pass will write into: either the partial being RESUMED (same doc, same
    run_id -- never a second doc) or a freshly created one at status=running / active=0.

    Returns (run_name, run_id, prior_results, prior_attempted, scope).

    ⚠️ THE SCOPE IS RESOLVED HERE, AND ONLY HERE. `only_rows` is a REQUEST parameter: it dies with
    the request, so before it was persisted a resume had no idea the run had ever been scoped and
    silently fell back to the population. `scope` is therefore:
        a FRESH run   -> `only_rows` (persisted to `scope_rows` for the resume that may follow)
        a RESUME      -> whatever `scope_rows` holds on the document being resumed
        whole-sheet   -> None, in both cases, and everything downstream is byte-identical to before
    `scope_rows` holds the rows STILL TO DO and shrinks as the run progresses, so the resume's work
    set and any pending count read the SAME value.

    ⚠️ CARRY-FORWARD (owner-ruled): a SELECTED-ROW pass (`only_rows`) seeds the NEW document with
    the sheet's current active run's rows, so the rows it does not touch survive into the document
    that supersedes it. NOTHING IS EDITED IN PLACE. The owner's reasoning, recorded so it is not
    re-litigated: a merged run's `run_at` and `ai_status` stop describing the rows and start
    describing the last touch, and the previous values are destroyed -- while this arc has
    repeatedly depended on comparing a row's before against its after. The rest of the module
    already works this way (committed sheets, category assignments, config revisions all supersede
    rather than mutate).

    ⚠️ BYTE-IDENTITY, not "still present". The carried rows are handed on as the EXACT objects
    parsed out of the prior document and are never re-derived -- `_corroborate` / `_row_result`
    run only for rows the pass actually extracts. Because the `results` column is postgres `json`
    (NOT `jsonb`, so submitted text is stored verbatim), every writer uses `json.dumps` with
    default separators, Python preserves parsed key order, and every write re-emits the array
    `sorted(...)` by excel_row, an untouched row's serialised text -- values, `confidence`,
    `corroborated` and critically `defaulted` -- comes out character-for-character identical.

    ⚠️ Carry-forward is scoped to `only_rows` DELIBERATELY. A whole-sheet run has no untouched
    rows to carry, and seeding one would change today's partial semantics (a halted whole-sheet
    run would silently inherit the old run's rows instead of reporting them pending). Absent
    `only_rows` this function is byte-identical to pre-slice behaviour."""
    if resume_run_id:
        rows = frappe.get_all(
            RUN_DOCTYPE,
            filters={"boq": boq, "sheet_name": sheet_name, "run_id": resume_run_id},
            fields=["name", "results", "attempted_rows", "scope_rows"],
            limit=1,
        )
        if rows:
            run = rows[0]
            frappe.db.set_value(
                RUN_DOCTYPE, run["name"],
                {"status": "running", "halt_reason": None},
                update_modified=False,
            )
            frappe.db.commit()
            # The resumed run's OWN scope. NULL/absent -> None -> a whole-sheet resume, which is
            # exactly the pre-slice path. A stored list (even an empty one) means SCOPED, and an
            # empty one must NOT collapse to None -- that would be the very fallback being fixed.
            stored_scope = _parse_json(run.get("scope_rows"), None)
            resumed_scope = (
                {int(x) for x in stored_scope} if isinstance(stored_scope, list) else None
            )
            return (
                run["name"], resume_run_id,
                _parse_json(run.get("results"), []),
                _parse_json(run.get("attempted_rows"), []),
                resumed_scope,
            )
        # The target vanished between the endpoint's validation and here -- fall through and start
        # a fresh run rather than losing the request entirely.

    # CARRY-FORWARD seed (selected-row runs only). Seeded AT INSERT so the document is never a
    # lie about what it holds: if this pass dies before its first checkpoint, the doc already
    # carries the rows it inherited (and stays active=0, so the prior run keeps serving the editor).
    carried_results, carried_attempted = [], []
    if only_rows:
        # SLICE SR-1: the live complete run, else the newest partial at this version (QR-2 Q3 (a)), else nothing -- a
        # FIRST selected run starts empty and its scope is just the selection.
        _kind, source = _selected_carry_source(boq, sheet_name, cv)
        if source:
            carried_results = _parse_json(source.get("results"), [])
            carried_attempted = _parse_json(source.get("attempted_rows"), [])

    run_id = resume_run_id or job_id or frappe.generate_hash(length=32)
    doc = frappe.new_doc(RUN_DOCTYPE)
    doc.boq = boq
    doc.sheet_name = sheet_name  # VERBATIM (#152)
    doc.committed_version = cv
    doc.run_id = run_id
    doc.status = "running"
    doc.ai_status = ""
    doc.results = serialize_run_results(carried_results) if carried_results else "[]"
    doc.attempted_rows = json.dumps(sorted(int(x) for x in carried_attempted)) if carried_attempted else "[]"
    # Persist the scope up front, so a halt at ANY point leaves a resumable record of it. NULL on a
    # whole-sheet run -- the column simply stays empty, exactly as for every pre-existing document.
    doc.scope_rows = json.dumps(sorted(int(x) for x in only_rows)) if only_rows else None
    doc.run_by = user
    doc.active = 0  # never supersede a prior COMPLETE run until this one completes
    doc.insert(ignore_permissions=True)
    frappe.db.commit()
    fresh_scope = {int(x) for x in only_rows} if only_rows else None
    return doc.name, run_id, carried_results, carried_attempted, fresh_scope


def serialize_run_results(rows):
    """THE single serialisation of a run's `results` array. Every writer goes through it.

    ⚠️ THIS FUNCTION IS THE BYTE-IDENTITY GUARANTEE, so its three properties are load-bearing and
    none may be "tidied":
      1. `json.dumps` with DEFAULT separators -- adding indent= or sort_keys= would re-emit every
         untouched row with the same VALUES but different TEXT, passing a "still present" check
         and failing byte-identity silently.
      2. sorted by excel_row -- so a carried row lands in the same position it occupied before, and
         a merge can never reorder the array.
      3. the row dicts are passed through UNTOUCHED -- never rebuilt, never re-derived. Python
         preserves the key order json.loads produced, so a parsed-then-redumped row emits its keys
         in the original order, floats round-trip through shortest-repr exactly, and the optional
         `defaulted` flag rides along inside the attribute cell it belongs to.
    The `results` column is postgres `json` (NOT `jsonb`), so the submitted text is stored verbatim
    and these three properties survive the round trip to disk. Pure -- unit-tested."""
    return json.dumps(sorted(rows, key=lambda r: int(r["excel_row"])))


def _write_run_progress(run_name, acc_results, acc_attempted, scope_pending=None):
    """One checkpoint: the rows so far + the done-marker, committed immediately.

    `scope_pending` is the scoped rows STILL TO DO after this batch (None on a whole-sheet run, which
    leaves `scope_rows` untouched -- a whole-sheet run never writes that column at all). Writing it
    per batch is what makes a halt at ANY point resumable to exactly the right remainder."""
    values = {
        "results": serialize_run_results(acc_results.values()),
        "attempted_rows": json.dumps(sorted(acc_attempted)),
    }
    if scope_pending is not None:
        values["scope_rows"] = json.dumps(sorted(scope_pending))
    frappe.db.set_value(RUN_DOCTYPE, run_name, values, update_modified=False)
    frappe.db.commit()


def _finalise_run(run_name, cv, ai_status, merged, acc_attempted, complete, halt_reason,
                  boq, sheet_name, scope_pending=None):
    """Terminal state for a pass. COMPLETE flips active=1 and supersedes the prior active run --
    that is the ONLY moment a run becomes the live one. A PARTIAL stays active=0, so the previously
    completed run remains what the editor reads.

    WHAT THE RUN-LEVEL FIELDS MEAN ON A SELECTED-ROW (partial-scope) RUN -- stated because a
    carry-forward document holds rows from more than one pass, and a field that quietly changed
    subject would be the silent regression this slice exists to prevent:

      * `run_at`   -- when THIS DOCUMENT's pass finished. It describes the document, NOT every row
                      in it: carried rows were extracted earlier, by the document this one
                      superseded. That prior document is retained (active=0) with its own run_at
                      intact, so the older timestamp is never destroyed -- which is exactly why the
                      owner ruled for a new document over an in-place merge.
      * `ai_status`-- the status of THIS pass's AI calls. It is honest for the rows this pass
                      extracted and says nothing about carried rows. A scoped run can only reach
                      here with AI ON (_guard_only_rows refuses otherwise), so it cannot stamp
                      "disabled" over a document whose carried rows were extracted with AI on.
      * `attempted_rows` -- the rows this DOCUMENT has results for (carried + newly extracted),
                      never "the rows this pass touched". That is the meaning both consumers
                      already require: the completeness test below, and the resume's skip set."""
    values = {
        "committed_version": cv,
        "ai_status": ai_status,
        "results": serialize_run_results(merged),
        "attempted_rows": json.dumps(sorted(acc_attempted)),
        "status": "complete" if complete else "partial",
        "halt_reason": None if complete else halt_reason,
    }
    # The scope a RESUME would honour. None on a whole-sheet run -> the column is never written, so
    # every whole-sheet document keeps exactly the shape it had before this slice.
    if scope_pending is not None:
        values["scope_rows"] = json.dumps(sorted(scope_pending))
    if complete:
        values["active"] = 1
        values["run_at"] = frappe.utils.now()
        for prior in frappe.get_all(
            RUN_DOCTYPE,
            filters={"boq": boq, "sheet_name": sheet_name, "active": 1},
            pluck="name",
        ):
            if prior != run_name:
                frappe.db.set_value(RUN_DOCTYPE, prior, "active", 0, update_modified=False)
    frappe.db.set_value(RUN_DOCTYPE, run_name, values, update_modified=False)


def pass_attempted_count(env):
    """How many rows THIS PASS attempted -- read from the envelope, never from the run document.

    ⚠️ THE DISTINCTION THIS EXISTS FOR. The payload's `attempted_count` is DOCUMENT-level
    (`len(acc_attempted)`): on a SCOPED run it is seeded with the carried run's rows, so it counts
    every row the document has results for. That is the right number for the completeness test and
    for the resume's skip set, and the WRONG number for "how much did this pass actually do" --
    on a halted scoped run `population - attempted` is 0, which reads as "nothing missed" when
    rows were in fact left unfinished.

    `env["attempted_rows"]` is this pass's own set (run_extraction builds it from the batches that
    returned), which is what makes the halted-scoped three-way split derivable:
        re-extracted    = this count
        carried forward = document rows - this count
        not reached     = the scope - this count

    "Attempted" is deliberate, and matches what `attempted_count` already means on the whole-sheet
    halt path: a row whose batch RETURNED counts even if the model answered null for it -- we asked.
    Only a row whose batch never completed stays pending.

    NOTE the fail-closed paths (AI disabled / no key) report every row as attempted, because they
    return a blank row for each. That is unchanged behaviour and cannot reach a SCOPED run at all --
    `_guard_only_rows` refuses one while AI is off. Pure -- unit-tested."""
    return len(env.get("attempted_rows") or [])


def run_is_complete(env, population, acc_attempted, scope):
    """SLICE SR-1 (recon D4 C4 "way 1", owner QR-1 (a)) -- does this pass make the run COMPLETE (= it becomes the live run)?

      * a WHOLE-SHEET pass, or the resume of one (`scope` is None): unchanged -- every population row attempted;
      * a SELECTED-ROW pass, or the resume of one: every row of ITS scope attempted BY THIS PASS (`env["attempted_rows"]`
        is the pass's own set). A carried row can never make a selected run complete by itself, and the rows nobody
        selected no longer hold it back -- before SR-1 a selected run could only complete on top of a run that had
        read every row, which is what kept a first run from being a selected one.
    `env["complete"]` (the extractor's own halt flag) still wins: a halted pass is never complete. A halted selected run
    stays partial and resumable exactly as before. Pure -- unit-tested."""
    if not bool(env.get("complete", True)):
        return False
    # an envelope WITHOUT the pass's own rows (older shape / test doubles) keeps the pre-SR-1 population test
    if scope is None or "attempted_rows" not in env:
        return not (set(population) - set(acc_attempted))
    return set(scope) <= {int(x) for x in env.get("attempted_rows") or []}


def _mark_run_failed(run_name, halt_reason):
    """An unexpected failure. The run KEEPS its checkpointed rows (active stays 0)."""
    frappe.db.set_value(
        RUN_DOCTYPE, run_name,
        {"status": "failed", "halt_reason": halt_reason},
        update_modified=False,
    )


def _start_match_after_suggest(boq, sheet_name, run_id, scope, resume_run_id):
    """DEV2-B4: hand a COMPLETE run to historical matching (api/boq/rate_match.start_after_suggest). None when the
    switch is OFF. NEVER raises and never touches this run: any failure is logged and Suggest carries on as before."""
    try:
        from nirmaan_stack.api.boq import rate_match
        return rate_match.start_after_suggest(
            boq, sheet_name, run_id, only_rows=sorted(scope) if scope is not None else None,
            resume_run_id=resume_run_id,
        )
    except Exception:  # noqa: BLE001
        frappe.log_error(title="BoQ match trigger failed", message=frappe.get_traceback())
        return None


def _switch_bcs_on_after_suggest(boq, sheet_name, committed_version, read_rows):
    """BCS-3S (owner R1, 21 Nov 13:31 "1 yes", 16:51 "all a"): when a finished Suggest run read at least one row the user
    filed as Electrical, BCS goes on for that sheet -- no click, no confirmation. True only when THIS call switched it on.

    `read_rows` is the pass's own `attempted_rows` (on a selected-rows run, the ticked rows; carried rows were not read).
    A row's category is the one the run reads (`extraction.assemble_population`, the same population the run took), and
    "Electrical" is the discipline name of the classifier's engine registry (`boq_category.engines`, the single source the
    product names its disciplines from) -- no literal list here. Writes only `BoQ Sheet.bcs_enabled`, through
    `bcs.enable_bcs_for_suggest` (no cost, R2), then commits once. NEVER raises: a refusal (a sheet locked while the run
    worked) or any error is rolled back, logged once, and the run's own outcome is untouched."""
    try:
        read = {int(x) for x in read_rows or []}
        if not read:
            return False
        from nirmaan_stack.services.boq_category import engines

        electrical = (engines.get_engine("electrical") or {}).get("discipline")
        _cv, population = extraction.assemble_population(boq, sheet_name)
        if not electrical or not any(
            int(r["excel_row"]) in read and r.get("discipline") == electrical for r in population
        ):
            return False
        from nirmaan_stack.api.boq.wizard import bcs

        if not bcs.enable_bcs_for_suggest(boq, sheet_name, committed_version):
            return False
        frappe.db.commit()
        return True
    except Exception:  # noqa: BLE001 -- the switch-on is a side effect: it must never fail the run
        try:
            frappe.db.rollback()
        except Exception:  # noqa: BLE001
            pass
        frappe.log_error(title="BoQ suggest: BCS not switched on", message=frappe.get_traceback())
        return False


def _suggest_worker(boq=None, sheet_name=None, resume_run_id=None, only_rows=None):
    """The suggest operation's work (runs as its owner, under `background_ops.run`; #1667): run
    extraction, WRITE the Suggestion Run doc (prior active -> active=0) at terminal SUCCESS, commit,
    queue the match after a COMPLETE run, and return the run's outcome as the operation's result.
    On an unexpected failure the run is marked failed (its checkpoints kept) and the work raises
    with that reason, so the operation ends failed in those words; past its RQ time limit it ends in the
    operation's own time-limit words instead (#1795), its checkpoints kept the same way. The per-sheet marker is released
    either way, but only while it still names this operation: a duplicate ending late frees nothing."""
    # A FRESH run's run_id is this operation's id. Read from the operation itself, never from the
    # per-sheet marker, which a later start may have claimed since.
    op_id = getattr(frappe.local, "background_op_id", None)
    user = frappe.session.user

    def _progress(done, total):
        # Into this operation's own record (the screen's bar reads `detail`).
        background_ops.set_row_progress(done, total)

    run_name = None
    run_id = None
    try:
        cv = _resolve_committed_version(boq, sheet_name)
        # SR-1: the RUN DOC IS THE PARTIAL STORE. Resolve (resume) or create it UP FRONT at
        # status=running / active=0, so every checkpoint has somewhere durable to land. active=0
        # is load-bearing: a running or partial run must NEVER supersede a prior COMPLETE run --
        # get_active_suggestion_run keeps returning the good one until this one truly completes.
        run_name, run_id, prior_results, prior_attempted, scope = _open_run_doc(
            boq, sheet_name, cv, op_id, user, resume_run_id, only_rows=only_rows
        )

        acc_results = {int(r["excel_row"]): r for r in prior_results}
        acc_attempted = set(prior_attempted)

        # SELECTED-ROW scoping. `scope` is the positive set this pass must process.
        #
        # ⚠️ The skip set must EXCLUDE the scope, or nothing runs. On a scoped pass acc_attempted
        # is seeded with the CARRIED run's attempted rows -- which already contains the selected
        # rows, because the carry source is a COMPLETE run. Passing it straight through as
        # skip_rows (the pre-slice behaviour) would skip precisely the rows the user ticked.
        # Subtracting the scope is what makes "re-run these" mean re-run rather than no-op.
        #
        # A RESUME of a halted scoped run passes no scope and needs no special case: its
        # acc_attempted holds the carried rows plus whatever the halted pass finished, so
        # population - attempted resolves to exactly the selected rows still pending.
        # `scope` now comes from _open_run_doc: `only_rows` on a fresh run, the PERSISTED scope on a
        # resume, None for whole-sheet in both cases. It is NOT re-derived from `only_rows` here --
        # that is precisely what made a resume forget it had ever been scoped.
        pending_skip = (acc_attempted - scope) if scope is not None else acc_attempted

        def _checkpoint(row_results, attempted_now):
            """Persist one completed batch. This is the whole point of SR-1: the work survives a
            later halt, a crash, or the RQ job timeout."""
            for row in row_results:
                acc_results[int(row["excel_row"])] = row
            acc_attempted.update(int(x) for x in attempted_now)
            # SCOPE SHRINK: what remains of this run's scope after the batch. None on a whole-sheet
            # run, which leaves scope_rows untouched (byte-identical to before this slice).
            _write_run_progress(
                run_name, acc_results, acc_attempted,
                scope_pending=(scope - {int(x) for x in attempted_now}) if scope is not None else None,
            )

        # SRS-1: the Suggest run store for this pass -- each row the AI reads is kept (input, raw reply, final values).
        # It never raises and never touches the run (services/boq_suggest_store/store.py).
        store = suggest_store.SuggestPass.open(
            suggestion_run=run_name, run_id=run_id, boq=boq, sheet_name=sheet_name, committed_version=cv,
            user=user, kind=suggest_store.pass_kind(resume_run_id, scope),
        )
        env = extraction.run_extraction(
            boq, sheet_name,
            progress_cb=_progress,
            checkpoint_cb=_checkpoint,
            skip_rows=sorted(pending_skip),
            only_rows=sorted(scope) if scope is not None else None,
            store_cb=store.on_batch,
        )
        cv = env["committed_version"]
        ai_status = env["ai_status"]

        # Fold in whatever the envelope reports (covers the fail-closed paths, which do not
        # checkpoint because they never enter the batch loop).
        for row in env["results"]:
            acc_results[int(row["excel_row"])] = row
        acc_attempted.update(int(x) for x in env.get("attempted_rows") or [])

        # `complete` DEFAULTS TO TRUE for an envelope that predates SR-1's additive keys, so any
        # caller (or test double) still producing the old shape keeps the old terminal-success
        # behaviour rather than being silently downgraded to a partial. run_extraction itself
        # always sets it explicitly.
        population = {int(x) for x in env.get("population_rows") or []}
        complete = run_is_complete(env, population, acc_attempted, scope)
        merged = [acc_results[k] for k in sorted(acc_results)]

        _finalise_run(
            run_name, cv, ai_status, merged, acc_attempted,
            complete=complete, halt_reason=env.get("halt_reason"), boq=boq, sheet_name=sheet_name,
            scope_pending=(
                scope - {int(x) for x in env.get("attempted_rows") or []}
            ) if scope is not None else None,
        )
        if not complete:
            # A graceful halt must still leave an OPERATOR trail. The pricer sees halt_reason; this
            # records the provider's own error text, which would otherwise be lost precisely because
            # the halt is handled instead of raised.
            frappe.log_error(
                title="BoQ suggest run halted (partial saved)",
                message=(
                    f"boq={boq} sheet={sheet_name} run_id={run_id}\n"
                    f"terminal={env.get('halt_terminal')}\n"
                    f"reason={env.get('halt_reason')}\n"
                    f"detail={env.get('halt_detail')}\n"
                    f"attempted={len(acc_attempted)} of population={len(population)}"
                ),
            )

        frappe.db.commit()  # the operation reads "finished" only after this commit
        store.finish(model=env.get("model"), ai_status=ai_status, run_status="complete" if complete else "partial",
                     halt_reason=env.get("halt_reason"))  # SRS-1: after the run's commit; never raises
        # SRS-2: the pass's stored rows get their suggested rates in a follow-up job (complete OR halted; only when the
        # pass wrote rows). Queued after the commit above; never raises and never touches the run.
        suggest_rates.queue_after_pass(store)
        # BCS-3S (owner R1): a COMPLETE run whose model read at least one row filed as Electrical switches BCS on for this
        # sheet, after the run's own commit above and before the result is published. It can never fail the run.
        bcs_switched_on = complete and ai_status == "ran" and _switch_bcs_on_after_suggest(
            boq, sheet_name, cv, env.get("attempted_rows")
        )
        # BCS-4 (owner R-BCS-140, replacing R-BCS-45): the rows this pass's model read -- complete or partial -- take the run's
        # own output: their saved rate-helper edits are superseded (kept as history). A fail-closed pass read nothing. Never
        # fails the run (the helper rolls back and logs).
        if ai_status == "ran":
            from nirmaan_stack.api.boq.wizard.helper_edits import supersede_edits_for_rows

            supersede_edits_for_rows(boq, sheet_name, env.get("attempted_rows"), cv)
        payload = {
            "status": "success" if complete else "partial",
            "boq": boq,
            "sheet_name": sheet_name,
            "committed_version": cv,
            "run_id": run_id,
            "ai_status": ai_status,
            "run_status": "complete" if complete else "partial",
            "results": merged,
            "attempted_count": len(acc_attempted),
            "population_count": len(population) or len(acc_attempted),
            "halt_reason": env.get("halt_reason"),
            # How many rows THIS pass was scoped to (None on a whole-sheet run), so the editor can
            # report "4 rows re-extracted" rather than implying the whole sheet was re-rolled.
            "scoped_row_count": len(scope) if scope is not None else None,
            # How many rows THIS pass attempted. ADDITIVE and PURELY INFORMATIONAL -- nothing on the
            # server reads it; it exists so a HALTED SCOPED run can report all three counts instead
            # of degrading to "the split is unknown". See pass_attempted_count for why the
            # document-level `attempted_count` cannot answer that question.
            "pass_attempted_count": pass_attempted_count(env),
            # SLICE SR-1 C10: a FRESH selected run that carried nothing = a FIRST selected run, so the editor says "N rows
            # read. M rows on this sheet have not been read yet." instead of "re-extracted". ADDITIVE; informational.
            "first_selected_run": bool(scope is not None and not resume_run_id and not prior_results),
            # SR-1's reply keys (#1667): what start_suggest used to echo, now in the operation's result. The ACCEPTED
            # selection (so the caller can prove the server agreed with its ticks) and the run a resume continued.
            "only_rows": sorted(int(x) for x in only_rows) if only_rows else None,
            "resumed_run_id": resume_run_id or None,
        }
        if bcs_switched_on:
            # BCS-3S: ONLY when THIS run switched BCS on; the completion message then adds "BCS is switched on for this
            # sheet." (RateSuggestProgressModal.suggestBcsLine). Absent on every other run.
            payload["bcs_switched_on"] = True
        # DEV2-B4 SEQUENCE (owner G1): historical matching follows a COMPLETE run -- after the commit above, outside
        # this run's transaction, as its own background operation. Switch OFF -> None and the payload is untouched.
        if complete:
            match = _start_match_after_suggest(boq, sheet_name, run_id, scope, resume_run_id)
            if match is not None:
                payload["match"] = match
    except Exception as exc:
        # Roll back FIRST: after a database error the transaction is aborted, and the Error Log write, the
        # failed mark below would fail with it (#1657). The rollback discards only
        # the uncommitted work since the last checkpoint; every checkpoint was committed as it was taken, so
        # the run keeps its rows, is marked failed, and stays resumable. A rollback that fails (dead connection)
        # must not skip the log and the failed outcome.
        try:
            frappe.db.rollback()
        except Exception:  # noqa: BLE001
            pass
        timed_out = isinstance(exc, JobTimeoutException)
        traceback = None if timed_out else frappe.get_traceback()
        halt_reason = "The suggestion run stopped unexpectedly. Anything already extracted was kept."
        if run_name:
            _mark_run_failed(run_name, halt_reason)
        if timed_out:
            frappe.db.commit()
            # #1795: the operation ends in its own time-limit words (background_ops), as classify and parse do.
            raise
        frappe.log_error(title="BoQ suggest worker failed", message=traceback)
        frappe.db.commit()
        # The operation ends failed in the run's own words (background_ops.run reads a ValidationError's text).
        raise frappe.ValidationError(halt_reason) from None
    finally:
        operation_marker.release_own(_s_marker_key(boq, sheet_name))
    return payload


def _partial_is_superseded(boq, sheet_name, committed_version, created_at, partial=None):
    """Has some LATER run already completed the work this partial left pending?

    SLICE SR-1 (recon D4 C5 + owner QR-1 Q1 (a), 2026-11-17 20:17). Since SR-1 a SELECTED-ROW run completes on its own
    selection (`run_is_complete`), so "a later complete run exists" no longer means "every row was read". TRUE iff a
    run for the same sheet at status="complete", at the SAME committed_version, created more recently than this
    partial, EITHER
      (C5)  attempted every row the partial still had pending (its stored `scope_rows`, else population - attempted),
      OR (Q1 (a)) holds every row the partial read -- it carried them forward (QR-2 Q3 (a)), so the partial's work is
            in the live run and its Resume strip must go: resuming would make the OLD run live and push the newer one
            off the page. The partial's unread rows then show as "not read yet" in the confirm box like any other.
    `partial` is the partial's row dict (`attempted_rows`, `scope_rows`). Without it (a caller that has none) the
    pre-SR-1 rule applies: any newer complete run at the same version.

    ⚠️ BEFORE SR-1 the rule was "a newer complete run settles it", because `complete` then meant EVERY POPULATION ROW
    WAS ATTEMPTED (a selected-row run could not complete on a subset). A whole-sheet complete run still covers every
    pending row, so the old cases keep their answer under the new rule.

    ⚠️ SAME committed_version IS LOAD-BEARING. A complete run at a DIFFERENT version says nothing
    about this partial -- its rows may have changed underneath -- which is the same reason
    `_validate_resume_target` pins the version before allowing a resume at all.

    ⚠️ NEWER-THAN, NOT MERELY "A COMPLETE RUN EXISTS". A partial created AFTER a complete run is a
    genuine, unfinished intent and MUST keep its resume affordance; suppressing it would trade this
    defect for a worse one. That asymmetry is the entire reason this takes a timestamp.

    ⚠️ THIS SCOPES WHAT IS OFFERED, NOT WHAT IS PERMITTED. `_validate_resume_target` is deliberately
    untouched, so an explicit resume by run_id still succeeds exactly as before -- the read stops
    volunteering a stale partial; the write path's contract is unchanged."""
    if committed_version is None or created_at is None:
        return False
    newer = frappe.get_all(
        RUN_DOCTYPE,
        filters={
            "boq": boq,
            "sheet_name": sheet_name,  # VERBATIM (#152)
            "status": "complete",
            "committed_version": committed_version,
            "creation": [">", created_at],
        },
        fields=["attempted_rows"],
        order_by="creation desc",
    )
    if not newer:
        return False
    if partial is None:
        return True
    read = {int(x) for x in _parse_json(partial.get("attempted_rows"), [])}
    stored_scope = _parse_json(partial.get("scope_rows"), None)
    pending = {int(x) for x in stored_scope} if isinstance(stored_scope, list) else None
    for run in newer:
        attempted = {int(x) for x in _parse_json(run.get("attempted_rows"), [])}
        if read <= attempted:
            return True
        if pending is None:
            pending = _population_rows(boq, sheet_name) - read
        if pending <= attempted:
            return True
    return False


@frappe.whitelist()
def get_active_suggestion_run(boq=None, sheet_name=None):
    """The active BoQ Rate Suggestion Run for (boq, sheet_name), or run=None. Read-only, login
    required. Returns {run: {run_id, committed_version, ai_status, results, run_at} | None}. Version
    keying (does committed_version match the CURRENT sheet) is the CALLER's decision (the frontend
    compares against get_priced_rows' committed version); this returns the active run as-is."""
    _require_login()
    if not boq:
        frappe.throw("boq is required.", title="Missing field: boq")
    if not sheet_name:
        frappe.throw("sheet_name is required.", title="Missing field: sheet_name")

    rows = frappe.get_all(
        RUN_DOCTYPE,
        filters={"boq": boq, "sheet_name": sheet_name, "active": 1},
        fields=["run_id", "committed_version", "ai_status", "results", "run_at", "status"],
        order_by="creation desc",
        limit=1,
    )
    out = {"run": None, "partial_run": None}
    if rows:
        r = rows[0]
        r["results"] = _parse_json(r.get("results"), [])
        # Pre-SR-1 rows migrate to "complete"; treat any blank as complete so an old run can never
        # retroactively lock "Use this value".
        r["status"] = (r.get("status") or "complete")
        out["run"] = r

    # SR-1: the newest RESUMABLE partial, surfaced ALONGSIDE (never instead of) the active run --
    # a partial is active=0 by design, so without this the editor could not offer a resume.
    #
    # ⚠️ AND `active` IS THEREFORE NOT AVAILABLE AS THE STALENESS FILTER -- WHICH IS WHY THIS READ
    # ONCE HAD NONE AT ALL, AND SERVED A SUPERSEDED PARTIAL FOR EVER. `_finalise_run` retires only
    # the previously ACTIVE run, so a partial that some LATER run completed past keeps
    # status="partial" permanently; nothing anywhere cleared it. The editor then rendered a halt
    # banner for a sheet whose suggestions had in fact completed -- and because the editor refetches
    # this endpoint on run completion, the false banner appeared AT THE MOMENT OF SUCCESS.
    # `_partial_is_superseded` is the filter that was missing; see its docstring for why a later
    # COMPLETE run settles the question.
    #
    # ⚠️ THE MEASURED POPULATION IS THREE SHEETS, NOT FIVE. Five dev sheets carry a stranded
    # partial, but on two of them (BOQ-26-00086, BOQ-26-00139) the newest partial was created
    # AFTER the last complete run -- the last thing that happened there really was a halt, so the
    # banner is TRUE and the resume must stay. Counting "has a partial AND has an active complete
    # run" without checking the ORDER overstates the defect by two; that coarser criterion is what
    # the recon used. It is the reason this predicate is NEWER-THAN rather than mere existence.
    partials = frappe.get_all(
        RUN_DOCTYPE,
        filters={"boq": boq, "sheet_name": sheet_name, "status": "partial"},
        fields=["run_id", "committed_version", "status", "attempted_rows", "halt_reason", "results",
                "scope_rows", "creation"],
        order_by="creation desc",
        limit=1,
    )
    # Checking ONLY the newest partial is sufficient, not a shortcut: a complete run newer than the
    # newest partial is newer than every older one too, so if this one is superseded they all are.
    if partials and _partial_is_superseded(
        boq, sheet_name, partials[0].get("committed_version"), partials[0].get("creation"), partial=partials[0]
    ):
        partials = []
    if partials:
        p = partials[0]
        p.pop("creation", None)
        p["attempted_count"] = len(_parse_json(p.get("attempted_rows"), []))
        p["results"] = _parse_json(p.get("results"), [])
        p.pop("attempted_rows", None)
        # ONE SOURCE (the defect being fixed): the number any resume affordance quotes must be the
        # SAME value the worker will process, not a second computation over different data. Both
        # read `scope_rows`. NULL -> a whole-sheet partial, where "what a resume will do" is still
        # population - attempted and there is no scope to quote.
        stored_scope = _parse_json(p.get("scope_rows"), None)
        p["scope_pending"] = sorted(int(x) for x in stored_scope) if isinstance(stored_scope, list) else None
        p["scope_pending_count"] = len(p["scope_pending"]) if p["scope_pending"] is not None else None
        p.pop("scope_rows", None)
        out["partial_run"] = p

    # SELECTED-ROW runs: the excel rows this sheet's suggest run ACCEPTS, so the editor can offer a
    # tick box on exactly those and nowhere else.
    #
    # ⚠️ IT COMES FROM THE SERVER BECAUSE FOUR DEFINITIONS OF "ELIGIBLE" EXIST and they disagree by
    # real numbers: the priceable master set (node_type in {Line Item, Preamble}), priceability's
    # priceable LINE (qty in a rate-column area), the rate-editable set the badges render on (Line
    # Item always + qty-bearing Preamble), and THIS one -- rate-editable AND a non-blank resolved
    # category AND that category having an eligible rate config. On the reference sheet those are
    # 164 / 139 / 94. A client-side copy would be a fifth definition, free to drift from the run's
    # actual acceptance the first time eligibility changes -- and the drift would present as ticks
    # the run silently ignores. Additive key; a client that ignores it is unaffected.
    pop = _population_categories(boq, sheet_name)
    out["eligible_rows"] = sorted(pop)
    # SLICE SR-1 (recon D4 C6, owner QR-1 (a) + QR-1 Q2 (a)): `never_read_rows` is INFORMATION ONLY now -- the eligible
    # rows the run a selected-row pass WOULD CARRY has not read (a selected run no longer reads them: the 12e-5b auto-add
    # is retired). `carry_source` says what that run is, so the confirm box can word itself honestly:
    #   "live"    the complete active run at the current version   -> its unread rows
    #   "partial" else the newest partial at the current version   -> the rows that halted run has not read
    #   None      no run to carry (a first run)                     -> every eligible row
    # Same key, same shape; `carry_source` is additive. No committed version -> nothing to name.
    never, carry_kind = {}, None
    cv_now = _resolve_committed_version(boq, sheet_name)
    if cv_now is not None:
        carry_kind, source = _selected_carry_source(boq, sheet_name, cv_now)
        read = {int(x) for x in _parse_json(source.get("attempted_rows"), [])} if source else set()
        never = {row: cat for row, cat in pop.items() if row not in read}
    out["never_read_rows"] = [{"excel_row": k, "category_id": v} for k, v in sorted(never.items())]
    out["carry_source"] = carry_kind
    return out


@frappe.whitelist(methods=["POST"])
def record_rate_suggestion_event(
    boq=None, sheet_name=None, excel_row=None, col=None, kind=None, helper_id=None,
    category_id=None, run_id=None, extracted_attributes=None, extracted_confidences=None,
    corrected_attributes=None, computed_value=None, used_value=None,
):
    """Insert one immutable BoQ Rate Suggestion Event (the Use telemetry). Login required, fields
    validated. Fire-and-forget: the frontend logs a failure and NEVER blocks the save. Returns
    {ok, name}."""
    _require_login()
    if not boq:
        frappe.throw("boq is required.", title="Missing field: boq")
    if not sheet_name:
        frappe.throw("sheet_name is required.", title="Missing field: sheet_name")
    if excel_row is None or excel_row == "":
        frappe.throw("excel_row is required.", title="Missing field: excel_row")

    def _as_text(v):
        if v is None:
            return None
        return v if isinstance(v, str) else json.dumps(v)

    doc = frappe.new_doc(EVENT_DOCTYPE)
    doc.boq = boq
    doc.sheet_name = sheet_name  # VERBATIM (#152)
    doc.excel_row = int(excel_row)
    doc.col = col
    doc.kind = kind
    doc.helper_id = helper_id
    doc.category_id = category_id
    doc.run_id = run_id
    doc.extracted_attributes = _as_text(extracted_attributes)
    doc.extracted_confidences = _as_text(extracted_confidences)
    doc.corrected_attributes = _as_text(corrected_attributes)
    if computed_value not in (None, ""):
        doc.computed_value = float(computed_value)
    if used_value not in (None, ""):
        doc.used_value = float(used_value)
    doc.event_user = frappe.session.user
    doc.used_at = frappe.utils.now()
    doc.insert(ignore_permissions=True)
    frappe.db.commit()
    return {"ok": True, "name": doc.name}


@frappe.whitelist()
def get_suggestion_events(boq=None, sheet_name=None, run_id=None):
    """Used-state restore: the Use events for (boq, sheet_name), optionally pinned to a run_id.
    Read-only, login required. Returns {events:[{excel_row, col, kind, run_id}]} -- the (row, col)
    pairs the client marks 'used'."""
    _require_login()
    if not boq:
        frappe.throw("boq is required.", title="Missing field: boq")
    if not sheet_name:
        frappe.throw("sheet_name is required.", title="Missing field: sheet_name")
    filters = {"boq": boq, "sheet_name": sheet_name}
    if run_id:
        filters["run_id"] = run_id
    events = frappe.get_all(
        EVENT_DOCTYPE, filters=filters, fields=["excel_row", "col", "kind", "run_id"],
        order_by="creation asc",
    )
    return {"events": events}


# ── RM-4a: rate-master EDITING (admin-only; owner option (a) -- Estimates is READ-ONLY) ──────────
# Four POST-whitelisted write endpoints. Every one gates on the IMPORTED pricing._is_nirmaan_admin
# (never a third copy), with the admin gate BEFORE any target resolution or write (PermissionError on
# failure). PARAM VALUES ONLY: editing pipeline STRUCTURE, conditions, or attribute definitions is
# RM-4b -- a mis-addressed / non-existent path is a validation error, NOT a create. The AUDITED write
# recipe is doc.save (get_doc -> mutate the parsed dict -> json.dumps -> doc.save -> commit): both
# doctypes carry track_changes:1 and DICT-valued JSON only (config / attributes / rates -- no
# BoQ-Sheet-style list-valued field), so doc.save is safe AND records a Version diff. set_value is
# FORBIDDEN for these edits -- it bypasses the doc lifecycle, so it would skip the Version audit.
_MANUAL_BATCH_PREFIX = "manual-"
_MANUAL_SOURCE_SHEET = "Manual entry"


def _require_rate_admin():
    """Admin gate for the RM-4a editors -- BEFORE any resolution/write. Reuses the wizard's
    pricing._is_nirmaan_admin (Administrator, the Admin profile or the developer profile); never a re-minted copy."""
    user = frappe.session.user
    if not pricing._is_nirmaan_admin(user):
        frappe.throw(
            "Only an admin may edit the rate master.",
            frappe.PermissionError,
            title="Not permitted",
        )
    return user


def _guard_pricing_input_values(kind, rates, discipline=None, attributes=None):
    """SLICE 12b(B) -- THE NEGATIVE-VALUE GUARD, and it closes a live hole.

    `csv_importer.validate_pricing_input_value` refuses a negative and DELIBERATELY allows zero (three
    inputs are 0% by ruling, and v65 adds two more). Until now it had exactly ONE call site -- the CSV
    upload -- while this file's rate writers validated with `_finite_number` alone, which rejects
    None / bool / NaN / Inf but ACCEPTS A NEGATIVE. So `-20%` saved from the Rate Master grid and was
    refused in the file: the same value, two answers.

    ONE DEFINITION, NOW THREE CALL SITES. The refusal text is the importer's own, so the grid and the
    file can never word it differently or disagree about what is allowed.

    ⚠️ APPLIED TO BOTH WRITE PATHS (update AND create), deliberately. 12b(A)'s R5 note records the cost
    of doing half of this: `refuse_if_in_use` was wired into the CSV path only, so a rename was blocked
    and a DELETE was not, and the cert found it rather than the suite. A negative refused on edit but
    accepted on create is the same shape of half-enforcement.

    ⚠️ SCOPED BY THE KIND SUFFIX, like the rest of the pricing-input work. An ordinary catalogue rate is
    free to be whatever it is; this says nothing about them.
    """
    from nirmaan_stack.services.boq_rate_master import csv_exporter, csv_importer
    if not csv_exporter.is_pricing_input_kind(kind):
        return
    # ELR-3a (owner R-R1 Q4): an input an assembly step reads keeps its RANGE (a length more than 0, a conduit fill in
    # (0, 1]) -- the importer's own definition and wording, so the page and the file refuse the same value alike
    rng = None
    if discipline:
        rng = csv_importer.pricing_input_ranges_for(discipline).get((attributes or {}).get("item"))
    for k, v in (rates or {}).items():
        err = csv_importer.validate_pricing_input_value(
            v, csv_importer.pricing_input_label(attributes, k) if rng else k, rng)
        if err:
            frappe.throw(err, title="Invalid pricing input")


def _finite_number(value, label):
    """Parse value to a finite float (int/float/numeric-string). Rejects None/bool/NaN/Inf and
    non-numeric strings -- numeric-only param/rate values (RM-4a edits values, never types)."""
    if isinstance(value, bool) or value is None:
        frappe.throw(f"{label} must be a number.", title="Invalid value")
    try:
        num = float(value)
    except (TypeError, ValueError):
        frappe.throw(f"{label} must be a number (got {value!r}).", title="Invalid value")
    if num != num or num in (float("inf"), float("-inf")):
        frappe.throw(f"{label} must be a finite number.", title="Invalid value")
    return num


def _active_config_attr_ids(discipline):
    """Union of attribute-definition ids across the ACTIVE category config(s) for a discipline, or
    None when no active config exists (attribute-key validation is skipped 'where determinable')."""
    rows = frappe.get_all(
        CONFIG_DOCTYPE, filters={"discipline": discipline, "active": 1}, fields=["config"]
    )
    if not rows:
        return None
    ids = set()
    for r in rows:
        cfg = _parse_json(r["config"], {})
        for d in cfg.get("attribute_definitions", []) or []:
            if isinstance(d, dict) and d.get("id"):
                ids.add(d["id"])
    return ids


@frappe.whitelist(methods=["POST"])
def _resolve_spec_write(spec_cat, item_name, item_detail, unit, spec_decision, spec_fingerprint):
    """SLICE 1d -- THE ONE resolver both manual endpoints use for an opted-in kind.

    Returns (attributes, spec_out, ask). `ask` is None when the write may proceed; otherwise it is the
    NEEDS-CONFIRMATION reply the endpoint returns INSTEAD of writing: the exact read refused, the
    suggester has a best match, and no decision was sent. With `spec_decision`:
      "accept"  -> the suggestion is RE-DERIVED here and its fingerprint must equal `spec_fingerprint`
                   (what the form was shown), else refused; stored as CONFIRMED (who + when);
      "reject"  -> not_understood, exactly as 1c;
      anything else -> refused.
    A spec with NO suggestion never asks: it is stored not_understood (owner T-b 4)."""
    attributes, reason = spec_reader.attributes_for(spec_cat, item_name, item_detail, unit)
    spec_out = {"status": spec_reader.NOT_UNDERSTOOD if reason else "ok", "reason": reason}
    if not reason:
        return attributes, spec_out, None
    sugg, why = spec_reader.suggest_spec(spec_cat, item_name, item_detail, unit)
    suggestion = ({
        "attributes": sugg["attributes"],
        "label": spec_reader.suggestion_label(sugg["attributes"]),
        "notes": sugg["notes"],
        "fingerprint": sugg["fingerprint"],
    } if sugg else None)
    spec_out["suggestion"] = suggestion
    spec_out["no_suggestion_reason"] = None if sugg else why
    if spec_decision is None:
        if suggestion is None:
            return attributes, spec_out, None          # nothing to ask: flagged, as today
        text = " / ".join(t for t in (item_name.strip(), item_detail.strip()) if t)
        return None, spec_out, {
            "ok": False,
            "needs_confirmation": True,
            "question": "Couldn't read '%s' exactly. Best match: %s. Accept?" % (text, suggestion["label"]),
            "suggestion": suggestion,
            "no_suggestion_reason": None,
        }
    if spec_decision == "reject":
        spec_out["decision"] = "reject"
        return attributes, spec_out, None
    if spec_decision != "accept":
        frappe.throw("spec_decision must be 'accept' or 'reject'.", title="Invalid value")
    if suggestion is None:
        frappe.throw("There is no suggestion to accept for this spec -- %s" % why, title="Nothing to accept")
    if not spec_fingerprint or spec_fingerprint != suggestion["fingerprint"]:
        frappe.throw(
            "The suggestion is not the one that was shown (or no fingerprint was sent), so it cannot be "
            "accepted. Re-open the entry and answer again.",
            title="Suggestion out of date",
        )
    confirmed = spec_reader.confirmed_attributes(
        item_name, item_detail, sugg["attributes"], frappe.session.user,
        frappe.utils.now_datetime().replace(microsecond=0).isoformat(),
    )
    spec_out.update({"status": spec_reader.CONFIRMED, "reason": None, "decision": "accept"})
    return confirmed, spec_out, None


def _resolve_twin_write(discipline, kind, brand, unit, attributes, rates, spec_cat, twin_decision,
                        twin_fingerprint, exclude_name=None, case="new", edited_uid=None):
    """SLICE 1f -- THE ONE duplicate resolver both manual endpoints use (owner Y-a / Y-b 3 / Y-e).

    Returns (ask, target, block). `ask` non-None: return it INSTEAD of writing -- the entry means the
    same as an existing active item and either no decision was sent (needs_twin_confirmation) or the
    user DECLINED (nothing written, `written: False`). `target` non-None: the user CONFIRMED and the
    fingerprint matches what the form was shown -- the caller updates THAT item's rates and markups
    and nothing else (never inserts, never saves the edited item). Both None: no twin, write as today.
    The identity, the finder and the block are `csv_importer`'s -- one definition for every path."""
    from nirmaan_stack.services.boq_rate_master import csv_importer

    target, ident, ambiguous = csv_importer.find_active_twin(
        discipline, kind, brand, unit, attributes, exclude_name=exclude_name)
    if ambiguous:
        frappe.throw(
            "This entry means the same as %d existing items (%s) -- the catalog already holds twins; "
            "resolve those first. Nothing was written." % (len(ambiguous), ", ".join(ambiguous)),
            title="Duplicate items",
        )
    if target is None:
        return None, None, None
    block = csv_importer.twin_block(case, target, ident, kind, brand, unit, attributes, rates, spec_cat,
                                    edited_uid=edited_uid)
    if twin_decision is None:
        return {"ok": False, "needs_twin_confirmation": True, "twin": block}, None, block
    if twin_decision == csv_importer.TWIN_DECLINE:
        block["decision"] = csv_importer.TWIN_DECLINE
        return {"ok": True, "written": False, "twin": block}, None, block     # no change at all (Y-a)
    if twin_decision != csv_importer.TWIN_CONFIRM:
        frappe.throw("twin_decision must be 'confirm' or 'decline'.", title="Invalid value")
    if not twin_fingerprint or twin_fingerprint != block["fingerprint"]:
        frappe.throw(
            "The existing item this entry would update is not the one that was shown, or it changed since "
            "(or no fingerprint was sent). Re-open the entry and answer again. Nothing was written.",
            title="Duplicate target out of date",
        )
    block["decision"] = csv_importer.TWIN_CONFIRM
    return None, target, block


def _twin_confirmed_write(target_name, rates, block, spec_out=None):
    """The CONFIRMED write: the existing item takes the entry's non-blank rates and markups; its uid,
    wording, attributes, spec status and provenance are untouched. Audited (doc.save)."""
    from nirmaan_stack.services.boq_rate_master import csv_importer

    tdoc = frappe.get_doc(ITEM_DOCTYPE, target_name)
    tdoc.rates = json.dumps(csv_importer.merge_rates(_parse_json(tdoc.rates, {}) or {}, rates))
    tdoc.save(ignore_permissions=True, ignore_version=False)  # AUDITED
    # SLICE 12a-FIX (owner R1 / R5) -- RECALCULATE ON SAVE, on this write path too.
    # AFTER the save and BEFORE the commit, so the dependants read the value just written and ride
    # the SAME transaction: a dependant can never be committed without its base. ONE implementation,
    # shared with the upload path (`loader.recompute_derived_after_write`).
    derived_recomputed = loader.recompute_derived_after_write(tdoc.discipline)
    frappe.db.commit()
    out = {
        "ok": True,
        "derived_recomputed": derived_recomputed,
        "item": {
            "name": tdoc.name,
            "discipline": tdoc.discipline,
            "kind": tdoc.kind,
            "brand": tdoc.brand,
            "unit": tdoc.unit,
            "attributes": _parse_json(tdoc.attributes, {}),
            "rates": _parse_json(tdoc.rates, {}),
            "source_sheet": tdoc.source_sheet,
            "source_row": tdoc.source_row,
            "import_batch": tdoc.import_batch,
            "active": tdoc.active,
        },
        "twin": block,
    }
    if spec_out is not None:
        out["spec"] = spec_out
    return out


@frappe.whitelist(methods=["POST"])
def update_rate_master_item(name=None, rates_patch=None, attributes_patch=None,
                            spec_decision=None, spec_fingerprint=None,
                            twin_decision=None, twin_fingerprint=None):
    """ADMIN-ONLY: merge a rates_patch and/or attributes_patch onto an item's existing JSON dicts.
    Rate values numeric-or-null; attribute keys validated against the discipline's active config
    attribute-definitions where determinable, and material/insulation canonicalised to UPPERCASE.
    Audited (doc.save). Returns {ok, item}. URL: .../rate_master.update_rate_master_item
    SLICE 1d: for an opted-in kind whose changed text the exact read refuses, returns
    {ok: False, needs_confirmation: True, question, suggestion} WITHOUT writing until the caller answers
    with spec_decision (+ spec_fingerprint on accept); see _resolve_spec_write.
    SLICE 1f (owner Y-e): an attributes_patch that would make this item mean the same as ANOTHER active
    item returns {ok: False, needs_twin_confirmation: True, twin} WITHOUT writing; twin_decision "confirm"
    (+ twin_fingerprint) updates the OTHER item's rates and markups and leaves this one exactly as it
    was; "decline" writes nothing. A rates-only patch never checks."""
    _require_rate_admin()  # BEFORE resolution/write
    freeze.guard_not_frozen()  # DEPLOYMENT FREEZE -- WRITE subset ONLY (R3: never on export/preview)
    if not name:
        frappe.throw("name is required.", title="Missing field: name")
    rates_patch = _parse_json(rates_patch, None)
    attributes_patch = _parse_json(attributes_patch, None)
    if not rates_patch and not attributes_patch:
        frappe.throw(
            "Provide a rates_patch and/or attributes_patch.", title="Nothing to update"
        )
    if rates_patch is not None and not isinstance(rates_patch, dict):
        frappe.throw("rates_patch must be an object.", title="Invalid value")
    if attributes_patch is not None and not isinstance(attributes_patch, dict):
        frappe.throw("attributes_patch must be an object.", title="Invalid value")

    doc = frappe.get_doc(ITEM_DOCTYPE, name)  # 404s cleanly if missing
    rates = _parse_json(doc.rates, {}) or {}
    attributes = _parse_json(doc.attributes, {}) or {}
    original_attributes = json.dumps(attributes, sort_keys=True, default=str)

    if rates_patch:
        for k, v in rates_patch.items():
            if v is None:
                rates[k] = None  # numeric-OR-NULL
            else:
                rates[k] = _finite_number(v, f"rates.{k}")
        _guard_pricing_input_values(doc.kind, rates_patch, doc.discipline, attributes)
    # SLICE 1c: an item of an opted-in category (`attributes_from_spec`) takes its attributes from its
    # item_name / item_detail through the SAME reader the CSV upload uses -- no back door (S-c 3). Only
    # the two text keys may be patched; a changed text is re-read, an unchanged one leaves the stored
    # attributes exactly as they are. A category without the key takes the legacy branch, byte-identical.
    spec_cat = spec_reader.spec_categories(doc.discipline).get(doc.kind)
    spec_out = None
    if attributes_patch and spec_cat:
        bad = sorted(set(attributes_patch) - set(spec_reader.TEXT_ATTRS))
        if bad:
            frappe.throw(
                f"The attributes of {spec_cat} are read from Item and Item detail and cannot be edited "
                f"by hand: {', '.join(bad)}. Change the text instead.",
                title="Read from spec",
            )
        old_name, old_detail = spec_reader.text_of(attributes)
        new_name = str(attributes_patch.get("item_name", old_name) or "")
        new_detail = str(attributes_patch.get("item_detail", old_detail) or "")
        if not new_name.strip():
            frappe.throw("item_name is required -- the attributes are read from it.", title="Missing field: item_name")
        if (new_name, new_detail) != (old_name, old_detail):
            attributes, spec_out, ask = _resolve_spec_write(
                spec_cat, new_name, new_detail, doc.unit, spec_decision, spec_fingerprint)
            if ask is not None:
                return ask            # NOTHING written -- the form asks first (owner T-b 6)
    elif attributes_patch:
        known = _active_config_attr_ids(doc.discipline)
        merged = dict(attributes)
        for k, v in attributes_patch.items():
            if known is not None and k not in known:
                frappe.throw(
                    f"Unknown attribute '{k}' for discipline '{doc.discipline}'.",
                    title="Invalid attribute",
                )
            merged[k] = v
        attributes = loader._canonicalize_attributes(merged)  # material/insulation -> UPPERCASE

    # SLICE 1f: ONLY an identity change is checked -- a rates-only patch, and a patch that leaves the
    # attributes as they were, never warn even when the item already has a twin today (G2).
    if attributes_patch and json.dumps(attributes, sort_keys=True, default=str) != original_attributes:
        ask, target, block = _resolve_twin_write(
            doc.discipline, doc.kind, doc.brand, doc.unit, attributes, rates, spec_cat,
            twin_decision, twin_fingerprint, exclude_name=doc.name, case="edit", edited_uid=doc.item_uid)
        if ask is not None:
            return ask                # NOTHING written -- the form asks first, or the user declined
        if target is not None:
            # Y-e: the OTHER item takes the row's rates and markups; THIS item is not saved at all.
            return _twin_confirmed_write(target["name"], rates, block, spec_out)

    doc.rates = json.dumps(rates)
    doc.attributes = json.dumps(attributes)
    doc.save(ignore_permissions=True, ignore_version=False)  # AUDITED
    # SLICE 12a-FIX (owner R1 / R5) -- RECALCULATE ON SAVE, on this write path too.
    # AFTER the save and BEFORE the commit, so the dependants read the value just written and ride
    # the SAME transaction: a dependant can never be committed without its base. ONE implementation,
    # shared with the upload path (`loader.recompute_derived_after_write`).
    derived_recomputed = loader.recompute_derived_after_write(doc.discipline)
    frappe.db.commit()
    out = {
        "ok": True,
        "derived_recomputed": derived_recomputed,
        "item": {
            "name": doc.name,
            "discipline": doc.discipline,
            "kind": doc.kind,
            "brand": doc.brand,
            "unit": doc.unit,
            "attributes": _parse_json(doc.attributes, {}),
            "rates": _parse_json(doc.rates, {}),
            "active": doc.active,
        },
    }
    if spec_out is not None:
        out["spec"] = spec_out
    return out


@frappe.whitelist(methods=["POST"])
def create_rate_master_item(
    discipline=None, kind=None, brand=None, unit=None, attributes=None, rates=None,
    spec_decision=None, spec_fingerprint=None, twin_decision=None, twin_fingerprint=None,
):
    """ADMIN-ONLY: insert a new ACTIVE item row with MANUAL provenance (import_batch='manual-'+hash,
    source_sheet='Manual entry', source_row=0). Attribute keys validated against the discipline's
    active config where determinable; material/insulation canonicalised to UPPERCASE; rate values
    numeric-or-null. Audited on insert. Returns {ok, item}.
    SLICE 1f (owner Y-a): an entry that means the same as an existing active item returns
    {ok: False, needs_twin_confirmation: True, twin} WITHOUT writing; twin_decision "confirm"
    (+ twin_fingerprint) updates the EXISTING item's rates and markups and inserts NOTHING; "decline"
    writes nothing.
    URL: .../rate_master.create_rate_master_item"""
    _require_rate_admin()  # BEFORE resolution/write
    freeze.guard_not_frozen()  # DEPLOYMENT FREEZE -- WRITE subset ONLY (R3: never on export/preview)
    if not discipline:
        frappe.throw("discipline is required.", title="Missing field: discipline")
    if not kind:
        frappe.throw("kind is required.", title="Missing field: kind")
    attributes = _parse_json(attributes, {}) or {}
    rates = _parse_json(rates, {}) or {}
    if not isinstance(attributes, dict):
        frappe.throw("attributes must be an object.", title="Invalid value")
    if not isinstance(rates, dict):
        frappe.throw("rates must be an object.", title="Invalid value")
    clean_rates = {}
    for k, v in rates.items():
        clean_rates[k] = None if v is None else _finite_number(v, f"rates.{k}")
    _guard_pricing_input_values(kind, rates, discipline, attributes)   # SLICE 12b(B): negative refused, ZERO accepted
    # SLICE 1c: an opted-in category (`attributes_from_spec`) -- the caller supplies item_name /
    # item_detail and NOTHING else; the reader derives the rest (or flags the row). Same reader, same
    # flag behaviour as the CSV upload (S-c 3). Any other category: the legacy path, byte-identical.
    spec_cat = spec_reader.spec_categories(discipline).get(kind.strip())
    spec_out = None
    if spec_cat:
        bad = sorted(set(attributes) - set(spec_reader.TEXT_ATTRS))
        if bad:
            frappe.throw(
                f"The attributes of {spec_cat} are read from Item and Item detail and cannot be typed in: "
                f"{', '.join(bad)}.",
                title="Read from spec",
            )
        item_name = str(attributes.get("item_name") or "")
        item_detail = str(attributes.get("item_detail") or "")
        if not item_name.strip():
            frappe.throw("item_name is required -- the attributes are read from it.", title="Missing field: item_name")
        attrs, spec_out, ask = _resolve_spec_write(
            spec_cat, item_name, item_detail, unit, spec_decision, spec_fingerprint)
        if ask is not None:
            return ask                # NOTHING inserted -- the form asks first (owner T-b 6)
    else:
        known = _active_config_attr_ids(discipline)
        if known is not None:
            for k in attributes:
                if k not in known:
                    frappe.throw(
                        f"Unknown attribute '{k}' for discipline '{discipline}'.",
                        title="Invalid attribute",
                    )
        attrs = loader._canonicalize_attributes(attributes)  # material/insulation -> UPPERCASE

    # SLICE 1f: does this entry mean the same as an active item? Asked AFTER the spec is resolved (the
    # reader decides the attributes the meaning is made of) and BEFORE anything is inserted.
    ask, target, block = _resolve_twin_write(
        discipline, kind.strip(), brand, unit, attrs, clean_rates, spec_cat, twin_decision, twin_fingerprint)
    if ask is not None:
        return ask                    # NOTHING inserted -- the form asks first, or the user declined
    if target is not None:
        return _twin_confirmed_write(target["name"], clean_rates, block, spec_out)   # NO new item (Y-d)

    from nirmaan_stack.services.boq_rate_master import csv_importer

    doc = frappe.get_doc(
        {
            "doctype": ITEM_DOCTYPE,
            "discipline": discipline,
            "kind": kind.strip(),
            "brand": brand,
            "unit": unit,
            # SLICE 1g (owner Z-a): a hand-added item gets an id exactly as an uploaded row does -- the
            # ONE mint, so it round-trips through the file like every other item.
            "item_uid": csv_importer.mint_item_uid(discipline),
            "attributes": json.dumps(attrs),
            "rates": json.dumps(clean_rates),
            "source_sheet": _MANUAL_SOURCE_SHEET,
            "source_row": 0,
            "import_batch": _MANUAL_BATCH_PREFIX + frappe.generate_hash(length=12),
            "active": 1,
        }
    )
    doc.insert(ignore_permissions=True)
    # SLICE 12a-FIX (owner R1 / R5) -- RECALCULATE ON SAVE, on this write path too.
    # AFTER the save and BEFORE the commit, so the dependants read the value just written and ride
    # the SAME transaction: a dependant can never be committed without its base. ONE implementation,
    # shared with the upload path (`loader.recompute_derived_after_write`).
    # A NEW item carries a freshly minted uid, so no declaration can name it as a base yet -- this
    # call is therefore a no-op today. It is here because "every write path recomputes" must be true
    # of the PATH, not of the cases that happen to exist: the twin-confirm branch above writes an
    # EXISTING item's rates, and a future mint could make a hand-added row somebody's base.
    derived_recomputed = loader.recompute_derived_after_write(doc.discipline)
    frappe.db.commit()
    out = {
        "ok": True,
        "derived_recomputed": derived_recomputed,
        "item": {
            "name": doc.name,
            "discipline": doc.discipline,
            "kind": doc.kind,
            "brand": doc.brand,
            "unit": doc.unit,
            "attributes": _parse_json(doc.attributes, {}),
            "rates": _parse_json(doc.rates, {}),
            "item_uid": doc.item_uid,
            "source_sheet": doc.source_sheet,
            "source_row": doc.source_row,
            "import_batch": doc.import_batch,
            "active": doc.active,
        },
    }
    if spec_out is not None:
        out["spec"] = spec_out
    return out


@frappe.whitelist(methods=["POST"])
def deactivate_rate_master_item(name=None):
    """ADMIN-ONLY: set active=0 on an item (freeze-and-supersede -- the row is RETAINED, NEVER
    deleted). Idempotent. Audited (doc.save). Returns {ok, active:0}.
    URL: .../rate_master.deactivate_rate_master_item"""
    _require_rate_admin()  # BEFORE resolution/write
    freeze.guard_not_frozen()  # DEPLOYMENT FREEZE -- WRITE subset ONLY (R3: never on export/preview)
    if not name:
        frappe.throw("name is required.", title="Missing field: name")
    doc = frappe.get_doc(ITEM_DOCTYPE, name)  # 404s cleanly if missing
    # ══════════════════════════════════════════════════════════════════════════════════════════════
    # SLICE 12b(A), owner ruling 2026-09-28 (OPTION 1) -- ACCEPTANCE 13 ON THIS PATH TOO.
    #
    # ⚠️ THE CERT CAUGHT THIS, NOT THE SUITE. `refuse_if_in_use` existed and was tested, but it was
    # wired into the CSV path ONLY -- so a Pricing Input read by 8 pricing rules could be deactivated
    # from the grid's trash icon and the endpoint answered {"ok": true}. Acceptance 13 was half
    # enforced: RENAME was blocked (the read-only text columns), DELETE was not.
    #
    # ONE DEFINITION, TWO CALL SITES: the refusal text here is the SAME predicate the upload uses, so
    # the two can never word it differently or disagree about what "in use" means.
    #
    # ⚠️ SCOPED TO PRICING-INPUT KINDS, BY THE KIND SUFFIX, exactly as the rest of the slice is. The
    # owner rejected widening it to "any item a config references": that is a behaviour change to an
    # endpoint this slice was never scoped to touch, and it is unmeasured. An ordinary catalogue item
    # in any other category deactivates exactly as it did before -- pinned by test, so the wider rule
    # cannot arrive later by accident.
    # ══════════════════════════════════════════════════════════════════════════════════════════════
    from nirmaan_stack.services.boq_rate_master import csv_exporter, csv_importer
    if csv_exporter.is_pricing_input_kind(doc.kind):
        attrs = doc.attributes if isinstance(doc.attributes, dict) else json.loads(doc.attributes or "{}")
        input_id = (attrs or {}).get(csv_exporter.PRICING_INPUT_NAME)
        used = csv_exporter.pricing_input_used_by(csv_exporter._load_configs(doc.discipline))
        refusal = csv_importer.refuse_if_in_use(input_id, used, "deactivate")
        if refusal:
            frappe.throw(refusal, title="Pricing input in use")
    if doc.active:
        doc.active = 0
        doc.save(ignore_permissions=True, ignore_version=False)  # AUDITED
        # SLICE 12a-FIX -- RECALCULATE ON SAVE reaches DEACTIVATION too, and here it REFUSES.
        # ⚠️ Deactivating a row that others derive from leaves those declarations with no base, so
        # `recompute_derived_after_write` raises `DerivedRateError` and this whole call rolls back
        # (nothing is committed below it). That is acceptance item 8 landing on a real endpoint: a
        # base row cannot be deleted out from under its dependants silently. The refusal names the
        # cell and the missing base.
        loader.recompute_derived_after_write(doc.discipline)
        frappe.db.commit()
    return {"ok": True, "active": 0}


# ══════════════════════════════════════════════════════════════════════════════════════════════════════════════════════
# CAT-3 (owner 2026-11-26 00:18, R5: "who may edit the notes on an item? I recommend Admin only ... --agree"; 00:10, R6): ITEM
# NOTES and THE "WHAT STOPS WORKING" LIST. Both Admin-gated FIRST (`_require_rate_admin`); everyone with Rate Master access READS
# a note through `get_rate_master_items`. A note is edited IN PLACE (audited doc.save, no supersede, no recompute): it changes no
# list, no price and no stamp (CAT-1's catalogue stamp and the pricing step's served-catalogue hash both leave it out).
# ══════════════════════════════════════════════════════════════════════════════════════════════════════════════════════
ITEM_NOTES_FIELD = "item_notes"


@frappe.whitelist(methods=["POST"])
def save_rate_master_item_note(name=None, item_notes=None):
    """ADMIN-ONLY: save `item_notes` on one catalogue row, in place (audited doc.save; no supersede, no recompute, no stamp move).
    Returns {ok, name, item_notes}. URL: .../rate_master.save_rate_master_item_note"""
    _require_rate_admin()  # BEFORE resolution/write
    freeze.guard_not_frozen()  # DEPLOYMENT FREEZE -- a write
    if not name:
        frappe.throw("name is required.", title="Missing field: name")
    text = "" if item_notes is None else str(item_notes)
    doc = frappe.get_doc(ITEM_DOCTYPE, name)  # 404s cleanly if missing
    if not doc.active:
        frappe.throw("This rate row is inactive; its note cannot be edited.", title="Row inactive")
    if (doc.get(ITEM_NOTES_FIELD) or "") != text:
        doc.set(ITEM_NOTES_FIELD, text)
        doc.save(ignore_permissions=True, ignore_version=False)  # AUDITED; no recompute -- a note is no rate
        frappe.db.commit()
    return {"ok": True, "name": doc.name, "item_notes": text}


@frappe.whitelist()
def rate_master_item_usage(name=None, proposed_values=None):
    """ADMIN-ONLY, READ-ONLY: what stops working if this row is DEACTIVATED (no `proposed_values`) or EDITED to `proposed_values`
    ({attr: value}, JSON or dict; brand / kind / unit allowed). Built on CAT-1's reference registry (`item_usage`). Returns
    {action, will_stop: [{config, path, message}], still_works: n, also: [...], labels, last_carrier_of, ms}. Never blocks."""
    _require_rate_admin()  # BEFORE any read
    if not name:
        frappe.throw("name is required.", title="Missing field: name")
    from nirmaan_stack.services.boq_rate_master import item_usage
    discipline = frappe.db.get_value(ITEM_DOCTYPE, name, "discipline")
    if not discipline:
        frappe.throw("No rate row %s." % name, frappe.DoesNotExistError)
    pv = _parse_json(proposed_values, None) if isinstance(proposed_values, str) else proposed_values
    items, configs = item_usage.read_discipline(discipline)
    row = next((i for i in items if i["name"] == name), None)
    if row is None:   # an inactive row: nothing references it as a live carrier any more
        return {"action": "edit" if pv else "deactivate", "will_stop": [], "still_works": 0, "also": [], "labels": {},
                "last_carrier_of": [], "ms": 0.0}
    out, ms = item_usage.timed(item_usage.usage, configs, items, row, pv if isinstance(pv, dict) else None, discipline)
    out["ms"] = ms
    return out


# ── RM-4b: rate-master STRUCTURE EDITING (admin-only) ─────────────────────────────────────────────
# The structural validator -- `_validate_config` and its vocabulary (`_KNOWN_STEP_TYPES`,
# `_KNOWN_DEF_KEYS`, `_KNOWN_CONFIG_KEYS`), `_validate_params`, the suffix constants and the small
# helpers -- LIVES IN `services/boq_rate_master/config_validation.py` since 2026-09-10, so the import
# loader can run the SAME predicate before it writes. It is re-imported here by name (the
# `services/boq_bcs/readiness.py` precedent) so `rate_master._validate_config` and friends keep
# resolving for every test that reaches them through this module.
# ADP-5a (owner D9, 2026-10-21: "kept one slice, then removed"): `update_rate_config` (the RM-4b whole-config
# replace) and `update_rate_config_param` (the RM-4a step-parameter edit) are REMOVED -- neither had a caller
# since ADP-4b took the Pipelines tab and the Derivation inline edit away. The import loader is the validator's
# product caller (`loader.py`); the Rate Master edits items, never a config.
# ⚠️ Do NOT re-inline a copy here: two copies would sit on either side of an import and could
# disagree about the same config at exactly the moment it mattered.
from nirmaan_stack.services.boq_rate_master.config_validation import (  # noqa: E402,F401
    _BAND_WHEN_RE,
    _FROM_ATTR_SUFFIX,
    _FROM_CTX_SUFFIX,
    _KNOWN_CONFIG_KEYS,
    _KNOWN_DEF_KEYS,
    _KNOWN_STEP_TYPES,
    _STEP_DIVISOR_SUFFIX,
    _is_finite_number,
    _validate_config,
    _validate_params,
    _vthrow,
    validate_delegated_sections,
)


# ══════════════════════════════════════════════════════════════════════════════════════
# SLICE 4: THE ASSET EXPORT. The database is the source of truth; the asset is now
# BOOTSTRAP-AND-SNAPSHOT only. Running this export is what keeps a re-import safe -- the
# file provably matches the DB, so a load can only replay what is already there.
#
# Shape cloned from export_writeback.export_priced_workbook (whitelisted POST returning
# {filename, content_type, content_base64}, which the client turns into a Blob download).
# ⚠️ ITS PERMISSION GATE IS DELIBERATELY *NOT* CLONED: that endpoint is bare login-only.
# This one gates on the EXISTING _require_rate_admin (pricing._is_nirmaan_admin), matching
# the RM-4a/4b writes, because an export hands the whole priced catalog to whoever calls it.
#
# ⚠️ A WEB REQUEST CANNOT WRITE INTO THE REPO, and nothing here tries. The file is returned
# for download and retained as a snapshot row; committing it to git stays a human act.
# ══════════════════════════════════════════════════════════════════════════════════════
import base64  # noqa: E402

from nirmaan_stack.services.boq_rate_master import exporter  # noqa: E402


@frappe.whitelist(methods=["POST"])
def export_rate_master_asset(discipline=None):
    """ADMIN-ONLY: serialise the live catalog for a discipline into a loader-ready asset,
    retain it as a snapshot, and return the file for download.

    Returns {filename, content_type, content_base64, discipline, item_count, config_count,
    retired_kinds, retired_category_ids, snapshot, snapshot_version, pruned}.
    URL: .../rate_master.export_rate_master_asset
    """
    _require_rate_admin()  # BEFORE any read or write
    if not discipline:
        frappe.throw("discipline is required.", title="Missing field: discipline")

    payload, text = exporter.export_asset_text(discipline)
    snapshot = exporter.write_snapshot(discipline, text, payload)
    frappe.db.commit()

    version = frappe.db.get_value(exporter.SNAPSHOT_DOCTYPE, snapshot, "version")
    slug = re.sub(r"[^A-Za-z0-9_-]+", "_", discipline).strip("_").lower() or "discipline"
    return {
        "filename": f"rate_master_{slug}_v{version}.json",
        "content_type": "application/json",
        "content_base64": base64.b64encode(text.encode("utf-8")).decode("ascii"),
        "discipline": payload["discipline"],
        "item_count": len(payload["items"]),
        "config_count": len(payload["category_configs"]),
        "retired_kinds": payload["retired_kinds"],
        "retired_category_ids": payload["retired_category_ids"],
        "snapshot": snapshot,
        "snapshot_version": version,
    }


@frappe.whitelist(methods=["POST"])
def export_rate_master_csv(discipline=None, category_id=None, fmt=None):
    """ADMIN-ONLY: the EDITABLE rate file -- what a pricer edits in Excel and uploads back.

    MODE A when `category_id` is given: exactly that category's attribute + rate columns.
    MODE B when it is omitted: every category in one file, with a `category` column and the UNION
    of every category's keys (sparse by construction).

    SLICE 1e (owner X-a): `fmt` is "xlsx" (the DEFAULT -- Excel keeps a text cell as typed, where a
    CSV let it rewrite "1:6" as a time) or "csv" (the second option). Both carry the same columns and
    the same values, and neither carries a system column (X-b). The endpoint keeps its historical
    name; the client and the tests call it by that name.

    Same download shape and the SAME admin gate as export_rate_master_asset -- an editable dump of
    the priced catalog is no less sensitive than the asset.

    Returns {filename, content_type, content_base64, discipline, category_id, mode, format, columns,
    column_count, row_count}. URL: .../rate_master.export_rate_master_csv
    """
    _require_rate_admin()  # BEFORE any read
    if not discipline:
        frappe.throw("discipline is required.", title="Missing field: discipline")

    from nirmaan_stack.services.boq_rate_master import csv_exporter, xlsx_io

    fmt = (fmt or csv_exporter.FORMAT_XLSX).strip().lower()
    if fmt not in csv_exporter.FORMATS:
        frappe.throw("fmt must be one of %s." % ", ".join(csv_exporter.FORMATS), title="Invalid value")

    # ⚠️ ONE ROUTE, THROUGH THE EXPORTER'S OWN BUILDERS -- never a second argument list here.
    #
    # This used to call `to_xlsx(headers, rows, numeric)` / `to_csv(headers, rows)` inline, and so
    # silently DROPPED the two things `build_category_rows` returns beside them: `formula_row` (the
    # explanation row directly under the header, slice 12a) and `locked` (which fills every DERIVED
    # cell and turns sheet protection on, owner 2026-09-27). The service's own `build_*_csv` /
    # `build_*_xlsx` helpers always passed both -- and those helpers are what the TESTS call, so every
    # exporter pin stayed green while the file a user actually downloaded carried no formula row, no
    # protection and no fill. Found in the 12c browser cert, 2026-10-05; live since 12a (`2e8804298`),
    # these lines last touched at slice 1e (`e5028f85b`), which predates it.
    #
    # Delegating means the argument list exists in exactly one place, so the endpoint cannot fall
    # behind the builder again -- the same single-definition reasoning as the BCS import-direction law.
    if category_id:
        mode, label = "category", category_id
        if fmt == csv_exporter.FORMAT_XLSX:
            payload, headers, n = csv_exporter.build_category_xlsx(discipline, category_id)
        else:
            text, headers, n = csv_exporter.build_category_csv(discipline, category_id)
            payload = text.encode("utf-8")
    else:
        mode, label = "all", "all_categories"
        if fmt == csv_exporter.FORMAT_XLSX:
            payload, headers, n = csv_exporter.build_all_categories_xlsx(discipline)
        else:
            text, headers, n = csv_exporter.build_all_categories_csv(discipline)
            payload = text.encode("utf-8")
    content_type = (xlsx_io.XLSX_CONTENT_TYPE if fmt == csv_exporter.FORMAT_XLSX
                    else xlsx_io.CSV_CONTENT_TYPE)

    slug = re.sub(r"[^A-Za-z0-9_-]+", "_", "%s_%s" % (discipline, label)).strip("_").lower()
    return {
        "filename": f"rate_master_{slug}.{fmt}",
        "content_type": content_type,
        "content_base64": base64.b64encode(payload).decode("ascii"),
        "discipline": discipline,
        "category_id": category_id or None,
        "mode": mode,
        "format": fmt,
        "columns": headers,
        "column_count": len(headers),
        "row_count": n,
    }


# ══════════════════════════════════════════════════════════════════════════════════════
# SLICE 6: THE CSV UPLOAD -- the last piece of the round trip, and the FIRST write path
# into the live catalog from a file a human edited.
#
# TWO STEPS, NEVER ONE. `preview_rate_master_csv` is READ-ONLY and `apply_rate_master_csv`
# is the only writer; there is deliberately no combined endpoint, because an upload that
# applied on arrival would give the user nothing to check before a catastrophic rate landed.
#
# The apply RE-BUILDS the plan from the live catalog rather than trusting anything posted
# back, and refuses when the preview's `digest` no longer matches -- the honest answer when
# the database moved between the two steps.
#
# ⚠️ BOTH gate on the SAME `_require_rate_admin`, gate FIRST, as slice 5 does. The preview
# is read-only but it renders the whole priced catalog's deltas, so it is exactly as
# sensitive as the download it is paired with.
#
# ⚠️ The upload does NOT go through `loader.py`: a `replace=True` supersedes an entire
# SCOPE and would wipe every item the file omitted. See services/boq_rate_master/
# csv_importer.py for the upsert rules and why absent items must stay untouched.
# ══════════════════════════════════════════════════════════════════════════════════════


def _decode_upload(content_base64, csv_text):
    """The uploaded bytes. base64 is the primary transport -- it mirrors the download's own
    `content_base64` and preserves the file's bytes exactly, including the BOM and whatever
    encoding Excel chose, which is what lets the importer REPORT the encoding rather than
    guess at it. A plain-text fallback exists for callers (and tests) with a string in hand."""
    if content_base64:
        try:
            return base64.b64decode(content_base64)
        except Exception:
            frappe.throw("The uploaded file could not be decoded.", title="Unreadable upload")
    if csv_text is None or csv_text == "":
        frappe.throw("No file content was received.", title="Nothing to read")
    return csv_text


@frappe.whitelist(methods=["POST"])
def preview_rate_master_csv(discipline=None, content_base64=None, csv_text=None, category_id=None):
    """ADMIN-ONLY, READ-ONLY: what this file WOULD do. Writes nothing, commits nothing.

    SLICE 1e: the file may be an .xlsx or a csv (detected by content); `category_id` is the optional
    hint that types a NEW row in a headers-only template (see csv_importer.build_plan).

    Returns the plan: {discipline, mode, format, encoding, row_count, columns, counts, errors,
    changes, digest}. `counts` carries rates_changed / items_added / unchanged / errors
    (the owner's four headline numbers) plus `other_changed` for rows that moved in some
    way other than a rate -- an honest fifth number rather than mislabelling those rows as
    one of the four.

    Each change carries `major`: TRUE for every new item and for any rate move of 10% or
    more IN EITHER DIRECTION (and for a move a percentage cannot describe -- a rate
    appearing, disappearing, or leaving zero). The client expands those by default and
    collapses the rest behind a count; nothing is hidden either way.
    URL: .../rate_master.preview_rate_master_csv
    """
    _require_rate_admin()  # BEFORE any read
    if not discipline:
        frappe.throw("discipline is required.", title="Missing field: discipline")

    from nirmaan_stack.services.boq_rate_master import csv_importer

    plan = csv_importer.build_plan(discipline, _decode_upload(content_base64, csv_text),
                                   category_id=(category_id or None))
    out = csv_importer.public_plan(plan)
    out["values_no_row_will_carry"] = _values_no_row_will_carry(discipline, plan)   # CAT-3 (R6): read-only, from the same plan
    return out


def _values_no_row_will_carry(discipline, plan):
    """CAT-3 (owner 2026-11-26 00:10, R6): the CSV preview's "Values no row will carry after this upload" -- the catalogue as it
    stands vs as it WOULD stand once this plan's changes apply (an update replaces its row; an add joins; a CSV never removes a
    row). READ-ONLY. {"values": [[attr, value], ...], "will_stop": [{config, path, message}]}."""
    from nirmaan_stack.services.boq_rate_master import item_usage
    items, configs = item_usage.read_discipline(discipline)
    replaced = {c.get("name") for c in plan.get("changes") or [] if c.get("kind") == "update" and c.get("name")}
    after = [i for i in items if i["name"] not in replaced]
    for c in plan.get("changes") or []:
        p = c.get("_payload") or {}
        after.append({"name": None, "item_uid": c.get("item_uid"), "kind": p.get("kind"), "brand": p.get("brand"),
                      "unit": p.get("unit"), "attributes": p.get("attributes") or {}, "active": 1})
    return item_usage.values_no_row_will_carry(configs, items, after, discipline)


@frappe.whitelist(methods=["POST"])
def apply_rate_master_csv(discipline=None, content_base64=None, csv_text=None,
                          expected_digest=None, decisions=None, accepted_fingerprints=None,
                          category_id=None, twin_decisions=None, twin_fingerprints=None):
    """ADMIN-ONLY: apply an already-previewed CSV. ALL-OR-NOTHING.

    A SNAPSHOT of the pre-upload catalog is written FIRST, in the SAME transaction, via
    slice 4's mechanism -- that is the rollback path, and an upload with no snapshot behind
    it is unrecoverable. The single `frappe.db.commit()` below is the only commit: any
    failure anywhere above it leaves the transaction uncommitted, so a malformed row rejects
    the WHOLE file rather than half-applying it.

    The result is LIVE IMMEDIATELY -- extraction allowed-values, the pricing-helper dropdowns
    and every rate computation read the catalog at runtime, through the active-only readers,
    so a superseded row leaves those surfaces the moment this commits.

    Returns {applied, items_added, items_replaced, snapshot, snapshot_version, batch, plan}.
    URL: .../rate_master.apply_rate_master_csv
    """
    _require_rate_admin()  # BEFORE any read or write
    freeze.guard_not_frozen()  # DEPLOYMENT FREEZE -- WRITE subset ONLY (R3: never on export/preview)
    if not discipline:
        frappe.throw("discipline is required.", title="Missing field: discipline")

    from nirmaan_stack.services.boq_rate_master import csv_importer

    # SLICE 1d: the user's per-row Accept / Reject answers + the accepted suggestions' fingerprints, both
    # OPTIONAL. Absent -> exactly the 1c apply. Present -> apply_plan re-plans with them and refuses an
    # accept whose re-derived suggestion is not the one previewed.
    decisions = _parse_json(decisions, None)
    accepted_fingerprints = _parse_json(accepted_fingerprints, None)
    if decisions is not None and not isinstance(decisions, dict):
        frappe.throw("decisions must be an object of row -> accept | reject.", title="Invalid value")
    if accepted_fingerprints is not None and not isinstance(accepted_fingerprints, dict):
        frappe.throw("accepted_fingerprints must be an object of row -> fingerprint.", title="Invalid value")
    # SLICE 1f: the per-row Confirm / Decline answers to the duplicate warning + the confirmed targets'
    # fingerprints, both OPTIONAL. Absent -> exactly the 1e apply (a plan with a warning is then refused
    # as unanswered, nothing written). Present -> apply_plan re-derives each target and checks it.
    twin_decisions = _parse_json(twin_decisions, None)
    twin_fingerprints = _parse_json(twin_fingerprints, None)
    if twin_decisions is not None and not isinstance(twin_decisions, dict):
        frappe.throw("twin_decisions must be an object of row -> confirm | decline.", title="Invalid value")
    if twin_fingerprints is not None and not isinstance(twin_fingerprints, dict):
        frappe.throw("twin_fingerprints must be an object of row -> fingerprint.", title="Invalid value")
    result = csv_importer.apply_plan(
        discipline, _decode_upload(content_base64, csv_text), expected_digest=expected_digest,
        decisions=decisions or None, accepted_fingerprints=accepted_fingerprints or None,
        category_id=(category_id or None),
        twin_decisions=twin_decisions or None, twin_fingerprints=twin_fingerprints or None,
    )
    frappe.db.commit()  # the ONE commit -- snapshot + every write, or neither
    result["plan"] = csv_importer.public_plan(result["plan"])
    return result


# ══════════════════════════════════════════════════════════════════════════════════════
# SLICE RMF-1: THE DEPLOYMENT FREEZE -- the first USER-FACING control this arc has added.
#
# WHY. On 2026-08-18, 235 hand-entered production cable prices were overwritten by a
# dev-minted asset, because they existed in no committed asset. The remedy is Deployment
# Mode -- freeze production, export, merge dev's config with production's items, deploy --
# and the freeze was until now an unenforced manual discipline.
#
# ⚠️ THE GUARD IS ON THE WRITE SUBSET ONLY, AND MUST NEVER MOVE INTO `_require_rate_admin`
# (owner ruling R3). That gate covers NINE endpoints, THREE of which are reads --
# `export_rate_master_asset`, `export_rate_master_csv`, `preview_rate_master_csv` -- and
# THE EXPORT IS THE ACTION THE FREEZE EXISTS TO PROTECT. Folding the guard into the shared
# admin gate looks like an obvious tidy-up and would make the feature self-defeating.
# `test_rmf_*` pins both halves: the six writes refuse, the three reads succeed.
#
# ⚠️ BOTH WRITE MECHANISMS ARE COVERED, at two places, deliberately. The five audited
# `doc.save` endpoints above are guarded inline; `csv_importer.apply_plan` guards ITSELF,
# because it supersedes by raw SQL and never touches `doc.save`, so an endpoint-only guard
# would miss the largest write in the module. The predicate is ONE function in
# `services/boq_rate_master/freeze.py` -- a service, because `csv_importer` is a service
# and may not import from `api/` (the `services/boq_bcs/readiness.py` precedent).
#
# ⚠️ THE DESK GAP IS ACCEPTED (owner ruling R8, 2026-08-18). Doctype permissions grant
# write to `System Manager`, and Frappe Desk plus the generic `/api/resource/...` REST API
# bypass every app gate. This freeze covers the APP SURFACE ONLY. That is a DECISION, not
# an oversight -- do not "fix" it by editing doctype permissions or adding a controller
# guard.
#
# LIFTING IS MANUAL ONLY (R7): no expiry, no timeout, no automatic lift on deploy.
# ANY admin may lift ANY freeze, including another admin's (R6) -- the Version audit is
# what records who did, which is why the write goes through `doc.save`, never
# `set_single_value`.
# ══════════════════════════════════════════════════════════════════════════════════════


@frappe.whitelist()
def get_rate_master_freeze():
    """The live deployment-freeze state. ADMIN-ONLY READ (RM-ACCESS-1, owner 2026-10-20): it
    drives the Rate Master banner, and the Rate Master page is admin-only, so Estimates lost the
    read-only view and with it this state (PermissionError for a non-admin). Gated by the shared
    `_require_rate_admin` -- the admin gate, NOT the freeze guard: the guard still never sits in
    the gate (RMF-1, test_rmf_14). The two pricing reads stay login-only.

    Returns {frozen: bool, frozen_by: str|None, frozen_at: str|None}. Provenance is
    reported only while actually frozen. URL: .../rate_master.get_rate_master_freeze
    """
    _require_rate_admin()
    return freeze.get_freeze_state()


@frappe.whitelist(methods=["POST"])
def freeze_rate_master():
    """ADMIN-ONLY: set the deployment freeze, recording who and when.

    IDEMPOTENT, AND THE NO-OP IS LOAD-BEARING: freezing an ALREADY-frozen catalog changes
    NOTHING and returns the existing provenance untouched. Re-stamping would reset
    `frozen_at`, and the banner renders that as ELAPSED time -- so a second click would
    silently restart the clock and report a freeze as newer than it is, which is precisely
    the fact a deployment window needs to be able to trust. No write, so no Version row
    either (the `reset_category_gate_override_on_reclassify` idempotency contract).

    NOT guarded by the freeze itself, obviously. Returns {ok, ...state}.
    URL: .../rate_master.freeze_rate_master
    """
    user = _require_rate_admin()
    state = freeze.get_freeze_state()
    if state["frozen"]:
        return {"ok": True, "changed": False, **state}
    state = freeze.set_freeze_state(True, user)
    frappe.db.commit()
    return {"ok": True, "changed": True, **state}


@frappe.whitelist(methods=["POST"])
def unfreeze_rate_master():
    """ADMIN-ONLY: lift the deployment freeze, clearing the flag and its provenance.

    ANY admin may lift ANY freeze, including one another's (owner ruling R6) -- there is
    deliberately NO owner-only restriction and no check that the caller is the user who
    set it. What makes that safe is attribution: this write goes through
    `doc.save(ignore_version=False)` on a `track_changes:1` doctype, so the lift lands in
    the Version log naming the actor. `frappe.db.set_single_value` would have written no
    Version row at all and is forbidden in `freeze.set_freeze_state` for exactly this
    reason.

    IDEMPOTENT: lifting an unfrozen catalog is a clean no-op. Returns {ok, ...state}.
    URL: .../rate_master.unfreeze_rate_master
    """
    user = _require_rate_admin()
    if not freeze.is_frozen():
        return {"ok": True, "changed": False, **freeze.get_freeze_state()}
    state = freeze.set_freeze_state(False, user)
    frappe.db.commit()
    return {"ok": True, "changed": True, **state}
